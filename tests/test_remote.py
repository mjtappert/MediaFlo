from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QThreadPool
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo import remote
from mediaflo.core import Item
from mediaflo.remote_view import RemoteWindow
from mediaflo.ui import MainWindow


def wait_until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    return condition()


class Handler:
    def __init__(self):
        self.requests = []

    def remote_state(self):
        return {"api": remote.API, "name": "vm", "items": []}

    def remote_action(self, request):
        self.requests.append(request)
        return {"ok": request["action"] == "run_automation", "message": "said " + request["action"]}


class ProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def serve(self, code="K7QM-2HXP-9RTD-4WVA"):
        handler = Handler()
        server = remote.Server(handler)
        server.code = code
        self.assertTrue(server.listen("127.0.0.1", 0), server.error())
        self.addCleanup(server.close)
        return server, handler

    def client(self, server, code):
        client = remote.Client({"name": "vm", "address": "127.0.0.1", "port": server.port(), "code": code})
        self.addCleanup(lambda: (client.close(), QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)))
        answers = []
        client.stateReceived.connect(lambda state: answers.append(("state", state)))
        client.failed.connect(lambda problem: answers.append(("failed", problem)))
        client.actionFinished.connect(lambda ok, message: answers.append(("action", ok, message)))
        return client, answers

    def test_only_computers_on_the_tailnet_and_this_one_may_connect(self):
        for address in ("100.101.1.2", "100.64.0.1", "::ffff:100.100.0.9", "fd7a:115c:a1e0::1", "127.0.0.1", "::1"):
            self.assertTrue(remote.allowed_peer(address), address)
        for address in ("192.168.1.5", "8.8.8.8", "100.128.0.1", "10.0.0.2", "fe80::1%eth0", "nonsense"):
            self.assertFalse(remote.allowed_peer(address), address)

    def test_pairing_codes_are_random_and_match_however_they_are_typed(self):
        code = remote.new_code()
        self.assertRegex(code, r"^[A-HJ-NP-Z2-9]{4}(-[A-HJ-NP-Z2-9]{4}){3}$")
        self.assertNotEqual(code, remote.new_code())
        self.assertEqual(remote.clean_code(" k7qm 2hxp-9rtd-4wva "), remote.clean_code("K7QM-2HXP-9RTD-4WVA"))

    def test_answers_only_with_the_right_pairing_code(self):
        server, handler = self.serve()
        client, answers = self.client(server, "k7qm2hxp9rtd4wva")
        client.fetch_state()
        self.assertTrue(wait_until(lambda: answers))
        self.assertEqual(answers[0][0], "state")
        self.assertEqual(answers[0][1]["name"], "vm")

        client.send("run_automation")
        client.send("pause_automation", paused=True)
        self.assertTrue(wait_until(lambda: len(answers) == 3))
        self.assertIn(("action", True, "said run_automation"), answers)
        self.assertIn(("action", False, "said pause_automation"), answers)
        self.assertIn({"action": "pause_automation", "paused": True}, handler.requests)

        wrong, refused = self.client(server, "AAAA-BBBB-CCCC-DDDD")
        wrong.fetch_state()
        wrong.send("run_automation")
        self.assertTrue(wait_until(lambda: len(refused) == 2))
        self.assertEqual(refused[0][0], "failed")
        self.assertIn("pairing code", refused[0][1])
        self.assertEqual(refused[1][:2], ("action", False))
        self.assertEqual(len(handler.requests), 2)

    def test_stops_answering_a_computer_after_too_many_wrong_codes(self):
        server, _handler = self.serve()
        for _ in range(remote.MAX_FAILURES):
            self.assertEqual(server.handle("GET", "/api/v1/state", {"authorization": "Bearer WRONG"}, b"", "100.64.0.2")[0], 401)
        right = {"authorization": "Bearer K7QM-2HXP-9RTD-4WVA"}
        self.assertEqual(server.handle("GET", "/api/v1/state", right, b"", "100.64.0.2")[0], 429)
        self.assertEqual(server.handle("GET", "/api/v1/state", right, b"", "100.64.0.3")[0], 200)

    def test_refuses_requests_it_cannot_read(self):
        server, handler = self.serve()
        right = {"authorization": "Bearer K7QM-2HXP-9RTD-4WVA"}
        self.assertEqual(server.handle("POST", "/api/v1/action", right, b"not json", "127.0.0.1")[0], 400)
        self.assertEqual(server.handle("POST", "/api/v1/action", right, b'{"no": "action"}', "127.0.0.1")[0], 400)
        self.assertEqual(server.handle("POST", "/api/v1/state", right, b"", "127.0.0.1")[0], 405)
        self.assertEqual(server.handle("GET", "/elsewhere", right, b"", "127.0.0.1")[0], 404)
        server.code = ""
        self.assertEqual(server.handle("GET", "/api/v1/state", {"authorization": "Bearer "}, b"", "127.0.0.1")[0], 401)
        self.assertEqual(handler.requests, [])

    def test_saved_computers_skip_entries_without_an_address(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            remote.save_sessions(settings, [{"name": "", "address": "vm", "port": 99999, "code": "X"}, {"name": "gone", "address": " "}, "junk"])
            self.assertEqual(remote.load_sessions(settings), [{"name": "vm", "address": "vm", "port": remote.DEFAULT_PORT, "code": "X"}])


class HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.settings = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        self.settings.setValue("output/move_files", False)
        for patcher in (patch.object(MainWindow, "state_root", return_value=self.folder / "state"),
                        patch("mediaflo.ui.QSettings", return_value=self.settings)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.window = MainWindow()
        self.addCleanup(self.dispose)
        self.videos = []
        for name in ("Alpha.mkv", "Beta.mkv"):
            path = self.folder / name
            path.write_bytes(b"video")
            self.videos.append(path)
        self.window.items = [Item(path, filename=path.name.replace(".mkv", " (2020).mkv"), matched=True, match_score=92) for path in self.videos]
        for item in self.window.items:
            item.match_signature = (item.kind, item.query, item.season, item.episode)
        self.window.refresh()

    def dispose(self):
        QThreadPool.globalInstance().waitForDone()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_shares_the_file_list_and_automation(self):
        state = self.window.remote_state()
        self.assertEqual(state["api"], remote.API)
        self.assertEqual([(item["name"], item["newName"], item["score"]) for item in state["items"]],
                         [("Alpha.mkv", "Alpha (2020).mkv", 92), ("Beta.mkv", "Beta (2020).mkv", 92)])
        self.assertFalse(state["automation"]["canRun"])
        answer = self.window.remote_action({"action": "run_automation"})
        self.assertFalse(answer["ok"])
        self.assertIn("Automation is off", answer["message"])
        self.assertFalse(self.window.remote_action({"action": "format_disk"})["ok"])

    def test_removes_only_the_files_asked_for(self):
        answer = self.window.remote_action({"action": "remove", "items": [str(self.videos[0]), "/not/listed.mkv"]})
        self.assertTrue(answer["ok"], answer)
        self.assertEqual([item.path for item in self.window.items], [self.videos[1]])
        self.assertTrue(self.videos[0].exists())

    def test_matches_the_files_asked_for_without_asking_anything_here(self):
        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), patch.object(MainWindow, "match_all") as match_all:
            answer = self.window.remote_action({"action": "match", "items": [str(self.videos[1])]})
        self.assertTrue(answer["ok"], answer)
        match_all.assert_called_once_with(items=[self.window.items[1]], quiet=True)

    def test_applies_files_but_leaves_ones_that_would_replace_a_file(self):
        (self.folder / "Beta (2020).mkv").write_bytes(b"already here")
        with patch.object(MainWindow, "start_apply") as start_apply:
            answer = self.window.remote_action({"action": "apply", "items": [str(path) for path in self.videos]})
        self.assertTrue(answer["ok"], answer)
        self.assertIn("Beta.mkv: would replace a file already at the destination", answer["message"])
        start_apply.assert_called_once()
        self.assertEqual(start_apply.call_args.args[0], [self.window.items[0]])
        self.assertEqual(start_apply.call_args.args[1], {})
        self.assertTrue(start_apply.call_args.kwargs["quiet"])

        with patch.object(MainWindow, "start_apply") as start_apply:
            answer = self.window.remote_action({"action": "apply", "items": [str(self.videos[1])]})
        self.assertFalse(answer["ok"])
        start_apply.assert_not_called()

    def test_settings_turn_sharing_on_with_a_port_and_pairing_code(self):
        from PySide6.QtWidgets import QDialog
        from mediaflo.dialogs import SettingsDialog
        seen = {}

        def share(dialog):
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Remote access")
            seen["cards"] = [card["title"] for card in page["cards"]]
            seen["code"] = dialog.remote_code
            dialog.remote_enabled.setChecked(True)
            dialog.remote_port.setValue(48000)
            dialog.new_remote_code()
            seen["new"] = dialog.remote_code
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Remote access")
            seen["shown"] = [item["text"] for card in page["cards"] for row in card["rows"] for item in row["static"]]
            return QDialog.DialogCode.Accepted

        with patch.object(SettingsDialog, "exec", share), patch.object(MainWindow, "update_remote_server") as update:
            self.window.configure(page="remote")
        self.assertEqual(seen["cards"], ["Share this MediaFlo", "Connect to another MediaFlo"])
        self.assertNotEqual(seen["code"], seen["new"])
        self.assertIn(seen["new"], seen["shown"])
        options = remote.options(self.settings)
        self.assertEqual((options.enabled, options.port, options.code), (True, 48000, seen["new"]))
        update.assert_called()

    def test_remote_window_shows_and_controls_another_mediaflo(self):
        server = remote.Server(self.window, self.window)
        server.code = "K7QM-2HXP-9RTD-4WVA"
        self.assertTrue(server.listen("127.0.0.1", 0), server.error())
        self.addCleanup(server.close)
        viewer = RemoteWindow(self.window)
        self.addCleanup(lambda: viewer.client and viewer.client.close())
        self.addCleanup(viewer.deleteLater)
        self.assertTrue(viewer.state["editing"])

        viewer.saveSession("VM", "http://127.0.0.1/", str(server.port()), "")
        self.assertIn("pairing code", viewer.state["note"])
        self.assertEqual(viewer.state["form"]["address"], "127.0.0.1")
        viewer.saveSession("VM", "127.0.0.1", str(server.port()), "k7qm 2hxp 9rtd 4wva")
        self.assertEqual(remote.load_sessions(self.settings)[0]["name"], "VM")
        self.assertTrue(wait_until(lambda: viewer.state["connected"]), viewer.state)
        self.assertEqual([row["newName"] for row in viewer.item_rows.rows], ["Alpha (2020).mkv", "Beta (2020).mkv"])

        viewer.toggleItem(str(self.videos[0]))
        self.assertEqual(viewer.state["chosenCount"], 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            viewer.removeChosen()
        self.assertTrue(wait_until(lambda: len(viewer.item_rows.rows) == 1), viewer.item_rows.rows)
        self.assertEqual([item.path for item in self.window.items], [self.videos[1]])
        self.assertEqual(viewer.state["noteLevel"], "ready")

        viewer.runNow()
        self.assertTrue(wait_until(lambda: viewer.state["noteLevel"] == "orange"))
        self.assertTrue(re.search("Automation is off", viewer.state["note"]))


if __name__ == "__main__":
    unittest.main()

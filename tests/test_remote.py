from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt, QThreadPool
from PySide6.QtTest import QTest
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

    name = "vm"
    builds = 0

    def remote_state(self, view=None):
        self.builds += 1
        return {"api": remote.API, "name": self.name, "items": [], "view": view or {}}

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

    def test_the_pairing_link_carries_what_mediaflo_remote_needs(self):
        from urllib.parse import parse_qs, urlsplit

        link = remote.pairing_link("media server", "100.101.12.34", 47900, "K7QM-2HXP-9RTD-4WVA")
        parts = urlsplit(link)
        self.assertEqual((parts.scheme, parts.netloc), ("mediaflo", "pair"))
        self.assertEqual({key: value[0] for key, value in parse_qs(parts.query).items()},
                         {"name": "media server", "host": "100.101.12.34", "port": "47900", "code": "K7QM-2HXP-9RTD-4WVA"})

    def test_the_pairing_link_becomes_a_qr_code(self):
        matrix = remote.qr_matrix(remote.pairing_link("media-server", "100.101.12.34", 47823, "K7QM-2HXP-9RTD-4WVA"))
        self.assertIsNotNone(matrix, "the qrcode package is in requirements.txt")
        self.assertGreaterEqual(len(matrix), 21)
        self.assertTrue(all(len(row) == len(matrix) for row in matrix))
        with patch.dict("sys.modules", {"qrcode": None}):
            self.assertIsNone(remote.qr_matrix("anything"))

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

    def asked(self, server, tag=None, query=""):
        headers = {"authorization": "Bearer K7QM-2HXP-9RTD-4WVA"}
        if tag is not None:
            headers["if-none-match"] = tag
        return server.answer("GET", "/api/v1/state" + query, headers, b"", "127.0.0.1")

    def test_the_state_has_an_etag_of_its_body_and_a_matching_one_is_told_nothing_changed(self):
        import hashlib
        server, handler = self.serve()
        status, body, headers = self.asked(server)
        self.assertEqual(status, 200)
        self.assertEqual(headers["ETag"], '"' + hashlib.sha256(body).hexdigest()[:32] + '"')
        self.assertRegex(headers["ETag"], r'^"[0-9a-f]{32}"$')
        self.assertEqual(json.loads(body)["name"], "vm")
        tag = headers["ETag"]
        for given in (tag, "W/" + tag, '"other", ' + tag, "*"):
            self.assertEqual(self.asked(server, given), (304, b"", {"ETag": tag}), given)
        self.assertEqual(self.asked(server, '"0000"')[0], 200)
        # handle() still answers with the state as a dict, and 304 as an empty one.
        right = {"authorization": "Bearer K7QM-2HXP-9RTD-4WVA", "if-none-match": tag}
        self.assertEqual(server.handle("GET", "/api/v1/state", right, b"", "127.0.0.1"), (304, {}))
        # Only the state has ETags, and only for those with the code.
        self.assertEqual(server.answer("GET", "/api/v1/state", {"if-none-match": tag}, b"", "127.0.0.1")[0], 401)
        self.assertEqual(server.answer("POST", "/api/v1/action", {**right}, b'{"action": "run_automation"}', "127.0.0.1")[2], {})

    def test_a_changed_state_gets_a_new_etag_and_each_query_has_its_own(self):
        server, handler = self.serve()
        with patch.object(remote, "STATE_KEPT", 0):
            _status, _body, headers = self.asked(server)
            tag = headers["ETag"]
            self.assertEqual(self.asked(server, tag)[0], 304)
            handler.name = "renamed"
            status, body, changed = self.asked(server, tag)
            self.assertEqual((status, json.loads(body)["name"]), (200, "renamed"))
            self.assertNotEqual(changed["ETag"], tag)
            self.assertEqual(self.asked(server, changed["ETag"])[0], 304)
            # The old ETag no longer matches, and another query's state is another body.
            self.assertEqual(self.asked(server, tag)[0], 200)
            searched = self.asked(server, changed["ETag"], "?search=beta&filter=review&limit=5&ignored=1")
            self.assertEqual(searched[0], 200)
            self.assertEqual(json.loads(searched[1])["view"], {"search": "beta", "filter": "review", "limit": "5"})
            self.assertEqual(self.asked(server, searched[2]["ETag"], "?search=beta&filter=review&limit=5")[0], 304)
            self.assertEqual(self.asked(server, searched[2]["ETag"])[0], 200)

    def test_the_state_is_built_once_for_devices_asking_together_and_again_after_a_change(self):
        server, handler = self.serve()
        for _ in range(3):
            self.asked(server)
        self.assertEqual(handler.builds, 1)
        self.asked(server, query="?search=a")
        self.assertEqual(handler.builds, 2)
        # An action forgets what was built, so the state asked for next shows what it did.
        handler.name = "after"
        server.answer("POST", "/api/v1/action", {"authorization": "Bearer K7QM-2HXP-9RTD-4WVA"}, b'{"action": "x"}', "127.0.0.1")
        self.assertEqual(json.loads(self.asked(server)[1])["name"], "after")
        handler.name = "later"
        server.forget()
        self.assertEqual(json.loads(self.asked(server)[1])["name"], "later")
        # And not reused for longer than STATE_KEPT.
        handler.name = "much later"
        with patch("mediaflo.remote.time.monotonic", return_value=time.monotonic() + remote.STATE_KEPT + 1):
            self.assertEqual(json.loads(self.asked(server)[1])["name"], "much later")

    def test_a_client_sends_the_etag_back_and_hears_nothing_when_the_state_is_unchanged(self):
        server, handler = self.serve()
        client, answers = self.client(server, "K7QM-2HXP-9RTD-4WVA")
        unchanged = []
        client.stateUnchanged.connect(lambda: unchanged.append(1))
        client.fetch_state()
        self.assertTrue(wait_until(lambda: answers))
        self.assertRegex(client.etag[0], r'^"[0-9a-f]{32}"$')
        client.fetch_state()
        self.assertTrue(wait_until(lambda: unchanged))
        self.assertEqual(len(answers), 1)
        self.assertEqual(handler.builds, 1)
        # Changed there: the whole state comes, with the new ETag.
        old = client.etag
        handler.name = "renamed"
        server.forget()
        client.fetch_state()
        self.assertTrue(wait_until(lambda: len(answers) == 2))
        self.assertEqual(answers[1][1]["name"], "renamed")
        self.assertNotEqual(client.etag, old)
        # Asking for part of the list sends no ETag of the whole list's, and gets its own.
        client.view = {"search": "x"}
        client.fetch_state()
        self.assertTrue(wait_until(lambda: len(answers) == 3))
        self.assertEqual(answers[2][1]["view"], {"search": "x"})
        client.fetch_state()
        self.assertTrue(wait_until(lambda: len(unchanged) == 2))

    def test_the_etag_and_an_empty_304_go_over_the_wire(self):
        from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
        from PySide6.QtCore import QUrl
        server, _handler = self.serve()
        manager = QNetworkAccessManager()
        self.addCleanup(manager.deleteLater)

        def get(tag=None):
            request = QNetworkRequest(QUrl(f"http://127.0.0.1:{server.port()}/api/v1/state"))
            request.setRawHeader(b"Authorization", b"Bearer K7QM-2HXP-9RTD-4WVA")
            if tag:
                request.setRawHeader(b"If-None-Match", tag.encode())
            reply = manager.get(request)
            self.assertTrue(wait_until(reply.isFinished))
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            result = (status, bytes(reply.readAll().data()), bytes(reply.rawHeader("ETag").data()).decode(),
                      bytes(reply.rawHeader("Content-Length").data()).decode(), bytes(reply.rawHeader("Connection").data()).decode(),
                      bytes(reply.rawHeader("Cache-Control").data()).decode())
            reply.deleteLater()
            return result

        status, body, tag, length, connection, cache = get()
        self.assertEqual((status, connection, cache, length), (200, "close", "no-store", str(len(body))))
        self.assertRegex(tag, r'^"[0-9a-f]{32}"$')
        status, body, again, length, connection, cache = get(tag)
        self.assertEqual((status, body, again, length, connection, cache), (304, b"", tag, "0", "close", "no-store"))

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


class WindowCase(unittest.TestCase):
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


class HostTests(WindowCase):
    def test_shares_the_file_list_and_automation(self):
        state = self.window.remote_state()
        self.assertEqual(state["api"], remote.API)
        # The colors a phone following this computer's theme mixes its own from.
        self.assertEqual(sorted(state["palette"]), ["accent", "background", "foreground"])
        self.assertRegex(state["palette"]["accent"], r"^#[0-9a-f]{6}$")
        self.assertEqual([(item["name"], item["newName"], item["score"]) for item in state["items"]],
                         [("Alpha.mkv", "Alpha (2020).mkv", 92), ("Beta.mkv", "Beta (2020).mkv", 92)])
        self.assertFalse(state["automation"]["canRun"])
        answer = self.window.remote_action({"action": "run_automation"})
        self.assertFalse(answer["ok"])
        self.assertIn("Automation is off", answer["message"])
        self.assertFalse(self.window.remote_action({"action": "format_disk"})["ok"])

    def test_a_files_page_says_in_one_line_what_applying_does(self):
        from mediaflo import remote_files
        details = {"matched": True, "problem": "", "name": "a.mkv", "folder": "/in", "target": "/media/Movies/A (2020).mkv",
                   "fields": [{"changed": True}, {"changed": True}, {"changed": False}], "artwork": {"choice": "auto", "source": "TMDB"},
                   "serverArt": [{"on": True}, {"on": False}], "subtitles": [{}]}
        self.assertEqual(remote_files.diff_line(details),
                         "Applying: renames · moves · writes 2 tags · embeds artwork · saves 1 server image · moves 1 subtitle")
        self.assertEqual(remote_files.diff_line({**details, "problem": "Something is in the way"}), "")
        self.assertEqual(remote_files.diff_line({**details, "matched": False}), "")

    def test_a_device_can_ask_for_part_of_the_file_list(self):
        names = lambda view: [item["name"] for item in self.window.remote_state(view)["items"]]
        self.assertEqual(names({"search": "beta"}), ["Beta.mkv"])
        self.assertEqual(names({"filter": "matched"}), ["Alpha.mkv", "Beta.mkv"])
        self.assertEqual(names({"filter": "unmatched"}), [])
        self.assertEqual(names({"limit": "1"}), ["Alpha.mkv"])
        state = self.window.remote_state({"limit": "1"})
        self.assertEqual((state["itemTotal"], state["itemMatches"]), (2, 2))
        self.assertEqual(names({"limit": "nonsense"}), ["Alpha.mkv", "Beta.mkv"])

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

    def test_asks_before_applying_files_that_would_replace_one_then_replaces_when_told(self):
        existing = self.folder / "Beta (2020).mkv"
        existing.write_bytes(b"already here")
        everything = [str(path) for path in self.videos]
        with patch.object(MainWindow, "start_apply") as start_apply:
            answer = self.window.remote_action({"action": "apply", "items": everything})
        # Nothing is applied until the other computer says to replace it.
        self.assertFalse(answer["ok"])
        start_apply.assert_not_called()
        confirm = answer["confirm"]
        self.assertEqual((confirm["title"], confirm["count"]), ("Replace files?", 2))
        self.assertEqual(confirm["files"], ["Beta.mkv replaces Beta (2020).mkv"])
        self.assertIn("Some of them replace", answer["message"])

        with patch.object(MainWindow, "start_apply") as start_apply:
            answer = self.window.remote_action({"action": "apply", "items": everything, "replace": True})
        self.assertTrue(answer["ok"], answer)
        start_apply.assert_called_once()
        self.assertEqual(start_apply.call_args.args[0], self.window.items)
        self.assertEqual(start_apply.call_args.args[1], {id(self.window.items[1]): (existing,)})
        self.assertTrue(start_apply.call_args.kwargs["quiet"])

        # Only "replace": true counts as being told.
        with patch.object(MainWindow, "start_apply") as start_apply:
            self.assertIn("confirm", self.window.remote_action({"action": "apply", "items": everything, "replace": "yes"}))
        start_apply.assert_not_called()

    def test_files_that_replace_nothing_are_applied_without_asking(self):
        with patch.object(MainWindow, "start_apply") as start_apply:
            answer = self.window.remote_action({"action": "apply", "items": [str(self.videos[0])]})
        self.assertTrue(answer["ok"], answer)
        self.assertNotIn("confirm", answer)
        self.assertEqual(start_apply.call_args.args[:2], ([self.window.items[0]], {}))

    def test_settings_turn_sharing_on_with_a_port_and_pairing_code(self):
        from PySide6.QtWidgets import QDialog
        from mediaflo.dialogs import SettingsDialog
        seen = {}

        def share(dialog):
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Remote access")
            seen["cards"] = [card["title"] for card in page["cards"]]
            seen["code"] = dialog.remote_code
            dialog.remote_tailscale.setChecked(True)
            dialog.remote_port.setValue(48000)
            seen["plugins"] = dialog.remote_plugins.isChecked()
            dialog.remote_plugins.setChecked(False)
            dialog.new_remote_code()
            seen["new"] = dialog.remote_code
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Remote access")
            seen["shown"] = [item["text"] for card in page["cards"] for row in card["rows"] for item in row["static"]]
            with patch.object(remote, "tailscale_addresses", return_value=["100.101.12.34"]):
                dialog.toggle_remote_qr()
            # Showing the code shares this MediaFlo as the page says at once, so a phone scanning it can connect
            # before Settings is saved.
            seen["applied"] = remote.options(self.settings)
            seen["updates"] = update.call_count
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Remote access")
            pairing = next(card for card in page["cards"] if card["title"] == "Pair a phone or tablet")
            seen["qr"] = [item for row in pairing["rows"] for item in row["static"]]
            seen["button"] = dialog.remote_qr_button.text()
            dialog.toggle_remote_qr()
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Remote access")
            pairing = next(card for card in page["cards"] if card["title"] == "Pair a phone or tablet")
            seen["hidden"] = [item for row in pairing["rows"] for item in row["static"]]
            return QDialog.DialogCode.Accepted

        update = patch.object(MainWindow, "update_remote_server").start()
        self.addCleanup(patch.stopall)
        with patch.object(SettingsDialog, "exec", share):
            self.window.configure(page="remote")
        self.assertEqual(seen["cards"], ["Share this MediaFlo", "Pair a phone or tablet", "Connect to another MediaFlo"])
        self.assertEqual((seen["applied"].enabled, seen["applied"].port, seen["applied"].code), (True, 48000, seen["new"]))
        self.assertGreater(seen["updates"], 0)
        # The QR code and its link show the code as it is now, before saving, and hide again.
        self.assertTrue(seen["qr"][0]["image"].startswith("image://"), seen["qr"])
        self.assertNotIn(seen["new"], seen["qr"][0]["image"])
        link = seen["qr"][1]["text"]
        self.assertTrue(link.startswith("mediaflo://pair?"), link)
        self.assertIn("host=100.101.12.34", link)
        self.assertIn("port=48000", link)
        self.assertIn("code=" + seen["new"], link)
        self.assertEqual(seen["button"], "Hide QR code")
        self.assertEqual(seen["hidden"], [])
        self.assertNotEqual(seen["code"], seen["new"])
        self.assertIn(seen["new"], seen["shown"])
        options = remote.options(self.settings)
        self.assertEqual((options.enabled, options.port, options.code), (True, 48000, seen["new"]))
        self.assertTrue(seen["plugins"])
        self.assertFalse(options.plugins)
        update.assert_called()

    def test_settings_share_on_the_local_network_alone(self):
        from PySide6.QtWidgets import QDialog
        from mediaflo.dialogs import SettingsDialog
        seen = {}

        def share(dialog):
            seen["switches"] = (dialog.remote_tailscale.isChecked(), dialog.remote_lan.isChecked())
            dialog.remote_lan.setChecked(True)
            seen["sharing"] = dialog.remote_sharing()
            with patch.object(remote, "tailscale_addresses", return_value=["100.101.12.34"]), \
                    patch.object(remote, "lan_addresses", return_value=["192.168.1.20"]):
                seen["link"] = dialog.remote_link()
            return QDialog.DialogCode.Accepted

        patch.object(MainWindow, "update_remote_server").start()
        self.addCleanup(patch.stopall)
        with patch.object(SettingsDialog, "exec", share):
            self.window.configure(page="remote")
        self.assertEqual(seen["switches"], (False, False))
        self.assertTrue(seen["sharing"])
        # The link leaves out the Tailscale address, as computers on the tailnet are refused.
        self.assertIn("host=&", seen["link"])
        self.assertIn("lan=192.168.1.20", seen["link"])
        shared = remote.options(self.settings)
        self.assertEqual((shared.sharing, shared.lan, shared.tailscale), (True, True, False))

    def test_closed_settings_unload_their_qml_first(self):
        from PySide6.QtCore import QEvent, qInstallMessageHandler
        from PySide6.QtWidgets import QDialog
        from mediaflo.dialogs import SettingsDialog
        messages = []
        previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
        try:
            with patch.object(SettingsDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected):
                self.window.configure()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QCoreApplication.processEvents()
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual([message for message in messages if "null" in message], [])

    def test_settings_open_the_setup_again_after_saving(self):
        from mediaflo import ui as ui_module
        from mediaflo.dialogs import SettingsDialog

        def open_setup(dialog):
            dialog.open_setup()
            return dialog.result()

        with patch.object(SettingsDialog, "exec", open_setup), patch.object(ui_module, "show_welcome") as welcome:
            self.window.configure()
            QCoreApplication.processEvents()
        welcome.assert_called_once_with(self.window, self.window.settings)

    def test_sharing_starts_with_mediaflo_whether_or_not_tailscale_is_here(self):
        remote.save_options(self.settings, True, 47999, "K7QM-2HXP-9RTD-4WVA")
        self.window.automate = True
        self.addCleanup(self.window.stop_remote)
        self.addCleanup(setattr, self.window, "automate", False)
        self.window.update_remote_server()
        status = self.window.remote_status()
        self.assertTrue(status.startswith(("Shared at", "Waiting for Tailscale", "Port 47999")), status)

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
        # How it is reached, how quickly when tested, and when it was last seen, kept with the computer.
        self.assertEqual(viewer.state["connectionKind"], "This computer")
        viewer.testConnection()
        self.assertTrue(wait_until(lambda: "Answered in" in viewer.state["note"]), viewer.state["note"])
        self.assertEqual(viewer.state["sessionSeen"], ["Last seen just now"])
        self.assertGreater(remote.load_sessions(self.settings)[0]["lastSeen"], 0)
        # The file list's search and filter, asked of the other computer.
        viewer.setFileView("beta", "")
        self.assertTrue(wait_until(lambda: [row["name"] for row in viewer.item_rows.rows] == ["Beta.mkv"]), viewer.item_rows.rows)
        self.assertEqual(viewer.state["fileCount"], "Showing 1 of 1")
        viewer.setFileView("", "")
        self.assertTrue(wait_until(lambda: len(viewer.item_rows.rows) == 2))
        # Asked again with nothing changed there, the window is told so and draws nothing again.
        self.assertTrue(wait_until(lambda: viewer.client.fetching is None and not viewer.client.again))
        viewer.fetch()
        self.assertTrue(wait_until(lambda: viewer.client.fetching is None))
        unchanged, drawn = [], []
        viewer.client.stateUnchanged.connect(lambda: unchanged.append(1))
        viewer.client.stateReceived.connect(lambda state: drawn.append(state))
        for _ in range(2):
            viewer.fetch()
            self.assertTrue(wait_until(lambda: viewer.client.fetching is None))
        self.assertTrue(wait_until(lambda: unchanged))
        self.assertEqual(drawn, [])
        self.assertTrue(viewer.state["connected"])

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


PLUGIN = """import QtQuick
Item {
    readonly property var job: transcoder.state
    property int handled: 0
    property var queue: ["%s"]
    property bool fast: false
    property string preset: "1080"
    property string folder: "/srv"
    property var listing: null
    readonly property var remoteDescription: ({
        summary: queue.length + " queued",
        items: queue.map(path => ({ id: path, title: path.split("/").pop(), status: "Waiting", level: "muted", progress: 0.25 })),
        settings: [
            { key: "fast", type: "switch", label: "Fast", value: fast },
            { key: "preset", type: "choice", label: "Preset", value: preset,
              options: [{ value: "1080", label: "1080p" }, { value: "4k", label: "4K" }] },
            { key: "folder", type: "folder", label: "Upload folder", value: folder, browse: transcoder.state.remoteFolders === true,
              listing: listing }
        ],
        actions: [
            { key: "add", label: "Add videos", pick: "files", extensions: ["mkv"] },
            { key: "remove", label: "Remove", items: true },
            { key: "start", label: "Start", primary: true, enabled: queue.length > 0 }
        ]
    })
    onRemoteDescriptionChanged: transcoder.setRemote(remoteDescription)
    Component.onCompleted: transcoder.setRemote(remoteDescription)
    Connections {
        target: transcoder
        function onChanged() { handleRemote(transcoder.state.remoteRequest) }
    }
    function handleRemote(request) {
        if (!request || request.serial <= handled)
            return
        handled = request.serial
        if (request.kind === "browse") {
            const path = request.value || folder
            listing = { path: path, parent: path === "/" ? "" : "/", loading: false,
                        folders: path === "/srv" ? [{ name: "Movies", path: "/srv/Movies" }, { name: "TV", path: "/srv/TV" }] : [] }
        } else if (request.kind === "setting" && request.key === "folder")
            folder = request.value
        else if (request.kind === "setting" && request.key === "fast")
            fast = request.value
        else if (request.kind === "setting" && request.key === "preset")
            preset = request.value
        else if (request.key === "add")
            queue = queue.concat(request.paths)
        else if (request.key === "remove")
            queue = queue.filter(path => request.items.indexOf(path) < 0)
        else if (request.key === "start") {
            transcoder.remoteDone(request.serial, false, "Nothing to start yet.")
            return
        }
        transcoder.remoteDone(request.serial, true, "")
    }
}
"""


class FileDetailTests(WindowCase):
    """One file before applying, as MediaFlo Remote shows and changes it."""

    def details(self, path=None):
        answer = self.window.remote_action({"action": "file_details", "item": str(path or self.videos[0])})
        self.assertTrue(answer["ok"], answer)
        return answer["details"]

    def test_shows_the_match_and_what_applying_changes(self):
        item = self.window.items[0]
        item.values = {"title": "Alpha", "date": "2020-05-01", "description": "A film."}
        item.match_confidence, item.match_source = "exact", "tmdb"
        details = self.details()
        self.assertEqual((details["name"], details["newName"], details["matched"], details["score"]), ("Alpha.mkv", "Alpha (2020).mkv", True, 92))
        self.assertEqual(details["banner"]["level"], "ready")
        self.assertEqual(details["card"]["title"], "Alpha · 2020")
        self.assertIn({"kind": "rename", "text": "Rename to Alpha (2020).mkv", "level": ""}, details["steps"])
        self.assertIn("Rename", details["summary"])
        self.assertEqual([(field["key"], field["changed"]) for field in details["fields"]],
                         [("title", True), ("date", True), ("description", True)])
        self.assertEqual(details["artwork"]["shows"], "none")
        self.assertEqual(details["search"], {"running": False, "error": "", "results": []})
        self.assertFalse(self.window.remote_action({"action": "file_details", "item": "/not/listed.mkv"})["ok"])

    def test_says_what_each_card_shows_while_folded(self):
        item = self.window.items[0]
        item.values = {"title": "Alpha", "date": "2020-05-01"}
        item.match_confidence, item.match_source = "exact", "tmdb"
        summaries = self.details()["summaries"]
        self.assertEqual(summaries["metadata"], "2 of 2 fields change")
        self.assertEqual(summaries["name"], "Alpha (2020).mkv")
        self.assertEqual(summaries["subtitles"], "None")
        self.assertIn("Rename", summaries["changes"])

    def test_artwork_is_sent_small(self):
        from PySide6.QtGui import QColor, QImage
        image = QImage(1000, 1500, QImage.Format.Format_RGB32)
        image.fill(QColor("steelblue"))
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        raw = QByteArray()
        buffer = QBuffer(raw)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        self.window.items[0].tmdb_artwork = bytes(raw.data())
        artwork = self.details()["artwork"]
        self.assertEqual((artwork["shows"], artwork["hasNew"]), ("new", True))
        self.assertTrue(artwork["image"].startswith("data:image/jpeg;base64,"))
        shown = QImage.fromData(__import__("base64").b64decode(artwork["image"].split(",", 1)[1]))
        self.assertEqual((shown.width(), shown.height()), (240, 360))
        self.assertTrue(self.window.remote_action({"action": "file_artwork", "item": str(self.videos[0]), "choice": "remove"})["ok"])
        self.assertEqual(self.details()["artwork"]["shows"], "none")
        self.assertFalse(self.window.remote_action({"action": "file_artwork", "item": str(self.videos[0]), "choice": "keep"})["ok"])
        self.assertTrue(self.window.remote_action({"action": "file_artwork", "item": str(self.videos[0]), "choice": "auto"})["ok"])

    def test_artwork_a_device_already_has_is_not_sent_again(self):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QColor, QImage
        image = QImage(600, 900, QImage.Format.Format_RGB32)
        image.fill(QColor("tomato"))
        raw = QByteArray()
        buffer = QBuffer(raw)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        self.window.items[0].tmdb_artwork = bytes(raw.data())
        first = self.details()["artwork"]
        self.assertRegex(first["imageKey"], r"^[0-9a-f]{40}$")
        self.assertTrue(first["image"].startswith("data:image/jpeg"))
        again = self.window.remote_action({"action": "file_details", "item": str(self.videos[0]), "artworkKey": first["imageKey"]})["details"]["artwork"]
        self.assertEqual((again["image"], again.get("imageSame")), ("", True))
        stale = self.window.remote_action({"action": "file_details", "item": str(self.videos[0]), "artworkKey": "0" * 40})["details"]["artwork"]
        self.assertEqual(stale["image"], first["image"])

    def test_a_long_queue_is_listed_up_to_a_limit_with_how_many_there_are(self):
        from mediaflo import ui_remote
        with patch.object(ui_remote, "MAX_REMOTE_ITEMS", 1):
            state = self.window.remote_state()
        self.assertEqual((len(state["items"]), state["itemTotal"]), (1, 2))

    def test_renames_the_file_it_will_apply_to(self):
        answer = self.window.remote_action({"action": "file_rename", "item": str(self.videos[0]), "filename": " Alpha Prime (2020).mkv "})
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(self.window.items[0].filename, "Alpha Prime (2020).mkv")
        self.assertEqual(self.details()["newName"], "Alpha Prime (2020).mkv")
        for name in ("", "../Alpha.mkv", "a\\b.mkv", ".."):
            self.assertFalse(self.window.remote_action({"action": "file_rename", "item": str(self.videos[0]), "filename": name})["ok"], name)
        self.assertEqual(self.window.items[0].filename, "Alpha Prime (2020).mkv")

    def test_changes_a_linked_subtitles_language(self):
        subtitle = self.folder / "Alpha.srt"
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there, how are you?\n", encoding="utf-8")
        self.window.refresh()
        rows = self.details()["subtitles"]
        self.assertEqual([row["name"] for row in rows], ["Alpha.srt"])
        answer = self.window.remote_action({"action": "file_subtitle", "item": str(self.videos[0]), "subtitle": str(subtitle),
                                            "language": "fr", "captions": True})
        self.assertTrue(answer["ok"], answer)
        row = self.details()["subtitles"][0]
        self.assertEqual((row["language"], row["captions"], row["newName"]), ("fr", True, "Alpha (2020).fr.cc.srt"))
        self.assertFalse(self.window.remote_action({"action": "file_subtitle", "item": str(self.videos[0]), "subtitle": str(subtitle),
                                                    "language": "french!"})["ok"])
        self.assertFalse(self.window.remote_action({"action": "file_subtitle", "item": str(self.videos[0]), "subtitle": "/other.srt",
                                                    "language": "de"})["ok"])

    def test_searches_again_and_uses_the_result_chosen(self):
        from mediaflo.core import Candidate
        found = [Candidate({"id": 7, "title": "Alpha Returns", "release_date": "2021-01-01", "overview": "Again."}, "close", source="tvmaze", score=70),
                 Candidate({"id": 8, "title": "Alpha", "release_date": "2020-01-01"}, "exact", source="tvmaze", score=95)]
        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), \
                patch("mediaflo.ui_remote.gather_candidates", return_value=(self.window.items[0], found, "")) as gather:
            answer = self.window.remote_action({"action": "file_search", "item": str(self.videos[0]), "query": "Alpha", "kind": "movie"})
            self.assertTrue(answer["ok"], answer)
            self.assertTrue(wait_until(lambda: not self.details()["search"]["running"]))
        gather.assert_called_once()
        results = self.details()["search"]["results"]
        self.assertEqual([(result["index"], result["title"], result["year"], result["score"]) for result in results],
                         [(0, "Alpha Returns", "2021", 70), (1, "Alpha", "2020", 95)])
        # Looking at the results keeps the file's match; choosing one makes the search the file's.
        self.assertEqual(gather.call_args.args[1].query, "Alpha")
        self.assertEqual(self.window.items[0].query, "")
        self.assertEqual(self.details()["problem"], "")

        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), \
                patch("mediaflo.ui_remote.fetch_candidate", return_value="outcome") as fetch, \
                patch.object(MainWindow, "batch_matched") as matched:
            self.assertFalse(self.window.remote_action({"action": "file_choose", "item": str(self.videos[0]), "result": 5})["ok"])
            answer = self.window.remote_action({"action": "file_choose", "item": str(self.videos[0]), "result": 1})
            self.assertTrue(answer["ok"], answer)
            self.assertTrue(wait_until(lambda: matched.called))
        self.assertIs(fetch.call_args.args[2], found[1])
        self.assertEqual(self.window.items[0].query, "Alpha")
        outcomes = matched.call_args.args[0]
        self.assertEqual(outcomes, [(self.window.items[0], found[1], "outcome")])
        self.assertTrue(matched.call_args.kwargs["quiet"])

    def test_a_failing_search_is_told_to_the_other_computer(self):
        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), \
                patch("mediaflo.ui_remote.gather_candidates", side_effect=RuntimeError("TVmaze is down")), \
                patch.object(QMessageBox, "warning") as warning:
            self.assertTrue(self.window.remote_action({"action": "file_search", "item": str(self.videos[0])})["ok"])
            self.assertTrue(wait_until(lambda: not self.details()["search"]["running"]))
        self.assertEqual(self.details()["search"]["error"], "TVmaze is down")
        warning.assert_not_called()

    def test_chooses_other_artwork_from_the_match(self):
        from mediaflo import remote_files
        item = self.window.items[0]
        item.tmdb_id, item.match_source = 603, "tmdb"
        options = [{"file_path": "/poster.jpg", "width": 1000, "height": 1500, "iso_639_1": "en", "source": "tmdb"},
                   {"file_path": "https://static.tvmaze.com/x.jpg", "width": 680, "height": 1000, "source": "tvmaze"}]

        class Client:
            source, artwork_language = "tmdb", "en"

            def artwork(self, path):
                return b"\x89PNG fake " + path.encode(), "png"

            def redact(self, error):
                return str(error)

        loader = ("tmdb", "key", (item.kind, item.tmdb_id, item.season, item.episode), lambda: options)
        with patch.object(MainWindow, "artwork_loader", return_value=loader), patch("mediaflo.ui_remote.make_client", return_value=Client()):
            self.assertTrue(self.window.remote_action({"action": "file_artwork_options", "item": str(self.videos[0])})["ok"])
            self.assertTrue(wait_until(lambda: not self.details()["artworkOptions"]["running"]))
            shown = self.details()["artworkOptions"]["options"]
            self.assertEqual([option["thumbnail"] for option in shown],
                             ["https://image.tmdb.org/t/p/w342/poster.jpg", "https://static.tvmaze.com/x.jpg"])
            self.assertTrue(self.window.remote_action({"action": "file_artwork", "item": str(self.videos[0]), "option": 0})["ok"])
            self.assertTrue(wait_until(lambda: item.artwork_choice == "custom"))
        self.assertEqual((item.custom_artwork, item.custom_artwork_type, item.custom_artwork_source), (b"\x89PNG fake /poster.jpg", "png", "TMDB"))
        self.assertFalse(self.window.remote_action({"action": "file_artwork", "item": str(self.videos[0]), "option": 9})["ok"])
        item.tmdb_id = 604
        refused = self.window.remote_action({"action": "file_artwork", "item": str(self.videos[0]), "option": 0})
        self.assertFalse(refused["ok"])
        self.assertIn("match changed", refused["message"])
        self.assertEqual(remote_files.thumbnail_url({"file_path": "relative.jpg", "source": "plugin"}), "")

    def test_sends_the_poster_of_the_show_and_of_each_result(self):
        from mediaflo.core import Candidate
        item = self.window.items[0]
        item.matched, item.tmdb_id, item.match_source, item.kind = True, 1437, "tmdb", "tv"

        class Client:
            artwork_language = "en"

        posters = [{"file_path": "/de.jpg", "iso_639_1": "de", "source": "tmdb"}, {"file_path": "/en.jpg", "iso_639_1": "en", "source": "tmdb"}]
        with patch.object(MainWindow, "source_keys", return_value={"tmdb": "key"}), \
                patch("mediaflo.ui_remote.make_clients", return_value={"tmdb": Client()}), \
                patch("mediaflo.ui_remote.poster_options", return_value=posters) as options:
            first = self.details()
            self.assertEqual((first["poster"], first["posterLoading"]), ("", True))
            self.assertTrue(wait_until(lambda: self.details()["poster"]))
        self.assertEqual(self.details()["poster"], "https://image.tmdb.org/t/p/w342/en.jpg")
        self.assertFalse(self.details()["posterLoading"])
        self.assertEqual(options.call_count, 1)
        # Each search result carries its own poster.
        found = [Candidate({"id": 7, "name": "Firefly", "poster_path": "/ff.jpg"}, "exact", source="tmdb", score=96),
                 Candidate({"id": 8, "name": "Firefly", "poster_path": "https://static.tvmaze.com/ff.jpg"}, "close", source="tvmaze", score=60),
                 Candidate({"id": 9, "name": "Firefly"}, "close", source="tvmaze", score=50)]
        with patch.object(MainWindow, "source_keys", return_value={"tmdb": "key"}), \
                patch("mediaflo.ui_remote.gather_candidates", return_value=(item, found, "")):
            self.assertTrue(self.window.remote_action({"action": "file_search", "item": str(self.videos[0])})["ok"])
            self.assertTrue(wait_until(lambda: not self.details()["search"]["running"]))
        self.assertEqual([result["poster"] for result in self.details()["search"]["results"]],
                         ["https://image.tmdb.org/t/p/w342/ff.jpg", "https://static.tvmaze.com/ff.jpg", ""])
        item.matched = False
        self.assertEqual((self.details()["poster"], self.details()["posterLoading"]), ("", False))

    def test_what_was_kept_for_a_file_is_forgotten_once_it_leaves_the_list(self):
        from mediaflo.core import Candidate
        found = [Candidate({"id": 7, "title": "Alpha"}, "exact", source="tvmaze", score=95)]
        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), \
                patch("mediaflo.ui_remote.gather_candidates", return_value=(self.window.items[0], found, "")):
            self.window.remote_action({"action": "file_search", "item": str(self.videos[0])})
            self.assertTrue(wait_until(lambda: not self.details()["search"]["running"]))
        self.assertEqual(len(self.details()["search"]["results"]), 1)
        self.assertTrue(self.window.remote_action({"action": "remove", "items": [str(self.videos[0])]})["ok"])
        self.window.remote_state()
        self.assertEqual(self.window.remote_work.searches, {})
        # A file added later at another path, or even at the same one, starts with nothing kept.
        self.window.items.insert(0, Item(self.videos[0]))
        self.window.refresh()
        self.assertEqual(self.details()["search"], {"running": False, "error": "", "results": []})

    def test_server_artwork_is_saved_or_not_as_the_artwork_tab_says(self):
        from mediaflo import appsettings
        item = self.window.items[0]
        item.kind, item.season, item.episode, item.tmdb_id, item.match_source = "tv", 1, 2, 1437, "tmdb"
        item.values = {"series": "Firefly", "title": "The Train Job"}
        shown = self.details()["serverArt"]
        self.assertEqual([entry["key"] for entry in shown], ["show", "season", "background", "logo", "banner", "square", "landscape"])
        self.assertEqual([entry["name"] for entry in shown[:2]], ["Show poster", "Season 1 poster"])
        self.assertFalse(any(entry["on"] for entry in shown))
        answer = self.window.remote_action({"action": "server_art", "kind": "season", "on": True})
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(answer["message"], "Season posters are saved when files are applied.")
        self.assertEqual(appsettings.poster_kinds(self.settings), ("season",))
        self.assertTrue(self.window.remote_action({"action": "server_art", "kind": "logo", "on": True})["ok"])
        self.assertEqual(appsettings.art_kinds(self.settings), ("logo",))
        self.assertEqual([entry["key"] for entry in self.details()["serverArt"] if entry["on"]], ["season", "logo"])
        self.assertFalse(self.window.remote_action({"action": "server_art", "kind": "everything", "on": True})["ok"])
        self.assertFalse(self.window.remote_action({"action": "server_art", "kind": "logo", "on": "yes"})["ok"])
        # Movies have no show or season posters.
        item.kind = "movie"
        self.assertEqual(self.details()["serverArt"][0]["key"], "background")
        item.matched = False
        self.assertEqual(self.details()["serverArt"], [])

    def test_sends_automationflo(self):
        self.settings.setValue("automation/folders", str(self.folder))
        answer = self.window.remote_action({"action": "flow"})
        self.assertTrue(answer["ok"], answer)
        flow = answer["flow"]
        self.assertEqual(len(flow["lanes"]), 5)
        ids = [node["id"] for node in flow["nodes"]]
        self.assertIn("mediaflo", ids)
        self.assertIn("watch", ids)
        self.assertIn({"from": "watch", "to": "mediaflo"}, [{"from": edge["from"], "to": edge["to"]} for edge in flow["edges"]])

    def test_grabs_a_frame_as_the_artwork(self):
        item = self.window.items[0]
        taken = []

        def grab(path, seconds, stream, preview_width=None):
            taken.append((seconds, preview_width))
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            from PySide6.QtGui import QColor, QImage
            image = QImage(preview_width or 1920, (preview_width or 1920) * 9 // 16, QImage.Format.Format_RGB32)
            image.fill(QColor("orange"))
            raw = QByteArray()
            buffer = QBuffer(raw)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer, "JPEG" if preview_width else "PNG")
            return bytes(raw.data()), "jpeg" if preview_width else "png"

        info = {"duration": 600.0, "stream": {"codec_type": "video"}}
        with patch("mediaflo.ui_remote.ffmpeg_executable", return_value="/usr/bin/ffmpeg"), \
                patch("mediaflo.ui_remote.video_info", return_value=info), patch("mediaflo.ui_remote.grab_frame", side_effect=grab):
            self.assertTrue(self.details()["frame"]["available"])
            ask = {"action": "file_frame", "item": str(self.videos[0])}
            self.assertTrue(self.window.remote_action(ask)["ok"])
            self.assertTrue(wait_until(lambda: self.window.remote_action(ask)["frame"]["preview"]))
            frame = self.window.remote_action(ask)["frame"]
            # It starts a fifth of the way in, as the Grab a frame window does, with a small preview.
            self.assertEqual((frame["duration"], frame["seconds"]), (600.0, 120.0))
            self.assertTrue(frame["preview"].startswith("data:image/jpeg;base64,"))
            self.assertEqual(taken, [(120.0, 480)])
            self.window.remote_action({**ask, "seconds": 900})
            self.assertTrue(wait_until(lambda: self.window.remote_action(ask)["frame"]["seconds"] == 599.0))
            self.assertFalse(self.window.remote_action({"action": "file_frame_use", "item": str(self.videos[0])})["ok"])
            self.assertTrue(self.window.remote_action({"action": "file_frame_use", "item": str(self.videos[0]), "seconds": 75})["ok"])
            self.assertTrue(self.details()["frame"]["running"])
            self.assertTrue(wait_until(lambda: item.artwork_choice == "custom"))
        self.assertEqual(taken[-1], (75.0, None))
        self.assertEqual((item.custom_artwork_type, item.custom_artwork_source), ("png", "Frame at 01:15"))
        self.assertFalse(self.details()["frame"]["running"])
        item.lock_artwork = True
        with patch("mediaflo.ui_remote.ffmpeg_executable", return_value="/usr/bin/ffmpeg"):
            self.assertFalse(self.details()["frame"]["available"])
            self.assertFalse(self.window.remote_action({"action": "file_frame", "item": str(self.videos[0])})["ok"])

    def test_a_frame_that_cannot_be_taken_is_told_to_the_other_computer(self):
        with patch("mediaflo.ui_remote.ffmpeg_executable", return_value="/usr/bin/ffmpeg"), \
                patch("mediaflo.ui_remote.video_info", side_effect=RuntimeError("This file has no video to take a frame from.")), \
                patch.object(QMessageBox, "warning") as warning:
            ask = {"action": "file_frame", "item": str(self.videos[0])}
            self.window.remote_action(ask)
            self.assertTrue(wait_until(lambda: self.window.remote_action(ask)["frame"]["error"]))
            self.assertTrue(self.window.remote_action({"action": "file_frame_use", "item": str(self.videos[0]), "seconds": 5})["ok"])
            self.assertTrue(wait_until(lambda: self.details()["frame"]["error"]))
        self.assertIn("no video", self.details()["frame"]["error"])
        warning.assert_not_called()

    def test_reviews_matches_for_several_files_before_using_them(self):
        from mediaflo.core import Candidate
        found = {self.videos[0]: [Candidate({"id": 1, "title": "Alpha"}, "exact", source="tvmaze", score=95),
                                  Candidate({"id": 2, "title": "Alpha II"}, "close", source="tvmaze", score=60)],
                 self.videos[1]: []}
        gather = lambda _clients, item, _by_title: (item, found[item.path], "")  # noqa: E731
        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), patch("mediaflo.ui_remote.gather_candidates", side_effect=gather):
            answer = self.window.remote_action({"action": "files_search", "items": [str(path) for path in self.videos]})
            self.assertTrue(answer["ok"], answer)
            self.assertTrue(wait_until(lambda: not self.window.remote_action({"action": "files_review"})["review"]["running"]))
        review = self.window.remote_action({"action": "files_review"})["review"]
        self.assertEqual((review["done"], review["total"]), (2, 2))
        first, second = review["items"]
        self.assertEqual([(result["title"], result["source"], result["score"]) for result in first["results"]],
                         [("Alpha", "TVmaze", 95), ("Alpha II", "TVmaze", 60)])
        self.assertEqual((second["results"], second["error"]), ([], "No matches found"))

        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), \
                patch("mediaflo.ui_remote.fetch_candidate", return_value="outcome"), patch.object(MainWindow, "batch_matched") as matched:
            self.assertFalse(self.window.remote_action({"action": "files_choose", "choices": [{"item": str(self.videos[1]), "result": 0}]})["ok"])
            answer = self.window.remote_action({"action": "files_choose", "choices": [{"item": str(self.videos[0]), "result": 1},
                                                                                       {"item": str(self.videos[1]), "result": 0}]})
            self.assertTrue(answer["ok"], answer)
            self.assertTrue(wait_until(lambda: matched.called))
        self.assertEqual(matched.call_args.args[0], [(self.window.items[0], found[self.videos[0]][1], "outcome")])
        self.assertTrue(matched.call_args.kwargs["quiet"])

    def test_the_list_says_where_each_match_came_from(self):
        self.window.items[0].match_source = "tmdb"
        items = self.window.remote_state()["items"]
        self.assertEqual([item["source"] for item in items], ["TMDB", ""])

    def viewer(self):
        from PySide6.QtCore import qInstallMessageHandler
        server = remote.Server(self.window, self.window)
        server.code = "K7QM-2HXP-9RTD-4WVA"
        self.assertTrue(server.listen("127.0.0.1", 0), server.error())
        self.addCleanup(server.close)
        remote.save_sessions(self.settings, [{"name": "VM", "address": "127.0.0.1", "port": server.port(), "code": server.code}])
        messages = []
        previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
        self.addCleanup(qInstallMessageHandler, previous)
        viewer = RemoteWindow(self.window)
        self.addCleanup(lambda: viewer.client and viewer.client.close())
        self.addCleanup(viewer.deleteLater)
        self.assertTrue(wait_until(lambda: viewer.state["connected"]), viewer.state)
        return viewer, messages

    def test_remote_window_shows_and_changes_one_file(self):
        self.window.items[0].values = {"title": "Alpha", "date": "2020-05-01"}
        viewer, messages = self.viewer()
        viewer.openFile(str(self.videos[0]))
        self.assertTrue(wait_until(lambda: viewer.state["file"]["details"].get("id") == str(self.videos[0])), viewer.state["file"])
        self.assertEqual(viewer.state["file"]["details"]["newName"], "Alpha (2020).mkv")
        page = viewer.view.rootObject().findChild(__import__("PySide6.QtQuick", fromlist=["QQuickItem"]).QQuickItem, "remoteFilePage")
        self.assertTrue(page.property("visible"))
        viewer.fileRename("Alpha Prime (2020).mkv")
        self.assertTrue(wait_until(lambda: viewer.state["file"]["details"]["newName"] == "Alpha Prime (2020).mkv"), viewer.state["file"])
        self.assertEqual(self.window.items[0].filename, "Alpha Prime (2020).mkv")
        viewer.closeFile()
        self.assertFalse(viewer.state["file"]["open"])
        self.assertEqual([message for message in messages if "RemoteSession.qml" in message], [])

    def test_remote_window_asks_before_replacing_a_file_there(self):
        existing = self.folder / "Beta (2020).mkv"
        existing.write_bytes(b"already here")
        viewer, _messages = self.viewer()
        asked = []

        def answer(box):
            asked.append((box.text(), box.informativeText()))
            return next(button for button in box.buttons() if button.text() == "Replace")

        with patch.object(MainWindow, "start_apply") as start_apply, \
                patch.object(QMessageBox, "exec", lambda box: None), \
                patch.object(QMessageBox, "clickedButton", answer):
            viewer.apply([str(self.videos[1])])
            self.assertTrue(wait_until(lambda: start_apply.called))
        self.assertIn("It replaces what is already there", asked[0][0])
        self.assertIn("Beta.mkv replaces Beta (2020).mkv", asked[0][1])
        self.assertEqual(start_apply.call_args.args[1], {id(self.window.items[1]): (existing,)})

    def test_remote_window_reviews_matches_before_using_them(self):
        from mediaflo.core import Candidate
        found = [Candidate({"id": 1, "title": "Alpha"}, "exact", source="tvmaze", score=95),
                 Candidate({"id": 2, "title": "Alpha II"}, "close", source="tvmaze", score=60)]
        viewer, messages = self.viewer()
        viewer.chooseAll(True)
        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), \
                patch("mediaflo.ui_remote.gather_candidates", side_effect=lambda _clients, item, _by_title: (item, list(found), "")):
            viewer.reviewMatches()
            self.assertTrue(wait_until(lambda: viewer.state["review"]["items"] and not viewer.state["review"]["running"]), viewer.state["review"])
        rows = viewer.state["review"]["items"]
        self.assertEqual([row["chosen"] for row in rows], ["0", "0"])
        self.assertEqual([option["label"] for option in rows[0]["options"]], ["Leave as it is", "Alpha · TVmaze · Score 95", "Alpha II · TVmaze · Score 60"])
        viewer.chooseReview(str(self.videos[1]), "-1")
        self.assertEqual(viewer.state["review"]["count"], 1)
        with patch.object(MainWindow, "source_keys", return_value={"tvmaze": ""}), \
                patch("mediaflo.ui_remote.fetch_candidate", return_value="outcome"), patch.object(MainWindow, "batch_matched") as matched:
            viewer.useReview()
            self.assertFalse(viewer.state["review"]["open"])
            self.assertTrue(wait_until(lambda: matched.called))
        self.assertEqual(matched.call_args.args[0], [(self.window.items[0], found[0], "outcome")])
        self.assertEqual([message for message in messages if "RemoteSession.qml" in message], [])

    def test_batch_rename_previews_then_renames_on_disk(self):
        for item in self.window.items:
            self.window.item_baselines[id(item)] = self.window.item_state(item)
        items = [str(self.videos[1]), str(self.videos[0])]
        preview = self.window.remote_action({"action": "batch_rename_preview", "items": items, "pattern": "Show - S01E<Inc Nr:01>"})["preview"]
        self.assertTrue(preview["ready"], preview)
        self.assertEqual([(row["original"], row["target"]) for row in preview["rows"]],
                         [("Beta.mkv", "Show - S01E01.mkv"), ("Alpha.mkv", "Show - S01E02.mkv")])
        bad = self.window.remote_action({"action": "batch_rename_preview", "items": items, "pattern": "Show <Nope>"})["preview"]
        self.assertFalse(bad["ready"])
        self.assertIn("token", bad["problem"])
        (self.folder / "Taken.mkv").write_bytes(b"x")
        clash = self.window.remote_action({"action": "batch_rename_preview", "items": items[:1], "pattern": "Taken"})["preview"]
        self.assertIn("already exists", clash["problem"])

        with patch.object(QMessageBox, "information") as info, patch.object(QMessageBox, "warning") as warning:
            answer = self.window.remote_action({"action": "batch_rename", "items": items, "pattern": "Show - S01E<Inc Nr:01>", "step": 1})
            self.assertTrue(answer["ok"], answer)
            self.assertTrue(wait_until(lambda: (self.folder / "Show - S01E02.mkv").exists() and self.window.remote_state()["renamed"]
                                       and not self.window.jobs.active))
        info.assert_not_called()
        warning.assert_not_called()
        self.assertTrue((self.folder / "Show - S01E01.mkv").exists())
        self.assertFalse(self.videos[0].exists())
        renamed = self.window.remote_state()["renamed"]
        self.assertTrue(renamed["ok"], renamed)
        self.assertEqual(renamed["summary"], "Renamed 2 of 2 files.")
        # Recorded for Undo here, as Batch rename is.
        self.assertIn("Renamed 2 files", [batch.get("description") for batch in self.window.history.batches()])

    def test_remote_window_batch_renames_in_the_order_chosen(self):
        for item in self.window.items:
            self.window.item_baselines[id(item)] = self.window.item_state(item)
        viewer, messages = self.viewer()
        viewer.chooseAll(True)
        viewer.batchRename()
        self.assertTrue(wait_until(lambda: viewer.state["rename"]["problem"] != "" or viewer.state["rename"]["ready"]), viewer.state["rename"])
        viewer.setRenamePattern("Show - E<Inc Nr:01>")
        self.assertTrue(wait_until(lambda: viewer.state["rename"]["ready"]), viewer.state["rename"])
        self.assertEqual([(row["original"], row["target"]) for row in viewer.state["rename"]["rows"]],
                         [("Alpha.mkv", "Show - E01.mkv"), ("Beta.mkv", "Show - E02.mkv")])
        viewer.sortRename("original_desc")
        self.assertTrue(wait_until(lambda: viewer.state["rename"]["rows"][0]["target"] == "Show - E01.mkv"
                                   and viewer.state["rename"]["rows"][0]["original"] == "Beta.mkv"), viewer.state["rename"])
        viewer.selectRename(1)
        viewer.moveRename(-1)
        self.assertTrue(wait_until(lambda: viewer.state["rename"]["rows"][0]["original"] == "Alpha.mkv"
                                   and viewer.state["rename"]["rows"][0]["target"] == "Show - E01.mkv"), viewer.state["rename"])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            viewer.renameFiles()
        self.assertFalse(viewer.state["rename"]["open"])
        self.assertTrue(wait_until(lambda: (self.folder / "Show - E02.mkv").exists() and not self.window.jobs.active))
        self.assertTrue((self.folder / "Show - E01.mkv").exists())
        self.assertEqual([message for message in messages if "RemoteSession.qml" in message], [])

    def test_batch_rename_refuses_what_it_cannot_do(self):
        self.assertFalse(self.window.remote_action({"action": "batch_rename", "items": [], "pattern": "x"})["ok"])
        self.assertFalse(self.window.remote_action({"action": "batch_rename", "items": [str(self.videos[0])], "pattern": "x", "step": 0})["ok"])
        self.assertFalse(self.window.remote_action({"action": "batch_rename", "items": [str(self.videos[0])], "pattern": "a/b"})["ok"])
        self.assertTrue(self.videos[0].exists())

    def test_a_file_being_written_is_not_changed(self):
        with patch.object(type(self.window.jobs), "locked", return_value=True):
            answer = self.window.remote_action({"action": "file_rename", "item": str(self.videos[0]), "filename": "x.mkv"})
        self.assertFalse(answer["ok"])
        self.assertIn("being written", answer["message"])


class PluginTests(WindowCase):
    def setUp(self):
        super().setUp()
        import json
        self.plugin = self.folder / "plugin"
        self.plugin.mkdir()
        (self.plugin / "Example.qml").write_text(PLUGIN % self.videos[0].as_posix(), encoding="utf-8")
        (self.plugin / "plugin.json").write_text(json.dumps(dict(api=1, id="example", name="Example", entry="Example.qml",
                                                                 icon="video")), encoding="utf-8")
        self.settings.setValue("plugins/enabled", True)
        self.settings.setValue("plugins/folder", str(self.plugin))
        self.window.load_configured_plugin()

    def panel(self):
        return next(panel for panel in self.window.remote_state()["panels"] if panel["id"] == "example")

    def test_a_plugin_with_its_own_symbol_sends_the_drawing(self):
        import json
        self.assertEqual((self.panel()["icon"], self.panel()["symbol"]), ("video", ""))
        (self.plugin / "symbol.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" stroke="currentColor">'
                                                '<circle cx="8" cy="8" r="6"/></svg>', encoding="utf-8")
        (self.plugin / "plugin.json").write_text(json.dumps(dict(api=1, id="example", name="Example", entry="Example.qml",
                                                                 icon="video", symbol="symbol.svg")), encoding="utf-8")
        self.window.load_configured_plugin()
        panel = self.panel()
        self.assertEqual(panel["icon"], "plugin-example")
        self.assertIn('stroke="currentColor"', panel["symbol"])
        self.assertNotIn("COLOR", panel["symbol"])

    def test_a_plugin_is_started_then_shares_its_queue_settings_and_actions(self):
        self.assertEqual(self.panel()["open"], False)
        answer = self.window.remote_action({"action": "start_plugin", "plugin": "example"})
        self.assertTrue(answer["ok"], answer)
        panel = self.panel()
        self.assertTrue(panel["remote"])
        self.assertEqual(panel["summary"], "1 queued")
        self.assertEqual([(item["title"], item["progress"]) for item in panel["items"]], [("Alpha.mkv", 0.25)])
        self.assertEqual([(setting["key"], setting["value"]) for setting in panel["settings"]],
                         [("fast", False), ("preset", "1080"), ("folder", "/srv")])
        self.assertEqual([(action["key"], action["pick"], action["items"]) for action in panel["actions"]],
                         [("add", "files", False), ("remove", "", True), ("start", "", False)])

        def act(**request):
            return self.window.remote_action({"plugin": "example", **request})

        self.assertTrue(act(action="plugin_setting", key="fast", value=True)["ok"])
        self.assertTrue(act(action="plugin_setting", key="preset", value="4k")["ok"])
        self.assertFalse(act(action="plugin_setting", key="preset", value="8k")["ok"])
        self.assertFalse(act(action="plugin_setting", key="speed", value=1)["ok"])
        self.assertEqual([setting["value"] for setting in self.panel()["settings"]], [True, "4k", "/srv"])

        self.assertFalse(act(action="plugin_action", key="add", paths=["/not/here.mkv"])["ok"])
        self.assertFalse(act(action="plugin_action", key="add", paths=["relative.mkv"])["ok"])
        self.assertTrue(act(action="plugin_action", key="add", paths=[str(self.videos[1])])["ok"])
        self.assertEqual([item["title"] for item in self.panel()["items"]], ["Alpha.mkv", "Beta.mkv"])
        self.assertFalse(act(action="plugin_action", key="remove", items=["/unknown.mkv"])["ok"])
        self.assertTrue(act(action="plugin_action", key="remove", items=[self.videos[0].as_posix()])["ok"])
        self.assertEqual([item["title"] for item in self.panel()["items"]], ["Beta.mkv"])
        answer = act(action="plugin_action", key="start")
        self.assertEqual((answer["ok"], answer["message"]), (False, "Nothing to start yet."))

        listing = act(action="browse", path=str(self.folder), extensions=["mkv"])["listing"]
        self.assertEqual([entry["name"] for entry in listing["files"]], ["Alpha.mkv", "Beta.mkv"])
        self.assertIn("plugin", [entry["name"] for entry in listing["folders"]])
        self.assertFalse(act(action="browse", path=str(self.folder / "nothing"))["ok"])

    def test_plugins_cannot_be_controlled_once_turned_off(self):
        self.settings.setValue(remote.PLUGINS, False)
        self.assertEqual(self.window.remote_state()["panels"], [])
        for request in ({"action": "start_plugin"}, {"action": "plugin_action", "key": "add"},
                        {"action": "plugin_setting", "key": "fast", "value": True}, {"action": "browse", "path": str(self.folder)}):
            answer = self.window.remote_action({"plugin": "example", **request})
            self.assertFalse(answer["ok"])
            self.assertIn("turned off", answer["message"])
        self.assertNotIn(self.plugin.resolve(), self.window.plugin_dialogs)

    def test_remote_window_uses_a_plugin_there(self):
        server = remote.Server(self.window, self.window)
        server.code = "K7QM-2HXP-9RTD-4WVA"
        self.assertTrue(server.listen("127.0.0.1", 0), server.error())
        self.addCleanup(server.close)
        remote.save_sessions(self.settings, [{"name": "VM", "address": "127.0.0.1", "port": server.port(), "code": server.code}])
        viewer = RemoteWindow(self.window)
        self.addCleanup(lambda: viewer.client and viewer.client.close())
        self.addCleanup(viewer.deleteLater)
        self.assertTrue(wait_until(lambda: viewer.state["connected"]), viewer.state)
        self.assertEqual(viewer.state["panel"]["name"], "Example")
        self.assertFalse(viewer.state["panel"]["open"])

        viewer.startPlugin()
        self.assertTrue(wait_until(lambda: viewer.state["panel"]["remote"]), viewer.state)
        self.assertEqual([row["title"] for row in viewer.panel_rows.rows], ["Alpha.mkv"])
        remove = next(action for action in viewer.state["panel"]["actions"] if action["key"] == "remove")
        self.assertTrue(remove["needsItems"])

        viewer.changeSetting("fast", True)
        self.assertTrue(wait_until(lambda: viewer.state["panel"]["settings"][0]["value"] is True), viewer.state["panel"])

        (self.folder / "notes.txt").write_text("not a video")
        viewer.runPluginAction("add")
        self.assertTrue(viewer.state["picker"]["open"])
        viewer.browseTo(str(self.folder))
        self.assertTrue(wait_until(lambda: "Beta.mkv" in [row["name"] for row in viewer.picker_rows.rows]), viewer.picker_rows.rows)
        self.assertNotIn("notes.txt", [row["name"] for row in viewer.picker_rows.rows])
        viewer.togglePick(str(self.videos[1]))
        self.assertEqual(viewer.state["picker"]["chosenCount"], 1)
        viewer.usePicked()
        self.assertFalse(viewer.state["picker"]["open"])
        self.assertTrue(wait_until(lambda: len(viewer.panel_rows.rows) == 2), viewer.panel_rows.rows)

        viewer.togglePanelItem(self.videos[0].as_posix())
        self.assertFalse(next(action for action in viewer.state["panel"]["actions"] if action["key"] == "remove")["needsItems"])
        viewer.runPluginAction("remove")
        self.assertTrue(wait_until(lambda: [row["title"] for row in viewer.panel_rows.rows] == ["Beta.mkv"]), viewer.panel_rows.rows)
        self.assertEqual(viewer.state["noteLevel"], "ready")


    def test_a_plugins_own_folders_are_browsed_from_another_computer(self):
        self.window.remote_action({"action": "start_plugin", "plugin": "example"})
        refused = self.window.remote_action({"action": "plugin_browse", "plugin": "example", "key": "preset", "path": "/"})
        self.assertFalse(refused["ok"])
        answer = self.window.remote_action({"action": "plugin_browse", "plugin": "example", "key": "folder", "path": ""})
        self.assertTrue(answer["ok"], answer)
        listing = next(setting for setting in self.panel()["settings"] if setting["key"] == "folder")["listing"]
        self.assertEqual((listing["path"], listing["loading"]), ("/srv", False))
        self.assertEqual([folder["name"] for folder in listing["folders"]], ["Movies", "TV"])

    def test_remote_window_chooses_a_plugin_folder_by_browsing(self):
        server = remote.Server(self.window, self.window)
        server.code = "K7QM-2HXP-9RTD-4WVA"
        self.assertTrue(server.listen("127.0.0.1", 0), server.error())
        self.addCleanup(server.close)
        remote.save_sessions(self.settings, [{"name": "VM", "address": "127.0.0.1", "port": server.port(), "code": server.code}])
        self.window.remote_action({"action": "start_plugin", "plugin": "example"})
        viewer = RemoteWindow(self.window)
        self.addCleanup(lambda: viewer.client and viewer.client.close())
        self.addCleanup(viewer.deleteLater)
        self.assertTrue(wait_until(lambda: viewer.state["connected"] and viewer.state["panel"]["remote"]), viewer.state)

        viewer.browseSetting("folder")
        self.assertTrue(viewer.state["picker"]["open"])
        self.assertEqual(viewer.state["picker"]["places"], [])
        self.assertTrue(wait_until(lambda: [row["name"] for row in viewer.picker_rows.rows] == ["Movies", "TV"]), viewer.picker_rows.rows)
        viewer.browseTo("/srv/TV")
        self.assertTrue(wait_until(lambda: viewer.state["picker"]["path"] == "/srv/TV" and not viewer.picker_rows.rows),
                        viewer.state["picker"])
        viewer.usePicked()
        self.assertFalse(viewer.state["picker"]["open"])
        self.assertTrue(wait_until(lambda: next(setting["value"] for setting in viewer.state["panel"]["settings"]
                                                if setting["key"] == "folder") == "/srv/TV"), viewer.state["panel"]["settings"])


class PanelTests(unittest.TestCase):
    def test_keeps_a_plugins_browsable_folder_and_what_it_listed(self):
        panel = remote.clean_panel({"settings": [
            {"key": "folder", "type": "folder", "label": "Upload folder", "value": "/srv", "browse": True,
             "listing": {"path": "/srv", "parent": "/", "loading": "yes", "problem": "  ",
                         "folders": [{"name": "Movies", "path": "/srv/Movies"}, {"name": "no path"}, "junk"]}},
            {"key": "other", "type": "folder", "label": "Other", "value": 5, "listing": "not a listing"}]})
        folder, other = panel["settings"]
        self.assertEqual((folder["type"], folder["value"], folder["browse"]), ("folder", "/srv", True))
        self.assertEqual(folder["listing"], {"path": "/srv", "parent": "/", "folders": [{"name": "Movies", "path": "/srv/Movies"}],
                                             "more": False, "loading": False, "problem": ""})
        self.assertEqual((other["value"], other["browse"], other["listing"]), ("", False, None))
        self.assertEqual(remote.setting_value(folder, "/srv/TV"), "/srv/TV")
        self.assertIsNone(remote.setting_value(folder, 7))

    def test_keeps_only_what_a_plugin_may_describe(self):
        panel = remote.clean_panel({
            "summary": "  2 queued ",
            "items": [{"id": "a", "title": "A", "level": "neon", "progress": 2}, {"title": "no id"}, "junk"],
            "settings": [{"key": "Bad Key", "type": "switch", "label": "x"},
                         {"key": "speed", "type": "number", "label": "Speed", "value": 3.0, "minimum": 1, "maximum": 5},
                         {"key": "size", "type": "choice", "label": "Size", "value": 1080.0, "options": [{"value": 1080, "label": "1080p"}]},
                         {"key": "mode", "type": "slider", "label": "Mode"}],
            "actions": [{"key": "add", "label": "Add", "pick": "anything"}, {"key": "go", "label": "Go", "items": True}],
        })
        self.assertEqual(panel["summary"], "2 queued")
        self.assertEqual([(item["id"], item["level"], item["progress"]) for item in panel["items"]], [("a", "muted", -1)])
        self.assertEqual([(setting["key"], setting["value"]) for setting in panel["settings"]], [("speed", 3), ("size", "1080")])
        self.assertEqual([(action["key"], action["pick"], action["items"]) for action in panel["actions"]], [("add", "", False), ("go", "", True)])
        self.assertIsNone(remote.clean_panel("not a panel"))

        speed, size = panel["settings"]
        self.assertEqual(remote.setting_value(speed, 4), 4)
        self.assertIsNone(remote.setting_value(speed, 9))
        self.assertIsNone(remote.setting_value(speed, 2.5))
        self.assertEqual(remote.setting_value(size, "1080"), "1080")
        self.assertIsNone(remote.setting_value(size, "720"))

    def test_keeps_posters_and_details_within_their_limits(self):
        seen = []

        def images(path):
            seen.append(path)
            return "" if "outside" in path else "i" + "0" * 16

        panel = remote.clean_panel({
            "layout": "posters",
            "items": [{"id": "a", "title": "A", "image": "/data/a.jpg", "badge": "x" * 40, "percent": 74.6, "opens": True},
                      {"id": "b", "image": "/outside/b.jpg", "percent": 101, "opens": "yes"},
                      {"id": "c", "percent": True}],
            "details": {"id": "a", "title": "T" * 400, "text": "t" * 5000, "image": "/data/a.jpg", "backdrop": "/outside/x.jpg",
                        "badges": [{"label": f"b{number}", "level": "neon"} for number in range(10)],
                        "sections": [{"heading": "H", "facts": [{"label": "L", "value": "V", "badge": "B", "level": "good"}] * 20,
                                      "rows": [{"id": "r", "title": "R"}, {"id": "r"}, {"title": "no id"}]}] * 14,
                        "actions": [{"key": f"k{number}", "label": "Go", "pick": "files", "items": True} for number in range(10)]}},
            images)
        self.assertEqual(panel["layout"], "posters")
        a, b, c = panel["items"]
        self.assertEqual((a["image"], a["badge"], a["percent"], a["opens"]), ("i" + "0" * 16, "x" * 24, 74, True))
        self.assertEqual((b["image"], b["percent"], b["opens"]), ("", -1, False))
        self.assertEqual(c["percent"], -1)
        details = panel["details"]
        self.assertEqual((len(details["title"]), len(details["text"]), details["backdrop"]), (300, 4000, ""))
        self.assertEqual((len(details["badges"]), details["badges"][0]["level"]), (8, "muted"))
        self.assertEqual((len(details["sections"]), len(details["sections"][0]["facts"]), [row["id"] for row in details["sections"][0]["rows"]]),
                         (12, 16, ["r"]))
        self.assertEqual(len(details["actions"]), 8)
        self.assertNotIn("pick", details["actions"][0])
        self.assertNotIn("items", details["actions"][0])

    def test_without_the_new_keys_a_panel_is_a_list_and_images_are_dropped(self):
        panel = remote.clean_panel({"items": [{"id": "a", "image": "/data/a.jpg", "badge": "B"}], "details": "junk"})
        self.assertEqual((panel["layout"], panel["details"], panel["items"][0]["image"]), ("list", None, ""))
        self.assertEqual(remote.clean_panel({"layout": "carousel"})["layout"], "list")
        self.assertIsNone(remote.clean_details({"title": "no id"}))

    def test_an_image_must_be_a_small_picture_inside_the_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "data"
            (root / "sub").mkdir(parents=True)
            good = root / "sub" / "a.JPG"
            good.write_bytes(b"x")
            (root / "notes.txt").write_bytes(b"x")
            (Path(directory) / "other.png").write_bytes(b"x")
            big = root / "big.png"
            big.write_bytes(b"x")
            with big.open("r+b") as file:
                file.truncate(remote.MAX_IMAGE_BYTES + 1)
            link = root / "link.png"
            try:
                link.symlink_to(Path(directory) / "other.png")
            except OSError:
                link = root / "nolink.png"
            self.assertEqual(remote.image_file(str(good), root), good.resolve())
            for refused in (root / "notes.txt", Path(directory) / "other.png", big, link, root / "sub", root / "nothing.png",
                            root / ".." / "other.png", "relative.png", "", None, 5):
                self.assertIsNone(remote.image_file(str(refused) if refused is not None and not isinstance(refused, int) else refused, root), refused)

    def test_browses_a_folder_leaving_hidden_entries_out(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("b.mkv", "a.MKV", "notes.txt", ".hidden.mkv"):
                (root / name).write_bytes(b"x")
            (root / "Season 1").mkdir()
            (root / "$RECYCLE.BIN").mkdir()
            listing = remote.browse(folder, ["mkv"])
            self.assertEqual([entry["name"] for entry in listing["files"]], ["a.MKV", "b.mkv"])
            self.assertEqual([entry["name"] for entry in listing["folders"]], ["Season 1"])
            self.assertEqual(listing["parent"], str(root.parent))
            with self.assertRaises(OSError):
                remote.browse("relative/path")
            with self.assertRaises(OSError):
                remote.browse(str(root / "b.mkv"))


if __name__ == "__main__":
    unittest.main()


class WindowLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def viewer(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        owner = type("Owner", (), {})()
        owner.settings = QSettings(str(Path(directory.name) / "settings.ini"), QSettings.Format.IniFormat)
        viewer = RemoteWindow(owner)
        self.addCleanup(viewer.deleteLater)
        return viewer

    def test_plugins_keep_their_glyph_only_when_mediaflo_can_draw_it(self):
        viewer = self.viewer()
        self.assertEqual(viewer.panel_glyph({"icon": "video", "color": "#64748b"}), {"icon": "video", "color": "#64748b"})
        self.assertEqual(viewer.panel_glyph({"icon": "../evil.svg", "color": "red; x"}), {"icon": "", "color": ""})
        self.assertEqual(viewer.panel_glyph({}), {"icon": "", "color": ""})
        viewer.window.plugins = [type("Plugin", (), {"identifier": "spindle", "icon": "video", "color": "#64748b"})()]
        self.assertEqual(viewer.panel_glyph({"id": "spindle"}), {"icon": "video", "color": "#64748b"})
        self.assertEqual(viewer.panel_glyph({"id": "spindle", "color": "#123456"}), {"icon": "video", "color": "#123456"})

    def test_a_plugins_related_actions_share_a_menu_and_the_rest_wait_in_more(self):
        viewer = self.viewer()
        labels = ["Start", "Rip selected titles", "Rip main feature", "Rip all titles", "Read disc", "Look for drives",
                  "Open disc backup", "Open ISO image", "Choose where discs are saved"]
        panel = remote.clean_panel({"actions": [{"key": f"a{number}", "label": label, "primary": label == "Start",
                                                 "items": label == "Rip selected titles"} for number, label in enumerate(labels)]})
        viewer.panel_chosen = set()
        bar = viewer.panel_state({"id": "p", "name": "P", **panel})["actionBar"]
        self.assertEqual([(entry["label"], entry["menu"]) for entry in bar],
                         [("Start", False), ("Rip", True), ("Read disc", False), ("Look for drives", False), ("More", True)])
        self.assertEqual([action["label"] for action in bar[1]["actions"]], labels[1:4])
        self.assertEqual([action["label"] for action in bar[4]["actions"]], labels[6:])
        self.assertTrue(bar[1]["enabled"])

    def test_a_plugin_with_many_settings_does_not_push_the_automation_buttons_off_the_window(self):
        from PySide6.QtQuick import QQuickItem
        viewer = self.viewer()
        viewer.sessions, viewer.current, viewer.editing, viewer.adding = [{"name": "VM", "address": "vm", "port": 1, "code": ""}], 0, False, False
        settings = [{"key": f"s{number}", "type": "switch", "label": f"Setting {number}", "value": True, "enabled": True} for number in range(30)]
        viewer.received({"name": "VM", "version": "1", "automation": {"headline": "Next look at 18:29", "canRun": True},
                         "panels": [{"id": "p", "name": "Plugin", "open": True, "remote": True, "settings": settings,
                                     "actions": [], "items": []}]})
        viewer.resize(viewer.standard_size)
        viewer.show()
        for _ in range(10):
            QCoreApplication.processEvents()
        root = viewer.view.rootObject()
        run = root.findChild(QQuickItem, "remoteRun")
        bottom = run.mapToItem(root, 0, run.height()).y()
        self.assertTrue(run.isVisible())
        self.assertLessEqual(bottom, root.height())
        viewer.hide()

    def test_offers_the_window_sizes_plugin_windows_have(self):
        viewer = self.viewer()
        self.assertEqual([size["value"] for size in viewer.state["windowSizes"]], ["small", "standard", "large", "maximized", "fullScreen"])
        viewer.setWindowSize("small")
        self.assertEqual(viewer.state["windowSize"], "small")
        viewer.setWindowSize("standard")
        self.assertEqual(viewer.state["windowSize"], "standard")


class LocalNetworkTests(unittest.TestCase):
    """Remote access on the local network: HTTPS with this computer's own certificate, trusted by its fingerprint."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = QSettings(str(Path(directory.name) / "settings.ini"), QSettings.Format.IniFormat)

    def serve(self, code="K7QM-2HXP-9RTD-4WVA"):
        handler = Handler()
        server = remote.Server(handler)
        server.code, server.lan = code, True
        server.use_certificate(*remote.certificate(self.settings))
        self.assertTrue(server.listen("127.0.0.1", 0), server.error())
        self.addCleanup(server.close)
        return server, handler

    def client(self, server, code="K7QM-2HXP-9RTD-4WVA", **session):
        client = remote.Client({"name": "nas", "address": "127.0.0.1", "port": server.port(), "code": code, **session})
        # 127.0.0.1 stands in for a local network address here.
        client.secure = True
        self.addCleanup(lambda: (client.close(), QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)))
        answers = []
        client.stateReceived.connect(lambda state: answers.append(("state", state)))
        client.failed.connect(lambda problem: answers.append(("failed", problem)))
        client.actionFinished.connect(lambda ok, message: answers.append(("action", ok, message)))
        client.pinned.connect(lambda print_: answers.append(("pinned", print_)))
        return client, answers

    def test_local_network_computers_may_connect_only_when_it_is_on_and_only_over_https(self):
        for address in ("192.168.1.5", "10.0.0.2", "172.20.1.1", "::ffff:192.168.0.9", "fd12:3456::1"):
            self.assertFalse(remote.allowed_peer(address), address)
            self.assertTrue(remote.allowed_peer(address, lan=True), address)
            self.assertTrue(remote.needs_tls(address), address)
        for address in ("8.8.8.8", "172.32.0.1", "fe80::1%eth0", "nonsense"):
            self.assertFalse(remote.allowed_peer(address, lan=True), address)
        for address in ("100.101.1.2", "127.0.0.1", "::1"):
            self.assertTrue(remote.allowed_peer(address, lan=True), address)
            self.assertFalse(remote.needs_tls(address), address)
        # MediaFlo Remote uses HTTPS for local addresses and names, and plain HTTP over Tailscale, as before.
        self.assertEqual([remote.secure_host(host) for host in ("192.168.1.20", "[fd00::5]", "nas.local", "NAS.lan.", "100.64.0.1",
                                                                "media-server", "media-server.tail1234.ts.net")],
                         [True, True, True, True, False, False, False])

    def test_finds_this_computers_local_addresses_home_networks_first(self):
        from PySide6.QtNetwork import QHostAddress
        found = [QHostAddress(text) for text in ("127.0.0.1", "10.0.0.4", "100.81.191.87", "192.168.1.20", "169.254.3.3", "fd00::1")]
        with patch.object(remote.QNetworkInterface, "allAddresses", return_value=found):
            self.assertEqual(remote.lan_addresses(), ["192.168.1.20", "10.0.0.4"])

    def test_makes_its_certificate_once_and_the_link_carries_its_fingerprint(self):
        from urllib.parse import parse_qs, urlsplit
        pem, key = remote.certificate(self.settings)
        self.assertIn("BEGIN CERTIFICATE", pem)
        self.assertIn("PRIVATE KEY", key)
        self.assertEqual(remote.certificate(self.settings), (pem, key))
        print_ = remote.fingerprint(pem)
        self.assertRegex(print_, r"^[0-9a-f]{64}$")
        link = remote.pairing_link("nas", "", 47823, "K7QM-2HXP-9RTD-4WVA", "192.168.1.20", print_)
        values = {name: value[0] for name, value in parse_qs(urlsplit(link).query, keep_blank_values=True).items()}
        self.assertEqual(values, {"name": "nas", "host": "", "port": "47823", "code": "K7QM-2HXP-9RTD-4WVA", "lan": "192.168.1.20", "fp": print_})
        self.assertNotIn("lan=", remote.pairing_link("nas", "100.64.0.1", 47823, "K7QM-2HXP-9RTD-4WVA"))
        self.assertIsNotNone(remote.qr_matrix(link))

    def test_a_device_given_the_address_trusts_the_certificate_once_it_proves_it_knows_the_code(self):
        server, handler = self.serve()
        client, answers = self.client(server)
        client.fetch_state()
        client.send("run_automation")
        self.assertTrue(wait_until(lambda: len(answers) == 3), answers)
        self.assertEqual(answers[0], ("pinned", server.print))
        self.assertIn(("action", True, "said run_automation"), answers)
        self.assertEqual([answer[0] for answer in answers].count("state"), 1)
        self.assertEqual(client.session["fingerprint"], server.print)
        # Later connections trust only that certificate, with no hello.
        again, later = self.client(server, fingerprint=server.print)
        again.fetch_state()
        self.assertTrue(wait_until(lambda: later))
        self.assertEqual(later[0][0], "state")

    def test_a_computer_that_does_not_know_the_code_gets_no_code(self):
        server, handler = self.serve(code="AAAA-BBBB-CCCC-DDDD")
        client, answers = self.client(server)
        client.fetch_state()
        client.send("run_automation")
        self.assertTrue(wait_until(lambda: answers))
        QTest.qWait(200)
        self.assertEqual([answer[0] for answer in answers], ["failed"])
        self.assertIn("could not show", answers[0][1])
        self.assertNotIn("fingerprint", client.session)
        self.assertEqual(handler.requests, [])
        # Nor does one with another certificate than the one trusted.
        other, refused = self.client(server, code="AAAA-BBBB-CCCC-DDDD", fingerprint="0" * 64)
        other.fetch_state()
        self.assertTrue(wait_until(lambda: refused))
        self.assertEqual(refused[0][0], "failed")
        self.assertIn("different certificate", refused[0][1])
        self.assertEqual(handler.requests, [])

    def test_hello_answers_only_over_https(self):
        server, _handler = self.serve()
        nonce = "ab" * 16
        self.assertEqual(server.handle("GET", f"/api/v1/hello?nonce={nonce}", {}, b"", "192.168.1.5")[0], 400)
        status, answer = server.handle("GET", f"/api/v1/hello?nonce={nonce}", {}, b"", "192.168.1.5", True)
        self.assertEqual(status, 200)
        self.assertEqual(answer["proof"], remote.hello_proof("K7QM-2HXP-9RTD-4WVA", nonce, server.print))
        self.assertEqual(server.handle("GET", "/api/v1/hello?nonce=short", {}, b"", "192.168.1.5", True)[0], 400)

    def test_plain_http_still_works_over_the_tailnet_with_local_access_on(self):
        server, _handler = self.serve()
        client = remote.Client({"name": "vm", "address": "127.0.0.1", "port": server.port(), "code": "K7QM-2HXP-9RTD-4WVA"})
        self.addCleanup(lambda: (client.close(), QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)))
        states = []
        client.stateReceived.connect(states.append)
        client.fetch_state()
        self.assertTrue(wait_until(lambda: states))

    def test_says_how_to_let_the_local_network_through_ufw(self):
        self.assertEqual(remote.linux_firewall_command(47823, ["172.31.32.0/20"]), "sudo ufw allow from 172.31.32.0/20 to any port 47823 proto tcp")
        self.assertIn("192.168.1.0/24", remote.linux_firewall_command(47823, []))
        self.assertTrue(all(re.fullmatch(r"[0-9.]+/[0-9]+", network) for network in remote.lan_networks()))

    def test_the_firewall_rule_takes_in_the_local_subnet_when_asked(self):
        self.assertIn("remoteip=100.64.0.0/10,LocalSubnet", remote.firewall_command(47823, lan=True))
        self.assertTrue(remote.firewall_command(47823).endswith("remoteip=100.64.0.0/10"))
        self.assertTrue(remote.firewall_command(47823, lan=True, tailscale=False).endswith("remoteip=LocalSubnet"))

    def test_tailscale_and_the_local_network_are_each_their_own_way_in(self):
        # Over the local network alone, computers on the tailnet are refused; this computer always gets in.
        self.assertFalse(remote.allowed_peer("100.101.1.2", lan=True, tailscale=False))
        self.assertTrue(remote.allowed_peer("192.168.1.5", lan=True, tailscale=False))
        self.assertTrue(remote.allowed_peer("127.0.0.1", lan=True, tailscale=False))
        self.assertTrue(remote.allowed_peer("100.101.1.2"))
        self.assertFalse(remote.allowed_peer("192.168.1.5"))
        # Sharing is on with either way; a setup from before 1.19.8 keeps Tailscale on.
        from PySide6.QtCore import QSettings
        settings = QSettings(str(Path(tempfile.mkdtemp()) / "s.ini"), QSettings.Format.IniFormat)
        settings.setValue(remote.ENABLED, True)
        self.assertEqual((remote.options(settings).tailscale, remote.options(settings).sharing), (True, True))
        remote.save_options(settings, True, 47823, "K7QM-2HXP-9RTD-4WVA", lan=True, tailscale=False)
        shared = remote.options(settings)
        self.assertEqual((shared.sharing, shared.lan, shared.tailscale), (True, True, False))
        remote.save_options(settings, True, 47823, "K7QM-2HXP-9RTD-4WVA", lan=False, tailscale=False)
        self.assertFalse(remote.options(settings).sharing)

    def test_saved_computers_keep_their_trusted_certificate(self):
        remote.save_sessions(self.settings, [{"name": "nas", "address": "192.168.1.20", "port": 47823, "code": "X", "fingerprint": "a" * 64},
                                             {"name": "vm", "address": "vm", "port": 47823, "code": "X", "fingerprint": "not hex"}])
        self.assertEqual([session.get("fingerprint") for session in remote.load_sessions(self.settings)], ["a" * 64, None])


class SecretTests(unittest.TestCase):
    """Pairing codes and the certificate's key are kept in the keyring, as the metadata keys are."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = QSettings(str(Path(directory.name) / "settings.ini"), QSettings.Format.IniFormat)
        self.ring = {}

        class Ring:
            def get_password(_self, service, account):
                return self.ring.get((service, account))

            def set_password(_self, service, account, value):
                self.ring[(service, account)] = value

            def delete_password(_self, service, account):
                self.ring.pop((service, account), None)

        patcher = patch("mediaflo.keystore._keyring", return_value=Ring())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_pairing_code_and_certificate_key_go_in_the_keyring(self):
        remote.save_options(self.settings, True, 47823, "K7QM-2HXP-9RTD-4WVA", lan=True)
        self.assertEqual(self.settings.value(remote.CODE, ""), "")
        self.assertEqual(self.ring[("MediaFlo", "remote-pairing-code")], "K7QM-2HXP-9RTD-4WVA")
        self.assertEqual(remote.options(self.settings).code, "K7QM-2HXP-9RTD-4WVA")
        pem, key = remote.certificate(self.settings)
        self.assertEqual(self.settings.value(remote.CERTIFICATE_KEY, ""), "")
        self.assertEqual(self.ring[("MediaFlo", "remote-certificate-key")], key)
        self.assertEqual(remote.certificate(self.settings), (pem, key))

    def test_a_code_left_in_settings_from_before_moves_into_the_keyring(self):
        self.settings.setValue(remote.CODE, "AAAA-BBBB-CCCC-DDDD")
        self.assertEqual(remote.options(self.settings).code, "AAAA-BBBB-CCCC-DDDD")
        self.assertEqual(self.settings.value(remote.CODE, ""), "")
        self.assertEqual(self.ring[("MediaFlo", "remote-pairing-code")], "AAAA-BBBB-CCCC-DDDD")

    def test_other_computers_codes_go_in_the_keyring(self):
        remote.save_sessions(self.settings, [{"name": "nas", "address": "192.168.1.20", "port": 47823, "code": "X1"}])
        self.assertNotIn("X1", self.settings.value(remote.SESSIONS, ""))
        self.assertEqual(remote.load_sessions(self.settings)[0]["code"], "X1")
        # A list saved by an earlier MediaFlo still has its codes in it.
        self.settings.setValue(remote.SESSIONS, json.dumps([{"name": "vm", "address": "vm", "port": 47823, "code": "OLD"}]))
        self.ring.clear()
        self.assertEqual(remote.load_sessions(self.settings)[0]["code"], "OLD")


class ScrollingTests(unittest.TestCase):
    """The MediaFlo Remote window scrolls like the rest of MediaFlo, and keeps its place as it is asked again."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_lists_change_in_place_instead_of_starting_over(self):
        from mediaflo.quick import RowModel
        model = RowModel(("key", "label"))
        model.set_rows([{"key": "a", "label": "Changed 1 minute ago"}, {"key": "b", "label": "Waiting"}])
        events = []
        model.modelReset.connect(lambda: events.append("reset"))
        model.dataChanged.connect(lambda first, last, roles: events.append(("changed", first.row(), list(roles))))
        model.rowsInserted.connect(lambda _parent, first, last: events.append(("added", first, last)))
        model.rowsRemoved.connect(lambda _parent, first, last: events.append(("removed", first, last)))
        model.sync_rows([{"key": "a", "label": "Changed 2 minutes ago"}, {"key": "b", "label": "Waiting"}, {"key": "c", "label": "New"}])
        model.sync_rows([{"key": "a", "label": "Changed 2 minutes ago"}])
        self.assertEqual(events, [("changed", 0, [int(Qt.ItemDataRole.UserRole) + 1]), ("added", 2, 2), ("removed", 1, 2)])
        self.assertEqual(model.rows, [{"key": "a", "label": "Changed 2 minutes ago"}])

    def test_every_list_scrolls_a_useful_distance_per_wheel_notch(self):
        text = (Path(remote.__file__).parent / "assets" / "qml" / "RemoteSession.qml").read_text(encoding="utf-8")
        scrollers = len(re.findall(r"^\s*(?:Flickable|ListView) \{", text, re.M))
        self.assertEqual(len(re.findall(r"FastWheel \{ flickable: \w+ \}", text)), scrollers)


class AddressTests(unittest.TestCase):
    def test_finds_only_this_computers_tailscale_ipv4_addresses(self):
        from PySide6.QtNetwork import QHostAddress
        found = [QHostAddress(text) for text in ("127.0.0.1", "192.168.1.20", "100.81.191.87", "fd7a:115c:a1e0::1", "::1")]
        with patch.object(remote.QNetworkInterface, "allAddresses", return_value=found):
            self.assertEqual(remote.tailscale_addresses(), ["100.81.191.87"])
        self.assertIsInstance(remote.tailscale_addresses(), list)


class FirewallTests(unittest.TestCase):
    def test_lets_only_the_tailnet_reach_the_chosen_port_after_asking_windows(self):
        shell = type("Shell", (), {})()
        calls = []
        shell.ShellExecuteW = lambda *args: calls.append(args) or 42
        windll = type("Windll", (), {"shell32": shell})()
        with patch.object(remote.sys, "platform", "win32"), patch("ctypes.windll", windll, create=True):
            self.assertTrue(remote.allow_through_firewall(50000))
        [(_, verb, program, command, _, _)] = calls
        self.assertEqual((verb, program), ("runas", "cmd.exe"))
        self.assertIn('delete rule name="MediaFlo Remote access"', command)
        self.assertIn("localport=50000 remoteip=100.64.0.0/10", command)
        self.assertIn("dir=in action=allow protocol=TCP", command)
        with patch.object(remote.sys, "platform", "linux"):
            self.assertFalse(remote.allow_through_firewall(50000))


RICH = """import QtQuick
Item {
    property var opened: ""
    property string last: ""
    readonly property var remoteDescription: ({
        summary: last,
        layout: "posters",
        items: [
            { id: "m1", title: "Arrival", detail: "2016", status: "1 missing", level: "warning", image: "%(poster)s", badge: "4K HDR", percent: 83, opens: true },
            { id: "m2", title: "Elsewhere", image: "%(outside)s", percent: 250, opens: false }
        ],
        settings: [],
        actions: [{ key: "refresh", label: "Refresh", items: true }],
        details: opened === "" ? null : {
            id: opened, title: "Arrival (2016)", subtitle: "Movie · 74 GiB", image: "%(poster)s", backdrop: "%(backdrop)s",
            text: "A linguist is recruited.", badges: [{ label: "4K HDR", level: "info" }],
            sections: [{ heading: "Video", facts: [{ label: "Video", value: "2160p", badge: "Fast start", level: "good" }],
                         rows: [{ id: "s1", title: "Season 1", detail: "10 episodes", status: "1 missing", level: "warning" }] }],
            actions: [{ key: "fix", label: "Fix it", confirm: "Really?" }, { key: "off", label: "Off", enabled: false }]
        }
    })
    onRemoteDescriptionChanged: transcoder.setRemote(remoteDescription)
    Component.onCompleted: transcoder.setRemote(remoteDescription)
    Connections {
        target: transcoder
        function onChanged() { handleRemote(transcoder.state.remoteRequest) }
    }
    property int handled: 0
    function handleRemote(request) {
        if (!request || request.serial <= handled)
            return
        handled = request.serial
        last = request.kind + ":" + request.key + ":" + request.value + ":" + request.items.join(",") + ":" + (transcoder.state.remoteRich === true)
        if (request.kind === "details")
            opened = request.value
        transcoder.remoteDone(request.serial, true, "")
    }
}
"""


class RichPluginTests(WindowCase):
    """Posters and details pages in a plugin's panel."""

    def setUp(self):
        super().setUp()
        from PySide6.QtGui import QColor, QImage, QPainter
        from mediaflo import appsettings
        self.data = appsettings.state_root() / "plugin-data" / "rich"
        self.data.mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: [path.unlink() for path in self.data.glob("*")])
        self.paths = {}
        for name, size in (("poster.png", (400, 600)), ("backdrop.jpg", (1600, 900))):
            image = QImage(*size, QImage.Format.Format_RGB32)
            image.fill(QColor("#2b4a73"))
            painter = QPainter(image)
            painter.fillRect(0, size[1] // 2, size[0], size[1] - size[1] // 2, QColor("#c2703d"))
            painter.end()
            self.assertTrue(image.save(str(self.data / name)))
            self.paths[name] = (self.data / name).as_posix()
        self.outside = self.folder / "outside.png"
        image.save(str(self.outside))
        self.plugin = self.folder / "plugin"
        self.plugin.mkdir()
        (self.plugin / "Rich.qml").write_text(RICH % {"poster": self.paths["poster.png"], "backdrop": self.paths["backdrop.jpg"],
                                                       "outside": self.outside.as_posix()}, encoding="utf-8")
        (self.plugin / "plugin.json").write_text(json.dumps(dict(api=1, id="rich", name="Rich", entry="Rich.qml", icon="video")), encoding="utf-8")
        self.settings.setValue("plugins/enabled", True)
        self.settings.setValue("plugins/folder", str(self.plugin))
        self.window.load_configured_plugin()
        self.assertTrue(self.window.remote_action({"action": "start_plugin", "plugin": "rich"})["ok"])

    def panel(self):
        return next(panel for panel in self.window.remote_state()["panels"] if panel["id"] == "rich")

    def act(self, **request):
        return self.window.remote_action({"plugin": "rich", **request})

    def test_the_state_says_pictures_are_offered_and_the_panel_keeps_the_new_keys(self):
        self.assertIs(self.window.remote_state()["pluginImages"], True)
        panel = self.panel()
        self.assertEqual(panel["layout"], "posters")
        first, second = panel["items"]
        self.assertTrue(re.fullmatch(r"i[0-9a-f]{16}", first["image"]), first)
        self.assertNotIn(self.data.as_posix(), json.dumps(panel))
        self.assertEqual((first["badge"], first["percent"], first["opens"]), ("4K HDR", 83, True))
        self.assertEqual((second["image"], second["percent"], second["opens"]), ("", -1, False))
        self.assertIsNone(panel["details"])

    def test_a_picture_is_sent_by_its_token_and_only_known_tokens(self):
        token = self.panel()["items"][0]["image"]
        answer = self.act(action="plugin_image", image=token)
        self.assertTrue(answer["ok"], answer)
        self.assertTrue(answer["image"].startswith("data:image/jpeg;base64,"))
        large = self.act(action="plugin_image", image=token, size="large")
        self.assertTrue(large["ok"])
        self.assertGreater(len(large["image"]), len(answer["image"]))
        for refused in (self.act(action="plugin_image", image="i0000000000000000"), self.act(action="plugin_image", image=str(self.outside)),
                        self.act(action="plugin_image"), self.window.remote_action({"action": "plugin_image", "plugin": "nobody", "image": token})):
            self.assertFalse(refused["ok"])
            self.assertTrue(refused["error"])
        # The file is gone, or no longer the one the token was made for.
        Path(self.paths["poster.png"]).write_bytes(b"not the same")
        self.assertFalse(self.act(action="plugin_image", image=token)["ok"])
        Path(self.paths["poster.png"]).unlink()
        self.assertFalse(self.act(action="plugin_image", image=token)["ok"])

    def test_a_token_stands_for_one_plugins_files(self):
        token = self.panel()["items"][0]["image"]
        dialog = next(iter(self.window.plugin_dialogs.values()))
        self.assertIsNotNone(dialog.remote_image(token))
        self.assertIsNone(dialog.remote_image(remote.image_token(self.outside)))
        self.assertEqual(dialog.remote_image_token(str(self.outside)), "")
        self.assertEqual(dialog.remote_image_token(str(self.data / ".." / ".." / "x.png")), "")

    def test_details_are_asked_for_and_their_actions_taken_with_their_id(self):
        answer = self.act(action="plugin_details", item="m1")
        self.assertTrue(answer["ok"], answer)
        details = answer["details"]
        self.assertEqual((details["id"], details["title"], details["subtitle"]), ("m1", "Arrival (2016)", "Movie · 74 GiB"))
        self.assertTrue(details["image"].startswith("i") and details["backdrop"].startswith("i"))
        self.assertEqual(details["badges"], [{"label": "4K HDR", "level": "info"}])
        self.assertEqual(details["sections"][0]["facts"][0]["badge"], "Fast start")
        self.assertEqual(details["sections"][0]["rows"][0]["id"], "s1")
        self.assertEqual([action["key"] for action in details["actions"]], ["fix", "off"])
        self.assertEqual(self.panel()["summary"], "details::m1:m1:true")
        self.assertEqual(self.panel()["details"]["id"], "m1")

        self.assertTrue(self.act(action="plugin_action", key="fix", items=["m1"])["ok"])
        self.assertEqual(self.panel()["summary"], "action:fix:undefined:m1:true")
        self.assertTrue(self.act(action="plugin_action", key="fix", items=["s1", "m1", "other"])["ok"])
        self.assertEqual(self.panel()["summary"], "action:fix:undefined:s1,m1:true")
        self.assertFalse(self.act(action="plugin_action", key="off", items=["m1"])["ok"])
        self.assertFalse(self.act(action="plugin_action", key="nothing", items=["m1"])["ok"])
        # A picture's token from the page works like the panel's.
        self.assertTrue(self.act(action="plugin_image", image=details["backdrop"], size="large")["ok"])

    def test_only_items_that_open_have_a_page(self):
        for item in ("m2", "nobody", None):
            answer = self.act(action="plugin_details", item=item)
            self.assertFalse(answer["ok"])
            self.assertIsNone(answer["details"] if "details" in answer else None)
        self.assertIsNone(self.panel()["details"])

    def test_nothing_is_shown_once_plugins_are_not_shared(self):
        token = self.panel()["items"][0]["image"]
        self.settings.setValue(remote.PLUGINS, False)
        for request in ({"action": "plugin_image", "image": token}, {"action": "plugin_details", "item": "m1"}):
            answer = self.act(**request)
            self.assertFalse(answer["ok"])
            self.assertIn("turned off", answer["message"])

    def test_the_remote_window_shows_posters_and_a_details_page(self):
        from PySide6.QtQuick import QQuickItem
        server = remote.Server(self.window, self.window)
        server.code = "K7QM-2HXP-9RTD-4WVA"
        self.assertTrue(server.listen("127.0.0.1", 0), server.error())
        self.addCleanup(server.close)
        remote.save_sessions(self.settings, [{"name": "VM", "address": "127.0.0.1", "port": server.port(), "code": server.code}])
        viewer = RemoteWindow(self.window)
        self.addCleanup(lambda: viewer.client and viewer.client.close())
        self.addCleanup(viewer.deleteLater)
        messages = []
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
        previous = qInstallMessageHandler(lambda kind, _context, message: messages.append(message) if kind != QtMsgType.QtDebugMsg else None)
        self.addCleanup(qInstallMessageHandler, previous)
        self.assertTrue(wait_until(lambda: viewer.state["connected"] and viewer.state["panel"]["remote"]), viewer.state)
        viewer.resize(viewer.standard_size)
        viewer.show()
        self.assertTrue(viewer.state["panel"]["posters"])
        self.assertEqual([(row["title"], row["badge"], row["percent"], row["opens"]) for row in viewer.panel_rows.rows],
                         [("Arrival", "4K HDR", 83, True), ("Elsewhere", "", -1, False)])
        token = viewer.panel_rows.rows[0]["image"]
        self.assertTrue(wait_until(lambda: token in viewer.pictures), viewer.picture_urls)
        viewer.view.rootObject().setProperty("page", 2)
        QCoreApplication.processEvents()
        grid = viewer.view.rootObject().findChild(QQuickItem, "remotePosterGrid")
        self.assertTrue(grid.isVisible())

        viewer.tileClicked("m2")
        self.assertFalse(viewer.state["details"]["open"])
        viewer.tileClicked("m1")
        self.assertTrue(wait_until(lambda: viewer.state["details"]["open"] and not viewer.state["details"]["loading"]), viewer.state["details"])
        details = viewer.state["details"]
        self.assertEqual((details["title"], details["sections"][0]["rows"][0]["title"]), ("Arrival (2016)", "Season 1"))
        self.assertTrue(wait_until(lambda: details["backdrop"] and "L" + details["backdrop"] in viewer.pictures), viewer.picture_urls)
        page = viewer.view.rootObject().findChild(QQuickItem, "remoteDetailsPage")
        self.assertTrue(page.isVisible())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as asked:
            viewer.runDetailsAction("fix")
            self.assertEqual(asked.call_count, 1)
        self.assertTrue(self.window.remote_state() and "action:fix" not in self.panel()["summary"])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            viewer.runDetailsAction("fix")
        self.assertTrue(wait_until(lambda: self.panel()["summary"].startswith("details")), self.panel()["summary"])
        viewer.closeDetails()
        self.assertFalse(viewer.state["details"]["open"])
        viewer.hide()
        QCoreApplication.processEvents()
        # Layout rearrangement notes of the window's header, which the window already gives offscreen, are not new.
        self.assertEqual([message for message in messages if "recursive rearrange" not in message], [])
        self.assertEqual([message for message in messages if "RemotePosters" in message or "RemoteDetails" in message], [])

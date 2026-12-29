from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo import plugin_idle, plugin_upload, remote
from mediaflo.ui import MainWindow

PLAIN = "import QtQuick\nItem { objectName: 'plain' }\n"
LISTENER = """import QtQuick
Item {
    objectName: 'listener'
    property var seen: []
    Connections {
        target: transcoder
        function onHostEvent(name, details) { seen = seen.concat([name]) }
    }
}
"""
PANEL = """import QtQuick
Item {
    objectName: 'panel'
    Component.onCompleted: transcoder.setRemote({summary: "Hello", items: [], settings: [], actions: [{key: "go", label: "Go"}]})
}
"""
CODE = "K7QM-2HXP-9RTD-4WVA"


def pump(rounds=5):
    for _ in range(rounds):
        QApplication.processEvents()


class IdleCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        settings = QSettings(str(self.root / "settings.ini"), QSettings.Format.IniFormat)
        with patch("mediaflo.ui.QSettings", return_value=settings):
            self.window = MainWindow()
        self.settings = self.window.settings
        self.addCleanup(self.close_window)
        self.settings.setValue("plugins/enabled", True)
        self.settings.setValue("plugins/folder", str(self.root))
        self.folders = {}

    def close_window(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.close()
        self.window.deleteLater()

    def add(self, name, qml=PLAIN, **manifest):
        folder = self.root / name
        folder.mkdir()
        (folder / f"{name}.qml").write_text(qml, encoding="utf-8")
        (folder / "plugin.json").write_text(json.dumps(dict(api=1, id=name, name=name.title(), entry=f"{name}.qml",
                                                            **manifest)), encoding="utf-8")
        self.window.load_configured_plugin()
        self.folders[name] = next(plugin for plugin in self.window.plugins if plugin.identifier == name).entry.parent
        return self.folders[name]

    def hidden(self, name, qml=PLAIN, **manifest):
        """The plugin's window made hidden, as send_files or a watch folder makes it, and idle for long enough."""
        folder = self.add(name, qml, **manifest)
        dialog = self.window.plugin_window(folder)
        pump()
        dialog.last_active = plugin_idle.clock() - plugin_idle.IDLE_SECONDS - 1
        return folder, dialog

    def age(self):
        """Every window idle for long enough, as after ten quiet minutes."""
        for dialog in self.window.plugin_dialogs.values():
            dialog.last_active = plugin_idle.clock() - plugin_idle.IDLE_SECONDS - 1

    def loaded(self, folder):
        return folder in self.window.plugin_dialogs


class UnloadTests(IdleCase):
    def test_a_hidden_idle_window_is_closed_after_the_idle_time_and_made_again_on_demand(self):
        folder, dialog = self.hidden("alpha")
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "")
        self.assertEqual(self.window.unload_idle_plugins(), 1)
        self.assertFalse(self.loaded(folder))
        pump()
        plugin = self.window.plugins[0]
        self.assertTrue(self.window.open_plugin(plugin))
        self.assertTrue(self.loaded(folder))
        self.assertIsNot(self.window.plugin_dialogs[folder], dialog)
        self.assertTrue(self.window.plugin_dialogs[folder].isVisible())

    def test_a_window_is_kept_until_it_has_been_idle_that_long(self):
        folder = self.add("alpha")
        dialog = self.window.plugin_window(folder)
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "not idle long enough")
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        now = dialog.last_active
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog, now + plugin_idle.IDLE_SECONDS - 1), "not idle long enough")
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog, now + plugin_idle.IDLE_SECONDS + 1), "")

    def test_the_time_is_counted_from_when_the_window_was_hidden(self):
        folder, dialog = self.hidden("alpha")
        dialog.show()
        pump()
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "visible")
        dialog.hide()
        pump()
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "not idle long enough")
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        self.assertTrue(self.loaded(folder))

    def test_a_window_the_user_can_see_is_never_unloaded(self):
        folder, dialog = self.hidden("alpha")
        dialog.show()
        pump()
        dialog.last_active = float("-inf")  # long ago, however recently the machine started
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        self.assertTrue(self.loaded(folder))
        dialog.showMinimized()
        pump()
        dialog.last_active = float("-inf")  # long ago, however recently the machine started
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        dialog.close_for_shutdown()

    def test_a_window_that_is_busy_has_files_or_work_is_kept(self):
        folder, dialog = self.hidden("alpha")
        for values, then in (({"busy": True}, {"busy": False}), ({"inputs": [{"path": "/a.mkv"}]}, {"inputs": []}),
                             ({"pluginActivity": "Uploading"}, {"pluginActivity": ""}), ({"scanning": True}, {"scanning": False})):
            dialog.set_state(**values)
            dialog.last_active = float("-inf")  # long ago, however recently the machine started
            self.assertEqual(self.window.unload_idle_plugins(), 0, values)
            self.assertTrue(self.loaded(folder), values)
            # Its idle time starts again when the work ends, not when it began.
            self.assertGreater(dialog.last_active, 1.0)
            dialog.set_state(**then)
            dialog.last_active = float("-inf")  # long ago, however recently the machine started
        self.assertEqual(self.window.unload_idle_plugins(), 1)

    def test_a_plugin_with_background_activity_is_kept(self):
        folder, dialog = self.hidden("alpha")
        with patch.dict(plugin_upload._ACTIVITY, {"alpha": ("Alpha", "Uploading")}):
            self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "background activity")
            self.assertEqual(self.window.unload_idle_plugins(), 0)
        dialog.last_active = float("-inf")  # long ago, however recently the machine started
        self.assertEqual(self.window.unload_idle_plugins(), 1)

    def test_a_window_waiting_for_its_update_is_kept(self):
        folder, dialog = self.hidden("alpha")
        self.window.pending_plugin_reloads.add(folder)
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "reload pending")
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        self.window.pending_plugin_reloads.clear()
        dialog.last_active = float("-inf")  # long ago, however recently the machine started
        self.assertEqual(self.window.unload_idle_plugins(), 1)

    def test_keep_plugins_turns_unloading_off(self):
        folder, dialog = self.hidden("alpha")
        with patch.dict(os.environ, {"MEDIAFLO_KEEP_PLUGINS": "1"}):
            self.assertEqual(self.window.unload_idle_plugins(), 0)
        self.assertTrue(self.loaded(folder))
        with patch.dict(os.environ, {"MEDIAFLO_KEEP_PLUGINS": "0"}):
            self.assertEqual(self.window.unload_idle_plugins(), 1)

    def test_the_check_runs_by_timer_only_while_a_plugin_window_exists(self):
        self.assertFalse(self.window.plugin_idle_timer.isActive())
        folder, dialog = self.hidden("alpha")
        self.assertTrue(self.window.plugin_idle_timer.isActive())
        self.window.plugin_idle_timer.timeout.emit()
        self.assertFalse(self.loaded(folder))
        self.assertFalse(self.window.plugin_idle_timer.isActive())

    def test_the_idle_time_is_ten_minutes(self):
        self.assertEqual(plugin_idle.IDLE_SECONDS, 600)
        self.assertEqual(plugin_idle.REMOTE_SECONDS, 600)


class EventTests(IdleCase):
    def seen(self, dialog):
        value = dialog.view.rootObject().property("seen")
        value = value.toVariant() if hasattr(value, "toVariant") else value
        return list(value)

    def test_a_window_that_handles_host_events_is_kept_and_still_gets_them(self):
        folder, dialog = self.hidden("heard", LISTENER)
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "host events")
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        self.window.broadcast_plugin_event("filesAdded", {"count": 1, "paths": ["/a.mkv"]})
        pump()
        self.assertEqual(self.seen(dialog), ["filesAdded"])

    def test_events_reach_a_window_made_again_and_a_loaded_one_beside_an_unloaded_one(self):
        quiet, _ = self.hidden("quiet")
        heard, listener = self.hidden("heard", LISTENER)
        self.age()
        self.assertEqual(self.window.unload_idle_plugins(), 1)
        self.assertFalse(self.loaded(quiet))
        self.window.broadcast_plugin_event("filesAdded", {"count": 1, "paths": ["/a.mkv"]})
        pump()
        self.assertEqual(self.seen(listener), ["filesAdded"])
        self.window.plugin_window(quiet)
        again = self.window.plugin_window(heard)
        self.assertIs(again, listener)
        self.assertTrue(self.loaded(quiet))


class OpenAgainTests(IdleCase):
    def test_files_sent_by_another_plugin_open_an_unloaded_plugin_again(self):
        folder, dialog = self.hidden("alpha", receives=True)
        sender = self.window.plugins[0]
        other = self.add("beta")
        self.window.plugin_window(other)
        self.settings.setValue("plugins/isolated", False)
        self.settings.setValue("plugins/alpha/accepts_files", True)
        self.age()
        self.assertEqual(self.window.unload_idle_plugins(), 2)
        self.assertFalse(self.loaded(folder))
        beta = next(plugin for plugin in self.window.plugins if plugin.identifier == "beta")
        self.assertTrue(self.window.send_plugin_files(beta, "alpha", ["/videos/a.mkv"]))
        again = self.window.plugin_dialogs[folder]
        self.assertIsNot(again, dialog)
        self.assertEqual(again.state["receivedFiles"]["paths"], ["/videos/a.mkv"])
        self.assertFalse(again.isVisible())
        self.assertIsNotNone(sender)

    def test_the_launcher_open_plugin_id_and_launch_plugin_open_it_again(self):
        folder, dialog = self.hidden("alpha", app=True, tray=True)
        self.window.unload_idle_plugins()
        self.assertFalse(self.loaded(folder))
        self.assertTrue(self.window.open_plugin_id("alpha"))
        self.assertTrue(self.window.plugin_dialogs[folder].isVisible())
        self.window.plugin_dialogs[folder].hide()
        self.window.plugin_dialogs[folder].last_active = float("-inf")  # long ago, however recently the machine started
        self.window.unload_idle_plugins()
        self.assertFalse(self.loaded(folder))
        self.assertTrue(self.window.launch_plugin("alpha"))
        self.assertTrue(self.window.plugin_dialogs[folder].isVisible())
        self.window.plugin_dialogs[folder].close_for_shutdown()


class RemoteTests(IdleCase):
    def setUp(self):
        super().setUp()
        remote.save_options(self.settings, True, 0, CODE, True, False)
        self.folder, self.dialog = self.hidden("panel", PANEL)
        pump()

    def panel(self):
        return next(panel for panel in self.window.remote_state()["panels"] if panel["id"] == "panel")

    def test_start_plugin_opens_an_unloaded_plugin_again_and_its_panel_returns(self):
        self.assertIsNotNone(self.dialog.remote_panel)
        self.assertEqual(self.window.unload_idle_plugins(), 1)
        self.assertEqual((self.panel()["open"], self.panel()["remote"]), (False, False))
        answer = self.window.remote_action({"action": "start_plugin", "plugin": "panel"})
        self.assertTrue(answer["ok"], answer)
        pump()
        self.assertEqual((self.panel()["open"], self.panel()["remote"], self.panel()["summary"]), (True, True, "Hello"))

    def test_a_plugin_with_a_remote_panel_stays_while_a_remote_client_is_recent_then_goes(self):
        self.assertIsNone(self.window.__dict__.get("remote_client_at"))
        server = remote.Server(self.window, self.window)
        server.code = CODE
        status, _ = server.handle("GET", "/api/v1/state", {"authorization": f"Bearer {CODE}"}, b"", "127.0.0.1")
        self.assertEqual(status, 200)
        seen = self.window.remote_client_at
        self.assertEqual(plugin_idle.keep_reason(self.window, self.dialog, seen + 5), "remote client")
        self.assertEqual(self.window.unload_idle_plugins(), 0)
        self.assertEqual(plugin_idle.keep_reason(self.window, self.dialog, seen + plugin_idle.REMOTE_SECONDS + 1), "")
        with patch.object(plugin_idle, "clock", return_value=seen + plugin_idle.REMOTE_SECONDS + 1):
            self.assertEqual(self.window.unload_idle_plugins(), 1)

    def test_a_wrong_code_does_not_count_as_a_client(self):
        server = remote.Server(self.window, self.window)
        server.code = CODE
        status, _ = server.handle("GET", "/api/v1/state", {"authorization": "Bearer WRONG"}, b"", "127.0.0.1")
        self.assertEqual(status, 401)
        self.assertIsNone(self.window.__dict__.get("remote_client_at"))

    def test_a_panel_is_not_kept_when_sharing_plugins_is_off(self):
        self.window.remote_client_seen()
        self.assertEqual(plugin_idle.keep_reason(self.window, self.dialog), "remote client")
        remote.save_options(self.settings, True, 0, CODE, False, False)
        self.assertEqual(plugin_idle.keep_reason(self.window, self.dialog), "")

    def test_a_plugin_without_a_panel_is_not_kept_for_a_remote_client(self):
        folder, dialog = self.hidden("plain")
        self.window.remote_client_seen()
        self.assertIsNone(dialog.remote_panel)
        self.assertEqual(plugin_idle.keep_reason(self.window, dialog), "")

    def test_a_remote_request_counts_as_activity(self):
        before = self.dialog.last_active = float("-inf")  # long ago, however recently the machine started
        self.dialog.remote_request({"action": "go", "paths": [], "items": []})
        self.assertGreater(self.dialog.last_active, before)


if __name__ == "__main__":
    unittest.main()

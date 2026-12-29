import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Windows runs these on its real platform, so a window has a real handle and taskbar button.
if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from mediaflo import instance, plugin_apps, plugin_upload
from mediaflo.__main__ import launch_request
from mediaflo.plugins import load_plugin

LOGO = ('<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128">'
        '<rect width="128" height="128" rx="24" fill="#3a7"/></svg>')


def make_plugin(root, **fields):
    (root / "Main.qml").write_text("import QtQuick\nItem {}\n")
    (root / "logo.svg").write_text(LOGO)
    manifest = {"api": 1, "id": "encoder", "name": "Encoder", "entry": "Main.qml", "logo": "logo.svg", **fields}
    (root / "plugin.json").write_text(json.dumps(manifest))
    return load_plugin(root)


class PluginAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        (self.folder / "plugin").mkdir()
        patcher = patch.dict(os.environ, {"XDG_DATA_HOME": str(self.folder / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)
        state = patch("mediaflo.appsettings.state_root", return_value=self.folder / "state")
        state.start()
        self.addCleanup(state.stop)

    def test_an_app_plugin_must_also_keep_mediaflo_in_the_tray(self):
        self.assertTrue(make_plugin(self.folder / "plugin", tray=True, app=True).app)
        with self.assertRaises(ValueError):
            make_plugin(self.folder / "plugin", app=True)
        self.assertFalse(make_plugin(self.folder / "plugin").app)

    def test_linux_launcher_opens_the_plugin_with_its_own_name_and_logo(self):
        plugin = make_plugin(self.folder / "plugin", tray=True, app=True)
        self.assertFalse(plugin_apps.added(plugin, "linux"))
        plugin_apps.set_added(plugin, True, "linux")
        entry = self.folder / "data" / "applications" / "mediaflo-plugin-encoder.desktop"
        self.assertTrue(plugin_apps.added(plugin, "linux"))
        lines = entry.read_text().splitlines()
        self.assertIn("Name=Encoder", lines)
        self.assertIn(plugin_apps.MARKER, lines)
        self.assertEqual(shlex.split(next(line for line in lines if line.startswith("Exec="))[5:])[-2:], ["--plugin", "encoder"])
        icon = Path(next(line for line in lines if line.startswith("Icon="))[5:])
        self.assertEqual((icon.parent, icon.suffix), (self.folder / "state" / "app-icons", ".png"))
        self.assertTrue(icon.is_file())
        plugin_apps.set_added(plugin, False, "linux")
        self.assertFalse(entry.exists())

    @unittest.skipUnless(sys.platform == "win32", "Windows Start menu")
    def test_windows_shortcut_opens_the_plugin(self):
        plugin = make_plugin(self.folder / "plugin", tray=True, app=True)
        with patch.dict(os.environ, {"APPDATA": str(self.folder / "roaming")}):
            plugin_apps.set_added(plugin, True)
            shortcut = self.folder / "roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Encoder.lnk"
            self.assertTrue(shortcut.is_file() and plugin_apps.added(plugin))
            self.assertTrue((self.folder / "state" / "app-icons" / "encoder.ico").is_file())
            from mediaflo import windows_identity

            self.assertEqual(windows_identity.shortcut_app_id(shortcut), "MediaFlo.Plugin.encoder")
            target, arguments, _folder, icon, _identity = windows_identity.read_shortcut(shortcut)
            self.assertEqual(Path(target).name.lower(), Path(plugin_apps.command("encoder")[0]).name.lower())
            self.assertTrue(arguments.endswith("--plugin encoder"))
            self.assertEqual(Path(icon).name, "encoder.ico")
            # Starting MediaFlo refreshes the shortcut; one that is already right is left untouched.
            written = shortcut.stat().st_mtime_ns
            plugin_apps.refresh([plugin])
            self.assertEqual(shortcut.stat().st_mtime_ns, written)
            plugin_apps.set_added(plugin, False)
            self.assertFalse(shortcut.exists())

    @unittest.skipUnless(sys.platform == "win32", "Windows taskbar")
    def test_a_window_can_have_its_own_taskbar_identity(self):
        from PySide6.QtWidgets import QWidget
        from mediaflo import windows_identity

        window = QWidget()
        self.addCleanup(window.close)
        window.show()
        windows_identity.set_window(window.winId(), "MediaFlo.Plugin.encoder", "Encoder",
                                    subprocess.list2cmdline([sys.executable, "-m", "mediaflo", "--plugin", "encoder"]))
        self.assertEqual(windows_identity.window_app_id(window.winId()), "MediaFlo.Plugin.encoder")
        windows_identity.set_window(window.winId(), "")
        self.assertEqual(windows_identity.window_app_id(window.winId()), "")

    def test_an_app_entry_mediaflo_did_not_write_is_left_alone(self):
        plugin = make_plugin(self.folder / "plugin", tray=True, app=True)
        entry = plugin_apps.entry_path(plugin, "linux")
        entry.parent.mkdir(parents=True)
        entry.write_text("[Desktop Entry]\nName=Someone else's\n")
        with self.assertRaises(OSError):
            plugin_apps.set_added(plugin, False, "linux")
        self.assertTrue(entry.exists())

    def test_renameflo_is_a_tool_entry_with_its_own_name_icon_and_command(self):
        tool = plugin_apps.renameflo()
        self.assertEqual((tool.name, tool.identifier), ("RenameFlo", "renameflo"))
        self.assertEqual(plugin_apps.command("renameflo", "--tool")[-2:], ["--tool", "renameflo"])
        self.assertFalse(plugin_apps.added(tool, "linux"))
        plugin_apps.set_added(tool, True, "linux")
        entry = plugin_apps.entry_path(tool, "linux")
        self.assertEqual(entry.name, "mediaflo-tool-renameflo.desktop")
        text = entry.read_text()
        self.assertIn("Name=RenameFlo\n", text)
        self.assertIn('"--tool" "renameflo"', text)
        self.assertIn("X-MediaFlo-Tool=renameflo", text)
        self.assertNotIn("--plugin", text)
        self.assertTrue((self.folder / "state" / "app-icons" / "renameflo.png").is_file())
        text = text.replace("Name=RenameFlo", "Name=Old")
        entry.write_text(text)
        plugin_apps.refresh([], "linux")
        self.assertIn("Name=RenameFlo\n", entry.read_text())
        plugin_apps.set_added(tool, False, "linux")
        self.assertFalse(entry.exists())
        from mediaflo import windows_identity
        self.assertEqual(windows_identity.app_id(tool), "MediaFlo.Tool.renameflo")
        self.assertEqual(windows_identity.app_id(make_plugin(self.folder / "plugin", tray=True, app=True)), "MediaFlo.Plugin.encoder")
        self.assertEqual(plugin_apps.entry_path(tool, "win32").name, "RenameFlo.lnk")

    def test_launch_arguments(self):
        self.assertEqual(launch_request(["--tool", "renameflo"]), {"tool": "renameflo"})
        self.assertEqual(launch_request(["--tool"]), {})
        self.assertEqual(launch_request(["--plugin", "encoder"]), {"plugin": "encoder"})
        self.assertEqual(launch_request(["--tray"]), {"tray": True})
        self.assertEqual(launch_request([]), {})

    def test_a_second_launch_hands_its_request_to_the_running_mediaflo(self):
        name = f"mediaflo-test-{os.getpid()}"
        self.assertFalse(instance.hand_off({"plugin": "encoder"}, name, timeout=200))
        listener = instance.Listener(name=name)
        self.assertTrue(listener.listen())
        received = []
        listener.requested.connect(received.append)
        loop = QEventLoop()
        listener.requested.connect(lambda _request: loop.quit())
        code = ("import os, sys; os.environ['QT_QPA_PLATFORM'] = 'offscreen'; from mediaflo import instance; "
                f"sys.exit(0 if instance.hand_off({{'plugin': 'encoder'}}, {name!r}) else 3)")
        second = subprocess.Popen([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1])
        self.addCleanup(second.wait, 10)
        QTimer.singleShot(10_000, loop.quit)
        loop.exec()
        self.assertEqual(received, [{"plugin": "encoder"}])
        while second.poll() is None:
            self.app.processEvents()
        self.assertEqual(second.returncode, 0)
        listener.server.close()

    def test_background_progress_is_a_fraction_or_unknown(self):
        host = plugin_upload.UploadHost.__new__(plugin_upload.UploadHost)
        host.identifier, host.name = "uploader", "Uploader"
        self.addCleanup(host.activity, "")
        host.activity("Uploading 2 files · 40 MB/s", 0.4256)
        self.assertEqual(plugin_upload.background_progress()["uploader"], 0.426)
        host.activity("Uploading 2 files · 41 MB/s", 7)
        self.assertNotIn("uploader", plugin_upload.background_progress())
        host.activity("")
        self.assertNotIn("uploader", plugin_upload.background_activity())


if __name__ == "__main__":
    unittest.main()

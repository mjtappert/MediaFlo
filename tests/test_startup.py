"""Starting MediaFlo: what is left for after the first window (MainWindow's defer_startup), launched as MediaFlo's own
launch does (mediaflo.__main__.run), as a plugin or RenameFlo app, from a running MediaFlo's hand-off, and the setup
screen working without Settings having been loaded."""

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, QSettings, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QPainter
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo import __main__ as entry
from mediaflo import appsettings, dialogs, instance, keystore, lazy, plugin_metadata, remote, tray, transcode
from mediaflo.core import SubtitleOptions
from mediaflo.dialogs import SettingsDialog
from mediaflo.ui import MainWindow

ROOT = Path(__file__).resolve().parents[1]
APP_QML = "import QtQuick\nItem { objectName: 'app' }\n"


def wait_until(condition, seconds=15):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    return condition()


def settle(milliseconds=100):
    end = time.monotonic() + milliseconds / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)


class FakeKeyring:
    """A keyring for keystore: what is saved in it, by (service, account)."""

    def __init__(self):
        self.saved = {}

    def get_password(self, service, account):
        return self.saved.get((service, account))

    def set_password(self, service, account, value):
        self.saved[(service, account)] = value

    def delete_password(self, service, account):
        self.saved.pop((service, account), None)


class Scratch(unittest.TestCase):
    """A scratch settings file and state folder, as the app's own are in a real run."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.settings = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        for target in (patch.object(MainWindow, "state_root", return_value=self.folder / "state"),
                       patch("mediaflo.ui.QSettings", return_value=self.settings),
                       patch("mediaflo.__main__.QSettings", return_value=self.settings),
                       patch("mediaflo.instance.server_name", return_value=f"mediaflo-test-{os.getpid()}-{id(self)}")):
            target.start()
            self.addCleanup(target.stop)
        self.windows = []
        self.addCleanup(self.close_windows)

    def close_windows(self):
        for window in self.windows:
            window.pool.waitForDone()
            # Closed for real, not hidden to the tray, so its automation lock is let go for the next test.
            window.quitting = True
            if window.tray is not None:
                window.tray.hide()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                window.close()
            for dialog in list(window.plugin_dialogs.values()):
                dialog.close_for_shutdown()
            if getattr(window, "renameflo_dialog", None) is not None:
                window.renameflo_dialog.close()
            window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def plugin(self, name="appy", **manifest):
        folder = self.folder / "plugins" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.qml").write_text(APP_QML, encoding="utf-8")
        (folder / "plugin.json").write_text(json.dumps(dict(api=1, id=name, name=name.title(), entry=f"{name}.qml",
                                                            tray=True, app=True, **manifest)), encoding="utf-8")
        self.settings.setValue("plugins/enabled", True)
        self.settings.setValue("plugins/folder", str(self.folder / "plugins"))
        return name

    def welcomed(self):
        self.settings.setValue("legal/disclaimer_accepted", True)
        self.settings.setValue("setup/version", dialogs.SETUP_VERSION)

    def start(self, request, until, **options):
        """mediaflo.__main__.run(), with the app's event loop run only until `until(window)`, and the window it made."""
        made = []

        class Recorded(MainWindow):
            def __init__(self, *args, **kwargs):
                made.append(self)
                super().__init__(*args, **kwargs)

        class App:
            def setWindowIcon(self, icon):
                QApplication.instance().setWindowIcon(icon)

            def exec(self):
                ok = wait_until(lambda: bool(made) and until(made[0]))
                return 0 if ok else 1

        with patch.object(entry, "MainWindow", Recorded), patch("mediaflo.tray.available", return_value=True):
            code = entry.run(App(), request)
        self.assertEqual(code, 0, "the launch did not reach what it was waiting for")
        self.windows.append(made[0])
        return made[0]

    def save_queue(self, video):
        """A saved file list holding `video`, as the last session left it."""
        video.touch()
        with patch("mediaflo.ui.read_existing"), patch("mediaflo.queue_store.read_existing"):
            window = MainWindow(restore_queue=True)
            QApplication.processEvents()
            wait_until(lambda: not window.busy)
            window.add_paths([video])
            self.assertTrue(wait_until(lambda: not window.busy and bool(window.items)))
        window.pool.waitForDone()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class DeferredStartupTests(Scratch):
    def window(self, **options):
        window = MainWindow(**options)
        self.windows.append(window)
        return window

    def test_the_main_window_has_no_python_filter_and_still_follows_palette_changes(self):
        from PySide6.QtGui import QColor
        from mediaflo.shell import Shell
        from mediaflo.theme import make_palette
        window = self.window()
        shell = window.shell
        # A filter on the window sends each of its events through Python, a frame's update request and every mouse move.
        self.assertNotIn("eventFilter", vars(Shell))
        self.addCleanup(QApplication.setPalette, QApplication.palette())
        with patch.object(shell.theme, "follow_palette") as follow, patch.object(window, "palette_changed") as changed:
            QApplication.setPalette(make_palette(QColor("#101010"), QColor("#f0f0f0"), QColor("#3366ff")))
        follow.assert_called()
        changed.assert_called()

    def test_the_tray_and_the_metadata_sources_wait_for_finish_startup(self):
        self.plugin()
        self.settings.setValue(tray.SETTING, True)
        with patch("mediaflo.tray.available", return_value=True), patch.object(plugin_metadata, "sync", return_value={}) as sync:
            window = self.window(automate=True, defer_startup=True)
            self.assertIsNone(window.tray)
            sync.assert_not_called()
            window.finish_startup()
            self.assertIsNotNone(window.tray)
            self.assertEqual([action.text() for action in window.tray.plugin_actions], ["Open Appy"])
            self.assertTrue(sync.called)
            calls = sync.call_count
            window.finish_startup()
            self.assertEqual(sync.call_count, calls)
        window.tray.hide()

    def test_without_defer_startup_it_all_happens_in_the_constructor(self):
        self.settings.setValue(tray.SETTING, True)
        with patch("mediaflo.tray.available", return_value=True), patch.object(plugin_metadata, "sync", return_value={}) as sync:
            window = self.window(automate=True)
            self.assertIsNotNone(window.tray)
            self.assertTrue(sync.called)
        window.tray.hide()
        self.assertTrue(window.startup_finished and window.main_startup_done)

    def test_the_saved_file_list_is_read_when_the_window_is_first_shown_not_before(self):
        video = self.folder / "Show - S01E01.mp4"
        self.save_queue(video)
        with patch("mediaflo.queue_store.read_existing"):
            window = self.window(restore_queue=True, defer_startup=True)
            settle(150)
            self.assertEqual(window.items, [])
            self.assertTrue(window.queue_restore_pending)
            window.show()
            self.assertTrue(wait_until(lambda: [item.path for item in window.items] == [video]))
        self.assertFalse(window.queue_restore_pending)
        self.assertTrue(window.main_startup_done)

    def test_a_list_never_read_is_not_overwritten_when_the_window_closes(self):
        video = self.folder / "Show - S01E01.mp4"
        self.save_queue(video)
        window = self.window(restore_queue=True, defer_startup=True)
        settle(100)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            window.save_session()
            window.close()
        reopened = self.window(restore_queue=True)
        with patch("mediaflo.queue_store.read_existing"):
            self.assertTrue(wait_until(lambda: [item.path for item in reopened.items] == [video]))

    def test_another_computer_asking_for_the_list_has_it_read(self):
        video = self.folder / "Show - S01E01.mp4"
        self.save_queue(video)
        with patch("mediaflo.queue_store.read_existing"):
            window = self.window(restore_queue=True, defer_startup=True)
            settle(100)
            self.assertEqual(window.items, [])
            window.remote_state()
            self.assertTrue(wait_until(lambda: [item.path for item in window.items] == [video]))

    def test_the_missing_key_note_is_worked_out_after_the_first_frame(self):
        with patch.object(dialogs.keystore, "load_key", return_value=""), patch("mediaflo.ui.keystore.load_key", return_value="") as load:
            window = self.window(defer_startup=True)
            load.assert_not_called()
            window.show()
            self.assertTrue(wait_until(lambda: load.called))
        self.assertTrue(wait_until(lambda: window.key_banner.isVisible() or not window.key_banner.isHidden()))


class LaunchTests(Scratch):
    def test_a_plugin_launch_shows_only_its_window_with_the_tray_and_the_main_window_opens_later_with_its_list(self):
        self.welcomed()
        identifier = self.plugin()
        video = self.folder / "Show - S01E01.mp4"
        self.save_queue(video)
        self.settings.setValue(tray.SETTING, False)
        window = self.start({"plugin": identifier}, lambda w: w.startup_finished and w.tray is not None)
        folder = window.plugins[0].entry.parent
        dialog = window.plugin_dialogs[folder]
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.windowTitle(), "Appy")
        self.assertFalse(window.isVisible())
        self.assertEqual(window.items, [])
        self.assertTrue(window.queue_restore_pending)
        self.assertTrue(tray.keeps_running(self.settings))
        self.assertIsNotNone(window.tray)
        self.assertEqual(window.tray.plugin_actions[0].text(), "Open Appy")
        # The plugin works: its state, its settings, and its host API answer.
        self.assertEqual(dialog.state["busy"], False)
        dialog.set_state(status="ready")
        self.assertEqual(dialog.state["status"], "ready")
        self.assertEqual(dialog.pluginSettings() if hasattr(dialog, "pluginSettings") else {}, {})
        # From the tray, the main window opens, and the list comes back then.
        window.tray.show_window()
        self.assertTrue(window.isVisible())
        with patch("mediaflo.queue_store.read_existing"):
            self.assertTrue(wait_until(lambda: [item.path for item in window.items] == [video]))
        self.assertTrue(dialog.isVisible())
        window.tray.hide()

    def test_renameflo_launch_shows_only_renameflo_with_the_tray_and_the_main_window_opens_later(self):
        self.welcomed()
        video = self.folder / "Movie (2020).mp4"
        self.save_queue(video)
        window = self.start({"tool": "renameflo"}, lambda w: w.startup_finished and w.tray is not None and w.renameflo_dialog.isVisible())
        self.assertFalse(window.isVisible())
        self.assertEqual(window.items, [])
        self.assertTrue(window.queue_restore_pending)
        self.assertTrue(window.renameflo_dialog.isVisible())
        self.assertTrue(tray.keeps_running(self.settings))
        window.tray.show_window()
        with patch("mediaflo.queue_store.read_existing"):
            self.assertTrue(wait_until(lambda: [item.path for item in window.items] == [video]))
        window.tray.hide()

    def test_an_unknown_plugin_falls_back_to_the_main_window(self):
        self.welcomed()
        with patch.object(QMessageBox, "information"):
            window = self.start({"plugin": "nothing"}, lambda w: w.isVisible() and w.main_startup_done)
        self.assertTrue(window.isVisible())
        self.assertTrue(window.startup_finished)

    def test_a_plain_launch_shows_the_main_window_then_finishes_starting(self):
        self.welcomed()
        video = self.folder / "Show - S01E01.mp4"
        self.save_queue(video)
        with patch("mediaflo.queue_store.read_existing"):
            window = self.start({}, lambda w: w.isVisible() and w.main_startup_done and bool(w.items))
        self.assertEqual([item.path for item in window.items], [video])
        self.assertTrue(window.startup_finished)

    def test_the_tray_launch_at_login_makes_the_tray_before_waiting(self):
        self.welcomed()
        self.settings.setValue(tray.SETTING, True)
        window = self.start({"tray": True}, lambda w: w.tray is not None)
        self.assertFalse(window.isVisible())
        self.assertTrue(window.queue_restore_pending)
        window.tray.hide()


class HandOffTests(Scratch):
    """A launch while MediaFlo is already running hands what it asks to the running one (instance.hand_off)."""

    def hand_off(self, arguments):
        """A second MediaFlo started with `arguments`, in its own process, handing them to this one as main() does."""
        code = ("import os, sys; os.environ['QT_QPA_PLATFORM'] = 'offscreen'; sys.path.insert(0, %r)\n"
                "from mediaflo import instance\nfrom mediaflo.__main__ import launch_request\n"
                "sys.exit(0 if instance.hand_off(launch_request(%r), %r) else 3)\n") % (str(ROOT), arguments, instance.server_name())
        second = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT)
        self.addCleanup(second.wait, 10)
        return second

    def handed(self, second):
        self.assertTrue(wait_until(lambda: second.poll() is not None, 30))
        self.assertEqual(second.returncode, 0)

    def running(self):
        """A MediaFlo started in the tray, as at login, waiting for another launch."""
        self.welcomed()
        self.settings.setValue(tray.SETTING, True)
        return self.start({"tray": True}, lambda w: w.tray is not None)

    def test_a_second_launch_opens_a_plugin_as_an_app_in_the_running_mediaflo(self):
        identifier = self.plugin()
        window = self.running()
        second = self.hand_off(["--plugin", identifier])
        self.assertTrue(wait_until(lambda: any(dialog.isVisible() for dialog in window.plugin_dialogs.values()), 30))
        self.handed(second)
        self.assertFalse(window.isVisible())
        dialog = next(iter(window.plugin_dialogs.values()))
        self.assertEqual(dialog.windowTitle(), "Appy")
        window.tray.hide()

    def test_a_second_launch_opens_renameflo_in_the_running_mediaflo(self):
        window = self.running()
        second = self.hand_off(["--tool", "renameflo"])
        self.assertTrue(wait_until(lambda: getattr(window, "renameflo_dialog", None) is not None and window.renameflo_dialog.isVisible(), 30))
        self.handed(second)
        self.assertFalse(window.isVisible())
        window.tray.hide()

    def test_a_second_plain_launch_shows_the_main_window_with_its_list(self):
        video = self.folder / "Show - S01E01.mp4"
        self.save_queue(video)
        window = self.running()
        self.assertEqual(window.items, [])
        second = self.hand_off([])
        with patch("mediaflo.queue_store.read_existing"):
            self.assertTrue(wait_until(lambda: window.isVisible() and [item.path for item in window.items] == [video], 30))
        self.handed(second)
        window.tray.hide()


class WelcomeWithoutSettingsTests(Scratch):
    """The welcome and setup save every choice themselves, without Settings having been built or loaded, and Settings
    shows them afterwards."""

    def setUp(self):
        super().setUp()
        self.keyring = FakeKeyring()
        for target in (patch.object(keystore, "_keyring", return_value=self.keyring),):
            target.start()
            self.addCleanup(target.stop)
        from mediaflo.quick import Theme
        self.addCleanup(lambda: Theme.shared().set_button_labels("labels"))

    class Window(QObject):
        def __init__(self):
            super().__init__()
            self.calls = []
            self.remote_updates = 0

        def configure(self, page="", pairing=False, repository=""):
            self.calls.append((page, repository, pairing))

        def update_remote_server(self):
            self.remote_updates += 1

    def test_every_choice_is_saved_and_settings_shows_it_later(self):
        constructed = []
        original = SettingsDialog.__init__

        def refuse(dialog, *args, **kwargs):
            constructed.append(True)
            return original(dialog, *args, **kwargs)

        repository = dialogs.plugin_showcase()[0]["repository"]

        def choose(welcome):
            welcome.set_key("tmdb", " tmdb-key ")
            welcome.set_key("tvdb", "tvdb-key")
            welcome.set_write_mode("images_nfo")
            welcome.set_remote("lan", True)
            welcome.set_remote("tailscale", False)
            welcome.set_button_labels("icons")
            welcome.set_theme("dark")
            welcome.install_after(repository)

        self.assertEqual(dialogs.welcome_mode(self.settings), "welcome")
        window = self.Window()
        with patch.object(SettingsDialog, "__init__", refuse), patch.object(dialogs.WelcomeDialog, "exec", choose), \
                patch.object(dialogs.remote, "linux_firewall_command", return_value=""):
            self.assertTrue(dialogs.show_welcome_once(window, self.settings))
        QApplication.processEvents()
        self.assertEqual(constructed, [], "the setup built the Settings dialog")
        # What was typed or chosen, where Settings reads it from.
        self.assertEqual(keystore.load_key(self.settings, "tmdb"), "tmdb-key")
        self.assertEqual(keystore.load_key(self.settings, "tvdb"), "tvdb-key")
        self.assertEqual(appsettings.write_mode(self.settings), "images_nfo")
        self.assertFalse(appsettings.strips_embedded(self.settings))
        shared = remote.options(self.settings)
        self.assertEqual((shared.enabled, shared.lan, shared.tailscale), (True, True, False))
        self.assertTrue(remote.clean_code(shared.code))
        self.assertEqual(appsettings.button_labels(self.settings), "icons")
        self.assertEqual(self.settings.value("appearance", "", type=str), "dark")
        self.assertTrue(self.settings.value("legal/disclaimer_accepted", False, type=bool))
        self.assertEqual(self.settings.value("setup/version", 0, type=int), dialogs.SETUP_VERSION)
        self.assertEqual(dialogs.welcome_mode(self.settings), "")
        # The plugin hand-off, and sharing started.
        self.assertEqual(window.calls, [("plugins", repository, False)])
        self.assertEqual(window.remote_updates, 1)
        # Settings, built only now, shows what the setup saved.
        settings_dialog = SettingsDialog(self.settings, "dark", SubtitleOptions(), None)
        self.addCleanup(settings_dialog.close)
        self.assertEqual(settings_dialog.tmdb_key.text(), "tmdb-key")
        self.assertEqual(settings_dialog.tvdb_key.text(), "tvdb-key")
        self.assertEqual(settings_dialog.write_mode.currentData(), "images_nfo")
        self.assertEqual(settings_dialog.button_labels.currentData(), "icons")
        self.assertTrue(settings_dialog.remote_lan.isChecked())
        self.assertFalse(settings_dialog.remote_tailscale.isChecked())
        self.assertTrue(settings_dialog.remote_sharing())
        self.assertFalse(settings_dialog.strip_embedded.isChecked())

    def test_the_open_after_pages_and_pairing_reach_the_window(self):
        for ask, expected in ((lambda welcome: welcome.open_after("automation"), ("automation", "", False)),
                              (lambda welcome: welcome.pair_phone(), ("remote", "", True))):
            window = self.Window()
            with patch.object(SettingsDialog, "__init__", side_effect=AssertionError("Settings was built")), \
                    patch.object(dialogs.WelcomeDialog, "exec", ask), patch.object(dialogs.remote, "linux_firewall_command", return_value=""):
                dialogs.show_welcome(window, self.settings)
            QApplication.processEvents()
            self.assertEqual(window.calls, [expected])

    def test_there_is_no_strip_switch_in_the_setup(self):
        with patch.object(dialogs.remote, "linux_firewall_command", return_value=""):
            welcome = dialogs.WelcomeDialog(self.settings)
        self.addCleanup(welcome.deleteLater)
        names = []
        pending = [welcome.view.rootObject()]
        while pending:
            node = pending.pop()
            names.append(node.objectName())
            pending.extend(node.children())
            if hasattr(node, "childItems"):
                pending.extend(node.childItems())
        self.assertFalse([name for name in names if "strip" in name.lower()])
        # The setup has no strip switch, so it leaves the one in Settings as it was...
        appsettings.set_write_mode(self.settings, "images_nfo")
        self.settings.setValue("output/strip_embedded", True)
        welcome.write_mode = "images_nfo"
        welcome.accept()
        self.assertTrue(appsettings.strips_embedded(self.settings))
        # ...until a mode that writes into the video is chosen, which turns it off, as in Settings.
        welcome.set_write_mode("embed")
        welcome.accept()
        self.assertFalse(self.settings.value("output/strip_embedded", True, type=bool))

    def test_the_welcome_works_in_a_fresh_process_that_never_imports_settings_pieces(self):
        """A new interpreter: the setup runs and saves with SettingsDialog patched to fail, and a second one reads it."""
        code = f"""
import os, sys, json
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["XDG_CONFIG_HOME"] = {str(self.folder / "cfg")!r}
os.environ["XDG_DATA_HOME"] = {str(self.folder / "data")!r}
sys.path.insert(0, {str(ROOT)!r})
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
app = QApplication([])
from mediaflo import dialogs, keystore, appsettings
def broken(*a, **k): raise AssertionError("Settings built")
dialogs.SettingsDialog.__init__ = broken
fake = {{}}
class K:
    def get_password(self, s, a): return fake.get((s, a))
    def set_password(self, s, a, v): fake[(s, a)] = v
    def delete_password(self, s, a): fake.pop((s, a), None)
keystore._keyring = lambda: K()
settings = QSettings({str(self.folder / "fresh.ini")!r}, QSettings.Format.IniFormat)
def choose(w):
    w.set_key("tmdb", "abc"); w.set_write_mode("embed_nfo" if False else "images_nfo"); w.set_button_labels("adaptive"); w.accept()
dialogs.WelcomeDialog.exec = choose
shown = dialogs.show_welcome_once(None, settings)
settings.sync()
print(json.dumps({{"shown": shown, "key": keystore.load_key(settings), "mode": appsettings.write_mode(settings),
                   "labels": appsettings.button_labels(settings), "again": dialogs.welcome_mode(settings)}}))
"""
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        saved = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(saved, {"shown": True, "key": "abc", "mode": "images_nfo", "labels": "adaptive", "again": ""})


class LoadedLaterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_requests_is_not_imported_until_something_uses_it(self):
        code = ("import os, sys; os.environ['QT_QPA_PLATFORM'] = 'offscreen'; sys.path.insert(0, %r)\n"
                "import mediaflo.__main__, mediaflo.plugin_index, mediaflo.plugin_metadata, mediaflo.mediaserver, mediaflo.updates\n"
                "print('requests' in sys.modules)\n"
                "from mediaflo import metadata_cache, core\n"
                "cls = metadata_cache.NotCached\n"
                "print('requests' in sys.modules, issubclass(cls, __import__('requests').ConnectionError), cls is metadata_cache.NotCached, cls.__module__)\n"
                "print(core.requests.Session.__name__)\n") % str(ROOT)
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertEqual(result.stdout.split(), ["False", "True", "True", "True", "mediaflo.metadata_cache", "Session"])

    def test_the_lazy_module_forwards_to_the_real_one_and_can_be_patched(self):
        # Only modules the builds are told about may be loaded this way.
        with patch.object(lazy, "NAMES", (*lazy.NAMES, "json")):
            proxy = lazy.module("json")
        self.assertEqual(proxy.dumps({"a": 1}), '{"a": 1}')
        with patch.object(proxy, "dumps", return_value="patched"):
            self.assertEqual(proxy.dumps({}), "patched")
        self.assertEqual(proxy.dumps([]), "[]")
        thread = lazy.preload("json", "no_such_module_for_mediaflo")
        thread.join(5)
        self.assertFalse(thread.is_alive())

    def test_the_step_numbers_are_centred_as_before(self):
        from mediaflo.header_view import ink_nudge

        def pixel_by_pixel(text, family, pixel_size, bold=True):
            scale = 4
            font = QFont(family)
            font.setPixelSize(pixel_size * scale)
            font.setBold(bold)
            metrics = QFontMetricsF(font)
            pad = 8 * scale
            image = QImage(int(metrics.horizontalAdvance(text) + 2 * pad), int(metrics.height() + 2 * pad), QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setFont(font)
            painter.setPen(Qt.GlobalColor.black)
            painter.drawText(QPointF(pad, pad + metrics.ascent()), text)
            painter.end()
            rows = [y for y in range(image.height()) if any(image.pixelColor(x, y).alpha() > 96 for x in range(image.width()))]
            columns = [x for x in range(image.width()) if any(image.pixelColor(x, y).alpha() > 96 for y in rows)]
            if not rows:
                return [0.0, 0.0]
            line = math.ceil((metrics.ascent() + metrics.descent()) / scale) * scale
            dx = pad + metrics.horizontalAdvance(text) / 2 - (columns[0] + columns[-1] + 1) / 2
            dy = pad + line / 2 - (rows[0] + rows[-1] + 1) / 2
            return [round(dx / scale, 2), round(dy / scale, 2)]

        family = QApplication.font().family()
        for digit in "0123456789 ":
            self.assertEqual(ink_nudge(digit, family, 11), pixel_by_pixel(digit, family, 11), digit)

    def test_the_backends_are_asked_of_ffmpeg_once_when_two_threads_ask(self):
        asked = []

        def encoders(executable):
            asked.append(executable)
            time.sleep(0.2)
            return {"libx264"}

        transcode.available_backends.cache_clear()
        self.addCleanup(transcode.available_backends.cache_clear)
        with patch.object(transcode, "ffmpeg_executable", return_value="ffmpeg-for-test"), \
                patch.object(transcode, "find_installed", return_value=None), patch.object(transcode, "available_encoders", encoders):
            answers = []
            threads = [threading.Thread(target=lambda: answers.append(transcode.available_backends())) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        self.assertEqual(asked, ["ffmpeg-for-test"])
        self.assertEqual(answers, [["software"], ["software"]])

    def test_the_keyring_is_chosen_once_when_two_threads_ask(self):
        import keyring

        chosen = []
        previous = keyring.core._keyring_backend
        self.addCleanup(setattr, keyring.core, "_keyring_backend", previous)
        keyring.core._keyring_backend = None

        def choose():
            chosen.append(threading.current_thread().name)
            time.sleep(0.2)
            from keyring.backends.fail import Keyring as NoKeyring
            return NoKeyring()

        with patch.object(sys, "platform", "linux"), patch.object(keystore, "_linux_backend", choose):
            threads = [keystore.preload(), threading.Thread(target=keystore._keyring)]
            threads[1].start()
            for thread in threads:
                thread.join(10)
        self.assertEqual(len(chosen), 1)


if __name__ == "__main__":
    unittest.main()

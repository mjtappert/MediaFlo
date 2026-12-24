from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import plugin_watch
from mediaflo.plugins import Plugin
from mediaflo.transcode import SOURCE_SUFFIXES, TranscoderDialog


def write(path, data=b"x", age=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    moment = time.time() - age
    os.utime(path, (moment, moment))


class ReadyTests(unittest.TestCase):
    def test_a_backup_is_handed_over_once_nothing_in_it_has_changed_for_the_wait(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write(root / "Done Disc" / "title_t00.mkv", age=600)
            write(root / "Done Disc" / "title_t01.mkv", age=600)
            write(root / "Ripping Disc" / "title_t00.mkv", age=600)
            write(root / "Ripping Disc" / "title_t01.mkv", age=10)
            write(root / "Notes" / "readme.txt", age=600)
            memory = plugin_watch.Memory(root / "memory.json")

            found = plugin_watch.ready("tme", root, 5, memory, suffixes=SOURCE_SUFFIXES)

            self.assertEqual([entry.name for entry, _ in found], ["Done Disc"])
            for entry, stamp in found:
                memory.remember("tme", entry, stamp)
            memory.save()
            again = plugin_watch.Memory(root / "memory.json")
            self.assertEqual(plugin_watch.ready("tme", root, 5, again, suffixes=SOURCE_SUFFIXES), [])
            write(root / "Done Disc" / "title_t02.mkv", age=600)
            self.assertEqual([entry.name for entry, _ in plugin_watch.ready("tme", root, 5, again, suffixes=SOURCE_SUFFIXES)],
                             ["Done Disc"])

    def test_a_folder_automation_watches_or_the_save_location_cannot_be_watched(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("Inbox", "Library", "Rips"):
                (root / name).mkdir()
            chosen = SimpleNamespace(folders=(str(root / "Inbox"),))
            self.assertIn("Automation already watches", plugin_watch.folder_problem(str(root / "Inbox"), chosen, str(root / "Library")))
            self.assertIn("save location", plugin_watch.folder_problem(str(root / "Library"), chosen, str(root / "Library")))
            self.assertEqual(plugin_watch.folder_problem(str(root / "Rips"), chosen, str(root / "Library")), "")


class DialogTests(unittest.TestCase):
    def test_watched_videos_shorter_than_the_least_length_are_left_out_and_the_rest_reported(self):
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            (root / "Rips").mkdir()
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            dialog = TranscoderDialog(Plugin("Example", entry, "example"), settings)
            self.assertEqual(dialog.setInputWatch({"enabled": True, "folder": ""}), "Choose a folder to watch.")
            self.assertEqual(dialog.setInputWatch({"enabled": True, "folder": str(root / "Rips"), "minMinutes": 20}), "")
            self.assertEqual(plugin_watch.load(settings, "example"), {"enabled": True, "folder": str(root / "Rips"), "minMinutes": 20})

            rows = [{"path": str(root / "Rips" / name), "name": name, "duration": duration}
                    for name, duration in (("feature.mkv", 7200.0), ("trailer.mkv", 120.0))]
            with patch("mediaflo.transcode.Worker.start"):
                self.assertTrue(dialog.receive_watched([root / "Rips"], 20 * 60))
                dialog._scanned((rows, []))

            self.assertEqual([row["name"] for row in dialog.state["inputs"]], ["feature.mkv"])
            self.assertEqual(dialog.state["watchedInputs"], {"serial": 1, "paths": [rows[0]["path"]], "skipped": 1})
            self.assertIn("Left out 1 video shorter than 20 minutes.", dialog.state["status"])
            dialog.deleteLater()


class SendFilesTests(unittest.TestCase):
    def test_a_plugin_sends_files_only_to_another_plugin_the_user_lets_take_them(self):
        from mediaflo.ui import MainWindow

        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            rip = root / "Disc" / "Disc.mkv"
            write(rip)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            ripper = Plugin("Ripper", entry, "ripper")
            encoder = Plugin("Encoder", entry, "encoder", receives=True)
            reader = Plugin("Reader", entry, "reader")
            receiving = TranscoderDialog(encoder, settings)
            messages = []
            owner = SimpleNamespace(plugins=[ripper, encoder, reader], settings=settings, tray=None, isVisible=lambda: True,
                                    plugin_window=lambda _folder: receiving, toast=lambda *args: None,
                                    statusBar=lambda: SimpleNamespace(showMessage=lambda text, _ms: messages.append(text)))
            owner.plugin_receivers = lambda sender: MainWindow.plugin_receivers(owner, sender)
            owner.send_plugin_files = lambda *args: MainWindow.send_plugin_files(owner, *args)
            owner.plugin_dialogs = {}
            answers = []
            owner.ask_connect_plugins = lambda _plugin: answers.pop(0) and (MainWindow.set_plugins_isolated(owner, False) or True)
            sending = TranscoderDialog(ripper, settings)
            sending.owner = owner
            owner.plugin_dialogs = {"ripper": sending, "encoder": receiving}

            self.assertEqual(sending.receivers(), [])
            self.assertFalse(sending.sendFiles("encoder", [str(rip)]))
            self.assertFalse(TranscoderDialog(reader, settings).setAcceptsFiles(True))
            self.assertTrue(receiving.setAcceptsFiles(True))
            # Plugins are kept apart until the user allows it, which a plugin can only ask for.
            self.assertTrue(sending.state["pluginsIsolated"])
            self.assertEqual(sending.receivers(), [])
            self.assertFalse(sending.sendFiles("encoder", [str(rip)]))
            answers.append(False)
            self.assertFalse(sending.askToConnectPlugins())
            self.assertTrue(sending.state["pluginsIsolated"])
            answers.append(True)
            self.assertTrue(sending.askToConnectPlugins())
            self.assertFalse(receiving.state["pluginsIsolated"])
            self.assertEqual(sending.receivers(), [{"id": "encoder", "name": "Encoder"}])
            self.assertFalse(sending.sendFiles("reader", [str(rip)]))
            self.assertFalse(sending.sendFiles("encoder", [str(root / "Missing.mkv"), "https://example.com/a.mkv"]))
            self.assertEqual(receiving.state["receivedFiles"]["serial"], 0)

            self.assertTrue(sending.sendFiles("encoder", [str(rip), str(root / "Missing.mkv")]))
            self.assertEqual(receiving.state["receivedFiles"],
                             {"serial": 1, "from": "ripper", "fromName": "Ripper", "paths": [str(rip)]})
            self.assertEqual(messages, ["Ripper sent Disc.mkv to Encoder."])
            sending.deleteLater()
            receiving.deleteLater()


if __name__ == "__main__":
    unittest.main()

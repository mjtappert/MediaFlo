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
    def test_automationflo_opens_a_plugin_on_its_settings_and_says_which_one(self):
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem { property bool showSettings: false }", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            dialog = TranscoderDialog(Plugin("Example", entry, "example"), settings)
            asked = []
            dialog.configureRequested.connect(asked.append)
            dialog.show_settings()
            dialog.show_settings("outputFolder")
            self.assertTrue(dialog.view.root.property("showSettings"))
            self.assertEqual(asked, ["settings", "outputFolder"])

            plain = root / "Plain.qml"
            plain.write_text("import QtQuick\nItem {}", encoding="utf-8")
            other = TranscoderDialog(Plugin("Plain", plain, "plain"), settings)
            other.show_settings()
            self.assertIsNone(other.view.root.property("showSettings"))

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
            owner.broadcast_plugin_event = lambda *_args, **_kwargs: None
            answers = []
            owner.ask_connect_plugins = lambda _plugin: answers.pop(0) and (MainWindow.set_plugins_isolated(owner, False) or True)
            sending = TranscoderDialog(ripper, settings)
            sending.owner = owner
            owner.plugin_dialogs = {"ripper": sending, "encoder": receiving}
            owner.has_plugin = lambda identifier: MainWindow.has_plugin(owner, identifier)
            self.assertEqual([sending.hasPlugin(name) for name in ("reader", "missing", "ripper")], [True, False, False])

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
                             {"serial": 1, "from": "ripper", "fromName": "Ripper", "paths": [str(rip)], "details": {}})
            self.assertEqual(messages, ["Ripper sent Disc.mkv to Encoder."])
            # Details travel with the files, as long as they are small plain values.
            self.assertTrue(sending.sendFiles("encoder", [str(rip)], {"for": str(rip), "tracks": [3, 4]}))
            self.assertEqual(receiving.state["receivedFiles"]["details"], {"for": str(rip), "tracks": [3, 4]})
            self.assertFalse(sending.sendFiles("encoder", [str(rip)], {"text": "x" * 70000}))
            self.assertEqual(receiving.state["receivedFiles"]["serial"], 2)
            # With no files, the details alone can say how the work went, but missing files are still refused.
            messages.clear()
            self.assertTrue(sending.sendFiles("encoder", [], {"subtitlesFor": str(rip), "status": "failed"}))
            self.assertEqual(receiving.state["receivedFiles"],
                             {"serial": 3, "from": "ripper", "fromName": "Ripper", "paths": [],
                              "details": {"subtitlesFor": str(rip), "status": "failed"}})
            self.assertEqual(messages, [])
            self.assertFalse(sending.sendFiles("encoder", []))
            self.assertFalse(sending.sendFiles("encoder", [str(root / "Missing.mkv")], {"status": "failed"}))
            self.assertFalse(sending.sendFiles("reader", [], {"status": "failed"}))
            self.assertEqual(receiving.state["receivedFiles"]["serial"], 3)
            # A plugin can open another's window, but not its own or one that isn't on.
            opened = []
            owner.open_plugin = lambda plugin: opened.append(plugin.identifier) or True
            owner.open_plugin_id = lambda identifier: MainWindow.open_plugin_id(owner, identifier)
            self.assertTrue(sending.openPlugin("encoder"))
            self.assertFalse(sending.openPlugin("ripper"))
            self.assertFalse(sending.openPlugin("missing"))
            self.assertEqual(opened, ["encoder"])
            sending.deleteLater()
            receiving.deleteLater()


class SidecarTests(unittest.TestCase):
    def test_subtitles_go_beside_the_encode_named_after_it_and_never_replace_a_file_mediaflo_did_not_make(self):
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            source, other = root / "Disc.mkv", root / "Other.mkv"
            write(source)
            write(other)
            subtitles = root / "Read"
            english, forced, notes = subtitles / "Disc.en.srt", subtitles / "Disc.en.forced.srt", subtitles / "notes.txt"
            for path in (english, forced, notes):
                write(path)
            english.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
            out = root / "Out"
            out.mkdir()
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            dialog = TranscoderDialog(Plugin("Encoder", entry, "encoder"), settings)
            dialog.set_state(inputs=[{"path": str(source), "name": "Disc.mkv"}, {"path": str(other), "name": "Other.mkv"}])
            dialog._next = lambda: None

            self.assertFalse(dialog.addSidecars(str(source), [str(notes)]))
            self.assertFalse(dialog.addSidecars(str(root / "Gone.mkv"), [str(english)]))
            self.assertTrue(dialog.addSidecars(str(source), [str(english), str(forced)]))
            self.assertEqual(list(out.iterdir()), [])

            # Published: the waiting subtitles are copied beside the encode with its name.
            dialog.row, dialog.target = {"path": str(source), "name": "Disc.mkv"}, out / "Film (2020).mp4"
            write(dialog.target)
            dialog._finish_published_output()
            self.assertEqual(sorted(path.name for path in out.iterdir()),
                             ["Film (2020).en.forced.srt", "Film (2020).en.srt", "Film (2020).mp4"])
            self.assertIn("Hello", (out / "Film (2020).en.srt").read_text(encoding="utf-8"))

            # Sent again after a review, they replace MediaFlo's own copies, but not a file someone else put there.
            english.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there\n", encoding="utf-8")
            (out / "Film (2020).en.cc.srt").write_text("mine", encoding="utf-8")
            captions = subtitles / "Disc.en.cc.srt"
            write(captions)
            self.assertTrue(dialog.addSidecars(str(source), [str(english), str(captions)]))
            self.assertIn("Hello there", (out / "Film (2020).en.srt").read_text(encoding="utf-8"))
            self.assertEqual((out / "Film (2020).en.cc.srt").read_text(encoding="utf-8"), "mine")
            self.assertIn("Film (2020).en.cc.srt is already there.", dialog.state["status"])
            self.assertEqual([path.name for path in out.iterdir() if path.name.startswith(".")], [])
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()

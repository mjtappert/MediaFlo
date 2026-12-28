from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import appsettings, automation, library, plugin_events, plugin_upload
from mediaflo.core import Item
from mediaflo.plugins import Plugin, load_plugin
from mediaflo.transcode import TranscoderDialog
from mediaflo.ui import MainWindow

RECORDER = """import QtQuick
Item {
    objectName: 'recorder'
    property var seen: []
    property int broken: 0
    Connections {
        target: transcoder
        function onHostEvent(name, details) {
            seen = seen.concat([{name: name, details: details}])
        }
    }
}
"""
# Its first handler throws on every event; the second still records them.
THROWER = """import QtQuick
Item {
    objectName: 'thrower'
    property var seen: []
    Connections {
        target: transcoder
        function onHostEvent(name, details) { undefinedThing.crash(); }
    }
    Connections {
        target: transcoder
        function onHostEvent(name, details) { seen = seen.concat([name]) }
    }
}
"""


def pump(app, rounds=5):
    for _ in range(rounds):
        app.processEvents()


class Host:
    """What MainWindow needs to broadcast to its plugin windows, without the rest of the window."""
    broadcast_plugin_event = MainWindow.broadcast_plugin_event

    def __init__(self):
        self.plugin_dialogs = {}


class PluginEventTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.dialogs = []
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.close_dialogs)

    def close_dialogs(self):
        for dialog in self.dialogs:
            dialog.close_for_shutdown()
            dialog.deleteLater()
        pump(self.app)

    def make(self, name, qml, events=()):
        entry = self.root / f"{name}.qml"
        entry.write_text(qml, encoding="utf-8")
        plugin = Plugin(name, entry, name.lower(), events=tuple(events))
        dialog = TranscoderDialog(plugin, QSettings(str(self.root / f"{name}.ini"), QSettings.Format.IniFormat))
        self.dialogs.append(dialog)
        pump(self.app)
        return dialog

    def seen(self, dialog):
        return [entry["name"] for entry in dialog.view.rootObject().property("seen").toVariant()] \
            if hasattr(dialog.view.rootObject().property("seen"), "toVariant") else list(dialog.view.rootObject().property("seen"))

    def test_the_window_says_it_takes_events(self):
        dialog = self.make("Rec", RECORDER)
        self.assertIs(dialog.state["events"], True)
        self.assertEqual(dialog.state["eventNames"], list(plugin_events.EVENT_NAMES))
        self.assertIs(dialog.state["libraryTitles"], True)
        filtered = self.make("Few", RECORDER, events=("filesAdded",))
        self.assertEqual(filtered.state["eventNames"], ["filesAdded"])

    def test_events_reach_a_window_that_is_hidden_with_their_details(self):
        dialog = self.make("Rec", RECORDER)
        self.assertFalse(dialog.isVisible())
        host = Host()
        host.plugin_dialogs[self.root] = dialog
        host.broadcast_plugin_event("filesAdded", {"count": 1, "paths": ["/a/b.mkv"]})
        pump(self.app)
        recorded = dialog.view.rootObject().property("seen")
        recorded = recorded.toVariant() if hasattr(recorded, "toVariant") else recorded
        self.assertEqual(recorded, [{"name": "filesAdded", "details": {"count": 1, "paths": ["/a/b.mkv"]}}])

    def test_only_the_events_a_manifest_lists_are_delivered_and_the_sender_is_skipped(self):
        wanting = self.make("Wants", RECORDER, events=("automationPass",))
        everything = self.make("All", RECORDER)
        sender = self.make("Sender", RECORDER)
        host = Host()
        host.plugin_dialogs = {Path("w"): wanting, Path("a"): everything, Path("s"): sender}
        host.broadcast_plugin_event("filesAdded", {"count": 0})
        host.broadcast_plugin_event("automationPass", {"ok": True}, exclude=sender)
        pump(self.app)
        names = lambda dialog: [entry["name"] for entry in (lambda value: value.toVariant() if hasattr(value, "toVariant") else value)(
            dialog.view.rootObject().property("seen"))]
        self.assertEqual(names(wanting), ["automationPass"])
        self.assertEqual(names(everything), ["filesAdded", "automationPass"])
        self.assertEqual(names(sender), ["filesAdded"])

    def test_a_handler_that_throws_does_not_stop_events_or_other_handlers(self):
        dialog = self.make("Thrower", THROWER)
        failing = self.make("Rec", RECORDER)
        failing.hostEvent.connect(lambda name, details: 1 / 0)
        host = Host()
        host.plugin_dialogs = {Path("t"): dialog, Path("r"): failing}
        host.broadcast_plugin_event("filesAdded", {"count": 1})
        host.broadcast_plugin_event("filesApplied", {"count": 1, "files": []})
        pump(self.app)
        value = dialog.view.rootObject().property("seen")
        self.assertEqual(value.toVariant() if hasattr(value, "toVariant") else value, ["filesAdded", "filesApplied"])
        recorded = failing.view.rootObject().property("seen")
        self.assertEqual(len(recorded.toVariant() if hasattr(recorded, "toVariant") else recorded), 2)

    def test_a_window_that_cannot_be_told_does_not_stop_the_others(self):
        class Broken:
            def deliver_event(self, name, details):
                raise RuntimeError("gone")

        good = self.make("Rec", RECORDER)
        host = Host()
        host.plugin_dialogs = {Path("b"): Broken(), Path("g"): good}
        host.broadcast_plugin_event("filesAdded", {"count": 1})
        loop = {}
        loop["self"] = loop
        host.broadcast_plugin_event("filesAdded", loop)
        pump(self.app)
        value = good.view.rootObject().property("seen")
        self.assertEqual(len(value.toVariant() if hasattr(value, "toVariant") else value), 1)

    def test_a_plugin_finishing_work_tells_the_other_plugins(self):
        finisher = self.make("Fin", RECORDER)
        listener = self.make("Listen", RECORDER)
        host = Host()
        host.plugin_dialogs = {Path("f"): finisher, Path("l"): listener}
        finisher.owner = host
        finisher._upload_action_done("scan", True, "Found 3")
        pump(self.app)
        value = listener.view.rootObject().property("seen")
        value = value.toVariant() if hasattr(value, "toVariant") else value
        self.assertEqual(value, [{"name": "pluginFinished", "details": {
            "id": "fin", "name": "Fin", "kind": "action", "action": "scan", "ok": True, "result": "Found 3"}}])
        own = finisher.view.rootObject().property("seen")
        self.assertEqual(len(own.toVariant() if hasattr(own, "toVariant") else own), 0)

    def test_file_and_pass_details_are_plain_and_say_what_was_applied(self):
        movie = Item(Path("/lib/Movie (2020)/Movie (2020).mkv"), "movie", values={"title": "Movie", "year": "2020"}, matched=True,
                     tmdb_id=42, match_source="tmdb")
        show = Item(Path("/lib/Show/S01/e.mkv"), "tv", season=1, episode=2, values={"series": "Show", "title": "Pilot", "season": "1", "episode": "2"})
        found = plugin_events.file_details(movie, Path("/in/m.mkv"), movie.path)
        self.assertEqual(found, {"path": "/lib/Movie (2020)/Movie (2020).mkv", "oldPath": "/in/m.mkv", "kind": "movie", "title": "Movie",
                                 "year": "2020", "source": "tmdb", "id": "42"})
        episode = plugin_events.file_details(show)
        self.assertEqual((episode["kind"], episode["show"], episode["season"], episode["episode"]), ("tv", "Show", 1, 2))
        result = automation.PassResult(applied=[(Path("/in/m.mkv"), movie.path, [])], files=[found])
        details = plugin_events.pass_details(result, manual=True)
        self.assertEqual((details["ok"], details["manual"], details["applied"], details["files"]), (True, True, 1, [found]))
        json.dumps(plugin_events.plain(details))
        report = plugin_events.files_event([found] * 300, "window")
        self.assertEqual((report["count"], len(report["files"]), report["via"]), (300, plugin_events.MAX_FILES, "window"))

    def test_manifest_events_must_name_known_events(self):
        for events, good in (([], True), (["filesAdded", "pluginFinished"], True), (["nope"], False), ("filesAdded", False)):
            root = self.root / f"p{abs(hash(str(events)))}"
            root.mkdir()
            (root / "Plugin.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (root / "plugin.json").write_text(json.dumps({"api": 1, "id": "ev", "name": "Ev", "entry": "Plugin.qml", "events": events}), encoding="utf-8")
            if good:
                self.assertEqual(load_plugin(root).events, tuple(events))
            else:
                with self.assertRaises(ValueError):
                    load_plugin(root)


class LibraryTitlesTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name) / "Media"
        for name in ("Movies/Kids/Zoo Tale (2019)/Zoo Tale (2019).mkv", "Movies/Alpha (2001)/Alpha (2001).mkv",
                     "TV/Bluey (2018)/Season 01/Bluey - S01E01.mkv", "TV/Dark/Season 02/Dark - S02E01.mkv"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        settings = appsettings.open_settings()
        self.before = {key: settings.value(key) for key in ("output/directory",)}
        settings.setValue("output/directory", str(self.root))
        library.forget()
        self.addCleanup(library.forget)
        self.addCleanup(lambda: settings.setValue("output/directory", self.before["output/directory"] or ""))

    def test_titles_come_from_the_index_sorted_with_year_folder_and_kind(self):
        found = plugin_upload.library_titles(wait=True)
        self.assertTrue(found["ready"])
        self.assertEqual(found["saveLocation"], str(self.root))
        self.assertEqual([(entry["kind"], entry["title"], entry["year"]) for entry in found["titles"]],
                         [("movie", "Alpha", "2001"), ("show", "Bluey", "2018"), ("show", "Dark", ""), ("movie", "Zoo Tale", "2019")])
        self.assertEqual(found["total"], 4)
        self.assertEqual(found["titles"][0]["folder"], str(self.root / "Movies/Alpha (2001)"))
        json.dumps(found)

    def test_titles_can_be_filtered_and_paged(self):
        shows = plugin_upload.library_titles(0, 500, "show", wait=True)
        self.assertEqual([entry["title"] for entry in shows["titles"]], ["Bluey", "Dark"])
        page = plugin_upload.library_titles(1, 2, wait=True)
        self.assertEqual((page["total"], page["offset"], [entry["title"] for entry in page["titles"]]), (4, 1, ["Bluey", "Dark"]))
        self.assertEqual(plugin_upload.library_titles("x", "y", wait=True)["total"], 4, "bad paging falls back to the first page")
        big = library.titles(library.build(self.root), limit=10 ** 9)
        self.assertLessEqual(len(big["titles"]), library.TITLES_PAGE)

    def test_collection_is_the_one_the_folders_are_named_after(self):
        index = library.build(self.root)
        found = library.titles(index, collections=("Kids", "Main"))
        self.assertEqual({entry["title"]: entry["collection"] for entry in found["titles"]}, {"Alpha": "", "Bluey": "", "Dark": "", "Zoo Tale": "Kids"})

    def test_without_an_index_the_window_query_starts_reading_and_answers_not_ready(self):
        first = plugin_upload.library_titles()
        self.assertFalse(first["ready"])
        self.assertEqual(first["titles"], [])
        for _ in range(100):
            if plugin_upload.library_titles()["ready"]:
                break
            time.sleep(0.05)
        self.assertEqual(plugin_upload.library_titles()["total"], 4)

    def test_no_save_location_is_not_ready(self):
        appsettings.open_settings().setValue("output/directory", "")
        self.assertEqual(plugin_upload.library_titles(wait=True), {"ready": False, "saveLocation": "", "total": 0, "offset": 0, "titles": []})

    def test_the_adapter_host_and_the_window_offer_the_query(self):
        host = plugin_upload.UploadHost(Plugin("X", self.root, "x"))
        self.assertEqual(host.library_titles(0, 1)["total"], 4)
        app = QApplication.instance() or QApplication([])
        entry = self.root / "P.qml"
        entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
        dialog = TranscoderDialog(Plugin("X", entry, "x"), QSettings(str(self.root / "t.ini"), QSettings.Format.IniFormat))
        try:
            answer = dialog.queryLibrary({"kind": "movie", "limit": 1})
            self.assertTrue(answer["ready"])
            self.assertEqual((answer["total"], len(answer["titles"])), (2, 1))
        finally:
            dialog.close_for_shutdown()
            dialog.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()

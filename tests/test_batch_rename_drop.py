from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from mediaflo.core import SubtitleOptions, guess
from mediaflo.dialogs import BatchRenameDialog


class BatchRenameDropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def find(self, dialog, name):
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def dialog(self, items=(), peers=()):
        dialog = BatchRenameDialog(list(items), list(peers), SubtitleOptions(), True)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def drop(self, dialog, *paths):
        dialog.drop_urls([QUrl.fromLocalFile(str(path)) for path in paths])
        deadline = time.monotonic() + 30
        while dialog.scanning and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(dialog.scanning, 0)

    def make(self, *names):
        paths = []
        for name in names:
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            paths.append(path)
        return paths

    def test_it_opens_empty_with_the_empty_state_and_its_buttons(self):
        dialog = self.dialog()
        self.assertEqual(dialog.items, [])
        self.assertTrue(dialog.state["empty"])
        self.assertEqual(dialog.labels, ())
        empty = self.find(dialog, "renameEmpty")
        self.assertTrue(empty.property("visible"))
        self.assertEqual(empty.property("title"), "Drop videos or folders here")
        self.assertTrue(empty.property("dropTarget"))
        self.assertTrue(self.find(dialog, "renameAddFiles").property("visible"))
        self.assertTrue(self.find(dialog, "renameAddFolder").property("visible"))
        self.assertFalse(self.find(dialog, "renameAccept").property("enabled"))
        self.assertIn("Drop the files", dialog.message)

    def test_it_opens_with_the_files_it_is_given_and_hides_the_empty_state(self):
        paths = self.make("a.mkv", "b.mkv")
        items = [guess(path) for path in paths]
        dialog = self.dialog(items, items)
        self.assertFalse(dialog.state["empty"])
        self.assertFalse(self.find(dialog, "renameEmpty").property("visible"))

    def test_dragging_over_the_list_lights_up_the_outline_and_reads_the_drop_title(self):
        dialog = self.dialog()
        empty = self.find(dialog, "renameEmpty")
        self.assertFalse(empty.property("dropping"))
        dialog.set_dropping(True)
        self.assertTrue(dialog.state["dropping"])
        self.assertTrue(empty.property("dropping"))
        self.assertEqual(empty.property("dropTitle"), "Drop to add to the list")
        dialog.set_dropping(False)
        self.assertFalse(empty.property("dropping"))
        # With files already listed the outline still lights up, over the rows.
        paths = self.make("a.mkv")
        full = self.dialog([guess(paths[0])])
        shown = self.find(full, "renameEmpty")
        self.assertFalse(shown.property("visible"))
        full.set_dropping(True)
        self.assertTrue(shown.property("visible"))
        self.assertTrue(shown.property("dropping"))
        full.drop_urls([QUrl.fromLocalFile(str(self.folder / "none.txt"))])
        self.assertFalse(full.state["dropping"])

    def test_dropped_files_and_folders_are_added_once_videos_first_and_sidecars_follow_their_video(self):
        self.make("Season/a.mkv", "Season/Sub/b.mp4", "Season/notes.txt", "Season/a.en.srt", "Other/c.mkv")
        dialog = self.dialog()
        self.drop(dialog, self.folder / "Season")
        self.assertEqual(sorted(item.path.name for item in dialog.items), ["a.mkv", "b.mp4"])
        dialog.set_pattern("New <Inc Nr:01>")
        first = next(row for row in dialog.model.rows if row["original"] == "a.mkv")
        self.assertIn("a.en.srt", first["subtitles"])
        # The same folder again, and one of its files, add nothing; a file elsewhere is added.
        self.drop(dialog, self.folder / "Season", self.folder / "Season" / "a.mkv")
        self.assertEqual(len(dialog.items), 2)
        self.assertIn("already in the list", dialog.message)
        self.drop(dialog, self.folder / "Other" / "c.mkv")
        self.assertEqual(len(dialog.items), 3)
        self.assertEqual(self.find(dialog, "renameFiles").property("count"), 3)
        self.assertEqual(dialog.model.rows[2]["target"], "New 03.mkv")
        self.assertTrue(self.find(dialog, "renameAccept").property("enabled"))

    def test_a_subtitle_dropped_alone_is_listed_and_other_files_are_ignored_with_a_message(self):
        self.make("a.en.srt", "notes.txt")
        dialog = self.dialog()
        self.drop(dialog, self.folder / "notes.txt")
        self.assertEqual(dialog.items, [])
        self.assertIn("No videos", dialog.message)
        self.assertTrue(dialog.state["empty"])
        self.drop(dialog, self.folder / "a.en.srt")
        self.assertEqual([item.path.name for item in dialog.items], ["a.en.srt"])

    def test_a_dropped_file_that_is_in_the_queue_uses_the_queue_item(self):
        paths = self.make("a.mkv", "b.mkv")
        queued = guess(paths[0])
        dialog = self.dialog([], [queued])
        self.drop(dialog, *paths)
        self.assertIs(dialog.items[0], queued)
        self.assertIsNot(dialog.items[1], queued)
        self.assertEqual(dialog.peers, [queued, dialog.items[1]])
        self.assertEqual([queued], [item for item in dialog.queue_items])

    def test_the_pattern_starts_with_the_show_from_the_dropped_names(self):
        self.make("Firefly.S01E03.mkv", "Firefly.S01E04.mkv")
        dialog = self.dialog()
        self.drop(dialog, *sorted(self.folder.iterdir()))
        self.assertEqual(dialog.pattern, "Firefly - S01E<Inc Nr:03>")

    def test_a_row_is_removed_and_the_preview_follows(self):
        paths = self.make("a.mkv", "b.mkv", "c.mkv")
        dialog = self.dialog()
        self.drop(dialog, *paths)
        dialog.set_pattern("X <Inc Nr:01>")
        dialog.select_row(1)
        self.assertTrue(self.find(dialog, "renameRemove").property("enabled"))
        dialog.remove_row(-1)
        self.assertEqual([item.path.name for item in dialog.items], ["a.mkv", "c.mkv"])
        self.assertEqual([row["target"] for row in dialog.model.rows], ["X 01.mkv", "X 02.mkv"])
        self.assertEqual(dialog.dropped.keys(), {id(item) for item in dialog.items})
        self.assertIn("Previewing 2", dialog.message)
        dialog.remove_row(0)
        dialog.remove_row(0)
        self.assertTrue(dialog.state["empty"])
        self.assertFalse(dialog.plan)

    def test_the_buttons_use_the_pickers(self):
        paths = self.make("a.mkv", "Dir/b.mkv")
        dialog = self.dialog()
        with patch("mediaflo.dialogs.pickers.files", return_value=[str(paths[0])]):
            dialog.add_files()
        self.drop(dialog)
        deadline = time.monotonic() + 30
        while dialog.scanning and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual([item.path.name for item in dialog.items], ["a.mkv"])
        with patch("mediaflo.dialogs.pickers.folder", return_value=str(self.folder / "Dir")):
            dialog.add_folder()
        deadline = time.monotonic() + 30
        while dialog.scanning and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(sorted(item.path.name for item in dialog.items), ["a.mkv", "b.mkv"])


if __name__ == "__main__":
    unittest.main()

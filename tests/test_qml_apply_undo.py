from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo.dialogs import ApplyPreviewDialog, UndoDialog


class QmlApplyUndoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def find(self, dialog, name):
        # Items made by a Repeater or a ListView are only in the visual tree, so walk it rather than using findChild.
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def press(self, dialog, key):
        dialog.show()
        self.app.processEvents()
        window = dialog.view.quickWindow()
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(window, QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier))
        self.app.processEvents()

    def test_replacing_a_file_turns_the_banner_red_with_the_permanent_deletion_warning(self):
        rows = [("Old.mp4", [("move", "Move", 0), ("replace", "Permanently delete /b/New.mp4", 0)], "", Path("/b/New.mp4")),
                ("Ok.mp4", [("move", "Move", 0)], "", Path("/b/Ok2.mp4"))]
        dialog = ApplyPreviewDialog(rows, "Save location: /b")
        self.addCleanup(dialog.deleteLater)
        page = dialog.view.rootObject()
        self.assertEqual(page.property("bannerLevel"), "red")
        self.assertEqual(page.property("bannerHeadline"), "1 file will permanently delete a file already at its destination")
        self.assertIn("Undo cannot bring them back", page.property("bannerDetails"))
        self.assertEqual(dialog.model.rows[0]["pill"], "Replaces a file")
        self.assertTrue(dialog.model.rows[0]["alert"])

    def test_apply_button_and_enter_accept_only_when_something_can_be_applied(self):
        dialog = ApplyPreviewDialog([("Broken.mp4", [], "No match", None)], "Save location: original folders")
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(self.find(dialog, "applyConfirm").property("enabled"))
        self.press(dialog, Qt.Key.Key_Return)
        self.assertTrue(dialog.isVisible())
        dialog.hide()
        ready = ApplyPreviewDialog([("a.mp4", [("move", "Move", 0)], "", Path("/b/A.mp4"))], "Save location: /b")
        self.addCleanup(ready.deleteLater)
        confirm = self.find(ready, "applyConfirm")
        self.assertEqual(confirm.property("text"), "Apply 1 file")
        self.assertTrue(confirm.property("enabled"))
        self.press(ready, Qt.Key.Key_Return)
        self.assertEqual(ready.result(), QDialog.DialogCode.Accepted)

    def test_arrow_keys_move_between_files_and_show_their_steps(self):
        rows = [("a.mp4", [("move", "Move a", 0)], "", Path("/b/A.mp4")), ("b.mp4", [("move", "Move b", 0)], "", Path("/b/B.mp4"))]
        dialog = ApplyPreviewDialog(rows, "Save location: /b")
        self.addCleanup(dialog.deleteLater)
        self.press(dialog, Qt.Key.Key_Down)
        self.assertEqual(dialog.details_title, "B.mp4")
        self.assertEqual(self.find(dialog, "applyDetailsTitle").property("text"), "B.mp4")
        self.assertEqual(dialog.steps.rows[0]["text"], "Move b")

    def test_each_change_has_a_dot_in_its_color(self):
        from PySide6.QtQuick import QQuickItem
        steps = [("move", "Move to /b/A.mp4", 0), ("warning", "Artwork is larger than 20 MB", 0), ("replace", "Replace A.mp4", 0)]
        dialog = ApplyPreviewDialog([("a.mp4", steps, "", Path("/b/A.mp4"))], "Save location: /b")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([row["level"] for row in dialog.steps.rows], ["", "orange", "red"])
        dialog.show()
        for _ in range(20):
            QApplication.processEvents()
        from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QMetaObject
        steps = self.find(dialog, "applySteps")
        rows = [QMetaObject.invokeMethod(steps, "itemAtIndex", Q_RETURN_ARG(QQuickItem), Q_ARG(int, index)) for index in range(3)]
        dots = [row.findChild(QQuickItem, "applyStepDot").property("level") for row in rows]
        self.assertEqual(sorted(dots), sorted(["info", "orange", "red"]))

    def test_undo_keys_skip_day_headings_and_the_button_follows_whether_a_change_must_wait(self):
        batches = [{"id": "older", "time": "2026-11-28T09:00:00", "description": "Applied 1 file", "entries": [{"original": "/a"}]},
                   {"id": "newer", "time": "2026-11-29T09:00:00", "description": "Renamed 1 file", "entries": [{"original": "/a"}]}]
        dialog = UndoDialog(batches, blocked={"older": batches[1]})
        self.addCleanup(dialog.deleteLater)
        confirm = self.find(dialog, "undoConfirm")
        self.assertEqual(dialog.current_id(), "newer")
        self.assertTrue(confirm.property("enabled"))
        self.press(dialog, Qt.Key.Key_Down)
        self.assertEqual((dialog.current, dialog.current_id()), (3, "older"))
        self.assertFalse(confirm.property("enabled"))
        self.assertEqual(self.find(dialog, "undoBanner").property("level"), "orange")
        self.press(dialog, Qt.Key.Key_Return)
        self.assertIsNone(dialog.selected_id)
        self.press(dialog, Qt.Key.Key_Up)
        self.assertEqual(dialog.current_id(), "newer")
        self.press(dialog, Qt.Key.Key_Return)
        self.assertEqual((dialog.result(), dialog.selected_id), (QDialog.DialogCode.Accepted, "newer"))

    def test_undo_search_finds_changes_by_description_and_file_name(self):
        batches = [{"id": "dune", "time": "2026-11-28T09:00:00", "description": "Applied 1 file",
                    "entries": [{"original": "/in/dune.mkv", "current": "/movies/Dune (2021).mkv"}]},
                   {"id": "show", "time": "2026-11-29T10:00:00", "description": "Renamed 2 files",
                    "entries": [{"original": "/in/e01.mkv"}, {"original": "/in/e02.mkv"}]},
                   {"id": "art", "time": "2026-11-29T11:00:00", "description": "Imported 3 posters", "entries": [{"original": "/in/poster.jpg"}]}]
        dialog = UndoDialog(batches)
        self.addCleanup(dialog.deleteLater)
        search = self.find(dialog, "undoSearch")
        self.assertEqual(dialog.current_id(), "art")

        search.setProperty("text", "dune 2021")
        self.assertEqual([row["id"] for row in dialog.changes.rows], ["", "dune"])
        self.assertEqual((dialog.current_id(), self.find(dialog, "undoConfirm").property("enabled")), ("dune", True))
        search.setProperty("text", "RENAMED")
        self.assertEqual([row["id"] for row in dialog.changes.rows if row["kind"] == "change"], ["show"])
        search.setProperty("text", "e0")
        self.assertEqual(dialog.current_id(), "show", "the chosen change stays chosen while it still matches")
        search.setProperty("text", "nothing like this")
        self.assertEqual((dialog.changes.rows, dialog.current_id()), ([], None))
        self.assertTrue(self.find(dialog, "undoNoMatches").property("visible"))
        self.assertFalse(self.find(dialog, "undoConfirm").property("enabled"))
        search.setProperty("text", "")
        self.assertEqual(len([row for row in dialog.changes.rows if row["kind"] == "change"]), 3)


if __name__ == "__main__":
    unittest.main()

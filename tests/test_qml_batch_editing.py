from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from mediaflo.core import SubtitleOptions, guess
from mediaflo.dialogs import BatchEditDialog, BatchRenameDialog, RenumberEpisodesDialog


class QmlBatchEditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def find(self, dialog, name):
        # Items made by a Repeater or a ListView are only in the visual tree, so walk it rather than using findChild.
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def rename_dialog(self):
        paths = [self.folder / f"Show{number}.mp4" for number in (1, 2, 3)]
        for path in paths:
            path.touch()
        items = [guess(path) for path in paths]
        dialog = BatchRenameDialog(items, items, SubtitleOptions(), True)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_batch_rename_inserts_the_counter_where_the_cursor_is_and_shows_the_new_names(self):
        dialog = self.rename_dialog()
        dialog.set_pattern("Episode  - Show")
        field = self.find(dialog, "renamePattern")
        self.assertEqual(field.property("text"), "Episode  - Show")
        field.setProperty("cursorPosition", 8)
        self.find(dialog, "renameInsertCounter").clicked.emit()
        self.assertEqual(dialog.pattern, "Episode <Inc Nr:01> - Show")
        self.assertEqual(field.property("text"), "Episode <Inc Nr:01> - Show")
        self.assertEqual(field.property("cursorPosition"), len("Episode <Inc Nr:01>"))
        self.assertEqual(dialog.model.rows[1]["target"], "Episode 02 - Show.mp4")
        self.assertEqual(self.find(dialog, "renameFiles").property("count"), 3)
        self.assertTrue(self.find(dialog, "renameAccept").property("enabled"))

    def test_batch_rename_options_and_move_buttons_act_on_the_dialog(self):
        dialog = self.rename_dialog()
        dialog.set_pattern("<Original> <Inc Nr:01>")
        self.find(dialog, "renameShareNumbers").toggled.emit(False)
        self.assertFalse(dialog.share_numbers)
        down = self.find(dialog, "renameMoveDown")
        self.assertFalse(down.property("enabled"))
        dialog.select_row(0)
        self.assertTrue(down.property("enabled"))
        down.clicked.emit()
        self.assertEqual([item.path.name for item in dialog.items], ["Show2.mp4", "Show1.mp4", "Show3.mp4"])
        self.assertEqual(self.find(dialog, "renameFiles").property("currentIndex"), 1)
        self.assertEqual(dialog.model.rows[1]["target"], "Show1 02.mp4")
        dialog.set_pattern("")
        self.assertFalse(self.find(dialog, "renameAccept").property("enabled"))

    def test_batch_edit_takes_typed_values_and_returns_to_a_bad_season(self):
        dialog = BatchEditDialog(2, {name: name.title() for name in BatchEditDialog.FIELDS})
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        QTest.qWaitForWindowExposed(dialog)
        season = self.find(dialog, "batchEdit_season")
        season.forceActiveFocus()
        QTest.keyClicks(dialog.view, "two")
        self.assertEqual(dialog.values(), {"season": "two"})
        self.find(dialog, "batchEdit_series").forceActiveFocus()
        with patch.object(QMessageBox, "warning") as warning:
            QTest.keyClick(dialog.view, Qt.Key.Key_Return)
        warning.assert_called_once()
        self.assertTrue(season.hasActiveFocus())
        season.setProperty("text", "")
        QTest.keyClicks(dialog.view, " 3 ")
        self.find(dialog, "batchEditApply").clicked.emit()
        self.assertEqual((dialog.result(), dialog.values()), (QDialog.DialogCode.Accepted, {"season": "3"}))

    def test_renumber_previews_the_numbers_set_in_qml_and_accepts(self):
        dialog = RenumberEpisodesDialog([("a.mp4", 1, 4), ("b.mp4", 1, None)])
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([row["now"] for row in dialog.model.rows], ["S01E04", "—"])
        self.find(dialog, "renumberStart").accepted.emit(5)
        self.find(dialog, "renumberStep").accepted.emit(3)
        self.assertEqual(dialog.numbers(), [5, 8])
        self.assertEqual([row["new"] for row in dialog.model.rows], ["S01E05", "S01E08"])
        self.find(dialog, "renumberAccept").clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)


if __name__ == "__main__":
    unittest.main()

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import time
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
        # The counter is in the Insert token menu, as is the original name.
        self.assertTrue(self.find(dialog, "renameInsertToken").property("visible"))
        counter = next(action.menu() for action in dialog.token_menu(8, 8).actions() if action.text() == "Counter")
        counter.actions()[0].trigger()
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

    def test_steps_are_added_edited_reordered_and_removed_from_the_dialog(self):
        dialog = self.rename_dialog()
        dialog.set_pattern("<Original>.x")
        steps = self.find(dialog, "renameSteps")
        self.assertFalse(steps.property("visible"))
        self.assertEqual([action.text() for action in dialog.step_menu().actions()], ["Replace", "Remove", "Insert", "Change case", "Separators"])
        dialog.add_step("replace")
        dialog.add_step("case")
        self.assertEqual(steps.property("count"), 2)
        dialog.set_step_field(0, "find", "SHOW")
        dialog.set_step_field(0, "replace", "Ep")
        self.assertEqual(dialog.model.rows[0]["target"], "Ep1.x.mp4")
        dialog.set_step_field(1, "mode", "upper")
        self.assertEqual(dialog.model.rows[0]["target"], "EP1.x.mp4")
        dialog.set_step_field(1, "mode", "nonsense")
        self.assertEqual(dialog.model.rows[0]["target"], "EP1.x.mp4")
        dialog.set_step_field(0, "enabled", False)
        self.assertEqual(dialog.model.rows[0]["target"], "SHOW1.x.mp4")
        dialog.move_step(1, 0)
        self.assertEqual([step.kind for step in dialog.steps], ["case", "replace"])
        dialog.set_step_field(1, "enabled", True)
        dialog.set_step_field(1, "regex", True)
        dialog.set_step_field(1, "find", "(")
        self.assertIn("regular expression", dialog.step_model.rows[1]["problem"])
        self.assertTrue(dialog.state["ready"])
        dialog.remove_step(1)
        dialog.remove_step(0)
        self.assertEqual(steps.property("count"), 0)

    def test_rows_can_be_left_out_and_problems_block_the_rename(self):
        dialog = self.rename_dialog()
        dialog.set_pattern("Episode <Inc Nr:01>")
        accept = self.find(dialog, "renameAccept")
        dialog.set_included(0, False)
        self.assertEqual([row["target"] for row in dialog.model.rows[1:]], ["Episode 01.mp4", "Episode 02.mp4"])
        self.assertTrue(dialog.model.rows[0]["muted"])
        self.assertEqual(len(dialog.plan), 2)
        dialog.set_pattern("Same")
        self.assertFalse(accept.property("enabled"))
        self.assertEqual(dialog.model.rows[1]["pill"], "Same name")
        dialog.set_included(1, False)
        self.assertTrue(accept.property("enabled"))
        dialog.set_pattern("<Nope> <Title>")
        self.assertIn("<Nope>", self.find(dialog, "renamePatternProblem").property("text"))
        self.assertFalse(accept.property("enabled"))

    def test_presets_are_saved_loaded_and_deleted_and_the_last_setup_comes_back(self):
        from PySide6.QtCore import QSettings
        settings = QSettings(str(self.folder / "s.ini"), QSettings.Format.IniFormat)
        settings.setValue("batch_rename/show_from_names", False)
        paths = [self.folder / f"Show{number}.mp4" for number in (1, 2)]
        for path in paths:
            path.touch()
        items = [guess(path) for path in paths]
        dialog = BatchRenameDialog(items, items, SubtitleOptions(), True, None, settings)
        self.addCleanup(dialog.deleteLater)
        dialog.set_pattern("Mine <Inc Nr:001>")
        dialog.add_step("case")
        dialog.set_step_field(0, "mode", "upper")
        with patch("mediaflo.dialogs.QInputDialog.getText", return_value=("Loud", True)):
            dialog.save_preset_as()
        self.assertEqual([action.text() for action in dialog.presets_menu().actions()], ["Save as…", "", "Loud", "", "Delete"])
        dialog.set_pattern("Other")
        dialog.remove_step(0)
        dialog.load_preset("Loud")
        self.assertEqual((dialog.pattern, dialog.steps[0].mode), ("Mine <Inc Nr:001>", "upper"))
        self.assertEqual(dialog.model.rows[1]["target"], "Mine 002.mp4")
        # Accepting keeps the setup for next time.
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.accept()
        again = BatchRenameDialog(items, items, SubtitleOptions(), True, None, settings)
        self.addCleanup(again.deleteLater)
        self.assertEqual((again.pattern, [step.kind for step in again.steps]), ("Mine <Inc Nr:001>", ["case"]))
        again.delete_preset("Loud")
        self.assertEqual([action.text() for action in again.presets_menu().actions()], ["Save as…"])

    def test_video_details_are_read_in_the_background_for_tokens(self):
        dialog = self.rename_dialog()
        details = {"quality": "4K", "codec": "H265", "hdr": "", "audio": "EAC3", "channels": "5.1", "minutes": 95}
        with patch("mediaflo.dialogs.read_media_details", return_value=details):
            dialog.set_pattern("<Resolution> <Video codec> <Audio> <Duration>")
            self.assertEqual(dialog.model.rows[0]["pill"], "Reading…")
            deadline = time.monotonic() + 5
            while dialog.model.rows[0]["pill"] and time.monotonic() < deadline:
                self.app.processEvents()
        self.assertEqual(dialog.model.rows[0]["target"], "4K H265 EAC3 5.1 1h35m.mp4")
        # All three files get the same name.
        self.assertFalse(dialog.state["ready"])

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

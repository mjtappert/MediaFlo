from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from mediaflo.dialogs import HealthCheckDialog, ResultsDialog


class QmlDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def find(self, dialog, name):
        # Items made by a Repeater are only in the visual tree, so walk it rather than using findChild.
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def test_health_check_offers_one_fix_per_problem_and_reports_the_one_clicked(self):
        rows = [("a.mp4", "faststart", "Index at the end"), ("b.mp4", "faststart", "Index at the end"),
                ("b.mp4", "duplicate", "Same size as c.mp4")]
        dialog = HealthCheckDialog(rows)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([fix["label"] for fix in dialog.fixes], ["Make fast start (2)", "Select duplicates (1)"])
        self.assertEqual(self.find(dialog, "healthTable").property("count"), 3)
        self.find(dialog, "healthFix_duplicate").clicked.emit()
        self.assertEqual((dialog.result(), dialog.action), (QDialog.DialogCode.Accepted, "duplicate"))

    def test_results_colour_the_whole_window_by_the_worst_result(self):
        dialog = ResultsDialog("Match results", "Matched 1 of 2 files.", [("a.mp4", "Done", ""), ("b.mp4", "Failed", "No match")])
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.view.rootObject().property("bannerLevel"), "red")
        self.assertEqual([row["level"] for row in dialog.model.rows], ["ready", "red"])
        self.find(dialog, "resultsClose").clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)


if __name__ == "__main__":
    unittest.main()

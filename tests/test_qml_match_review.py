from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo.core import Candidate, Item
from mediaflo.dialogs import MatchReviewDialog
from mediaflo.providers import TMDB


class MatchReviewQmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def find(self, dialog, name):
        # Delegates are only in the visual tree, so walk it rather than using findChild.
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def dialog(self, rows, **options):
        with patch.object(TMDB, "thumbnail", return_value=b""):
            dialog = MatchReviewDialog(rows, {"tmdb": "key"}, **options)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_clicks_in_the_lists_choose_and_the_match_button_follows(self):
        dune = [Candidate({"id": 1, "title": "Dune"}, "exact"), Candidate({"id": 2, "title": "Dune: Part Two"}, "weak")]
        dialog = self.dialog([(Item(path=Path("/m/Dune.mp4")), dune), (Item(path=Path("/m/home.mp4")), [])])
        files, results = self.find(dialog, "matchFiles"), self.find(dialog, "matchCandidates")
        self.assertEqual((files.property("currentIndex"), results.property("currentIndex")), (0, 1))
        results.picked.emit(2)
        self.assertEqual((dialog.choices[0].result["id"], results.property("currentIndex")), (2, 2))
        self.assertEqual(dialog.file_rows.rows[0]["pill"], "Different")
        dialog.select_file(1)
        self.assertEqual((files.property("currentIndex"), results.property("count"), dialog.state["detailTitle"]), (1, 1, "No match found"))
        self.find(dialog, "matchLeaveAll").clicked.emit()
        accept = self.find(dialog, "matchAccept")
        self.assertEqual((accept.property("text"), accept.property("enabled")), ("Match files", False))
        self.find(dialog, "matchTop").clicked.emit()
        self.assertEqual((accept.property("text"), dialog.selected()[0][1].result["id"]), ("Match 1 file", 1))
        accept.clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_a_search_from_the_field_replaces_the_files_results(self):
        dialog = self.dialog([(Item(path=Path("/m/home.mp4")), [])])
        field = self.find(dialog, "matchSearch")
        field.setProperty("text", "Arrival")
        with patch.object(TMDB, "search", return_value=[{"id": 7, "title": "Arrival"}]), patch.object(TMDB, "thumbnail", return_value=b""):
            field.accepted.emit()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and dialog.choices[0] is None:
                QThreadPool.globalInstance().waitForDone(50)
                self.app.processEvents()
        self.assertEqual(dialog.choices[0].result["id"], 7)
        self.assertEqual([row["title"] for row in dialog.results.rows], ["Leave unchanged", "Arrival · year unknown"])
        self.assertFalse(dialog.state["searching"])
        self.assertEqual(self.find(dialog, "matchCandidates").property("currentIndex"), 1)

    def test_the_order_lists_pick_the_window_kind_and_a_shows_own_order(self):
        show = Item(path=Path("/tv/Firefly - S01E01.mkv"), kind="tv")
        with patch.object(MatchReviewDialog, "request_orders"):
            dialog = self.dialog([(show, [Candidate({"id": 180, "name": "Firefly"}, "exact", source="tmdb")])])
            dialog.orders_loaded("tmdb-180", [("1", "DVD release", "dvd")])
            self.assertTrue(dialog.state["orderVisible"])
            self.find(dialog, "matchKind").chosen.emit("dvd")
            self.assertEqual((dialog.order_kind(), dialog.state["orderLabel"]), ("dvd", "DVD release"))
            self.find(dialog, "matchOrder").chosen.emit("0")
        self.assertEqual(dialog.chosen_orders(), {"tmdb-180": ("", "")})


if __name__ == "__main__":
    unittest.main()

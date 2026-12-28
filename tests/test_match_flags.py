from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mediaflo.core import Candidate, Item, match_flag_summary, match_flags, score_candidates
from mediaflo.dialogs import MatchReviewDialog
from mediaflo.providers import TMDB
from mediaflo.queue_store import QueueStore
from mediaflo.ui import MainWindow

WEAK = (("Title is {v0}% alike", 40, 67), ("Year differs from {v0}", -25, "1999"), ("Length differs: {v0}", -15, "90 min, file 150 min"),
        ("Another result has the same title", -15, ""))
STRONG = (("Title matches", 70, ""), ("Year matches", 20, "1999"), ("No other result has this title", 10, ""))


class MatchFlagTests(unittest.TestCase):
    def test_a_strong_match_has_no_flags(self):
        self.assertEqual(match_flags(STRONG), [])
        self.assertEqual(match_flags(()), [])
        self.assertIsNone(match_flag_summary([]))

    def test_flags_come_most_important_first_with_a_level(self):
        self.assertEqual(match_flags(WEAK), [("year", "Year differs", "orange"), ("runtime", "Runtime differs", "orange"),
                                              ("title", "Title only partly alike", "orange"), ("same_title", "Same title as another result", "muted")])

    def test_a_title_nearly_alike_is_muted_and_a_very_alike_one_is_not_flagged(self):
        self.assertEqual(match_flags((("Title is {v0}% alike", 50, 80),)), [("title", "Title only partly alike", "muted")])
        self.assertEqual(match_flags((("Title is {v0}% alike", 55, 92),)), [])

    def test_positive_reasons_and_unknown_ones_are_not_flags(self):
        self.assertEqual(match_flags((("Length matches ({v0} min)", 10, 120), ("Another source agrees", 5, ""), ("Something new", -1, ""))), [])

    def test_the_summary_names_the_first_and_counts_the_rest(self):
        self.assertEqual(match_flag_summary(match_flags(WEAK)), ("Year differs +3", "orange"))
        self.assertEqual(match_flag_summary(match_flags(WEAK[:2])), ("Year differs +1", "orange"))
        self.assertEqual(match_flag_summary(match_flags(WEAK[3:])), ("Same title as another result", "muted"))

    def test_scored_candidates_give_the_flags(self):
        item = Item(path=Path("/m/Dune.1999.mp4"), kind="movie", query="Dune 1999")
        found = score_candidates(item, [Candidate({"id": 1, "title": "Dune", "release_date": "1984-01-01"}, "exact"),
                                        Candidate({"id": 2, "title": "Dune", "release_date": "2021-01-01"}, "exact")])
        self.assertIn("year", [key for key, _label, _level in match_flags(found[0].reasons)])

    def test_the_reasons_are_saved_with_the_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "Dune.1999.mp4"
            video.write_bytes(b"x")
            item = Item(path=video, kind="movie", query="Dune")
            item.match_reasons = WEAK
            store = QueueStore(Path(directory) / "state")
            store.save([item])
            with patch("mediaflo.queue_store.read_existing"):
                loaded, _ = store.load()
            self.assertEqual(loaded[0].match_reasons, WEAK)
            self.assertEqual(match_flags(loaded[0].match_reasons)[0][0], "year")


class MatchFlagWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def find_all(self, parent, name):
        for child in parent.childItems():
            if child.objectName() == name and child.isVisible():
                yield child
            yield from self.find_all(child, name)

    def test_a_weak_row_shows_a_pill_with_the_score_in_its_tooltip_and_a_strong_row_shows_none(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings), patch.object(MainWindow, "state_root", return_value=folder):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            paths = [folder / "Weak.mp4", folder / "Strong.mp4"]
            for path in paths:
                path.touch()
            window.items = [Item(path, filename=path.name, media={}) for path in paths]
            for item, reasons, score in zip(window.items, (WEAK, STRONG), (31, 100)):
                item.matched, item.match_reasons, item.match_score = True, reasons, score
            window.show()
            window.refresh()
            for width in (560, 1600):
                window.resize(width, 900)
                QTest.qWait(50)
                pills = list(self.find_all(window.queue_view.root, "matchFlag"))
                self.assertEqual([pill.property("label") for pill in pills], ["Year differs +3"])
                self.assertIn("Match score 31 of 100", window.queue_view.rows.rows[0]["matchFlagTip"])
                self.assertIn("Year differs from 1999 -25", window.queue_view.rows.rows[0]["matchFlagTip"])
                self.assertEqual(window.queue_view.rows.rows[1]["matchFlag"], "")


class MatchFlagDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_each_weak_result_lists_at_most_two_flags_and_a_strong_one_none(self):
        weak = Candidate({"id": 1, "title": "Dune", "release_date": "1984-01-01"}, "close", score=30, reasons=WEAK)
        strong = Candidate({"id": 2, "title": "Dune", "release_date": "1999-01-01"}, "exact", score=100, reasons=STRONG)
        with patch.object(TMDB, "thumbnail", return_value=b""):
            dialog = MatchReviewDialog([(Item(path=Path("/m/Dune.1999.mp4")), [weak, strong])], {"tmdb": "key"})
        self.addCleanup(dialog.deleteLater)
        flags = [row["flags"] for row in dialog.results.rows]
        self.assertEqual(flags[0], [])
        self.assertEqual([flag["label"] for flag in flags[1]], ["Year differs", "Runtime differs"])
        self.assertEqual(flags[2], [])


if __name__ == "__main__":
    unittest.main()

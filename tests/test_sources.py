from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo.core import TMDB, Candidate, Item
from mediaflo.dialogs import MatchReviewDialog
from mediaflo.providers import TVMaze
from mediaflo.dialogs import ResultsDialog
from mediaflo.ui import MainWindow, gather_candidates


class GatherCandidatesTests(unittest.TestCase):
    def test_results_from_every_source_are_merged_by_confidence_then_preference(self):
        clients = {"tmdb": TMDB("key"), "tvmaze": TVMaze()}
        item = Item(path=Path("/tmp/Show.mp4"), query="Show", filename="Show.mp4")
        with patch.object(TMDB, "search", return_value=[{"id": 1, "title": "Showtime"}]), \
             patch.object(TVMaze, "search", return_value=[{"id": 9, "name": "Show", "poster_path": "https://img/s.jpg"}]), \
             patch.object(TMDB, "episode_by_title", return_value=None), patch.object(TVMaze, "episode_by_title", return_value=None):
            _, candidates, error = gather_candidates(clients, item)
        self.assertEqual(error, "")
        self.assertEqual([candidate.source for candidate in candidates], ["tvmaze", "tmdb"])

    def test_a_source_that_refuses_the_kind_does_not_hide_the_others(self):
        clients = {"tmdb": TMDB("key"), "tvmaze": TVMaze()}
        item = Item(path=Path("/tmp/Dune.mp4"), kind="movie", query="Dune", filename="Dune.mp4")
        with patch.object(TMDB, "search", return_value=[{"id": 2, "title": "Dune"}]), \
             patch.object(TMDB, "episode_by_title", return_value=None):
            _, candidates, error = gather_candidates(clients, item)
        self.assertEqual([candidate.source for candidate in candidates], ["tmdb"])
        self.assertEqual(error, "")

    def test_when_nothing_is_found_the_reasons_are_reported(self):
        clients = {"tvmaze": TVMaze()}
        item = Item(path=Path("/tmp/Dune.mp4"), kind="movie", query="Dune", filename="Dune.mp4")
        _, candidates, error = gather_candidates(clients, item)
        self.assertEqual(candidates, [])
        self.assertIn("TVmaze covers TV shows only", error)


class MatchReviewSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_each_poster_is_fetched_from_the_source_that_returned_it(self):
        item = Item(path=Path("/tmp/Show - S01E01.mp4"), kind="tv")
        candidates = [Candidate({"id": 1, "name": "Show", "poster_path": "/tmdb.jpg"}, "exact", source="tmdb"),
                      Candidate({"id": 9, "name": "Show", "poster_path": "https://img/tvmaze.jpg"}, "exact", source="tvmaze")]
        with patch.object(TMDB, "thumbnail", return_value=b"") as from_tmdb, \
             patch.object(TVMaze, "thumbnail", return_value=b"") as from_tvmaze:
            dialog = MatchReviewDialog([(item, candidates)], {"tmdb": "key", "tvmaze": ""})
            self.addCleanup(dialog.close)
            dialog.candidates.setCurrentRow(0)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not (from_tmdb.called and from_tvmaze.called):
                self.app.processEvents()
                time.sleep(0.005)
        from_tmdb.assert_called_once_with("/tmdb.jpg", "w185")
        from_tvmaze.assert_called_once_with("https://img/tvmaze.jpg", "w185")
        labels = [dialog.candidates.item(index).text() + " " + str(dialog.candidates.item(index).data(Qt.ItemDataRole.UserRole + 2))
                  for index in range(dialog.candidates.count())]
        self.assertTrue(any("TMDB" in label for label in labels))
        self.assertTrue(any("TVmaze" in label for label in labels))


if __name__ == "__main__":
    unittest.main()


class MatchAllSourceChoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        settings = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        settings.setValue("tmdb_key", "test-key")
        with patch("mediaflo.ui.QSettings", return_value=settings), patch("mediaflo.ui.read_existing"):
            self.window = MainWindow()
        self.addCleanup(self.close_window)

    def close_window(self):
        self.window.pool.waitForDone()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.close()
        self.window.deleteLater()

    def wait_for_worker(self):
        deadline = time.monotonic() + 5
        while (self.window.busy or self.window.jobs.active) and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)

    def test_one_source_is_the_only_one_searched(self):
        item = Item(path=self.folder / "Show - S01E01.mp4", kind="tv", query="Show", season=1, episode=1, filename="Show - S01E01.mp4")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        show = {"id": 9, "name": "Show", "first_air_date": "2020-01-01", "overview": "", "poster_path": ""}
        with patch("mediaflo.core.TMDB.search") as tmdb_search, \
             patch("mediaflo.core.TMDB.episode_by_title", return_value=None), \
             patch("mediaflo.providers.TVMaze.search", return_value=[show]) as tvmaze_search, \
             patch("mediaflo.providers.TVMaze.episode_by_title", return_value=None), \
             patch("mediaflo.providers.TVMaze.details", return_value=({"title": "Pilot"}, None)), \
             patch("mediaflo.providers.TVMaze.best_artwork", return_value=(None, "")), \
             patch.object(ResultsDialog, "exec", return_value=0):
            self.window.match_all("tvmaze")
            self.wait_for_worker()
        tmdb_search.assert_not_called()
        tvmaze_search.assert_called_once()
        self.assertTrue(item.matched)
        self.assertEqual(item.match_source, "tvmaze")

    def test_a_source_without_a_key_explains_and_does_nothing(self):
        item = Item(path=self.folder / "Show - S01E01.mp4", kind="tv", query="Show", season=1, episode=1, filename="Show - S01E01.mp4")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        with patch("mediaflo.core.TMDB.search") as tmdb_search, \
             patch("mediaflo.providers.TVDB.search") as tvdb_search, \
             patch.object(QMessageBox, "information") as information:
            self.window.match_all("tvdb")
            self.wait_for_worker()
        information.assert_called_once()
        self.assertIn("TheTVDB API key", information.call_args.args[2])
        tvdb_search.assert_not_called()
        tmdb_search.assert_not_called()
        self.assertFalse(item.matched)


class RematchAllTests(MatchAllSourceChoiceTests):
    def test_match_all_rematches_when_everything_is_already_matched(self):
        item = Item(path=self.folder / "Show - S01E01.mp4", kind="tv", query="Show", season=1, episode=1, filename="Show - S01E01.mp4",
                    matched=True, match_source="tvmaze", tmdb_id=9, match_signature=("tv", "Show", 1, 1))
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        show = {"id": 9, "name": "Show", "first_air_date": "2020-01-01", "overview": "", "poster_path": ""}
        with patch("mediaflo.providers.TVMaze.search", return_value=[show]) as tvmaze_search, \
             patch("mediaflo.providers.TVMaze.episode_by_title", return_value=None), \
             patch("mediaflo.providers.TVMaze.details", return_value=({"title": "Pilot"}, None)), \
             patch("mediaflo.providers.TVMaze.best_artwork", return_value=(None, "")), \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as question, \
             patch.object(QMessageBox, "information") as information, \
             patch.object(ResultsDialog, "exec", return_value=0):
            self.window.match_all("tvmaze")
            self.wait_for_worker()
        question.assert_called_once()
        information.assert_not_called()
        tvmaze_search.assert_called_once()
        self.assertEqual(item.values.get("title"), "Pilot")

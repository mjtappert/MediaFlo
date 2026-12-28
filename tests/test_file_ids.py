from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from mediaflo.core import TMDB, Candidate, guess, score_text
from mediaflo.file_ids import file_ids, name_hints
from mediaflo.matching import gather_candidates
from mediaflo.providers import TVDB, TVMaze

MOVIE_NFO = '<movie><title>The Matrix</title><uniqueid type="imdb">tt0133093</uniqueid><uniqueid type="tmdb" default="true">603</uniqueid></movie>'


def http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


class FileIdTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def write(self, relative, text=""):
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_name_hints_in_each_server_style(self):
        for text, expected in (("Movie {tmdb-603}", [("tmdb", "603")]), ("Movie [tmdbid-603]", [("tmdb", "603")]),
                               ("Movie {imdb-tt0133093}", [("imdb", "tt0133093")]), ("Show [tvdbid-81189]", [("tvdb", "81189")]),
                               ("Show {tvdb-81189}", [("tvdb", "81189")]), ("Plain name (1999)", [])):
            self.assertEqual(name_hints(text), expected, text)

    def test_a_movie_nfo_beside_the_video_gives_its_ids(self):
        video = self.write("Matrix.mkv")
        self.write("Matrix.nfo", MOVIE_NFO)
        self.assertEqual(file_ids(guess(video), probe=lambda path: {}),
                         [("imdb", "tt0133093", "nfo"), ("tmdb", "603", "nfo")])

    def test_kodi_id_elements_and_movie_nfo_in_a_folder_of_one_video(self):
        video = self.write("Matrix/film.mkv")
        self.write("Matrix/movie.nfo", "<movie><tmdbid>603</tmdbid><imdbid>tt0133093</imdbid></movie>")
        self.assertEqual({found[:2] for found in file_ids(guess(video), probe=lambda path: {})}, {("tmdb", "603"), ("imdb", "tt0133093")})
        self.write("Matrix/other.mkv")
        self.assertEqual(file_ids(guess(video), probe=lambda path: {}), [])

    def test_a_broken_or_wrong_kind_of_nfo_gives_nothing(self):
        video = self.write("Matrix.mkv")
        self.write("Matrix.nfo", "<movie><uniqueid")
        self.assertEqual(file_ids(guess(video), probe=lambda path: {}), [])
        self.write("Matrix.nfo", '<episodedetails><uniqueid type="tmdb">5</uniqueid></episodedetails>')
        self.assertEqual(file_ids(guess(video), probe=lambda path: {}), [])

    def test_tags_in_the_video(self):
        video = self.write("Matrix.mkv")
        probe = lambda path: {"format": {"tags": {"TMDB": "603", "IMDB": "nonsense"}}}  # noqa: E731
        self.assertEqual(file_ids(guess(video), probe=probe), [("tmdb", "603", "tags")])

    def test_a_show_gets_its_ids_from_tvshow_nfo_and_the_show_folder_not_the_episode(self):
        video = self.write("Show (2008) [tvdbid-81189]/Season 01/Show - S01E02.mkv")
        self.write("Show (2008) [tvdbid-81189]/Season 01/Show - S01E02.nfo", '<episodedetails><uniqueid type="tmdb">999</uniqueid></episodedetails>')
        self.assertEqual(file_ids(guess(video), probe=lambda path: {}), [("tvdb", "81189", "folder")])
        self.write("Show (2008) [tvdbid-81189]/tvshow.nfo", '<tvshow><uniqueid type="tmdb">1396</uniqueid></tvshow>')
        self.assertEqual(file_ids(guess(video), probe=lambda path: {}), [("tmdb", "1396", "nfo"), ("tvdb", "81189", "folder")])


class GatherByIdTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.tmdb = TMDB("key")
        patcher = patch("mediaflo.file_ids._probe", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def video(self, relative):
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        return path

    def test_an_id_from_the_nfo_is_looked_up_directly_and_very_sure_without_searching(self):
        video = self.video("The Matrix (1999).mkv")
        video.with_suffix(".nfo").write_text(MOVIE_NFO)
        movie = {"id": 603, "title": "The Matrix", "release_date": "1999-03-31"}
        with patch.object(self.tmdb, "get", return_value=movie) as get, patch.object(self.tmdb, "search") as search, \
                patch.object(self.tmdb, "episode_by_title", return_value=None):
            _, candidates, error = gather_candidates({"tmdb": self.tmdb}, guess(video))
        search.assert_not_called()
        self.assertEqual([call.args[0] for call in get.call_args_list], ["movie/603"])
        self.assertEqual((len(candidates), error), (1, ""))
        self.assertEqual((candidates[0].score, candidates[0].id_origin), (95, "nfo"))
        self.assertEqual(score_text(candidates[0].reasons), "ID from its .nfo file +95")

    def test_an_imdb_id_alone_goes_through_tmdb_find(self):
        video = self.video("The Matrix {imdb-tt0133093}.mkv")
        found = {"movie_results": [{"id": 603, "title": "The Matrix", "release_date": "1999-03-31"}], "tv_results": []}
        with patch.object(self.tmdb, "get", return_value=found) as get, patch.object(self.tmdb, "search") as search:
            _, candidates, _ = gather_candidates({"tmdb": self.tmdb}, guess(video))
        search.assert_not_called()
        self.assertEqual(get.call_args.args, ("find/tt0133093",))
        self.assertEqual(get.call_args.kwargs, {"external_source": "imdb_id"})
        self.assertEqual((candidates[0].result["id"], candidates[0].id_origin, candidates[0].score), (603, "folder", 95))

    def test_an_id_for_a_source_the_user_does_not_have_is_ignored(self):
        video = self.video("The Matrix (1999) {tvdb-169}.mkv")
        results = [{"id": 603, "title": "The Matrix", "release_date": "1999-03-31"}]
        with patch.object(self.tmdb, "get") as get, patch.object(self.tmdb, "search", return_value=results), \
                patch.object(self.tmdb, "episode_by_title", return_value=None):
            _, candidates, _ = gather_candidates({"tmdb": self.tmdb}, guess(video))
        get.assert_not_called()
        self.assertEqual(candidates[0].id_origin, "")

    def test_a_title_that_contradicts_the_name_falls_back_to_search_and_says_why(self):
        video = self.video("The Matrix (1999) {tmdb-1396}.mkv")
        wrong = {"id": 1396, "name": "Breaking Bad", "first_air_date": "2008-01-20"}
        movie = {"id": 603, "title": "The Matrix", "release_date": "1999-03-31"}
        with patch.object(self.tmdb, "get", return_value={**wrong, "title": "Breaking Bad"}), \
                patch.object(self.tmdb, "search", return_value=[movie]) as search, patch.object(self.tmdb, "episode_by_title", return_value=None):
            _, candidates, _ = gather_candidates({"tmdb": self.tmdb}, guess(video))
        search.assert_called_once()
        self.assertEqual(candidates[0].result["id"], 603)
        self.assertEqual(candidates[0].id_origin, "")
        self.assertIn("TMDB 1396 is not used: its year is 2008, the name says 1999", score_text(candidates[0].reasons))

    def test_a_year_one_apart_is_trusted(self):
        video = self.video("The Matrix (2000) {tmdb-603}.mkv")
        movie = {"id": 603, "title": "The Matrix", "release_date": "1999-03-31"}
        with patch.object(self.tmdb, "get", return_value=movie):
            _, candidates, _ = gather_candidates({"tmdb": self.tmdb}, guess(video))
        self.assertEqual(candidates[0].score, 95)

    def test_an_id_that_tmdb_does_not_know_falls_back_to_search(self):
        video = self.video("The Matrix {tmdb-1}.mkv")
        movie = {"id": 603, "title": "The Matrix", "release_date": "1999-03-31"}
        with patch.object(self.tmdb, "get", side_effect=http_error(404)), patch.object(self.tmdb, "search", return_value=[movie]), \
                patch.object(self.tmdb, "episode_by_title", return_value=None):
            _, candidates, _ = gather_candidates({"tmdb": self.tmdb}, guess(video))
        self.assertEqual((candidates[0].result["id"], candidates[0].id_origin), (603, ""))

    def test_a_show_id_from_the_folder_is_used_with_the_episode_numbers_from_the_filename(self):
        video = self.video("Breaking Bad (2008) [tvdbid-81189]/Season 01/Breaking Bad - S01E02.mkv")
        tvdb = TVDB("key")
        series = {"id": 81189, "name": "Breaking Bad", "year": "2008", "firstAired": "2008-01-20"}
        with patch.object(tvdb, "get", return_value=series) as get, patch.object(tvdb, "search") as search:
            item, candidates, _ = gather_candidates({"tvdb": tvdb}, guess(video))
        search.assert_not_called()
        self.assertEqual(get.call_args.args, ("series/81189",))
        self.assertEqual((candidates[0].source, candidates[0].result["id"], candidates[0].id_origin), ("tvdb", 81189, "folder"))
        self.assertEqual((item.kind, item.season, item.episode), ("tv", 1, 2))

    def test_tvmaze_looks_a_show_up_by_its_tvdb_id_and_tmdb_is_not_asked_for_a_movie_only_id(self):
        video = self.video("Breaking Bad [tvdbid-81189]/Season 01/Breaking Bad - S01E02.mkv")
        tvmaze = TVMaze()
        show = {"id": 169, "name": "Breaking Bad", "premiered": "2008-01-20", "summary": "<p>x</p>"}
        with patch.object(tvmaze, "get", return_value=show) as get:
            _, candidates, _ = gather_candidates({"tvmaze": tvmaze}, guess(video))
        self.assertEqual((get.call_args.args, get.call_args.kwargs), (("lookup/shows",), {"thetvdb": "81189"}))
        self.assertEqual((candidates[0].source, candidates[0].result["id"], candidates[0].score), ("tvmaze", 169, 95))

    def test_a_manually_changed_search_ignores_the_ids(self):
        video = self.video("The Matrix {tmdb-603}.mkv")
        item = guess(video)
        item.query = "Something else"
        results = [{"id": 5, "title": "Something else", "release_date": ""}]
        with patch.object(self.tmdb, "get") as get, patch.object(self.tmdb, "search", return_value=results), \
                patch.object(self.tmdb, "episode_by_title", return_value=None):
            _, candidates, _ = gather_candidates({"tmdb": self.tmdb}, item)
        get.assert_not_called()
        self.assertEqual(candidates[0].id_origin, "")

    def test_files_without_ids_search_as_before(self):
        video = self.video("The Matrix (1999).mkv")
        results = [{"id": 603, "title": "The Matrix", "release_date": "1999-03-31"}]
        with patch.object(self.tmdb, "search", return_value=results) as search, patch.object(self.tmdb, "episode_by_title", return_value=None):
            _, candidates, _ = gather_candidates({"tmdb": self.tmdb}, guess(video))
        search.assert_called_once()
        self.assertEqual(candidates[0].id_origin, "")


class ProviderIdLookupTests(unittest.TestCase):
    def test_tvdb_movie_id_is_shaped_like_a_search_result_and_a_missing_one_is_none(self):
        tvdb = TVDB("key")
        with patch.object(tvdb, "get", return_value={"id": 5, "name": "Heat", "year": "1995"}):
            self.assertEqual(tvdb.by_id("movie", 5)["release_date"], "1995")
        with patch.object(tvdb, "get", side_effect=http_error(404)):
            self.assertIsNone(tvdb.by_id("movie", 5))

    def test_tmdb_find_returns_none_without_a_result(self):
        tmdb = TMDB("key")
        with patch.object(tmdb, "get", return_value={"movie_results": [], "tv_results": []}):
            self.assertIsNone(tmdb.by_external_id("movie", "imdb", "tt0133093"))


if __name__ == "__main__":
    unittest.main()

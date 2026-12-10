from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mediaflo.core import ORGANIZED_TV_FOLDERS, FolderLayout, Item
from mediaflo.posters import best_poster, poster_jobs, poster_options, poster_stem, show_folder, write_poster


def client(source, responses, artwork_language="en"):
    fake = Mock()
    fake.source = source
    fake.artwork_language = artwork_language
    fake.get.side_effect = lambda endpoint, **params: responses[endpoint]
    return fake


class PosterOptionTests(unittest.TestCase):
    def test_tmdb_show_and_season_posters_include_images_in_every_language(self):
        tmdb = client("tmdb", {"tv/5/images": {"posters": [{"file_path": "/show.jpg", "width": 1000, "height": 1500}]},
                               "tv/5/season/2/images": {"posters": [{"file_path": "/s2.jpg"}]}})
        self.assertEqual(poster_options(tmdb, 5), [{"file_path": "/show.jpg", "width": 1000, "height": 1500, "source": "tmdb"}])
        self.assertEqual(poster_options(tmdb, 5, 2)[0]["file_path"], "/s2.jpg")
        # Every language is asked for, and the Artwork language ranks them, so a language with none still gets posters.
        self.assertEqual(tmdb.get.call_args_list[0].kwargs, {"language": None})

    def test_tvdb_uses_series_posters_and_the_official_seasons_posters(self):
        tvdb = client("tvdb", {
            "series/7/extended": {"artworks": [{"image": "https://tvdb/poster.jpg", "type": 2, "width": 680, "height": 1000, "language": "eng"},
                                               {"image": "https://tvdb/banner.jpg", "type": 1}],
                                  "seasons": [{"id": 70, "number": 1, "type": {"type": "official"}},
                                              {"id": 71, "number": 1, "type": {"type": "dvd"}}]},
            "seasons/70/extended": {"artwork": [{"image": "https://tvdb/s1.jpg", "type": 7}, {"image": "https://tvdb/s1-banner.jpg", "type": 6}]},
        })
        self.assertEqual([option["file_path"] for option in poster_options(tvdb, 7)], ["https://tvdb/poster.jpg"])
        self.assertEqual(poster_options(tvdb, 7)[0]["iso_639_1"], "en")
        self.assertEqual([option["file_path"] for option in poster_options(tvdb, 7, 1)], ["https://tvdb/s1.jpg"])

    def test_tvmaze_uses_the_show_image_and_season_images(self):
        tvmaze = client("tvmaze", {"shows/3": {"image": {"original": "https://maze/show.jpg"}},
                                   "shows/3/seasons": [{"number": 1, "image": {"original": "https://maze/s1.jpg"}}, {"number": 2, "image": None}]})
        self.assertEqual([option["file_path"] for option in poster_options(tvmaze, 3)], ["https://maze/show.jpg"])
        self.assertEqual([option["file_path"] for option in poster_options(tvmaze, 3, 1)], ["https://maze/s1.jpg"])
        self.assertEqual(poster_options(tvmaze, 3, 2), [])

    def test_best_poster_downloads_the_highest_ranked_option(self):
        tmdb = client("tmdb", {"tv/5/images": {"posters": [{"file_path": "/small.jpg", "width": 500, "height": 750},
                                                           {"file_path": "/large.jpg", "width": 2000, "height": 3000}]}})
        tmdb.artwork.return_value = (b"image", "jpeg")
        self.assertEqual(best_poster(tmdb, 5), (b"image", "jpeg"))
        tmdb.artwork.assert_called_once_with("/large.jpg")


class PosterSettingTests(unittest.TestCase):
    def test_the_one_poster_setting_from_before_covers_both_until_either_is_changed(self):
        from PySide6.QtCore import QSettings
        from mediaflo import appsettings

        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            self.assertEqual(appsettings.poster_kinds(settings), ())
            settings.setValue("output/write_posters", True)
            self.assertEqual(appsettings.poster_kinds(settings), ("show", "season"))
            appsettings.set_poster_kinds(settings, ("season",))
            self.assertEqual(appsettings.poster_kinds(settings), ("season",))
            self.assertFalse(settings.contains("output/write_posters"))


class PosterFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_names_and_show_folder_rules(self):
        self.assertEqual((poster_stem(), poster_stem(1), poster_stem(0)), ("Poster", "Season 01", "Season 00"))
        self.assertEqual(show_folder(self.folder / "Show" / "Season 01" / "e.mp4"), self.folder / "Show")
        self.assertEqual(show_folder(self.folder / "Out" / "Show (2020)" / "Season 02" / "e.mp4", FolderLayout(tv=ORGANIZED_TV_FOLDERS)), self.folder / "Out" / "Show (2020)")
        self.assertIsNone(show_folder(self.folder / "Downloads" / "e.mp4"))

    def test_the_best_poster_never_replaces_an_existing_one(self):
        existing = self.folder / "Poster.jpg"
        existing.write_bytes(b"mine")
        self.assertEqual(write_poster(self.folder, "Poster", b"new", "jpeg", chosen=False), ([], []))
        self.assertEqual(existing.read_bytes(), b"mine")
        created, replaced = write_poster(self.folder, "Season 01", b"new", "png", chosen=False)
        self.assertEqual(created, [str(self.folder / "Season 01.png")])
        self.assertEqual(replaced, [])

    def test_a_chosen_poster_replaces_existing_ones_and_records_them_for_undo(self):
        (self.folder / "Poster.jpg").write_bytes(b"old jpg")
        created, replaced = write_poster(self.folder, "Poster", b"\x89PNG new", "png", chosen=True)
        self.assertEqual(created, [str(self.folder / "Poster.png")])
        self.assertEqual(replaced, [{"path": str(self.folder / "Poster.jpg"), "data": b"old jpg"}])
        self.assertFalse((self.folder / "Poster.jpg").exists())
        self.assertEqual((self.folder / "Poster.png").read_bytes(), b"\x89PNG new")

    def test_jobs_cover_each_show_and_season_once(self):
        season = self.folder / "Show" / "Season 01"
        first = Item(path=season / "e1.mp4", kind="tv", season=1, tmdb_id=5, match_source="tmdb")
        second = Item(path=season / "e2.mp4", kind="tv", season=1, tmdb_id=5, match_source="tmdb")
        loose = Item(path=self.folder / "e3.mp4", kind="tv", season=1, tmdb_id=5, match_source="tmdb")
        movie = Item(path=season / "m.mp4", kind="movie", tmdb_id=9)
        jobs = poster_jobs([first, second, loose, movie], )
        self.assertEqual([(job[0], job[1], job[2], job[3], job[4]) for job in jobs],
                         [(self.folder / "Show", "Poster", ("tmdb", 5), None, first), (self.folder / "Show", "Season 01", ("tmdb", 5), 1, first)])


class WriteShowPostersTests(unittest.TestCase):
    def test_chosen_and_best_posters_are_written_once_for_a_batch_with_undo_records(self):
        from mediaflo.artwork import write_server_artwork

        with tempfile.TemporaryDirectory() as directory:
            season = Path(directory) / "Show" / "Season 02"
            season.mkdir(parents=True)
            items = [Item(path=season / f"e{number}.mp4", kind="tv", season=2, tmdb_id=5, match_source="tmdb") for number in (1, 2, 3)]
            for item in items:
                item.undo_log = {"created": [], "replaced": []}
            choices = {("tmdb", 5, None): (b"chosen", "jpeg", "file.jpg")}
            with patch("mediaflo.providers.make_client"), patch("mediaflo.artwork.best_poster", return_value=(b"best", "png")) as best:
                warnings = write_server_artwork(items, None, {"tmdb": "key"}, ("en", "en", "US"), choices, ("show", "season"), ())
            self.assertEqual(warnings, {})
            # Named for Plex, unless chosen otherwise: poster in the show folder, SeasonNN in the season folder.
            self.assertEqual((season.parent / "poster.jpg").read_bytes(), b"chosen")
            self.assertEqual((season / "Season02.png").read_bytes(), b"best")
            # Three episodes of one season: the season poster is downloaded and written once.
            best.assert_called_once()
            self.assertEqual(sorted(Path(path).name for path in items[0].undo_log["created"]), ["Season02.png", "poster.jpg"])
            self.assertEqual(items[1].undo_log["created"], [])
            with patch("mediaflo.providers.make_client"), patch("mediaflo.artwork.best_poster", return_value=(b"other", "png")) as best:
                write_server_artwork(items, None, {"tmdb": "key"}, ("en", "en", "US"), {}, ("show", "season"), ())
            # Already there: nothing is downloaded or replaced.
            best.assert_not_called()
            self.assertEqual((season / "Season02.png").read_bytes(), b"best")

    def test_mediaflo_names_put_the_season_poster_in_its_folder_and_an_existing_one_counts_whatever_its_case(self):
        from mediaflo.artwork import NAMING, write_server_artwork

        with tempfile.TemporaryDirectory() as directory:
            season = Path(directory) / "Show" / "Season 02"
            season.mkdir(parents=True)
            (season.parent / "POSTER.JPG").write_bytes(b"mine")
            item = Item(path=season / "e1.mp4", kind="tv", season=2, tmdb_id=5, match_source="tmdb")
            item.undo_log = {}
            with patch("mediaflo.providers.make_client"), patch("mediaflo.artwork.best_poster", return_value=(b"best", "jpeg")):
                write_server_artwork([item], None, {"tmdb": "key"}, ("en", "en", "US"), {}, ("show", "season"), (), NAMING["mediaflo"])
            self.assertEqual((season.parent / "POSTER.JPG").read_bytes(), b"mine")
            # The season poster goes in its season folder.
            self.assertEqual((season / "Season 02.jpg").read_bytes(), b"best")
            self.assertFalse((season.parent / "Season 02.jpg").exists())


if __name__ == "__main__":
    unittest.main()

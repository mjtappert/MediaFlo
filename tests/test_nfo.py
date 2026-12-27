from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo.core import Item, SubtitleOptions
from mediaflo.dialogs import SettingsDialog
from mediaflo.nfo import build_nfo, write_nfo


class NfoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_movie_nfo_has_title_year_plot_genres_and_tmdb_id(self):
        item = Item(path=self.folder / "Dune.mp4", kind="movie", match_source="tmdb", tmdb_id=438631,
                    values={"title": "Dune", "date": "2021-10-22", "description": "Desert planet.", "genre": "Science Fiction, Adventure",
                            "content_rating": "PG-13"})
        root = ET.fromstring(build_nfo(item))
        self.assertEqual(root.tag, "movie")
        self.assertEqual(root.findtext("title"), "Dune")
        self.assertEqual(root.findtext("year"), "2021")
        self.assertEqual(root.findtext("plot"), "Desert planet.")
        self.assertEqual(root.findtext("mpaa"), "PG-13")
        self.assertEqual([genre.text for genre in root.findall("genre")], ["Science Fiction", "Adventure"])
        unique = root.find("uniqueid")
        self.assertEqual((unique.get("type"), unique.get("default"), unique.text), ("tmdb", "true", "438631"))

    def test_episode_nfo_has_season_episode_and_show(self):
        item = Item(path=self.folder / "Show - S01E02.mp4", kind="tv", season=1, episode=2, match_source="tvmaze", tmdb_id=9,
                    values={"title": "Pilot", "series": "Show", "date": "2020-01-02", "network": "HBO",
                            "content_rating": "TV-MA"})
        root = ET.fromstring(build_nfo(item))
        self.assertEqual(root.tag, "episodedetails")
        self.assertEqual((root.findtext("showtitle"), root.findtext("season"), root.findtext("episode")), ("Show", "1", "2"))
        self.assertEqual(root.findtext("aired"), "2020-01-02")
        self.assertEqual(root.findtext("studio"), "HBO")
        self.assertEqual(root.findtext("mpaa"), "TV-MA")
        self.assertEqual(root.find("uniqueid").get("type"), "tvmaze")

    def test_special_characters_are_escaped(self):
        item = Item(path=self.folder / "A & B.mp4", kind="movie", values={"title": "A & B <Cut>"})
        self.assertEqual(ET.fromstring(build_nfo(item)).findtext("title"), "A & B <Cut>")

    def test_credits_use_reviewed_values_and_studios_take_precedence_over_network(self):
        item = Item(path=self.folder / "Show.mkv", kind="tv", locks={"directors"},
                    existing={"directors": "Original Director"},
                    values={"directors": "Proposed Director", "producers": "Producer", "cast": "Lead; Guest",
                            "studio": "First Studio; Second Studio", "network": "Network", "viewer_score": "8.4"})
        root = ET.fromstring(build_nfo(item))
        self.assertEqual(root.findtext("director"), "Original Director")
        self.assertEqual(root.findtext("producer"), "Producer")
        self.assertEqual([actor.text for actor in root.findall("actor/name")], ["Lead", "Guest"])
        self.assertEqual([studio.text for studio in root.findall("studio")], ["First Studio", "Second Studio"])
        self.assertEqual(root.findtext("ratings/rating/value"), "8.4")
        self.assertIsNone(root.find("mpaa"))

    def test_an_existing_nfo_is_never_replaced(self):
        target = self.folder / "Dune (2021).mp4"
        target.touch()
        existing = self.folder / "Dune (2021).nfo"
        existing.write_text("mine", encoding="utf-8")
        item = Item(path=target, kind="movie", values={"title": "Dune"})
        warnings = write_nfo(item, target)
        self.assertEqual(existing.read_text(encoding="utf-8"), "mine")
        self.assertEqual(len(warnings), 1)

    def test_a_new_nfo_is_written_beside_the_video(self):
        target = self.folder / "Dune (2021).mp4"
        item = Item(path=target, kind="movie", values={"title": "Dune", "date": "2021-10-22"})
        self.assertEqual(write_nfo(item, target), [])
        self.assertTrue((self.folder / "Dune (2021).nfo").read_text(encoding="utf-8").startswith("<?xml"))
        self.assertFalse(list(self.folder.glob(".mediaflo-*")))


class NfoSettingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_nfo_files_are_off_by_default(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = QSettings(str(Path(directory.name) / "s.ini"), QSettings.Format.IniFormat)
        dialog = SettingsDialog(settings, "system", SubtitleOptions(), None)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.write_mode.currentData(), "embed")

    def test_what_applying_writes_starts_as_the_settings_before_it_had(self):
        from mediaflo import appsettings
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = QSettings(str(Path(directory.name) / "s.ini"), QSettings.Format.IniFormat)
        cases = {(False, False): "embed", (True, False): "embed_images", (True, True): "embed_images_nfo", (False, True): "embed_nfo"}
        for (images, nfo), mode in cases.items():
            settings.setValue("artwork/save_sidecar", images)
            settings.setValue("output/write_nfo", nfo)
            self.assertEqual(appsettings.write_mode(settings), mode)
        appsettings.set_write_mode(settings, "images_nfo")
        self.assertEqual((appsettings.embeds(settings), appsettings.writes_nfo(settings),
                          settings.value("artwork/save_sidecar", type=bool)), (False, True, True))
        # A setup with .nfo files but no images keeps that as a choice of its own.
        settings.setValue("output/write_mode", "embed_nfo")
        dialog = SettingsDialog(settings, "system", SubtitleOptions(), None)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.write_mode.currentData(), "embed_nfo")
        self.assertEqual(dialog.write_mode.count(), 5)


if __name__ == "__main__":
    unittest.main()

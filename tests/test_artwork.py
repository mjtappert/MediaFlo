from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
import unittest.mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from mediaflo import artwork
from mediaflo.core import FolderLayout, Item


def jpeg(width, height):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.darkCyan)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPEG")
    return bytes(buffer.data())


class FakeClient:
    """A metadata source answering with canned images, and downloading each as small bytes named after its path."""

    def __init__(self, source, responses):
        self.source, self.responses, self.artwork_language = source, responses, "en"
        self.downloads = []

    def get(self, endpoint, **_params):
        return self.responses.get(endpoint, {})

    def artwork(self, path):
        self.downloads.append(path)
        return (jpeg(1920, 1080) if "back" in path else path.encode()), ("png" if path.endswith(".png") else "jpeg")


TMDB_IMAGES = {"backdrops": [{"file_path": "/back-text.jpg", "iso_639_1": "en", "width": 1920, "height": 1080},
                             {"file_path": "/back-small.jpg", "iso_639_1": None, "width": 1280, "height": 720},
                             {"file_path": "/back-big.jpg", "iso_639_1": None, "width": 3840, "height": 2160}],
               "logos": [{"file_path": "/logo.svg", "iso_639_1": "en"}, {"file_path": "/logo.png", "iso_639_1": "en"}]}


class ArtOptionsTests(unittest.TestCase):
    def test_tmdb_backgrounds_have_no_words_landscapes_do_and_logos_are_pngs(self):
        client = FakeClient("tmdb", {"tv/1396/images": TMDB_IMAGES})
        self.assertEqual([option["file_path"] for option in artwork.art_options(client, "tv", 1396, "background")], ["/back-big.jpg", "/back-small.jpg"])
        self.assertEqual([option["file_path"] for option in artwork.art_options(client, "tv", 1396, "landscape")], ["/back-text.jpg"])
        self.assertEqual([option["file_path"] for option in artwork.art_options(client, "tv", 1396, "logo")], ["/logo.png"])
        self.assertEqual(artwork.art_options(client, "tv", 1396, "banner"), [])

    def test_thetvdb_artwork_is_picked_by_its_type_for_shows_and_movies(self):
        series = {"artworks": [{"type": 23, "image": "https://tvdb/logo.png"}, {"type": 1, "image": "https://tvdb/banner.jpg"},
                               {"type": 5, "image": "https://tvdb/icon.jpg"}]}
        movie = {"artworks": [{"type": 25, "image": "https://tvdb/movie-logo.png"}, {"type": 23, "image": "https://tvdb/wrong.png"}]}
        client = FakeClient("tvdb", {"series/81189/extended": series, "movies/42/extended": movie})
        pick = lambda media, identifier, key: [option["file_path"] for option in artwork.art_options(client, media, identifier, key)]
        self.assertEqual(pick("tv", 81189, "logo"), ["https://tvdb/logo.png"])
        self.assertEqual(pick("tv", 81189, "banner"), ["https://tvdb/banner.jpg"])
        self.assertEqual(pick("tv", 81189, "square"), ["https://tvdb/icon.jpg"])
        self.assertEqual(pick("movie", 42, "logo"), ["https://tvdb/movie-logo.png"])

    def test_tvmaze_has_show_backgrounds_and_banners(self):
        images = [{"type": "background", "resolutions": {"original": {"url": "https://tvmaze/bg.jpg", "width": 1920, "height": 1080}}},
                  {"type": "banner", "resolutions": {"original": {"url": "https://tvmaze/banner.jpg"}}},
                  {"type": "poster", "resolutions": {"original": {"url": "https://tvmaze/poster.jpg"}}}]
        client = FakeClient("tvmaze", {"shows/82/images": images})
        self.assertEqual([option["file_path"] for option in artwork.art_options(client, "tv", 82, "background")], ["https://tvmaze/bg.jpg"])
        self.assertEqual([option["file_path"] for option in artwork.art_options(client, "tv", 82, "banner")], ["https://tvmaze/banner.jpg"])
        self.assertEqual(artwork.art_options(client, "tv", 82, "logo"), [])

    def test_square_art_falls_back_to_a_square_cut_from_the_background(self):
        QApplication.instance() or QApplication([])
        client = FakeClient("tmdb", {"movie/42/images": TMDB_IMAGES})
        data, image_type = artwork.best_art(client, "movie", 42, "square")
        square = QImage.fromData(data)
        self.assertEqual((square.width(), square.height(), image_type), (1080, 1080, "jpeg"))


def poster_with_words_at_the_top(width=200, height=300, words=90):
    """A poster whose top `words` rows are busy black and white strokes, like a title, over a plain picture."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.darkCyan)
    for y in range(words):
        for x in range(width):
            if (x // 3 + y // 7) % 2:
                image.setPixelColor(x, y, Qt.GlobalColor.white)
            else:
                image.setPixelColor(x, y, Qt.GlobalColor.black)
    return image


class SquareCropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_square_avoids_the_words_on_a_poster(self):
        x, y, side = artwork.auto_square(poster_with_words_at_the_top())
        self.assertEqual((x, side), (0, 200))
        self.assertGreaterEqual(y, 85)

    def test_a_square_from_the_editor_is_cut_where_it_says(self):
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        poster_with_words_at_the_top().save(buffer, "PNG")
        square = QImage.fromData(artwork.square_from(bytes(buffer.data()), (0.1, 0.0, 0.5)))
        self.assertEqual((square.width(), square.height()), (100, 100))
        # The top of the poster, where the busy rows are, is what was kept.
        self.assertIn(square.pixelColor(50, 2).name(), ("#ffffff", "#000000", "#fefefe", "#010101"))

    def test_the_crop_editor_starts_where_mediaflo_chose_and_can_be_moved_and_put_back(self):
        from mediaflo.crop_dialog import SquareCropDialog

        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        poster_with_words_at_the_top().save(buffer, "PNG")
        dialog = SquareCropDialog(bytes(buffer.data()))
        start = dialog.crop
        self.assertGreater(start[1], 0.25)
        dialog.view.set_square(0, 0, 200)
        self.assertEqual(dialog.crop, (0, 0, 1))
        dialog.view.set_square(0, 500, 100)
        self.assertAlmostEqual(dialog.crop[1], 200 / 300)
        self.assertEqual(dialog.size.value(), 50)


def episode(path, series="Bluey"):
    return Item(path=Path(path), kind="tv", season=1, episode=1, tmdb_id=82728, match_source="tmdb",
                values={"series": series, "title": "Magic Xylophone"}, undo_log={})


def movie(path):
    return Item(path=Path(path), tmdb_id=438631, match_source="tmdb", values={"title": "Dune", "date": "2021-09-15"}, undo_log={})


class PlacesTests(unittest.TestCase):
    def test_show_artwork_goes_in_the_show_folder_with_plain_names(self):
        item = episode("/media/TV/Bluey (2018)/Season 01/Bluey - S01E01.mkv")
        self.assertEqual(artwork.art_place(item, None, "logo"), (Path("/media/TV/Bluey (2018)"), "clearlogo"))

    def test_show_artwork_never_goes_in_a_season_folder_whatever_the_template_says(self):
        # The TV template has no season folder, but the library index put the episode in the show's existing one.
        layout = FolderLayout(tv="/{collection}/{series} ({year})")
        item = episode("/mnt/video/General/The Flintstones (1960)/Season 01/The Flintstones - S01E01.mp4", series="The Flintstones")
        for key in ("show", "logo", "square", "background"):
            self.assertEqual(artwork.art_place(item, layout, key)[0], Path("/mnt/video/General/The Flintstones (1960)"), key)
        flat = episode("/mnt/video/General/The Flintstones (1960)/The Flintstones - S01E01.mp4", series="The Flintstones")
        self.assertEqual(artwork.art_place(flat, layout, "logo")[0], Path("/mnt/video/General/The Flintstones (1960)"))

    def test_a_movie_in_a_folder_of_its_own_uses_plain_names(self):
        layout = FolderLayout(movie="Movies/{title} ({year})")
        item = movie("/media/Movies/Dune (2021)/Dune (2021).mkv")
        self.assertEqual(artwork.art_place(item, layout, "background"), (Path("/media/Movies/Dune (2021)"), "fanart"))
        self.assertEqual(artwork.art_place(item, layout, "square"), (Path("/media/Movies/Dune (2021)"), "squareArt"))

    def test_a_movie_sharing_its_folder_has_its_name_in_front_and_no_square_art(self):
        item = movie("/media/Movies/Dune (2021).mkv")
        self.assertEqual(artwork.art_place(item, FolderLayout(movie="Movies"), "logo"), (Path("/media/Movies"), "Dune (2021)-clearlogo"))
        self.assertIsNone(artwork.art_place(item, FolderLayout(movie="Movies"), "square"))


class WriteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.show = self.root / "TV" / "Bluey (2018)"
        (self.show / "Season 01").mkdir(parents=True)
        self.item = episode(self.show / "Season 01" / "Bluey - S01E01.mkv")
        self.client = FakeClient("tmdb", {"tv/82728/images": TMDB_IMAGES})
        self.make = unittest.mock.patch("mediaflo.providers.make_client", return_value=self.client)
        self.make.start()
        self.addCleanup(self.make.stop)

    def write(self, kinds, choices=None):
        return artwork.write_server_artwork([self.item], None, {"tmdb": "key"}, ("en", "US"), choices or {}, False, kinds)

    def test_the_chosen_kinds_are_saved_in_the_show_folder_and_noted_for_undo(self):
        self.assertEqual(self.write(("background", "logo", "banner")), {})
        self.assertTrue((self.show / "fanart.jpg").is_file())
        self.assertEqual((self.show / "clearlogo.png").read_bytes(), b"/logo.png")
        self.assertFalse((self.show / "banner.jpg").exists())  # TMDB has no banners.
        self.assertEqual(sorted(Path(path).name for path in self.item.undo_log["created"]), ["clearlogo.png", "fanart.jpg"])

    def test_square_art_is_cut_from_the_show_poster_chosen(self):
        QApplication.instance() or QApplication([])
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        poster_with_words_at_the_top().save(buffer, "JPEG")
        choices = {("tmdb", 82728, None): (bytes(buffer.data()), "jpeg", "a file")}
        self.assertEqual(self.write(("square",), choices), {})
        square = QImage(str(self.show / "squareArt.jpg"))
        self.assertEqual((square.width(), square.height()), (200, 200))

    def test_existing_artwork_is_kept_unless_one_was_chosen(self):
        (self.show / "clearlogo.png").write_bytes(b"mine")
        self.write(("logo",))
        self.assertEqual((self.show / "clearlogo.png").read_bytes(), b"mine")
        choices = {artwork.art_choice_key(self.item, "logo"): (b"chosen", "png", "a file")}
        self.write(("logo",), choices)
        self.assertEqual((self.show / "clearlogo.png").read_bytes(), b"chosen")
        self.assertEqual(self.item.undo_log["replaced"], [{"path": str(self.show / "clearlogo.png"), "data": b"mine"}])


class NamingSettingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def settings(self):
        from PySide6.QtCore import QSettings

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return QSettings(str(Path(folder.name) / "settings.ini"), QSettings.Format.IniFormat)

    def test_choosing_a_server_fills_in_its_names_and_typing_one_makes_them_your_own(self):
        from mediaflo import appsettings
        from mediaflo.dialogs import SettingsDialog

        dialog = SettingsDialog(self.settings(), "system", appsettings.subtitle_options(self.settings()))
        self.assertEqual(dialog.art_naming.currentData(), "plex")
        self.assertEqual(dialog.art_names()["season"], "{season_folder}/Season{season:02d}")
        dialog.art_naming.setCurrentIndex(dialog.art_naming.findData("kodi"))
        self.assertEqual(dialog.art_names()["season"], "season{season:02d}-poster")
        dialog.art_name_boxes["season"].setText("Season {season:02d}")
        dialog.art_name_edited()
        self.assertEqual(dialog.art_naming.currentData(), "custom")
        dialog.art_name_boxes["season"].setText("season{season:02d}-poster")
        dialog.art_name_edited()
        self.assertEqual(dialog.art_naming.currentData(), "kodi")

    def test_your_own_names_are_used_and_a_name_that_cannot_be_is_left_out(self):
        from mediaflo import appsettings

        settings = self.settings()
        self.assertEqual(appsettings.art_names(settings), artwork.NAMING["plex"])
        settings.setValue("artwork/naming", "custom")
        settings.setValue("artwork/names/season", "Season {season:02d}")
        settings.setValue("artwork/names/logo", "bad|name")
        names = appsettings.art_names(settings)
        self.assertEqual((names["season"], names["logo"]), ("Season {season:02d}", "clearlogo"))
        item = episode("/media/TV/Bluey (2018)/Season 01/Bluey - S01E01.mkv")
        self.assertEqual(artwork.art_place(item, None, "season", names), (Path("/media/TV/Bluey (2018)"), "Season 01"))
        self.assertEqual(artwork.art_place(item, None, "season", artwork.NAMING["jellyfin"]), (Path("/media/TV/Bluey (2018)/Season 01"), "poster"))


class ReplacingTests(unittest.TestCase):
    """Picking an image in the Artwork tab when one is already beside the videos."""

    def setUp(self):
        import time

        from PySide6.QtCore import QSettings

        from mediaflo.ui import MainWindow

        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.show = Path(folder.name) / "Bluey (2018)"
        (self.show / "Season 01").mkdir(parents=True)
        video = self.show / "Season 01" / "Bluey - S01E01.mp4"
        video.write_bytes(b"")
        (self.show / "clearlogo.png").write_bytes(jpeg(40, 20))
        settings = QSettings(str(Path(folder.name) / "settings.ini"), QSettings.Format.IniFormat)
        settings.setValue("output/write_art", "logo")
        with unittest.mock.patch("mediaflo.ui.QSettings", return_value=settings), unittest.mock.patch("mediaflo.ui.read_existing"):
            self.window = MainWindow()
            # Closing would ask about the unapplied match this test makes, and nobody would answer.
            self.addCleanup(lambda: (setattr(self.window, "has_unwritten_changes", lambda: False), self.window.close()))
            self.window.add_paths([str(video)])
            for _ in range(300):
                self.app.processEvents()
                if self.window.items and not self.window.busy:
                    break
                time.sleep(0.01)
        self.item = self.window.items[0]
        self.item.matched, self.item.kind, self.item.season, self.item.tmdb_id, self.item.match_source = True, "tv", 1, 82728, "tmdb"
        self.window.art_previews[artwork.art_choice_key(self.item, "logo")] = (None, None)

    def pick(self, answer):
        from mediaflo.art_tiles import ReplaceArtworkDialog

        with unittest.mock.patch.object(ReplaceArtworkDialog, "exec", return_value=answer) as asked:
            picked = self.window.record_art_choice(self.item, "logo", jpeg(80, 40), "jpeg", "TMDB")
        asked.assert_called_once()
        return picked

    def test_keeping_the_existing_one_changes_nothing(self):
        from PySide6.QtWidgets import QDialog

        self.assertFalse(self.pick(QDialog.DialogCode.Rejected))
        self.assertNotIn(artwork.art_choice_key(self.item, "logo"), self.window.poster_choices)
        self.assertEqual(artwork.planned_artwork(self.item, None, False, ("logo",), self.window.poster_choices), [])

    def test_replacing_is_said_in_the_tile_the_list_and_the_review(self):
        from PySide6.QtWidgets import QDialog

        self.assertTrue(self.pick(QDialog.DialogCode.Accepted))
        self.window.current = self.item
        self.window.update_poster_controls()
        self.assertIn("Replaces the existing clearlogo.png", self.window.poster_rows["logo"].status.text())
        self.assertEqual(artwork.planned_artwork(self.item, None, False, ("logo",), self.window.poster_choices),
                         [("Clear logo", "clearlogo.png", True)])


if __name__ == "__main__":
    unittest.main()

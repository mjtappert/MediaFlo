from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediaflo import library
from dataclasses import replace

from mediaflo.core import FolderLayout, Item, guess, item_collection, layout_folders, season_digits, series_folder


def touch(root, *paths):
    for path in paths:
        path = root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")


def episode(series, season, number=1, year=""):
    return Item(path=Path(f"/inbox/{series}.S{season:02d}E{number:02d}.mkv"), kind="tv", season=season, episode=number,
                values={"series": series, "series_year": year, "title": "An Episode"})


def movie(title, year):
    return Item(path=Path(f"/inbox/{title}.{year}.mkv"), values={"title": title, "date": f"{year}-05-01"})


class LibraryIndexTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        touch(self.root,
              "TV/Kids/Bluey (2018)/Season 01/Bluey - S01E01 - Magic Xylophone.mkv",
              "TV/Kids/Bluey (2018)/Specials/Bluey - S00E01 - Christmas.mkv",
              "Shows/Firefly/Season 1/Firefly - S01E01 - Serenity.mkv",
              "Shows/Doctor Who (1963)/Season 01/Doctor Who - S01E01.mkv",
              "Shows/Doctor Who (2005)/Season 01/Doctor Who - S01E01.mkv",
              "Anime/Cowboy Bebop/Cowboy Bebop - S01E01 - Asteroid Blues.mkv",
              "Movies/Main/Dune (2021)/Dune (2021).mkv",
              "Downloads/random clip.mkv")
        self.index = library.build(self.root)

    def test_a_new_episode_joins_its_shows_folder_and_season_folder(self):
        self.assertEqual(self.index.folders_for(episode("Bluey", 1, 5, "2018")), ["TV", "Kids", "Bluey (2018)", "Season 01"])
        self.assertEqual(self.index.folders_for(episode("Bluey", 3, 1, "2018")), ["TV", "Kids", "Bluey (2018)", "Season 03"])

    def test_a_new_season_is_named_like_the_shows_others(self):
        self.assertEqual(self.index.folders_for(episode("Firefly", 2)), ["Shows", "Firefly", "Season 2"])

    def test_a_show_without_season_folders_keeps_its_episodes_together(self):
        self.assertEqual(self.index.folders_for(episode("Cowboy Bebop", 2)), ["Anime", "Cowboy Bebop"])

    def test_names_are_matched_without_case_punctuation_or_a_leading_the(self):
        self.assertEqual(self.index.folders_for(episode("the BLUEY", 1, 2))[:3], ["TV", "Kids", "Bluey (2018)"])

    def test_shows_with_the_same_name_are_told_apart_by_year_or_left_to_the_templates(self):
        self.assertEqual(self.index.folders_for(episode("Doctor Who", 1, 2, "2005"))[:2], ["Shows", "Doctor Who (2005)"])
        self.assertIsNone(self.index.folders_for(episode("Doctor Who", 1, 2)))

    def test_a_movie_with_a_folder_goes_in_it_and_others_use_the_templates(self):
        self.assertEqual(self.index.folders_for(movie("Dune", 2021)), ["Movies", "Main", "Dune (2021)"])
        self.assertIsNone(self.index.folders_for(movie("Dune", 1984)))
        self.assertIsNone(self.index.folders_for(episode("Severance", 1)))

    def test_specials_go_in_the_shows_specials_folder_or_the_chosen_one(self):
        self.assertEqual(self.index.folders_for(episode("Bluey", 0, 2, "2018"))[-1], "Specials")
        self.assertEqual(self.index.folders_for(episode("Firefly", 0)), ["Shows", "Firefly", "Season 0"])
        self.assertEqual(self.index.folders_for(episode("Firefly", 0), specials=True), ["Shows", "Firefly", "Specials"])

    def test_the_layout_puts_a_known_show_in_its_folder_before_the_template(self):
        layout = FolderLayout(tv="TV Shows/{series} ({year})/Season {season:02d}", index=library.LazyIndex(self.root))
        library.refresh(self.root)
        self.assertEqual(layout_folders(episode("Bluey", 2, 1, "2018"), layout), ["TV", "Kids", "Bluey (2018)", "Season 02"])
        self.assertEqual(layout_folders(episode("Severance", 1, 1, "2022"), layout), ["TV Shows", "Severance (2022)", "Season 01"])

    def test_a_show_already_in_a_collection_gets_that_collection_unless_another_is_chosen(self):
        library.refresh(self.root)
        layout = FolderLayout(tv="TV/{collection}/{series} ({year})/Season {season:02d}", collections=("Main", "Kids"),
                              index=library.LazyIndex(self.root), known_collections=True)
        bluey = episode("Bluey", 2, 1, "2018")
        self.assertEqual(item_collection(bluey, layout), "Kids")
        self.assertEqual(item_collection(episode("Severance", 1, 1, "2022"), layout), "Main")
        self.assertEqual(item_collection(bluey, replace(layout, known_collections=False)), "Main")
        bluey.collection = "Main"
        self.assertEqual(layout_folders(bluey, layout), ["TV", "Main", "Bluey (2018)", "Season 02"])
        bluey.collection = "Kids"
        self.assertEqual(layout_folders(bluey, layout), ["TV", "Kids", "Bluey (2018)", "Season 02"])

    def test_the_collection_is_found_even_when_existing_folders_are_not_used(self):
        library.refresh(self.root)
        layout = FolderLayout(tv="Shows/{collection}/{series}/Season {season}", collections=("Main", "Kids"),
                              index=library.LazyIndex(self.root), known_collections=True, existing_folders=False)
        self.assertEqual(layout_folders(episode("Bluey", 2, 1, "2018"), layout), ["Shows", "Kids", "Bluey", "Season 2"])


class SavedIndexTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "Media"
        touch(self.root, "TV/Kids/Bluey (2018)/Season 01/Bluey - S01E01.mkv", "Movies/Dune (2021)/Dune (2021).mkv")
        saved = patch.object(library, "index_file", return_value=Path(folder.name) / "data" / "library.json")
        saved.start()
        self.addCleanup(saved.stop)
        library.forget()
        self.addCleanup(library.forget)

    def test_the_library_is_read_once_and_then_comes_from_the_saved_index(self):
        self.assertEqual(library.index_for(self.root).counts(), (1, 1))
        library.forget()
        with patch.object(library, "build", side_effect=AssertionError("read again")):
            index = library.index_for(self.root)
        self.assertEqual(index.folders_for(episode("Bluey", 2, 1, "2018"))[:3], ["TV", "Kids", "Bluey (2018)"])

    def test_files_mediaflo_applies_join_the_index_without_reading_the_library_again(self):
        library.index_for(self.root)
        new = self.root / "TV" / "Main" / "Severance (2022)" / "Season 01" / "Severance - S01E01 - Good News About Hell.mkv"
        touch(self.root, new.relative_to(self.root))
        with patch.object(library, "build", side_effect=AssertionError("read again")):
            library.record_applied(self.root, [new])
            library.forget()
            folders = library.index_for(self.root).folders_for(episode("Severance", 1, 2, "2022"))
        self.assertEqual(folders, ["TV", "Main", "Severance (2022)", "Season 01"])

    def test_a_library_on_a_share_that_is_not_mounted_yet_is_read_again_once_it_is(self):
        mount = self.root.parent / "share"
        mount.mkdir()
        self.assertEqual(library.index_for(mount).counts(), (0, 0))
        touch(mount, "Kids/General/Bluey (2018)/Bluey - S01E01 - Magic Xylophone.mkv")
        self.assertEqual(library.index_for(mount).folders_for(episode("Bluey", 1, 2, "2018")), ["Kids", "General", "Bluey (2018)"])

    def test_a_folder_moved_away_since_is_no_longer_used(self):
        index = library.index_for(self.root)
        (self.root / "Movies" / "Dune (2021)" / "Dune (2021).mkv").unlink()
        (self.root / "Movies" / "Dune (2021)").rmdir()
        self.assertIsNone(index.folders_for(movie("Dune", 2021)))

    def test_an_index_a_day_old_is_used_and_read_again_in_the_background(self):
        index = library.index_for(self.root)
        index.built -= library.REFRESH_AFTER + 60
        with patch.object(library, "refresh_in_background") as refresh:
            self.assertIs(library.index_for(self.root), index)
        refresh.assert_called_once()
        self.assertEqual(library.refresh(self.root).counts(), (1, 1))

    def test_reading_can_be_stopped_and_keeps_what_was_known(self):
        before = library.index_for(self.root)

        class Control:
            cancelled = False
            details = []

            def describe(self, **detail):
                self.details.append(detail)
                Control.cancelled = True

        control = Control()
        self.assertIsNone(library.refresh(self.root, control))
        self.assertEqual(control.details[0]["folders"], 1)
        self.assertIs(library.index_for(self.root), before)

    def test_a_lookup_during_a_background_read_waits_for_it_instead_of_reading_again(self):
        import threading

        calls, release = [], threading.Event()
        real_build = library.build

        def slow_build(root, control=None):
            calls.append(root)
            release.wait(5)
            return real_build(root, control)

        with patch.object(library, "build", side_effect=slow_build):
            library.refresh_in_background(self.root)
            threading.Timer(0.2, release.set).start()
            index = library.index_for(self.root)
        self.assertEqual(len(calls), 1)
        self.assertEqual(index.counts(), (1, 1))


class UnmountedShareTests(unittest.TestCase):
    def test_a_save_location_on_a_share_that_is_not_mounted_is_refused(self):
        from mediaflo import core

        with tempfile.TemporaryDirectory() as folder:
            share = Path(folder) / "video"
            (share / "Movies").mkdir(parents=True)
            fstab = Path(folder) / "fstab"
            fstab.write_text(f"# comment\n192.168.1.64:/volume3/video {share} nfs defaults 0 0\nUUID=x none swap sw 0 0\n")
            self.assertEqual(core.unmounted_mount(share / "Movies", fstab), str(share))
            with patch("mediaflo.core.os.path.ismount", return_value=True):
                self.assertEqual(core.unmounted_mount(share / "Movies", fstab), "")
            with patch("mediaflo.core.fstab_mount_points", return_value={str(share)}):
                self.assertIn("not connected", core.save_location_problem(share))
                self.assertFalse(library.LazyIndex(share).ready())
            self.assertEqual(core.unmounted_mount(Path(folder) / "elsewhere", fstab), "")


class SpecialsTests(unittest.TestCase):
    def test_season_zero_goes_in_specials_when_chosen(self):
        layout = FolderLayout(tv="{series} ({year})/Season {season:02d}")
        self.assertEqual(layout_folders(episode("Bluey", 0, 1, "2018"), layout), ["Bluey (2018)", "Season 00"])
        self.assertEqual(layout_folders(episode("Bluey", 0, 1, "2018"), FolderLayout(tv=layout.tv, specials=True)), ["Bluey (2018)", "Specials"])
        self.assertEqual(layout_folders(episode("Bluey", 1, 1, "2018"), FolderLayout(tv=layout.tv, specials=True)), ["Bluey (2018)", "Season 01"])

    def test_a_file_in_a_specials_folder_is_season_zero_of_the_show_above_it(self):
        path = Path("/media/TV/Bluey (2018)/Specials/Bluey - S00E03 - Bluey's Big Play.mkv")
        self.assertEqual(series_folder(path), ("Bluey (2018)", 0))
        found = guess(Path("/media/TV/Bluey/Specials/Episode 3.mkv"))
        self.assertEqual((found.kind, found.season, found.episode), ("tv", 0, 3))

    def test_the_templates_season_format_sets_how_new_season_folders_are_numbered(self):
        self.assertEqual([season_digits(template) for template in ("Season {season:02d}", "Season {season}", "", "{series}")], [2, 1, 2, 2])


if __name__ == "__main__":
    unittest.main()

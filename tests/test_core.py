import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from mediaflo.core import (TMDB, Item, SubtitleOptions, apply_item, collect, guess, proposed_filename, rank_artwork_options, read_existing,
                           safe_component, subtitle_entries, subtitle_plan, template_error, ApplyPlan, describe_apply)


class NamingTests(unittest.TestCase):
    def test_tmdb_details_uses_series_start_year_not_episode_year(self):
        client = TMDB("test-key")
        item = guess(Path("Show S01E01.mp4"))
        with patch.object(client, "get", side_effect=[
            {"name": "Show", "first_air_date": "2001-06-01"},
            {"name": "Episode", "air_date": "2005-01-01"},
        ]):
            values, _ = client.details(item, {"id": 12})
        self.assertEqual(values["series_year"], "2001")
        self.assertEqual(values["date"], "2005-01-01")

    def test_artwork_download_uses_original_url(self):
        client = TMDB("test-key")
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [b"\xff\xd8\xfforiginal-data"]
        with patch.object(client.session, "get", return_value=response) as get:
            self.assertEqual(client.artwork("/image.jpg"), (b"\xff\xd8\xfforiginal-data", "jpeg"))
        get.assert_called_once_with("https://image.tmdb.org/t/p/original/image.jpg", timeout=30, stream=True)

    def test_english_artwork_is_preferred_over_a_larger_image_in_another_language(self):
        options = [
            {"file_path": "/french.jpg", "width": 4000, "height": 6000, "iso_639_1": "fr"},
            {"file_path": "/english.jpg", "width": 1000, "height": 1500, "iso_639_1": "en"},
            {"file_path": "/textless.jpg", "width": 2000, "height": 3000, "iso_639_1": None},
        ]
        ranked = rank_artwork_options(options)
        self.assertEqual([option["file_path"] for option in ranked], ["/english.jpg", "/textless.jpg", "/french.jpg"])
        self.assertEqual(rank_artwork_options(options, "/french.jpg")[-1]["file_path"], "/french.jpg")

    def test_highest_resolution_artwork_is_selected_for_movies_and_episodes(self):
        client = TMDB("test-key")
        options = [
            {"file_path": "/default.jpg", "width": 500, "height": 750},
            {"file_path": "/largest.jpg", "width": 2000, "height": 3000},
            {"file_path": "/tall.jpg", "width": 1000, "height": 4000},
            {"file_path": None, "width": 9999, "height": 9999},
        ]
        for kind in ("movie", "tv"):
            item = guess(Path("Show.S02E03.mp4" if kind == "tv" else "Movie.mp4"))
            with self.subTest(kind=kind), patch.object(client, "artwork_options", return_value=options) as query, \
                 patch.object(client, "artwork", return_value=(b"original", "jpeg")) as download:
                self.assertEqual(client.best_artwork(item, 42, "/default.jpg"), (b"original", "jpeg"))
                query.assert_called_once_with(kind, 42, item.season, item.episode)
                download.assert_called_once_with("/largest.jpg")
        ties = [{"file_path": "/other", "width": 100, "height": 200},
                {"file_path": "/preferred", "width": 100, "height": 200}]
        self.assertEqual(rank_artwork_options(ties, "/preferred")[0]["file_path"], "/preferred")
        with patch.object(client, "artwork_options", return_value=[]), patch.object(client, "artwork") as download:
            client.best_artwork(guess(Path("Movie.mp4")), 42, "/default.jpg")
            download.assert_called_once_with("/default.jpg")

    def test_tmdb_artwork_endpoints(self):
        client = TMDB("test-key")
        with patch.object(client, "get", side_effect=[{"posters": [{"file_path": "/poster.jpg"}]}, {"stills": [{"file_path": "/still.jpg"}]}]) as get:
            self.assertEqual(client.artwork_options("movie", 7)[0]["file_path"], "/poster.jpg")
            self.assertEqual(client.artwork_options("tv", 8, 2, 3)[0]["file_path"], "/still.jpg")
            self.assertEqual(get.call_args_list[0].args, ("movie/7/images",))
            self.assertEqual(get.call_args_list[1].args, ("tv/8/season/2/episode/3/images",))

    def test_detect_episode_and_build_name(self):
        item = guess(Path("Seven Mortal Sins_S01E01.mp4"))
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "Seven Mortal Sins", 1, 1))
        item.values = {"series": "Seven Mortal Sins", "title": "The Proud Fallen Angel"}
        self.assertEqual(proposed_filename(item), "Seven Mortal Sins - S01E01 - The Proud Fallen Angel.mp4")

    def test_episode_codes_with_and_without_separators(self):
        for name in ("3 Body ProblemS01E01.mp4", "3 Body Problem_S1E1.mp4"):
            with self.subTest(name=name):
                item = guess(Path(name))
                self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "3 Body Problem", 1, 1))

    def test_numbered_episode_uses_season_and_series_folders_when_needed(self):
        for folder in ("Season 01", "S1", "S02", "Season 2"):
            with self.subTest(folder=folder):
                season = 1 if folder in {"Season 01", "S1"} else 2
                for name in (f"S{season}E1.mp4", "E1.mp4"):
                    item = guess(Path("/library/3 Body Problem") / folder / name)
                    self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "3 Body Problem", season, 1))

    def test_match_series_and_episode_without_separator(self):
        client = TMDB("test-key")
        item = guess(Path("3 Body Problem Countdown.mp4"))
        series = {"id": 12, "name": "3 Body Problem"}
        with patch.object(client, "search", side_effect=lambda kind, query: [series] if query == "3 Body Problem" else []), \
             patch.object(client, "get", side_effect=[{"seasons": [{"season_number": 1}]},
                                                        {"episodes": [{"name": "Countdown", "episode_number": 2}]}]):
            self.assertEqual(client.episode_by_title(item), ("3 Body Problem", series, 1, 2))

    def test_title_without_separator_remains_movie_if_no_episode_matches(self):
        client = TMDB("test-key")
        item = guess(Path("Ordinary Movie Title.mp4"))
        with patch.object(client, "search", return_value=[]):
            self.assertIsNone(client.episode_by_title(item))
        self.assertEqual((item.kind, item.query), ("movie", "Ordinary Movie Title"))

    def test_title_without_separator_does_not_guess_between_series(self):
        client = TMDB("test-key")
        item = guess(Path("Big Show The Return.mp4"))
        results = {"Big Show The": {"id": 1, "name": "Big Show The"},
                   "Big Show": {"id": 2, "name": "Big Show"}}
        def find(kind, query):
            return [results[query]] if query in results else []
        def get(endpoint):
            if "/season/" not in endpoint:
                return {"seasons": [{"season_number": 1}]}
            return {"episodes": [{"name": "Return" if endpoint.startswith("tv/1/") else "The Return", "episode_number": 1}]}
        with patch.object(client, "search", side_effect=find), patch.object(client, "get", side_effect=get):
            with self.assertRaisesRegex(ValueError, "More than one episode"):
                client.episode_by_title(item)

    def test_file_episode_number_takes_priority_over_folder_season(self):
        item = guess(Path("/library/3 Body Problem/Season 1/S02E03.mp4"))
        self.assertEqual((item.query, item.season, item.episode), ("3 Body Problem", 2, 3))

    def test_folder_numbered_video_links_numbered_show_subtitle(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "3 Body Problem" / "S1"
            folder.mkdir(parents=True)
            video = folder / "E1.mp4"
            video.touch()
            (folder / "3 Body ProblemS01E01.en.srt").touch()
            entries = subtitle_entries(guess(video))
            self.assertEqual([entry.path.name for entry in entries], ["3 Body ProblemS01E01.en.srt"])

    def test_season_folder_disambiguates_episode_titles_and_series_prefix(self):
        client = TMDB("test-key")
        series = {"id": 12, "name": "3 Body Problem"}
        item = guess(Path("/library/3 Body Problem/S02/3 Body Problem Countdown.mp4"))
        with patch.object(client, "search", return_value=[series]) as search, \
             patch.object(client, "get", side_effect=[{"seasons": [{"season_number": 1}, {"season_number": 2}]},
                                                        {"episodes": [{"name": "Countdown", "episode_number": 3}]}]) as get:
            self.assertEqual(client.episode_by_title(item, include_folder=True), ("3 Body Problem", series, 2, 3))
        search.assert_called_once_with("tv", "3 Body Problem")
        self.assertEqual([call.args[0] for call in get.call_args_list], ["tv/12", "tv/12/season/2"])

    def test_find_episode_by_series_and_episode_title(self):
        client = TMDB("test-key")
        item = guess(Path("3 Body Problem - Red Coast.mp4"))
        series = {"id": 12, "name": "3 Body Problem"}
        with patch.object(client, "search", return_value=[series]) as search, \
             patch.object(client, "get", side_effect=[
                 {"seasons": [{"season_number": 1}]},
                 {"episodes": [{"name": "Red Coast", "episode_number": 1}]},
             ]) as get:
            self.assertEqual(client.episode_by_title(item), ("3 Body Problem", series, 1, 1))
        search.assert_called_once_with("tv", "3 Body Problem")
        self.assertEqual([call.args[0] for call in get.call_args_list], ["tv/12", "tv/12/season/1"])

    def test_ambiguous_episode_title_does_not_guess(self):
        client = TMDB("test-key")
        item = guess(Path("Show - Pilot.mp4"))
        with patch.object(client, "search", return_value=[{"id": 1, "name": "Show"}]), \
             patch.object(client, "get", side_effect=[
                 {"seasons": [{"season_number": 1}, {"season_number": 2}]},
                 {"episodes": [{"name": "Pilot", "episode_number": 1}]},
                 {"episodes": [{"name": "Pilot", "episode_number": 2}]},
             ]):
            with self.assertRaisesRegex(ValueError, "More than one episode"):
                client.episode_by_title(item)

    def test_episode_title_lookup_does_not_override_explicit_search(self):
        client = TMDB("test-key")
        item = guess(Path("Show - Pilot.mp4"))
        item.query = "A different movie"
        with patch.object(client, "search") as search:
            self.assertIsNone(client.episode_by_title(item))
        search.assert_not_called()

    def test_episode_title_uses_series_folder_and_caches_seasons(self):
        client = TMDB("test-key")
        first = guess(Path("/library/3 Body Problem/Season 1/Red Coast.mp4"))
        second = guess(Path("/library/3 Body Problem/Season 1/Countdown.mp4"))
        series = {"id": 12, "name": "3 Body Problem"}
        with patch.object(client, "search", return_value=[series]) as search, \
             patch.object(client, "get", side_effect=[
                 {"seasons": [{"season_number": 1}]},
                 {"episodes": [{"name": "Red Coast", "episode_number": 1},
                               {"name": "Countdown", "episode_number": 2}]},
             ]) as get:
            self.assertIsNone(client.episode_by_title(first))
            self.assertEqual(client.episode_by_title(first, include_folder=True), ("3 Body Problem", series, 1, 1))
            self.assertEqual(client.episode_by_title(second, include_folder=True), ("3 Body Problem", series, 1, 2))
        self.assertEqual([call.args for call in search.call_args_list], [("tv", "Red"), ("tv", "3 Body Problem")])
        self.assertEqual(get.call_count, 2)

    def test_episode_only_video_uses_series_from_subtitle_name(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            video = folder / "Red Coast.mp4"
            video.touch()
            (folder / "3 Body Problem - Red Coast.en.srt").touch()
            client = TMDB("test-key")
            series = {"id": 12, "name": "3 Body Problem"}
            with patch.object(client, "search", return_value=[series]) as search, \
                 patch.object(client, "get", side_effect=[
                     {"seasons": [{"season_number": 1}]},
                     {"episodes": [{"name": "Red Coast", "episode_number": 1}]},
                 ]):
                self.assertEqual(client.episode_by_title(guess(video)), ("3 Body Problem", series, 1, 1))
            search.assert_called_once_with("tv", "3 Body Problem")

    def test_episode_only_video_rejects_conflicting_subtitle_series(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            video = folder / "Pilot.mp4"
            video.touch()
            (folder / "First Show - Pilot.en.srt").touch()
            (folder / "Second Show - Pilot.fr.srt").touch()
            with self.assertRaisesRegex(ValueError, "more than one series"):
                TMDB("test-key").episode_by_title(guess(video))

    def test_movie_and_cross_platform_names(self):
        item = guess(Path("Death.Becomes.Her.1992.mp4"))
        self.assertEqual(item.query, "Death Becomes Her")
        item.values = {"title": "Death Becomes Her", "date": "1992-07-31"}
        self.assertEqual(proposed_filename(item), "Death Becomes Her (1992).mp4")
        self.assertEqual(safe_component("CON"), "_CON")
        self.assertEqual(safe_component("A: B / C"), "A B C")

    def test_scan_includes_subfolders(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "one.mp4").touch()
            (folder / "two.txt").touch()
            (folder / "sub").mkdir()
            (folder / "sub" / "three.mp4").touch()
            self.assertEqual(collect([folder, folder / "one.mp4"]), [folder / "one.mp4", folder / "sub" / "three.mp4"])

    def test_subtitle_language_and_caption_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            item = guess(folder / "Movie.mp4")
            item.filename = "Renamed.mp4"
            for name in ("Movie.SDH.FR.srt", "Movie.cc.ENG.srt", "Movie.srt", "Movie.en.fr.srt", "Movie trailer.en.srt"):
                (folder / name).touch()
            entries = {entry.path.name: entry for entry in subtitle_entries(item)}
            self.assertEqual(entries["Movie.SDH.FR.srt"].destination.name, "Renamed.fr.cc.srt")
            self.assertEqual(entries["Movie.cc.ENG.srt"].destination.name, "Renamed.en.cc.srt")
            self.assertTrue(entries["Movie.srt"].blocking)
            self.assertTrue(entries["Movie.en.fr.srt"].blocking)
            self.assertNotIn("Movie trailer.en.srt", entries)
            entries = {entry.path.name: entry for entry in subtitle_entries(item, options=SubtitleOptions(default_language="es"))}
            self.assertEqual(entries["Movie.srt"].destination.name, "Renamed.es.srt")
            self.assertTrue(entries["Movie.en.fr.srt"].blocking)

    def test_subtitles_link_by_episode_number_or_title_after_match(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            video = folder / "3 Body Problem - Red Coast.mp4"
            video.touch()
            numbered = folder / "3 Body Problem_S01E01.srt"
            titled = folder / "3 Body Problem - Red Coast.fr.SDH.srt"
            other = folder / "3 Body Problem_S01E02.en.srt"
            for path in (numbered, titled, other):
                path.touch()
            item = guess(video)
            self.assertNotIn(numbered.name, [entry.path.name for entry in subtitle_entries(item)])
            item.kind, item.season, item.episode, item.matched = "tv", 1, 1, True
            item.values = {"series": "3 Body Problem", "title": "Red Coast"}
            item.filename = "3 Body Problem - S01E01 - Red Coast.mp4"
            entries = {entry.path.name: entry for entry in subtitle_entries(item)}
            self.assertTrue(entries[numbered.name].blocking)
            self.assertIn("Missing language", entries[numbered.name].message)
            self.assertEqual(entries[titled.name].destination.name, "3 Body Problem - S01E01 - Red Coast.fr.cc.srt")
            self.assertNotIn(other.name, entries)
            entries = {entry.path.name: entry for entry in subtitle_entries(item, options=SubtitleOptions(default_language="en"))}
            self.assertEqual(entries[numbered.name].destination.name, "3 Body Problem - S01E01 - Red Coast.en.srt")
            self.assertIn("Matched by", entries[numbered.name].message)

    def test_title_subtitle_links_to_numbered_video_and_ambiguous_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            first = guess(folder / "3 Body Problem_S01E01.mp4")
            first.path.touch()
            first.matched = True
            first.values = {"series": "3 Body Problem", "title": "Red Coast"}
            subtitle = folder / "3 Body Problem - Red Coast.en.srt"
            subtitle.touch()
            self.assertEqual([entry.path for entry in subtitle_entries(first)], [subtitle])
            second = guess(folder / "3 Body Problem - S01E01 - Red Coast.m4v")
            second.path.touch()
            for item in (first, second):
                entries = subtitle_entries(item, peers=[first, second])
                self.assertEqual(len(entries), 1)
                self.assertTrue(entries[0].ambiguous)
                self.assertTrue(entries[0].blocking)
                with self.assertRaisesRegex(ValueError, "Ambiguous"):
                    subtitle_plan(item, peers=[first, second])

    def test_unmatched_neighbor_with_unknown_title_is_not_guessed(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            first = guess(folder / "Show.S01E01.mp4")
            second = guess(folder / "Show.S01E02.mp4")
            for item in (first, second):
                item.path.touch()
            first.matched = True
            first.values = {"series": "Show", "title": "Pilot"}
            subtitle = folder / "Show - Pilot.en.srt"
            subtitle.touch()
            entries = subtitle_entries(first, peers=[first, second])
            self.assertTrue(entries[0].ambiguous)
            second.matched = True
            second.values = {"series": "Show", "title": "Second Episode"}
            entries = subtitle_entries(first, peers=[first, second])
            self.assertEqual(entries[0].path, subtitle)
            self.assertFalse(entries[0].ambiguous)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
class TaggingTests(unittest.TestCase):
    def setUp(self):
        from mutagen.mp4 import MP4

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / "original.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1", "-c:v", "mpeg4", "-y", str(self.source)], check=True)
        audio = MP4(self.source)
        audio["\xa9nam"] = ["Old title"]
        audio["\xa9gen"] = ["Old genre"]
        audio.save()
        self.item = guess(self.source)
        read_existing(self.item)
        self.item.values = {"title": "New title", "genre": "", "date": "2020-01-01"}
        self.item.filename = "New title (2020).mp4"
        self.item.matched = True
        self.item.match_signature = (self.item.kind, self.item.query, self.item.season, self.item.episode)

    def test_rename_tag_preserves_locked_and_missing(self):
        from mutagen.mp4 import MP4

        self.item.locks.add("title")
        apply_item(self.item)
        self.assertFalse(self.source.exists())
        self.assertEqual(self.item.path.name, "New title (2020).mp4")
        tags = MP4(self.item.path)
        self.assertEqual(tags["\xa9nam"], ["Old title"])
        self.assertEqual(tags["\xa9gen"], ["Old genre"])
        self.assertEqual(tags["\xa9day"], ["2020-01-01"])

    def test_tv_hierarchy_moves_video_subtitles_and_artwork(self):
        destination = self.source.parent / "Library"
        destination.mkdir()
        subtitle = self.source.with_name("original.en.SDH.srt")
        subtitle.write_text("captions")
        self.item.kind = "tv"
        self.item.season = 2
        self.item.episode = 1
        self.item.values.update(series="A Show", series_year="2001")
        self.item.match_signature = (self.item.kind, self.item.query, self.item.season, self.item.episode)
        self.item.tmdb_artwork = b"\xff\xd8\xffimage"
        self.item.tmdb_artwork_type = "jpeg"
        actual_link = os.link
        def link_on_one_filesystem(source, target, **kwargs):
            if Path(source).parent != Path(target).parent:
                raise OSError("cross-device link")
            return actual_link(source, target, **kwargs)
        with patch("mediaflo.core.os.link", side_effect=link_on_one_filesystem):
            warnings = apply_item(self.item, sidecar=True, destination=destination, organize_tv=True)
        target_dir = destination / "A Show (2001)" / "Season 02"
        self.assertEqual(warnings, [])
        self.assertEqual(self.item.path, target_dir / "New title (2020).mp4")
        self.assertTrue(self.item.path.exists())
        self.assertFalse(self.source.exists())
        self.assertFalse(subtitle.exists())
        self.assertEqual((target_dir / "New title (2020).en.cc.srt").read_text(), "captions")
        self.assertEqual((target_dir / "New title (2020).jpg").read_bytes(), self.item.tmdb_artwork)

    def test_unknown_year_and_movie_destination(self):
        from mediaflo.core import output_path
        destination = self.source.parent / "Library"
        destination.mkdir()
        self.item.kind = "tv"
        self.item.season = 1
        self.item.values.update(series="A Show", series_year="")
        self.assertEqual(output_path(self.item, destination, True).parent, destination / "A Show" / "Season 01")
        self.item.kind = "movie"
        self.item.match_signature = (self.item.kind, self.item.query, self.item.season, self.item.episode)
        apply_item(self.item, destination=destination, organize_tv=True)
        self.assertEqual(self.item.path.parent, destination)

    def test_destination_collision_and_failed_commit_keep_originals(self):
        destination = self.source.parent / "Library"
        destination.mkdir()
        subtitle = self.source.with_name("original.en.srt")
        subtitle.write_text("captions")
        target = destination / self.item.filename
        target.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            apply_item(self.item, destination=destination)
        self.assertEqual(target.read_bytes(), b"existing")
        target.unlink()
        real_link = os.link
        def fail_video(source, target, **kwargs):
            if Path(target).suffix == ".mp4":
                raise OSError("video commit failed")
            return real_link(source, target, **kwargs)
        with patch("mediaflo.core.os.link", side_effect=fail_video), patch("mediaflo.fileops.os.rename", side_effect=OSError("video commit failed")):
            with self.assertRaisesRegex(OSError, "video commit failed"):
                apply_item(self.item, destination=destination)
        self.assertTrue(self.source.exists())
        self.assertEqual(subtitle.read_text(), "captions")
        self.assertEqual(list(destination.iterdir()), [])

    def test_subtitle_destination_collision_keeps_both_originals(self):
        destination = self.source.parent / "Library"
        destination.mkdir()
        subtitle = self.source.with_name("original.fr.srt")
        subtitle.write_text("original")
        target = destination / "New title (2020).fr.srt"
        target.write_text("existing")
        with self.assertRaises(FileExistsError):
            apply_item(self.item, destination=destination)
        self.assertTrue(self.source.exists())
        self.assertEqual(subtitle.read_text(), "original")
        self.assertEqual(target.read_text(), "existing")

    def test_changed_original_subtitle_is_not_deleted_after_copy(self):
        destination = self.source.parent / "Library"
        destination.mkdir()
        subtitle = self.source.with_name("original.fr.srt")
        subtitle.write_text("original")
        copy = shutil.copy2
        def copy_then_change(source, target):
            result = copy(source, target)
            if Path(source) == subtitle:
                subtitle.write_text("changed during processing")
            return result
        real_link = os.link

        def link_in_one_folder(source, target, **kwargs):
            if Path(source).parent != Path(target).parent:
                raise OSError("another drive")
            return real_link(source, target, **kwargs)

        with patch("mediaflo.core.shutil.copy2", side_effect=copy_then_change), patch("mediaflo.fileops.os.link", side_effect=link_in_one_folder):
            warnings = apply_item(self.item, destination=destination)
        self.assertIn("changed during processing", warnings[0])
        self.assertEqual(subtitle.read_text(), "changed during processing")
        self.assertEqual((destination / "New title (2020).fr.srt").read_text(), "original")

    def test_existing_destination_is_untouched(self):
        target = self.source.with_name(self.item.filename)
        target.write_bytes(b"do not overwrite")
        original = self.source.read_bytes()
        with self.assertRaises(FileExistsError):
            apply_item(self.item)
        self.assertEqual(target.read_bytes(), b"do not overwrite")
        self.assertEqual(self.source.read_bytes(), original)

    def test_failed_commit_keeps_original_and_cleans_sidecar(self):
        self.item.tmdb_artwork = b"\xff\xd8\xfffake image"
        self.item.tmdb_artwork_type = "jpeg"
        original = self.source.read_bytes()
        with patch("mediaflo.core.os.link", side_effect=OSError("link failed")), patch("mediaflo.fileops.os.rename", side_effect=OSError("rename failed")):
            with self.assertRaises(OSError):
                apply_item(self.item, sidecar=True)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(list(self.source.parent.glob(".mediaflo-*")), [])
        self.assertFalse(self.source.with_name("New title (2020).jpg").exists())

    def test_artwork_is_embedded_and_optional_sidecar_is_written(self):
        from mutagen.mp4 import MP4

        artwork = b"\xff\xd8\xfffake image"
        self.item.tmdb_artwork = artwork
        self.item.tmdb_artwork_type = "jpeg"
        apply_item(self.item, sidecar=True)
        self.assertEqual(bytes(MP4(self.item.path)["covr"][0]), artwork)
        self.assertEqual(self.item.path.with_suffix(".jpg").read_bytes(), artwork)

    def test_existing_artwork_can_be_preserved_replaced_or_removed(self):
        from mutagen.mp4 import MP4, MP4Cover

        original = b"\xff\xd8\xfforiginal"
        replacement = b"\xff\xd8\xffreplacement"
        for action in ("preserve", "replace", "remove", "locked_remove", "locked_replace"):
            with self.subTest(action=action):
                path = self.source.parent / f"{action}.mp4"
                shutil.copy2(self.source, path)
                tags = MP4(path)
                tags["covr"] = [MP4Cover(original, imageformat=MP4Cover.FORMAT_JPEG)]
                tags.save()
                item = guess(path)
                read_existing(item)
                self.assertEqual(item.existing_artwork_data, original)
                item.matched = True
                item.match_signature = (item.kind, item.query, item.season, item.episode)
                item.lock_artwork = action.startswith("locked")
                item.artwork_choice = "remove" if action.endswith("remove") else "custom" if action.endswith("replace") else "auto"
                if action.endswith("replace"):
                    item.custom_artwork, item.custom_artwork_type = replacement, "jpeg"
                sidecar = path.with_suffix(".jpg")
                sidecar.write_bytes(b"existing sidecar")
                apply_item(item, sidecar=True)
                covers = MP4(path).get("covr", [])
                if action == "remove":
                    self.assertFalse(covers)
                    self.assertFalse(item.existing_artwork)
                else:
                    self.assertEqual(bytes(covers[0]), replacement if action == "replace" else original)
                self.assertEqual(sidecar.read_bytes(), replacement if action == "replace" else b"existing sidecar")

    def test_existing_jpeg_and_png_sidecars_are_overwritten(self):
        for artwork_type, suffix in (("jpeg", ".jpg"), ("png", ".png")):
            with self.subTest(artwork_type=artwork_type):
                self.item.tmdb_artwork = b"new artwork " + artwork_type.encode()
                self.item.tmdb_artwork_type = artwork_type
                sidecar = self.source.with_name(self.item.filename).with_suffix(suffix)
                sidecar.write_bytes(b"old artwork")
                apply_item(self.item, sidecar=True)
                self.assertEqual(sidecar.read_bytes(), self.item.tmdb_artwork)
                self.item.filename = self.item.path.name

    def test_existing_sidecar_survives_failed_video_commit(self):
        self.item.tmdb_artwork = b"new artwork"
        self.item.tmdb_artwork_type = "jpeg"
        sidecar = self.source.with_name(self.item.filename).with_suffix(".jpg")
        sidecar.write_bytes(b"old artwork")
        with patch("mediaflo.core.os.link", side_effect=OSError("link failed")), patch("mediaflo.fileops.os.rename", side_effect=OSError("rename failed")):
            with self.assertRaises(OSError):
                apply_item(self.item, sidecar=True)
        self.assertEqual(sidecar.read_bytes(), b"old artwork")
        self.assertTrue(self.source.exists())
        self.assertEqual(list(self.source.parent.glob(".mediaflo-*")), [])

    def test_sidecar_write_failure_reports_committed_video(self):
        self.item.tmdb_artwork = b"new artwork"
        self.item.tmdb_artwork_type = "jpeg"
        sidecar = self.source.with_name(self.item.filename).with_suffix(".jpg")
        sidecar.write_bytes(b"old artwork")
        with patch("mediaflo.core.os.replace", side_effect=OSError("write failed")):
            warnings = apply_item(self.item, sidecar=True)
        self.assertTrue(self.item.path.exists())
        self.assertEqual(self.item.status, "Done with warning")
        self.assertEqual(sidecar.read_bytes(), b"old artwork")
        self.assertIn("artwork could not be written", warnings[0])
        self.assertEqual(list(self.source.parent.glob(".mediaflo-*")), [])

    def test_symlink_sidecar_is_not_overwritten(self):
        self.item.tmdb_artwork = b"new artwork"
        self.item.tmdb_artwork_type = "jpeg"
        existing = self.source.with_name("existing.jpg")
        existing.write_bytes(b"old artwork")
        sidecar = self.source.with_name(self.item.filename).with_suffix(".jpg")
        sidecar.symlink_to(existing)
        with self.assertRaisesRegex(ValueError, "not a regular file"):
            apply_item(self.item, sidecar=True)
        self.assertEqual(existing.read_bytes(), b"old artwork")
        self.assertTrue(sidecar.is_symlink())
        self.assertTrue(self.source.exists())

    def test_subtitles_follow_renamed_video_with_normalized_language_and_captions(self):
        names = {"original.en.srt": ".en.srt", "original.EN.SDH.SRT": ".en.cc.srt",
                 "original.fr.srt": ".fr.srt", "original.fr-cc.srt": ".fr.cc.srt",
                 "original.es.srt": ".es.srt"}
        for name in names:
            self.source.with_name(name).write_text(name)
        self.source.with_name("other.en.srt").write_text("leave this too")
        self.assertEqual(len(subtitle_plan(self.item)), 5)
        apply_item(self.item)
        for name, suffix in names.items():
            self.assertFalse(self.source.with_name(name).exists())
            self.assertEqual(self.item.path.with_name("New title (2020)" + suffix).read_text(), name)
        self.assertTrue(self.source.with_name("other.en.srt").exists())

    def test_missing_subtitle_language_blocks_changes_without_default(self):
        subtitle = self.source.with_name("original.SDH.srt")
        subtitle.write_text("caption")
        original = self.source.read_bytes()
        with self.assertRaisesRegex(ValueError, "Missing language"):
            apply_item(self.item)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(subtitle.read_text(), "caption")
        self.assertFalse(self.source.with_name(self.item.filename).exists())
        apply_item(self.item, subtitle_options=SubtitleOptions(default_language="fr"))
        self.assertEqual(self.item.path.with_suffix(".fr.cc.srt").read_text(), "caption")

    def test_language_aliases_caption_order_and_settings(self):
        names = ["original.cc.ENG.srt", "original.French.SDH.srt", "original.srt"]
        for name in names:
            self.source.with_name(name).write_text(name)
        options = SubtitleOptions(default_language="en", rename_captions=False)
        entries = subtitle_entries(self.item, options=options)
        self.assertEqual(sum(entry.destination is None for entry in entries), 2)
        self.assertEqual(subtitle_plan(self.item, options=options)[0][1].name, "New title (2020).en.srt")
        apply_item(self.item, subtitle_options=options)
        self.assertEqual(self.item.path.with_suffix(".en.srt").read_text(), "original.srt")
        self.assertTrue(self.source.with_name(names[0]).exists())
        self.assertTrue(self.source.with_name(names[1]).exists())

    def test_normalized_subtitle_collision_keeps_originals(self):
        first = self.source.with_name("original.en.cc.srt")
        second = self.source.with_name("original.en.SDH.srt")
        first.write_text("first")
        second.write_text("second")
        with self.assertRaisesRegex(FileExistsError, "same destination"):
            apply_item(self.item)
        self.assertTrue(self.source.exists())
        self.assertEqual(first.read_text(), "first")
        self.assertEqual(second.read_text(), "second")
        self.assertFalse(self.source.with_name(self.item.filename).exists())

    def test_subtitle_collision_keeps_all_originals(self):
        subtitle = self.source.with_name("original.en.srt")
        subtitle.write_text("original subtitle")
        collision = self.source.with_name("New title (2020).en.srt")
        collision.write_text("existing subtitle")
        original = self.source.read_bytes()
        with self.assertRaisesRegex(FileExistsError, "Subtitle destination"):
            apply_item(self.item)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(subtitle.read_text(), "original subtitle")
        self.assertEqual(collision.read_text(), "existing subtitle")

    def test_subtitle_links_are_rolled_back_if_video_commit_fails(self):
        subtitle = self.source.with_name("original.en.srt")
        subtitle.write_text("original subtitle")
        real_link = os.link
        def link_or_fail(source, target, **kwargs):
            if Path(target).suffix == ".mp4":
                raise OSError("video commit failed")
            return real_link(source, target, **kwargs)
        with patch("mediaflo.core.os.link", side_effect=link_or_fail), patch("mediaflo.fileops.os.rename", side_effect=OSError("video commit failed")):
            with self.assertRaisesRegex(OSError, "video commit failed"):
                apply_item(self.item)
        self.assertTrue(self.source.exists())
        self.assertEqual(subtitle.read_text(), "original subtitle")
        self.assertFalse(self.source.with_name("New title (2020).en.srt").exists())

    def test_subtitle_renaming_can_be_disabled(self):
        subtitle = self.source.with_name("original.fr.srt")
        subtitle.write_text("original subtitle")
        apply_item(self.item, subtitles=False)
        self.assertTrue(subtitle.exists())
        self.assertFalse(self.item.path.with_suffix(".fr.srt").exists())

    @unittest.skipIf(os.name == "nt", "symlinks may require Windows privileges")
    def test_symbolic_link_subtitle_is_not_moved(self):
        target = self.source.with_name("elsewhere.srt")
        target.write_text("shared subtitle")
        subtitle = self.source.with_name("original.en.srt")
        subtitle.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            apply_item(self.item)
        self.assertTrue(self.source.exists())
        self.assertTrue(subtitle.is_symlink())
        self.assertEqual(target.read_text(), "shared subtitle")

    def test_subtitle_cleanup_failure_is_reported_without_data_loss(self):
        subtitle = self.source.with_name("original.en.srt")
        subtitle.write_text("original subtitle")
        original_unlink = Path.unlink
        def unlink_or_fail(path, *args, **kwargs):
            if path == subtitle:
                raise PermissionError("cannot remove")
            return original_unlink(path, *args, **kwargs)
        with patch.object(Path, "unlink", unlink_or_fail):
            warnings = apply_item(self.item)
        self.assertEqual(len(warnings), 1)
        self.assertTrue(self.item.path.exists())
        self.assertEqual(subtitle.read_text(), "original subtitle")
        self.assertEqual(self.item.path.with_suffix(".en.srt").read_text(), "original subtitle")

    def test_in_place_and_invalid_or_stale_edits(self):
        from mutagen.mp4 import MP4

        self.item.filename = self.source.name
        self.item.values["season"] = "nope"
        with self.assertRaises(ValueError):
            apply_item(self.item)
        self.item.values.pop("season")
        self.item.query = "changed"
        with self.assertRaisesRegex(ValueError, "Search again"):
            apply_item(self.item)
        self.item.query = "original"
        apply_item(self.item)
        self.assertEqual(MP4(self.source)["\xa9nam"], ["New title"])


class DescribeApplyTests(unittest.TestCase):
    def test_lists_rename_move_tags_artwork_subtitles_and_nfo(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            item = Item(path=folder / "old.mp4", filename="New.mp4")
            item.existing = {"title": "Same", "date": "2020"}
            item.values = {"title": "Same", "date": "2021", "genre": "Drama"}
            item.locks = {"genre"}
            item.tmdb_artwork = b"new image"
            sidecar = folder / "New.jpg"
            sidecar.write_bytes(b"old")
            plan = ApplyPlan(folder / "New.mp4", False, sidecar, [(folder / "old.en.srt", folder / "New.en.srt")])
            self.assertEqual(describe_apply(item, plan, nfo=True), [
                "Rename to New.mp4", "Update tags: Release date", "Embed new artwork", "Replace the artwork file New.jpg",
                "Rename subtitle old.en.srt to New.en.srt", "Write New.nfo"])
            moved = ApplyPlan(folder / "Show" / "New.mp4", False, None, [])
            self.assertEqual(describe_apply(item, moved)[0], f"Move to {folder / 'Show' / 'New.mp4'}")

    def test_reports_when_nothing_changes(self):
        item = Item(path=Path("/tmp/none/Same.mp4"), filename="Same.mp4")
        self.assertEqual(describe_apply(item, ApplyPlan(item.path, True, None, [])), ["No changes"])


class ReleaseTagSearchTests(unittest.TestCase):
    def test_resolution_and_part_tags_are_left_out_of_the_search(self):
        cases = {
            "Dune.2021.1080p.mp4": "Dune",
            "The Matrix.4K.mp4": "The Matrix",
            "Ghostbusters.pt1.mp4": "Ghostbusters",
            "Ghostbusters.pt2.mp4": "Ghostbusters",
            "Some Film Part 2.mp4": "Some Film",
            "Heat (1995) 720p.m4v": "Heat",
        }
        for name, query in cases.items():
            with self.subTest(name=name):
                item = guess(Path("/tmp/library") / name)
                self.assertEqual(item.query, query)
                self.assertEqual(item.filename, name)

    def test_release_tags_are_kept_in_the_proposed_filename_unless_turned_off(self):
        item = guess(Path("/tmp/library/Dune.2021.1080p.mp4"))
        self.assertEqual(item.release_tags, ("1080p",))
        item.values = {"title": "Dune", "date": "2021-10-22"}
        self.assertEqual(proposed_filename(item), "Dune (2021).1080p.mp4")
        self.assertEqual(proposed_filename(item, keep_tags=False), "Dune (2021).mp4")

    def test_part_tags_keep_multi_part_movies_apart(self):
        first = guess(Path("/tmp/library/Ghostbusters.pt1.mp4"))
        second = guess(Path("/tmp/library/Ghostbusters.pt2.mp4"))
        for item in (first, second):
            item.values = {"title": "Ghostbusters", "date": "1984-06-08"}
        self.assertEqual(proposed_filename(first), "Ghostbusters (1984).pt1.mp4")
        self.assertEqual(proposed_filename(second), "Ghostbusters (1984).pt2.mp4")

    def test_tags_do_not_change_episode_search(self):
        item = guess(Path("/tmp/library/3 Body Problem.S01E01.1080p.mp4"))
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "3 Body Problem", 1, 1))


if __name__ == "__main__":
    unittest.main()


class NameTemplateTests(unittest.TestCase):
    def test_default_templates_keep_the_existing_names(self):
        movie = Item(path=Path("/tmp/Dune.mp4"), kind="movie", values={"title": "Dune", "date": "2021-10-22"})
        episode = Item(path=Path("/tmp/x.mp4"), kind="tv", season=1, episode=2,
                       values={"title": "Safe", "series": "Firefly", "series_year": "2002"})
        self.assertEqual(proposed_filename(movie), "Dune (2021).mp4")
        self.assertEqual(proposed_filename(episode), "Firefly - S01E02 - Safe.mp4")

    def test_custom_templates_are_used(self):
        templates = {"movie": "{title} [{year}]", "tv": "{series} {season}x{episode:02d} {title}"}
        movie = Item(path=Path("/tmp/Dune.mp4"), kind="movie", values={"title": "Dune", "date": "2021-10-22"})
        episode = Item(path=Path("/tmp/x.mp4"), kind="tv", season=1, episode=2,
                       values={"title": "Safe", "series": "Firefly"})
        self.assertEqual(proposed_filename(movie, templates=templates), "Dune [2021].mp4")
        self.assertEqual(proposed_filename(episode, templates=templates), "Firefly 1x02 Safe.mp4")

    def test_bad_templates_are_reported(self):
        self.assertEqual(template_error("{title} ({year})", "movie"), "")
        self.assertIn("{title}", template_error("{title} {nope}", "movie"))
        self.assertTrue(template_error("{title", "movie"))
        self.assertTrue(template_error("{title}/{year}", "movie"))

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from mediaflo.core import (DEFAULT_TAG_DELIMITERS, ORGANIZED_TV_FOLDERS, TMDB, FolderLayout, Item, SubtitleOptions, apply_item, collect, episode_identity, episode_title_query, guess, movie_certification, set_tag_delimiters, label_error, parse_labels, proposed_filename, rank_artwork_options, tv_content_rating,
                           read_existing, safe_component, subtitle_entries, subtitle_plan, template_error, ApplyPlan, describe_apply, plan_apply)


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

    def test_tmdb_movie_certification_uses_the_selected_country_and_prefers_theatrical(self):
        release_dates = {"results": [
            {"iso_3166_1": "GB", "release_dates": [{"type": 3, "certification": "12A"}]},
            {"iso_3166_1": "US", "release_dates": [
                {"type": 4, "certification": "R"}, {"type": 3, "certification": "PG-13"}]},
        ]}
        self.assertEqual(movie_certification(release_dates, "US"), "PG-13")
        self.assertEqual(movie_certification(release_dates, "CA"), "")

    def test_tmdb_movie_details_include_selected_country_certification(self):
        client = TMDB("test-key", country="GB")
        data = {"title": "Movie", "vote_average": 7.8, "production_companies": [{"name": "Studio"}],
                "credits": {"cast": [{"name": "Lead Actor"}, {"name": "Second Actor"}, {"name": "Lead Actor"}],
                            "crew": [{"job": "Director", "name": "Director"},
                                     {"job": "Executive Producer", "name": "Producer"},
                                     {"job": "Casting", "name": "Casting Director"}]},
                "release_dates": {"results": [
            {"iso_3166_1": "US", "release_dates": [{"type": 3, "certification": "PG-13"}]},
            {"iso_3166_1": "GB", "release_dates": [{"type": 3, "certification": "12A"}]},
        ]}}
        with patch.object(client, "get", return_value=data) as get:
            values, _ = client.details(guess(Path("Movie.mp4")), {"id": 7})
        get.assert_called_once_with("movie/7", append_to_response="release_dates,credits")
        self.assertEqual((values["content_rating"], values["content_rating_country"]), ("12A", "GB"))
        self.assertEqual(values["viewer_score"], "7.8")
        self.assertEqual([values[key] for key in ("directors", "producers", "cast", "studio")],
                         ["Director", "Producer", "Lead Actor; Second Actor", "Studio"])

    def test_tmdb_tv_details_include_selected_country_content_rating(self):
        client = TMDB("test-key", country="CA")
        series = {"name": "Show", "first_air_date": "2020-01-01", "production_companies": [{"name": "Studio"}],
                  "credits": {"crew": [{"job": "Executive Producer", "name": "Series Producer"}]},
                  "networks": [{"name": "Network"}], "content_ratings": {"results": [
            {"iso_3166_1": "US", "rating": "TV-14"}, {"iso_3166_1": "CA", "rating": "14+"}]}}
        episode = {"name": "Pilot", "air_date": "2020-01-02", "credits": {"cast": [{"name": "Regular"}]},
                   "crew": [{"job": "Director", "name": "Episode Director"}], "guest_stars": [{"name": "Guest"}]}
        with patch.object(client, "get", side_effect=[series, episode]) as get:
            values, _ = client.details(Item(Path("Show S01E01.mkv"), kind="tv", season=1, episode=1), {"id": 9})
        self.assertEqual(get.call_args_list[0].args, ("tv/9",))
        self.assertEqual(get.call_args_list[0].kwargs, {"append_to_response": "content_ratings,credits"})
        self.assertEqual(get.call_args_list[1].kwargs, {"append_to_response": "credits"})
        self.assertEqual((values["content_rating"], values["content_rating_country"]), ("14+", "CA"))
        self.assertEqual([values[key] for key in ("directors", "cast", "studio", "network")],
                         ["Episode Director", "Regular; Guest", "Studio", "Network"])
        self.assertEqual(values["producers"], "Series Producer")
        self.assertEqual(tv_content_rating(series["content_ratings"], "GB"), "")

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

    def test_textless_any_language_and_a_language_with_no_images_rank_as_they_say(self):
        from mediaflo.core import TEXTLESS

        options = [
            {"file_path": "/french.jpg", "width": 4000, "height": 6000, "iso_639_1": "fr"},
            {"file_path": "/english.jpg", "width": 1000, "height": 1500, "iso_639_1": "en"},
            {"file_path": "/textless.jpg", "width": 2000, "height": 3000, "iso_639_1": None},
        ]

        def ranked(language):
            return [option["file_path"] for option in rank_artwork_options(options, preferred_language=language)]

        self.assertEqual(ranked(TEXTLESS), ["/textless.jpg", "/french.jpg", "/english.jpg"])
        self.assertEqual(ranked(""), ["/french.jpg", "/english.jpg", "/textless.jpg"])
        # Japanese, with no Japanese images: the textless ones, then the rest, rather than only textless ones.
        self.assertEqual(ranked("ja"), ["/textless.jpg", "/french.jpg", "/english.jpg"])

    def test_the_year_comes_from_the_name_or_the_shows_folder(self):
        from mediaflo.core import known_year

        cases = {"Magnum P.I. (1980)/Season 07/Magnum, P.I. - S07E01 - L.A. (1).mp4": "1980",
                 "Downloads/Magnum.P.I.S07E01.1080p.mkv": "",
                 "Downloads/Doctor.Who.2005.S01E01.mkv": "2005",
                 "Show/Season 01/Show - S01E01 - 1984.mkv": "",
                 "Movies/Dune.2021.2160p.mkv": "2021"}
        for name, year in cases.items():
            with self.subTest(name=name):
                self.assertEqual(known_year(guess(Path("/media") / name)), year)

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
            with self.assertRaisesRegex(ValueError, "Several episodes have this title"):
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

    def test_subtitle_override_can_exclude_a_link_for_one_video(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            video = folder / "Movie.mp4"
            subtitle = folder / "Movie.en.srt"
            video.touch()
            subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
            item = guess(video)
            item.subtitle_overrides[str(subtitle)] = {"skip": True}
            self.assertEqual(subtitle_entries(item), [])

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
            with self.assertRaisesRegex(ValueError, "Several episodes have this title"):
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

    def test_forced_subtitles_are_read_from_the_name_or_guessed_from_the_text(self):
        def srt(cues):
            return "\n\n".join(f"{index}\n00:{minute:02d}:{second:02d},000 --> 00:{minute:02d}:{second + 2:02d},000\n{text}"
                                for index, (minute, second, text) in enumerate(cues, 1))
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            item = guess(folder / "Movie.mp4")
            item.filename = "Renamed.mp4"
            (folder / "Movie.en.forced.srt").write_text(srt([(1, 0, "Hello")]))
            (folder / "Movie.de.SDH.forced.srt").write_text(srt([(1, 0, "Hallo")]))
            # Dialogue every few seconds, with sound descriptions in many cues: CC/SDH.
            (folder / "Movie.fr.srt").write_text(srt([(minute, second, "[door slams]" if second % 20 == 0 else "Bonjour, ça va bien ?")
                                                        for minute in range(3) for second in range(0, 58, 4)]))
            # A few short lines spread over forty minutes: forced.
            (folder / "Movie.es.srt").write_text(srt([(minute, 10, "Sign: Exit") for minute in range(0, 40, 8)]))
            (folder / "Movie.it.srt").write_text(srt([(minute, second, "Ciao, come stai?") for minute in range(3) for second in range(0, 58, 4)]))
            entries = {entry.path.name: entry for entry in subtitle_entries(item)}
            self.assertEqual(entries["Movie.en.forced.srt"].destination.name, "Renamed.en.forced.srt")
            self.assertEqual(entries["Movie.de.SDH.forced.srt"].destination.name, "Renamed.de.cc.forced.srt")
            self.assertEqual((entries["Movie.fr.srt"].destination.name, entries["Movie.fr.srt"].guessed), ("Renamed.fr.cc.srt", ("captions",)))
            self.assertEqual((entries["Movie.es.srt"].destination.name, entries["Movie.es.srt"].guessed), ("Renamed.es.forced.srt", ("forced",)))
            self.assertEqual((entries["Movie.it.srt"].destination.name, entries["Movie.it.srt"].guessed), ("Renamed.it.srt", ()))
            self.assertEqual(entries["Movie.en.forced.srt"].guessed, ())
            item.subtitle_overrides = {str(folder / "Movie.es.srt"): {"forced": False}, str(folder / "Movie.it.srt"): {"forced": True}}
            entries = {entry.path.name: entry for entry in subtitle_entries(item)}
            self.assertEqual(entries["Movie.es.srt"].destination.name, "Renamed.es.srt")
            self.assertEqual(entries["Movie.it.srt"].destination.name, "Renamed.it.forced.srt")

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
                with self.assertRaisesRegex(ValueError, "Matches more than one video"):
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
            warnings = apply_item(self.item, sidecar=True, destination=destination, layout=FolderLayout(tv=ORGANIZED_TV_FOLDERS))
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
        self.assertEqual(output_path(self.item, destination, FolderLayout(tv=ORGANIZED_TV_FOLDERS)).parent, destination / "A Show" / "Season 01")
        self.item.kind = "movie"
        self.item.match_signature = (self.item.kind, self.item.query, self.item.season, self.item.episode)
        apply_item(self.item, destination=destination, layout=FolderLayout(tv=ORGANIZED_TV_FOLDERS))
        self.assertEqual(self.item.path.parent, destination)

    def test_an_existing_destination_is_replaced_only_when_agreed_to(self):
        from mediaflo.core import plan_apply
        library = self.source.parent / "Library"
        library.mkdir()
        existing = library / "New title (2020).mp4"
        existing.write_bytes(b"old copy")
        (self.source.parent / "original.en.srt").write_text("new subtitle")
        old_subtitle = library / "New title (2020).en.srt"
        old_subtitle.write_text("old subtitle")
        with self.assertRaises(FileExistsError):
            plan_apply(self.item, destination=library)
        plan = plan_apply(self.item, destination=library, replace=True)
        self.assertEqual(plan.replaces, [existing, old_subtitle])
        self.assertEqual(describe_apply(self.item, plan)[:2], [
            "Permanently delete the existing New title (2020).mp4 and put this file in its place",
            "Permanently delete the existing New title (2020).en.srt and put this file in its place"])
        # A file that was not agreed to, such as one that appeared after the preview, is never deleted.
        with self.assertRaises(FileExistsError):
            apply_item(self.item, destination=library, replace=[existing])
        self.assertEqual(existing.read_bytes(), b"old copy")
        self.assertTrue(self.source.exists())
        self.assertEqual(apply_item(self.item, destination=library, replace=plan.replaces), [])
        self.assertEqual(self.item.path, existing)
        self.assertNotEqual(existing.read_bytes(), b"old copy")
        self.assertEqual(old_subtitle.read_text(), "new subtitle")
        self.assertFalse(self.source.exists())
        self.assertEqual(self.item.undo_log["deleted"], [str(existing), str(old_subtitle)])

    def test_replaced_files_can_go_to_the_trash(self):
        from mediaflo.core import plan_apply
        library = self.source.parent / "Library"
        library.mkdir()
        existing = library / "New title (2020).mp4"
        existing.write_bytes(b"old copy")
        trashed = []
        plan = plan_apply(self.item, destination=library, replace=True)
        plan.trash = True
        self.assertEqual(describe_apply(self.item, plan)[0],
                         "Move the existing New title (2020).mp4 to the trash and put this file in its place")
        # When the trash refuses, nothing is replaced and the original stays where it was.
        with patch("mediaflo.audio_tracks.move_to_trash", return_value=False), self.assertRaises(OSError):
            apply_item(self.item, destination=library, replace=[existing], trash_replaced=True)
        self.assertEqual(existing.read_bytes(), b"old copy")
        self.assertTrue(self.source.exists())

        def trash(path):
            trashed.append((path, path.read_bytes()))
            path.unlink()
            return True

        with patch("mediaflo.audio_tracks.move_to_trash", side_effect=trash):
            self.assertEqual(apply_item(self.item, destination=library, replace=[existing], trash_replaced=True), [])
        self.assertEqual(trashed, [(existing, b"old copy")])
        self.assertEqual(self.item.path, existing)
        self.assertFalse(self.source.exists())

    def test_a_failed_apply_names_the_step_that_failed(self):
        from mediaflo.fileops import error_text
        from mediaflo.inplace import DoesNotFit
        library = self.source.parent / "Library"
        library.mkdir()
        with patch("mediaflo.core.copy_file", side_effect=PermissionError(13, "Permission denied", "temp")), \
             patch("mediaflo.core.write_fast_start", side_effect=DoesNotFit), self.assertRaises(PermissionError) as raised:
            apply_item(self.item, destination=library)
        self.assertEqual(error_text(raised.exception),
                         f"Copying original.mp4 to {library}: [Errno 13] Permission denied: 'temp'")
        self.assertTrue(self.source.exists())
        self.assertEqual(list(library.iterdir()), [])

    def test_the_file_being_moved_is_never_replaced(self):
        from mediaflo.core import plan_apply
        # Another name for the same file, as a name differing only in case is on Windows and macOS.
        os.link(self.source, self.source.with_name(self.item.filename))
        with self.assertRaises(FileExistsError):
            plan_apply(self.item, replace=True)

    def test_collections_choose_the_folder_inside_the_save_location(self):
        from mediaflo.core import item_collection, output_path
        library = self.source.parent / "Videos"
        library.mkdir()
        layout = FolderLayout("movies/{collection}/{title} ({year})", "tvshows/{collection}/" + ORGANIZED_TV_FOLDERS,
                              ("General", "Additional", "Kids/General", "Kids/Additional"))
        episode = Item(path=library / "tvshows" / "Kids" / "General" / "Bluey (2018)" / "Season 01" / "e.mp4", kind="tv", season=1,
                       filename="Bluey - S01E01 - Magic Xylophone.mp4", values={"series": "Bluey", "series_year": "2018"})
        # A file already in a collection's folders stays in that collection, the longest one that fits.
        self.assertEqual(item_collection(episode, layout), "Kids/General")
        self.assertEqual(output_path(episode, library, layout), episode.path.with_name(episode.filename))
        episode.values["series"] = "AC/DC: Live"
        self.assertEqual(output_path(episode, library, layout).parent.parent.name, "AC DC Live (2018)")
        self.assertEqual(item_collection(self.item, layout), "General")
        self.item.collection = "Additional"
        apply_item(self.item, destination=library, layout=layout)
        self.assertEqual(self.item.path, library / "movies" / "Additional" / "New title (2020)" / "New title (2020).mp4")
        self.assertTrue(self.item.path.exists())
        # Without collections, {collection} is left out rather than leaving an empty folder name.
        self.item.collection = ""
        self.assertEqual(output_path(self.item, library, FolderLayout("movies/{collection}/{title}")).parent, library / "movies" / "New title")

    def test_folder_templates_are_checked(self):
        from mediaflo.core import folder_template_error
        self.assertEqual(folder_template_error(""), "")
        self.assertEqual(folder_template_error("tvshows/{collection}/{series} ({year})/Season {season:02d}"), "")
        self.assertIn("{collection}", folder_template_error("{name}"))
        self.assertTrue(folder_template_error("movies/{title"))
        self.assertTrue(folder_template_error("movies/../{title}"))
        self.assertTrue(folder_template_error("movies:{title}"))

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
        from mediaflo import fileops
        copy = fileops.copy_file

        def copy_then_change(source, target, progress=None):
            result = copy(source, target, progress)
            if Path(source) == subtitle:
                subtitle.write_text("changed during processing")
            return result
        real_link = os.link

        def link_in_one_folder(source, target, **kwargs):
            if Path(source).parent != Path(target).parent:
                raise OSError("another drive")
            return real_link(source, target, **kwargs)

        with patch("mediaflo.fileops.copy_file", side_effect=copy_then_change), patch("mediaflo.fileops.os.link", side_effect=link_in_one_folder):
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
                 "original.es.srt": ".es.srt", "original.de.closedcaptions.srt": ".de.cc.srt"}
        for name in names:
            self.source.with_name(name).write_text(name)
        self.source.with_name("other.en.srt").write_text("leave this too")
        self.assertEqual(len(subtitle_plan(self.item)), 6)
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


class LabelTests(unittest.TestCase):
    def movie(self, name="Dune.mp4", labels=()):
        item = guess(Path("/tmp/library") / name)
        item.values = {"title": "Dune", "date": "2021-10-22"}
        item.labels = labels
        return item

    def test_labels_follow_the_name_with_a_dot_or_as_written(self):
        self.assertEqual(proposed_filename(self.movie(labels=("1080p",))), "Dune (2021).1080p.mp4")
        self.assertEqual(proposed_filename(self.movie(labels=("[H265]", "[1080p]", "[HDR10]"))), "Dune (2021)[H265][1080p][HDR10].mp4")
        self.assertEqual(proposed_filename(self.movie(labels=(" [H265]", "4K", " - Remux"))), "Dune (2021) [H265].4K - Remux.mp4")

    def test_labels_are_added_to_episodes(self):
        episode = Item(path=Path("/tmp/x.mkv"), kind="tv", season=1, episode=2, values={"title": "Safe", "series": "Firefly"}, labels=("1080p",))
        self.assertEqual(proposed_filename(episode), "Firefly - S01E02 - Safe.1080p.mkv")

    def test_templates_place_tags_and_labels(self):
        templates = {"movie": "{title} ({year}) - {labels} {tags}", "tv": ""}
        item = self.movie("Dune.2021.pt1.mp4", labels=("1080p", "HDR"))
        self.assertEqual(proposed_filename(item, templates=templates), "Dune (2021) - 1080p.HDR pt1.mp4")
        self.assertEqual(proposed_filename(self.movie(), templates=templates), "Dune (2021) -.mp4")
        self.assertEqual(proposed_filename(item, templates={"movie": "{labels} {title}", "tv": ""}), "1080p.HDR Dune.pt1.mp4")
        self.assertEqual(template_error("{title} ({year}) {tags}{labels}", "movie"), "")

    def test_a_label_replaces_the_same_release_tag(self):
        item = self.movie("Dune.2021.1080p.mp4", labels=("[1080p]",))
        self.assertEqual(proposed_filename(item), "Dune (2021)[1080p].mp4")
        item.labels = ("1080P",)
        self.assertEqual(proposed_filename(item), "Dune (2021).1080P.mp4")

    def test_bracketed_labels_in_a_filename_are_kept_and_left_out_of_the_search(self):
        cases = {
            "Dune (2021)[H265][1080p][HDR10].mkv": ("Dune", ("[H265]", "[1080p]", "[HDR10]"), "Dune (2021)[H265][1080p][HDR10].mkv"),
            "Dune (2021) [H265][1080p].mkv": ("Dune", (" [H265]", "[1080p]"), "Dune (2021) [H265][1080p].mkv"),
            "Dune.2021.1080p.[H265].mkv": ("Dune", ("1080p", "[H265]"), "Dune (2021).1080p[H265].mkv"),
            "Dune [2021] 4K.mkv": ("Dune", ("4K",), "Dune (2021).4K.mkv"),
            "[REC] (2007) [1080p].mkv": ("[REC]", (" [1080p]",), "Dune (2021) [1080p].mkv"),
        }
        for name, (query, tags, proposed) in cases.items():
            with self.subTest(name=name):
                item = self.movie(name)
                self.assertEqual((item.query, item.release_tags), (query, tags))
                self.assertEqual(proposed_filename(item), proposed)
                self.assertEqual(proposed_filename(item, keep_tags=False), "Dune (2021).mkv")

    def test_bracketed_labels_do_not_change_episode_search(self):
        item = guess(Path("/tmp/library/Firefly S01E02 - Safe [1080p][H265].mkv"))
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "Firefly", 1, 2))
        self.assertEqual(episode_title_query(item), ("Firefly", "Safe"))

    def test_a_tag_the_template_spells_out_is_not_repeated(self):
        item = self.movie("Dune (2021) [H265].mkv")
        self.assertEqual(proposed_filename(item, templates={"movie": "{title} ({year}) [H265]", "tv": ""}), "Dune (2021) [H265].mkv")

    def test_labels_and_templates_use_details_read_from_the_video(self):
        item = self.movie("Dune.2021.1080p.mkv", labels=("[{codec}][{resolution}][{hdr}]", " {audio} {channels}"))
        self.assertEqual(proposed_filename(item), "Dune (2021).1080p.mkv")
        item.media = {"resolution": "1080p", "codec": "H264", "hdr": "", "audio": "AAC", "channels": "2.0"}
        self.assertEqual(proposed_filename(item), "Dune (2021)[H264][1080p] AAC 2.0.mkv")
        item.media["hdr"] = "HDR10"
        self.assertEqual(proposed_filename(item, keep_tags=False), "Dune (2021)[H264][1080p][HDR10] AAC 2.0.mkv")
        item.labels = ("{resolution}",)
        self.assertEqual(proposed_filename(item), "Dune (2021).1080p.mkv")
        item.labels = ()
        templates = {"movie": "{title} ({year}) [{hdr}] ({resolution} {codec})", "tv": ""}
        self.assertEqual(proposed_filename(item, templates=templates), "Dune (2021) [HDR10] (1080p H264).mkv")
        item.media = {}
        self.assertEqual(proposed_filename(item, templates=templates), "Dune (2021).1080p.mkv")
        self.assertEqual(template_error(templates["movie"], "movie"), "")
        self.assertEqual(label_error("[{codec}][{hdr}]"), "")
        self.assertIn("{resolution}", label_error("[{bitrate}]"))
        self.assertTrue(label_error("[{codec]"))

    def test_details_in_upper_case_and_a_4k_label_in_place_of_a_2160p_tag(self):
        item = self.movie("Dune.2021.2160p.mkv", labels=("{quality}", "[{audio}][{language}]"))
        item.media = {"resolution": "2160p", "quality": "4K", "audio": "TrueHD Atmos", "language": "ENG"}
        self.assertEqual(proposed_filename(item), "Dune (2021).4K[TrueHD Atmos][ENG].mkv")
        self.assertEqual(proposed_filename(item, upper=True), "Dune (2021).4K[TRUEHD ATMOS][ENG].mkv")
        item.labels = ("{resolution}", "Remux")
        self.assertEqual(proposed_filename(item, upper=True), "Dune (2021).2160p.Remux.mkv")

    def test_a_movie_title_ends_at_its_year(self):
        for name, query in (("Dune.2021.1080p.BluRay.x264-GROUP.mkv", "Dune"), ("Dune (2021) - Directors Cut [Remux].mkv", "Dune"),
                            ("Dune (2021).1080p.mkv", "Dune"), ("Blade Runner 2049 (2017) 2160p WEB-DL.mkv", "Blade Runner 2049"),
                            ("2012.1080p.mkv", ""), ("Dune BluRay.mkv", "Dune BluRay")):
            with self.subTest(name=name):
                self.assertEqual(guess(Path("/tmp/library") / name).query, query)
        self.assertEqual(guess(Path("/tmp/library/Dune.2021.pt1.1080p.mkv")).release_tags, ("pt1", "1080p"))

    def test_an_episode_name_ends_at_the_first_tag_delimiter(self):
        self.addCleanup(set_tag_delimiters, DEFAULT_TAG_DELIMITERS)
        names = {"Show - S01E02 - Red Coast.1080p.H265.mkv": "Red Coast", "Show - S01E02 - Red Coast - WEB-DL x264.mkv": "Red Coast",
                 "Show - S01E02 - Red Coast [Remux] extra.mkv": "Red Coast", "Show.S01E02.Red.Coast.720p.WEB-DL.x264-GRP.mkv": "Red Coast",
                 "Show - S01E02 - Mr. Robot Spider-Man.mkv": "Mr Robot Spider-Man", "Show - S01E02.1080p.mkv": "",
                 "Show - S01E02 - Red Coast (WEB-DL).mkv": "Red Coast (WEB-DL)", "Show.S01E02.Red.Coast.WEB-DL.x264.mkv": "Red Coast WEB-DL x264"}
        for name, title in names.items():
            with self.subTest(name=name):
                self.assertEqual(episode_title_query(guess(Path("/tmp/library") / name)), ("Show", title))
        set_tag_delimiters("( web-dl")
        self.assertEqual(episode_title_query(guess(Path("/tmp/library/Show - S01E02 - Red Coast (WEB-DL).mkv"))), ("Show", "Red Coast"))
        self.assertEqual(episode_title_query(guess(Path("/tmp/library/Show.S01E02.Red.Coast.WEB-DL.x264.mkv"))), ("Show", "Red Coast"))
        self.assertEqual(episode_title_query(guess(Path("/tmp/library/Show - S01E02 - Red Coast.Remux.mkv"))), ("Show", "Red Coast Remux"))
        set_tag_delimiters("")
        self.assertEqual(episode_title_query(guess(Path("/tmp/library/Show - S01E02 - Red Coast - 1080p x264.mkv"))), ("Show", "Red Coast"))

    def test_tags_after_an_episode_name_do_not_stop_a_subtitle_linking_by_title(self):
        video = guess(Path("/tmp/library/Show - S01E02 - Red Coast.1080p.H265.mkv"))
        subtitle = guess(Path("/tmp/library/Show - S01E02 - Red Coast [WEB].mp4"))
        self.assertEqual(episode_identity(video), ("show", "red coast", (1, 2)))
        self.assertEqual(episode_identity(video), episode_identity(subtitle))
        self.assertEqual(episode_identity(guess(Path("/tmp/library/Show - Red Coast.1080p.mkv")))[:2], ("show", "red coast"))

    def test_labels_and_templates_can_include_the_matched_id(self):
        item = self.movie("Dune.2021.mkv", labels=("{plex_id}",))
        item.matched, item.tmdb_id, item.match_source = True, 438631, "tmdb"
        self.assertEqual(proposed_filename(item), "Dune (2021) {tmdb-438631}.mkv")
        item.labels = ("{jellyfin_id}", "[{match_id}]")
        self.assertEqual(proposed_filename(item), "Dune (2021) [tmdbid-438631][tmdb-438631].mkv")
        item.match_source = "tvmaze"
        item.labels = ("{plex_id}", "{tvmaze_id}")
        self.assertEqual(proposed_filename(item), "Dune (2021).438631.mkv")
        item.labels, item.match_source = (), "tvdb"
        self.assertEqual(proposed_filename(item, templates={"movie": "{title} ({year}) {plex_id}", "tv": ""}), "Dune (2021) {tvdb-438631}.mkv")
        item.matched = False
        item.labels = ("[{tmdb_id}]",)
        self.assertEqual(proposed_filename(item), "Dune (2021).mkv")
        self.assertEqual(label_error("{plex_id}"), "")

    def test_labels_are_read_one_per_line(self):
        self.assertEqual(parse_labels("1080p\n\n [H265]  \n1080p\n   \n4K"), ["1080p", " [H265]", "4K"])
        self.assertEqual(label_error("[DTS-HD MA 5.1]"), "")
        self.assertTrue(label_error("16:9"))
        self.assertTrue(label_error("a/b"))


class WorkFileTests(unittest.TestCase):
    """MediaFlo's files in progress, and files Windows will not look at, do not stop a folder being read."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.video = self.folder / "24 - S03E14 - Day 3 200 AM.mp4"
        self.video.touch()
        (self.folder / "24 - S03E14 - Day 3 200 AM.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
        self.work = self.folder / ".24 - S03E18 - Day 3 600 AM.mediaflo-audio.mp4"
        self.work.touch()

    def test_work_files_are_recognized_by_name(self):
        from mediaflo.core import is_work_file
        self.assertTrue(is_work_file(self.work))
        self.assertTrue(is_work_file(self.folder / ".mediaflo-k2j3h4.mkv"))
        self.assertTrue(is_work_file(self.folder / ".mediaflo-Movie.nfo"))
        self.assertFalse(is_work_file(self.video))
        self.assertFalse(is_work_file(self.folder / "mediaflo-notes.mp4"))

    def test_folder_scans_leave_out_work_files(self):
        self.assertEqual(collect([self.folder]), [self.video])

    def test_a_file_windows_refuses_to_check_does_not_stop_subtitles_being_found(self):
        locked = self.folder / "24 - S03E18 - Day 3 600 AM.mp4"
        locked.touch()
        real_is_file = Path.is_file

        def is_file(path):
            # What Windows says about a file another program is writing on a network share.
            if path.name in (locked.name, self.work.name):
                raise OSError(33, "The process cannot access the file because another process has locked a portion of the file")
            return real_is_file(path)

        with patch.object(Path, "is_file", is_file):
            entries = subtitle_entries(Item(self.video, kind="tv", query="24", season=3, episode=14, filename=self.video.name))
            found = collect([self.folder])
        self.assertEqual([entry.path.name for entry in entries], ["24 - S03E14 - Day 3 200 AM.en.srt"])
        self.assertEqual(found, [self.video])



class SidecarTests(unittest.TestCase):
    """Subtitles and episode thumbnails that no video in the list claims are listed, matched, and renamed on their own."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def movie(self, name, **values):
        path = self.folder / name
        if not path.exists():
            path.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there, how are you today?\n")
        item = guess(path)
        item.values = {"title": "Dune", "date": "2021-09-15", **values}
        item.matched, item.match_signature = True, (item.kind, item.query, item.season, item.episode)
        return item

    def test_names_are_read_without_their_language_or_thumbnail_marker(self):
        subtitle = guess(Path("Dune.2021.1080p.en.sdh.srt"))
        self.assertEqual((subtitle.kind, subtitle.query, subtitle.release_tags, subtitle.media), ("movie", "Dune", ("1080p",), {}))
        thumb = guess(Path("Firefly - S01E02 - Safe-thumb.jpg"))
        self.assertEqual((thumb.kind, thumb.query, thumb.season, thumb.episode), ("tv", "Firefly", 1, 2))
        self.assertEqual(episode_title_query(guess(Path("Firefly - S01E02 Safe.fr.srt"))), ("Firefly", "Safe"))
        self.assertIsNone(guess(Path("Dune.mkv")).media)

    def test_folder_scans_find_subtitles_and_episode_images_only(self):
        from mediaflo.core import collect_sidecars
        for name in ("Show S01E01.mkv", "Show S01E01.en.srt", "Show S01E01-thumb.jpg", "poster.jpg", "Season 01.png", "fanart.jpeg"):
            (self.folder / name).touch()
        (self.folder / ".mediaflo-x.srt").touch()
        self.assertEqual([path.name for path in collect_sidecars([self.folder])], ["Show S01E01-thumb.jpg", "Show S01E01.en.srt"])
        self.assertEqual(collect_sidecars([self.folder / "poster.jpg"]), [self.folder / "poster.jpg"])
        self.assertEqual(collect([self.folder]), [self.folder / "Show S01E01.mkv"])

    def test_only_files_no_listed_video_claims_are_listed(self):
        from mediaflo.core import unlinked_sidecars
        video = self.folder / "Movie.mp4"
        names = ["Movie.en.srt", "Other.en.srt", "Movie.jpg", "Movie-thumb.png"]
        paths = [self.folder / name for name in names]
        elsewhere = self.folder / "Elsewhere"
        elsewhere.mkdir()
        lone = elsewhere / "Movie.fr.srt"
        self.assertEqual(unlinked_sidecars([*paths, lone], [guess(video)]), [paths[1], lone])
        # An image chosen by itself is listed even with a video's name.
        self.assertEqual(unlinked_sidecars(paths[2:], [guess(video)], chosen=[paths[3]]), [paths[3]])
        # A video named by its episode title alone may still link an episode's subtitle once it is matched.
        title_only = guess(self.folder / "Red Coast.mp4")
        self.assertEqual(unlinked_sidecars([self.folder / "3 Body Problem_S01E01.en.srt", self.folder / "Notes.en.srt"], [title_only]),
                         [self.folder / "Notes.en.srt"])

    def test_proposed_names_keep_the_subtitle_language_and_thumbnail_marker(self):
        self.assertEqual(proposed_filename(self.movie("dune.2021.en.SDH.srt")), "Dune (2021).en.cc.srt")
        self.assertEqual(proposed_filename(self.movie("dune.2021.forced.fre.srt")), "Dune (2021).fr.forced.srt")
        unlabelled = self.movie("dune.2021.srt")
        self.assertEqual(proposed_filename(unlabelled), "Dune (2021).srt")
        self.assertEqual(proposed_filename(unlabelled, subtitle_options=SubtitleOptions(default_language="de")), "Dune (2021).de.srt")
        unlabelled.subtitle_overrides[str(unlabelled.path)] = {"language": "es", "captions": True}
        self.assertEqual(proposed_filename(unlabelled), "Dune (2021).es.cc.srt")
        thumb = guess(Path("firefly.s01e02-thumb.JPG"))
        thumb.values = {"series": "Firefly", "title": "Safe"}
        self.assertEqual(proposed_filename(thumb), "Firefly - S01E02 - Safe-thumb.JPG")

    def test_a_listed_subtitle_is_not_renamed_with_its_video(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        subtitle = self.folder / "Movie.en.srt"
        subtitle.write_text("subtitle")
        item = Item(video, filename="New (2020).mp4")
        self.assertEqual(subtitle_plan(item), [(subtitle, self.folder / "New (2020).en.srt")])
        listed = guess(subtitle)
        self.assertEqual(subtitle_plan(item, peers=[item, listed]), [])
        self.assertEqual(subtitle_plan(listed, "Dune (2021).en.srt"), [])
        self.assertEqual([entry.destination for entry in subtitle_entries(listed, "Dune (2021).en.srt")], [self.folder / "Dune (2021).en.srt"])

    def test_applying_a_subtitle_only_renames_it_and_can_move_it_to_the_save_location(self):
        item = self.movie("dune.2021.en.srt", series="Dune", series_year="2021")
        item.kind, item.season, item.match_signature = "tv", 1, ("tv", item.query, 1, 0)
        item.filename = "Dune - S01E00 - Dune.en.srt"
        target = self.folder / "Library"
        target.mkdir()
        plan = plan_apply(item, destination=target, layout=FolderLayout(tv=ORGANIZED_TV_FOLDERS))
        self.assertEqual(describe_apply(item, plan, nfo=True), ["Move to " + str(target / "Dune (2021)" / "Season 01" / item.filename)])
        original = item.path
        self.assertEqual(apply_item(item, sidecar=True, nfo=True, destination=target, layout=FolderLayout(tv=ORGANIZED_TV_FOLDERS)), [])
        self.assertEqual(item.path, target / "Dune (2021)" / "Season 01" / "Dune - S01E00 - Dune.en.srt")
        self.assertTrue(item.path.exists())
        self.assertFalse(original.exists())
        self.assertEqual(sorted(path.name for path in item.path.parent.iterdir()), [item.path.name])
        self.assertEqual(item.undo_log["renames"], [(str(original), str(item.path))])
        self.assertIsNone(item.undo_log["tags"])

    def matched_video(self, name, filename, folder=None):
        path = (folder or self.folder) / name
        path.touch()
        item = guess(path)
        item.matched, item.filename = True, filename
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        return item

    def test_files_named_for_a_video_fold_into_that_video_only(self):
        from mediaflo.core import companion_folds
        subs = self.folder / "Subs"
        subs.mkdir()
        video = self.matched_video("dune.mkv", "Dune (2021).mkv")
        beside = self.movie("dune.en.srt")
        beside.filename = "Dune (2021).en.srt"
        below = self.movie("Subs/dune.fr.srt")
        below.filename = "Dune (2021).fr.srt"
        thumb = self.movie("dune-thumb.jpg")
        thumb.filename = "Dune (2021)-thumb.jpg"
        other = self.movie("other.en.srt")
        other.filename = "Arrival (2016).en.srt"
        unmatched = guess(self.folder / "dune.de.srt")
        unmatched.filename = "Dune (2021).de.srt"
        folds = companion_folds([video, beside, below, thumb, other, unmatched])
        # One not matched yet goes too, by its name as it is now: dune.de.srt is dune.mkv's.
        self.assertEqual([(file, target) for file, target in folds], [(beside, video), (below, video), (thumb, video), (unmatched, video)])
        # Two videos with that name: neither takes the file.
        twin = self.matched_video("dune copy.mkv", "Dune (2021).mkv")
        self.assertEqual(companion_folds([video, twin, beside]), [])

    def test_a_folded_subtitle_and_image_are_renamed_with_their_video(self):
        video = self.matched_video("dune.mkv", "Dune (2021).mkv")
        video.values = {"title": "Dune", "date": "2021-09-15"}
        subtitle = self.folder / "dune.srt"
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there, how are you today?\n")
        image = self.folder / "dune-thumb.jpg"
        image.touch()
        video.companions = [str(subtitle), str(image)]
        video.subtitle_overrides[str(subtitle)] = {"language": "es"}
        entries = subtitle_entries(video, video.filename, peers=[video])
        self.assertEqual([(entry.path, entry.destination) for entry in entries], [(subtitle, self.folder / "Dune (2021).es.srt")])
        plan = plan_apply(video, subtitles=False)
        self.assertIn((image, self.folder / "Dune (2021)-thumb.jpg"), plan.subtitle_moves)
        self.assertNotIn(subtitle, [source for source, _ in plan.subtitle_moves])
        self.assertIn((subtitle, self.folder / "Dune (2021).es.srt"), plan_apply(video).subtitle_moves)

    def test_a_subtitle_without_a_language_or_the_right_extension_is_not_applied(self):
        unlabelled = self.movie("dune.2021.srt")
        unlabelled.filename = "Dune (2021).srt"
        with self.assertRaisesRegex(ValueError, "Missing language"):
            plan_apply(unlabelled)
        self.assertEqual(plan_apply(unlabelled, subtitle_options=SubtitleOptions(default_language="en")).target.name, "Dune (2021).srt")
        wrong = self.movie("dune.2021.en.srt")
        wrong.filename = "Dune (2021).en.txt"
        with self.assertRaisesRegex(ValueError, "different extension"):
            plan_apply(wrong)

    def test_batch_rename_keeps_the_subtitle_language_and_thumbnail_marker(self):
        from mediaflo.batch_rename import pattern_names
        items = [guess(self.folder / "show.s01e01.en.sdh.srt"), guess(self.folder / "show.s01e02-thumb.jpg")]
        self.assertEqual(pattern_names(items, "Show <Original>"), ["Show show.s01e01.en.cc.srt", "Show show.s01e02-thumb.jpg"])
        self.assertEqual(pattern_names(items[1:], "Show <Original>", options=SubtitleOptions(thumbnails="remove")), ["Show show.s01e02.jpg"])

    def test_languages_joined_by_underscores_and_track_numbers_are_read(self):
        from mediaflo.core import split_subtitle_name
        disc = "THE_FLINTSTONES_THE_COMPLETE_SERIES_DISC_3"
        names = {f"{disc}.Title201_eng_4608.srt": (f"{disc}.Title201", "eng"), "Movie_fra.srt": ("Movie", "fra"),
                 "Movie - English SDH.srt": ("Movie", "English.SDH"), "Movie_eng.sdh.srt": ("Movie", "eng.sdh"),
                 "Movie.spa.forced.srt": ("Movie", "spa.forced"), "Show_S01E01_Part_Two.srt": ("Show_S01E01_Part_Two", ""),
                 "Le_fin_2.srt": ("Le_fin_2", ""), "Movie_sdh.srt": ("Movie_sdh", ""), "eng.srt": ("eng", ""),
                 "Show_S02E01_Lord Baltimore (No_ 104).en.closedcaptions.srt": ("Show_S02E01_Lord Baltimore (No_ 104)", "en.closedcaptions")}
        self.assertEqual({name: split_subtitle_name(name) for name in names}, names)
        self.assertEqual(guess(Path(f"{disc}.Title201_fra_4608.srt")).query, "THE FLINTSTONES THE COMPLETE SERIES Title201")

    def test_regional_languages_and_filler_words_are_read(self):
        from mediaflo.core import split_subtitle_name, subtitle_language
        show = "Heartland_S20E02_Apples Never Fall"
        names = {f"{show}.en-us.Dialog.Subtitle.srt": (show, "en-us.Dialog.Subtitle"), f"{show}.fr-ca.Dialog.Subtitle.srt": (show, "fr-ca.Dialog.Subtitle"),
                 "Movie.es-419.forced.srt": ("Movie", "es-419.forced"), "Movie.pt_BR.srt": ("Movie", "pt_BR"), "Movie_eng_Dialog.srt": ("Movie", "eng.Dialog"),
                 # Filler words with no language may be part of the title.
                 "Movie.Full.srt": ("Movie.Full", ""), "Movie.Subtitle.srt": ("Movie.Subtitle", ""), "Movie_Subtitle.srt": ("Movie_Subtitle", ""),
                 "Show.sub.srt": ("Show.sub", "")}
        self.assertEqual({name: split_subtitle_name(name) for name in names}, names)
        self.assertEqual([subtitle_language(code) for code in ("en-US", "fr_ca", "es-419", "fr-cc", "subs")], ["en", "fr", "es", "", ""])
        self.assertEqual(guess(Path(f"{show}.fr-ca.Dialog.Subtitle.srt")).query, "Heartland")

    def test_regional_subtitles_link_to_their_video_by_language_alone(self):
        show = "Heartland_S20E02_Apples Never Fall"
        video = self.folder / f"{show}.mkv"
        video.touch()
        for region in ("en-us", "fr-ca"):
            (self.folder / f"{show}.{region}.Dialog.Subtitle.srt").write_text("subtitle")
        entries = subtitle_entries(guess(video), "Heartland - S20E02 - Apples Never Fall.mkv")
        self.assertEqual(sorted((entry.destination.name, entry.language, entry.blocking) for entry in entries),
                         [("Heartland - S20E02 - Apples Never Fall.en.srt", "en", False), ("Heartland - S20E02 - Apples Never Fall.fr.srt", "fr", False)])
        row = guess(self.folder / f"{show}.fr-ca.Dialog.Subtitle.srt")
        row.values = {"series": "Heartland", "title": "Apples Never Fall"}
        self.assertEqual(proposed_filename(row), "Heartland - S20E02 - Apples Never Fall.fr.srt")

    def test_ripped_subtitles_link_to_their_video_with_their_language(self):
        disc = "THE_FLINTSTONES_THE_COMPLETE_SERIES_DISC_3"
        video = self.folder / f"{disc}.Title201.mkv"
        video.touch()
        for language in ("eng", "fra"):
            (self.folder / f"{disc}.Title201_{language}_4608.srt").write_text("subtitle")
        entries = subtitle_entries(guess(video), "The Flintstones - S03E01 - The Swimming Pool.mkv")
        self.assertEqual(sorted(entry.destination.name for entry in entries),
                         ["The Flintstones - S03E01 - The Swimming Pool.en.srt", "The Flintstones - S03E01 - The Swimming Pool.fr.srt"])

    def test_a_name_without_a_language_is_read_from_the_text(self):
        french = " ".join(["Je ne sais pas ce que tu veux, mais elle est dans la maison avec les enfants et nous."] * 4)
        subtitle = self.folder / "Movie.srt"
        subtitle.write_text(f"1\n00:00:01,000 --> 00:00:04,000\n{french}\n")
        (self.folder / "Movie.mp4").touch()
        entry, = subtitle_entries(Item(self.folder / "Movie.mp4", filename="Movie (2020).mp4"), options=SubtitleOptions(default_language="en"))
        self.assertEqual((entry.language, entry.guessed, entry.destination.name), ("fr", ("language",), "Movie (2020).fr.srt"))
        # The default language is for text too short or unclear to tell.
        subtitle.write_text("1\n00:00:01,000 --> 00:00:04,000\nHi.\n")
        entry, = subtitle_entries(Item(self.folder / "Movie.mp4", filename="Movie (2020).mp4"), options=SubtitleOptions(default_language="en"))
        self.assertEqual((entry.language, entry.guessed), ("en", ()))

    def test_only_subtitles_whose_names_could_match_are_looked_at(self):
        # On a network drive each look at a file is a round trip, so a folder of other videos' subtitles is not checked.
        for number in range(1, 21):
            for name in (f"show.{number:03d}.mkv", f"show.{number:03d}.en.srt", f"Show - S01E{number:02d}.mkv", f"Show - S01E{number:02d}.en.srt"):
                (self.folder / name).write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
        looked_at = []
        real_is_file = Path.is_file

        def is_file(path):
            if path.suffix == ".srt":
                looked_at.append(path.name)
            return real_is_file(path)

        with patch.object(Path, "is_file", is_file):
            for name in ("show.007.mkv", "Show - S01E07.mkv"):
                looked_at.clear()
                entries = subtitle_entries(guess(self.folder / name))
                self.assertEqual([entry.path.name for entry in entries], [name[:-4] + ".en.srt"])
                self.assertEqual(looked_at, [name[:-4] + ".en.srt"])

    def test_subtitle_linking_checks_only_potentially_competing_videos(self):
        video = self.folder / "Movie.mkv"
        video.touch()
        rival = self.folder / "Movie.mp4"
        rival.mkdir()
        (self.folder / "Unrelated.mkv").touch()
        (self.folder / "Movie.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello.\n")
        looked_at = []
        real_is_file = Path.is_file

        def is_file(path):
            if path.suffix in {".mkv", ".mp4"}:
                looked_at.append(path)
            return real_is_file(path)

        with patch.object(Path, "is_file", is_file):
            entry, = subtitle_entries(guess(video))
        self.assertFalse(entry.ambiguous)
        self.assertEqual(looked_at, [rival])
        rival.rmdir()
        rival.touch()
        entry, = subtitle_entries(guess(video))
        self.assertTrue(entry.ambiguous)

    def test_the_thumbnail_setting_adds_or_removes_thumb(self):
        marked, plain = guess(Path("firefly.s01e02-thumb.jpg")), guess(Path("firefly.s01e02.png"))
        for item in (marked, plain):
            item.values = {"series": "Firefly", "title": "Safe"}
        names = {setting: [proposed_filename(item, subtitle_options=SubtitleOptions(thumbnails=setting)) for item in (marked, plain)]
                 for setting in ("keep", "add", "remove")}
        self.assertEqual(names, {"keep": ["Firefly - S01E02 - Safe-thumb.jpg", "Firefly - S01E02 - Safe.png"],
                                 "add": ["Firefly - S01E02 - Safe-thumb.jpg", "Firefly - S01E02 - Safe-thumb.png"],
                                 "remove": ["Firefly - S01E02 - Safe.jpg", "Firefly - S01E02 - Safe.png"]})


if __name__ == "__main__":
    unittest.main()


class LargeFolderTests(unittest.TestCase):
    def test_linking_compares_each_subtitle_only_with_videos_that_could_share_it(self):
        # Every subtitle compared with every video grows with the square of a season: 200 videos with 2 subtitles each
        # would be 80,000 comparisons. Through the folder's index it stays near the number of subtitles.
        import mediaflo.core as core
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for number in range(1, 201):
                stem = f"Show.S{(number - 1) // 50 + 1:02d}E{(number - 1) % 50 + 1:02d}.1080p"
                (folder / f"{stem}.mkv").touch()
                for language in ("en", "fr"):
                    (folder / f"{stem}.{language}.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there.\n")
            items = [guess(path) for path in sorted(folder.glob("*.mkv"))]
            calls = []
            score = core.subtitle_match_score

            def counted(candidate, item):
                calls.append(1)
                return score(candidate, item)

            with patch.object(core, "subtitle_match_score", counted):
                listings = {}
                linked = [core.subtitle_entries(item, item.path.name, peers=items, listings=listings) for item in items]
                unlinked = core.unlinked_sidecars(sorted(folder.glob("*.srt")), items)
            self.assertEqual([len(entries) for entries in linked], [2] * 200)
            self.assertTrue(all(entry.destination is not None for entries in linked for entry in entries))
            self.assertEqual(unlinked, [])
            self.assertLess(len(calls), 2000)

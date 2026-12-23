from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings

from mediaflo import keystore
from mediaflo.core import TMDB, Candidate, Item, guess, SubtitleEntry, episode_title_query, fetch_candidate, find_candidates, image_size, match_confidence, subtitle_concern, tvmaze_still_option
from mediaflo.providers import TVMaze


class MatchConfidenceTests(unittest.TestCase):
    def test_exact_close_and_weak_titles(self):
        self.assertEqual(match_confidence("Dune", "Dune"), "exact")
        self.assertEqual(match_confidence("Alien", "Aliens"), "close")
        self.assertEqual(match_confidence("Dune", "Dune: Part Two"), "weak")
        self.assertEqual(match_confidence("", "Dune"), "weak")


class MatchScoreTests(unittest.TestCase):
    def scores(self, path, query, results):
        from mediaflo.core import score_candidates

        item = Item(path=Path(path), query=query)
        candidates = [Candidate(result, match_confidence(query, result["title"]), source=source) for source, result in results]
        return [(candidate.score, [reason[0] for reason in candidate.reasons]) for candidate in score_candidates(item, candidates)]

    def test_the_year_in_the_name_raises_the_result_from_that_year_and_lowers_the_other(self):
        scores = self.scores("/tmp/none/Heat (1995).mp4", "Heat", [("tmdb", {"title": "Heat", "release_date": "1995-12-15"}),
                                                                    ("tmdb", {"title": "Heat", "release_date": "1986-03-14"})])
        self.assertEqual(scores[0], (90, ["Title matches", "Year matches"]))
        self.assertEqual(scores[1][0], 30)

    def test_the_same_title_twice_without_a_year_is_less_sure_than_one_alone_and_the_first_is_likelier(self):
        alone = self.scores("/tmp/none/Heat.mp4", "Heat", [("tmdb", {"title": "Heat", "release_date": "1995-12-15"})])
        twice = self.scores("/tmp/none/Heat.mp4", "Heat", [("tmdb", {"title": "Heat", "release_date": "1995-12-15"}),
                                                          ("tmdb", {"title": "Heat", "release_date": "1986-03-14"})])
        self.assertEqual(alone[0][0], 80)
        self.assertEqual(twice[0], (75, ["Title matches", "First of the results with this title"]))
        self.assertEqual(twice[1], (55, ["Title matches", "Another result has the same title"]))

    def test_another_source_agreeing_adds_to_the_score_and_a_different_title_scores_low(self):
        scores = self.scores("/tmp/none/Heat.mp4", "Heat", [("tmdb", {"title": "Heat", "release_date": "1995-12-15"}),
                                                           ("tvdb", {"title": "Heat", "release_date": "1995-12-15"}),
                                                           ("tmdb", {"title": "The Heat", "release_date": "2013-06-28"})])
        self.assertEqual(scores[0][0], 85)
        self.assertIn("Another source agrees", scores[0][1])
        self.assertLess(scores[2][0], 60)


class FindCandidatesTests(unittest.TestCase):
    def test_candidates_are_ordered_by_title_confidence(self):
        item = Item(path=Path("/tmp/none/Dune.mp4"), query="Dune", filename="Dune.mp4")
        client = TMDB("key")
        results = [{"id": 2, "title": "Dune: Part Two"}, {"id": 1, "title": "Dune"}]
        with patch.object(client, "episode_by_title", return_value=None), patch.object(client, "search", return_value=results):
            candidates = find_candidates(client, item)
        self.assertEqual([candidate.result["id"] for candidate in candidates], [1, 2])
        self.assertEqual([candidate.confidence for candidate in candidates], ["exact", "weak"])

    def test_inferred_episode_is_a_single_exact_candidate(self):
        item = Item(path=Path("/tmp/none/Show - Pilot.mp4"), query="Show - Pilot")
        client = TMDB("key")
        inferred = ("Show", {"id": 9, "name": "Show"}, 1, 1)
        with patch.object(client, "episode_by_title", return_value=inferred), patch.object(client, "search") as search:
            candidates = find_candidates(client, item)
        search.assert_not_called()
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].inferred, inferred)
        self.assertEqual(candidates[0].confidence, "exact")


class SameTitleTests(unittest.TestCase):
    """Magnum P.I.: TMDB finds the 2018 remake first, which has five of the 1980 show's eight seasons."""

    REMAKE = {"id": 79593, "name": "Magnum P.I.", "first_air_date": "2018-09-24"}
    ORIGINAL = {"id": 734, "name": "Magnum, P.I.", "first_air_date": "1980-12-11"}

    def test_the_year_of_the_shows_folder_picks_between_shows_with_the_same_title(self):
        from mediaflo.matching import gather_candidates

        item = guess(Path("/tmp/none/Magnum P.I. (1980)/Season 01/Magnum, P.I. - S01E03 - China Doll.mp4"))
        client = TMDB("key")
        with patch.object(client, "episode_by_title", return_value=None), patch.object(client, "search", return_value=[self.REMAKE, self.ORIGINAL]):
            _, candidates, _ = gather_candidates({"tmdb": client}, item)
        self.assertEqual([candidate.result["id"] for candidate in candidates], [734, 79593])

    def test_a_show_without_the_episode_gives_way_to_the_next_with_the_same_title(self):
        from mediaflo.core import EpisodeMissing
        from mediaflo.matching import fetch_first

        item = guess(Path("/tmp/none/Magnum.P.I.S07E01.mkv"))
        client = TMDB("key")
        remake, original = Candidate(self.REMAKE, "exact"), Candidate(self.ORIGINAL, "exact")

        def details(target, result):
            if result["id"] == 79593:
                raise EpisodeMissing("TMDB has no episode S07E01 for Magnum P.I. (2018).")
            return {"title": "L.A. (1)"}, None

        with patch.object(client, "details", side_effect=details), patch.object(client, "best_artwork", return_value=(None, "")):
            chosen, result = fetch_first({"tmdb": client}, item, [remake, original])
            self.assertIs(chosen, original)
            self.assertEqual(result[0]["title"], "L.A. (1)")
            # A result less sure of the title is not tried; the first show's reason is given.
            with self.assertRaisesRegex(EpisodeMissing, r"Magnum P\.I\. \(2018\)"):
                fetch_first({"tmdb": client}, item, [remake, Candidate(self.ORIGINAL, "close")])

    def test_tmdb_says_which_show_has_no_such_episode(self):
        import requests
        from types import SimpleNamespace
        from mediaflo.core import EpisodeMissing

        client = TMDB("key")

        def get(endpoint, **params):
            if "/episode/" in endpoint:
                raise requests.HTTPError("404 Client Error", response=SimpleNamespace(status_code=404))
            return self.REMAKE

        with patch.object(client, "get", side_effect=get), \
             self.assertRaisesRegex(EpisodeMissing, r"TMDB has no episode S07E01 for Magnum P\.I\. \(2018\)\."):
            client.details(guess(Path("/tmp/none/Magnum.P.I.S07E01.mkv")), self.REMAKE)


class EpisodeTitleMatchTests(unittest.TestCase):
    def test_episode_title_query_ignores_the_code_and_release_tags(self):
        numbered = Item(path=Path("/tmp/none/Show - S01E09 - Red Coast 1080p.mp4"), kind="tv", query="Show", season=1, episode=9)
        self.assertEqual(episode_title_query(numbered), ("Show", "Red Coast"))
        titled = Item(path=Path("/tmp/none/Show - Red Coast.mp4"), query="Show")
        self.assertEqual(episode_title_query(titled), ("Show", "Red Coast"))

    def test_title_match_replaces_wrong_numbers_when_enabled(self):
        item = Item(path=Path("/tmp/none/Show - S01E09 - Red Coast.mp4"), kind="tv", query="Show", season=1, episode=9)
        client = TMDB("key")
        with patch.object(client, "episodes_named", return_value=[({"id": 9, "name": "Show"}, 2, 4)]) as named, \
             patch.object(client, "search") as search:
            candidates = find_candidates(client, item, match_by_title=True)
        named.assert_called_once_with("Show", "Red Coast")
        search.assert_not_called()
        self.assertEqual(candidates[0].inferred, ("Show", {"id": 9, "name": "Show"}, 2, 4))

    def test_numbers_are_used_when_the_option_is_off(self):
        item = Item(path=Path("/tmp/none/Show - S01E09 - Red Coast.mp4"), kind="tv", query="Show", season=1, episode=9)
        client = TMDB("key")
        with patch.object(client, "episodes_named") as named, patch.object(client, "episode_by_title", return_value=None), \
             patch.object(client, "search", return_value=[]):
            find_candidates(client, item)
        named.assert_not_called()

    def test_title_match_falls_back_to_search_when_no_episode_has_the_title(self):
        item = Item(path=Path("/tmp/none/Show - S01E09 - Unknown Title.mp4"), kind="tv", query="Show", season=1, episode=9)
        client = TMDB("key")
        with patch.object(client, "episodes_named", return_value=[]), patch.object(client, "episode_by_title", return_value=None), \
             patch.object(client, "search", return_value=[{"id": 1, "name": "Show"}]) as search:
            candidates = find_candidates(client, item, match_by_title=True)
        search.assert_called_once()
        self.assertEqual(candidates[0].result["id"], 1)


def png_header(width, height):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height)


class ArtworkSizeTests(unittest.TestCase):
    def test_image_size_reads_png_and_jpeg_headers(self):
        jpeg = b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 4) + b"\x00\x00" + b"\xff\xc0" + struct.pack(">H", 11) + b"\x08" + struct.pack(">HH", 1000, 1500) + b"\x03"
        self.assertEqual(image_size(png_header(1280, 720)), (1280, 720))
        self.assertEqual(image_size(jpeg), (1500, 1000))
        self.assertIsNone(image_size(b"not an image"))


class TVMazeStillOptionTests(unittest.TestCase):
    def test_tvmaze_still_is_an_option_sized_from_its_header(self):
        tvmaze = TVMaze()
        still = png_header(640, 360)
        with patch.object(tvmaze, "search", return_value=[{"id": 9, "name": "Show"}]), \
             patch.object(tvmaze, "artwork_options", return_value=[{"file_path": "http://example/still.png", "label": "Episode still"}]), \
             patch.object(tvmaze, "artwork", return_value=(still, "png")):
            option = tvmaze_still_option(tvmaze, "Show", 1, 2)
        self.assertEqual(option, {"file_path": "http://example/still.png", "width": 640, "height": 360, "iso_639_1": None,
                                  "label": "TVmaze episode still", "source": "tvmaze"})


class TVMazeArtworkFallbackTests(unittest.TestCase):
    def setUp(self):
        self.item = Item(path=Path("/tmp/none/Show - S01E02.mp4"), kind="tv", query="Show", season=1, episode=2, filename="Show - S01E02.mp4")
        self.candidate = Candidate({"id": 5, "name": "Show"}, "exact", source="tmdb")
        self.client = TMDB("key")
        self.tvmaze = TVMaze()

    def run_fetch(self, primary, still=None, tvmaze_error=None):
        with patch.object(self.client, "details", return_value=({"series": "Show"}, "/still.jpg")), \
             patch.object(self.client, "best_artwork", return_value=(primary, "png")), \
             patch.object(self.tvmaze, "search", side_effect=tvmaze_error, return_value=[{"id": 9, "name": "Show"}]), \
             patch.object(self.tvmaze, "artwork_options", return_value=[{"file_path": "http://example/still.png", "label": "Episode still"}]), \
             patch.object(self.tvmaze, "artwork", return_value=(still, "png")):
            return fetch_candidate(self.client, self.item, self.candidate, self.tvmaze)

    def test_larger_tvmaze_still_is_the_default(self):
        small, large = png_header(320, 180), png_header(1280, 720)
        _, artwork, image_type, warning, *_ = self.run_fetch(small, still=large)
        self.assertEqual(artwork, large)
        self.assertEqual((image_type, warning), ("png", ""))

    def test_primary_artwork_is_kept_when_it_is_at_least_as_large(self):
        large, small = png_header(1280, 720), png_header(320, 180)
        _, artwork, *_ = self.run_fetch(large, still=small)
        self.assertEqual(artwork, large)

    def test_tvmaze_failure_keeps_the_primary_artwork(self):
        primary = png_header(320, 180)
        _, artwork, *_ = self.run_fetch(primary, tvmaze_error=ConnectionError("offline"))
        self.assertEqual(artwork, primary)


class EpisodeOrderTests(unittest.TestCase):
    # TMDB's episode group details, as its API reference shows them: each group is a season in this order, and episode
    # positions count from 0 within it.
    GROUP = {"id": "dvd", "type": 3, "groups": [
        {"order": 1, "name": "Season 1", "episodes": [{"order": 0, "season_number": 1, "episode_number": 11, "name": "Serenity"},
                                                      {"order": 1, "season_number": 1, "episode_number": 1, "name": "The Train Job"}]}]}

    def setUp(self):
        self.item = Item(path=Path("/tmp/none/Firefly - S01E01.mkv"), kind="tv", query="Firefly", season=1, episode=1)

    def tmdb(self):
        client = TMDB("key")
        def get(endpoint, **params):
            if endpoint == "tv/1437/episode_groups":
                return {"results": [{"id": "dvd", "name": "DVD Order", "type": 3}, {"id": "arc", "name": "Story", "type": 5}]}
            if endpoint == "tv/episode_group/dvd":
                return self.GROUP
            if endpoint == "tv/1437":
                return {"name": "Firefly", "first_air_date": "2002-09-20"}
            if endpoint.startswith("tv/1437/season/"):
                season, episode = endpoint.split("/")[3], endpoint.split("/")[5]
                return {"name": f"aired S{season}E{episode}", "still_path": f"/{season}x{episode}.jpg"}
            if endpoint.endswith("/images"):
                return {"stills": []}
            raise AssertionError(endpoint)
        client.get = get
        return client

    def test_tmdb_episode_groups_are_the_other_orders_and_map_to_the_usual_numbers(self):
        client = self.tmdb()
        self.assertEqual(client.episode_orders(1437), [("dvd", "DVD Order", "dvd"), ("arc", "Story (Story arc)", "")])
        values, image = client.details(Item(**{**self.item.__dict__, "episode_order": "dvd"}), {"id": 1437})
        self.assertEqual((values["title"], image), ("aired S1E11", "/1x11.jpg"))
        # The file's own numbers are written, in the order it uses.
        self.assertEqual((values["season"], values["episode"], values["episode_id"]), ("1", "1", "S01E01"))
        with self.assertRaises(ValueError):
            client.details(Item(**{**self.item.__dict__, "episode": 9, "episode_order": "dvd"}), {"id": 1437})

    def test_a_kind_of_order_uses_each_shows_own_order_of_that_kind_unless_the_show_has_one_chosen(self):
        client = self.tmdb()
        candidate = Candidate({"id": 1437, "name": "Firefly"}, "exact", source="tmdb")
        with patch.object(client, "best_artwork", return_value=(None, "")):
            usual = fetch_candidate(client, self.item, candidate)
            dvd = fetch_candidate(client, self.item, candidate, kind="dvd")
            absolute = fetch_candidate(client, self.item, candidate, kind="absolute")
            chosen = fetch_candidate(client, self.item, candidate, orders={"tmdb-1437": ("", "")}, kind="dvd")
        self.assertEqual((usual[0]["title"], usual[5:]), ("aired S1E1", ("", "", "")))
        self.assertEqual((dvd[0]["title"], dvd[5:]), ("aired S1E11", ("dvd", "DVD Order", "")))
        # A show without an order of the kind asked for keeps its usual order, and says so.
        self.assertEqual((absolute[0]["title"], absolute[5:7]), ("aired S1E1", ("", "")))
        self.assertEqual(absolute[7], "TMDB has no absolute order for this show, so its usual order was used.")
        # A show whose order was chosen keeps it, whatever kind is asked for.
        self.assertEqual((chosen[0]["title"], chosen[5]), ("aired S1E1", ""))
        from mediaflo.matching import set_match
        set_match(self.item, dvd, (False, {"movie": "{title} ({year})", "tv": "{series} - S{season:02d}E{episode:02d} - {title}"}, False, None))
        self.assertEqual((self.item.episode_order, self.item.episode_order_name), ("dvd", "DVD Order"))

    def test_an_episode_is_found_in_another_order_from_its_usual_numbers(self):
        from mediaflo.providers import TVDB
        client = self.tmdb()
        self.assertEqual(client.order_position(1437, "dvd", 1, 11), (1, 1))
        self.assertEqual(client.order_position(1437, "dvd", 1, 1), (1, 2))
        self.assertEqual(client.order_position(1437, "", 1, 5), (1, 5))
        with self.assertRaises(ValueError):
            client.order_position(1437, "dvd", 2, 1)
        tvdb = TVDB("key")
        lists = {"series/7/episodes/default/eng": {"episodes": [{"id": 70, "seasonNumber": 1, "number": 11}]},
                 "series/7/episodes/dvd/eng": {"episodes": [{"id": 71, "seasonNumber": 1, "number": 2}, {"id": 70, "seasonNumber": 1, "number": 1}]}}
        tvdb.get = lambda endpoint, **params: lists.get(endpoint, {})
        self.assertEqual(tvdb.order_position(7, "dvd", 1, 11), (1, 1))
        with self.assertRaises(ValueError):
            tvdb.order_position(7, "dvd", 1, 3)

    def test_thetvdb_and_tvmaze_look_episodes_up_in_the_chosen_order(self):
        from mediaflo.providers import TVDB
        tvdb = TVDB("key")
        asked = []
        def get(endpoint, **params):
            asked.append(endpoint)
            if endpoint == "series/7/extended":
                return {"name": "Firefly", "seasons": [{"type": {"type": "official", "name": "Aired Order"}},
                                                       {"type": {"type": "dvd", "name": "DVD Order"}}, {"type": {"type": "dvd", "name": "DVD Order"}},
                                                       {"type": {"type": "alternate", "name": "Alternate Order"}}]}
            return {"episodes": [{"seasonNumber": 1, "number": 1, "name": "Serenity", "image": "/s.jpg"}]}
        tvdb.get = get
        self.assertEqual(tvdb.episode_orders(7), [("dvd", "DVD Order", "dvd"), ("alternate", "Alternate Order", "")])
        values, _ = tvdb.details(Item(**{**self.item.__dict__, "episode_order": "dvd"}), {"id": 7})
        self.assertEqual(values["title"], "Serenity")
        self.assertEqual(asked[-1], "series/7/episodes/dvd/eng")
        tvmaze = TVMaze()
        lists = [{"id": 1, "dvd_release": True}, {"id": 2, "streaming_premiere": True, "webChannel": {"name": "Netflix"}}]
        alternate = [{"season": 1, "number": 1, "_embedded": {"episodes": [{"season": 1, "number": 11, "name": "Serenity"}]}}]
        answers = {"shows/180": {"name": "Firefly"}, "shows/180/alternatelists": lists}
        with patch.object(tvmaze, "get", side_effect=lambda endpoint, **params: answers.get(endpoint, alternate)):
            self.assertEqual(tvmaze.episode_orders(180), [("1", "DVD release", "dvd"), ("2", "Streaming premiere (Netflix)", "")])
            item = Item(**{**self.item.__dict__, "episode_order": "1"})
            self.assertEqual(tvmaze.details(item, {"id": 180})[0]["title"], "Serenity")
            self.assertEqual(tvmaze.aired_episode(180, item), (1, 11))


class SubtitleConcernTests(unittest.TestCase):
    def test_concern_levels_follow_the_most_serious_problem(self):
        clean = SubtitleEntry(Path("a.en.srt"), Path("Show.en.srt"), reason="Same name as the video")
        episode_only = SubtitleEntry(Path("b.srt"), Path("Show.fr.srt"), reason="Same episode", episode_only=True)
        skipped = SubtitleEntry(Path("c.srt"), None, "Skipped by subtitle settings")
        blocked = SubtitleEntry(Path("d.srt"), None, "Unrecognized language", blocking=True)
        self.assertEqual(subtitle_concern([clean]), "")
        self.assertEqual(subtitle_concern([clean, episode_only]), "orange")
        self.assertEqual(subtitle_concern([clean, skipped]), "yellow")
        self.assertEqual(subtitle_concern([episode_only, skipped, blocked]), "red")
        self.assertEqual(subtitle_concern([]), "")


class FakeKeyring:
    def __init__(self):
        self.passwords = {}

    def get_password(self, service, account):
        return self.passwords.get((service, account))

    def set_password(self, service, account, value):
        self.passwords[(service, account)] = value

    def delete_password(self, service, account):
        self.passwords.pop((service, account), None)


class KeystoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = QSettings(str(Path(directory.name) / "settings.ini"), QSettings.Format.IniFormat)

    def test_key_is_kept_in_settings_when_no_keyring_is_available(self):
        with patch.object(keystore, "_keyring", return_value=None):
            keystore.save_key(self.settings, "abc")
            self.assertEqual(keystore.load_key(self.settings), "abc")
        self.assertEqual(self.settings.value("tmdb_key"), "abc")

    def test_legacy_setting_moves_into_the_keyring(self):
        keyring = FakeKeyring()
        self.settings.setValue("tmdb_key", "old-key")
        with patch.object(keystore, "_keyring", return_value=keyring):
            self.assertEqual(keystore.load_key(self.settings), "old-key")
        self.assertEqual(keyring.passwords[(keystore.SERVICE, keystore.ACCOUNT)], "old-key")
        self.assertFalse(self.settings.contains("tmdb_key"))

    def test_clearing_the_key_removes_it_from_the_keyring(self):
        keyring = FakeKeyring()
        with patch.object(keystore, "_keyring", return_value=keyring):
            keystore.save_key(self.settings, "new-key")
            keystore.save_key(self.settings, "")
            self.assertEqual(keystore.load_key(self.settings), "")
        self.assertEqual(keyring.passwords, {})


if __name__ == "__main__":
    unittest.main()

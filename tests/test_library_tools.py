from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import requests
from PySide6.QtWidgets import QApplication

from mediaflo import library, library_check, mediaserver, metadata_cache, queue_rules
from mediaflo.core import Candidate, Item, SubtitleEntry, pending_change, runtime_reason, score_runtimes


class AlreadyCorrectTests(unittest.TestCase):
    def item(self, **values):
        path = Path("/library/Movies/Dune (2021)/Dune (2021).mkv")
        return Item(path=path, matched=True, filename=path.name, values={"title": "Dune", **values}, existing={"title": "Dune"})

    def test_a_file_named_filed_and_tagged_as_matched_changes_nothing(self):
        item = self.item()
        self.assertEqual(pending_change(item, item.path, []), "none")

    def test_only_tags_or_artwork_to_write_is_a_tags_change(self):
        item = self.item(date="2021-10-22")
        self.assertEqual(pending_change(item, item.path, []), "tags")
        item = self.item()
        item.tmdb_artwork, item.existing_artwork_data = b"new", b"old"
        self.assertEqual(pending_change(item, item.path, []), "tags")

    def test_a_rename_a_move_or_a_subtitle_rename_is_a_full_change(self):
        item = self.item()
        self.assertEqual(pending_change(item, item.path.with_name("Dune.mkv"), []), "")
        subtitle = SubtitleEntry(item.path.with_suffix(".srt"), item.path.with_suffix(".en.srt"))
        self.assertEqual(pending_change(item, item.path, [subtitle]), "")
        item.matched = False
        self.assertEqual(pending_change(item, item.path, []), "")


class QueueStateTests(unittest.TestCase):
    def test_the_queue_says_already_correct_and_tags_only(self):
        from mediaflo.ui_helpers import QUEUE_FILTERS, queue_state
        item = Item(path=Path("/m/Dune (2021).mkv"), matched=True, status="Ready for review", match_confidence="exact")
        self.assertEqual(queue_state(item, [], "none"), ("correct", "muted", "Already correct"))
        self.assertEqual(queue_state(item, [], "tags")[2], "Tags only")
        self.assertEqual(queue_state(item, [], "")[2], "Ready")
        self.assertIn("correct", dict(QUEUE_FILTERS))


class RuntimeTests(unittest.TestCase):
    def test_a_close_length_agrees_and_a_far_one_disagrees(self):
        self.assertEqual(runtime_reason(155, 156)[1], 10)
        self.assertEqual(runtime_reason(95, 156)[1], -15)
        # An extended cut 20% longer says nothing either way, and so do short files.
        self.assertIsNone(runtime_reason(187, 156))
        self.assertIsNone(runtime_reason(12, 156))

    def test_the_result_whose_length_fits_comes_first(self):
        first = Candidate({"id": 1, "title": "Solaris"}, "exact", score=80)
        second = Candidate({"id": 2, "title": "Solaris"}, "exact", score=75)
        lengths = {1: 167, 2: 99}
        ordered = score_runtimes([first, second], 99.2, lambda candidate: lengths[candidate.result["id"]])
        self.assertEqual([candidate.result["id"] for candidate in ordered], [2, 1])
        self.assertIn("Length matches ({v0} min)", [text for text, _, _ in ordered[0].reasons])
        # Without the file's length, nothing is looked up.
        lookup = MagicMock()
        self.assertEqual(score_runtimes([first, second], 0, lookup), [first, second])
        lookup.assert_not_called()


class MediaServerTests(unittest.TestCase):
    def test_paths_are_named_as_the_server_sees_them(self):
        self.assertEqual(mediaserver.server_path("/srv/media/TV/Show/S01E01.mkv", "/srv/media", "/data"), "/data/TV/Show/S01E01.mkv")
        self.assertEqual(mediaserver.server_path("/elsewhere/a.mkv", "/srv/media", "/data"), "/elsewhere/a.mkv")
        self.assertEqual(mediaserver.server_path("/srv/media/a.mkv", "/srv/media", "D:\\Media"), "D:\\Media\\a.mkv")

    def test_plex_scans_the_folder_in_the_section_that_holds_it(self):
        session = MagicMock()
        sections = (b'<MediaContainer><Directory key="2" title="TV"><Location path="/data/TV"/></Directory>'
                    b'<Directory key="1" title="Movies"><Location path="/data/Movies"/></Directory></MediaContainer>')
        session.get.return_value = SimpleNamespace(content=sections, raise_for_status=lambda: None)
        config = {"kind": "plex", "url": "http://plex:32400", "token": "secret", "local": "/srv/media", "remote": "/data"}
        message = mediaserver.refresh(config, ["/srv/media/TV/Show/Season 01/S01E01.mkv", "/srv/media/Other/x.mkv"], session)
        self.assertEqual(message, ("Asked Plex to refresh 1 of 2 files.", True))
        scan = session.get.call_args_list[-1]
        self.assertEqual(scan.args[0], "http://plex:32400/library/sections/2/refresh")
        self.assertEqual(scan.kwargs["params"]["path"], "/data/TV/Show/Season 01")

    def test_jellyfin_is_told_which_files_changed(self):
        session = MagicMock()
        session.headers = {}
        session.post.return_value = SimpleNamespace(raise_for_status=lambda: None)
        config = {"kind": "jellyfin", "url": "http://jf:8096", "token": "key", "local": "", "remote": ""}
        self.assertEqual(mediaserver.refresh(config, ["/m/a.mkv"], session), ("Asked Jellyfin to refresh 1 of 1 files.", True))
        self.assertEqual(session.post.call_args.kwargs["json"], {"Updates": [{"Path": "/m/a.mkv", "UpdateType": "Created"}]})
        self.assertIn('Token="key"', session.headers["Authorization"])

    def test_a_refused_token_is_said_plainly_and_never_shown(self):
        session = MagicMock()
        refused = requests.HTTPError(response=SimpleNamespace(status_code=401))
        session.get.return_value = SimpleNamespace(content=b"", raise_for_status=MagicMock(side_effect=refused))
        config = {"kind": "plex", "url": "http://plex:32400", "token": "secret", "local": "", "remote": ""}
        message, worked = mediaserver.refresh(config, ["/a.mkv"], session)
        self.assertFalse(worked)
        self.assertIn("refused the token", message)
        self.assertNotIn("secret", message)
        self.assertEqual(mediaserver.check({**config, "url": "plex"})[1], False)


class MetadataCacheTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        metadata_cache.configure(offline=False, folder=folder.name)
        self.addCleanup(metadata_cache.configure, offline=False)

    def answer(self, data):
        return SimpleNamespace(json=lambda: data, raise_for_status=lambda: None)

    def test_answers_are_saved_without_the_key_and_serve_when_offline(self):
        session = MagicMock()
        session.get.return_value = self.answer({"results": [1]})
        url = "https://api.themoviedb.org/3/search/movie"
        self.assertEqual(metadata_cache.get_json(session, url, {"api_key": "a", "query": "Dune"}), {"results": [1]})
        metadata_cache.configure(offline=True)
        session.get.reset_mock()
        # Another key finds the same answer, and nothing goes online.
        self.assertEqual(metadata_cache.get_json(session, url, {"api_key": "b", "query": "Dune"}), {"results": [1]})
        session.get.assert_not_called()
        with self.assertRaises(metadata_cache.NotCached):
            metadata_cache.get_json(session, url, {"query": "Arrival"})
        self.assertEqual(metadata_cache.size()[0], 1)
        self.assertEqual(metadata_cache.clear(), 1)

    def test_a_saved_answer_serves_when_the_source_cant_be_reached(self):
        session = MagicMock()
        session.get.return_value = self.answer({"id": 7})
        metadata_cache.get_json(session, "https://api.tvmaze.com/shows/7", {})
        session.get.side_effect = requests.ConnectionError("down")
        self.assertEqual(metadata_cache.get_json(session, "https://api.tvmaze.com/shows/7", {}), {"id": 7})
        with self.assertRaises(requests.ConnectionError):
            metadata_cache.get_json(session, "https://api.tvmaze.com/shows/8", {})


class LibraryCheckTests(unittest.TestCase):
    def test_what_doesnt_add_up_is_found_from_names_and_folders(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            names = ["TV/Harbor Lights/Season 01/Harbor Lights - S01E01.mkv", "TV/Harbor Lights/Season 01/Harbor Lights - S01E02.mkv",
                     "TV/Harbor Lights/Season 01/Harbor Lights - S01E02 copy.mkv", "TV/Harbor Lights/Season 01/Harbor Lights - S01E05.mkv",
                     "TV/Harbor Lights/Season 01/Harbor Lights - S02E01.mkv", "TV/Harbor Lights/Season 01/Pilot.mkv",
                     "Movies/Dune (2021)/Dune (2021).mkv", "Movies/Dune (2021)/Dune (1984).mkv", "Movies/Dune (2021)/Dune trailer.mkv",
                     "Movies/Arrival (2016)/Arrival (2016).mkv"]
            for name in names:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(b"")
            library.forget()
            rows = library_check.check(root)
            found = {(path.name, kind) for path, kind, _ in rows}
            self.assertEqual(len([kind for _, kind in found if kind == "duplicate"]), 1)
            self.assertIn(("Harbor Lights - S02E01.mkv", "season"), found)
            self.assertIn(("Pilot.mkv", "unnumbered"), found)
            self.assertIn(("Harbor Lights", "gap"), found)
            self.assertIn(("Dune (1984).mkv", "copies"), found)
            self.assertIn(("Dune (1984).mkv", "year"), found)
            self.assertFalse(any(name.startswith("Arrival") or "trailer" in name for name, _ in found))
            gap = next(details for path, kind, details in rows if kind == "gap")
            self.assertEqual(gap, "Season 1 has no episodes 3, 4.")

    def test_double_episodes_count_both(self):
        self.assertEqual(library_check.episode_numbers("Show - S01E02-E03"), (1, [2, 3]))
        self.assertEqual(library_check.episode_numbers("Show 1x04"), (1, [4]))
        self.assertIsNone(library_check.episode_numbers("Show 1080p"))


class QueueRuleTests(unittest.TestCase):
    def item(self, name, **media):
        return Item(path=Path("/in") / name, filename=name, kind="tv" if "S0" in name else "movie",
                    media={"codec": "HEVC", "resolution": "2160p", "quality": "4K", "audio": "DTS-HD MA", "hdr": "", "languages": "ENG+FRA",
                           "minutes": 121.0, **media})

    def test_rules_and_words_must_all_fit(self):
        movie = self.item("Dune.2021.mkv")
        self.assertTrue(queue_rules.fits(movie, queue_rules.parse("codec:h265 res:4k length:>90 lang:fra dune")))
        self.assertFalse(queue_rules.fits(movie, queue_rules.parse("codec:h264")))
        self.assertFalse(queue_rules.fits(movie, queue_rules.parse("length:20-60")))
        self.assertTrue(queue_rules.fits(movie, queue_rules.parse("audio:dtshd hdr:no ext:mkv kind:movie")))
        self.assertTrue(queue_rules.fits(movie, queue_rules.parse("size:>1g"), size=4 * 1024 ** 3))
        self.assertFalse(queue_rules.fits(movie, queue_rules.parse("size:>1g"), size=10))

    def test_a_pattern_between_slashes_and_mistakes_are_said(self):
        episode = self.item("Show.S02E03.mkv")
        self.assertTrue(queue_rules.fits(episode, queue_rules.parse("/S0[12]E0\\d/")))
        self.assertEqual(queue_rules.parse("/[/").error[:10], "The patter")
        self.assertIn("needs a number", queue_rules.parse("length:long").error)
        self.assertTrue(queue_rules.parse("codec:hevc").needs_media)
        self.assertFalse(queue_rules.parse("dune kind:tv").needs_media)


class SameShowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_show_chosen_for_one_episode_can_go_to_the_others(self):
        from mediaflo.dialogs import MatchReviewDialog
        from mediaflo.providers import TMDB

        folder = Path("/in/Harbor Lights")
        items = [Item(path=folder / f"S01E0{number}.mkv", kind="tv", query="harbor lights", season=1, episode=number) for number in (1, 2, 3)]
        right = Candidate({"id": 9, "name": "Harbor Lights (2019)"}, "close")
        wrong = Candidate({"id": 4, "name": "Harbor Lights"}, "exact")
        with patch.object(TMDB, "thumbnail", return_value=b""):
            dialog = MatchReviewDialog([(items[0], [wrong, right]), (items[1], [wrong]), (items[2], [])], {"tmdb": "key"})
        self.addCleanup(dialog.deleteLater)
        dialog.select_file(0)
        dialog.choose(2)
        self.assertEqual(dialog.state["sameShowCount"], 2)
        dialog.use_for_same_show()
        self.assertEqual([choice.result["id"] for choice in dialog.choices], [9, 9, 9])
        self.assertEqual(dialog.state["sameShowCount"], 0)


if __name__ == "__main__":
    unittest.main()

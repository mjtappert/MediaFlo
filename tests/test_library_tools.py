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


class CompanionFoldTests(unittest.TestCase):
    def test_a_subtitle_in_a_subs_folder_goes_with_its_video_before_matching_whatever_the_case(self):
        from mediaflo.core import companion_folds
        video = Item(path=Path("/in/Dune (2021).mkv"))
        english = Item(path=Path("/in/Subs/DUNE (2021).EN.srt"))
        forced = Item(path=Path("/in/Subs/dune (2021).fr.FORCED.srt"))
        other = Item(path=Path("/in/Subs/Arrival (2016).en.srt"))
        folds = companion_folds([video, english, forced, other])
        self.assertEqual([(file.path.name, chosen.path.name) for file, chosen in folds],
                         [("DUNE (2021).EN.srt", "Dune (2021).mkv"), ("dune (2021).fr.FORCED.srt", "Dune (2021).mkv")])

    def test_two_videos_with_the_name_leave_the_subtitle_on_its_own(self):
        from mediaflo.core import companion_folds
        files = [Item(path=Path("/in/Dune (2021).mkv")), Item(path=Path("/in/Dune (2021).mp4")), Item(path=Path("/in/Subs/Dune (2021).en.srt"))]
        self.assertEqual(companion_folds(files), [])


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
        session.request.return_value = SimpleNamespace(content=sections, raise_for_status=lambda: None)
        config = {"kind": "plex", "url": "http://plex:32400", "token": "secret", "local": "/srv/media", "remote": "/data"}
        message = mediaserver.refresh(config, ["/srv/media/TV/Show/Season 01/S01E01.mkv", "/srv/media/Other/x.mkv"], session)
        self.assertEqual(message, ("Asked Plex to refresh 1 of 2 files.", True))
        scan = session.request.call_args_list[-1]
        self.assertEqual(scan.args[:2], ("GET", "http://plex:32400/library/sections/2/refresh"))
        self.assertEqual(scan.kwargs["params"]["path"], "/data/TV/Show/Season 01")

    def test_plex_refreshes_and_analyzes_the_items_once_its_scan_ends(self):
        sections = [b'<MediaContainer><Directory key="2" type="show" refreshing="1"><Location path="/data/TV"/></Directory></MediaContainer>',
                    b'<MediaContainer><Directory key="2" type="show" refreshing="0"><Location path="/data/TV"/></Directory></MediaContainer>']
        episodes = (b'<MediaContainer><Video ratingKey="55" parentRatingKey="54" grandparentRatingKey="50"><Media>'
                    b'<Part file="/data/TV/Show/Season 01/S01E01.mkv"/></Media></Video>'
                    b'<Video ratingKey="56" parentRatingKey="54" grandparentRatingKey="50"><Media><Part file="/data/TV/Show/Season 01/S01E02.mkv"/>'
                    b'</Media></Video></MediaContainer>')
        calls, polls = [], iter([sections[0], sections[0], sections[1], sections[1]])

        def answer(method, url, params=None, **_):
            calls.append((method, url.replace("http://plex:32400", ""), dict(params or {})))
            if url.endswith("/library/sections"):
                content = next(polls, sections[1])
            elif url.endswith("/all"):
                content = episodes if params.get("type") == "4" else b"<MediaContainer/>"
            else:
                content = b"<MediaContainer/>"
            return SimpleNamespace(content=content, raise_for_status=lambda: None)

        session = MagicMock()
        session.request.side_effect = answer
        config = {"kind": "plex", "url": "http://plex:32400", "token": "t", "local": "/srv/media", "remote": "/data",
                  "metadata": True, "analyze": True}
        message = mediaserver.refresh(config, ["/srv/media/TV/Show/Season 01/S01E01.mkv"], session, wait=5, poll=0)
        self.assertEqual(message, ("Asked Plex to scan, refresh, and analyze 1 of 1 files.", True))
        puts = [(method, url) for method, url, _ in calls if method == "PUT"]
        # The episode, its season, and its show are refreshed, each once, and the episode's file analyzed.
        self.assertEqual(puts, [("PUT", "/library/metadata/55/refresh"), ("PUT", "/library/metadata/54/refresh"),
                                ("PUT", "/library/metadata/50/refresh"), ("PUT", "/library/metadata/55/analyze")])
        self.assertLess(calls.index(next(call for call in calls if call[0] == "PUT")),
                        len(calls), "refreshing waits for the scan")
        self.assertGreaterEqual(sum(1 for _, url, _ in calls if url == "/library/sections"), 3)

    def test_jellyfin_refreshes_the_items_and_their_shows(self):
        session = MagicMock()
        session.headers = {}
        session.post.return_value = SimpleNamespace(raise_for_status=lambda: None)
        session.get.return_value = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"Items": [
            {"Id": "e1", "SeriesId": "s1", "Path": "/m/TV/Show/S01E01.mkv"}, {"Id": "m9", "Path": "/m/Other.mkv"}]})
        config = {"kind": "jellyfin", "url": "http://jf:8096", "token": "k", "local": "", "remote": "", "metadata": True, "analyze": True}
        message = mediaserver.refresh(config, ["/m/TV/Show/S01E01.mkv"], session, wait=5, poll=0)
        self.assertEqual(message, ("Asked Jellyfin to scan and refresh 1 of 1 files.", True))
        refreshed = [call.args[0] for call in session.post.call_args_list if "/Refresh" in call.args[0]]
        self.assertEqual(refreshed, ["http://jf:8096/Items/e1/Refresh", "http://jf:8096/Items/s1/Refresh"])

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
        session.request.return_value = SimpleNamespace(content=b"", raise_for_status=MagicMock(side_effect=refused))
        config = {"kind": "plex", "url": "http://plex:32400", "token": "secret", "local": "", "remote": ""}
        message, worked = mediaserver.refresh(config, ["/a.mkv"], session)
        self.assertFalse(worked)
        self.assertIn("refused the token", message)
        self.assertNotIn("secret", message)
        self.assertEqual(mediaserver.check({**config, "url": "plex"})[1], False)


class ServerLibraryTests(unittest.TestCase):
    def test_plex_libraries_come_back_with_this_computers_paths(self):
        session = MagicMock()
        sections = (b'<MediaContainer><Directory key="2" type="show" title="TV Shows"><Location path="/data/TV"/></Directory>'
                    b'<Directory key="1" type="movie" title="Films"><Location path="/data/Movies"/><Location path="/other/Films"/></Directory>'
                    b'</MediaContainer>')
        session.request.return_value = SimpleNamespace(content=sections, raise_for_status=lambda: None)
        config = {"kind": "plex", "url": "http://plex:32400", "token": "t", "local": "/srv/media", "remote": "/data"}
        found, error = mediaserver.libraries(config, session)
        self.assertEqual(error, "")
        self.assertEqual(found["libraries"], [{"name": "TV Shows", "kind": "shows", "paths": [str(Path("/srv/media/TV"))]},
                                              {"name": "Films", "kind": "movies", "paths": [str(Path("/srv/media/Movies")), "/other/Films"]}])

    def test_jellyfin_libraries_and_no_server(self):
        session = MagicMock()
        session.headers = {}
        session.get.return_value = SimpleNamespace(json=lambda: [{"Name": "Kids", "CollectionType": "movies", "Locations": ["/m/kids"]},
                                                                 {"Name": "Music", "CollectionType": "music", "Locations": ["/m/music"]}],
                                                   raise_for_status=lambda: None)
        config = {"kind": "jellyfin", "url": "http://jf:8096", "token": "k", "local": "", "remote": ""}
        found, _ = mediaserver.libraries(config, session)
        self.assertEqual([(library["name"], library["kind"]) for library in found["libraries"]], [("Kids", "movies"), ("Music", "other")])
        self.assertEqual(mediaserver.libraries({**config, "kind": ""})[0]["libraries"], [])

    def test_the_worker_host_says_where_the_library_is(self):
        from mediaflo.plugin_upload import UploadHost
        from mediaflo.plugins import Plugin
        host = UploadHost(Plugin("Stacks", Path("/p/Stacks.qml"), "stacks"))
        with patch("mediaflo.mediaserver.libraries", return_value=({"kind": "", "name": "", "libraries": []}, "")):
            found = host.libraries()
        self.assertEqual(set(found), {"saveLocation", "collections", "server"})
        self.assertEqual(found["server"]["error"], "")


class EmbyTests(unittest.TestCase):
    def session(self):
        session = MagicMock()
        session.headers = {}
        session.post.return_value = SimpleNamespace(raise_for_status=lambda: None)
        return session

    def config(self, url="http://emby:8096", **more):
        return {"kind": "emby", "url": url, "token": "key", "local": "", "remote": "", **more}

    def test_emby_is_told_which_files_changed_with_its_own_header(self):
        session = self.session()
        self.assertEqual(mediaserver.refresh(self.config(), ["/m/a.mkv"], session), ("Asked Emby to refresh 1 of 1 files.", True))
        self.assertEqual(session.post.call_args.args[0], "http://emby:8096/emby/Library/Media/Updated")
        self.assertEqual(session.post.call_args.kwargs["json"], {"Updates": [{"Path": "/m/a.mkv", "UpdateType": "Modified"}]})
        self.assertEqual(session.headers, {"X-Emby-Token": "key"})

    def test_the_emby_base_path_is_used_once_whether_or_not_the_address_has_it(self):
        for url in ("http://emby:8096", "http://emby:8096/", "http://emby:8096/emby", "http://emby:8096/emby/"):
            session = self.session()
            mediaserver.refresh(self.config(url), ["/m/a.mkv"], session)
            self.assertEqual(session.post.call_args.args[0], "http://emby:8096/emby/Library/Media/Updated", url)

    def test_emby_refreshes_the_items_and_their_shows(self):
        session = self.session()
        session.get.return_value = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"Items": [
            {"Id": "e1", "SeriesId": "s1", "Path": "/m/TV/Show/S01E01.mkv"}, {"Id": "m9", "Path": "/m/Other.mkv"}]})
        message = mediaserver.refresh(self.config(metadata=True), ["/m/TV/Show/S01E01.mkv"], session, wait=5, poll=0)
        self.assertEqual(message, ("Asked Emby to scan and refresh 1 of 1 files.", True))
        self.assertEqual(session.get.call_args.args[0], "http://emby:8096/emby/Items")
        refreshed = [call for call in session.post.call_args_list if "/Refresh" in call.args[0]]
        self.assertEqual([call.args[0] for call in refreshed],
                         ["http://emby:8096/emby/Items/e1/Refresh", "http://emby:8096/emby/Items/s1/Refresh"])
        self.assertEqual(refreshed[0].kwargs["params"]["MetadataRefreshMode"], "FullRefresh")
        self.assertEqual(refreshed[0].kwargs["params"]["ReplaceAllMetadata"], "false")

    def test_emby_files_not_in_its_library_yet_are_said_so(self):
        session = self.session()
        session.get.return_value = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"Items": []})
        message, worked = mediaserver.refresh(self.config(metadata=True), ["/m/a.mkv"], session, wait=0, poll=0)
        self.assertFalse(worked)
        self.assertIn("Emby scanned 1 files", message)

    def test_emby_libraries_and_check(self):
        session = self.session()
        session.get.return_value = SimpleNamespace(json=lambda: [{"Name": "TV", "CollectionType": "tvshows", "Locations": ["/data/TV"]},
                                                                 {"Name": "Music", "CollectionType": "music", "Locations": []}],
                                                   raise_for_status=lambda: None)
        found, error = mediaserver.libraries(self.config(local="/srv", remote="/data"), session)
        self.assertEqual((error, found["name"]), ("", "Emby"))
        self.assertEqual([(library["name"], library["kind"]) for library in found["libraries"]], [("TV", "shows"), ("Music", "other")])
        self.assertEqual(session.get.call_args.args[0], "http://emby:8096/emby/Library/VirtualFolders")
        session.get.return_value = SimpleNamespace(json=lambda: {"ServerName": "Den", "Version": "4.8.0"}, raise_for_status=lambda: None)
        self.assertEqual(mediaserver.check(self.config(), session), ("Den answered: Emby 4.8.0.", True))
        self.assertEqual(session.get.call_args.args[0], "http://emby:8096/emby/System/Info")

    def test_emby_errors_are_explained_without_the_token(self):
        session = self.session()
        refused = requests.HTTPError(response=SimpleNamespace(status_code=401))
        session.get.return_value = SimpleNamespace(raise_for_status=MagicMock(side_effect=refused))
        message, worked = mediaserver.check(self.config(), session)
        self.assertFalse(worked)
        self.assertEqual(message, "Emby refused the token. Check it in Settings → Saving files.")
        session.get.side_effect = requests.ConnectionError()
        self.assertEqual(mediaserver.check(self.config(), session), ("Emby didn't answer at that address.", False))
        self.assertEqual(mediaserver.explain(requests.Timeout(), "emby"), "Emby didn't answer at that address.")

    def test_jellyfin_still_uses_its_own_header_and_address(self):
        session = self.session()
        mediaserver.refresh({**self.config(), "kind": "jellyfin"}, ["/m/a.mkv"], session)
        self.assertEqual(session.post.call_args.args[0], "http://emby:8096/Library/Media/Updated")
        self.assertEqual(session.post.call_args.kwargs["json"]["Updates"][0]["UpdateType"], "Created")
        self.assertNotIn("X-Emby-Token", session.headers)


class SizeUnitsTests(unittest.TestCase):
    def test_plugins_show_sizes_in_mediaflos_units(self):
        QApplication.instance() or QApplication([])
        from mediaflo.quick import Theme
        theme = Theme.shared()
        self.addCleanup(theme.set_size_units, theme.sizeUnits)
        theme.set_size_units("binary")
        self.assertEqual(theme.sizeText(4_690_000_000), "4.37 GiB")
        changed = []
        theme.sizeUnitsChanged.connect(lambda: changed.append(theme.sizeUnits))
        theme.set_size_units("decimal")
        self.assertEqual((changed, theme.sizeText(4_690_000_000)), (["decimal"], "4.69 GB"))
        self.assertEqual(theme.sizeText("junk"), "")
        self.assertEqual((theme.sizeText(16), theme.sizeText(0)), ("1 KB", "0 KB"))


class PluginTranslationTests(unittest.TestCase):
    def setUp(self):
        import json
        from mediaflo import i18n, plugin_i18n
        from mediaflo.plugins import load_plugin
        QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "Demo.qml").write_text('import QtQuick\nItem { property string one: qsTr("Scan library"); '
                                       'property string many: qsTr("%n files", "", 3); property string single: qsTr("%n files", "", 1); '
                                       'property string missing: qsTr("Not here") }')
        (root / "plugin.json").write_text(json.dumps({"api": 1, "id": "demo", "name": "Demo", "version": "0.1.0", "entry": "Demo.qml",
                                                      "menu": [{"id": "scan", "text": "Scan library"}]}))
        (root / "locale").mkdir()
        (root / "locale" / "fr.po").write_text('msgid ""\nmsgstr ""\n\nmsgid "Scan library"\nmsgstr "Analyser la bibliothèque"\n\n'
                                               '#, qt-format\nmsgid "%n files"\nmsgid_plural "%n files"\nmsgstr[0] "%n fichier"\n'
                                               'msgstr[1] "%n fichiers"\n\nmsgid "Untranslated"\nmsgstr ""\n', encoding="utf-8")
        self.root, self.plugin_i18n = root, plugin_i18n
        previous = i18n.current_language()
        self.addCleanup(i18n.configure, previous)
        self.addCleanup(plugin_i18n.forget)
        i18n.configure("fr")
        plugin_i18n.forget()
        self.plugin = load_plugin(root)

    def test_a_plugins_qml_shows_in_mediaflos_language(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlComponent, QQmlEngine
        self.plugin_i18n.install(self.plugin)
        engine = QQmlEngine()
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(self.root / "Demo.qml")))
        item = component.create()
        self.assertEqual([item.property(name) for name in ("one", "many", "single", "missing")],
                         ["Analyser la bibliothèque", "3 fichiers", "1 fichier", "Not here"])

    def test_the_worker_and_its_menu_are_translated_too(self):
        from mediaflo.plugin_upload import UploadHost
        host = UploadHost(self.plugin)
        self.assertEqual(host.tr("Scan library"), "Analyser la bibliothèque")
        self.assertEqual((host.tr("%n files", 0), host.tr("%n files", 4)), ("0 fichier", "4 fichiers"))
        self.assertEqual(host.tr("Untranslated"), "Untranslated")

    def test_english_needs_no_catalog(self):
        from mediaflo import i18n
        i18n.configure("en")
        self.plugin_i18n.forget()
        self.assertEqual(self.plugin_i18n.translate(self.plugin, "%n files", 2), "2 files")
        self.assertIsNone(self.plugin_i18n.install(self.plugin))


class WindowFieldTests(unittest.TestCase):
    def test_a_plugin_can_ask_to_open_large(self):
        import json
        from mediaflo.plugins import load_plugin
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "P.qml").write_text("import QtQuick\nItem {}")
            manifest = {"api": 1, "id": "big", "name": "Big", "version": "0.1.0", "entry": "P.qml", "window": "large"}
            (root / "plugin.json").write_text(json.dumps(manifest))
            self.assertEqual(load_plugin(root).window, "large")
            (root / "plugin.json").write_text(json.dumps({**manifest, "window": "huge"}))
            with self.assertRaises(ValueError):
                load_plugin(root)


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


class FoldCompanionsDefaultTests(unittest.TestCase):
    def test_on_until_turned_off(self):
        from PySide6.QtCore import QSettings
        import tempfile, os
        from mediaflo import appsettings
        path = os.path.join(tempfile.mkdtemp(), "s.ini")
        settings = QSettings(path, QSettings.Format.IniFormat)
        self.assertTrue(appsettings.fold_companions(settings))
        settings.setValue("queue/fold_companions", False)
        self.assertFalse(appsettings.fold_companions(settings))

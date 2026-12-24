from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import json
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QSettings

from mediaflo import appsettings, plugin_metadata
from mediaflo.core import SOURCE_NAMES, guess
from mediaflo.matching import fetch_first, gather_candidates, make_clients
from mediaflo.plugins import load_plugin
from mediaflo.providers import make_client
from mediaflo.source_logos import logo_files, title_url

ADAPTER = '''
NAME = "AniBase"
KINDS = ("tv",)
SITE = "https://anibase.example"
ATTRIBUTION = "Data from AniBase."
LOGO = "provider.svg"


def title_url(kind, identifier):
    return f"https://anibase.example/anime/{identifier}"


class Client:
    def __init__(self, host):
        self.host = host

    def search(self, kind, query):
        return [{"id": 7, "name": "Cowboy Bebop", "first_air_date": "1998-04-03"}, {"id": 8, "name": "Other"}]

    def details(self, item, result):
        return {"series": result["name"], "title": "Asteroid Blues", "season": 1, "episode": 1, "year": 1998}, None

    def art_options(self, media, identifier, key):
        return [{"file_path": "https://anibase.example/bg.jpg", "width": 1920, "height": 1080}]


def client(host):
    return Client(host)
'''


def plugin_bridge(plugin, settings, states):
    """A stand-in for a plugin window's `transcoder`, enough for its metadata calls."""
    from types import SimpleNamespace
    from mediaflo.transcode import TranscoderDialog

    bridge = SimpleNamespace(plugin=plugin, settings=settings, set_state=lambda **state: states.append(state))
    for name in ("preferSource", "prefer", "cannot_supply"):
        setattr(bridge, name, getattr(TranscoderDialog, name).__get__(bridge))
    return bridge


class MetadataPluginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(plugin_metadata.sync, QSettings(str(Path(self.temp.name) / "empty.ini"), QSettings.Format.IniFormat), [])
        self.settings = QSettings(str(Path(self.temp.name) / "settings.ini"), QSettings.Format.IniFormat)

    def plugin(self, identifier="anibase", adapter=ADAPTER):
        folder = Path(self.temp.name) / identifier
        folder.mkdir()
        (folder / "plugin.json").write_text(json.dumps({"api": 1, "id": identifier, "name": "AniBase plugin", "entry": "Main.qml",
                                                        "metadata": "metadata.py"}), encoding="utf-8")
        (folder / "Main.qml").write_text("import QtQuick\nItem {}\n", encoding="utf-8")
        (folder / "metadata.py").write_text(adapter, encoding="utf-8")
        (folder / "provider.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg' width='40' height='10'/>", encoding="utf-8")
        return load_plugin(folder)

    def test_a_plugin_source_is_searched_and_fetched_beside_the_built_in_ones(self):
        plugin = self.plugin()
        self.assertEqual(plugin_metadata.sync(self.settings, [plugin]), {})
        self.assertEqual(SOURCE_NAMES["anibase"], "AniBase")
        self.assertEqual(logo_files("anibase")[0].name, "provider.svg")
        self.assertEqual(title_url("anibase", "tv", 7), "https://anibase.example/anime/7")
        clients = make_clients({"anibase": ""})
        item = guess(Path("/tmp/none/Cowboy Bebop/Season 01/Cowboy Bebop - S01E01.mkv"))
        _, candidates, error = gather_candidates(clients, item)
        self.assertEqual((error, candidates[0].source, candidates[0].result["id"]), ("", "anibase", 7))
        candidate, result = fetch_first(clients, item, candidates)
        self.assertEqual((result[0]["title"], result[0]["season"], result[4]), ("Asteroid Blues", "1", 7))
        options = clients["anibase"].art_options("tv", 7, "background")
        self.assertEqual(options[0]["source"], "anibase")

    def test_kinds_limit_what_a_source_covers(self):
        plugin_metadata.sync(self.settings, [self.plugin()])
        with self.assertRaisesRegex(ValueError, "TV shows only"):
            make_client("anibase").search("movie", "Akira")

    def test_a_withdrawn_or_unknown_source_is_never_searched_as_tmdb(self):
        plugin_metadata.sync(self.settings, [self.plugin()])
        self.settings.setValue("metadata/source", "anibase")
        self.assertEqual(appsettings.metadata_source(self.settings), "anibase")
        plugin_metadata.sync(self.settings, [])
        self.assertEqual(appsettings.metadata_source(self.settings), "tmdb")
        self.assertEqual(SOURCE_NAMES["anibase"], "anibase")
        with self.assertRaisesRegex(ValueError, "not available"):
            make_client("anibase")
        _, candidates, error = gather_candidates(make_clients({"anibase": ""}), guess(Path("/tmp/none/Show - S01E01.mkv")))
        self.assertEqual(candidates, [])
        self.assertIn("not available", error)

    def test_an_adapter_must_credit_its_provider(self):
        plugin = self.plugin(adapter=ADAPTER.replace('ATTRIBUTION = "Data from AniBase."', ""))
        errors = plugin_metadata.sync(self.settings, [plugin])
        self.assertIn("ATTRIBUTION", errors["anibase"])
        self.assertIsNone(plugin_metadata.source("anibase"))

    def test_a_logo_outside_the_plugin_is_refused(self):
        errors = plugin_metadata.sync(self.settings, [self.plugin(adapter=ADAPTER.replace('"provider.svg"', '"../x.svg"'))])
        self.assertIn("LOGO", errors["anibase"])

    def test_a_plugin_cannot_supply_metadata_under_a_built_in_id(self):
        with self.assertRaisesRegex(ValueError, "built-in source"):
            self.plugin("tvmaze")

    def test_settings_match_all_and_about_offer_the_plugin_source_with_its_provider_logo(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QApplication
        from mediaflo.dialogs import SettingsDialog, source_credit_lines
        from mediaflo.menus import Menu
        from mediaflo.ui_review import ReviewTabs

        QApplication.instance() or QApplication([])
        self.plugin()
        self.settings.setValue("plugins/enabled", True)
        self.settings.setValue("plugins/folder", self.temp.name)
        dialog = SettingsDialog(self.settings, "system", appsettings.subtitle_options(self.settings))
        self.addCleanup(dialog.deleteLater)
        choices = {dialog.metadata_source.itemData(index): dialog.metadata_source.itemText(index) for index in range(dialog.metadata_source.count())}
        self.assertEqual(choices["anibase"], "AniBase (plugin, TV only)")
        chosen = []
        menu = Menu()
        ReviewTabs.fill_match_all_menu(SimpleNamespace(settings=self.settings, match_all=chosen.append), menu)
        action = next(action for action in menu.actions() if action.text() == "AniBase")
        self.assertTrue(all(url.endswith("provider.svg") for url in action.property("menuLogo")))
        action.trigger()
        self.assertEqual(chosen, ["anibase"])
        credit = dict(source_credit_lines())["anibase"]
        self.assertIn("Data from AniBase.", credit)
        self.assertIn("https://anibase.example", credit)
        dialog.open_plugin_settings(plugin_metadata.source("anibase").plugin)
        self.assertEqual((dialog.result(), dialog.open_plugin_after.identifier), (dialog.DialogCode.Accepted, "anibase"))

    def test_a_plugin_can_make_its_source_the_preferred_one_and_hand_it_back(self):
        from types import SimpleNamespace
        from mediaflo.transcode import TranscoderDialog

        plugin = self.plugin()
        self.settings.setValue("plugins/enabled", True)
        self.settings.setValue("plugins/folder", self.temp.name)
        states = []
        bridge = plugin_bridge(plugin, self.settings, states)
        self.assertTrue(TranscoderDialog.setPreferredSource(bridge, True))
        self.assertEqual(appsettings.metadata_source(self.settings), "anibase")
        self.assertTrue(TranscoderDialog.setPreferredSource(bridge, False))
        self.assertEqual(appsettings.metadata_source(self.settings), "tmdb")
        self.assertEqual([state["preferredSource"] for state in states], [True, False])
        self.assertEqual(states[0]["metadataSources"], [{"id": "anibase", "key": "", "name": "AniBase"}])

    def test_the_plugin_window_can_ask_its_adapter_quick_questions(self):
        from mediaflo.transcode import TranscoderDialog

        plugin = self.plugin(adapter=ADAPTER + '''

def query(name, options, host):
    if name == "fail":
        raise RuntimeError("no")
    return f"{name}:{options['n']}:{host.identifier}"
''')
        plugin_metadata.sync(self.settings, [plugin])
        states = []
        bridge = plugin_bridge(plugin, self.settings, states)
        bridge.state = {"pluginSettings": {}}
        ask = TranscoderDialog.queryMetadata
        self.assertEqual(ask(bridge, "size", {"n": 2}), "size:2:anibase")
        self.assertEqual(ask(bridge, "fail", {}), "")
        self.assertIn("no", states[-1]["status"])
        self.assertEqual(ask(plugin_bridge(self.plugin("plain"), self.settings, []), "size", {"n": 1}), "")

    def test_wait_spaces_requests_from_one_plugin(self):
        plugin_metadata.sync(self.settings, [self.plugin()])
        host = plugin_metadata.MetadataHost(plugin_metadata.source("anibase"))
        host.wait(0)
        start = time.monotonic()
        host.wait(0.2)
        self.assertGreaterEqual(time.monotonic() - start, 0.15)



class DisabledSourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = QSettings(str(Path(temp.name) / "settings.ini"), QSettings.Format.IniFormat)
        plugin_metadata.sync(self.settings, [])

    def test_a_turned_off_source_is_never_searched_preferred_or_used_for_stills(self):
        self.settings.setValue("metadata/source", "tvmaze")
        self.settings.setValue(appsettings.DISABLED_SOURCES, "tvmaze,tmdb")
        self.assertEqual(appsettings.metadata_source(self.settings), "tvdb")
        self.assertNotIn("tvmaze", appsettings.source_keys(self.settings))
        self.assertIsNone(appsettings.tvmaze_stills(self.settings, ("en", "en", "US")))

    def test_settings_and_match_all_leave_out_turned_off_sources(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication
        from mediaflo.dialogs import SettingsDialog
        from mediaflo.menus import Menu
        from mediaflo.ui_review import ReviewTabs

        QApplication.instance() or QApplication([])
        self.settings.setValue(appsettings.DISABLED_SOURCES, "tvdb")
        menu = Menu()
        ReviewTabs.fill_match_all_menu(SimpleNamespace(settings=self.settings, match_all=print), menu)
        self.assertNotIn("TheTVDB", [action.text() for action in menu.actions()])
        dialog = SettingsDialog(self.settings, "system", appsettings.subtitle_options(self.settings))
        self.addCleanup(dialog.deleteLater)
        listed = lambda: [dialog.metadata_source.itemData(index) for index in range(dialog.metadata_source.count())]
        self.assertEqual(listed(), ["tmdb", "tvmaze"])
        dialog.source_switches["tmdb"].setChecked(False)
        self.assertEqual((listed(), dialog.metadata_source.currentData()), (["tvmaze"], "tvmaze"))
        dialog.source_switches["tvmaze"].setChecked(False)
        with patch("mediaflo.dialogs.QMessageBox.warning") as warning:
            dialog.accept()
        warning.assert_called_once()
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(dialog.disabled_built_in(), ["tmdb", "tvdb", "tvmaze"])


if __name__ == "__main__":
    unittest.main()


FIELD_ADAPTER = ADAPTER.replace('LOGO = "provider.svg"', '''LOGO = "provider.svg"
UNIQUE_ID = "anibase"
FIELDS = {"anibase_id": {"label": "AniBase ID", "nfo": "anibaseid"}, "score": "AniBase score"}''').replace(
    '"episode": 1, "year": 1998}', '"episode": 1, "year": 1998, "anibase_id": 7, "score": "8.7", "plugin:other:x": "no"}')


class CustomFieldTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(plugin_metadata.sync, QSettings(str(Path(self.temp.name) / "empty.ini"), QSettings.Format.IniFormat), [])
        self.settings = QSettings(str(Path(self.temp.name) / "settings.ini"), QSettings.Format.IniFormat)

    plugin = MetadataPluginTests.plugin

    def test_declared_fields_are_kept_under_the_plugin_and_written_to_the_nfo(self):
        from mediaflo.nfo import build_nfo

        self.assertEqual(plugin_metadata.sync(self.settings, [self.plugin(adapter=FIELD_ADAPTER)]), {})
        clients = make_clients({"anibase": ""})
        item = guess(Path("/tmp/none/Cowboy Bebop/Season 01/Cowboy Bebop - S01E01.mkv"))
        _, candidates, _ = gather_candidates(clients, item)
        _, result = fetch_first(clients, item, candidates)
        values = result[0]
        self.assertEqual((values["plugin:anibase:anibase_id"], values["plugin:anibase:score"]), ("7", "8.7"))
        self.assertNotIn("plugin:other:x", values)
        item.values, item.tmdb_id, item.match_source = values, 7, "anibase"
        nfo = build_nfo(item)
        self.assertIn("<anibaseid>7</anibaseid>", nfo)
        self.assertIn("<score>8.7</score>", nfo)
        self.assertIn('<uniqueid type="anibase" default="true">7</uniqueid>', nfo)
        item.locks = {"plugin:anibase:score"}
        self.assertNotIn("<score>", build_nfo(item))

    def test_mkv_tags_carry_the_declared_names(self):
        from mediaflo.mkv import merged_tags

        plugin_metadata.sync(self.settings, [self.plugin(adapter=FIELD_ADAPTER)])
        tags = merged_tags({"anibase_id": "1", "SCORE": "5"}, {"plugin:anibase:anibase_id": "7"}, set())
        self.assertEqual(tags, {"ANIBASE_ID": "7", "SCORE": "5"})
        self.assertEqual(merged_tags(tags, {}, set(), clear_missing=True), {})

    def test_unsafe_field_declarations_are_refused(self):
        for fields in ('{"Bad": "x"}', '{"title2": {"label": "T", "mkv": "TITLE"}}', '{"a": "A", "b": {"label": "B", "nfo": "a"}}',
                       '{"plot2": {"label": "P", "nfo": "plot"}}', '{"x": ""}', '{"rating": "Rating"}'):
            with self.subTest(fields=fields):
                adapter = ADAPTER.replace('LOGO = "provider.svg"', f'LOGO = "provider.svg"\nFIELDS = {fields}')
                identifier = f"bad{abs(hash(fields)) % 10**6}"
                errors = plugin_metadata.sync(self.settings, [self.plugin(identifier, adapter)])
                self.assertIn("invalid field", errors.get(identifier, ""))


MULTI_ADAPTER = '''
class First:
    NAME = "AniBase"
    KINDS = ("tv",)
    ATTRIBUTION = "Data from AniBase."
    LOGO = "provider.svg"
    FIELDS = {"base_id": "AniBase ID"}

    @staticmethod
    def title_url(kind, identifier):
        return f"https://anibase.example/{identifier}"

    @staticmethod
    def client(host):
        return Client(host, "Base")


class Client:
    def __init__(self, host, prefix):
        self.host, self.prefix = host, prefix

    def search(self, kind, query):
        return [{"id": 1, "name": f"{self.prefix} show"}]

    def details(self, item, result):
        if item.episode > 10:
            raise LookupError("No such episode")
        return {"series": result["name"], "title": self.host.identifier, "base_id": 1, "list_id": 2}, None


SOURCES = {
    "base": First,
    "list": {"NAME": "AniList-ish", "ATTRIBUTION": "Data from the list.", "FIELDS": {"list_id": "List ID"},
             "client": lambda host: Client(host, "List")},
}
'''


class MultipleSourceTests(unittest.TestCase):
    setUp = CustomFieldTests.setUp
    plugin = MetadataPluginTests.plugin

    def test_a_plugin_can_offer_several_sources_each_with_its_own_id_credit_and_fields(self):
        from mediaflo import custom_fields
        from mediaflo.core import EpisodeMissing

        self.assertEqual(plugin_metadata.sync(self.settings, [self.plugin(adapter=MULTI_ADAPTER)]), {})
        self.assertEqual([found.identifier for found in plugin_metadata.sources()], ["anibase.base", "anibase.list"])
        self.assertEqual((SOURCE_NAMES["anibase.base"], SOURCE_NAMES["anibase.list"]), ("AniBase", "AniList-ish"))
        self.assertEqual(plugin_metadata.source("anibase.list").kinds, ("movie", "tv"))
        self.assertEqual(title_url("anibase.base", "tv", 7), "https://anibase.example/7")
        self.assertEqual(title_url("anibase.list", "tv", 7), "")
        self.assertEqual(set(custom_fields.registered()), {"plugin:anibase.base:base_id", "plugin:anibase.list:list_id"})
        clients = make_clients({"anibase.base": "", "anibase.list": ""})
        item = guess(Path("/tmp/none/Show/Season 01/Show - S01E01.mkv"))
        _, candidates, _ = gather_candidates(clients, item)
        self.assertEqual({candidate.source for candidate in candidates}, {"anibase.base", "anibase.list"})
        values, _ = clients["anibase.list"].details(item, {"id": 1, "name": "List show"})
        self.assertEqual((values["title"], values["plugin:anibase.list:list_id"]), ("anibase.list", "2"))
        self.assertNotIn("plugin:anibase.list:base_id", values)
        hosts = [plugin_metadata.MetadataHost(found) for found in plugin_metadata.sources()]
        self.assertEqual({host.data_folder for host in hosts}, {hosts[0].data_folder})
        self.assertIs(hosts[0].memory, hosts[1].memory)
        item.episode = 11
        with self.assertRaises(EpisodeMissing):
            clients["anibase.base"].details(item, {"id": 1, "name": "Base show"})

    def test_the_plugin_window_chooses_which_of_its_sources_is_preferred(self):
        from mediaflo.transcode import TranscoderDialog

        plugin = self.plugin(adapter=MULTI_ADAPTER)
        self.settings.setValue("plugins/enabled", True)
        self.settings.setValue("plugins/folder", self.temp.name)
        states = []
        bridge = plugin_bridge(plugin, self.settings, states)
        self.assertTrue(TranscoderDialog.preferSource(bridge, "list"))
        self.assertEqual(appsettings.metadata_source(self.settings), "anibase.list")
        self.assertEqual((states[-1]["preferredSource"], states[-1]["preferredSourceKey"]), (True, "list"))
        self.assertEqual([source["key"] for source in states[-1]["metadataSources"]], ["base", "list"])
        self.assertTrue(TranscoderDialog.setPreferredSource(bridge, True))
        self.assertEqual(appsettings.metadata_source(self.settings), "anibase.list")
        self.assertFalse(TranscoderDialog.preferSource(bridge, "missing"))
        self.assertTrue(TranscoderDialog.preferSource(bridge, ""))
        self.assertEqual(appsettings.metadata_source(self.settings), "tmdb")

    def test_invalid_sources_are_refused(self):
        for index, declared in enumerate(("[]", "{}", '{"Bad": {"client": print}}', '{"x": {"NAME": "X"}}')):
            with self.subTest(declared=declared):
                identifier = f"bad{index}"
                errors = plugin_metadata.sync(self.settings, [self.plugin(identifier, f"SOURCES = {declared}\n")])
                self.assertIn(identifier, errors)


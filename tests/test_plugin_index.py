from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import appsettings, dialogs, plugin_index
from mediaflo.plugins import Plugin, load_plugin
from mediaflo.transcode import TranscoderDialog

ROOT = Path(__file__).resolve().parents[1]


class Owner:
    """What Settings asks of the main window about plugins."""

    def __init__(self, root, plugins=()):
        self.plugins = self.all_plugins = list(plugins)
        self.root = root
        self.installs = []

    def installed_plugins_root(self):
        return self.root

    def install_plugin_release(self, repository, done):
        self.installs.append(repository)


class PluginIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_bundled_copy_is_the_one_in_the_repository(self):
        self.assertEqual((ROOT / "plugins.json").read_bytes(), plugin_index.BUNDLED.read_bytes())

    def test_every_bundled_entry_is_complete_and_has_its_logo(self):
        raw = json.loads(plugin_index.BUNDLED.read_text(encoding="utf-8"))["plugins"]
        entries = plugin_index.load_bundled()
        self.assertEqual(len(entries), len(raw))
        for entry in entries:
            self.assertTrue(entry["description"] and entry["category"] and entry["mediaflo"] and entry["color"], entry)
            self.assertTrue(entry["logo"].startswith("mediaflo/assets/plugins/"))
            self.assertTrue((ROOT / entry["logo"]).is_file(), entry)
            self.assertIsNotNone(plugin_index.logo_file(entry))

    def test_entries_that_are_not_valid_are_left_out(self):
        good = {"id": "ok", "name": "Ok", "repository": "a/b", "summary": "Does it."}
        data = {"format": 1, "plugins": [good, {**good, "id": "ok"}, {**good, "id": "Bad Id"}, {**good, "id": "x", "repository": "nope"},
                                         {**good, "id": "y", "mediaflo": "soon"}, "text", {**good, "id": "z", "color": "red", "logo": "../../x.svg"}]}
        entries = plugin_index.parse(data)
        self.assertEqual([entry["id"] for entry in entries], ["ok", "z"])
        self.assertEqual(entries[1]["color"], "")
        self.assertIsNone(plugin_index.logo_file(entries[1]))
        for wrong in ([], {"format": 2, "plugins": []}, {"format": 1}):
            with self.assertRaises(ValueError):
                plugin_index.parse(wrong)

    def test_the_online_copy_is_read_with_a_timeout_and_checked(self):
        session = mock.Mock()
        session.get.return_value.content = plugin_index.BUNDLED.read_bytes()
        session.get.return_value.json.return_value = json.loads(plugin_index.BUNDLED.read_text(encoding="utf-8"))
        self.assertEqual(len(plugin_index.fetch_online(session)), len(plugin_index.load_bundled()))
        self.assertIn("timeout", session.get.call_args.kwargs)
        session.get.return_value.json.return_value = {"format": 1, "plugins": []}
        with self.assertRaises(ValueError):
            plugin_index.fetch_online(session)

    def test_a_newer_mediaflo_is_needed_only_when_this_one_is_older(self):
        entry = {"mediaflo": "1.19.5"}
        self.assertTrue(plugin_index.needs_newer(entry, "1.19.4"))
        self.assertFalse(plugin_index.needs_newer(entry, "1.19.5"))
        self.assertFalse(plugin_index.needs_newer({"mediaflo": ""}, "1.0"))

    def test_the_setup_shows_the_bundled_index(self):
        shown = dialogs.plugin_showcase()
        self.assertEqual([entry["id"] for entry in shown], [entry["id"] for entry in plugin_index.load_bundled()])
        for entry in shown:
            self.assertEqual(sorted(entry), ["color", "id", "logo", "name", "repository", "text"])
            self.assertTrue(entry["text"] and entry["logo"].startswith("file://"))

    def make_settings(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return QSettings(str(Path(directory.name) / "t.ini"), QSettings.Format.IniFormat)

    def rows(self, dialog):
        return {row["label"]: row for row in dialog.plugin_index_card.rows}

    def test_settings_lists_the_index_without_installed_plugins_and_marks_too_new_ones(self):
        settings = self.make_settings()
        owner = Owner(Path(settings.fileName()).parent, [Plugin("Stacks", Path("x.qml"), "stacks")])
        with mock.patch.object(plugin_index, "__version__", "1.14.5"), \
                mock.patch.object(dialogs, "__version__", "1.14.5"):
            dialog = dialogs.SettingsDialog(settings, "system", appsettings.subtitle_options(settings), owner)
            rows = self.rows(dialog)
        # An installed plugin is in Installed plugins instead.
        self.assertEqual(list(rows), [entry["name"] for entry in plugin_index.load_bundled() if entry["id"] != "stacks"])
        self.assertTrue(rows["Courier"]["controls"][0].isEnabled())
        self.assertEqual(rows["Courier"]["label_badge"], "")
        self.assertEqual(rows["Courier"]["label_detail"], "Uploads")
        self.assertTrue(rows["Courier"]["note"])

    def test_install_uses_the_github_flow_and_the_online_index_replaces_the_bundled_one(self):
        settings = self.make_settings()
        owner = Owner(Path(settings.fileName()).parent)
        dialog = dialogs.SettingsDialog(settings, "system", appsettings.subtitle_options(settings), owner)
        self.assertIsNone(dialog.index_fetcher)
        dialog.load_plugin_index()
        self.assertFalse(dialog.index_fetched)
        rows = self.rows(dialog)
        rows["Courier"]["controls"][0].click()
        self.assertEqual(owner.installs, ["mjtappert/Courier"])
        self.assertFalse(any(button.isEnabled() for button in dialog.plugin_index_buttons))
        fetched = []
        dialog.index_fetcher = lambda done: fetched.append(done)
        dialog.load_plugin_index()
        dialog.load_plugin_index()
        self.assertEqual(len(fetched), 1)
        extra = {"id": "more", "name": "More", "repository": "a/more", "summary": "More things.", "category": "Tools"}
        fetched[0](plugin_index.parse({"format": 1, "plugins": [extra]}))
        self.assertEqual(list(self.rows(dialog)), ["More"])
        fetched[0]([])
        self.assertEqual(list(self.rows(dialog)), ["More"])


    def test_installed_plugins_come_first_and_the_list_folds_once_any_is_installed(self):
        settings = self.make_settings()
        owner = Owner(Path(settings.fileName()).parent)
        dialog = dialogs.SettingsDialog(settings, "system", appsettings.subtitle_options(settings), owner)
        page = dialog.plugins_page
        self.assertEqual([card.title for card in page.cards], ["Installed plugins", "Available plugins", "Install a plugin", "Local plugins"])
        self.assertFalse(dialog.plugin_index_card.collapsed)
        # Check for updates and Install from a file are the page's quick actions, beside its title.
        self.assertEqual([action for action, _ in page.actions], [dialog.check_plugins_button, dialog.install_plugin_file_button])
        state = dialog.settings_bridge.state["pages"][dialog.tabs.indexOf(page)]
        self.assertEqual([action["label"] for action in state["actions"]], ["Check plugins now", "Install or update…"])
        # Folding is remembered.
        dialog.settings_bridge.setCollapsed(dialog.tabs.indexOf(page), 1, True)
        self.assertTrue(dialog.plugin_index_card.collapsed)
        self.assertTrue(settings.value("settings/collapsed/available_plugins", False, type=bool))
        installed = Owner(Path(settings.fileName()).parent, [Plugin("Stacks", Path("x.qml"), "stacks")])
        fresh = self.make_settings()
        dialog = dialogs.SettingsDialog(fresh, "system", appsettings.subtitle_options(fresh), installed)
        self.assertTrue(dialog.plugin_index_card.collapsed)
        state = dialog.settings_bridge.state["pages"][dialog.tabs.indexOf(dialog.plugins_page)]
        self.assertTrue(state["cards"][1]["collapsible"] and state["cards"][1]["collapsed"])

    def test_page_actions_reveal_their_card(self):
        settings = self.make_settings()
        owner = Owner(Path(settings.fileName()).parent)
        dialog = dialogs.SettingsDialog(settings, "system", appsettings.subtitle_options(settings), owner)
        page = dialog.remote_page
        revealed = []
        dialog.settings_bridge.revealRequested.connect(lambda *args: revealed.append(args))
        with mock.patch.object(dialog, "apply_remote_now"):
            dialog.remote_qr_button.click()
        self.assertEqual(revealed, [(dialog.tabs.indexOf(page), page.cards.index(dialog.remote_pairing))])
        self.assertEqual([action for action, _ in dialog.automation_page.actions], [dialog.automation_preview])


class PluginTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_template_loads_and_opens_without_qml_errors(self):
        folder = ROOT / "docs" / "plugin-template"
        plugin = load_plugin(folder)
        self.assertEqual((plugin.identifier, plugin.name), ("my-plugin", "My Plugin"))
        self.assertEqual(plugin.worker, (folder / "worker.py").resolve())
        with tempfile.TemporaryDirectory() as directory:
            dialog = TranscoderDialog(plugin, QSettings(str(Path(directory) / "t.ini"), QSettings.Format.IniFormat))
            try:
                self.assertEqual([error.toString() for error in dialog.view.errors()], [])
                dialog.show()
                self.app.processEvents()
                self.assertIsNotNone(dialog.view.root)
                self.assertEqual(dialog.queryAction("nothing", {}), "")
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()

    def test_the_template_catalog_covers_its_qml_text(self):
        import re
        folder = ROOT / "docs" / "plugin-template"
        catalog = (folder / "locale" / "fr.po").read_text(encoding="utf-8")
        texts = re.findall(r'qsTr\("((?:[^"\\]|\\.)*)"\)', (folder / "MyPlugin.qml").read_text(encoding="utf-8"))
        self.assertTrue(texts)
        for text in texts:
            self.assertIn(f'msgid "{text}"', catalog)


if __name__ == "__main__":
    unittest.main()

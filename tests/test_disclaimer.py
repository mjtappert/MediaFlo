from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import dialogs


class FirstRunWelcomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = QSettings(str(Path(directory.name) / "test.ini"), QSettings.Format.IniFormat)

    def make_dialog(self):
        dialog = dialogs.WelcomeDialog(self.settings)
        self.addCleanup(self.dispose, dialog)
        return dialog

    @staticmethod
    def dispose(dialog):
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_shown_on_the_first_run_only_and_remembered(self):
        with mock.patch.object(dialogs.WelcomeDialog, "exec") as welcome:
            self.assertTrue(dialogs.show_welcome_once(None, self.settings))
            self.assertFalse(dialogs.show_welcome_once(None, self.settings))
        self.assertEqual(welcome.call_count, 1)
        self.assertTrue(self.settings.value("legal/disclaimer_accepted", False, type=bool))

    def test_welcome_shows_the_disclaimer(self):
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""):
            dialog = self.make_dialog()
        self.assertEqual(dialog.view.rootObject().findChild(QObject, "welcomeDisclaimer").property("text"), dialogs.disclaimer_text())

    def test_entered_keys_are_saved_and_empty_fields_leave_saved_keys_alone(self):
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
             mock.patch.object(dialogs.keystore, "save_key") as save_key:
            dialog = self.make_dialog()
            dialog.set_key("tvdb", "  tvdb-key  ")
            dialog.accept()
        save_key.assert_called_once_with(self.settings, "tvdb-key", "tvdb")


    def test_welcome_introduces_mediaflo_remote_and_turns_on_sharing_as_chosen(self):
        from mediaflo import remote
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""):
            dialog = self.make_dialog()
        card = dialog.view.rootObject().findChild(QObject, "welcomeRemote")
        self.assertEqual(card.property("title"), "Share this MediaFlo")
        self.assertIsNotNone(dialog.view.rootObject().findChild(QObject, "welcomeRemoteApp"))
        dialog.set_remote("lan", True)
        dialog.set_remote("everything", True)
        dialog.accept()
        # The local network alone: Tailscale stays off.
        shared = remote.options(self.settings)
        self.assertEqual((shared.sharing, shared.lan, shared.tailscale), (True, True, False))
        self.assertTrue(remote.clean_code(shared.code))

    def test_nothing_is_shared_unless_chosen(self):
        from mediaflo import remote
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""):
            dialog = self.make_dialog()
            dialog.accept()
        self.assertFalse(remote.options(self.settings).enabled)

    def test_pair_a_phone_turns_on_sharing_then_opens_the_qr_code(self):
        from mediaflo import remote

        class Window(QObject):
            def __init__(self):
                super().__init__()
                self.calls = []

            def update_remote_server(self):
                self.calls.append("share")

            def configure(self, page="", pairing=False, repository=""):
                self.calls.append((page, pairing))

        window = Window()
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
                mock.patch.object(dialogs.WelcomeDialog, "exec", lambda dialog: dialog.pair_phone()):
            self.assertTrue(dialogs.show_welcome_once(window, self.settings))
        QApplication.processEvents()
        self.assertEqual(window.calls, ["share", ("remote", True)])
        self.assertTrue(remote.options(self.settings).enabled)

    def root(self, dialog):
        return dialog.view.rootObject()

    def item(self, dialog, name):
        """A QML item by objectName, those a Repeater made included."""
        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)
        return next((item for item in walk(self.root(dialog)) if item.objectName() == name), None)

    def test_an_upgrade_gets_the_setup_once_without_the_disclaimer(self):
        self.settings.setValue("legal/disclaimer_accepted", True)
        self.assertEqual(dialogs.welcome_mode(self.settings), "setup")
        seen = []
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
                mock.patch.object(dialogs.WelcomeDialog, "exec", lambda dialog: seen.append(self.root(dialog).property("upgrade"))):
            self.assertTrue(dialogs.show_welcome_once(None, self.settings))
            self.assertFalse(dialogs.show_welcome_once(None, self.settings))
        self.assertEqual(seen, [True])
        self.assertEqual(dialogs.welcome_mode(self.settings), "")

    def test_a_first_run_marks_the_setup_seen_too(self):
        with mock.patch.object(dialogs.WelcomeDialog, "exec"):
            dialogs.show_welcome_once(None, self.settings)
        self.assertEqual(dialogs.welcome_mode(self.settings), "")

    def test_next_and_back_go_through_four_steps_then_close(self):
        from PySide6.QtCore import QMetaObject
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""):
            dialog = self.make_dialog()
        root = self.root(dialog)
        self.assertFalse(root.property("upgrade"))
        titles = []
        for _ in range(4):
            titles.append(root.findChild(QObject, "welcomeTitle").property("text"))
            if len(titles) < 4:
                QMetaObject.invokeMethod(root, "next")
        self.assertEqual(titles, ["Welcome to MediaFlo", "Metadata", "MediaFlo Remote", "Plugins and automation"])
        self.assertEqual(root.findChild(QObject, "welcomeStep").property("text"), "Step 4 of 4")
        self.assertFalse(root.findChild(QObject, "welcomeSkip").property("visible"))
        self.assertEqual(root.findChild(QObject, "welcomeNext").property("text"), "Get started")
        root.findChild(QObject, "welcomeBack").clicked.emit()
        self.assertEqual(root.property("step"), 2)
        with mock.patch.object(dialog, "accept_dialog") as accept:
            root.setProperty("step", 3)
            QMetaObject.invokeMethod(root, "next")
        accept.assert_called_once()

    def test_what_applying_writes_is_saved_when_chosen(self):
        from mediaflo import appsettings
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""):
            dialog = self.make_dialog()
        self.assertIsNotNone(self.item(dialog, "welcomeWrite_images_nfo"))
        dialog.accept()
        self.assertEqual(self.settings.value("output/write_mode", "", type=str), "")
        dialog.set_write_mode("images_nfo")
        dialog.set_write_mode("nonsense")
        dialog.accept()
        self.assertEqual(appsettings.write_mode(self.settings), "images_nfo")

    def test_the_last_step_opens_settings_automationflo_or_a_plugin_to_install(self):
        class Window(QObject):
            def __init__(self):
                super().__init__()
                self.calls = []

            def configure(self, page="", pairing=False, repository=""):
                self.calls.append((page, repository))

            def show_flow_window(self):
                self.calls.append("flow")

        for ask, expected in ((lambda dialog: dialog.open_after("automation"), ("automation", "")),
                              (lambda dialog: dialog.open_after("flow"), "flow"),
                              (lambda dialog: dialog.install_after("mjtappert/Stacks"), ("plugins", "mjtappert/Stacks"))):
            window = Window()
            with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
                    mock.patch.object(dialogs.WelcomeDialog, "exec", ask):
                dialogs.show_welcome(window, self.settings)
            QApplication.processEvents()
            self.assertEqual(window.calls, [expected])
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""):
            dialog = self.make_dialog()
        dialog.install_after("someone/else")
        dialog.open_after("anything")
        self.assertEqual((dialog.open_page_after, dialog.repository_after), ("", ""))

    def test_the_plugins_shown_have_their_logos(self):
        from PySide6.QtCore import QUrl
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""):
            dialog = self.make_dialog()
        tiles = [self.item(dialog, "welcomeShowcase_" + entry["id"]) for entry in dialogs.plugin_showcase()]
        self.assertTrue(all(tile is not None for tile in tiles))
        for entry in dialogs.plugin_showcase():
            self.assertTrue((Path(dialogs.__file__).with_name("assets") / "plugins" / f"{entry['id']}.svg").is_file(), entry)

    def test_the_firewall_is_offered_as_this_system_needs(self):
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), mock.patch.object(dialogs.sys, "platform", "win32"):
            dialog = self.make_dialog()
        self.assertEqual(dialog.firewall["kind"], "windows")
        self.assertIsNotNone(self.item(dialog, "welcomeFirewall"))
        with mock.patch.object(dialogs.remote, "allow_through_firewall") as allow:
            dialog.set_remote("lan", True)
            dialog.allow_firewall()
        allow.assert_called_once_with(dialog.remote_port, True, False)
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), mock.patch.object(dialogs.sys, "platform", "linux"), \
                mock.patch.object(dialogs.remote, "lan_networks", return_value=["192.168.1.0/24"]):
            dialog = self.make_dialog()
        self.assertIn("sudo ufw allow from 192.168.1.0/24", self.item(dialog, "welcomeFirewallCommand").property("text"))
        dialog.copy_firewall()
        self.assertEqual(QApplication.clipboard().text(), dialog.firewall_command)


if __name__ == "__main__":
    unittest.main()

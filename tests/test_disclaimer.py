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
        self.assertEqual(card.property("title"), "MediaFlo Remote")
        self.assertIsNotNone(dialog.view.rootObject().findChild(QObject, "welcomeRemoteApp"))
        dialog.set_remote("lan", True)
        dialog.set_remote("everything", True)
        dialog.accept()
        shared = remote.options(self.settings)
        self.assertEqual((shared.enabled, shared.lan), (True, True))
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

            def configure(self, page="", pairing=False):
                self.calls.append((page, pairing))

        window = Window()
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
                mock.patch.object(dialogs.WelcomeDialog, "exec", lambda dialog: dialog.pair_phone()):
            self.assertTrue(dialogs.show_welcome_once(window, self.settings))
        QApplication.processEvents()
        self.assertEqual(window.calls, ["share", ("remote", True)])
        self.assertTrue(remote.options(self.settings).enabled)

if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import dialogs


class FirstRunDisclaimerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = QSettings(str(Path(directory.name) / "test.ini"), QSettings.Format.IniFormat)

    def test_shown_on_the_first_run_only(self):
        with mock.patch.object(dialogs.QMessageBox, "information") as information:
            dialogs.show_disclaimer_once(None, self.settings)
            dialogs.show_disclaimer_once(None, self.settings)
        self.assertEqual(information.call_count, 1)
        self.assertEqual(information.call_args.args[2], dialogs.disclaimer_text())

    def test_the_answer_is_remembered(self):
        with mock.patch.object(dialogs.QMessageBox, "information"):
            dialogs.show_disclaimer_once(None, self.settings)
        self.assertTrue(self.settings.value("legal/disclaimer_accepted", False, type=bool))


class FirstRunKeyNoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = QSettings(str(Path(directory.name) / "test.ini"), QSettings.Format.IniFormat)

    def test_shown_on_the_first_run_only_when_no_key_is_saved(self):
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
             mock.patch.object(dialogs.QMessageBox, "exec") as box_exec:
            dialogs.show_key_notice_once(None, self.settings, mock.Mock())
            dialogs.show_key_notice_once(None, self.settings, mock.Mock())
        self.assertEqual(box_exec.call_count, 1)
        self.assertTrue(self.settings.value("setup/key_notice_shown", False, type=bool))

    def test_not_shown_when_a_key_is_already_saved(self):
        with mock.patch.object(dialogs.keystore, "load_key", side_effect=lambda settings, source="tmdb": "key" if source == "tvdb" else ""), \
             mock.patch.object(dialogs.QMessageBox, "exec") as box_exec:
            dialogs.show_key_notice_once(None, self.settings, mock.Mock())
        box_exec.assert_not_called()

    def test_open_settings_runs_only_when_its_button_is_chosen(self):
        open_settings = mock.Mock()
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
             mock.patch.object(dialogs.QMessageBox, "exec"), \
             mock.patch.object(dialogs.QMessageBox, "clickedButton", return_value=None):
            dialogs.show_key_notice_once(None, self.settings, open_settings)
        open_settings.assert_not_called()


if __name__ == "__main__":
    unittest.main()

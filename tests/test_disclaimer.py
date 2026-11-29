import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QSettings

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


if __name__ == "__main__":
    unittest.main()

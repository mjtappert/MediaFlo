from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QSettings, QTimer
from PySide6.QtGui import QWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo import pickers
from mediaflo.theme import ThemeController


class DialogOwnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ThemeController.shared(cls.app, QSettings(str(Path(tempfile.mkdtemp()) / "s.ini"), QSettings.Format.IniFormat))

    def test_dialogs_get_their_owner_without_a_filter_on_every_event(self):
        calls = []
        original = pickers._DialogOwner.eventFilter
        with mock.patch.object(pickers._DialogOwner, "eventFilter", lambda owner, watched, event: calls.append(event.type()) or original(owner, watched, event)):
            pickers.keep_dialogs_over_window()
            # Timer events of objects that aren't dialogs never reach the Python filter, which kept an idle MediaFlo busy.
            timer = QTimer()
            timer.setInterval(1)
            timer.start()
            QTest.qWait(50)
            timer.stop()
            self.assertEqual(calls, [])
            main = QWindow()
            main.setObjectName("mainWindow")
            main.show()
            self.addCleanup(main.destroy)
            dialog = QDialog()
            dialog.ensurePolished()
            dialog.create()
            QApplication.sendEvent(dialog, QEvent(QEvent.Type.Show))
            self.assertIs(dialog.windowHandle().property("transientParent"), main)
            self.assertTrue(calls)
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()

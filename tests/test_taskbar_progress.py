import sys
import unittest

from PySide6.QtCore import QEvent
from PySide6.QtGui import QWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo import pickers
from mediaflo.taskbar_progress import BUSY, TaskbarProgress


class TaskbarProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @unittest.skipUnless(sys.platform == "win32", "Windows taskbar")
    def test_windows_taskbar_takes_progress_for_a_shown_window(self):
        window = QWindow()
        window.resize(320, 200)
        window.show()
        self.addCleanup(window.destroy)
        QTest.qWaitForWindowExposed(window)
        QTest.qWait(300)
        progress = TaskbarProgress(window)
        with self.assertNoLogs("mediaflo.taskbar_progress", "WARNING"):
            for fraction in (0.25, BUSY, 0.75, None):
                progress.update(fraction)
        self.assertIsNotNone(progress.backend)

    def test_a_standalone_window_is_not_kept_over_another(self):
        pickers.keep_dialogs_over_window()
        main = QWindow()
        main.setObjectName("mainWindow")
        main.show()
        self.addCleanup(main.destroy)
        for standalone in (False, True):
            dialog = QDialog()
            dialog.setProperty(pickers.STANDALONE, standalone)
            # Polished as show() does first, which is when MediaFlo's style hands a dialog to pickers.watch_dialog.
            dialog.ensurePolished()
            dialog.create()
            QApplication.sendEvent(dialog, QEvent(QEvent.Type.Show))
            self.assertEqual(dialog.windowHandle().property("transientParent") is None, standalone)
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()

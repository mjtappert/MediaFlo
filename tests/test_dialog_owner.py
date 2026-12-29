from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QSettings
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo import pickers
from mediaflo.theme import ThemeController


class DialogOwnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ThemeController.shared(cls.app, QSettings(str(Path(tempfile.mkdtemp()) / "s.ini"), QSettings.Format.IniFormat))

    def test_dialogs_get_their_owner_without_a_filter_on_every_event(self):
        # Shown by what happens to dialogs rather than by counting calls to the filter: PySide remembers which Python
        # methods override Qt's, so patching eventFilter after an earlier test has used it would not be seen.
        pickers.keep_dialogs_over_window()
        main = QWindow()
        main.setObjectName("mainWindow")
        main.show()
        self.addCleanup(main.destroy)
        # A dialog MediaFlo's style never saw: with a filter on the whole app it would be given an owner too. Timer events
        # and every other object's events don't reach Python either, which kept an idle MediaFlo busy.
        unseen = QDialog()
        unseen.create()
        QApplication.sendEvent(unseen, QEvent(QEvent.Type.Show))
        self.assertIsNone(unseen.windowHandle().property("transientParent"))
        unseen.deleteLater()
        # A dialog polished as show() does, which hands it to pickers.watch_dialog, gets the window as its owner.
        dialog = QDialog()
        dialog.ensurePolished()
        dialog.create()
        QApplication.sendEvent(dialog, QEvent(QEvent.Type.Show))
        self.assertIs(dialog.windowHandle().property("transientParent"), main)
        dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()

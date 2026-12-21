from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo import dialogs
from mediaflo.dialogs import CommandPalette, MediaPropertiesDialog, TrackComparisonDialog, WelcomeDialog


class QmlInfoWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def find(self, dialog, name):
        # Repeater and ListView items are not QObject children, so walk the visual tree.
        items = [dialog.view.rootObject()]
        while items:
            item = items.pop()
            if item.objectName() == name:
                return item
            items.extend(item.childItems())
        self.fail(name)

    def show(self, dialog):
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        QTest.qWaitForWindowExposed(dialog)
        dialog.activateWindow()
        QTest.qWait(50)
        return dialog.view.quickWindow()

    def test_palette_filters_as_you_type_moves_with_arrows_and_runs_with_enter(self):
        ran = []
        actions = [("Add files", "Ctrl+O", lambda: ran.append("add")), ("Match all files", "", lambda: ran.append("match")),
                   ("Match selected files", "", lambda: ran.append("selected"))]
        palette = CommandPalette(actions)
        self.assertTrue(palette.windowFlags() & Qt.WindowType.FramelessWindowHint)
        window = self.show(palette)
        self.assertEqual(window.activeFocusItem().objectName(), "paletteSearch")
        QTest.keyClicks(palette.view, "match")
        self.assertEqual([row["name"] for row in palette.model.rows], ["Match all files", "Match selected files"])
        QTest.keyClick(palette.view, Qt.Key.Key_Down)
        QTest.keyClick(palette.view, Qt.Key.Key_Down)
        self.assertEqual(self.find(palette, "paletteList").property("currentIndex"), 1)
        QTest.keyClick(palette.view, Qt.Key.Key_Return)
        self.assertEqual(palette.result(), QDialog.DialogCode.Accepted)
        palette.chosen()
        self.assertEqual(ran, ["selected"])

    def test_palette_closes_with_escape_without_choosing(self):
        palette = CommandPalette([("Add files", "", print)])
        window = self.show(palette)
        QTest.keyClick(palette.view, Qt.Key.Key_Escape)
        self.assertEqual((palette.result(), palette.chosen), (QDialog.DialogCode.Rejected, None))

    def test_media_property_values_can_be_selected_and_copied(self):
        data = {"streams": [{"codec_type": "video", "width": 1920, "height": 1080}]}
        dialog = MediaPropertiesDialog(Path("/films/Movie.mp4"), data)
        self.show(dialog)
        path = self.find(dialog, "propertiesPath")
        self.assertEqual(path.property("text"), str(Path("/films/Movie.mp4")))
        for item in (path, self.find(dialog, "propertyValue")):
            self.assertTrue(item.property("readOnly"))
            self.assertTrue(item.property("selectByMouse"))

    def test_track_options_toggle_from_the_window(self):
        info = lambda audio, subtitle, files=(): {"audio": audio, "audio_detail": audio, "subtitle": subtitle, "subtitle_files": list(files)}
        dialog = TrackComparisonDialog([(Path("e01.mp4"), info(["en"], ["en"]), ""), (Path("e02.mp4"), info(["en"], [], ["en"]), "")])
        window = self.show(dialog)
        self.assertEqual(dialog.state["level"], "orange")
        self.assertEqual(window.activeFocusItem().objectName(), "trackMergeFiles")
        # The first option takes focus on opening, but only shows its focus ring once reached with Tab.
        self.assertFalse(window.activeFocusItem().property("visualFocus"))
        QTest.keyClick(dialog.view, Qt.Key.Key_Tab)
        self.assertEqual(window.activeFocusItem().objectName(), "trackDetails")
        self.assertTrue(window.activeFocusItem().property("visualFocus"))
        QTest.keyClick(dialog.view, Qt.Key.Key_Backtab)
        QTest.keyClick(dialog.view, Qt.Key.Key_Space)
        self.assertTrue(dialog.merge_files)
        self.assertEqual(dialog.state["level"], "ready")
        self.find(dialog, "trackClose").clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_welcome_saves_a_typed_key_when_enter_is_pressed(self):
        settings = mock.Mock()
        with mock.patch.object(dialogs.keystore, "load_key", return_value=""), \
             mock.patch.object(dialogs.keystore, "save_key") as save_key:
            dialog = WelcomeDialog(settings)
            window = self.show(dialog)
            self.assertEqual(window.activeFocusItem().objectName(), "welcomeKey_tmdb")
            QTest.keyClicks(dialog.view, "abc123")
            QTest.keyClick(dialog.view, Qt.Key.Key_Return)
        save_key.assert_called_once_with(settings, "abc123", "tmdb")
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)


if __name__ == "__main__":
    unittest.main()

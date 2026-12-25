from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo.art_tiles import ReplaceArtworkDialog
from mediaflo.artwork import auto_square
from mediaflo.core import TMDB
from mediaflo.crop_dialog import SquareCropDialog
from mediaflo.dialogs import ArtworkPicker, FrameGrabDialog


def png(width, height, color="steelblue"):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


class QmlArtworkFramesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def find(self, dialog, name):
        # Items made by a Repeater or a view's delegates are only in the visual tree, so walk it rather than findChild.
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def wait(self, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(condition())

    def drag_handle(self, dialog, slider, distance):
        handle = slider.property("handle")
        start = handle.mapToScene(QPointF(handle.width() / 2, handle.height() / 2)).toPoint()
        QTest.mousePress(dialog.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        for step in range(1, 11):
            QTest.mouseMove(dialog.view, start + QPoint(distance * step // 10, 0))
        QTest.mouseRelease(dialog.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(distance, 0))

    def test_square_crop_draws_the_square_python_keeps_and_auto_puts_it_back(self):
        dialog = SquareCropDialog(png(200, 300))
        self.addCleanup(dialog.deleteLater)
        dialog.resize(560, 760)
        dialog.show()
        dialog.set_size(50)
        self.assertEqual((dialog.square.width(), dialog.state["size"]), (100, 50))
        self.app.processEvents()
        poster, square = self.find(dialog, "squareCropPoster"), self.find(dialog, "squareCropSquare")
        self.assertAlmostEqual(square.property("width"), 100 * poster.property("paintedWidth") / 200, places=3)
        dialog.set_square(-50, 900, 10)
        self.assertEqual(dialog.crop, (0, 250 / 300, 0.25))
        self.find(dialog, "squareCropAuto").clicked.emit()
        x, y, side = auto_square(dialog.image)
        self.assertEqual((dialog.square.left(), dialog.square.top(), dialog.square.width()), (x, y, side))
        self.find(dialog, "squareCropUse").clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_replace_artwork_shows_both_images_and_keeping_is_the_default(self):
        dialog = ReplaceArtworkDialog(png(80, 120), b"not an image", "poster.jpg")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "Replace poster.jpg?")
        existing, chosen = dialog.pictures.rows
        self.assertEqual((existing["title"], chosen["title"]), ("On disk now", "Your choice"))
        self.assertTrue(existing["source"].startswith("image://dialog/"))
        self.assertTrue(existing["facts"].startswith("80 × 120 · "))
        self.assertEqual(chosen["source"], "")
        self.assertTrue(self.find(dialog, "replaceArtworkKeep").property("primary"))
        self.find(dialog, "replaceArtworkKeep").clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.find(dialog, "replaceArtworkReplace").clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_artwork_picker_filters_by_language_and_picks_from_the_grid(self):
        data = png(40, 60)
        options = [{"file_path": "/en.png", "width": 300, "height": 450, "iso_639_1": "en"},
                   {"file_path": "/fr.png", "width": 200, "height": 300, "iso_639_1": "fr"},
                   {"file_path": "/none.png", "width": 100, "height": 150, "iso_639_1": None}]
        with patch("mediaflo.core.TMDB.artwork", return_value=(data, "png")) as download, \
             patch("mediaflo.core.TMDB.thumbnail", return_value=data):
            dialog = ArtworkPicker(options, TMDB("key"))
            self.addCleanup(dialog.deleteLater)
            self.assertEqual([language["label"] for language in dialog.languages], ["All languages", "English", "No language", "French"])
            self.wait(lambda: len(dialog.thumbs) == 3)
            self.wait(lambda: dialog.worker is None)
            self.assertTrue(dialog.state["canUse"])
            self.assertEqual([row["path"] for row in dialog.tiles.rows], ["/en.png", "/none.png", "/fr.png"])
            self.find(dialog, "artworkPickerGrid").setProperty("currentIndex", 2)
            self.wait(lambda: dialog.current_path == "/fr.png" and dialog.worker is None)
            self.assertEqual(dialog.state["currentIndex"], 2)
            dialog.choose_language("3")
            self.assertEqual([row["path"] for row in dialog.tiles.rows], ["/fr.png"])
            self.assertEqual((dialog.state["currentIndex"], dialog.current_path), (0, "/fr.png"))
            dialog.choose_language("1")
            self.wait(lambda: dialog.worker is None)
            self.assertEqual(download.call_args.args, ("/en.png",))
            self.find(dialog, "artworkPickerUse").clicked.emit()
        self.assertEqual((dialog.result(), dialog.selection), (QDialog.DialogCode.Accepted, (data, "png")))

    def test_frame_grab_moves_within_the_video_and_offers_the_scope_only_with_more_files(self):
        with patch("mediaflo.dialogs.grab_frame", return_value=(png(48, 27), "png")):
            dialog = FrameGrabDialog("/videos/episode.mkv", {"stream": {}, "duration": 20.0}, 1, 1)
            self.addCleanup(dialog.deleteLater)
            self.assertEqual((dialog.state["position"], dialog.state["time"]), (4, "00:04 / 00:20"))
            self.assertFalse(self.find(dialog, "frameGrabScope").parentItem().parentItem().isVisible())
            self.find(dialog, "frameGrabForward").clicked.emit()
            self.find(dialog, "frameGrabForward").clicked.emit()
            self.find(dialog, "frameGrabForward").clicked.emit()
            self.assertEqual(dialog.seconds, 19)
            self.find(dialog, "frameGrabBack").clicked.emit()
            self.assertEqual(dialog.seconds, 14)
            self.wait(lambda: dialog.state["preview"] != "")
            self.find(dialog, "frameGrabUse").clicked.emit()
            self.assertFalse(dialog.state["canUse"])
            self.wait(lambda: dialog.result() == QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.selection[1], "png")


    def test_the_slider_handles_can_be_dragged(self):
        with patch("mediaflo.dialogs.grab_frame", return_value=(png(48, 27), "png")):
            dialog = FrameGrabDialog("/videos/episode.mkv", {"stream": {}, "duration": 200.0}, 1, 1)
            self.addCleanup(dialog.deleteLater)
            dialog.show()
            self.app.processEvents()
            self.drag_handle(dialog, self.find(dialog, "frameGrabSlider"), 150)
            self.assertGreater(dialog.position, 100)
            dialog.reject()
        crop = SquareCropDialog(png(200, 300))
        self.addCleanup(crop.deleteLater)
        crop.resize(560, 760)
        crop.show()
        self.app.processEvents()
        self.drag_handle(crop, self.find(crop, "squareCropSize"), -150)
        self.assertLess(crop.state["size"], 100)


if __name__ == "__main__":
    unittest.main()

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo import frames
from mediaflo.dialogs import FrameGrabDialog


def make_video(path, size="720x480", sar=None, duration=6):
    filters = ["-vf", f"setsar={sar}"] if sar else []
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:d={duration}:r=25", *filters,
                    "-c:v", "libx264", "-y", str(path)], check=True)
    return path


class FrameFilterTests(unittest.TestCase):
    def test_hdr_is_tone_mapped_and_non_square_pixels_are_corrected(self):
        self.assertEqual(frames.frame_filter({"sample_aspect_ratio": "1:1"}), "null")
        self.assertIn("tonemap", frames.frame_filter({"color_transfer": "smpte2084"}))
        self.assertIn("tonemap", frames.frame_filter({"color_transfer": "arib-std-b67"}))
        self.assertIn("iw*sar", frames.frame_filter({"sample_aspect_ratio": "32:27"}))
        self.assertTrue(frames.frame_filter({}, preview_width=480).endswith("scale=480:-2"))
        self.assertEqual(frames.frame_filter({"sample_aspect_ratio": "0:1"}), "null")

    def test_timestamps(self):
        self.assertEqual((frames.timestamp(75), frames.timestamp(3725)), ("01:15", "1:02:05"))

    def test_missing_ffmpeg_is_explained(self):
        with patch("mediaflo.frames.ffmpeg_executable", return_value=None), self.assertRaisesRegex(RuntimeError, "Install FFmpeg"):
            frames.run_ffmpeg(["-version"])


@unittest.skipUnless(shutil.which("ffmpeg") and frames.ffmpeg_executable(), "FFmpeg is needed")
class FrameGrabTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_full_frames_keep_the_display_shape_and_are_lossless(self):
        video = make_video(self.folder / "dvd.mp4", sar="32/27")
        info = frames.video_info(video)
        self.assertAlmostEqual(info["duration"], 6, delta=0.2)
        data, kind = frames.grab_frame(video, 2, info["stream"])
        image = QImage.fromData(data)
        self.assertEqual((kind, image.width(), image.height()), ("png", 852, 480))
        preview, preview_kind = frames.grab_frame(video, 2, info["stream"], preview_width=480)
        self.assertEqual((preview_kind, QImage.fromData(preview).width()), ("jpeg", 480))

    def test_frames_too_large_for_png_are_high_quality_jpeg(self):
        video = self.folder / "grainy.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=2:r=25", "-vf", "noise=alls=30:allf=t",
                        "-c:v", "libx264", "-crf", "12", "-y", str(video)], check=True)
        info = frames.video_info(video)
        png, _ = frames.grab_frame(video, 1, info["stream"])
        with patch("mediaflo.frames.LIMIT", len(png) - 1):
            data, kind = frames.grab_frame(video, 1, info["stream"])
        self.assertEqual(kind, "jpeg")
        self.assertLess(len(data), len(png))
        self.assertEqual(QImage.fromData(data).width(), 1280)

    def test_files_without_video_are_refused(self):
        audio = self.folder / "audio.m4a"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", "aac", "-y", str(audio)], check=True)
        with self.assertRaisesRegex(RuntimeError, "no video"):
            frames.video_info(audio)


@unittest.skipUnless(shutil.which("ffmpeg") and frames.ffmpeg_executable(), "FFmpeg is needed")
class FrameGrabDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.video = make_video(Path(directory.name) / "episode.mp4")
        self.info = frames.video_info(self.video)

    def dialog(self, selected=1, total=1):
        dialog = FrameGrabDialog(self.video, self.info, selected, total)
        self.addCleanup(self.dispose, dialog)
        return dialog

    @staticmethod
    def dispose(dialog):
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait(self, condition):
        deadline = time.monotonic() + 15
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_starts_a_fifth_of_the_way_in_shows_a_preview_and_takes_the_full_frame(self):
        dialog = self.dialog()
        self.assertEqual(dialog.slider.value(), int(self.info["duration"] * 0.2))
        self.assertTrue(dialog.scope_choice.isHidden())
        self.wait(lambda: dialog.preview.pixmap() is not None and not dialog.preview.pixmap().isNull())
        dialog.slider.setValue(3)
        dialog.use_frame()
        self.wait(lambda: dialog.result() == QDialog.DialogCode.Accepted)
        data, kind = dialog.selection
        self.assertEqual((kind, QImage.fromData(data).width()), ("png", 720))
        self.assertEqual(dialog.seconds, 3)

    def test_the_same_time_can_be_used_for_the_selected_files_or_the_whole_list(self):
        dialog = self.dialog(selected=4, total=10)
        self.assertFalse(dialog.scope_choice.isHidden())
        self.assertEqual([dialog.scope_choice.itemText(index) for index in range(dialog.scope_choice.count())],
                         ["This file", "Selected files (4)", "All files in the list (10)"])
        dialog.scope_choice.setCurrentIndex(dialog.scope_choice.findData("all"))
        dialog.slider.setValue(2)
        dialog.use_frame()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.scope(), "all")
        self.assertIsNone(dialog.selection)
        self.assertEqual(dialog.seconds, 2)

    def test_the_whole_list_is_offered_with_one_file_selected(self):
        dialog = self.dialog(selected=1, total=3)
        self.assertEqual(dialog.scope_choice.count(), 2)
        self.assertEqual(dialog.scope_choice.itemData(1), "all")


if __name__ == "__main__":
    unittest.main()

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mutagen.mp4 import MP4, MP4Cover
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import appsettings, mkv
from mediaflo.core import Item, SubtitleOptions, apply_item, apply_steps, change_summary, plan_apply, read_existing
from mediaflo.dialogs import SettingsDialog
from mediaflo.history import History
from mediaflo.properties import probe_media

NEEDS_MKV = unittest.skipUnless(shutil.which("ffmpeg") and mkv.tool("mkvpropedit"), "MKVToolNix and ffmpeg are needed")
NEEDS_FFMPEG = unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")


def scratch_settings(test):
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    return QSettings(str(Path(directory.name) / "s.ini"), QSettings.Format.IniFormat)


class StripSettingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_it_is_off_by_default_and_only_counts_in_images_nfo(self):
        settings = scratch_settings(self)
        self.assertFalse(appsettings.strips_embedded(settings))
        settings.setValue("output/strip_embedded", True)
        for mode in ("embed", "embed_images", "embed_images_nfo"):
            appsettings.set_write_mode(settings, mode)
            settings.setValue("output/strip_embedded", True)
            self.assertFalse(appsettings.strips_embedded(settings), mode)
        appsettings.set_write_mode(settings, "embed")
        appsettings.set_write_mode(settings, "images_nfo")
        self.assertFalse(appsettings.strips_embedded(settings))
        settings.setValue("output/strip_embedded", True)
        self.assertTrue(appsettings.strips_embedded(settings))
        # Choosing another write mode, as setup does, turns it off for good.
        appsettings.set_write_mode(settings, "embed")
        appsettings.set_write_mode(settings, "images_nfo")
        self.assertFalse(appsettings.strips_embedded(settings))

    def dialog(self, mode):
        settings = scratch_settings(self)
        appsettings.set_write_mode(settings, mode)
        dialog = SettingsDialog(settings, "system", SubtitleOptions(), None)
        self.addCleanup(dialog.close)
        return dialog

    def test_the_switch_is_off_and_enabled_only_for_images_nfo(self):
        dialog = self.dialog("embed")
        self.assertFalse(dialog.strip_embedded.isChecked())
        self.assertFalse(dialog.strip_embedded._enabled)
        dialog.write_mode.setCurrentIndex(dialog.write_mode.findData("images_nfo"))
        self.assertTrue(dialog.strip_embedded._enabled)
        with patch("mediaflo.dialogs.confirm_strip_embedded", return_value=True), \
             patch("mediaflo.dialogs.confirm_strip_embedded_again", return_value=True):
            dialog.strip_embedded.click()
        self.assertTrue(dialog.strip_embedded.isChecked())
        dialog.write_mode.setCurrentIndex(dialog.write_mode.findData("embed"))
        self.assertFalse(dialog.strip_embedded.isChecked())
        self.assertFalse(dialog.strip_embedded._enabled)

    def test_both_warnings_are_shown_in_order_before_it_turns_on(self):
        dialog = self.dialog("images_nfo")
        calls = []
        with patch("mediaflo.dialogs.confirm_strip_embedded", side_effect=lambda *_: calls.append("first") or True), \
             patch("mediaflo.dialogs.confirm_strip_embedded_again", side_effect=lambda *_: calls.append("second") or True):
            dialog.strip_embedded.click()
        self.assertEqual(calls, ["first", "second"])
        self.assertTrue(dialog.strip_embedded.isChecked())
        # Turning it off asks nothing.
        with patch("mediaflo.dialogs.confirm_strip_embedded", side_effect=AssertionError("asked")), \
             patch("mediaflo.dialogs.confirm_strip_embedded_again", side_effect=AssertionError("asked")):
            dialog.strip_embedded.click()
        self.assertFalse(dialog.strip_embedded.isChecked())

    def test_cancelling_either_warning_leaves_it_off(self):
        for first, second, expected in ((False, True, ["first"]), (True, False, ["first", "second"])):
            dialog = self.dialog("images_nfo")
            calls = []
            with patch("mediaflo.dialogs.confirm_strip_embedded", side_effect=lambda *_: calls.append("first") or first), \
                 patch("mediaflo.dialogs.confirm_strip_embedded_again", side_effect=lambda *_: calls.append("second") or second):
                dialog.strip_embedded.click()
            self.assertEqual(calls, expected)
            self.assertFalse(dialog.strip_embedded.isChecked())

    def test_the_warning_boxes_default_to_cancel_and_the_second_needs_the_checkbox(self):
        from PySide6.QtWidgets import QMessageBox
        from mediaflo.dialogs import confirm_strip_embedded, confirm_strip_embedded_again

        seen = []

        def look(box):
            seen.append((box.icon(), box.windowTitle(), box.defaultButton().text(), [b.text() for b in box.buttons()]))
            return 0

        with patch.object(QMessageBox, "exec", look):
            self.assertFalse(confirm_strip_embedded())
            self.assertFalse(confirm_strip_embedded_again())
        self.assertEqual(seen[0][0], QMessageBox.Icon.Warning)
        self.assertEqual(seen[0][2], "Cancel")
        self.assertCountEqual(seen[0][3], ["Continue", "Cancel"])
        self.assertEqual(seen[1][2], "Cancel")
        self.assertCountEqual(seen[1][3], ["Remove tags", "Cancel"])

        def tick_and_remove(box):
            box.checkBox().setChecked(True)
            self.assertTrue(next(b for b in box.buttons() if b.text() == "Remove tags").isEnabled())
            next(b for b in box.buttons() if b.text() == "Remove tags").click()

        def untick(box):
            self.assertFalse(next(b for b in box.buttons() if b.text() == "Remove tags").isEnabled())

        with patch.object(QMessageBox, "exec", tick_and_remove):
            self.assertTrue(confirm_strip_embedded_again())
        with patch.object(QMessageBox, "exec", untick):
            self.assertFalse(confirm_strip_embedded_again())

    def test_the_setup_screen_does_not_offer_it(self):
        from mediaflo.dialogs import WelcomeDialog
        settings = scratch_settings(self)
        dialog = WelcomeDialog(settings, None)
        self.addCleanup(dialog.close)
        dialog.set_write_mode("images_nfo")
        self.assertFalse(appsettings.strips_embedded(settings))
        self.assertFalse(hasattr(dialog, "strip_embedded"))


def make_mkv(folder, name="movie.mkv"):
    """An MKV with a title, tags, a cover image, and a font attachment."""
    image, font = folder / "cover.png", folder / "font.ttf"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=32x48:d=0.1", "-frames:v", "1", "-y", str(image)], check=True)
    font.write_bytes(b"not really a font" * 10)
    path = folder / name
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.5", "-c:v", "mpeg4",
                    "-metadata", "title=Old title", "-metadata", "GENRE=Odd genre",
                    "-attach", str(image), "-metadata:s:t:0", "mimetype=image/png", "-metadata:s:t:0", "filename=cover.png",
                    "-attach", str(font), "-metadata:s:t:1", "mimetype=font/ttf", "-metadata:s:t:1", "filename=font.ttf",
                    "-y", str(path)], check=True)
    return path


def make_item(path, filename, **values):
    item = Item(path=path, filename=filename)
    read_existing(item)
    item.values = values or {"title": "New title"}
    item.matched = True
    item.match_signature = (item.kind, item.query, item.season, item.episode)
    return item


def bare_item(path, filename):
    """An item for a file that is only there to be named, so nothing is read from it."""
    item = Item(path=path, filename=filename)
    item.values, item.matched = {"title": "T"}, True
    item.match_signature = (item.kind, item.query, item.season, item.episode)
    return item


def attachment_names(path):
    return sorted(stream["tags"]["filename"] for stream in probe_media(path)["streams"] if (stream.get("tags") or {}).get("filename"))


class StripApplyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.recovery = self.folder / "recovery"

    @NEEDS_MKV
    def test_an_mkv_loses_its_tags_title_and_cover_and_keeps_its_font(self):
        video = make_mkv(self.folder)
        self.assertEqual(attachment_names(video), ["cover.png", "font.ttf"])
        item = make_item(video, "Movie (2021).mkv")
        with patch("mediaflo.fileops.copy_file", side_effect=AssertionError("copied")):
            apply_item(item, backup_folder=self.recovery, embed=False, strip=True)
        target = self.folder / "Movie (2021).mkv"
        data = probe_media(target)
        tags = {key.lower() for key in (data["format"].get("tags") or {})} - {"encoder"}
        self.assertEqual(tags, set())
        self.assertEqual(attachment_names(target), ["font.ttf"])
        self.assertEqual([s["codec_type"] for s in data["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")], ["video"])

    @NEEDS_MKV
    def test_without_the_switch_the_mkv_is_left_alone(self):
        video = make_mkv(self.folder)
        before = video.read_bytes()
        apply_item(make_item(video, "Movie (2021).mkv"), backup_folder=self.recovery, embed=False)
        self.assertEqual((self.folder / "Movie (2021).mkv").read_bytes(), before)

    @NEEDS_MKV
    def test_undo_puts_the_mkv_tags_and_cover_back(self):
        video = make_mkv(self.folder)
        item = make_item(video, "Movie (2021).mkv")
        history = History(self.folder / "history")
        apply_item(item, backup_folder=self.recovery, embed=False, strip=True)
        history.record("Applied 1 file", [item.undo_log])
        self.assertIsNotNone(item.undo_log["tags"])
        _, problems = history.undo(history.batches()[-1]["id"])
        self.assertEqual(problems, [])
        self.assertEqual(attachment_names(video), ["cover.png", "font.ttf"])
        tags = {k.upper(): v for k, v in probe_media(video)["format"]["tags"].items()}
        self.assertEqual(tags.get("TITLE"), "Old title")
        self.assertEqual(tags.get("GENRE"), "Odd genre")

    @NEEDS_MKV
    def test_an_mkv_with_nothing_inside_is_not_touched(self):
        path = self.folder / "bare.mkv"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.5", "-c:v", "mpeg4",
                        "-y", str(path)], check=True)
        item = make_item(path, "bare.mkv")
        before = path.read_bytes()
        with patch("mediaflo.mkv.run", side_effect=AssertionError("edited")):
            apply_item(item, backup_folder=self.recovery, embed=False, strip=True)
        self.assertEqual(path.read_bytes(), before)
        self.assertIsNone(item.undo_log["tags"])

    @NEEDS_FFMPEG
    def make_mp4(self, name="movie.mp4"):
        path = self.folder / name
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.5", "-c:v", "mpeg4",
                        "-metadata", "title=Old title", "-y", str(path)], check=True)
        audio = MP4(path)
        audio.tags["\xa9gen"] = ["Odd genre"]
        audio.tags["covr"] = [MP4Cover(b"\x89PNG\r\n\x1a\n" + b"0" * 40, imageformat=MP4Cover.FORMAT_PNG)]
        audio.save()
        return path

    @NEEDS_FFMPEG
    def test_an_mp4_loses_its_tags_and_undo_puts_them_back(self):
        video = self.make_mp4()
        item = make_item(video, "Movie (2021).mp4")
        history = History(self.folder / "history")
        apply_item(item, backup_folder=self.recovery, embed=False, strip=True)
        history.record("Applied 1 file", [item.undo_log])
        target = self.folder / "Movie (2021).mp4"
        self.assertFalse(MP4(target).tags)
        _, problems = history.undo(history.batches()[-1]["id"])
        self.assertEqual(problems, [])
        tags = MP4(video).tags
        self.assertEqual(tags["\xa9nam"], ["Old title"])
        self.assertEqual(tags["\xa9gen"], ["Odd genre"])
        self.assertIn("covr", tags)

    @NEEDS_FFMPEG
    def test_an_mp4_with_no_tags_is_only_renamed(self):
        path = self.folder / "bare.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.5", "-c:v", "mpeg4",
                        "-movflags", "+faststart", "-y", str(path)], check=True)
        MP4(path).delete()
        before = path.read_bytes()
        item = make_item(path, "Bare (2020).mp4")
        with patch("mediaflo.core.write_in_place", side_effect=AssertionError("written")):
            apply_item(item, backup_folder=self.recovery, embed=False, strip=True)
        self.assertEqual((self.folder / "Bare (2020).mp4").read_bytes(), before)

    def test_another_container_is_renamed_with_a_warning(self):
        video = self.folder / "old.avi"
        video.write_bytes(b"RIFF" + b"0" * 40)
        item = bare_item(video, "Old (1999).avi")
        warnings = apply_item(item, backup_folder=self.recovery, embed=False, strip=True)
        self.assertTrue((self.folder / "Old (1999).avi").is_file())
        self.assertIn("Tags inside .avi files can't be removed", warnings)
        self.assertIsNone(item.undo_log["tags"])

    def test_review_changes_says_the_tags_inside_are_removed(self):
        video = self.folder / "movie.mp4"
        video.write_bytes(b"x")
        item = bare_item(video, "Movie (2021).mp4")
        steps = apply_steps(item, plan_apply(item, embed=False, strip=True))
        self.assertIn(("strip", "Removes the tags and artwork inside the video", 0), steps)
        self.assertNotIn("unembedded", [kind for kind, _, _ in steps])
        self.assertIn("Removes embedded tags", change_summary(steps))
        # Not asked for, or while embedding, it says nothing of the kind.
        for options in ({"embed": False}, {"embed": True, "strip": True}):
            kinds = [kind for kind, _, _ in apply_steps(item, plan_apply(item, **options))]
            self.assertNotIn("strip", kinds)
        avi = self.folder / "old.avi"
        avi.write_bytes(b"x")
        other = bare_item(avi, "Old (1999).avi")
        steps = apply_steps(other, plan_apply(other, embed=False, strip=True))
        self.assertIn(("strip_skipped", "Tags inside .avi files can't be removed", 0), steps)

    def test_the_review_dialog_shows_the_line_as_a_warning(self):
        from mediaflo.dialogs import ApplyPreviewDialog
        QApplication.instance() or QApplication([])
        video = self.folder / "movie.mp4"
        video.write_bytes(b"x")
        item = bare_item(video, "Movie (2021).mp4")
        steps = apply_steps(item, plan_apply(item, embed=False, strip=True))
        dialog = ApplyPreviewDialog([("movie.mp4", steps, "", video)], "Save location: original folders")
        self.addCleanup(dialog.close)
        dialog.show_steps(0)
        line = next(line for line in dialog.steps.rows if "Removes the tags" in line["text"])
        self.assertEqual((line["level"], line["text"]), ("orange", "⚠ Removes the tags and artwork inside the video"))


class AutomationFollowsTests(unittest.TestCase):
    def test_the_command_line_and_automation_options_carry_the_setting(self):
        from mediaflo.cli import apply_options
        from types import SimpleNamespace
        settings = scratch_settings(self)
        args = SimpleNamespace(sidecar=False, here=False, replace=False)
        self.assertFalse(apply_options(settings, args)["strip"])
        appsettings.set_write_mode(settings, "images_nfo")
        settings.setValue("output/strip_embedded", True)
        self.assertTrue(apply_options(settings, args)["strip"])


if __name__ == "__main__":
    unittest.main()

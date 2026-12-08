from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mutagen.mp4 import MP4

from mediaflo.core import Item, apply_item, read_existing
from mediaflo.history import History
from mediaflo.inplace import DoesNotFit, RegionBackup, recover_interrupted, top_level_atoms, write_in_place, write_tags_safely


def media_digest(path):
    """A hash of the audio and video data, which in-place writing must never change."""
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for name, offset, size in top_level_atoms(path):
            if name == b"mdat":
                source.seek(offset + 8)
                digest.update(source.read(size - 8))
    return digest.hexdigest()


def moov_first(path):
    names = [name for name, _, _ in top_level_atoms(path)]
    return names.index(b"moov") < names.index(b"mdat")


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class InPlaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.recovery = self.folder / "recovery"

    def make_video(self, name, faststart=False):
        path = self.folder / name
        command = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.5", "-c:v", "mpeg4"]
        command += ["-movflags", "+faststart"] if faststart else []
        subprocess.run(command + ["-y", str(path)], check=True)
        self.assertEqual(moov_first(path), faststart)
        return path

    @staticmethod
    def set_title(title):
        def change(audio):
            audio.tags["\xa9nam"] = [title]
        return change

    def test_tags_are_written_without_copying_when_moov_is_last(self):
        video = self.make_video("movie.mp4")
        before = media_digest(video)
        with patch("mediaflo.inplace.shutil.copy2", side_effect=AssertionError("copied")):
            write_in_place(video, self.set_title("A long new title " * 20), self.recovery).discard()
        self.assertEqual(MP4(video).tags["\xa9nam"], ["A long new title " * 20])
        self.assertEqual(media_digest(video), before)
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_faststart_tags_that_do_not_fit_move_moov_to_the_end_without_copying(self):
        video = self.make_video("movie.mp4", faststart=True)
        original, before = video.read_bytes(), media_digest(video)
        with patch("mediaflo.inplace.shutil.copy2", side_effect=AssertionError("copied")):
            backup = write_in_place(video, self.set_title("Needs more room than there is " * 20), self.recovery)
        self.assertFalse(moov_first(video))
        self.assertEqual(MP4(video).tags["\xa9nam"], ["Needs more room than there is " * 20])
        self.assertEqual(media_digest(video), before)
        backup.restore()
        backup.discard()
        self.assertEqual(video.read_bytes(), original)
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_faststart_tags_that_fit_stay_at_the_front(self):
        video = self.make_video("movie.mp4", faststart=True)
        write_tags_safely(video, self.set_title("Copied once"))
        self.assertTrue(moov_first(video))
        before, size = media_digest(video), video.stat().st_size
        with patch("mediaflo.inplace.shutil.copy2", side_effect=AssertionError("copied")):
            write_tags_safely(video, self.set_title("Then written in place"), self.recovery)
        self.assertTrue(moov_first(video))
        self.assertEqual(MP4(video).tags["\xa9nam"], ["Then written in place"])
        self.assertEqual((media_digest(video), video.stat().st_size), (before, size))

    def test_fragmented_files_are_left_untouched_for_the_copy_fallback(self):
        video = self.folder / "fragmented.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.5", "-c:v", "mpeg4",
                        "-movflags", "frag_keyframe+empty_moov", "-y", str(video)], check=True)
        original = video.read_bytes()
        with self.assertRaises(DoesNotFit):
            write_in_place(video, self.set_title("A title that will not fit " * 20), self.recovery)
        self.assertEqual(video.read_bytes(), original)
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_a_failed_write_leaves_the_file_unchanged(self):
        video = self.make_video("movie.mp4")
        original = video.read_bytes()

        def fail(audio):
            audio.tags["\xa9nam"] = ["Half written"]
            raise RuntimeError("disk error")

        with self.assertRaises(RuntimeError):
            write_in_place(video, fail, self.recovery)
        self.assertEqual(video.read_bytes(), original)

    def test_restoring_a_backup_undoes_a_finished_write(self):
        video = self.make_video("movie.mp4")
        original = video.read_bytes()
        backup = write_in_place(video, self.set_title("New"), self.recovery)
        self.assertNotEqual(video.read_bytes(), original)
        backup.restore()
        backup.discard()
        self.assertEqual(video.read_bytes(), original)

    def test_interrupted_writes_are_recovered_on_the_next_start(self):
        video = self.make_video("movie.mp4")
        original = video.read_bytes()
        write_in_place(video, self.set_title("Interrupted"), self.recovery)
        self.assertEqual(recover_interrupted(self.recovery), [str(video)])
        self.assertEqual(video.read_bytes(), original)
        self.assertEqual(list(self.recovery.iterdir()), [])
        self.assertEqual(recover_interrupted(self.recovery), [])

    def test_recovery_follows_a_renamed_file(self):
        video = self.make_video("movie.mp4")
        backup = RegionBackup.create(self.recovery, video, 0, 16)
        renamed = video.with_name("Movie (2021).mp4")
        video.rename(renamed)
        backup.moved_to(renamed)
        self.assertEqual(recover_interrupted(self.recovery), [str(renamed)])

    def apply(self, video, title, **options):
        item = Item(path=video, filename=video.name)
        read_existing(item)
        item.values = {"title": title}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        apply_item(item, backup_folder=self.recovery, **options)
        return item

    def test_apply_renames_and_tags_without_copying_the_video(self):
        video = self.make_video("movie.mp4")
        before = media_digest(video)
        item = Item(path=video, filename="Movie (2021).mp4")
        read_existing(item)
        item.values = {"title": "Movie"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        with patch("mediaflo.fileops.shutil.copy2", side_effect=AssertionError("copied")):
            apply_item(item, backup_folder=self.recovery)
        target = self.folder / "Movie (2021).mp4"
        self.assertFalse(video.exists())
        self.assertEqual(MP4(target).tags["\xa9nam"], ["Movie"])
        self.assertEqual(media_digest(target), before)
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_a_failed_rename_puts_the_tags_back(self):
        video = self.make_video("movie.mp4")
        original = video.read_bytes()
        item = Item(path=video, filename="Taken.mp4")
        read_existing(item)
        item.values = {"title": "Movie"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        with patch("mediaflo.fileops.os.link", side_effect=OSError("no hard links here")), \
             patch("mediaflo.fileops.os.rename", side_effect=OSError("rename failed")), self.assertRaises(OSError):
            apply_item(item, backup_folder=self.recovery)
        self.assertEqual(video.read_bytes(), original)
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_undo_restores_tags_in_place(self):
        video = self.make_video("movie.mp4")
        item = Item(path=video, filename=video.name)
        read_existing(item)
        item.values = {"title": "New title"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        history = History(self.folder / "history")
        apply_item(item, backup_folder=self.recovery)
        history.record("Applied 1 file", [item.undo_log])
        before = media_digest(video)
        with patch("mediaflo.inplace.shutil.copy2", side_effect=AssertionError("copied")):
            _, problems = history.undo(history.batches()[-1]["id"])
        self.assertEqual(problems, [])
        self.assertNotIn("\xa9nam", MP4(video).tags)
        self.assertEqual(media_digest(video), before)


if __name__ == "__main__":
    unittest.main()

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import hashlib
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mutagen.mp4 import MP4

from mediaflo.core import Item, apply_item, apply_steps, change_summary, plan_apply, read_existing
from mediaflo.history import History
from mediaflo.inplace import (DoesNotFit, NoRoom, RegionBackup, fast_start, make_fast_start, recover_interrupted, shift_chunk_offsets,
                              top_level_atoms, write_in_place, write_tags_safely)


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
        with patch("mediaflo.inplace.copy_file", side_effect=AssertionError("copied")):
            write_in_place(video, self.set_title("A long new title " * 20), self.recovery).discard()
        self.assertEqual(MP4(video).tags["\xa9nam"], ["A long new title " * 20])
        self.assertEqual(media_digest(video), before)
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_faststart_tags_that_do_not_fit_move_moov_to_the_end_without_copying(self):
        video = self.make_video("movie.mp4", faststart=True)
        original, before = video.read_bytes(), media_digest(video)
        with patch("mediaflo.inplace.copy_file", side_effect=AssertionError("copied")):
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
        with patch("mediaflo.inplace.copy_file", side_effect=AssertionError("copied")):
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
        video = self.make_video("movie.mp4", faststart=True)
        before = media_digest(video)
        item = Item(path=video, filename="Movie (2021).mp4")
        read_existing(item)
        item.values = {"title": "Movie"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        with patch("mediaflo.fileops.copy_file", side_effect=AssertionError("copied")):
            apply_item(item, backup_folder=self.recovery)
        target = self.folder / "Movie (2021).mp4"
        self.assertFalse(video.exists())
        self.assertEqual(MP4(target).tags["\xa9nam"], ["Movie"])
        self.assertEqual(media_digest(target), before)
        self.assertEqual(list(self.recovery.iterdir()), [])

    def test_a_file_that_is_not_fast_start_is_tagged_in_place_when_fast_start_is_off(self):
        video = self.make_video("movie.mp4")
        before = media_digest(video)
        item = Item(path=video, filename=video.name)
        read_existing(item)
        item.values = {"title": "Movie"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        with patch("mediaflo.fileops.copy_file", side_effect=AssertionError("copied")), \
             patch("mediaflo.core.write_fast_start", side_effect=AssertionError("rewritten")):
            apply_item(item, backup_folder=self.recovery, fast_start=False)
        self.assertEqual(MP4(video).tags["\xa9nam"], ["Movie"])
        self.assertFalse(moov_first(video))
        self.assertEqual(media_digest(video), before)

    def test_a_failed_rename_puts_the_tags_back(self):
        video = self.make_video("movie.mp4", faststart=True)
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
        with patch("mediaflo.inplace.copy_file", side_effect=AssertionError("copied")):
            _, problems = history.undo(history.batches()[-1]["id"])
        self.assertEqual(problems, [])
        self.assertNotIn("\xa9nam", MP4(video).tags)
        self.assertEqual(media_digest(video), before)



def packets(path):
    """A hash of every audio and video packet, which must come out the same whatever the boxes around them."""
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-map", "0", "-c", "copy", "-f", "md5", "-"],
                          capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class FastStartTests(InPlaceTests.__bases__[0]):
    setUp = InPlaceTests.setUp
    make_video = InPlaceTests.make_video
    set_title = InPlaceTests.set_title

    def make_item(self, video, filename=None, **values):
        item = Item(path=video, filename=filename or video.name)
        read_existing(item)
        item.values = values or {"title": "Movie"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        return item

    def test_fast_start_is_told_from_the_order_of_the_boxes(self):
        self.assertTrue(fast_start(self.make_video("front.mp4", faststart=True)))
        self.assertFalse(fast_start(self.make_video("end.mp4")))
        (self.folder / "clip.mkv").write_bytes(b"")
        self.assertIsNone(fast_start(self.folder / "clip.mkv"))

    def test_a_file_with_its_index_at_the_end_is_written_again_with_it_first(self):
        video = self.make_video("movie.mp4")
        before = packets(video)
        item = self.make_item(video, "Movie (2021).mp4")
        apply_item(item, backup_folder=self.recovery)
        target = self.folder / "Movie (2021).mp4"
        self.assertTrue(fast_start(target))
        self.assertEqual(MP4(target).tags["\xa9nam"], ["Movie"])
        self.assertEqual(packets(target), before)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(target), "-f", "null", "-"], check=True)

    def test_a_fast_start_file_whose_tags_outgrow_their_room_stays_fast_start(self):
        video = self.make_video("movie.mp4", faststart=True)
        before = packets(video)
        item = self.make_item(video, description="A long plot summary. " * 20000)
        apply_item(item, backup_folder=self.recovery)
        self.assertTrue(fast_start(video))
        self.assertEqual(MP4(video).tags["ldes"], [("A long plot summary. " * 20000).strip()])
        self.assertEqual(packets(video), before)

    def test_without_fast_start_tags_that_outgrow_their_room_move_the_index_to_the_end_in_place(self):
        video = self.make_video("movie.mp4", faststart=True)
        item = self.make_item(video, description="A long plot summary. " * 20000)
        apply_item(item, backup_folder=self.recovery, fast_start=False)
        self.assertFalse(fast_start(video))

    def test_copying_rather_than_writing_in_place_also_makes_it_fast_start(self):
        video = self.make_video("movie.mp4")
        before = packets(video)
        apply_item(self.make_item(video))
        self.assertTrue(fast_start(video))
        self.assertEqual(packets(video), before)

    def test_a_file_tagged_before_is_seen_to_be_fast_start_once_it_is_made_so(self):
        # Tagged in place with its index at the end and room left for tags, as before fast start was kept, then made
        # fast start: the size and modification time come out the same, and the new state must still be seen.
        video = self.make_video("movie.mp4")
        apply_item(self.make_item(video), backup_folder=self.recovery, fast_start=False)
        size = video.stat().st_size
        self.assertFalse(fast_start(video))
        modified = video.stat().st_mtime_ns
        apply_item(self.make_item(video, title="Movie"), backup_folder=self.recovery)
        self.assertEqual(video.stat().st_mtime_ns, modified)
        self.assertLessEqual(abs(video.stat().st_size - size), 8)
        self.assertTrue(fast_start(video))

    def test_applying_says_when_a_file_will_be_made_fast_start(self):
        item = self.make_item(self.make_video("movie.mp4"))
        steps = [kind for kind, _, _ in apply_steps(item, plan_apply(item))]
        self.assertIn("faststart", steps)
        self.assertIn("Rewritten as fast start", change_summary(apply_steps(item, plan_apply(item))))
        self.assertNotIn("faststart", [kind for kind, _, _ in apply_steps(item, plan_apply(item, fast_start=False))])
        quick = self.make_item(self.make_video("quick.mp4", faststart=True))
        self.assertNotIn("faststart", [kind for kind, _, _ in apply_steps(quick, plan_apply(quick))])

    def test_undo_keeps_a_file_fast_start(self):
        video = self.make_video("movie.mp4")
        item = self.make_item(video, title="New title")
        history = History(self.folder / "history")
        apply_item(item, backup_folder=self.recovery)
        history.record("Applied 1 file", [item.undo_log])
        _, problems = history.undo(history.batches()[-1]["id"])
        self.assertEqual(problems, [])
        self.assertNotIn("\xa9nam", MP4(video).tags)
        self.assertTrue(fast_start(video))

    def test_the_list_says_what_the_file_will_be_once_applied(self):
        from mediaflo.ui_helpers import fast_start_state

        item = self.make_item(self.make_video("movie.mp4"))
        self.assertEqual(fast_start_state(item, True)[1], "Becomes fast start")
        self.assertEqual(fast_start_state(item, False)[1], "Not fast start")
        item.status = "Done"
        self.assertEqual(fast_start_state(item, True)[1], "Not fast start")
        self.assertEqual(fast_start_state(self.make_item(self.make_video("quick.mp4", faststart=True)), True)[1], "Fast start")

    def empty_space_in_front(self, video, amount):
        """Put `amount` bytes of empty space between the file type box and the moov, moving the chunk offsets with it."""
        atoms = top_level_atoms(video)
        data = video.read_bytes()
        ftyp = next(atom for atom in atoms if atom[0] == b"ftyp")
        moov = next(atom for atom in atoms if atom[0] == b"moov")
        self.assertEqual(moov[1], ftyp[1] + ftyp[2])
        free = struct.pack(">I4s", amount, b"free") + bytes(amount - 8)
        moved = shift_chunk_offsets(data[moov[1]:moov[1] + moov[2]], amount)
        video.write_bytes(data[:moov[1]] + free + moved + data[moov[1] + moov[2]:])

    def test_an_index_behind_empty_space_is_not_fast_start_and_is_put_straight_after_the_file_type(self):
        # As a file tagged in place before, whose old index was left as empty space in front, then made fast start.
        video = self.make_video("movie.mp4", faststart=True)
        before = packets(video)
        self.empty_space_in_front(video, 5 * 1024 * 1024)
        self.assertEqual(packets(video), before)
        self.assertFalse(fast_start(video))
        self.assertTrue(make_fast_start(video))
        self.assertEqual([name for name, _, _ in top_level_atoms(video)][:2], [b"ftyp", b"moov"])
        self.assertTrue(fast_start(video))
        self.assertEqual(packets(video), before)

    def test_tags_that_outgrew_the_front_then_made_fast_start_leave_no_empty_space_in_front(self):
        video = self.make_video("movie.mp4", faststart=True)
        before = packets(video)
        apply_item(self.make_item(video, description="A long plot summary. " * 20000), backup_folder=self.recovery, fast_start=False)
        self.assertEqual([name for name, _, _ in top_level_atoms(video)][-1], b"moov")
        apply_item(self.make_item(video, title="Movie"), backup_folder=self.recovery)
        names = [name for name, _, _ in top_level_atoms(video)]
        self.assertEqual(names[:2], [b"ftyp", b"moov"])
        self.assertNotIn(b"free", names[:names.index(b"mdat")])
        self.assertEqual(packets(video), before)

    def test_a_file_can_be_made_fast_start_with_nothing_else_changed(self):
        video = self.make_video("movie.mp4")
        apply_item(self.make_item(video, title="Kept"), backup_folder=self.recovery, fast_start=False)
        before, modified = packets(video), video.stat().st_mtime_ns
        self.assertTrue(make_fast_start(video))
        self.assertTrue(fast_start(video))
        self.assertEqual(packets(video), before)
        self.assertEqual(MP4(video).tags["\xa9nam"], ["Kept"])
        self.assertEqual(video.stat().st_mtime_ns, modified)
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith(".mediaflo-")], [])
        self.assertFalse(make_fast_start(video))

    def test_making_a_file_fast_start_needs_room_for_its_copy_and_writes_nothing_without_it(self):
        from collections import namedtuple

        video = self.make_video("movie.mp4")
        original = video.read_bytes()
        usage = namedtuple("usage", "total used free")
        with patch("mediaflo.inplace.shutil.disk_usage", return_value=usage(10, 10, 0)), self.assertRaises(NoRoom):
            make_fast_start(video)
        self.assertEqual(video.read_bytes(), original)

    def test_the_command_line_makes_the_files_in_a_folder_fast_start(self):
        import io

        from mediaflo import cli

        slow, quick = self.make_video("slow.mp4"), self.make_video("quick.mp4", faststart=True)
        output = io.StringIO()
        with patch("sys.stdout", output):
            self.assertEqual(cli.main(["fast-start", "--dry-run", str(self.folder)]), 0)
        self.assertIn(str(slow), output.getvalue())
        self.assertNotIn(str(quick), output.getvalue())
        self.assertFalse(fast_start(slow))
        with patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["fast-start", str(self.folder)]), 0)
        self.assertTrue(fast_start(slow))

    def test_the_window_makes_the_selected_files_fast_start_without_a_match(self):
        import os
        import time

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings, QThreadPool
        from PySide6.QtWidgets import QApplication

        from mediaflo.queue_table import BADGE_ROLE
        from mediaflo.ui import MainWindow

        app = QApplication.instance() or QApplication([])
        slow = self.make_video("slow.mp4")
        settings = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        with patch("mediaflo.ui.QSettings", return_value=settings):
            window = MainWindow()
        self.addCleanup(window.close)
        window.add_paths([str(slow)])
        for _ in range(300):
            app.processEvents()
            if window.items and not window.busy:
                break
            time.sleep(0.01)
        window.table.selectAll()
        self.assertFalse(window.items[0].matched)
        window.make_fast_start()
        for _ in range(500):
            QThreadPool.globalInstance().waitForDone(20)
            app.processEvents()
            if not window.jobs.active:
                break
        self.assertTrue(fast_start(slow))
        self.assertEqual(window.table.item(0, 2).data(BADGE_ROLE), "ready")

    def test_the_list_shows_a_bolt_beside_the_new_name_without_changing_the_status(self):
        import os
        import time

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication

        from mediaflo.queue_table import BADGE_ROLE, PILL_ROLE
        from mediaflo.ui import MainWindow

        app = QApplication.instance() or QApplication([])
        self.make_video("quick.mp4", faststart=True)
        self.make_video("slow.mp4")
        settings = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        with patch("mediaflo.ui.QSettings", return_value=settings):
            window = MainWindow()
        self.addCleanup(window.close)
        window.add_paths([str(self.folder / "quick.mp4"), str(self.folder / "slow.mp4")])
        for _ in range(300):
            app.processEvents()
            if window.items and not window.busy:
                break
            time.sleep(0.01)
        rows = {window.table.item(row, 1).text(): row for row in range(window.table.rowCount())}
        self.assertEqual(window.table.item(rows["quick.mp4"], 2).data(BADGE_ROLE), "ready")
        self.assertEqual(window.table.item(rows["slow.mp4"], 2).data(BADGE_ROLE), "rename")
        self.assertEqual({window.table.item(row, 4).data(PILL_ROLE)[0] for row in rows.values()}, {"muted"})


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class WithoutEmbeddingTests(unittest.TestCase):
    """What applying writes, when tags and artwork go only in the .nfo file and images beside the video."""
    setUp = InPlaceTests.setUp
    make_video = InPlaceTests.make_video
    make_item = FastStartTests.make_item

    def jpeg(self):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QColor, QGuiApplication, QImage
        QGuiApplication.instance() or QGuiApplication([])
        image = QImage(8, 12, QImage.Format.Format_RGB32)
        image.fill(QColor("#336699"))
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "JPG")
        return bytes(data)

    def test_the_video_is_only_renamed_and_its_details_go_beside_it(self):
        video = self.make_video("movie.mp4", faststart=True)
        original = video.read_bytes()
        item = self.make_item(video, "Movie (2021).mp4", title="Movie", description="A plot.")
        item.tmdb_artwork = self.jpeg()
        plan = plan_apply(item, sidecar=True, embed=False)
        kinds = [kind for kind, _, _ in apply_steps(item, plan, nfo=True)]
        self.assertIn("unembedded", kinds)
        self.assertNotIn("tags", kinds)
        self.assertNotIn("artwork", kinds)
        with patch("mediaflo.core.write_in_place", side_effect=AssertionError("written")), \
             patch("mediaflo.core.write_mp4_tags", side_effect=AssertionError("written")):
            apply_item(item, sidecar=True, nfo=True, backup_folder=self.recovery, embed=False)
        target = self.folder / "Movie (2021).mp4"
        self.assertEqual(target.read_bytes(), original)
        self.assertIn("<plot>A plot.</plot>", target.with_suffix(".nfo").read_text(encoding="utf-8"))
        self.assertTrue(plan.sidecar_path.is_file())
        # Undo has no tags to put back, and removes the .nfo file and image it made.
        self.assertIsNone(item.undo_log["tags"])
        self.assertEqual(sorted(item.undo_log["created"]), sorted([str(plan.sidecar_path), str(target.with_suffix(".nfo"))]))

    def test_an_mp4_that_isnt_fast_start_is_made_so_with_its_tags_as_they_were(self):
        video = self.make_video("movie.mp4")
        write_tags_safely(video, InPlaceTests.set_title("The old title"), keep_fast_start=False)
        self.assertFalse(fast_start(video))
        before = packets(video)
        item = self.make_item(video, "Movie (2021).mp4", title="A new title")
        apply_item(item, nfo=True, backup_folder=self.recovery, embed=False)
        target = self.folder / "Movie (2021).mp4"
        self.assertTrue(fast_start(target))
        self.assertEqual(MP4(target).tags["\xa9nam"], ["The old title"])
        self.assertEqual(packets(target), before)
        self.assertIn("<title>A new title</title>", target.with_suffix(".nfo").read_text(encoding="utf-8"))

    def test_without_fast_start_it_isnt_touched_at_all(self):
        video = self.make_video("movie.mp4")
        original = video.read_bytes()
        item = self.make_item(video, title="A new title")
        apply_item(item, nfo=True, backup_folder=self.recovery, fast_start=False, embed=False)
        self.assertEqual(video.read_bytes(), original)

    def test_an_mkv_isnt_tagged(self):
        video = self.make_video("movie.mp4")
        mkv = self.folder / "movie.mkv"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-c", "copy", "-y", str(mkv)], check=True)
        original = mkv.read_bytes()
        item = Item(path=mkv, filename="Movie (2021).mkv")
        item.values, item.matched = {"title": "Movie"}, True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        with patch("mediaflo.core.write_mkv_item", side_effect=AssertionError("tagged")):
            apply_item(item, nfo=True, backup_folder=self.recovery, embed=False)
        self.assertEqual((self.folder / "Movie (2021).mkv").read_bytes(), original)

    def test_the_queue_doesnt_call_it_tags_only(self):
        from mediaflo.core import pending_change
        video = self.make_video("movie.mp4", faststart=True)
        item = self.make_item(video, title="A new title")
        self.assertEqual(pending_change(item, video, []), "tags")
        self.assertEqual(pending_change(item, video, [], embed=False), "")

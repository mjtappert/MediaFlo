from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import ntpath
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediaflo.fileops import add_name, copy_file, move_file, same_drive


class MoveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = self.folder / "source.mp4"
        self.source.write_bytes(b"video")

    def test_move_uses_a_hard_link_when_it_can(self):
        target = self.folder / "target.mp4"
        move_file(self.source, target)
        self.assertFalse(self.source.exists())
        self.assertEqual(target.read_bytes(), b"video")

    def test_move_renames_where_hard_links_are_not_supported(self):
        target = self.folder / "target.mp4"
        with patch("mediaflo.fileops.os.link", side_effect=OSError("not supported")), \
             patch("mediaflo.fileops.copy_file", side_effect=AssertionError("copied")):
            move_file(self.source, target)
        self.assertFalse(self.source.exists())
        self.assertEqual(target.read_bytes(), b"video")

    def test_move_to_another_drive_copies_then_removes_the_original(self):
        target = self.folder / "Other" / "target.mp4"
        target.parent.mkdir()
        real_link = os.link

        def link(source, dest, **kwargs):
            if Path(source) == self.source:
                raise OSError("cross-device link")
            return real_link(source, dest, **kwargs)

        with patch("mediaflo.fileops.os.link", side_effect=link), patch("mediaflo.fileops.same_drive", return_value=False):
            move_file(self.source, target)
        self.assertFalse(self.source.exists())
        self.assertEqual(target.read_bytes(), b"video")
        self.assertEqual([path.name for path in target.parent.iterdir()], ["target.mp4"])

    def test_two_shares_on_one_nas_volume_are_different_drives_on_windows(self):
        # Windows gives every shared folder on one NAS volume the same device, yet refuses to rename between them.
        one_volume = os.stat_result((0, 0, 7, 0, 0, 0, 0, 0, 0, 0))
        with patch("mediaflo.fileops.os.name", "nt"), patch("mediaflo.fileops.os.path", ntpath), \
             patch("mediaflo.fileops.os.stat", return_value=one_volume):
            self.assertFalse(same_drive(r"V:\Movies\poster.jpg", r"A:\Movies"))
            self.assertFalse(same_drive(r"\\nas\video\poster.jpg", r"\\nas\anime"))
            self.assertTrue(same_drive(r"V:\Movies\poster.jpg", r"v:\Other"))

    def test_a_move_to_another_drive_reports_its_progress_but_one_on_the_same_drive_does_not(self):
        self.source.write_bytes(os.urandom(5 * 1024 * 1024))
        data = self.source.read_bytes()
        target = self.folder / "Other" / "target.mp4"
        target.parent.mkdir()
        reports = []
        with patch("mediaflo.fileops.os.link", side_effect=OSError("cross-device link")), \
             patch("mediaflo.fileops.same_drive", return_value=False), patch("mediaflo.fileops.CHUNK", 2 * 1024 * 1024):
            move_file(self.source, target, lambda copied, size: reports.append((copied, size)))
        size = len(data)
        self.assertEqual((reports[0], reports[-1]), ((0, size), (size, size)))
        self.assertGreaterEqual(len(reports), 4)
        self.assertEqual(reports, sorted(reports))
        self.assertEqual(target.read_bytes(), data)
        self.assertFalse(self.source.exists())
        reports.clear()
        moved = self.folder / "moved.mp4"
        move_file(target, moved, lambda copied, size: reports.append((copied, size)))
        self.assertEqual(reports, [])

    def test_a_copy_reads_and_writes_where_the_system_cannot_copy_it_directly(self):
        self.source.write_bytes(b"video" * 1000)
        os.utime(self.source, (1_000_000_000, 1_000_000_000))
        target = self.folder / "copy.mp4"
        reports = []
        with patch("mediaflo.fileops.os.copy_file_range", side_effect=OSError("cross-device"), create=True):
            copy_file(self.source, target, lambda copied, size: reports.append(copied))
        self.assertEqual(target.read_bytes(), b"video" * 1000)
        self.assertEqual(reports[-1], 5000)
        self.assertEqual(target.stat().st_mtime, 1_000_000_000)

    def test_a_copy_to_a_share_that_hides_dot_files_is_not_refused(self):
        # Windows refuses to recreate an existing hidden file, and shares such as Synology's hide every dot file, so the
        # temporary file made beside the target must be written without being created again.
        target = self.folder / "Other" / "target.mp4"
        target.parent.mkdir()
        self.source.chmod(0o444)
        real_open = os.open

        def hidden_open(path, flags, *args):
            if Path(path).name.startswith(".mediaflo-") and flags & os.O_CREAT and flags & os.O_TRUNC:
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, flags, *args)

        with patch("mediaflo.fileops.os.link", side_effect=OSError("cross-device link")), \
             patch("mediaflo.fileops.same_drive", return_value=False), patch("os.open", hidden_open):
            copy_file(self.source, self.folder / "Other" / ".mediaflo-copy.mp4", lambda *_: None)
            self.assertTrue(os.access(self.folder / "Other" / ".mediaflo-copy.mp4", os.W_OK))
            (self.folder / "Other" / ".mediaflo-copy.mp4").unlink()
            move_file(self.source, target, lambda *_: None)
        self.assertEqual(target.read_bytes(), b"video")
        self.assertFalse(self.source.exists())

    def test_a_copy_held_open_for_a_moment_by_another_program_is_written(self):
        # On Windows a scanner or NAS indexer holding a new file makes opening it fail with "Permission denied".
        temp = self.folder / ".mediaflo-copy.mp4"
        real_open, refusals = os.open, []

        def busy_open(path, flags, *args):
            if Path(path) == temp and len(refusals) < 2:
                refusals.append(path)
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, flags, *args)

        with patch("mediaflo.fileops.RETRY_DELAYS", (0, 0, 0)), patch("mediaflo.fileops.time.sleep"), \
             patch("mediaflo.fileops.os.open", busy_open):
            copy_file(self.source, temp)
        self.assertEqual(len(refusals), 2)
        self.assertEqual(temp.read_bytes(), b"video")

    def test_nothing_is_replaced_and_the_source_is_kept(self):
        target = self.folder / "target.mp4"
        target.write_bytes(b"existing")
        for function in (move_file, add_name):
            with self.subTest(function=function.__name__), self.assertRaises(FileExistsError):
                function(self.source, target)
            self.assertEqual(target.read_bytes(), b"existing")
            self.assertEqual(self.source.read_bytes(), b"video")

    def test_a_copy_is_removed_if_the_original_cannot_be_deleted(self):
        target = self.folder / "target.mp4"
        real_unlink = Path.unlink

        def unlink(path, *args, **kwargs):
            if path == self.source:
                raise OSError("permission denied")
            return real_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", unlink), self.assertRaises(OSError):
            move_file(self.source, target)
        self.assertTrue(self.source.exists())
        self.assertFalse(target.exists())

    def test_add_name_keeps_the_source_and_reports_a_copy(self):
        target = self.folder / "copy.srt"
        self.assertTrue(add_name(self.source, self.folder / "link.srt"))
        with patch("mediaflo.fileops.os.link", side_effect=OSError("not supported")):
            self.assertFalse(add_name(self.source, target))
        self.assertTrue(self.source.exists())
        self.assertEqual(target.read_bytes(), b"video")


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediaflo.fileops import add_name, move_file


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
             patch("mediaflo.fileops.shutil.copy2", side_effect=AssertionError("copied")):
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

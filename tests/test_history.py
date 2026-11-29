import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from mutagen.mp4 import MP4

from mediaflo.core import apply_item, guess, read_existing
from mediaflo.history import History


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class UndoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name) / "library"
        self.folder.mkdir()
        self.history = History(Path(directory.name) / "history")

    def make_video(self, name, title):
        path = self.folder / name
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1",
                        "-c:v", "mpeg4", "-y", str(path)], check=True)
        tags = MP4(path)
        if tags.tags is None:
            tags.add_tags()
        tags.tags["\xa9nam"] = [title]
        tags.save()
        return path

    def test_applying_then_undoing_restores_the_name_and_tags(self):
        video = self.make_video("dune.mp4", "Old title")
        subtitle = self.folder / "dune.en.srt"
        subtitle.write_text("subtitle")
        item = guess(video)
        read_existing(item)
        item.values = {"title": "Dune", "date": "2021-10-22"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.filename = "Dune (2021).mp4"
        apply_item(item, subtitles=True)
        self.assertTrue((self.folder / "Dune (2021).mp4").exists())
        self.assertTrue((self.folder / "Dune (2021).en.srt").exists())
        self.history.record("Applied 1 file(s)", [item.undo_log])

        description, problems = self.history.undo_last()
        self.assertEqual(problems, [])
        self.assertEqual(description, "Applied 1 file(s)")
        self.assertTrue(video.exists())
        self.assertTrue(subtitle.exists())
        self.assertFalse((self.folder / "Dune (2021).mp4").exists())
        self.assertEqual(MP4(video).tags["\xa9nam"], ["Old title"])
        self.assertEqual(self.history.batches(), [])

    def test_undo_removes_files_the_apply_created(self):
        video = self.make_video("show.mp4", "Pilot")
        item = guess(video)
        read_existing(item)
        item.values = {"title": "Pilot", "series": "Show", "date": "2020-01-02"}
        item.kind, item.query, item.season, item.episode = "tv", "Show", 1, 1
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.filename = "Show - S01E01 - Pilot.mp4"
        apply_item(item, nfo=True)
        nfo = self.folder / "Show - S01E01 - Pilot.nfo"
        self.assertTrue(nfo.exists())
        self.history.record("Applied 1 file(s)", [item.undo_log])
        self.history.undo_last()
        self.assertFalse(nfo.exists())

    def apply_with_artwork(self, video):
        item = guess(video)
        read_existing(item)
        item.values = {"title": "Dune", "date": "2021-10-22"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.filename = "Dune (2021).mp4"
        item.tmdb_artwork, item.tmdb_artwork_type = b"\x89PNG\r\n\x1a\n" + b"0" * 32, "png"
        apply_item(item, sidecar=True)
        self.history.record("Applied 1 file(s)", [item.undo_log])

    def test_undo_removes_the_sidecar_the_apply_created(self):
        self.apply_with_artwork(self.make_video("dune.mp4", "Old title"))
        sidecar = self.folder / "Dune (2021).png"
        self.assertTrue(sidecar.exists())
        self.history.undo_last()
        self.assertFalse(sidecar.exists())

    def test_undo_restores_a_sidecar_the_apply_overwrote(self):
        sidecar = self.folder / "Dune (2021).png"
        sidecar.write_bytes(b"older artwork")
        self.apply_with_artwork(self.make_video("dune.mp4", "Old title"))
        self.assertNotEqual(sidecar.read_bytes(), b"older artwork")
        self.history.undo_last()
        self.assertEqual(sidecar.read_bytes(), b"older artwork")

    def test_batch_renames_can_be_undone(self):
        original = self.folder / "old name.mp4"
        original.touch()
        self.history.record("Renamed 1 file(s)", [{"original": str(original), "current": str(self.folder / "new name.mp4"),
                                                  "renames": [[str(original), str(self.folder / "new name.mp4")]], "created": [],
                                                  "tags": None, "had_artwork": False, "artwork": None}])
        (self.folder / "old name.mp4").rename(self.folder / "new name.mp4")
        _, problems = self.history.undo_last()
        self.assertEqual(problems, [])
        self.assertTrue(original.exists())

    def test_only_the_last_twenty_batches_are_kept(self):
        for number in range(22):
            self.history.record(f"batch {number}", [{"original": "a", "current": "b", "renames": [], "created": [],
                                                    "tags": None, "had_artwork": False, "artwork": None}])
        self.assertEqual(len(self.history.batches()), 20)
        self.assertEqual(self.history.batches()[0]["description"], "batch 2")

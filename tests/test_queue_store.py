from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediaflo.core import Item
from mediaflo.queue_store import QueueStore


class QueueStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.store = QueueStore(self.folder / "queue")

    def video(self, name):
        path = self.folder / name
        path.touch()
        return path

    def test_items_round_trip_with_matches_edits_and_artwork(self):
        item = Item(path=self.video("Show - S01E02.mp4"), kind="tv", query="Show", season=1, episode=2, filename="Show - S01E02 - Pilot.mp4")
        item.values = {"title": "Pilot", "series": "Show"}
        item.locks = {"genre"}
        item.companions = [str(self.folder / "Show - S01E02.en.srt")]
        item.labels = ("1080p", " [H265]")
        item.media = {"resolution": "1080p", "codec": "H265", "hdr": "", "audio": "AAC", "channels": "2.0"}
        item.matched, item.match_signature, item.match_source, item.match_confidence = True, ("tv", "Show", 1, 2), "tmdb", "close"
        item.tmdb_id, item.status, item.selected = 42, "Ready for review", False
        item.custom_artwork, item.custom_artwork_type, item.artwork_choice = b"\x89PNGimage", "png", "custom"
        self.store.save([item])
        with patch("mediaflo.queue_store.read_existing"):
            restored, missing = self.store.load()
        self.assertEqual(missing, [])
        self.assertEqual(len(restored), 1)
        loaded = restored[0]
        self.assertEqual((loaded.kind, loaded.query, loaded.season, loaded.episode, loaded.filename),
                         ("tv", "Show", 1, 2, "Show - S01E02 - Pilot.mp4"))
        self.assertEqual(loaded.values, {"title": "Pilot", "series": "Show"})
        self.assertEqual(loaded.locks, {"genre"})
        self.assertEqual(loaded.companions, item.companions)
        self.assertEqual(loaded.labels, ("1080p", " [H265]"))
        self.assertEqual(loaded.media, item.media)
        self.assertEqual(loaded.match_signature, ("tv", "Show", 1, 2))
        self.assertEqual((loaded.tmdb_id, loaded.match_source, loaded.match_confidence, loaded.selected), (42, "tmdb", "close", False))
        self.assertEqual((loaded.custom_artwork, loaded.artwork_choice), (b"\x89PNGimage", "custom"))
        self.assertIsNone(loaded.tmdb_artwork)

    def test_moved_or_unreadable_files_are_left_out(self):
        kept, gone, broken = self.video("Kept.mp4"), self.folder / "Gone.mp4", self.video("Broken.mp4")
        self.store.save([Item(path=kept), Item(path=gone), Item(path=broken)])

        def read(item):
            if item.path == broken:
                raise ValueError("not an MP4")

        with patch("mediaflo.queue_store.read_existing", side_effect=read):
            restored, missing = self.store.load()
        self.assertEqual([item.path for item in restored], [kept])
        self.assertEqual(missing, [str(gone), str(broken)])

    def test_artwork_is_stored_once_and_unused_images_are_removed(self):
        first, second = Item(path=self.video("A.mp4")), Item(path=self.video("B.mp4"))
        first.tmdb_artwork = second.tmdb_artwork = b"same image"
        self.store.save([first, second])
        self.assertEqual(len(list(self.store.artwork_dir.glob("*.bin"))), 1)
        self.store.save([Item(path=first.path)])
        self.assertEqual(list(self.store.artwork_dir.glob("*.bin")), [])

    def test_a_missing_or_damaged_file_restores_nothing(self):
        self.assertEqual(self.store.load(), ([], []))
        self.store.root.mkdir(parents=True)
        self.store.file.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.store.load(), ([], []))
        self.store.file.write_text(json.dumps({"not": "a list"}), encoding="utf-8")
        self.assertEqual(self.store.load(), ([], []))

    def test_clear_removes_the_saved_list_and_artwork(self):
        item = Item(path=self.video("A.mp4"))
        item.tmdb_artwork = b"image"
        self.store.save([item])
        self.store.clear()
        self.assertFalse(self.store.file.exists())
        self.assertEqual(list(self.store.artwork_dir.glob("*.bin")), [])


if __name__ == "__main__":
    unittest.main()

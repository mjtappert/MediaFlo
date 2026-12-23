from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mutagen.mp4 import MP4, MP4FreeForm

from datetime import datetime, timedelta

from mediaflo.core import RATING_ATOM, VIEWER_SCORE_ATOM, apply_item, describe_apply, guess, plan_apply, read_existing
from mediaflo.credits import MOVIE_INFO_ATOM
from mediaflo.history import History, Retention, blocked_by, undo_steps


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class UndoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name) / "library"
        self.folder.mkdir()
        self.history = History(Path(directory.name) / "history")

    def undo_latest(self):
        return self.history.undo(self.history.batches()[-1]["id"])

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

        description, problems = self.undo_latest()
        self.assertEqual(problems, [])
        self.assertEqual(description, "Applied 1 file(s)")
        self.assertTrue(video.exists())
        self.assertTrue(subtitle.exists())
        self.assertFalse((self.folder / "Dune (2021).mp4").exists())
        self.assertEqual(MP4(video).tags["\xa9nam"], ["Old title"])
        self.assertEqual(self.history.batches(), [])

    def test_content_rating_is_written_kept_and_undone_with_its_rating_system(self):
        video = self.make_video("dune.mp4", "Old title")
        tags = MP4(video)
        tags.tags[RATING_ATOM] = [MP4FreeForm(b"uk-movie|12A|225|")]
        tags.save()
        item = guess(video)
        read_existing(item)
        self.assertEqual(item.existing["content_rating"], "12A")

        item.values = {**item.existing, "title": "Dune", "content_rating": "PG-13", "content_rating_country": "US"}
        item.locks = {"content_rating"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.filename = video.name
        apply_item(item)
        self.assertEqual(bytes(MP4(video).tags[RATING_ATOM][0]), b"uk-movie|12A|225|")

        read_existing(item)
        item.locks = set()
        apply_item(item)
        self.assertEqual(bytes(MP4(video).tags[RATING_ATOM][0]), b"mpaa|PG-13|300|")
        self.history.record("Applied 1 file(s)", [item.undo_log])

        self.assertEqual(self.undo_latest()[1], [])
        self.assertEqual(bytes(MP4(video).tags[RATING_ATOM][0]), b"uk-movie|12A|225|")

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
        self.undo_latest()
        self.assertFalse(nfo.exists())

    def test_mp4_credits_preserve_locked_fields_and_other_movie_info_and_undo(self):
        video = self.make_video("show.mp4", "Old title")
        original = {"directors": [{"name": "Original Director"}], "cast": [{"name": "Actor", "role": "Lead"}],
                    "screenwriters": [{"name": "Writer"}]}
        raw = plistlib.dumps(original, fmt=plistlib.FMT_BINARY)
        tags = MP4(video)
        tags.tags[MOVIE_INFO_ATOM] = [MP4FreeForm(raw, dataformat=0)]
        tags.save()
        item = guess(video)
        read_existing(item)
        self.assertEqual(item.existing["directors"], "Original Director")
        item.locks = {"directors"}
        item.values = {"directors": "New Director", "cast": "Actor; Guest", "producers": "Producer",
                       "studio": "Studio", "network": "Network", "viewer_score": "8.4"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.filename = video.name
        apply_item(item)
        tags = MP4(video).tags
        self.assertEqual(tags["tvnn"], ["Network"])
        self.assertEqual(tags[VIEWER_SCORE_ATOM], [b"8.4"])
        self.assertEqual(plistlib.loads(tags[MOVIE_INFO_ATOM][0]), {
            **original, "cast": [{"name": "Actor", "role": "Lead"}, {"name": "Guest"}],
            "producers": [{"name": "Producer"}], "studio": "Studio",
        })
        self.history.record("Apply credits", [item.undo_log])
        self.assertEqual(self.undo_latest()[1], [])
        tags = MP4(video).tags
        self.assertNotIn(VIEWER_SCORE_ATOM, tags)
        restored = tags[MOVIE_INFO_ATOM][0]
        self.assertEqual((bytes(restored), restored.dataformat), (raw, 0))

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
        self.undo_latest()
        self.assertFalse(sidecar.exists())

    def test_undo_restores_a_sidecar_the_apply_overwrote(self):
        sidecar = self.folder / "Dune (2021).png"
        sidecar.write_bytes(b"older artwork")
        self.apply_with_artwork(self.make_video("dune.mp4", "Old title"))
        self.assertNotEqual(sidecar.read_bytes(), b"older artwork")
        self.undo_latest()
        self.assertEqual(sidecar.read_bytes(), b"older artwork")

    def test_batch_renames_can_be_undone(self):
        original = self.folder / "old name.mp4"
        original.touch()
        self.history.record("Renamed 1 file(s)", [{"original": str(original), "current": str(self.folder / "new name.mp4"),
                                                  "renames": [[str(original), str(self.folder / "new name.mp4")]], "created": [],
                                                  "tags": None, "had_artwork": False, "artwork": None}])
        (self.folder / "old name.mp4").rename(self.folder / "new name.mp4")
        _, problems = self.undo_latest()
        self.assertEqual(problems, [])
        self.assertTrue(original.exists())

    def test_track_changes_can_be_undone(self):
        video = self.folder / "movie.mp4"
        video.touch()
        self.history.record("Changed tracks of 1 file(s)", [{"original": str(video), "current": str(video), "renames": [], "created": [],
                                                            "tags": None, "had_artwork": False, "artwork": None,
                                                            "tracks": {1: {"language": "eng", "default": True}}}])
        with patch("mediaflo.audio_tracks.edit_tracks") as edit:
            _, problems = self.undo_latest()
        self.assertEqual(problems, [])
        edit.assert_called_once_with(video, {1: {"language": "eng", "default": True}})

    def test_track_order_changes_can_be_undone(self):
        video = self.folder / "movie.mkv"
        video.touch()
        self.history.record("Reordered tracks", [{"original": str(video), "current": str(video), "renames": [], "created": [],
                                                  "tags": None, "had_artwork": False, "artwork": None,
                                                  "track_order": [1, 2, 0]}])
        entry = self.history.batches()[0]["entries"][0]
        self.assertIn(("Put back the earlier order of its tracks", False), undo_steps(entry))
        with patch("mediaflo.audio_tracks.reorder_mkv_tracks") as reorder:
            _, problems = self.undo_latest()
        self.assertEqual(problems, [])
        reorder.assert_called_once_with(video, [1, 2, 0])

    def test_changes_are_kept_for_thirty_days_by_default(self):
        for number in range(12):
            self.history.record(f"batch {number}", [{"original": "a", "current": "b", "renames": [], "created": [],
                                                    "tags": None, "had_artwork": False, "artwork": None}])
        self.assertEqual(len(self.history.batches()), 12)
        batches = self.history.batches()
        for batch, days in zip(batches, (45, 31, 29)):
            batch["time"] = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        self.history._save(batches)
        self.assertEqual(self.history.prune(), 2)
        self.assertEqual(self.history.batches()[0]["description"], "batch 2")

    def record_rename(self, old, new):
        old.rename(new)
        self.history.record("Renamed 1 file(s)", [{"original": str(old), "current": str(new), "renames": [[str(old), str(new)]],
                                                  "created": [], "tags": None, "had_artwork": False, "artwork": None}])

    def test_an_older_change_can_be_undone_when_no_newer_change_touched_its_files(self):
        first = self.folder / "first.mp4"
        first.touch()
        second = self.folder / "second.mp4"
        second.touch()
        self.record_rename(first, self.folder / "first renamed.mp4")
        self.record_rename(second, self.folder / "second renamed.mp4")
        older = self.history.batches()[0]["id"]
        self.assertEqual(self.history.blockers(older), [])
        _, problems = self.history.undo(older)
        self.assertEqual(problems, [])
        self.assertTrue(first.exists())
        self.assertTrue((self.folder / "second renamed.mp4").exists())
        self.assertEqual(len(self.history.batches()), 1)

    def test_undo_waits_for_newer_changes_to_the_same_file(self):
        first = self.folder / "first.mp4"
        first.touch()
        self.record_rename(first, self.folder / "first renamed.mp4")
        self.record_rename(self.folder / "first renamed.mp4", self.folder / "first again.mp4")
        older, newer = [batch["id"] for batch in self.history.batches()]
        self.assertEqual([batch["id"] for batch in self.history.blockers(older)], [newer])
        self.assertEqual(self.history.blockers(newer), [])
        self.history.undo(newer)
        self.assertEqual(self.history.blockers(older), [])
        _, problems = self.history.undo(older)
        self.assertEqual(problems, [])
        self.assertTrue(first.exists())


class RetentionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.history = History(self.root / "history")

    def record(self, count, artwork=None):
        for number in range(count):
            self.history.record(f"batch {number}", [{"original": f"/a{number}", "current": f"/b{number}", "renames": [], "created": [],
                                                    "tags": {}, "had_artwork": bool(artwork), "artwork": artwork}])

    def test_a_count_keeps_the_newest_changes_and_their_artwork(self):
        self.history.retention = Retention("count", 3)
        self.record(5, artwork=b"x" * 1000)
        self.assertEqual([batch["description"] for batch in self.history.batches()], ["batch 2", "batch 3", "batch 4"])
        self.assertEqual(len(list((self.root / "history" / "artwork").glob("*.bin"))), 3)

    def test_a_size_keeps_the_newest_changes_that_fit_and_always_the_latest(self):
        self.record(4, artwork=b"x" * 400_000)
        changes, size = self.history.storage()
        self.assertEqual(changes, 4)
        self.assertGreater(size, 1_600_000)
        self.assertEqual(self.history.would_drop(Retention("size", 1)), 2)
        self.history.retention = Retention("size", 1)
        self.assertEqual(self.history.prune(), 2)
        self.assertEqual([batch["description"] for batch in self.history.batches()], ["batch 2", "batch 3"])
        self.history.retention = Retention("size", 0)
        self.history.prune()
        self.assertEqual([batch["description"] for batch in self.history.batches()], ["batch 3"])

    def test_days_keep_the_latest_change_even_when_it_is_old(self):
        self.record(2)
        batches = self.history.batches()
        for batch in batches:
            batch["time"] = "2020-01-01T10:00:00"
        self.history._save(batches)
        self.assertEqual(self.history.prune(), 1)
        self.assertEqual([batch["description"] for batch in self.history.batches()], ["batch 1"])

    def test_undo_steps_say_what_undoing_puts_back(self):
        folder = self.root / "files"
        folder.mkdir()
        (folder / "New.mp4").touch()
        (folder / "Taken.mp4").touch()
        (folder / "Old taken.mp4").touch()
        entry = {"original": str(folder / "Old.mp4"), "current": str(folder / "New.mp4"),
                 "renames": [[str(folder / "Old.mp4"), str(folder / "New.mp4")], [str(folder / "Old.en.srt"), str(folder / "Gone.en.srt")],
                             [str(folder / "Old taken.mp4"), str(folder / "Taken.mp4")], [str(folder / "Old.mp4"), str(self.root / "Moved.mp4")]],
                 "created": [str(folder / "New.nfo")], "replaced": [{"path": str(folder / "New.jpg"), "data_file": ""}],
                 "tags": {"title": "Old title", "date": "1999"}, "had_artwork": False}
        (self.root / "Moved.mp4").touch()
        steps = undo_steps(entry)
        self.assertEqual([text for text, _ in steps], [
            "Delete New.nfo, which this change created", "Put back the earlier New.jpg",
            "Put back its earlier tags: Title: Old title; Release date: 1999", "Remove its cover art, as it had none before",
            f"Move Moved.mp4 back to {folder}",
            "Rename Taken.mp4 back to Old taken.mp4 — that name is taken now, so this cannot be done",
            "Rename Gone.en.srt back to Old.en.srt — it is no longer there, so this cannot be done",
            "Rename New.mp4 back to Old.mp4"])
        self.assertEqual([problem for _, problem in steps], [False, False, False, False, False, True, True, False])
        self.assertEqual(undo_steps({"original": "/a", "renames": [], "created": [], "tags": None}), [("Nothing to put back", False)])
        self.assertEqual(undo_steps({"original": "/a", "renames": [], "created": [], "tags": None, "deleted": ["/b/Dune (2021).mkv"]}), [
            ("The earlier Dune (2021).mkv that this change replaced was deleted permanently and cannot be put back", True)])

    def test_a_change_waits_for_the_newest_later_change_to_the_same_files(self):
        def batch(name, time, path):
            return {"id": name, "time": time, "description": name, "entries": [{"original": path, "current": path, "renames": [], "created": [], "replaced": []}]}
        batches = [batch("first", "2026-11-01T10:00:00", "/a"), batch("other", "2026-11-02T10:00:00", "/b"),
                   batch("second", "2026-11-03T10:00:00", "/a"), batch("third", "2026-11-04T10:00:00", "/a")]
        blocked = blocked_by(batches)
        self.assertEqual({name: later["id"] for name, later in blocked.items()}, {"first": "third", "second": "third"})


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class PluginFieldUndoTests(unittest.TestCase):
    setUp, make_video, undo_latest = UndoTests.setUp, UndoTests.make_video, UndoTests.undo_latest

    def test_plugin_fields_are_embedded_read_back_and_undone(self):
        from mediaflo import custom_fields

        custom_fields.update("anibase", custom_fields.parse("AniBase", {"anibase_id": "AniBase ID"}))
        self.addCleanup(custom_fields.keep_sources, set())
        video = self.make_video("bebop.mp4", "Old title")
        item = guess(video)
        read_existing(item)
        item.values = {**item.existing, "title": "Asteroid Blues", "plugin:anibase:anibase_id": "23"}
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.filename = video.name
        self.assertIn("AniBase ID", "".join(describe_apply(item, plan_apply(item))))
        apply_item(item)
        self.assertEqual(bytes(MP4(video).tags["----:com.apple.iTunes:ANIBASE_ID"][0]), b"23")
        again = guess(video)
        read_existing(again)
        self.assertEqual(again.existing["plugin:anibase:anibase_id"], "23")
        self.history.record("Applied 1 file(s)", [item.undo_log])
        custom_fields.keep_sources(set())
        self.assertEqual(self.undo_latest()[1], [])
        self.assertNotIn("----:com.apple.iTunes:ANIBASE_ID", MP4(video).tags)

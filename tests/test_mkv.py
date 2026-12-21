from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediaflo import mkv
from mediaflo.core import Item, apply_item, read_existing


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class MkvTagMappingTests(unittest.TestCase):
    def test_read_maps_global_tags_and_finds_the_cover(self):
        data = {"format": {"tags": {"title": "Pilot", "SHOW": "Show", "SEASON_NUMBER": "1", "EPISODE_SORT": "2", "DATE": "2020-01-01",
                                     "ENCODER": "Lavf"}},
                "streams": [{"codec_type": "video"},
                            {"codec_type": "attachment", "tags": {"filename": "font.ttf", "mimetype": "font/ttf"}},
                            {"codec_type": "attachment", "tags": {"filename": "cover.jpg", "mimetype": "image/jpeg"}}]}
        with patch("mediaflo.mkv.probe_media", return_value=data), patch("mediaflo.mkv.tool", return_value=None):
            values, raw, has_cover, cover = mkv.read_mkv(Path("Show.mkv"))
        self.assertEqual(values, {"title": "Pilot", "series": "Show", "season": "1", "episode": "2", "date": "2020-01-01"})
        self.assertEqual(raw["ENCODER"], "Lavf")
        self.assertTrue(has_cover)
        self.assertIsNone(cover)
        self.assertEqual(mkv.cover_attachments(data), [(2, "cover.jpg", "image/jpeg")])

    def test_tags_xml_escapes_values(self):
        xml = mkv.tags_xml({"TITLE": "Tom & Jerry <1>"})
        self.assertIn("<Simple><Name>TITLE</Name><String>Tom &amp; Jerry &lt;1&gt;</String></Simple>", xml)
        self.assertIn("<TargetTypeValue>50</TargetTypeValue>", xml)

    def test_merged_tags_keep_other_tags_and_respect_locks_and_empty_values(self):
        raw = {"title": "Segment", "TITLE": "Old", "GENRE": "Drama", "ENCODER": "Lavf", "DATE": "2019"}
        merged = mkv.merged_tags(raw, {"title": "New", "genre": "Comedy", "date": "", "series": "Show"}, {"genre"})
        self.assertEqual(merged, {"TITLE": "New", "GENRE": "Drama", "ENCODER": "Lavf", "DATE": "2019", "SHOW": "Show"})
        restored = mkv.merged_tags(raw, {"title": "Old"}, set(), clear_missing=True)
        self.assertEqual(restored, {"TITLE": "Old", "ENCODER": "Lavf"})

    def test_write_runs_mkvpropedit_with_tags_title_and_cover(self):
        data = {"format": {"tags": {"title": "Old"}}, "streams": [{"codec_type": "attachment", "tags": {"filename": "cover.jpg", "mimetype": "image/jpeg"}}]}
        commands = []

        def run(command):
            commands.append(command)
            xml = Path(command[command.index("--tags") + 1].split(":", 1)[1])
            self.assertIn("<Name>SHOW</Name><String>Show</String>", xml.read_text(encoding="utf-8"))

        with patch("mediaflo.mkv.tool", return_value="mkvpropedit"), patch("mediaflo.mkv.probe_media", return_value=data), \
             patch("mediaflo.mkv.run", side_effect=run):
            mkv.write_mkv(Path("Show.mkv"), {"title": "Pilot", "series": "Show"}, artwork=PNG, artwork_type="png")
        command = commands[0]
        self.assertEqual(command[:2], ["mkvpropedit", "Show.mkv"])
        self.assertEqual(command[command.index("--edit"):command.index("--edit") + 4], ["--edit", "info", "--set", "title=Pilot"])
        self.assertIn("name:cover.jpg", command)
        self.assertEqual(command[command.index("--attachment-name") + 1], "cover.png")
        self.assertEqual(command[command.index("--attachment-mime-type") + 1], "image/png")

    def test_write_without_mkvtoolnix_explains_what_is_missing(self):
        with patch("mediaflo.mkv.tool", return_value=None), self.assertRaisesRegex(RuntimeError, "MKVToolNix"):
            mkv.write_mkv(Path("Show.mkv"), {"title": "Pilot"})


def make_mkv(path):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.5", "-c:v", "mpeg4",
                    "-metadata", "title=Old title", "-y", str(path)], check=True)
    return path


def matched_item(path, filename, title):
    item = Item(path=path, filename=filename)
    read_existing(item)
    item.values = {**item.existing, "title": title}
    item.matched = True
    item.match_signature = (item.kind, item.query, item.season, item.episode)
    return item


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class MkvWithoutMkvToolNixTests(unittest.TestCase):
    def test_mkv_files_are_renamed_with_a_warning_when_tags_cannot_be_written(self):
        with tempfile.TemporaryDirectory() as directory, patch("mediaflo.mkv.tool", return_value=None):
            video = make_mkv(Path(directory) / "show.mkv")
            item = matched_item(video, "Show.mkv", "Pilot")
            self.assertEqual(item.existing.get("title"), "Old title")
            warnings = apply_item(item, backup_folder=Path(directory) / "recovery")
            self.assertTrue((Path(directory) / "Show.mkv").exists())
            self.assertIn("MKVToolNix is not installed", warnings[0])
            self.assertIsNone(item.undo_log["tags"])


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class MkvCoverDetectionTests(unittest.TestCase):
    def test_an_attached_cover_image_is_found(self):
        with tempfile.TemporaryDirectory() as directory, patch("mediaflo.mkv.tool", return_value=None):
            folder = Path(directory)
            cover, base, video = folder / "cover.png", make_mkv(folder / "base.mkv"), folder / "with cover.mkv"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=32x48:d=0.1", "-frames:v", "1", "-y", str(cover)], check=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(base), "-attach", str(cover), "-metadata:s:t", "mimetype=image/png",
                            "-metadata:s:t", "filename=cover.png", "-c", "copy", "-y", str(video)], check=True)
            _, _, has_cover, _ = mkv.read_mkv(video)
            self.assertTrue(has_cover)
            self.assertFalse(mkv.read_mkv(base)[2])


@unittest.skipUnless(shutil.which("ffmpeg") and mkv.tool("mkvpropedit") and mkv.tool("mkvextract"), "MKVToolNix and ffmpeg are needed")
class MkvToolNixTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_tags_and_cover_round_trip(self):
        video = make_mkv(self.folder / "show.mkv")
        image = self.folder / "cover.png"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=32x48:d=0.1", "-frames:v", "1", "-y", str(image)], check=True)
        artwork = image.read_bytes()
        mkv.write_mkv(video, {"title": "Pilot", "series": "Show", "season": "1", "episode": "2", "content_rating": "TV-14"},
                      artwork=artwork, artwork_type="png")
        values, _, has_cover, cover = mkv.read_mkv(video)
        self.assertEqual((values["title"], values["series"], values["season"], values["episode"], values["content_rating"]),
                         ("Pilot", "Show", "1", "2", "TV-14"))
        self.assertTrue(has_cover)
        self.assertEqual(cover, artwork)
        mkv.restore_mkv(video, {"title": "Old title"}, False, None)
        values, _, has_cover, _ = mkv.read_mkv(video)
        self.assertEqual(values, {"title": "Old title"})
        self.assertFalse(has_cover)

    def test_apply_tags_an_mkv_in_place_and_undo_restores_it(self):
        from mediaflo.history import History

        video = make_mkv(self.folder / "show.mkv")
        item = matched_item(video, "Show.mkv", "Pilot")
        credits = {"directors": "Director", "producers": "Producer", "cast": "Lead; Guest", "studio": "Studio",
                   "network": "Network", "viewer_score": "8.4"}
        item.values.update(credits)
        history = History(self.folder / "history")
        with patch("mediaflo.fileops.shutil.copy2", side_effect=AssertionError("copied")):
            self.assertEqual(apply_item(item, backup_folder=self.folder / "recovery"), [])
        history.record("Applied 1 file", [item.undo_log])
        written = mkv.read_mkv(self.folder / "Show.mkv")[0]
        self.assertEqual(written["title"], "Pilot")
        self.assertEqual({field: written[field] for field in credits}, credits)
        _, problems = history.undo(history.batches()[-1]["id"])
        self.assertEqual(problems, [])
        restored = mkv.read_mkv(video)[0]
        self.assertEqual(restored["title"], "Old title")
        self.assertFalse(credits.keys() & restored.keys())


if __name__ == "__main__":
    unittest.main()

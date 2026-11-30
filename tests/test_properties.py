import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mediaflo.properties import bitrate_text, compare_tracks, duration_text, ffprobe_executable, media_property_sections, probe_media, read_track_languages, track_labels, track_languages


class MediaPropertiesTests(unittest.TestCase):
    def test_platform_selection_prefers_bundled_probe(self):
        for system, machine, ending in (("Linux", "x86_64", ("linux-x86_64", "bin", "ffprobe")),
                                        ("Windows", "AMD64", ("windows-x86_64", "bin", "ffprobe.exe"))):
            with self.subTest(system=system), patch("mediaflo.properties.platform.system", return_value=system), \
                 patch("mediaflo.properties.platform.machine", return_value=machine), \
                 patch("mediaflo.properties.shutil.which") as which:
                self.assertEqual(Path(ffprobe_executable()).parts[-3:], ending)
                which.assert_not_called()

    def test_unsupported_platform_uses_system_probe(self):
        with patch("mediaflo.properties.platform.system", return_value="Linux"), \
             patch("mediaflo.properties.platform.machine", return_value="aarch64"), \
             patch("mediaflo.properties.shutil.which", return_value="/usr/bin/ffprobe"):
            self.assertEqual(ffprobe_executable(), "/usr/bin/ffprobe")

    def test_probe_errors_and_command(self):
        with patch("mediaflo.properties.ffprobe_executable", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                probe_media("movie.mp4")
        with patch("mediaflo.properties.ffprobe_executable", return_value="probe"), \
             patch("mediaflo.properties.subprocess.run") as run:
            run.return_value = Mock(returncode=0, stdout=json.dumps({"streams": []}), stderr="")
            self.assertEqual(probe_media("movie.mp4"), {"streams": []})
            self.assertEqual(run.call_args.args[0][0], "probe")
            self.assertTrue(Path(run.call_args.args[0][-1]).is_absolute())
            for result, message in ((Mock(returncode=1, stderr="bad file"), "bad file"),
                                    (Mock(returncode=0, stdout="not json"), "invalid"),
                                    (Mock(returncode=0, stdout='{"streams": {}}'), "invalid")):
                run.return_value = result
                with self.assertRaisesRegex(RuntimeError, message):
                    probe_media("movie.mp4")
            run.side_effect = subprocess.TimeoutExpired("probe", 30)
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                probe_media("movie.mp4")

    def test_sections_include_tracks_and_skip_cover_art(self):
        data = {"format": {"duration": "3723", "size": "1048576", "bit_rate": "1000000"}, "streams": [
            {"codec_type": "video", "codec_name": "h264", "codec_long_name": "H.264", "width": 1920, "height": 1080, "avg_frame_rate": "24000/1001"},
            {"codec_type": "video", "disposition": {"attached_pic": 1}},
            {"codec_type": "audio", "codec_name": "aac", "channels": 2, "tags": {"language": "eng"}},
            {"codec_type": "audio", "codec_name": "ac3", "tags": {"language": "fra"}},
        ]}
        sections = {name: dict(fields) for name, fields in media_property_sections(data)}
        self.assertEqual(sections["File"]["Duration"], "1:02:03")
        self.assertEqual(sections["Video track 1"]["Resolution"], "1920 × 1080")
        self.assertEqual(sections["Video track 1"]["Frame rate"], "23.976 fps")
        self.assertEqual(sections["Audio track 1"]["Language"], "eng")
        self.assertEqual(sections["Audio track 2"]["Language"], "fra")
        self.assertNotIn("Video track 2", sections)
        self.assertEqual(sections["Subtitle tracks"]["Tracks"], "None")
        self.assertEqual(duration_text("N/A"), "Unknown")
        self.assertEqual(bitrate_text(None), "Unknown")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required to create a sample")
    def test_real_probe_reads_multiple_audio_tracks(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "sample.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=s=64x48:d=0.1",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=0.1", "-map", "0:v", "-map", "1:a", "-map", "1:a",
                            "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=fra",
                            "-c:v", "mpeg4", "-c:a", "aac", "-y", str(video)], check=True)
            sections = {name: dict(fields) for name, fields in media_property_sections(probe_media(video))}
            self.assertEqual(sections["Video track 1"]["Resolution"], "64 × 48")
            self.assertEqual(sections["Audio track 1"]["Language"], "eng")
            self.assertEqual(sections["Audio track 2"]["Language"], "fra")


if __name__ == "__main__":
    unittest.main()


class TrackComparisonTests(unittest.TestCase):
    def test_track_languages_keep_forced_and_hearing_impaired_subtitles(self):
        data = {"streams": [
            {"codec_type": "video", "tags": {"language": "eng"}},
            {"codec_type": "audio", "tags": {"language": "eng"}},
            {"codec_type": "audio"},
            {"codec_type": "subtitle", "tags": {"language": "spa"}, "disposition": {"forced": 1}},
            {"codec_type": "subtitle", "tags": {"language": "eng"}, "disposition": {"hearing_impaired": 1}},
            {"codec_type": "data"},
        ]}
        self.assertEqual(track_languages(data), {"audio": ["en", "Unknown"], "subtitle": ["spa forced", "en SDH"]})

    def test_read_track_languages_adds_linked_subtitles_and_reports_unreadable_files(self):
        data = {"streams": [{"codec_type": "audio", "codec_name": "aac", "channels": 6, "tags": {"language": "fre"}}]}
        with patch("mediaflo.properties.probe_media", side_effect=[data, RuntimeError("broken file")]):
            results = read_track_languages([(Path("a.mp4"), ["en"]), (Path("b.mp4"), [])])
        self.assertEqual(results[0], (Path("a.mp4"), {"audio": ["fr"], "audio_detail": ["fr AAC 6ch"], "subtitle": [], "subtitle_files": ["en"]}, ""))
        self.assertEqual(results[1], (Path("b.mp4"), None, "broken file"))

    def test_track_labels_can_merge_subtitle_files_and_add_audio_details(self):
        info = {"audio": ["en"], "audio_detail": ["en AAC 2ch"], "subtitle": ["en"], "subtitle_files": ["en", "fr"]}
        self.assertEqual(track_labels(info), {"audio": ["en"], "subtitle": ["en", "en (file)", "fr (file)"]})
        self.assertEqual(track_labels(info, merge_files=True, details=True), {"audio": ["en AAC 2ch"], "subtitle": ["en", "en", "fr"]})

    def test_compare_tracks_reports_what_differs_from_the_most_common_set(self):
        profiles = {
            "e01": {"audio": ["eng", "fre"], "subtitle": ["eng", "spa forced"]},
            "e02": {"audio": ["eng", "fre"], "subtitle": ["eng", "spa forced"]},
            "e03": {"audio": ["eng"], "subtitle": ["eng"]},
        }
        common, differences = compare_tracks(profiles)
        self.assertEqual(common, {"audio": frozenset({"eng", "fre"}), "subtitle": frozenset({"eng", "spa forced"})})
        self.assertEqual(differences["e01"], {"audio": ([], []), "subtitle": ([], [])})
        self.assertEqual(differences["e03"], {"audio": (["fre"], []), "subtitle": (["spa forced"], [])})

    def test_compare_tracks_flags_extra_tracks_and_handles_no_files(self):
        profiles = {"a": {"audio": ["eng"], "subtitle": []}, "b": {"audio": ["eng"], "subtitle": []},
                    "c": {"audio": ["eng", "ger"], "subtitle": ["eng"]}}
        _, differences = compare_tracks(profiles)
        self.assertEqual(differences["c"], {"audio": ([], ["ger"]), "subtitle": ([], ["eng"])})
        common, differences = compare_tracks({})
        self.assertEqual(common, {"audio": frozenset(), "subtitle": frozenset()})
        self.assertEqual(differences, {})

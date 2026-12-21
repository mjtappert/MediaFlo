from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mediaflo.core import MEDIA_FIELDS
from mediaflo.properties import (bitrate_text, compare_tracks, duration_text, ffprobe_executable, file_size_text, media_details, media_property_sections, probe_media, size_text,
                                 read_media_details, read_track_languages, tool_version, track_labels, track_languages)


NO_DETAILS = {**dict.fromkeys(MEDIA_FIELDS, ""), "audio_track_count": 0}


class ToolVersionTests(unittest.TestCase):
    def setUp(self):
        tool_version.cache_clear()
        self.addCleanup(tool_version.cache_clear)

    def test_versions_are_read_from_what_each_tool_reports(self):
        reports = {"ffprobe": "ffprobe version n8.1.3-1004-g8524289d26-20261129 Copyright (c) 2007-2026 the FFmpeg developers\nbuilt with gcc",
                   "ffmpeg": "ffmpeg version 6.1.1-3ubuntu5 Copyright (c) 2000-2023 the FFmpeg developers",
                   "mkvpropedit": "mkvpropedit v103.0 ('The Darkness') 64-bit"}
        expected = {"ffprobe": ("8.1.3", "n8.1.3-1004-g8524289d26-20261129"), "ffmpeg": ("6.1.1", "6.1.1-3ubuntu5"),
                    "mkvpropedit": ("103.0", "v103.0")}
        for name, report in reports.items():
            with self.subTest(name=name), patch("mediaflo.properties.subprocess.run", return_value=Mock(stdout=report, stderr="")):
                self.assertEqual(tool_version(f"/usr/bin/{name}"), expected[name])

    def test_a_missing_or_silent_tool_has_no_version(self):
        self.assertEqual(tool_version(None), ("", ""))
        with patch("mediaflo.properties.subprocess.run", side_effect=OSError("missing")):
            self.assertEqual(tool_version("/nowhere/ffprobe"), ("", ""))
        with patch("mediaflo.properties.subprocess.run", return_value=Mock(stdout="", stderr="")):
            self.assertEqual(tool_version("/usr/bin/quiet"), ("", ""))

    @unittest.skipUnless(ffprobe_executable(), "FFprobe is needed")
    def test_the_ffprobe_mediaflo_uses_reports_a_version(self):
        self.assertRegex(tool_version(ffprobe_executable())[0], r"^\d+\.\d+")


class MediaDetailsTests(unittest.TestCase):
    def test_file_size_text_supports_decimal_and_binary_units(self):
        self.assertEqual(size_text(1_500_000_000), "1.40 GiB")
        self.assertEqual(size_text(1_500_000_000, "decimal"), "1.50 GB")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample"
            path.write_bytes(b"x" * 1_000_000)
            self.assertEqual(file_size_text(path, "decimal"), "1.0 MB")

    def details(self, video=None, *audio):
        streams = [{"codec_type": "video", "codec_name": "mjpeg", "width": 600, "height": 900, "disposition": {"attached_pic": 1}}]
        streams += [{"codec_type": "video", **video}] if video else []
        return media_details({"streams": streams + [{"codec_type": "audio", **track} for track in audio]})

    def test_resolution_allows_for_cropped_and_narrow_pictures(self):
        for width, height, expected in ((3840, 2160, "2160p"), (3840, 1600, "2160p"), (1920, 1080, "1080p"), (1920, 800, "1080p"),
                                        (1440, 1080, "1080p"), (1280, 720, "720p"), (720, 576, "576p"), (720, 480, "480p"),
                                        (640, 360, "360p"), (7680, 4320, "4320p")):
            with self.subTest(width=width, height=height):
                self.assertEqual(self.details({"codec_name": "h264", "width": width, "height": height})["resolution"], expected)

    def test_video_codec_and_hdr(self):
        self.assertEqual(self.details({"codec_name": "hevc", "width": 3840, "height": 2160, "color_transfer": "smpte2084"}),
                         {**NO_DETAILS, "resolution": "2160p", "quality": "4K", "codec": "H265", "hdr": "HDR10"})
        self.assertEqual(self.details({"codec_name": "av1", "width": 7680, "height": 4320})["quality"], "8K")
        self.assertEqual(self.details({"codec_name": "h264", "width": 1920, "height": 1080})["quality"], "1080p")
        self.assertEqual(self.details({"codec_name": "hevc", "color_transfer": "arib-std-b67"})["hdr"], "HLG")
        dolby = {"codec_name": "hevc", "color_transfer": "smpte2084", "side_data_list": [{"side_data_type": "DOVI configuration record"}]}
        self.assertEqual(self.details(dolby)["hdr"], "DV")
        self.assertEqual(self.details({"codec_name": "h264", "color_transfer": "bt709"})["hdr"], "")
        self.assertEqual(self.details({"codec_name": "prores"})["codec"], "PRORES")

    def test_audio_uses_the_default_track(self):
        tracks = ({"codec_name": "aac", "channels": 2, "channel_layout": "stereo"},
                  {"codec_name": "eac3", "profile": "Dolby Digital Plus + Dolby Atmos", "channels": 6, "channel_layout": "5.1(side)",
                   "disposition": {"default": 1}})
        self.assertEqual(self.details(None, *tracks), {**NO_DETAILS, "audio": "EAC3 Atmos", "channels": "5.1", "audio_track_count": 2})
        self.assertEqual(self.details(None, tracks[0])["channels"], "2.0")
        for codec, profile, expected in (("dts", "DTS-HD MA", "DTS-HD MA"), ("dts", "DTS-HD MA + DTS:X", "DTS-X"), ("dts", "DTS 96/24", "DTS"),
                                         ("truehd", "Dolby TrueHD + Dolby Atmos", "TrueHD Atmos"), ("pcm_s24le", "", "PCM"), ("opus", "", "Opus")):
            with self.subTest(codec=codec, profile=profile):
                self.assertEqual(self.details(None, {"codec_name": codec, "profile": profile, "channels": 8})["audio"], expected)
        self.assertEqual(self.details(None, {"codec_name": "flac", "channels": 8, "channel_layout": "7.1"})["channels"], "7.1")

    def test_audio_languages_start_with_the_default_track(self):
        tracks = ({"codec_name": "aac", "tags": {"language": "eng"}}, {"codec_name": "aac", "tags": {"language": "und"}},
                  {"codec_name": "flac", "tags": {"language": "jpn"}, "disposition": {"default": 1}}, {"codec_name": "ac3", "tags": {"language": "eng"}})
        details = self.details(None, *tracks)
        self.assertEqual((details["language"], details["languages"]), ("JPN", "JPN+ENG"))
        details = self.details(None, {"codec_name": "aac"})
        self.assertEqual((details["language"], details["languages"]), ("", ""))

    def test_an_unreadable_file_has_no_details(self):
        self.assertEqual(media_details({}), NO_DETAILS)
        with patch("mediaflo.properties.probe_media", side_effect=RuntimeError("no")):
            self.assertIsNone(read_media_details(Path("/tmp/missing.mkv")))


class MediaPropertiesTests(unittest.TestCase):
    def test_platform_selection_prefers_bundled_probe(self):
        for system, machine, ending in (("Linux", "x86_64", ("linux-x86_64", "bin", "ffprobe")),
                                        ("Windows", "AMD64", ("windows-x86_64", "bin", "ffprobe.exe"))):
            with self.subTest(system=system), patch("mediaflo.tools.platform.system", return_value=system), \
                 patch("mediaflo.tools.platform.machine", return_value=machine), \
                 patch("mediaflo.tools.shutil.which") as which:
                self.assertEqual(Path(ffprobe_executable()).parts[-3:], ending)
                which.assert_not_called()

    def test_unsupported_platform_uses_system_probe(self):
        with patch("mediaflo.tools.platform.system", return_value="Linux"), \
             patch("mediaflo.tools.platform.machine", return_value="aarch64"), \
             patch("mediaflo.tools.shutil.which", return_value="/usr/bin/ffprobe"):
            self.assertEqual(ffprobe_executable(), "/usr/bin/ffprobe")

    def test_a_mac_finds_homebrew_tools_that_the_finder_path_leaves_out(self):
        from mediaflo import mkv, tools
        with tempfile.TemporaryDirectory() as folder:
            brew = Path(folder) / "bin"
            brew.mkdir()
            for name in ("ffprobe", "mkvpropedit"):
                (brew / name).write_text("#!/bin/sh\n")
                (brew / name).chmod(0o755)
            with patch("mediaflo.tools.sys.platform", "darwin"), patch("mediaflo.tools.platform.system", return_value="Darwin"), \
                 patch("mediaflo.tools.platform.machine", return_value="x86_64"), patch("mediaflo.tools.shutil.which", return_value=None), \
                 patch("mediaflo.tools.MAC_FOLDERS", (str(brew),)):
                self.assertEqual(ffprobe_executable(), str(brew / "ffprobe"))
                self.assertEqual(mkv.tool("mkvpropedit"), str(brew / "mkvpropedit"))
                self.assertIsNone(tools.find_installed("mkvmerge"))

    def test_a_mac_finds_mkvtoolnix_inside_its_app(self):
        from mediaflo import mkv
        with tempfile.TemporaryDirectory() as folder:
            applications = Path(folder)
            for version in ("MKVToolNix-94.0.app", "MKVToolNix-103.0.app"):
                program = applications / version / "Contents" / "MacOS" / "mkvpropedit"
                program.parent.mkdir(parents=True)
                program.write_text("")
            real_path = Path

            def path(value, *rest):
                return applications if value == "/Applications" else real_path(value, *rest)

            with patch("mediaflo.mkv.find_installed", return_value=None), patch("mediaflo.mkv.platform.system", return_value="Darwin"), \
                 patch("mediaflo.mkv.Path", path):
                self.assertIn("MKVToolNix-103.0.app", mkv.tool("mkvpropedit"))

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
        self.assertEqual(sections["File"]["Size"], "1.0 MiB")
        decimal = {name: dict(fields) for name, fields in media_property_sections(data, "decimal")}
        self.assertEqual(decimal["File"]["Size"], "1.0 MB")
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

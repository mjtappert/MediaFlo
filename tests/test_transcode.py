import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo import automation
from mediaflo.core import guess
from mediaflo.frames import ffmpeg_executable
from mediaflo.plugins import Plugin, load_plugin, load_plugins
from mediaflo.properties import ffprobe_executable, probe_media
from mediaflo.transcode import Encoding, TranscoderDialog, encode_args, parse_chapter_text, select_encoder, video_depth, watched_output


class PluginTests(unittest.TestCase):
    def test_clear_queue_requires_idle_confirmation_and_keeps_source_files(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            source = root / "source.mkv"
            source.touch()
            dialog = TranscoderDialog(Plugin("Video Example", entry, "video-example"), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            try:
                inputs = [{"path": str(source), "outputStem": "Edited name"}]
                dialog.set_state(inputs=inputs, busy=True, output=str(root))
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as confirm:
                    self.assertFalse(dialog.clearQueue())
                    confirm.assert_not_called()
                    dialog.set_state(busy=False)
                    self.assertFalse(dialog.clearQueue())
                    self.assertEqual(dialog.state["inputs"], inputs)
                    self.assertEqual(confirm.call_args.args[-1], QMessageBox.StandardButton.No)
                    confirm.return_value = QMessageBox.StandardButton.Yes
                    self.assertTrue(dialog.clearQueue())
                self.assertEqual(dialog.state["inputs"], [])
                self.assertEqual(dialog.state["output"], str(root))
                self.assertTrue(source.exists())
            finally:
                dialog.deleteLater()
                app.processEvents()

    def test_explicit_defaults_survive_reopening_without_saving_the_queue(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text(
                "import QtQuick\nimport QtQuick.Controls\nimport MediaFlo.PluginControls 1.0\n"
                "Flickable { FastWheel {} ScrollBar.vertical: MediaScrollBar {} }",
                encoding="utf-8",
            )
            plugin = Plugin("Video Example", entry, "video-example")
            library = root / "Library"
            inbox = root / "Inbox"
            selected = inbox / "Encoded"
            library.mkdir()
            selected.mkdir(parents=True)
            path = str(root / "test.ini")
            settings = QSettings(path, QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(library))
            automation.save_options(settings, automation.Options(enabled=True, folders=(str(inbox),)))

            dialog = TranscoderDialog(plugin, settings)
            self.assertEqual(dialog.state["defaults"], {})
            defaults = asdict(Encoding("mkv", "hevc", 29, 1080, "copy-best", False, "software",
                                       frame_rate="24000/1001", preset="slow", bit_depth=10, tune="animation",
                                       level="5.1", keep_chapters=False))
            dialog.set_state(output=str(selected), inputs=[{"path": "source.mkv"}])
            dialog.saveDefaults(defaults)
            self.assertEqual(dialog.state["defaultsNotice"], "Defaults saved.")
            dialog.set_state(output=str(inbox))
            try:
                reopened = TranscoderDialog(plugin, QSettings(path, QSettings.Format.IniFormat))
                try:
                    self.assertEqual(reopened.state["defaults"], defaults)
                    self.assertEqual(reopened.state["output"], str(selected))
                    self.assertEqual(reopened.state["inputs"], [])
                finally:
                    reopened.deleteLater()
            finally:
                dialog.deleteLater()
                app.processEvents()

    def test_manifest_loads_only_an_entry_inside_the_plugin_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            plugin = root / "plugin"
            plugin.mkdir()
            entry = plugin / "Example.qml"
            entry.touch()
            manifest = dict(api=1, id="video-example", name="Video Example", entry=entry.name, version="0.1.0")
            config = plugin / "plugin.json"
            config.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).entry, entry.resolve())
            self.assertEqual(load_plugin(plugin).version, "0.1.0")
            other = root / "other"
            other.mkdir()
            (other / entry.name).touch()
            (other / "plugin.json").write_text(json.dumps({**manifest, "id": "second", "name": "Second"}), encoding="utf-8")
            self.assertEqual([item.identifier for item in load_plugins(root)], ["second", "video-example"])
            (root / "Outside.qml").touch()
            for change in (dict(entry="../Outside.qml"), dict(api=2)):
                config.write_text(json.dumps({**manifest, **change}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_plugin(plugin)

    def test_only_outputs_visible_to_automation_are_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            save = root / "Library"
            output = root / "Inbox"
            for directory in (save, output):
                directory.mkdir()
            self.assertFalse(watched_output(output, automation.Options(folders=(str(root),)), str(save)))
            chosen = automation.Options(enabled=True, folders=(str(root),))
            self.assertTrue(watched_output(output, chosen, str(save)))
            self.assertFalse(watched_output(save, chosen, str(save)))
            nested = save / "Inbox"
            nested.mkdir()
            chosen.folders = (str(nested),)
            self.assertTrue(watched_output(nested, chosen, str(save)))

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_software_encoders_create_playable_outputs_from_the_scanned_stream(self):
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "Source.mkv"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-vf", "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=limited",
                            "-t", "1", "-c:v", "ffv1", str(source)], check=True, capture_output=True, timeout=30)
            data = probe_media(source)
            row = dict(path=str(source), video=data["streams"][0], audio=[])
            for codec, container, depth in (("h264", "mp4", 8), ("hevc", "mkv", 8), ("av1", "mkv", 8),
                                            ("av1", "mkv", 10), ("av1", "mkv", 12)):
                with self.subTest(codec=codec, depth=depth):
                    output = Path(folder) / f"{codec}-{depth}.part"
                    executable, encoder, pixel = select_encoder(codec, "software", depth=depth)
                    encoding = Encoding(container, codec, 25, 480, "copy-best", False, "software")
                    args = encode_args(row, output, encoding, encoder, pixel)
                    result = subprocess.run([executable, *args], capture_output=True, timeout=45)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    stream = probe_media(output)["streams"][0]
                    self.assertEqual((stream["codec_name"], stream["height"]), (codec, 128))
                    self.assertEqual(video_depth(stream), depth)
                    self.assertEqual([stream.get(key) for key in ("color_space", "color_transfer", "color_primaries")],
                                     ["bt709"] * 3)

    def test_hardware_choices_use_the_requested_encoder_without_cpu_fallback(self):
        for backend, suffix, quality_flag, level in (("intel", "qsv", "-global_quality", "41"),
                                                      ("nvidia", "nvenc", "-cq", "4.1")):
            with self.subTest(backend=backend):
                encoding = Encoding("mkv", "av1", 25, 720, "copy", True, backend, level="4.1")
                args = encode_args(dict(path="input.mkv", video={"index": 1}, audio=[]), "output.part",
                                   encoding, f"av1_{suffix}", "p010le")
                self.assertEqual(args[args.index("-c:v") + 1], f"av1_{suffix}")
                self.assertEqual(args[args.index(quality_flag) + 1], "25")
                self.assertEqual(args[args.index("-level:v") + 1], level)

    def test_extreme_speed_presets_reach_the_selected_encoder(self):
        row = dict(path="input.mkv", video={"index": 0}, audio=[])
        for codec, backend, encoder, flag, fastest, slowest in (
            ("h264", "software", "libx264", "-preset", "veryfast", "veryslow"),
            ("hevc", "software", "libkvazaar", "-kvazaar-params", "preset=veryfast,qp=25", "preset=veryslow,qp=25"),
            ("av1", "software", "libsvtav1", "-preset", "12", "2"),
            ("av1", "software", "libaom-av1", "-cpu-used", "8", "2"),
            ("hevc", "intel", "hevc_qsv", "-preset", "veryfast", "veryslow"),
            ("av1", "nvidia", "av1_nvenc", "-preset", "p1", "p7"),
        ):
            for preset, expected in (("veryfast", fastest), ("veryslow", slowest)):
                with self.subTest(encoder=encoder, preset=preset):
                    encoding = Encoding("mkv", codec, 25, 0, "copy-best", False, backend, preset=preset)
                    args = encode_args(row, "output.part", encoding, encoder, "yuv420p")
                    self.assertEqual(args[args.index(flag) + 1], expected)

    def test_best_audio_maps_lossless_dts_hd_without_stripping_core(self):
        row = dict(path="input.mkv", video={"index": 0, "avg_frame_rate": "24000/1001"}, audio=[
            {"index": 1, "codec_name": "dts", "profile": "DTS", "channels": 6, "bit_rate": "1500000"},
            {"index": 2, "codec_name": "dts", "profile": "DTS-HD MA", "channels": 6},
            {"index": 3, "codec_name": "aac", "profile": "LC", "channels": 8},
        ])
        encoding = Encoding("mkv", "hevc", 20, 0, "copy-best", False, "software", frame_rate="cfr", preset="slow")
        args = encode_args(row, "output.part", encoding, "libx265", "yuv420p")
        self.assertEqual([args[index + 1] for index, value in enumerate(args) if value == "-map"], ["0:0", "0:2"])
        self.assertEqual(args[args.index("-c:a") + 1], "copy")
        self.assertEqual(args[args.index("-r") + 1], "24000/1001")
        self.assertNotIn("-bsf:a", args)
        with self.assertRaisesRegex(ValueError, "Use MKV"):
            encode_args(row, "output.part", Encoding("mp4", "hevc", 20, 0, "copy-best", False, "software"),
                        "libx265", "yuv420p")

    def test_queue_audio_languages_filter_before_ranking_but_not_manual_tracks(self):
        row = dict(path="input.mkv", video={"index": 0}, audio=[
            {"index": 1, "codec_name": "flac", "channels": 6, "tags": {"language": "jpn"}},
            {"index": 2, "codec_name": "ac3", "channels": 6, "tags": {"language": "fra"}},
            {"index": 3, "codec_name": "aac", "channels": 2, "tags": {"language": "en"}},
            {"index": 4, "codec_name": "aac", "channels": 2},
        ])

        def tracks(mode, languages, source=row):
            encoding = Encoding("mkv", "h264", 25, 480, mode, False, "software", audio_languages=languages)
            args = encode_args(source, "output.part", encoding, "libx264", "yuv420p")
            return [args[index + 1] for index, value in enumerate(args) if value == "-map"]

        self.assertEqual(tracks("copy", ["eng", "fre"]), ["0:0", "0:2", "0:3"])
        self.assertEqual(tracks("copy-best", ["eng", "fre"]), ["0:0", "0:2"])
        self.assertEqual(tracks("copy", ["und"]), ["0:0", "0:4"])
        self.assertEqual(tracks("aac", ["fre"]), ["0:0", "0:1", "0:2", "0:3", "0:4"])
        with self.assertRaisesRegex(ValueError, "No audio tracks match"):
            tracks("copy", ["ita"])
        manual = dict(row, selectedAudio={"1": {"codec": "default", "language": "", "title": ""}})
        self.assertEqual(tracks("copy-best", ["fre"], manual), ["0:0", "0:1"])

    def test_explicit_bit_depth_never_selects_an_encoder_that_cannot_produce_it(self):
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value="system"), \
             patch("mediaflo.transcode.available_encoders", side_effect=[{"libkvazaar"}, {"libx265"}]), \
             patch("mediaflo.transcode.pixel_formats", side_effect=[{"yuv420p"}, {"yuv420p12le"}]):
            self.assertEqual(select_encoder("hevc", "software", depth=12), ("system", "libx265", "yuv420p12le"))
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value=None), \
             patch("mediaflo.transcode.available_encoders", return_value={"libopenh264"}), \
             patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            with self.assertRaisesRegex(ValueError, "12-bit"):
                select_encoder("h264", "software", depth=12)

    def test_animation_tune_selects_x264_instead_of_ignoring_the_tune(self):
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value="system"), \
             patch("mediaflo.transcode.available_encoders", side_effect=[{"libopenh264"}, {"libx264"}]), \
             patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            _, encoder, pixel = select_encoder("h264", "software", tune="animation")
        self.assertEqual(encoder, "libx264")
        settings = Encoding("mkv", "h264", 25, 0, "aac", False, "software", tune="animation")
        args = encode_args(dict(path="input.mkv", video={"index": 0}, audio=[]), "output.part", settings, encoder, pixel)
        self.assertEqual(args[args.index("-tune") + 1], "animation")
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value=None), \
             patch("mediaflo.transcode.available_encoders", return_value={"libopenh264"}):
            with self.assertRaisesRegex(ValueError, "requires FFmpeg with libx264"):
                select_encoder("h264", "software", tune="animation")

    def test_auto_level_prefers_the_bundled_encoder_but_manual_level_requires_support(self):
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value="system"), \
             patch("mediaflo.transcode.available_encoders", side_effect=[{"libopenh264"}, {"libopenh264"}, {"libx264"}]), \
             patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            self.assertEqual(select_encoder("h264", "software"), ("bundled", "libopenh264", "yuv420p"))
            self.assertEqual(select_encoder("h264", "software", level="4.1"), ("system", "libx264", "yuv420p"))
        with self.assertRaisesRegex(ValueError, "not valid for this codec"):
            Encoding("mkv", "h264", 25, 0, "copy-best", False, "software", level="5.3")

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_mixed_audio_codecs_languages_and_chapters_survive_mp4_and_mkv_encoding(self):
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            metadata = root / "chapters.txt"
            metadata.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=800\ntitle=Intro\n",
                                encoding="utf-8")
            source = root / "source.mkv"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-f", "lavfi", "-i", "sine=frequency=440", "-f", "ffmetadata", "-i", str(metadata),
                            "-map", "0:v", "-map", "1:a", "-map", "1:a", "-map", "1:a", "-map_chapters", "2",
                            "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=deu",
                            "-metadata:s:a:2", "language=fra", "-t", "1", "-c:v", "ffv1", "-c:a", "ac3",
                            str(source)], check=True, capture_output=True, timeout=30)
            streams = probe_media(source)["streams"]
            row = dict(path=str(source), video=streams[0], audio=streams[1:], selectedAudio={
                "1": {"language": "", "codec": "copy"}, "3": {"language": "jpn", "codec": "aac", "title": "Commentary"},
            })
            executable, encoder, pixel = select_encoder("h264", "software")
            for container in ("mp4", "mkv"):
                with self.subTest(container=container):
                    output = root / f"output.{container}"
                    encoding = Encoding(container, "h264", 25, 0, "aac", False, "software")
                    result = subprocess.run([executable, *encode_args(row, output, encoding, encoder, pixel)],
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    audio = [stream for stream in probe_media(output)["streams"] if stream["codec_type"] == "audio"]
                    self.assertEqual([(stream["codec_name"], stream["tags"]["language"]) for stream in audio],
                                     [("ac3", "eng"), ("aac", "jpn")])
                    self.assertEqual(audio[1]["tags"]["handler_name" if container == "mp4" else "title"], "Commentary")
                    chapters = probe_media(output, chapters=True)["chapters"]
                    self.assertEqual([(ch["tags"]["title"], float(ch["start_time"]), float(ch["end_time"]))
                                      for ch in chapters], [("Intro", 0.0, 0.8)])
                    disabled = Encoding(container, "h264", 25, 0, "copy-best", False, "software", keep_chapters=False)
                    result = subprocess.run([executable, *encode_args(row, output, disabled, encoder, pixel)],
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    self.assertEqual(probe_media(output, chapters=True)["chapters"], [])

    def test_timestamped_chapter_text_creates_ordered_markers_and_rejects_bad_times(self):
        text = "CHAPTER01=00:00:00.000\nCHAPTER01NAME=Opening\nCHAPTER02=00:01:23.456\nCHAPTER02NAME=Main feature\n"
        chapters = parse_chapter_text(text, [], 120)
        self.assertEqual([(chapter["startLabel"], chapter["endLabel"], chapter["title"]) for chapter in chapters], [
            ("00:00:00.000", "00:01:23.456", "Opening"),
            ("00:01:23.456", "00:02:00.000", "Main feature"),
        ])
        for bad_time in ("00:00:00.000", "00:02:00.000"):
            with self.subTest(bad_time=bad_time), self.assertRaisesRegex(ValueError, "must increase"):
                parse_chapter_text(text.replace("00:01:23.456", bad_time), [], 120)

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_pause_resume_and_stop_preserve_completed_outputs_and_pending_sources(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "First.mkv"
            second = root / "Second.mkv"
            watched = root / "Inbox"
            library = root / "Library"
            watched.mkdir()
            library.mkdir()
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(library))
            automation.save_options(settings, automation.Options(enabled=True, folders=(str(watched),)))
            subprocess.run([ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-t", "1.5", "-c:v", "ffv1", str(source)], check=True, capture_output=True, timeout=30)
            second.write_bytes(source.read_bytes())
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)

            def wait_for(predicate):
                for _ in range(300):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.fail(dialog.state["status"])

            def realtime_args(*args):
                result = encode_args(*args)
                result.insert(result.index("-i"), "-re")
                return result

            try:
                dialog._scan([str(source), str(second)])
                wait_for(lambda: not dialog.state["busy"])
                with patch("mediaflo.transcode.encode_args", side_effect=realtime_args):
                    dialog.start("mkv", "h264", 25, 480, "copy-best", False, "software", True, True, "vfr", "medium", 0)
                    wait_for(lambda: dialog.state["canPause"])
                    pid = dialog.process.processId()
                    with patch.dict(sys.modules, {"psutil": None}):
                        dialog.pauseEncoding()
                    self.assertFalse(dialog.state["paused"])
                    self.assertIn("Pause requires psutil", dialog.state["status"])
                    dialog.pauseEncoding()
                    self.assertTrue(dialog.state["paused"], dialog.state["status"])
                    progress = dialog.state["progress"]
                    QTest.qWait(1800)
                    self.assertEqual(dialog.state["progress"], progress)
                    self.assertTrue(dialog.partial.is_file())
                    self.assertEqual(dialog.process.processId(), pid)
                    self.assertFalse((watched / source.name).exists())
                    dialog.resumeEncoding()
                    self.assertFalse(dialog.state["paused"], dialog.state["status"])
                    self.assertEqual(dialog.process.processId(), pid)
                    wait_for(lambda: dialog.state["batchIndex"] == 2 and dialog.state["canPause"])
                    self.assertEqual(probe_media(watched / source.name)["streams"][0]["codec_name"], "h264")
                    dialog.pauseEncoding()
                    self.assertTrue(dialog.state["paused"], dialog.state["status"])
                    dialog.stopEncoding()
                    wait_for(lambda: not dialog.state["busy"])
                self.assertFalse(dialog.state["paused"])
                self.assertEqual([row["name"] for row in dialog.state["inputs"]], [second.name])
                self.assertEqual(list(watched.iterdir()), [watched / source.name])
                self.assertTrue(source.is_file() and second.is_file())
            finally:
                dialog.cancel()
                dialog.process.waitForFinished(3000)
                dialog.deleteLater()
                app.processEvents()

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_completed_encode_becomes_an_automation_candidate(self):
        app = QApplication.instance() or QApplication([])
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "Source.mkv"
            watched = root / "Inbox"
            saved = root / "Library"
            watched.mkdir()
            saved.mkdir()
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem { property var job: transcoder.state }", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(saved))
            chosen = automation.Options(enabled=True, folders=(str(watched),), settle=0)
            automation.save_options(settings, chosen)
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-f", "lavfi", "-i", "sine=frequency=440", "-t", "1", "-c:v", "ffv1", "-c:a", "ac3",
                            str(source)], check=True, capture_output=True, timeout=30)
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
            try:
                self.assertEqual(dialog.view.root.property("job")["output"], str(watched))
                with patch("mediaflo.transcode.pickers.folder", return_value=str(root)):
                    dialog.pickFolder()
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                self.assertEqual([row["name"] for row in dialog.state["inputs"]], [source.name], dialog.state["status"])
                dialog.previewFile(str(source))
                for _ in range(300):
                    if not dialog.preview_worker:
                        break
                    QTest.qWait(20)
                self.assertEqual(len(dialog.previews), 10, dialog.state["previewStatus"])
                self.assertEqual(dialog.previews[0]["time"], "00:00:00.000")
                self.assertEqual(len({entry["source"] for entry in dialog.previews}), 10)
                dialog.nameEpisodes("Example Show", 2, 4)
                tv_row = dialog.state["inputs"][0]
                dialog.start("mp4", "h264", 25, 480, "copy-best", False, "software", True, True, "24000/1001", "medium", 0)
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                output = watched / "Example Show - S02E04.mp4"
                self.assertEqual(list(watched.iterdir()), [output], dialog.state["status"])
                self.assertEqual(probe_media(output)["streams"][0]["avg_frame_rate"], "24000/1001")
                memory = automation.Memory(root / "automation.json")
                candidates, _ = automation.candidates(chosen, saved, (), memory, output.stat().st_mtime)
                self.assertEqual(candidates, [output])
                parsed = guess(output)
                self.assertEqual((parsed.kind, parsed.season, parsed.episode), ("tv", 2, 4))

                dialog.set_state(inputs=[tv_row])
                output.write_bytes(b"existing output")
                options = ("mp4", "h264", 25, 480, "copy-best", False, "software", True, True, "24000/1001", "medium", 0)
                decisions = []

                def decline(prompt):
                    decisions.append((prompt.standardButton(prompt.defaultButton()), prompt.informativeText()))
                    return QMessageBox.StandardButton.No

                with patch.object(QMessageBox, "exec", new=decline):
                    dialog.start(*options)
                self.assertEqual(decisions, [(QMessageBox.StandardButton.No, str(output))])
                self.assertFalse(dialog.state["busy"])
                self.assertEqual(output.read_bytes(), b"existing output")

                with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
                    dialog.start(*options)
                output.write_bytes(b"changed after confirmation")
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                self.assertEqual(output.read_bytes(), b"changed after confirmation")
                self.assertIn("changed during encoding", dialog.state["status"])
                self.assertEqual(list(watched.iterdir()), [output])

                with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
                    dialog.start(*options)
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                self.assertEqual(probe_media(output)["streams"][0]["codec_name"], "h264", dialog.state["status"])

                dialog.set_state(inputs=[tv_row])
                self.assertIn("release year", dialog.nameMovie(0, "Blade Runner 2049", "2"))
                self.assertEqual(dialog.state["inputs"][0]["outputStem"], "Example Show - S02E04")
                dialog.resetName(0)
                self.assertNotIn("outputStem", dialog.state["inputs"][0])
                self.assertEqual(dialog.nameMovie(0, "Blade Runner 2049", "2017"), "")
                self.assertEqual(dialog.movieNameFields(0), {"title": "Blade Runner 2049", "year": "2017"})
                self.assertEqual(dialog.addChapter(0, "00:00:00", "Intro"), "")
                self.assertEqual(dialog.addChapter(0, "00:00:00.600", "Second"), "")
                self.assertIn("already starts", dialog.addChapter(0, "00:00:00.600", "Duplicate"))
                self.assertIn("before the end", dialog.addChapter(0, "00:00:02", "Too late"))
                chapter_name = "Part #2; the A=B \\ cut"
                chapter_text = root / "Chapter names.txt"
                with patch("mediaflo.transcode.pickers.file", return_value=str(chapter_text)):
                    chapter_text.write_text("Wrong count\n", encoding="utf-8-sig")
                    self.assertIn("name count (1) must match the marker count (2)", dialog.importChapters(0))
                    self.assertEqual([chapter["title"] for chapter in dialog.state["inputs"][0]["chapters"]],
                                     ["Intro", "Second"])
                    chapter_text.write_text(f"Opening\n{chapter_name}\n", encoding="utf-8-sig")
                    self.assertEqual(dialog.importChapters(0), "")
                dialog.start("mp4", "hevc", 25, 480, "copy-best", False, "software", True, True, "vfr", "medium", 0,
                             "none", "4.1", True)
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                movie = watched / "Blade Runner 2049 (2017).mp4"
                self.assertTrue(movie.is_file(), dialog.state["status"])
                data = probe_media(movie, chapters=True)
                self.assertEqual(data["streams"][0]["level"], 123)
                self.assertEqual([(float(chapter["start_time"]), chapter["tags"]["title"]) for chapter in data["chapters"]],
                                 [(0.0, "Opening"), (0.6, chapter_name)])
                candidates, _ = automation.candidates(chosen, saved, (), memory, movie.stat().st_mtime)
                self.assertCountEqual(candidates, [output, movie])
                parsed = guess(movie)
                self.assertEqual((parsed.kind, parsed.query), ("movie", "Blade Runner 2049"))
                self.assertTrue(source.is_file())
            finally:
                dialog.cancel()
                dialog.process.waitForFinished(3000)
                dialog.deleteLater()
                app.processEvents()

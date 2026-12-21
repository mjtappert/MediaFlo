from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mutagen.mp4 import MP4, MP4Cover
from PySide6.QtWidgets import QApplication, QDialog

from mediaflo import audio_tracks
from mediaflo.dialogs import AudioLanguagesDialog, AudioTracksDialog, CommandPalette, SubtitleTracksDialog, TrackNamesDialog, TrackOrderDialog
from mediaflo.frames import ffmpeg_executable
from mediaflo.mkv import tool as mkv_tool
from mediaflo.properties import probe_media


def make_video(path, extra=()):
    """A short video with a stereo AAC track and a 5.1 AC3 track named Surround; the AAC track is the default."""
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=2", "-f", "lavfi", "-i", "sine=d=2",
                    "-f", "lavfi", "-i", "sine=f=880:d=2", "-map", "0", "-map", "1", "-map", "2", "-c:v", "libx264",
                    "-c:a:0", "aac", "-ac:a:0", "2", "-c:a:1", "ac3", "-ac:a:1", "6", "-metadata:s:a:0", "language=eng",
                    "-metadata:s:a:1", "language=eng", "-metadata:s:a:1", "title=Surround", "-disposition:a:0", "default",
                    "-disposition:a:1", "0", *extra, "-y", str(path)], check=True)
    return path


def stream(index, kind, **values):
    return {"index": index, "codec_type": kind, **values}


class CommandTests(unittest.TestCase):
    DATA = {"format": {"duration": "60"}, "streams": [
        stream(0, "video", codec_name="h264"),
        stream(1, "audio", codec_name="aac", channels=2, tags={"language": "eng"}, disposition={"default": 1}),
        stream(2, "audio", codec_name="ac3", channels=6, channel_layout="5.1(side)", tags={"language": "eng", "name": "Surround"}),
        stream(3, "subtitle", codec_name="mov_text"),
        stream(4, "data", codec_tag_string="text"),
        stream(5, "video", codec_name="mjpeg", disposition={"attached_pic": 1}),
    ]}

    def test_tracks_are_described_and_compared_by_codec_language_and_channels(self):
        tracks = audio_tracks.audio_tracks(self.DATA)
        self.assertEqual([audio_tracks.track_text(track) for track in tracks], ["ENG · AAC · 2.0", "ENG · AC3 · 5.1 · “Surround”"])
        self.assertEqual([track["default"] for track in tracks], [True, False])
        self.assertEqual([audio_tracks.track_kind(track) for track in tracks], [("aac", "eng", 2, ""), ("ac3", "eng", 6, "Surround")])

    def test_kinds_are_counted_across_files_and_each_file_gets_its_own_plan(self):
        full = audio_tracks.audio_tracks(self.DATA)
        stereo_only = [dict(full[0], index=4)]
        swapped = [dict(full[1], index=1, default=True, bitrate="448000"), dict(full[0], index=2, default=False)]
        kinds = audio_tracks.track_kinds([full, stereo_only, swapped])
        self.assertEqual([(kind[0], count, defaults) for kind, _, count, defaults in kinds], [("aac", 3, 2), ("ac3", 2, 1)])
        surround = kinds[1][0]
        self.assertEqual(audio_tracks.plan_tracks(full, {surround}, surround), ([2], 2, ""))
        self.assertEqual(audio_tracks.plan_tracks(swapped, {surround}, surround), ([1], 1, ""))
        self.assertEqual(audio_tracks.plan_tracks(stereo_only, {surround}, surround)[2], "It would have no audio tracks left.")
        self.assertEqual(audio_tracks.plan_tracks(swapped, {kinds[0][0], surround}, surround)[2],
                         "It already has only these tracks, with this default.")
        self.assertEqual(audio_tracks.plan_tracks(full, {kinds[0][0], surround}, surround), ([1, 2], 2, ""))

    def test_mp4_copy_keeps_the_chosen_tracks_and_leaves_cover_art_and_chapter_text_to_be_written_again(self):
        with patch("mediaflo.audio_tracks.starts_with_moov", return_value=True):
            command = audio_tracks.ffmpeg_command("ffmpeg", "in.mp4", "out.mp4", self.DATA, keep=[2], default=2)
        maps = [command[number + 1] for number, part in enumerate(command) if part == "-map"]
        self.assertEqual(maps, ["0:0", "0:2", "0:3"])
        self.assertEqual(command[command.index("-disposition:a:0") + 1], "+default")
        self.assertEqual(command[command.index("-metadata:s:1") + 1], "title=Surround")
        self.assertIn("+faststart", command)
        self.assertNotIn("-an", command)

    def test_mkvmerge_numbers_tracks_without_attachments(self):
        data = {"streams": [stream(0, "video"), stream(1, "audio"), stream(2, "audio"),
                            stream(3, "video", disposition={"attached_pic": 1}, tags={"filename": "cover.jpg"}), stream(4, "audio")]}
        command = audio_tracks.mkvmerge_command("mkvmerge", "in.mkv", "out.mkv", [2, 4], 4, data)
        self.assertEqual(command[command.index("--audio-tracks") + 1], "2,3")
        self.assertEqual([command[number + 1] for number, part in enumerate(command) if part == "--default-track-flag"], ["2:0", "3:1"])

    def test_track_order_command_lists_every_track_and_rejects_incomplete_orders(self):
        data = {"streams": [stream(0, "video"), stream(1, "audio"), stream(2, "subtitle"),
                            stream(3, "video", disposition={"attached_pic": 1}, tags={"filename": "cover.jpg"})]}
        command = audio_tracks.mkvmerge_order_command("mkvmerge", "in.mkv", "out.mkv", data, [2, 0, 1])
        self.assertEqual(command[command.index("--track-order") + 1], "0:2,0:0,0:1")
        with self.assertRaisesRegex(RuntimeError, "every track exactly once"):
            audio_tracks.mkvmerge_order_command("mkvmerge", "in.mkv", "out.mkv", data, [2, 0])


@unittest.skipUnless(shutil.which("ffmpeg") and ffmpeg_executable(), "FFmpeg is needed")
class RemoveAudioTracksTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def tracks(self, path):
        return audio_tracks.audio_tracks(probe_media(path))

    def test_mp4_keeps_its_tags_and_cover_art_and_only_the_kept_track(self):
        video = make_video(self.folder / "Show - S01E01.mp4", ["-movflags", "+faststart"])
        tags = MP4(video)
        tags["©nam"], tags["stik"], tags["covr"] = ["Pilot"], [10], [MP4Cover(b"\xff\xd8\xff\xe0" + b"0" * 64, MP4Cover.FORMAT_JPEG)]
        tags["----:com.apple.iTunes:iTunEXTC"] = [b"us-tv|TV-14|500|"]
        tags.save()
        aac, ac3 = self.tracks(video)
        progress = []
        audio_tracks.remove_audio_tracks(video, [ac3["index"]], ac3["index"], trash=False, progress=progress.append)
        (left,) = self.tracks(video)
        self.assertEqual((left["codec"], left["title"], left["default"]), ("ac3", "Surround", True))
        copied = MP4(video)
        self.assertEqual((copied["©nam"], copied["stik"], copied["----:com.apple.iTunes:iTunEXTC"]), (["Pilot"], [10], [b"us-tv|TV-14|500|"]))
        self.assertEqual(bytes(copied["covr"][0]), bytes(tags["covr"][0]))
        self.assertTrue(audio_tracks.starts_with_moov(video))
        self.assertEqual(progress[-1], 100)
        self.assertEqual(list(self.folder.iterdir()), [video])

    def test_only_the_default_can_change(self):
        video = make_video(self.folder / "movie.mp4")
        aac, ac3 = self.tracks(video)
        audio_tracks.remove_audio_tracks(video, [aac["index"], ac3["index"]], ac3["index"], trash=False)
        self.assertEqual([(track["codec"], track["default"]) for track in self.tracks(video)], [("aac", False), ("ac3", True)])

    def test_original_goes_to_the_trash(self):
        video = make_video(self.folder / "movie.mp4")
        aac, ac3 = self.tracks(video)
        trashed = []
        with patch("mediaflo.audio_tracks.move_to_trash", side_effect=lambda path: trashed.append(Path(path).read_bytes()) or Path(path).unlink() or True):
            original = video.read_bytes()
            audio_tracks.remove_audio_tracks(video, [ac3["index"]], ac3["index"])
        self.assertEqual(trashed, [original])
        self.assertEqual([track["codec"] for track in self.tracks(video)], ["ac3"])

    def test_file_is_unchanged_when_the_trash_fails_the_check_fails_or_the_copy_is_cancelled(self):
        video = make_video(self.folder / "movie.mp4")
        original = video.read_bytes()
        aac, ac3 = self.tracks(video)
        with patch("mediaflo.audio_tracks.move_to_trash", return_value=False), self.assertRaisesRegex(RuntimeError, "trash"):
            audio_tracks.remove_audio_tracks(video, [ac3["index"]], ac3["index"])
        with patch("mediaflo.audio_tracks.check_copy", side_effect=RuntimeError("different")), self.assertRaisesRegex(RuntimeError, "different"):
            audio_tracks.remove_audio_tracks(video, [ac3["index"]], ac3["index"], trash=False)
        with self.assertRaises(audio_tracks.Cancelled):
            audio_tracks.remove_audio_tracks(video, [ac3["index"]], ac3["index"], trash=False, cancelled=lambda: True)
        with self.assertRaisesRegex(RuntimeError, "Keep at least one"):
            audio_tracks.remove_audio_tracks(video, [ac3["index"]], aac["index"], trash=False)
        self.assertEqual(video.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [video])

    def test_check_finds_a_copy_without_the_kept_tracks(self):
        video = make_video(self.folder / "movie.mp4")
        data = probe_media(video)
        aac, ac3 = audio_tracks.audio_tracks(data)
        with self.assertRaisesRegex(RuntimeError, "not the ones"):
            audio_tracks.check_copy(data, data, [ac3["index"]], ac3["index"])
        with self.assertRaisesRegex(RuntimeError, "default"):
            audio_tracks.check_copy(data, data, [aac["index"], ac3["index"]], ac3["index"])

    @unittest.skipUnless(mkv_tool("mkvmerge"), "mkvmerge is needed")
    def test_mkv_keeps_its_attachments_and_tags(self):
        source = make_video(self.folder / "source.mkv", ["-metadata", "title=Pilot"])
        cover = self.folder / "cover.jpg"
        cover.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 64)
        video = self.folder / "movie.mkv"
        subprocess.run([mkv_tool("mkvmerge"), "-q", "-o", str(video), "--attachment-name", "cover.jpg", "--attachment-mime-type",
                        "image/jpeg", "--attach-file", str(cover), str(source)], check=True)
        aac, ac3 = self.tracks(video)
        audio_tracks.remove_audio_tracks(video, [ac3["index"]], ac3["index"], trash=False)
        data = probe_media(video)
        (left,) = audio_tracks.audio_tracks(data)
        self.assertEqual((left["codec"], left["title"], left["default"]), ("ac3", "Surround", True))
        self.assertEqual((data["format"].get("tags") or {}).get("title"), "Pilot")
        self.assertEqual([(stream.get("tags") or {}).get("filename") for stream in data["streams"]
                          if (stream.get("disposition") or {}).get("attached_pic")], ["cover.jpg"])
        self.assertEqual([stream["codec_type"] for stream in data["streams"] if not (stream.get("disposition") or {}).get("attached_pic")],
                         ["video", "audio"])


@unittest.skipUnless(shutil.which("ffmpeg") and ffmpeg_executable(), "FFmpeg is needed")
class AudioLanguageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def languages(self, path):
        return [track["language"] for track in audio_tracks.audio_tracks(probe_media(path))]

    def test_mp4_has_only_its_language_bytes_changed(self):
        video = make_video(self.folder / "movie.mp4")
        tags = MP4(video)
        tags["©nam"] = ["Pilot"]
        tags.save()
        original = video.read_bytes()
        aac, ac3 = audio_tracks.audio_tracks(probe_media(video))
        audio_tracks.set_audio_languages(video, {aac["index"]: "ger", ac3["index"]: ""})
        self.assertEqual(self.languages(video), ["ger", ""])
        changed = video.read_bytes()
        self.assertEqual(len(changed), len(original))
        self.assertLessEqual(sum(a != b for a, b in zip(original, changed)), 4)
        self.assertEqual(MP4(video)["©nam"], ["Pilot"])
        self.assertEqual(list(self.folder.iterdir()), [video])

    def test_mp4_is_put_back_when_the_languages_do_not_read_back(self):
        video = make_video(self.folder / "movie.mp4")
        original = video.read_bytes()
        data = probe_media(video)
        with patch("mediaflo.audio_tracks.probe_media", side_effect=[data, data]), self.assertRaisesRegex(RuntimeError, "put back"):
            audio_tracks.set_audio_languages(video, {1: "jpn"})
        self.assertEqual(video.read_bytes(), original)

    def test_bad_codes_and_unknown_tracks_change_nothing(self):
        video = make_video(self.folder / "movie.mp4")
        original = video.read_bytes()
        for changes in ({1: "English"}, {1: "EN"}, {9: "jpn"}):
            with self.assertRaises(RuntimeError):
                audio_tracks.set_audio_languages(video, changes)
        self.assertEqual(video.read_bytes(), original)

    @unittest.skipUnless(mkv_tool("mkvpropedit"), "mkvpropedit is needed")
    def test_mkv_is_edited_in_place(self):
        video = make_video(self.folder / "movie.mkv", ["-metadata", "title=Pilot"])
        aac, ac3 = audio_tracks.audio_tracks(probe_media(video))
        audio_tracks.set_audio_languages(video, {ac3["index"]: "fre"})
        self.assertEqual(self.languages(video), ["eng", "fre"])
        self.assertEqual(list(self.folder.iterdir()), [video])
        self.assertEqual((probe_media(video)["format"].get("tags") or {}).get("title"), "Pilot")

    def test_only_tracks_whose_language_changes_are_planned(self):
        aac = {"index": 1, "codec": "aac", "language": "eng", "channels": 2, "title": ""}
        ac3 = {"index": 2, "codec": "ac3", "language": "", "channels": 6, "title": ""}
        kind = audio_tracks.track_kind
        self.assertEqual(audio_tracks.plan_languages([aac, ac3], {kind(aac): "eng", kind(ac3): "spa"}), ({2: "spa"}, ""))
        self.assertEqual(audio_tracks.plan_languages([aac], {kind(ac3): "spa"})[0], {})


@unittest.skipUnless(mkv_tool("mkvmerge") and shutil.which("ffmpeg") and ffmpeg_executable(), "MKVToolNix and FFmpeg are needed")
class MkvTrackOrderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_tracks_can_be_reordered_and_undo_restores_the_original_order_and_attachments(self):
        source = make_video(self.folder / "source.mkv", ["-metadata", "title=Pilot"])
        cover = self.folder / "cover.jpg"
        cover.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 64)
        video = self.folder / "movie.mkv"
        subprocess.run([mkv_tool("mkvmerge"), "-q", "--title", "Pilot", "-o", str(video), "--attachment-name", "cover.jpg",
                        "--attachment-mime-type", "image/jpeg", "--attach-file", str(cover), str(source)], check=True)
        original = probe_media(video)
        before = [(track["codec_type"], track.get("codec_name")) for track in audio_tracks.mkv_track_streams(original)]
        progress = []

        undo_order = audio_tracks.reorder_mkv_tracks(video, [2, 0, 1], progress.append)
        reordered = probe_media(video)
        self.assertEqual(undo_order, [1, 2, 0])
        self.assertEqual([(track["codec_type"], track.get("codec_name")) for track in audio_tracks.mkv_track_streams(reordered)],
                         [before[index] for index in (2, 0, 1)])
        self.assertEqual((audio_tracks.audio_tracks(reordered)[0]["title"], audio_tracks.audio_tracks(reordered)[1]["default"]),
                         ("Surround", True))
        self.assertEqual((reordered["format"].get("tags") or {}).get("title"), "Pilot")
        self.assertEqual([(stream.get("tags") or {}).get("filename") for stream in reordered["streams"]
                          if (stream.get("disposition") or {}).get("attached_pic")], ["cover.jpg"])
        self.assertEqual(progress[-1], 100)

        redo_order = audio_tracks.reorder_mkv_tracks(video, undo_order)
        restored = probe_media(video)
        self.assertEqual(redo_order, [2, 0, 1])
        self.assertEqual([(track["codec_type"], track.get("codec_name")) for track in audio_tracks.mkv_track_streams(restored)], before)

    def test_cancelled_remux_leaves_the_original_and_no_temporary_copy(self):
        source = make_video(self.folder / "source.mkv")
        original = source.read_bytes()
        with patch("mediaflo.audio_tracks.run_copy", side_effect=audio_tracks.Cancelled), self.assertRaises(audio_tracks.Cancelled):
            audio_tracks.reorder_mkv_tracks(source, [2, 0, 1])
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [source])


class TrackEditTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_mp4_default_moves_in_place_and_the_returned_values_put_it_back(self):
        video = make_video(self.folder / "movie.mp4")
        original = video.read_bytes()
        before = audio_tracks.edit_tracks(video, {1: {"default": False}, 2: {"default": True}})
        state = audio_tracks.track_state(probe_media(video))
        self.assertEqual((state[1]["default"], state[2]["default"]), (False, True))
        self.assertEqual(len(video.read_bytes()), len(original))
        audio_tracks.edit_tracks(video, before)
        self.assertEqual(video.read_bytes(), original)

    def test_mp4_refuses_fields_it_cannot_store(self):
        video = make_video(self.folder / "movie.mp4")
        original = video.read_bytes()
        for edits in ({1: {"forced": True}}, {2: {"name": "Commentary"}}):
            with self.assertRaises(RuntimeError):
                audio_tracks.edit_tracks(video, edits)
        self.assertEqual(video.read_bytes(), original)

    @unittest.skipUnless(mkv_tool("mkvpropedit"), "mkvpropedit is needed")
    def test_mkv_subtitle_flags_and_names_change_in_place(self):
        source = make_video(self.folder / "source.mp4")
        subtitles = self.folder / "english.srt"
        subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
        video = self.folder / "movie.mkv"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(source), "-i", str(subtitles), "-map", "0", "-map", "1", "-c", "copy",
                        "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", "title=English-SDH-FULL", "-y", str(video)], check=True)
        before = audio_tracks.edit_tracks(video, {3: {"forced": True, "hearing_impaired": True, "language": "fre", "name": ""},
                                                  2: {"name": "Commentary"}})
        state = audio_tracks.track_state(probe_media(video))
        self.assertEqual({key: state[3][key] for key in ("language", "name", "forced", "hearing_impaired")},
                         {"language": "fre", "name": "", "forced": True, "hearing_impaired": True})
        self.assertEqual(state[2]["name"], "Commentary")
        audio_tracks.edit_tracks(video, before)
        state = audio_tracks.track_state(probe_media(video))
        self.assertEqual((state[3]["language"], state[3]["name"], state[3]["forced"], state[2]["name"]), ("eng", "English-SDH-FULL", False, ""))


class AudioTracksDialogTests(unittest.TestCase):
    AAC = {"index": 1, "codec": "aac", "codec_text": "AAC", "language": "eng", "channels": 2, "channels_text": "2.0", "title": "",
           "bitrate": "", "default": True}
    AC3 = {"index": 2, "codec": "ac3", "codec_text": "AC3", "language": "eng", "channels": 6, "channels_text": "5.1",
           "title": "Surround", "bitrate": "640000", "default": False}

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, files):
        dialog = AudioTracksDialog(files)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def season(self):
        """Three episodes with stereo and surround tracks, and one with only stereo."""
        return [(f"e0{number}.mp4", [self.AAC, dict(self.AC3, bitrate=str(400000 + number))]) for number in (1, 2, 3)] + \
            [("e04.mp4", [self.AAC])]

    def test_one_choice_covers_every_selected_file(self):
        dialog = self.dialog(self.season())
        self.assertEqual(len(dialog.keeps), 2)
        self.assertIn("ENG · AC3 · 5.1 · “Surround” · in 3 of 4 files", [row["text"] for row in dialog.kind_rows.rows])
        self.assertFalse(dialog.state["canChange"])
        dialog.keeps[0].setChecked(False)
        self.assertEqual(dialog.default_kind(), ("ac3", "eng", 6, "Surround"))
        self.assertFalse(dialog.kind_rows.rows[0]["keep"])
        self.assertEqual([plan[1:3] for plan in dialog.changing()], [([2], 2)] * 3)
        self.assertIn("3 files will change. 1 is left alone", dialog.state["summary"])
        dialog.keeps[1].setChecked(False)
        self.assertFalse(dialog.state["canChange"])

    def test_table_shows_each_files_tracks_and_what_it_is_left_with(self):
        dialog = self.dialog(self.season())
        rows = dialog.table.rows
        self.assertEqual(dialog.headers, ["File", "ENG\nAAC 2.0", "ENG\nAC3 5.1\nSurround", "After"])
        self.assertEqual([row["cells"][1]["text"] for row in rows], ["✓ 400 kb/s", "✓ 400 kb/s", "✓ 400 kb/s", "—"])
        self.assertEqual(rows[0]["cells"][0]["text"], "✓ default")
        dialog.keeps[0].setChecked(False)
        rows = dialog.table.rows
        self.assertEqual(rows[0]["after"], "ENG · AC3 · 5.1 · “Surround” (default)")
        self.assertEqual(rows[3]["after"], "Left alone. It would have no audio tracks left.")
        self.assertEqual(rows[0]["cells"][0]["tint"], "red")
        self.assertEqual(rows[3]["cells"][0]["tint"], "")

    def test_choosing_another_default_alone_is_allowed(self):
        dialog = self.dialog([("movie.mp4", [self.AAC, self.AC3])])
        self.assertEqual(dialog.words["summary"], "movie.mp4")
        dialog.set_default(1)
        self.assertTrue(dialog.state["canChange"])
        self.assertEqual(dialog.state["action"], "Set default")
        self.assertEqual(dialog.state["actionIcon"], "check")

    def test_asks_twice_before_changing_anything(self):
        dialog = self.dialog(self.season())
        dialog.keeps[0].setChecked(False)
        with patch.object(dialog, "ask", side_effect=[True, False]) as ask:
            dialog.confirm()
        self.assertEqual(dialog.result(), 0)
        self.assertIn("3 files", ask.call_args_list[0].args[1])
        self.assertEqual(ask.call_args_list[1].args[1], "ARE YOU REALLY SURE?")
        self.assertIn("Remove: ENG · AAC · 2.0", ask.call_args_list[1].args[2])
        self.assertIn("trash", ask.call_args_list[1].args[2])
        with patch.object(dialog, "ask", side_effect=[False]) as ask:
            dialog.confirm()
        self.assertEqual((ask.call_count, dialog.result()), (1, 0))
        with patch.object(dialog, "ask", side_effect=[True, True]):
            dialog.confirm()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)


    def test_languages_dialog_applies_one_choice_per_kind_to_every_file(self):
        dialog = AudioLanguagesDialog(self.season())
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([dialog.chosen_code(number) for number in range(2)], ["eng", "eng"])
        self.assertFalse(dialog.state["canChange"])
        dialog.set_language(1, "German (ger)")
        self.assertEqual([plan[1:] for plan in dialog.plans()], [({2: "ger"}, "")] * 3 + [({}, "Its audio tracks already have these languages.")])
        self.assertEqual(dialog.state["summary"], "3 files will change.")
        dialog.set_language(0, "JPN")
        self.assertEqual(dialog.plans()[3][1], {1: "jpn"})
        dialog.set_language(0, "Klingon")
        self.assertFalse(dialog.state["canChange"])


@unittest.skipUnless(shutil.which("ffmpeg") and ffmpeg_executable(), "FFmpeg is needed")
class TrackDialogTests(unittest.TestCase):
    SRT = {"index": 3, "codec": "subrip", "codec_text": "SRT", "language": "eng", "title": "English-SDH-FULL",
           "default": False, "forced": False, "hearing_impaired": False}

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_subtitle_flags_apply_only_what_was_changed_and_mp4s_keep_their_language_and_default_only(self):
        other = dict(self.SRT, index=4, default=True)
        dialog = SubtitleTracksDialog([("movie.mkv", [self.SRT], True), ("movie.mp4", [other], False)])
        self.addCleanup(dialog.deleteLater)
        boxes = dialog.rows[0]["boxes"]
        boxes["forced"].setChecked(True)
        boxes["hearing_impaired"].setChecked(True)
        self.assertEqual(dialog.plans(), [("movie.mkv", {3: {"forced": True, "hearing_impaired": True}}, ""),
                                          ("movie.mp4", {}, "An MP4 cannot hold forced or SDH flags.")])
        dialog.set_language(0, "fre")
        self.assertEqual(dialog.plans()[1][1], {4: {"language": "fre"}})

    def test_track_names_change_every_track_with_that_name_in_mkvs_only(self):
        tracks = [{"index": 1, "name": "Encoded by XYZ"}, {"index": 2, "name": "Encoded by XYZ"}, {"index": 3, "name": "Commentary"}]
        dialog = TrackNamesDialog([("movie.mkv", tracks, True), ("movie.mp4", tracks, False)])
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.state["canChange"])
        dialog.set_name(dialog.names.index("Encoded by XYZ"), "")
        self.assertEqual(dialog.plans()[0][1], {1: {"name": ""}, 2: {"name": ""}})
        self.assertEqual(dialog.plans()[1][1], {})
        self.assertTrue(dialog.state["canChange"])

    def test_track_order_dialog_moves_tracks_and_enables_apply_only_when_changed(self):
        dialog = TrackOrderDialog("movie.mkv", [(0, "Video · H264"), (1, "Audio · AAC"), (2, "Subtitle · SRT")])
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.state["canChange"])
        dialog.move_track(2, -1)
        self.assertEqual(dialog.track_order(), [0, 2, 1])
        self.assertTrue(dialog.state["canChange"])
        dialog.move_track(1, 1)
        self.assertEqual(dialog.track_order(), [0, 1, 2])
        self.assertFalse(dialog.state["canChange"])

    def test_palette_finds_commands_with_every_typed_word(self):
        actions = [("Add files", "Ctrl+O", None), ("Match all files", "", None), ("Audio languages", "", None)]
        palette = CommandPalette(actions)
        self.addCleanup(palette.deleteLater)
        self.assertEqual([name for name, *_ in palette.matching("files")], ["Add files", "Match all files"])
        self.assertEqual([name for name, *_ in palette.matching("all fi")], ["Match all files"])
        self.assertEqual(palette.matching("zzz"), [])


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        from mediaflo.ui import MainWindow
        state = patch.object(MainWindow, "state_root", return_value=self.folder / "state")
        state.start()
        self.addCleanup(state.stop)
        self.window = MainWindow()
        self.addCleanup(self.window.deleteLater)

    def wait(self):
        deadline = time.monotonic() + 30
        while (self.window.busy or self.window.jobs.active) and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.window.busy or self.window.jobs.active, "Background task did not finish")

    def test_every_selected_file_keeps_the_chosen_kind_of_track(self):
        from mediaflo.core import Item
        first, second = make_video(self.folder / "e01.mp4"), make_video(self.folder / "e02.mp4")
        other = self.folder / "e03.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=2", "-f", "lavfi", "-i", "sine=d=2",
                        "-c:v", "libx264", "-c:a", "aac", "-ac", "2", "-metadata:s:a:0", "language=eng", "-y", str(other)], check=True)
        self.window.items = [Item(path) for path in (first, second, other)]
        self.window.refresh()
        self.window.table.selectAll()
        self.window.current = self.window.items[0]

        def choose(dialog):
            self.assertEqual(len(dialog.files), 3)
            dialog.keeps[0].setChecked(False)
            return QDialog.DialogCode.Accepted

        with patch.object(AudioTracksDialog, "exec", new=choose), \
             patch("mediaflo.audio_tracks.move_to_trash", side_effect=lambda path: Path(path).unlink() or True), \
             patch("mediaflo.ui.ResultsDialog") as results:
            self.window.change_audio_tracks()
            self.wait()
            self.wait()
        for path in (first, second):
            self.assertEqual([track["codec"] for track in audio_tracks.audio_tracks(probe_media(path))], ["ac3"])
        self.assertEqual([track["codec"] for track in audio_tracks.audio_tracks(probe_media(other))], ["aac"])
        self.assertEqual(self.window.items[0].media["audio"], "AC3")
        rows = results.call_args.args[2]
        self.assertEqual([row[:2] for row in rows], [("e01.mp4", "Done"), ("e02.mp4", "Done"), ("e03.mp4", "Not changed")])
        self.assertEqual(rows[2][2], "It would have no audio tracks left.")


    def test_selected_files_get_the_chosen_audio_language_and_the_file_card_shows_their_size(self):
        from mediaflo.core import Item
        first, second = make_video(self.folder / "e01.mp4"), make_video(self.folder / "e02.mkv")
        self.window.items = [Item(first), Item(second)]
        self.window.refresh()
        self.window.table.selectAll()
        self.window.current = self.window.items[0]

        def choose(dialog):
            dialog.set_language(1, "spa")
            return QDialog.DialogCode.Accepted

        with patch.object(AudioLanguagesDialog, "exec", new=choose), patch("mediaflo.ui.ResultsDialog"):
            self.window.change_audio_languages()
            self.wait()
            self.wait()
        expected = ["eng", "spa"] if mkv_tool("mkvpropedit") else ["eng", "eng"]
        self.assertEqual([track["language"] for track in audio_tracks.audio_tracks(probe_media(first))], ["eng", "spa"])
        self.assertEqual([track["language"] for track in audio_tracks.audio_tracks(probe_media(second))], expected)
        self.window.update_file_summary()
        self.assertIn(f"{first.stat().st_size / 1024:,.0f} KiB", self.window.file_summary.text())


if __name__ == "__main__":
    unittest.main()

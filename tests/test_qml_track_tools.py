from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from mediaflo.dialogs import AudioLanguagesDialog, AudioTracksDialog, SubtitleTracksDialog, TrackNamesDialog, language_code


class QmlTrackToolsTests(unittest.TestCase):
    AAC = {"index": 1, "codec": "aac", "codec_text": "AAC", "language": "eng", "channels": 2, "channels_text": "2.0", "title": "",
           "bitrate": "", "default": True}
    AC3 = {"index": 2, "codec": "ac3", "codec_text": "AC3", "language": "", "channels": 6, "channels_text": "5.1", "title": "",
           "bitrate": "", "default": False}
    SRT = {"index": 3, "codec": "subrip", "codec_text": "SRT", "language": "eng", "title": "", "default": False, "forced": False,
           "hearing_impaired": False}

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def keep(self, dialog):
        self.addCleanup(dialog.deleteLater)
        # Shown, so the lists have room and make their rows.
        dialog.show()
        self.app.processEvents()
        return dialog

    def find(self, dialog, name):
        # Items made by a Repeater or a ListView are only in the visual tree, so walk it rather than using findChild.
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def test_language_text_is_a_listed_name_the_tracks_own_code_or_a_typed_code(self):
        self.assertEqual(language_code("German (ger)"), "ger")
        self.assertEqual(language_code("Unknown language"), "")
        self.assertEqual(language_code(" SPA "), "spa")
        self.assertEqual(language_code("qaa", "qaa"), "qaa")
        self.assertIsNone(language_code(""))
        self.assertIsNone(language_code("German"))

    def test_audio_tracks_buttons_follow_the_choices_and_the_trash_option(self):
        dialog = self.keep(AudioTracksDialog([("movie.mkv", [self.AAC, self.AC3])]))
        remove = self.find(dialog, "audioTracksRemove")
        self.assertFalse(remove.property("enabled"))
        self.find(dialog, "audioKeep0").toggled.emit(False)
        self.assertEqual((dialog.keeps[0].isChecked(), dialog.default_kind()), (False, ("ac3", "", 6, "")))
        self.assertFalse(self.find(dialog, "audioDefault0").property("enabled"))
        self.assertTrue(remove.property("enabled"))
        self.assertEqual(remove.property("text"), "Remove tracks")
        self.assertEqual(remove.property("iconName"), "trash")
        self.find(dialog, "audioTrash").toggled.emit(False)
        self.assertFalse(dialog.trash.isChecked())
        with patch.object(dialog, "ask", side_effect=[True, True]) as ask:
            remove.clicked.emit()
        self.assertIn("cannot be recovered", ask.call_args_list[1].args[2])
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_audio_language_suggestion_and_typed_code_reach_the_plans(self):
        dialog = self.keep(AudioLanguagesDialog([("movie.mkv", [self.AAC, self.AC3])], None, {("ac3", "", 6, ""): "ger"}))
        self.assertEqual([row["suggestion"] for row in dialog.rows.rows], ["", "Use German (ger) (from subtitles)"])
        self.find(dialog, "audioSuggestion1").clicked.emit()
        self.assertEqual(self.find(dialog, "audioLanguage1").property("text"), "German (ger)")
        self.find(dialog, "audioLanguage0").edited.emit("xx")
        self.assertTrue(dialog.rows.rows[0]["invalid"])
        self.assertFalse(self.find(dialog, "audioLanguagesChange").property("enabled"))
        self.find(dialog, "audioLanguage0").edited.emit("jpn")
        self.assertEqual(dialog.plans(), [("movie.mkv", {1: "jpn", 2: "ger"}, "")])
        self.find(dialog, "audioLanguage0").submitted.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_subtitle_flag_and_track_name_fields_drive_the_plans(self):
        subtitles = self.keep(SubtitleTracksDialog([("movie.mkv", [self.SRT], True)]))
        self.find(subtitles, "subtitleFlag0_forced").toggled.emit(True)
        self.assertEqual(subtitles.plans(), [("movie.mkv", {3: {"forced": True}}, "")])
        self.assertTrue(self.find(subtitles, "subtitleTracksChange").property("enabled"))
        names = self.keep(TrackNamesDialog([("movie.mkv", [{"index": 1, "name": "Encoded by XYZ"}], True)]))
        self.find(names, "trackNamesClear").clicked.emit()
        self.assertEqual(self.find(names, "trackName0").property("text"), "")
        self.assertEqual(names.plans(), [("movie.mkv", {1: {"name": ""}}, "")])
        names.change()
        self.assertEqual(names.result(), QDialog.DialogCode.Accepted)


if __name__ == "__main__":
    unittest.main()

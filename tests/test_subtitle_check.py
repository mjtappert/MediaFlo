from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import tempfile
import unittest
from pathlib import Path

from mediaflo.core import SubtitleEntry, labelled_language, subtitle_concern
from mediaflo.subtitle_check import check_subtitle, check_subtitle_cached, detect_language


ENGLISH = " ".join(["What is this and where are you going with the car that we have in the garage today?"] * 6)
FRENCH = " ".join(["Je ne sais pas ce que vous voulez dire, mais nous pouvons le faire pour elle dans la maison."] * 6)


def srt(*cues):
    return "\n\n".join(f"{number}\n{timing}\n{text}".rstrip("\n") for number, (timing, text) in enumerate(cues, 1)) + "\n"


class SubtitleCheckTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def write(self, content, name="Movie.en.srt"):
        path = self.folder / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def levels(self, path, language="en"):
        return [level for level, _ in check_subtitle(path, language)]

    def test_a_clean_subtitle_has_no_problems(self):
        path = self.write(srt(("00:00:01,000 --> 00:00:02,000", "Hello."), ("00:00:03,000 --> 00:00:04,500", "Goodbye.")))
        self.assertEqual(check_subtitle(path, "en"), [])

    def test_empty_unreadable_and_cueless_files_are_red(self):
        self.assertEqual(self.levels(self.write("  \n")), ["red"])
        self.assertEqual(self.levels(self.write("just some text")), ["red"])
        self.assertEqual(self.levels(self.folder / "missing.srt"), ["red"])

    def test_timing_problems_are_orange_and_overlaps_yellow(self):
        path = self.write(srt(("00:00:05,000 --> 00:00:04,000", "Backwards."),
                              ("00:00:01,000 --> 00:00:02,000", "Out of order."),
                              ("00:00:01,500 --> 00:00:03,000", "Overlaps."),
                              ("00:00:0x,000 --> nonsense", "Malformed."),
                              ("00:00:09,000 --> 00:00:10,000", "")))
        messages = dict((message.split(" ", 1)[1], level) for level, message in check_subtitle(path, "en"))
        self.assertEqual(messages["cue ends before it starts."], "orange")
        self.assertEqual(messages["cue is out of order."], "orange")
        self.assertEqual(messages["cue has a malformed timestamp."], "orange")
        self.assertEqual(messages["cue overlaps the one before it."], "yellow")
        self.assertEqual(messages["cue has no text."], "yellow")
        self.assertEqual(self.levels(path)[0], "orange")

    def test_text_that_is_not_utf8_is_yellow(self):
        path = self.write(srt(("00:00:01,000 --> 00:00:02,000", "Café")).encode("cp1252"))
        self.assertEqual(self.levels(path), ["yellow"])

    def test_text_in_a_different_language_than_its_label_is_orange(self):
        path = self.write(srt(("00:00:01,000 --> 00:00:02,000", FRENCH)))
        issues = check_subtitle(path, "eng")
        self.assertEqual([level for level, _ in issues], ["orange"])
        self.assertIn("French", issues[0][1])
        self.assertEqual(check_subtitle(path, "fr"), [])
        self.assertEqual(check_subtitle(path, "ja"), [])

    def test_language_is_only_detected_from_enough_clear_text(self):
        self.assertEqual(detect_language(ENGLISH), "en")
        self.assertEqual(detect_language(FRENCH), "fr")
        self.assertEqual(detect_language("Hello there."), "")

    def test_results_are_cached_until_the_file_changes(self):
        path = self.write("  ")
        self.assertEqual([level for level, _ in check_subtitle_cached(path, "en")], ["red"])
        path.write_text(srt(("00:00:01,000 --> 00:00:02,000", "Hello there, this one is longer.")), encoding="utf-8")
        self.assertEqual(check_subtitle_cached(path, "en"), [])


class SubtitleConcernWithContentTests(unittest.TestCase):
    def test_content_problems_raise_the_concern_level(self):
        linked = SubtitleEntry(Path("Movie.en.srt"), Path("Movie.en.srt"))
        self.assertEqual(subtitle_concern([linked]), "")
        self.assertEqual(subtitle_concern([SubtitleEntry(Path("Movie.en.srt"), Path("Movie.en.srt"), issues=(("yellow", "x"),))]), "yellow")
        self.assertEqual(subtitle_concern([linked, SubtitleEntry(Path("b.srt"), None, "Skipped", issues=(("red", "empty"),))]), "red")

    def test_labelled_language_prefers_the_new_name_and_skips_caption_markers(self):
        self.assertEqual(labelled_language(SubtitleEntry(Path("Movie.SDH.srt"), Path("Movie.en.cc.srt"))), "en")
        self.assertEqual(labelled_language(SubtitleEntry(Path("Movie.fre.srt"), None)), "fr")
        self.assertEqual(labelled_language(SubtitleEntry(Path("Movie.srt"), None)), "")


if __name__ == "__main__":
    unittest.main()

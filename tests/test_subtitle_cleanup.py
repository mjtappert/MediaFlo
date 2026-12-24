from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import unittest
from pathlib import Path

from mediaflo.subtitle_cleanup import (DEFAULT_FIXES, clean, encoded, fix_line_breaks, fix_missing_spaces, fix_music_notes, fix_ocr,
                                       fix_spelling, note_evidence, parse, remove_extra_spaces, remove_font_colours,
                                       remove_formatting, remove_hearing_impaired, render)


def srt(*cues):
    """SRT bytes for cues given as (start second, end second, text)."""
    blocks = [f"{number}\r\n00:00:{start:02d},000 --> 00:00:{end:02d},000\r\n" + text.replace("\n", "\r\n")
              for number, (start, end, text) in enumerate(cues, 1)]
    return ("\r\n\r\n".join(blocks) + "\r\n").encode("utf-8")


class SubtitleCleanupTests(unittest.TestCase):
    def test_parsing_and_writing_keep_the_cues(self):
        text = "1\n00:00:01,000 --> 00:00:02,500 X1:10\nHello\nthere\n\n2\n00:00:03,000 --> 00:00:04,000\n<i>Bye</i>\n"
        cues = parse(text)
        self.assertEqual([(cue.number, cue.start, cue.end, cue.lines, cue.extra) for cue in cues],
                         [(1, "00:00:01,000", "00:00:02,500", ["Hello", "there"], " X1:10"), (2, "00:00:03,000", "00:00:04,000", ["<i>Bye</i>"], "")])
        self.assertEqual(render(cues, "\n"), text.replace("\n\n2", "\n\n2"))

    def test_music_notes_read_as_letters_or_punctuation_are_put_back(self):
        cues = parse("1\n00:00:01,000 --> 00:00:02,000\nJ Somewhere over the rainbow J\n\n"
                     "2\n00:00:03,000 --> 00:00:04,000\nJ Way up high\nand the dreams J\n\n"
                     "3\n00:00:05,000 --> 00:00:06,000\nJ That you dare to dream\n")
        context = {"note_evidence": note_evidence(cues)}
        self.assertEqual(context["note_evidence"], {"J"})
        self.assertEqual([fix_music_notes(cue.lines, context) for cue in cues],
                         [["♪ Somewhere over the rainbow ♪"], ["♪ Way up high", "and the dreams ♪"], ["♪ That you dare to dream ♪"]])
        self.assertEqual(fix_music_notes(["# Happy birthday to you #", "â™ª Garbled â™ª"], {}), ["♪ Happy birthday to you ♪", "♪ Garbled ♪"])
        self.assertEqual(fix_music_notes(["<i>¶ In italics ¶</i>"], {}), ["<i>♪ In italics ♪</i>"])

    def test_more_look_alikes_and_notes_come_in_pairs(self):
        cases = {"i'J Way up high i'J": "♪ Way up high ♪", "l'J A land I heard of 'J": "♪ A land I heard of ♪",
                 "♪ Take my love, take my land I": "♪ Take my love, take my land ♪", "♪ Take me where I cannot stand": "♪ Take me where I cannot stand ♪",
                 "Once in a lullaby ♪": "♪ Once in a lullaby ♪", "[ Take my love, take my land ]": "♪ Take my love, take my land ♪",
                 "s Take me where I cannot stand s": "♪ Take me where I cannot stand ♪", "& Burn the land and boil the sea &": "♪ Burn the land and boil the sea ♪",
                 "J You can't take the sky from me s": "♪ You can't take the sky from me ♪", "- J Hey, there J": "- ♪ Hey, there ♪"}
        self.assertEqual({line: fix_music_notes([line], {})[0] for line in cases}, cases)
        self.assertEqual(fix_music_notes(["♪ Take my love, take my land", "Take me where I cannot stand"], {}),
                         ["♪ Take my love, take my land", "Take me where I cannot stand ♪"])
        # A weak look-alike alone counts once the file has shown it uses it for notes.
        cues = parse("1\n00:00:01,000 --> 00:00:02,000\ns Take my love, take my land s\n\n2\n00:00:03,000 --> 00:00:04,000\ns Take me where I cannot stand\n")
        self.assertEqual(fix_music_notes(cues[1].lines, {"note_evidence": note_evidence(cues)}), ["♪ Take me where I cannot stand ♪"])

    def test_letters_and_punctuation_that_are_not_notes_are_left_alone(self):
        # Without lyrics seen in pairs, one J or # at a line's edge is not taken as a note.
        lines = ["J. Edgar was here.", "We're #1", "J and I left.", "J and I", "Plan B, J", "It costs $5 & more", "So am I", "s", "♪",
                 "[ door creaks ]", "[ MUSIC PLAYING LOUDLY ]", "& so on &"]
        self.assertEqual(fix_music_notes(lines, {"note_evidence": set()}), lines)
        self.assertEqual(fix_music_notes(["Is it you ?"], {"note_evidence": {"J"}}), ["Is it you ?"])

    def test_font_colours_and_formatting(self):
        line = '<font color="#ffff00"><i>Look</i></font> {\\c&H00FFFF&}out'
        self.assertEqual(remove_font_colours([line], {}), ["<i>Look</i> out"])
        self.assertEqual(remove_formatting(["{\\an8}<b>Top</b> <u>line</u>"], {}), ["Top line"])

    def test_ocr_errors_and_lower_case_i(self):
        self.assertEqual(fix_ocr(["lt's late. l'm sure l know.", "i'll go, if i can. ln the end"], {"language": "en"}),
                         ["It's late. I'm sure I know.", "I'll go, if I can. In the end"])
        self.assertEqual(fix_ocr(["l'm French"], {"language": "fr"}), ["l'm French"])

    def test_french_ocr_errors_for_il(self):
        lines = ["]] est parti.", "[[s sont là.", "|l faut partir, ||s arrivent.", "<i>]] y a</i>", "- ]] l'a vu.", "Prix : 5 || 6", "[[1]]"]
        self.assertEqual(fix_ocr(lines, {"language": "fr"}),
                         ["Il est parti.", "Ils sont là.", "Il faut partir, Ils arrivent.", "<i>Il y a</i>", "- Il l'a vu.", "Prix : 5 || 6", "[[1]]"])
        self.assertEqual(fix_ocr(["]] est parti."], {"language": "en"}), ["]] est parti."])

    def test_french_pipes_that_should_be_l_or_are_extra(self):
        cases = {"|le chat": "le chat", "|la maison": "la maison", "|les enfants": "les enfants", "|lui": "lui", "|lorsque tu viens": "lorsque tu viens",
                 "|l'a vu": "l'a vu", "|l faut": "Il faut", "|ls sont là": "Ils sont là", "|e chat": "le chat", "|a maison": "la maison",
                 "|es enfants": "les enfants", "|'homme": "l'homme", "e|le est là": "elle est là", "|ui aussi": "lui aussi", "ma|ade": "malade",
                 "a||ée": "allée", "<i>|e chat</i>": "<i>le chat</i>", "- |a fille": "- la fille", "a | b": "a | b", "Prix : 5 || 6": "Prix : 5 || 6"}
        self.assertEqual({line: fix_ocr([line], {"language": "fr"})[0] for line in cases}, cases)

    def test_text_typed_for_a_subtitle_is_its_final_text(self):
        data = srt((1, 2, "lt's late"), (3, 4, "Fine."))
        cleaned = clean(data, {"ocr"}, "en", edits={1: "It is late.\nVery late.", 2: "Fine."})
        self.assertEqual([(change.cue, change.fix, change.after) for change in cleaned.changes],
                         [(1, "ocr", "It's late"), (1, "edit", "It is late.\nVery late.")])
        self.assertIn("It is late.\r\nVery late.", cleaned.text)
        self.assertNotIn("Very late", clean(data, {"ocr"}, "en", skip={(1, "edit")}, edits={1: "It is late.\nVery late."}).text)

    def test_missing_and_extra_spaces(self):
        self.assertEqual(fix_missing_spaces(["Wait,what?Really.Yes.", "I don't know.I'm tired.", "Wait...what"], {}),
                         ["Wait, what? Really. Yes.", "I don't know. I'm tired.", "Wait... what"])
        # Numbers, times, abbreviations, and addresses keep their punctuation.
        lines = ["It's 1.50 at 3:30, e.g. here.", "Go to www.example.com now", "The U.S.A. and Mr.Smith"]
        self.assertEqual(fix_missing_spaces(lines, {})[:2], lines[:2])
        self.assertEqual(remove_extra_spaces(["  Too   many  spaces ,really !  ", "( aside )"], {}), ["Too many spaces,really!", "(aside)"])
        self.assertEqual(remove_extra_spaces(["Vraiment ? Oui ."], {"language": "fr"}), ["Vraiment ? Oui."])

    def test_line_breaks(self):
        self.assertEqual(fix_line_breaks(["Short line", "", "and another."], {}), ["Short line and another."])
        self.assertEqual(fix_line_breaks(["This line is much too long to fit on one line of a subtitle at all, really."], {}),
                         ["This line is much too long to fit on", "one line of a subtitle at all, really."])
        self.assertEqual(fix_line_breaks(["- Who's there?", "- Me."], {}), ["- Who's there?", "- Me."])

    def test_spelling_corrects_only_clear_mistakes(self):
        context = {"language": "en", "repeated_words": {"kaylee"}}
        self.assertEqual(fix_spelling(["I recieved the pakage, Mal. Thats wierd, alot."], context),
                         ["I received the package, Mal. That's weird, a lot."])
        # Names, slang, and words the file uses often are left alone.
        self.assertEqual(fix_spelling(["Kaylee said lol, Jayne."], context), ["Kaylee said lol, Jayne."])
        self.assertEqual(fix_spelling(["kaylee fixed it."], context), ["kaylee fixed it."])

    def test_hearing_impaired_text(self):
        self.assertEqual(remove_hearing_impaired(["[door creaks]", "JOHN: Who's there?", "(whispering) Hello"], {}),
                         ["Who's there?", "Hello"])

    def test_whole_files_with_overlaps_empty_cues_encoding_and_left_out_changes(self):
        data = srt((1, 4, "J Over the rainbow J"), (3, 5, "lt's here."), (6, 7, ""), (8, 9, "Fine."))
        cleaned = clean(data, set(DEFAULT_FIXES), "en")
        self.assertEqual([(change.cue, change.fix) for change in cleaned.changes],
                         [(1, "music"), (2, "ocr"), (1, "overlaps"), (3, "empty")])
        self.assertIn("00:00:01,000 --> 00:00:02,999\r\n♪ Over the rainbow ♪", cleaned.text)
        self.assertIn("3\r\n00:00:08,000 --> 00:00:09,000\r\nFine.", cleaned.text)
        kept = clean(data, set(DEFAULT_FIXES), "en", skip={(1, "music"), (3, "empty")})
        self.assertIn("J Over the rainbow J", kept.text)
        self.assertEqual(len(parse(kept.text)), 4)
        # A Windows-1252 file is saved as UTF-8 when its encoding is fixed, and otherwise kept as it was.
        latin = srt((1, 2, "Café")).decode().encode("cp1252")
        fixed = clean(latin, {"encoding"})
        self.assertEqual(encoded(fixed, latin), srt((1, 2, "Café")))
        unchanged = clean(latin, {"ocr"}, "en")
        self.assertEqual((unchanged.changes, unchanged.utf8), ([], False))
        garbled = srt((1, 2, "â™ª Song â™ª"))
        self.assertIn("♪ Song ♪", clean(garbled, {"encoding"}).text)
        with_mark = b"\xef\xbb\xbf" + srt((1, 2, "lt's"))
        self.assertTrue(encoded(clean(with_mark, {"ocr"}, "en"), with_mark).startswith(b"\xef\xbb\xbf1\r\n"))

    def test_replacements_ignored_words_and_timing(self):
        from mediaflo.subtitle_cleanup import apply_replacements, parse_replacements
        replacements = parse_replacements("Kaylie -> Kaylee\nno arrow here\nCaptian->Captain\n -> empty")
        self.assertEqual(replacements, [("Kaylie", "Kaylee"), ("Captian", "Captain")])
        self.assertEqual(apply_replacements(["Kaylie and Kaylies, Captian."], {"replacements": replacements}), ["Kaylee and Kaylies, Captain."])
        data = srt((10, 12, "I recieved it."))
        self.assertEqual(clean(data, {"spelling"}, "en", options={"ignored_words": {"recieved"}}).changes, [])
        timed = clean(data, {"timing"}, options={"shift_ms": -1500, "frame_rates": (25.0, 23.976)})
        self.assertEqual([(change.fix, change.after) for change in timed.changes], [("timing", "00:00:08,927 --> 00:00:11,013")])
        self.assertEqual(clean(data, {"timing"}, options={}).changes, [])

    def test_subtitles_are_cleaned_where_applying_put_them_and_undo_puts_them_back(self):
        import tempfile
        from mediaflo.history import History, undo_entry
        from mediaflo.subtitle_cleanup import clean_applied
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            before, after = folder / "old.en.srt", folder / "Library" / "New.en.srt"
            after.parent.mkdir()
            original = srt((1, 2, "J Over the rainbow J"))
            after.write_bytes(original)
            log = {"original": str(folder / "old.mp4"), "current": str(folder / "Library" / "New.mp4"), "created": [], "tags": None,
                   "had_artwork": False, "artwork": None, "replaced": [], "renames": [(str(before), str(after))]}
            self.assertEqual(clean_applied(log, [before], {"music"}), [])
            self.assertIn("♪ Over the rainbow ♪", after.read_text())
            history = History(folder / "history")
            history.record("Applied 1 file", [log])
            entry = history.batches()[-1]["entries"][0]
            undo_entry(entry)
            self.assertEqual(before.read_bytes(), original)


class SubtitleConversionTests(unittest.TestCase):
    def test_ass_and_webvtt_become_srt(self):
        from mediaflo.subtitle_convert import convert_to_srt
        ass = (b"[Script Info]\nTitle: x\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
               b"Dialogue: 0,0:00:05.20,0:00:07.50,Default,,0,0,0,,{\\an8}{\\i1}Hello,{\\i0} there.\\NNext\n"
               b"Comment: 0,0:00:06.00,0:00:07.00,Default,,0,0,0,,not shown\n"
               b"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\pos(1,1)}First, by time\n")
        self.assertEqual(convert_to_srt(ass, ".ass"), ("1\r\n00:00:01,000 --> 00:00:02,000\r\nFirst, by time\r\n\r\n"
                                                       "2\r\n00:00:05,200 --> 00:00:07,500\r\n<i>Hello,</i> there.\r\nNext\r\n", 2))
        vtt = ("WEBVTT\n\nNOTE a note\n\nSTYLE\n::cue { color: red }\n\nintro\n00:01.000 --> 00:02.500 align:start\n"
               "<v Mal>Take us out,</v> <c.yellow>Wash</c>.\n<i>Quietly</i> &amp; fast\n\n00:00:03.000 --> 00:00:04.000\nKara<00:00:03.500>oke\n").encode()
        self.assertEqual(convert_to_srt(vtt, ".vtt"), ("1\r\n00:00:01,000 --> 00:00:02,500\r\nTake us out, Wash.\r\n<i>Quietly</i> & fast\r\n\r\n"
                                                       "2\r\n00:00:03,000 --> 00:00:04,000\r\nKaraoke\r\n", 2))


if __name__ == "__main__":
    unittest.main()


class SubtitlePictureTests(unittest.TestCase):
    def test_pictures_are_matched_by_start_then_number_and_stay_in_their_folder(self):
        import json
        import tempfile
        from mediaflo.cleanup_dialog import load_pictures, match_pictures
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            kept = root / "kept"
            kept.mkdir()
            for name in ("1.png", "2.png"):
                (kept / name).touch()
            (root / "outside.png").touch()
            (kept / "pictures.json").write_text(json.dumps({"cues": [
                {"number": 1, "start": 1.0, "pictures": [{"source": "1.png"}]},
                {"number": 3, "start": 9.0, "pictures": [{"read": "2.png"}]},
                {"number": 4, "start": 12.0, "pictures": [{"source": "../outside.png"}]}]}))
            listed = load_pictures(kept / "pictures.json")
            self.assertEqual([(number, start) for number, start, _ in listed], [(1, 1000), (3, 9000)])
            self.assertEqual(listed[0][2][0]["source"], listed[0][2][0]["read"])
            # Cue 1 moved to 2 but kept its start; cue 3's start changed, so its number finds it.
            srt = ("2\n00:00:01,000 --> 00:00:02,000\nHello\n\n"
                   "3\n00:00:08,000 --> 00:00:09,500\nThere\n").encode()
            matched = match_pictures(srt, listed)
            self.assertEqual(sorted(matched), [2, 3])
            self.assertTrue(matched[2][0]["source"].endswith("/kept/1.png"))
            self.assertTrue(matched[3][0]["read"].endswith("/kept/2.png"))
            self.assertEqual(load_pictures(root / "missing.json"), [])

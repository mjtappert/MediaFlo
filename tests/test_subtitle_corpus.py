from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import unittest

from mediaflo import i18n
from mediaflo.subtitle_cleanup import DEFAULT_FIXES, FIXES, clean, fix_name
from mediaflo.subtitle_ocr import OCR_WORDS, names, spelling_dictionary, word_list
from tests import corpus_check
from tests.subtitle_corpus import CORRECT, ERRORS

# Errors the dictionary cannot see: the wrong word is a word too (carne, Tum, tres, Adios), or accents it cannot know.
LIMITS = {"He carne horne.", "Tum left at the corner.", "Elle est tres gentille.", "Adios, amigo."}


class OcrCorpusTests(unittest.TestCase):
    def test_no_fix_changes_correct_text(self):
        everything = set(FIXES) - corpus_check.CHOSEN
        for name, fixes, defaults_only in (("the usual fixes", set(DEFAULT_FIXES), True), ("every fix", everything, False)):
            with self.subTest(fixes=name):
                self.assertEqual(corpus_check.false_positives(fixes, defaults_only), [])

    def test_the_usual_fixes_put_most_errors_right(self):
        results = corpus_check.fixed_errors(DEFAULT_FIXES)
        fixed = sum(1 for _, result in results if result is None)
        self.assertGreaterEqual(fixed, 190, [(entry[2], result) for entry, result in results if result is not None][:5])

    def test_with_the_optional_fix_each_error_needs_only_the_known_limits_are_left(self):
        results = corpus_check.fixed_errors(DEFAULT_FIXES, optional=True)
        left = {entry[2] for entry, result in results if result is not None}
        self.assertEqual(left, LIMITS)
        self.assertGreaterEqual(len(ERRORS), 200)

    def test_every_corpus_error_covers_a_language_and_the_four_languages_have_correct_text(self):
        self.assertEqual({entry[1] for entry in ERRORS}, {"en", "fr", "es", "de"})
        self.assertEqual({language for language, _ in CORRECT}, {"en", "fr", "es", "de"})

    def test_text_that_is_fixed_stays_as_it_is_fixed(self):
        everything = set(FIXES) - corpus_check.CHOSEN
        for fixes in (set(DEFAULT_FIXES), everything):
            for kind, language, before, after in ERRORS:
                if isinstance(after, str) and kind not in ("hearing",):
                    self.assertEqual([text for _, _, text in corpus_check.run(language, after, fixes)], [after], (kind, after))

    def test_every_fix_has_a_name_and_description_in_every_language(self):
        for language in ("fr", "es", "de"):
            catalog = i18n.catalog(language)
            missing = [text for name, description, _, _ in FIXES.values() for text in (name, description) if text not in catalog]
            self.assertEqual(missing, [], language)

    def test_every_fix_is_named_in_the_change_list(self):
        for key in FIXES:
            self.assertEqual(fix_name(key), FIXES[key][0])
        self.assertEqual(len({name for name, *_ in FIXES.values()}), len(FIXES))


class WordListTests(unittest.TestCase):
    def test_each_language_has_a_word_list_and_names_with_the_license_noted(self):
        for language in ("en", "fr", "es", "de"):
            with self.subTest(language=language):
                for name in (f"{language}.tsv", f"names_{language}.txt"):
                    header = "\n".join((OCR_WORDS / name).read_text(encoding="utf-8").splitlines()[:3])
                    self.assertIn("Subtitle Edit", header)
                    self.assertIn("MIT License", header)
                self.assertGreater(len(word_list(language)), 100)
                self.assertGreater(len(names(language)), 500)

    def test_a_word_in_the_dictionary_is_never_a_wrong_word_in_a_list(self):
        for language in ("en", "fr", "es", "de"):
            checker = spelling_dictionary(language)
            known = [wrong for wrong in word_list(language) if wrong.lower() in checker]
            self.assertEqual(known, [], language)


def texts(language, before, *fixes):
    return [text for _, _, text in corpus_check.run(language, before, set(fixes))]


class NewFixTests(unittest.TestCase):
    def test_tags_are_not_read_as_text(self):
        self.assertEqual(texts("en", "<i>Hello there.</i>", "ocr"), ["<i>Hello there."  + "</i>"])
        self.assertEqual(texts("en", "<i>lt's late, l know.</i>", "ocr"), ["<i>It's late, I know.</i>"])
        self.assertEqual(texts("en", "Use it, i.e. this one.", "ocr"), ["Use it, i.e. this one."])

    def test_a_number_read_with_letters_is_a_number(self):
        self.assertEqual(texts("en", "Wait lO minutes, then 1OO more at 1O:3O.", "ocr"), ["Wait 10 minutes, then 100 more at 10:30."])
        self.assertEqual(texts("en", "Room 101 and 1080p at 10:30 and lOl", "ocr"), ["Room 101 and 1080p at 10:30 and lOl"])

    def test_names_are_not_put_right_by_the_dictionary(self):
        self.assertEqual(texts("en", "Iain and Ilya met Ilsa. Iggy said hi.", "ocr_letters", "ocr", "ocr_words"),
                         ["Iain and Ilya met Ilsa. Iggy said hi."])
        # A word the file uses often is a name or slang, not a misreading.
        many = [(1000 * i, 1000 * i + 900, "Look at Iook.") for i in range(1, 5)]
        self.assertEqual([text for _, _, text in corpus_check.run("en", many, {"ocr_letters"})], ["Look at Iook."] * 4)

    def test_a_word_with_two_likely_fixes_is_left_alone_unless_one_is_far_more_common(self):
        self.assertEqual(texts("en", "Don't Iie to me.", "ocr_letters"), ["Don't lie to me."])
        self.assertEqual(texts("en", "A sharp bIade.", "ocr_letters"), ["A sharp blade."])

    def test_french_spacing_is_left_alone_and_added_only_when_asked(self):
        self.assertEqual(texts("fr", "Pourquoi ? Vraiment : oui !", "extra_spaces", "spaces", "ocr"), ["Pourquoi ? Vraiment : oui !"])
        self.assertEqual(texts("fr", "Pourquoi? Il est 10:30! Vraiment: oui!", "french_spacing"), ["Pourquoi ? Il est 10:30 ! Vraiment : oui !"])
        self.assertEqual(texts("en", "Why? Really: yes!", "french_spacing"), ["Why? Really: yes!"])

    def test_english_has_no_space_before_punctuation(self):
        self.assertEqual(texts("en", "Why ? Really : yes !", "extra_spaces"), ["Why? Really: yes!"])

    def test_spanish_marks(self):
        self.assertEqual(texts("es", "¿Qué haces? iHola! jNo!", "marks"), ["¿Qué haces? ¡Hola! ¡No!"])
        self.assertEqual(texts("es", "Mi iPhone? y el iPad!", "marks"), ["Mi iPhone? y el iPad!"])
        self.assertEqual(texts("es", "Sr. García?", "missing_marks"), ["Sr. García?"])
        self.assertEqual(texts("es", "Hola, qué tal?", "missing_marks"), ["¿Hola, qué tal?"])
        self.assertEqual(texts("es", "Dijo que sí, y qué tal?", "missing_marks"), ["¿Dijo que sí, y qué tal?"])
        self.assertEqual(texts("en", "iHola! What?", "marks", "missing_marks"), ["iHola! What?"])

    def test_german_eszett_and_i(self):
        self.assertEqual(texts("de", "Ich weiB, dass lhr da seid. lhr seid da.", "ocr"), ["Ich weiß, dass ihr da seid. Ihr seid da."])
        self.assertEqual(texts("de", "AB und Bad und DaB", "ocr"), ["AB und Bad und Daß"])

    def test_the_file_decides_between_straight_and_curly_quotes_and_dashes(self):
        curly = [(1000, 2000, "It’s Tom’s."), (3000, 4000, "I don't know."), (5000, 6000, "We’re here.")]
        self.assertEqual([text for _, _, text in corpus_check.run("en", curly, {"quotes"})], ["It’s Tom’s.", "I don’t know.", "We’re here."])
        straight = [(1000, 2000, "It's Tom's."), (3000, 4000, "I don’t know."), (5000, 6000, "We're here.")]
        self.assertEqual([text for _, _, text in corpus_check.run("en", straight, {"quotes"})], ["It's Tom's.", "I don't know.", "We're here."])
        tight = [(1000, 3000, "-Hi.\n-Hello."), (4000, 6000, "-Bye.\n- See you.")]
        self.assertEqual([text for _, _, text in corpus_check.run("en", tight, {"dashes"})], ["-Hi.\n-Hello.", "-Bye.\n-See you."])
        self.assertEqual(texts("en", "- It's -5 degrees.\n- No, -5.", "dashes"), ["- It's -5 degrees.\n- No, -5."])

    def test_ellipsis_style_follows_the_file(self):
        mixed = [(1000, 2000, "Wait… yes…"), (3000, 4000, "Well... no")]
        self.assertEqual([text for _, _, text in corpus_check.run("en", mixed, {"ellipsis_style"})], ["Wait… yes…", "Well… no"])

    def test_ellipses_in_addresses_and_numbers_are_left_alone(self):
        self.assertEqual(texts("en", "Go to a..b.com or 1..2 or ../x", "ellipsis"), ["Go to a..b.com or 1..2 or ../x"])
        self.assertEqual(texts("en", "Hmm.... yes", "ellipsis"), ["Hmm.... yes"])

    def test_italics_tags_are_put_right_across_lines(self):
        self.assertEqual(texts("en", "<i>One\nTwo</i> and</i> <b>bold", "italics"), ["<i>One\nTwo</i> and <b>bold</b>"])
        self.assertEqual(texts("en", "<i>One</i>\n<i>Two</i>", "italics"), ["<i>One</i>\n<i>Two</i>"])
        self.assertEqual(texts("en", "<i>One\nTwo</i>", "italics_lines"), ["<i>One</i>\n<i>Two</i>"])

    def test_hearing_text_over_two_lines_and_dashes_go(self):
        self.assertEqual(texts("en", "[phone\nrings] Hello?", "hearing"), ["Hello?"])
        self.assertEqual(texts("en", "- (SIGHS)\n- Fine.", "hearing"), ["Fine."])
        self.assertEqual(texts("en", "- No.\n- Yes.", "hearing"), ["- No.\n- Yes."])
        self.assertEqual(texts("en", "Time: 10:30. Note: it's fine.", "hearing"), ["Time: 10:30. Note: it's fine."])

    def test_a_word_split_with_a_hyphen_is_joined(self):
        self.assertEqual(texts("en", "It is some-\nthing real.", "hyphen_split"), ["It is something real."])
        self.assertEqual(texts("en", "A well-\nknown actor.", "hyphen_split"), ["A well-known actor."])
        self.assertEqual(texts("en", "- Hi -\n- Hello", "hyphen_split"), ["- Hi -\n- Hello"])
        self.assertEqual(texts("en", "Wait-\nAnd then.", "hyphen_split"), ["Wait-\nAnd then."])

    def test_line_breaks_even_out_three_lines_and_a_word_left_alone(self):
        self.assertEqual(texts("en", "I don't think that you understand\nwhat I am trying to say\nto you right now.", "line_breaks"),
                         ["I don't think that you understand what\nI am trying to say to you right now."])
        self.assertEqual(texts("en", "- Where are you going to be tonight?\n- Home.", "line_breaks"), ["- Where are you going to be tonight?\n- Home."])
        self.assertEqual(texts("en", "I wonder what you were thinking about all this time\nnow.", "line_breaks"),
                         ["I wonder what you were thinking\nabout all this time now."])

    def test_all_capitals_only_in_a_file_that_has_lower_case(self):
        caps = [(1000, 2000, "THE MAN WENT HOME."), (3000, 4000, "SO DID I.")]
        self.assertEqual([text for _, _, text in corpus_check.run("en", caps, {"all_caps"})], ["THE MAN WENT HOME.", "SO DID I."])
        mixed = [(1000, 2000, "Hello, how are you?"), (3000, 4000, "I am fine, thank you."), (5000, 6000, "SO DID I AND MY FRIEND."),
                 (7000, 8000, "STOP!"), (9000, 10000, "Good night.")]
        self.assertEqual([text for _, _, text in corpus_check.run("en", mixed, {"all_caps"})][2:4], ["So did I and my friend.", "STOP!"])

    def test_accents_are_restored_only_when_asked_and_only_to_unknown_words(self):
        self.assertEqual(texts("fr", "Il est tres tard, apres tout.", "accents"), ["Il est très tard, après tout."])
        self.assertEqual(texts("fr", "Il est tres tard, apres tout.", "ocr_letters"), ["Il est tres tard, apres tout."])
        self.assertEqual(texts("de", "Ich bin mude.", "accents"), ["Ich bin müde."])
        self.assertEqual(texts("es", "Hola, carino.", "accents"), ["Hola, cariño."])
        self.assertEqual(texts("en", "Hola, carino.", "accents"), ["Hola, carino."])

    def test_spelling_leaves_names_dropped_letters_and_spanish_alone(self):
        self.assertEqual(texts("en", "Iggy is goin' home.", "spelling"), ["Iggy is goin' home."])
        self.assertEqual(texts("es", "Dame lo que quiero.", "spelling"), ["Dame lo que quiero."])


class TimingFixTests(unittest.TestCase):
    def times(self, cues, *fixes):
        return [(start, end) for start, end, _ in corpus_check.run("en", cues, set(fixes))]

    def test_a_subtitle_that_ends_before_it_starts_or_is_too_short_is_lengthened_as_far_as_the_next_allows(self):
        cues = [(1000, 900, "A"), (1100, 1300, "B"), (5000, 5100, "C"), (5200, 5200, "D")]
        self.assertEqual(self.times(cues, "durations"), [(1000, 1099), (1100, 2100), (5000, 5199), (5200, 6200)])
        self.assertEqual(self.times([(1000, 1200, "A"), (3000, 3600, "B")], "durations"), [(1000, 2000), (3000, 3600)])

    def test_gaps_shorter_than_two_frames_are_widened_unless_that_leaves_too_little(self):
        cues = [(1000, 2000, "A"), (2020, 3000, "B"), (3050, 3100, "C"), (3140, 4000, "D")]
        self.assertEqual(self.times(cues, "gaps"), [(1000, 1936), (2020, 3000), (3050, 3100), (3140, 4000)][:1] + [(2020, 2966), (3050, 3100), (3140, 4000)])

    def test_repeated_subtitles_join_but_a_repeat_after_a_pause_or_in_other_tags_does_not(self):
        cues = [(1000, 2000, "No."), (2050, 3000, "no."), (3500, 4000, "No."), (4000, 5000, "<i>No.</i>")]
        found = corpus_check.run("en", cues, {"duplicates"})
        self.assertEqual(found, [(1000, 3000, "No."), (3500, 4000, "No."), (4000, 5000, "<i>No.</i>")])

    def test_numbers_that_skip_or_repeat_are_numbered_again(self):
        data = b"1\n00:00:01,000 --> 00:00:02,000\nA\n\n1\n00:00:03,000 --> 00:00:04,000\nB\n\n7\n00:00:05,000 --> 00:00:06,000\nC\n"
        cleaned = clean(data, {"numbering"}, "en")
        self.assertEqual([(change.cue, change.fix) for change in cleaned.changes], [(0, "numbering")])
        self.assertTrue(cleaned.text.startswith("1\n00:00:01,000") and "\n3\n00:00:05,000" in cleaned.text, cleaned.text)
        self.assertEqual(clean(cleaned.text.encode(), {"numbering"}, "en").changes, [])

    def test_a_subtitle_of_only_a_stray_mark_is_removed_but_dots_and_questions_stay(self):
        cues = [(1000, 2000, "|"), (3000, 4000, "..."), (5000, 6000, "?"), (7000, 8000, "- _ -"), (9000, 10000, "Fine.")]
        self.assertEqual([text for _, _, text in corpus_check.run("en", cues, {"empty"})], ["...", "?", "Fine."])

    def test_leaving_out_a_word_fix_leaves_out_the_later_ones_for_that_subtitle_only(self):
        cues = corpus_check.srt([(1000, 2000, "lt's late wlth tirne"), (3000, 4000, "lt's late wlth tirne")])
        fixes = {"ocr", "ocr_words", "ocr_letters"}
        every = clean(cues, fixes, "en")
        self.assertEqual([(change.cue, change.fix) for change in every.changes], [(1, "ocr"), (1, "ocr_words"), (1, "ocr_letters"), (2, "ocr"), (2, "ocr_words"), (2, "ocr_letters")])
        skipped = clean(cues, fixes, "en", skip={(1, "ocr")})
        self.assertEqual([(change.cue, change.fix) for change in skipped.changes], [(2, "ocr"), (2, "ocr_words"), (2, "ocr_letters")])
        self.assertIn("lt's late wlth tirne", skipped.text)
        later = clean(cues, fixes, "en", skip={(1, "ocr_letters")})
        self.assertIn("It's late with tirne", later.text)

    def test_each_change_can_be_left_out(self):
        cues = corpus_check.srt([(1000, 1100, "A"), (1200, 2000, "A"), (3000, 4000, "B")])
        every = clean(cues, {"duplicates", "durations"}, "en")
        self.assertEqual([(change.cue, change.fix) for change in every.changes], [(2, "duplicates")])
        skipped = clean(cues, {"duplicates", "durations"}, "en", skip={(2, "duplicates")})
        self.assertEqual([(change.cue, change.fix) for change in skipped.changes], [(1, "durations")])


if __name__ == "__main__":
    unittest.main()

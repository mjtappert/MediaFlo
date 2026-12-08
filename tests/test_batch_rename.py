from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediaflo.batch_rename import pattern_names, rename_entry, rename_plan
from mediaflo.core import SubtitleOptions, guess


class BatchRenameTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.items = []
        for number in range(812, 817):
            path = self.folder / f"FLINTSTONES{number}.mp4"
            path.write_bytes(b"video")
            self.items.append(guess(path))

    def plan(self, pattern, include_subtitles=True, step=1):
        return rename_plan(self.items, pattern, step, include_subtitles, SubtitleOptions(), self.items)

    def test_counter_and_original_tokens_preserve_extensions(self):
        names = pattern_names(self.items, "The Flintstones - S02E<Inc Nr:01>")
        self.assertEqual(names[0], "The Flintstones - S02E01.mp4")
        self.assertEqual(names[-1], "The Flintstones - S02E05.mp4")
        names = pattern_names(self.items[:2], "<Original> - <Inc Nr:009>", 2)
        self.assertEqual(names, ["FLINTSTONES812 - 009.mp4", "FLINTSTONES813 - 011.mp4"])

    def test_subtitles_of_one_title_share_a_number_in_each_language(self):
        disc = "THE_FLINTSTONES_THE_COMPLETE_SERIES_DISC_3"
        items = []
        for name in (f"{disc}.Title201_eng_4608.srt", f"{disc}.Title201_fra_4608.srt", f"{disc}.Title202_eng_4608.srt",
                     f"{disc}.Title202_fra_4608.srt"):
            (self.folder / name).write_text("subtitle")
            items.append(guess(self.folder / name))
        pattern = "The Flintstones - S03E<Inc Nr:01>"
        self.assertEqual(pattern_names(items, pattern, share=True), ["The Flintstones - S03E01.en.srt", "The Flintstones - S03E01.fr.srt",
                                                                     "The Flintstones - S03E02.en.srt", "The Flintstones - S03E02.fr.srt"])
        self.assertEqual(pattern_names(items, pattern)[1], "The Flintstones - S03E02.fr.srt")
        plan = rename_plan(items, pattern, 1, True, SubtitleOptions(), items, share=True)
        self.assertEqual([entry.target.name for entry in plan][:2], ["The Flintstones - S03E01.en.srt", "The Flintstones - S03E01.fr.srt"])
        # Two files that would still get the same name are refused, as before.
        (self.folder / f"{disc}.Title201_eng_9999.srt").write_text("another")
        with self.assertRaisesRegex(ValueError, "same destination"):
            rename_plan([items[0], guess(self.folder / f"{disc}.Title201_eng_9999.srt")], pattern, 1, True, SubtitleOptions(), items, share=True)

    def test_invalid_pattern_and_duplicate_destination_are_rejected(self):
        for pattern in ("", "../bad", "<Unknown>", "trailing.", "<Inc Nr:>"):
            with self.subTest(pattern=pattern), self.assertRaises(ValueError):
                self.plan(pattern)
        with self.assertRaisesRegex(ValueError, "same destination"):
            self.plan("same name")

    def test_existing_destinations_and_symlinks_are_never_overwritten(self):
        existing = self.folder / "The Flintstones - S02E01.mp4"
        existing.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.plan("The Flintstones - S02E<Inc Nr:01>")
        self.assertEqual(existing.read_bytes(), b"keep")
        self.items[0].path.unlink()
        self.items[0].path.symlink_to(self.items[1].path)
        with self.assertRaisesRegex(ValueError, "regular video"):
            self.plan("other <Inc Nr:01>")

    def test_renames_unmatched_video_and_matching_subtitles_without_tagging(self):
        subtitle = self.folder / "FLINTSTONES812.en.sdh.srt"
        subtitle.write_bytes(b"subtitle")
        entry = self.plan("The Flintstones - S02E<Inc Nr:01>")[0]
        self.assertEqual(rename_entry(entry), [])
        self.assertEqual(entry.item.path.name, "The Flintstones - S02E01.mp4")
        self.assertEqual(entry.item.path.read_bytes(), b"video")
        self.assertEqual((self.folder / "The Flintstones - S02E01.en.cc.srt").read_bytes(), b"subtitle")
        self.assertFalse(subtitle.exists())
        self.assertFalse((self.folder / "FLINTSTONES812.mp4").exists())

    def test_subtitle_collisions_and_missing_language_block_plan(self):
        subtitle = self.folder / "FLINTSTONES812.srt"
        subtitle.touch()
        with self.assertRaisesRegex(ValueError, "Missing language"):
            self.plan("episode <Inc Nr:01>")
        self.assertEqual(len(self.plan("episode <Inc Nr:01>", include_subtitles=False)), 5)
        subtitle.rename(self.folder / "FLINTSTONES812.en.srt")
        (self.folder / "episode 01.en.srt").touch()
        with self.assertRaises(FileExistsError):
            self.plan("episode <Inc Nr:01>")

    def test_link_failure_rolls_back_before_removing_originals(self):
        subtitle = self.folder / "FLINTSTONES812.en.srt"
        subtitle.touch()
        entry = self.plan("episode <Inc Nr:01>")[0]
        import os
        real_link = os.link

        def link(old, new, **kwargs):
            if old == entry.item.path:
                raise OSError("video link failed")
            return real_link(old, new, **kwargs)

        real_rename = os.rename

        def rename(old, new):
            if old == entry.item.path:
                raise OSError("video rename failed")
            return real_rename(old, new)

        with patch("mediaflo.batch_rename.os.link", side_effect=link), patch("mediaflo.batch_rename.os.rename", side_effect=rename), \
             self.assertRaises(OSError):
            rename_entry(entry)
        self.assertTrue(subtitle.exists())
        self.assertTrue(entry.item.path.exists())
        self.assertFalse((self.folder / "episode 01.en.srt").exists())

    def test_renames_work_where_hard_links_are_not_supported(self):
        subtitle = self.folder / "FLINTSTONES812.en.srt"
        subtitle.write_text("captions")
        entry = self.plan("episode <Inc Nr:01>")[0]
        old = entry.item.path
        with patch("mediaflo.batch_rename.os.link", side_effect=OSError("hard links are not supported")):
            self.assertEqual(rename_entry(entry), [])
        self.assertFalse(old.exists())
        self.assertEqual(entry.item.path.read_bytes(), b"video")
        self.assertEqual((self.folder / "episode 01.en.srt").read_text(), "captions")

    def test_original_cleanup_failure_keeps_both_files_and_warns(self):
        entry = self.plan("episode <Inc Nr:01>")[0]
        old = entry.item.path
        original_unlink = Path.unlink

        def unlink(path, *args, **kwargs):
            if path == old:
                raise OSError("permission denied")
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", unlink):
            warnings = rename_entry(entry)
        self.assertIn("Both copies remain", warnings[0])
        self.assertEqual(old.read_bytes(), b"video")
        self.assertEqual(entry.item.path.read_bytes(), b"video")


if __name__ == "__main__":
    unittest.main()


class ShowFromNamesTests(unittest.TestCase):
    def shows(self, *names):
        from mediaflo.batch_rename import show_from_names
        return show_from_names([guess(Path(name)) for name in names])

    def test_episodes_ripped_files_and_show_folders_give_the_show(self):
        self.assertEqual(self.shows("/x/the.office.us.s02e03.720p.mkv", "/x/the.office.us.s02e04.720p.mkv"), ("The Office US", 2, 3))
        self.assertEqual(self.shows("/x/Firefly - S01E05 - Safe.mkv"), ("Firefly", 1, 5))
        # Ripped files: the words before a title code, without a disc label's abbreviation or disc words.
        self.assertEqual(self.shows("/rips/The Jetsons Cs Abc214.mp4", "/rips/The Jetsons Cs Abc215.mp4"), ("The Jetsons", 1, 1))
        self.assertEqual(self.shows("/rips/THE_JETSONS_CSR_ABC214.mkv"), ("The Jetsons", 1, 1))
        self.assertEqual(self.shows("/rips/Star Trek Tng S3 Xy091.mkv"), ("Star Trek", 3, 1))
        self.assertEqual(self.shows("/rips/Frasier Season 4 Disc 2 Title03.mkv"), ("Frasier", 4, 1))
        self.assertEqual(self.shows("/rips/THE_SIMPSONS_COMPLETE_SERIES_DISC_3.Title201.mkv"), ("The Simpsons", 1, 1))
        self.assertEqual(self.shows("/rips/Doctor Who/Doctor_Who_t00.mkv", "/rips/Doctor Who/Doctor_Who_t01.mkv"), ("Doctor Who", 1, 1))
        # A name with nothing but a code is named by its folder; acronyms keep their capitals.
        self.assertEqual(self.shows("/rips/Batman TAS/B1_t00.mkv"), ("Batman TAS", 1, 1))
        self.assertEqual(self.shows("/rips/NCIS_D2_T05.mkv"), ("NCIS", 1, 1))
        self.assertEqual(self.shows("/tv/Firefly (2002)/Season 01/track02.mkv"), ("Firefly", 1, 1))
        self.assertEqual(self.shows("/rips/JETSONS812.mp4", "/rips/JETSONS813.mp4"), ("Jetsons", 1, 1))

    def test_names_without_a_show_give_nothing(self):
        self.assertIsNone(self.shows("/x/Home Video 2019-07.mp4", "/x/Vacation.mp4"))
        self.assertIsNone(self.shows("/x/Dune.2021.1080p.mkv"))
        self.assertIsNone(self.shows("/x/Some Movie 1080p x265.mkv"))

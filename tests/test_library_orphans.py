from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from mediaflo import library, library_check
from mediaflo.history import History


def build(root, names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def orphans(root):
    return sorted(str(path.relative_to(root)).replace("\\", "/") for path, kind, _ in library_check.check_orphans(root) if kind == "orphan")


class OrphanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_files_with_their_video_are_not_orphans_whatever_their_suffixes(self):
        build(self.root, [
            "Movies/Dune (2021)/Dune (2021).mkv", "Movies/Dune (2021)/Dune (2021).srt", "Movies/Dune (2021)/Dune (2021).en.srt",
            "Movies/Dune (2021)/Dune (2021).en.forced.srt", "Movies/Dune (2021)/Dune (2021).en.sdh.srt",
            "Movies/Dune (2021)/Dune (2021).en.cc.ass", "Movies/Dune (2021)/Dune (2021).fr.ssa", "Movies/Dune (2021)/Dune (2021).de.vtt",
            "Movies/Dune (2021)/Dune (2021).idx", "Movies/Dune (2021)/Dune (2021).sub", "Movies/Dune (2021)/Dune (2021).eng.sup",
            "Movies/Dune (2021)/Dune (2021).English.SDH.srt", "Movies/Dune (2021)/Dune (2021).nfo",
            "Movies/Dune (2021)/Dune (2021)-thumb.jpg", "Movies/Dune (2021)/Dune (2021)-poster.jpg", "Movies/Dune (2021)/Dune (2021)-fanart.png",
            "Movies/Dune (2021)/Dune (2021)-landscape.jpg", "Movies/Dune (2021)/Dune (2021)-clearlogo.png", "Movies/Dune (2021)/Dune (2021).jpg",
            "Movies/Dune (2021)/Dune (2021).poster.jpg", "Movies/Dune (2021)/dune (2021).EN.SRT"])
        self.assertEqual(orphans(self.root), [])

    def test_files_whose_video_is_gone_are_orphans(self):
        build(self.root, [
            "Movies/Dune (2021)/Dune (2021).mkv", "Movies/Dune (2021)/Dune (1984).en.srt", "Movies/Dune (2021)/Dune (1984).en.forced.srt",
            "Movies/Dune (2021)/Dune (1984).nfo", "Movies/Dune (2021)/Dune (1984)-thumb.jpg", "Movies/Dune (2021)/Dune (1984)-poster.jpg",
            "Movies/Dune (2021)/Dune (1984).idx", "Movies/Dune (2021)/Dune (1984).sub", "Movies/Dune (2021)/Dune (1984).fr.ass",
            "Movies/Dune (2021)/Dune (1984).ssa", "Movies/Dune (2021)/Dune (1984).sup", "Movies/Dune (2021)/Dune (1984).vtt"])
        self.assertEqual(len(orphans(self.root)), 11)
        self.assertTrue(all(name.startswith("Movies/Dune (2021)/Dune (1984)") for name in orphans(self.root)))

    def test_a_show_keeps_the_files_of_each_of_its_episodes_and_loses_those_of_one_that_went(self):
        show = "TV/Harbor Lights/Season 01/Harbor Lights - "
        build(self.root, [show + "S01E01.mkv", show + "S01E01.en.srt", show + "S01E01.nfo", show + "S01E01-thumb.jpg",
                          show + "S01E02.en.srt", show + "S01E02.nfo", show + "S01E02-thumb.jpg"])
        self.assertEqual(orphans(self.root), sorted([f"{show}S01E02.en.srt", f"{show}S01E02.nfo", f"{show}S01E02-thumb.jpg"]))

    def test_artwork_and_nfo_files_of_a_folder_are_not_orphans_while_it_has_videos(self):
        build(self.root, [
            "Movies/Dune (2021)/Dune (2021).mkv", "Movies/Dune (2021)/poster.jpg", "Movies/Dune (2021)/fanart.jpg", "Movies/Dune (2021)/folder.jpg",
            "Movies/Dune (2021)/banner.jpg", "Movies/Dune (2021)/logo.png", "Movies/Dune (2021)/clearart.png", "Movies/Dune (2021)/backdrop2.jpg",
            "Movies/Dune (2021)/movie.nfo", "Movies/Dune (2021)/Dune (2021).jpg", "Movies/Dune (2021)/cover.jpg", "Movies/Dune (2021)/landscape.jpg",
            "TV/Harbor Lights/tvshow.nfo", "TV/Harbor Lights/poster.jpg", "TV/Harbor Lights/fanart.jpg", "TV/Harbor Lights/banner.jpg",
            "TV/Harbor Lights/season01-poster.jpg", "TV/Harbor Lights/season02-poster.jpg", "TV/Harbor Lights/season-specials-poster.jpg",
            "TV/Harbor Lights/season-all-poster.jpg", "TV/Harbor Lights/season01-banner.jpg", "TV/Harbor Lights/season01-landscape.jpg",
            "TV/Harbor Lights/Season 01/Harbor Lights - S01E01.mkv", "TV/Harbor Lights/Season 01/season.nfo", "TV/Harbor Lights/Season 01/poster.jpg",
            "TV/Harbor Lights/Season 01/folder.jpg", "TV/Harbor Lights/Season 01/season01.tbn", "TV/Harbor Lights/Harbor Lights.jpg",
            "TV/Harbor Lights/Harbor Lights.nfo", "TV/Harbor Lights/extrafanart/fanart1.jpg", "TV/Harbor Lights/Season 01/Subs/2_English.srt",
            "TV/Harbor Lights/Season 01/Subs/3_French.srt"])
        self.assertEqual(orphans(self.root), [])

    def test_artwork_and_nfo_files_of_a_folder_with_no_videos_at_all_are_orphans(self):
        build(self.root, ["Movies/Dune (2021)/poster.jpg", "Movies/Dune (2021)/fanart.jpg", "Movies/Dune (2021)/movie.nfo",
                          "TV/Gone Show/tvshow.nfo", "TV/Gone Show/poster.jpg", "TV/Gone Show/season01-poster.jpg",
                          "TV/Gone Show/Season 01/season.nfo", "TV/Gone Show/Season 01/folder.jpg",
                          "TV/Kept Show/tvshow.nfo", "TV/Kept Show/Season 01/Kept Show - S01E01.mp4"])
        self.assertEqual(orphans(self.root), sorted(["Movies/Dune (2021)/poster.jpg", "Movies/Dune (2021)/fanart.jpg", "Movies/Dune (2021)/movie.nfo",
                                                     "TV/Gone Show/tvshow.nfo", "TV/Gone Show/poster.jpg", "TV/Gone Show/season01-poster.jpg",
                                                     "TV/Gone Show/Season 01/season.nfo", "TV/Gone Show/Season 01/folder.jpg"]))

    def test_a_subtitle_folder_goes_with_the_videos_beside_it(self):
        build(self.root, ["Movies/Dune (2021)/Dune (2021).mkv", "Movies/Dune (2021)/Subs/Dune (2021).en.srt", "Movies/Dune (2021)/Subs/2_English.srt",
                          "Movies/Arrival (2016)/Subs/Arrival (2016).en.srt", "Movies/Arrival (2016)/Subs/3_French.srt"])
        self.assertEqual(orphans(self.root), ["Movies/Arrival (2016)/Subs/3_French.srt", "Movies/Arrival (2016)/Subs/Arrival (2016).en.srt"])

    def test_other_kinds_of_video_and_stacked_parts_count(self):
        build(self.root, ["Movies/Old (1999)/Old (1999) - cd1.avi", "Movies/Old (1999)/Old (1999) - cd2.avi", "Movies/Old (1999)/Old (1999).en.srt",
                          "Movies/Old (1999)/Old (1999) - cd1.srt", "Movies/Live (2020)/Live (2020).ts", "Movies/Live (2020)/Live (2020).nfo",
                          "Movies/Stream (2020)/Stream (2020).strm", "Movies/Stream (2020)/Stream (2020).nfo", "Movies/Disc (2010)/Disc (2010).m2ts",
                          "Movies/Disc (2010)/Disc (2010).en.sup"])
        self.assertEqual(orphans(self.root), [])

    def test_other_files_and_hidden_ones_are_left_alone(self):
        build(self.root, ["Movies/Dune (2021)/Dune (2021).mkv", "Movies/Dune (2021)/Dune (1984).txt", "Movies/Dune (2021)/Dune (1984).pdf",
                          "Movies/Dune (2021)/.Dune (1984).srt", "Movies/Dune (2021)/.Dune (1984).mediaflo-copy.srt",
                          "Movies/Dune (2021)/Extras/Behind.srt", "Movies/Dune (2021)/extrafanart/fanart1.jpg", "Movies/Dune (2021)/.actors/Tim.jpg",
                          "Movies/Dune (2021)/metadata/poster.jpg"])
        self.assertEqual(orphans(self.root), [])

    def test_a_name_that_only_starts_like_a_video_is_not_its_file_unless_a_break_follows(self):
        build(self.root, ["Movies/Dune (2021)/Dune (2021).mkv", "Movies/Dune (2021)/Dune (2021) Part Two.en.srt", "Movies/Dune (2021)/Dune (2021)Extra.srt",
                          "Movies/Dune (2021)/Dune (2021).Latin.American.srt"])
        self.assertEqual(orphans(self.root), ["Movies/Dune (2021)/Dune (2021)Extra.srt"])

    def test_the_library_check_lists_them_with_the_other_findings(self):
        build(self.root, ["Movies/Arrival (2016)/Arrival (2016).mkv", "Movies/Arrival (2016)/Arrival (2016).en.srt",
                          "Movies/Dune (2021)/Dune (1984).en.srt", "Movies/Dune (2021)/poster.jpg"])
        library.forget()
        rows = library_check.check(self.root)
        found = {(path.name, kind) for path, kind, _ in rows}
        self.assertEqual(found, {("Dune (1984).en.srt", "orphan"), ("poster.jpg", "orphan")})
        details = {path.name: text for path, _, text in rows}
        self.assertEqual(details["Dune (1984).en.srt"], "There is no video in this folder for it.")
        self.assertEqual(details["poster.jpg"], "Dune (2021) has no videos left.")
        self.assertEqual(library_check.ISSUES["orphan"], "Left without its video")

    def test_only_subtitles_and_images_that_can_be_matched_alone_are_added_to_the_list(self):
        build(self.root, ["Movies/Dune (2021)/Dune (1984).en.srt", "Movies/Dune (2021)/Dune (1984).ass", "Movies/Dune (2021)/Dune (1984).nfo",
                          "Movies/Dune (2021)/Dune (1984)-poster.jpg"])
        rows = library_check.check_orphans(self.root)
        self.assertEqual(sorted(path.name for path in library_check.addable(rows)), ["Dune (1984)-poster.jpg", "Dune (1984).en.srt"])
        self.assertEqual(len(library_check.orphans(rows)), 4)

    def test_the_check_stops_when_asked(self):
        build(self.root, ["Movies/Dune (2021)/Dune (1984).en.srt"])

        class Stopped:
            cancelled = True

            def report(self, *_):
                pass

        self.assertEqual(library_check.check_orphans(self.root, Stopped()), [])


class LibraryCheckDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_the_dialog_offers_to_add_what_can_be_added_and_to_trash_what_is_left_over(self):
        from mediaflo.dialogs import LibraryCheckDialog
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build(root, ["Dune (2021)/Dune (1984).en.srt", "Dune (2021)/Dune (1984).nfo", "Dune (2021)/Dune (1984).ass"])
            rows = library_check.check_orphans(root)
            dialog = LibraryCheckDialog(root, rows)
            self.addCleanup(dialog.deleteLater)
            self.assertEqual([fix["kind"] for fix in dialog.fixes], ["queue", "trash"])
            self.assertEqual(dialog.fixes[0]["label"], "Add 1 file to the list")
            self.assertEqual(dialog.fixes[1]["label"], "Move 3 files left without their video to the trash")
            self.assertEqual({row["problem"] for row in dialog.model.rows}, {"Left without its video"})
            self.assertEqual({row["level"] for row in dialog.model.rows}, {"yellow"})
            empty = LibraryCheckDialog(root, [])
            self.addCleanup(empty.deleteLater)
            self.assertEqual(empty.fixes, [])


class TrashTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.trash = self.root / "trash"
        self.trash.mkdir()

    def fake_trash(self, path):
        target = self.trash / path.name
        path.rename(target)
        return str(target)

    def test_trashed_files_are_recorded_so_undo_puts_them_back(self):
        build(self.root, ["lib/Dune (1984).en.srt", "lib/Dune (1984).nfo"])
        paths = [self.root / "lib/Dune (1984).en.srt", self.root / "lib/Dune (1984).nfo"]
        logs, problems = library_check.trash_orphans(paths, self.fake_trash)
        self.assertEqual((problems, [path.exists() for path in paths]), ([], [False, False]))
        history = History(self.root / "history")
        batch = history.record("Moved 2 files left without their video to the trash", logs)
        description, problems = history.undo(batch)
        self.assertEqual(problems, [])
        self.assertTrue(all(path.exists() for path in paths))
        self.assertEqual(list(self.trash.iterdir()), [])

    def test_a_file_that_cannot_be_moved_is_reported_and_one_without_a_known_place_is_not_recorded(self):
        build(self.root, ["a.srt", "b.srt", "c.srt"])
        answers = {"a.srt": None, "b.srt": "", "c.srt": str(self.trash / "c.srt")}

        def trash(path):
            if path.name == "c.srt":
                path.rename(self.trash / "c.srt")
            return answers[path.name]

        logs, problems = library_check.trash_orphans([self.root / name for name in answers], trash)
        self.assertEqual([problem[0] for problem in problems], ["a.srt"])
        self.assertEqual([log["original"] for log in logs], [str(self.root / "c.srt")])
        self.assertEqual(json.loads(json.dumps(logs))[0]["renames"][0][0], str(self.root / "c.srt"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "the trash is looked in on Linux only")
    def test_the_system_trash_says_where_a_file_went_so_undo_can_put_it_back(self):
        from mediaflo.audio_tracks import trash_file
        build(self.root, ["lib/Dune (1984).en.srt", "lib/Dune (1984).nfo"])
        paths = [self.root / "lib/Dune (1984).en.srt", self.root / "lib/Dune (1984).nfo"]
        # The trash is the scratch folder's own, so nothing lands in the real one.
        (self.root / "share").mkdir()
        with unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root / "share")}):
            logs, problems = library_check.trash_orphans(paths + [self.root / "lib/missing.srt"], trash_file)
            self.assertEqual([problem[0] for problem in problems], ["missing.srt"])
            self.assertEqual([path.exists() for path in paths], [False, False])
            self.assertEqual(sorted(Path(log["current"]).parent for log in logs), [self.root / "share/Trash/files"] * 2)
            history = History(self.root / "history")
            self.assertEqual(history.undo(history.record("Moved 2 files", logs))[1], [])
        self.assertTrue(all(path.exists() for path in paths))

    def test_an_error_while_moving_is_a_problem_not_a_crash(self):
        build(self.root, ["a.srt"])

        def trash(path):
            raise PermissionError("denied")

        logs, problems = library_check.trash_orphans([self.root / "a.srt"], trash)
        self.assertEqual((logs, problems), ([], [("a.srt", "denied")]))


if __name__ == "__main__":
    unittest.main()

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings

from mediaflo import batch_rename as br
from mediaflo.batch_rename import (CaseStep, InsertStep, RemoveStep, RenameSetup, ReplaceStep, SeparatorStep, apply_steps, order_plan,
                                   parse_pattern, plan_rows, rename_together)
from mediaflo.core import SubtitleOptions, guess
from mediaflo.history import History, undo_steps


def run(name, *steps):
    return apply_steps(name, steps)[0]


class StepTests(unittest.TestCase):
    def test_replace_plain_and_regex(self):
        self.assertEqual(run("A.b.A", ReplaceStep(find="a", replace="x")), "x.b.x")
        self.assertEqual(run("A.b.A", ReplaceStep(find="a", replace="x", match_case=True)), "A.b.A")
        self.assertEqual(run("a.b", ReplaceStep(find=".", replace="-")), "a-b")
        self.assertEqual(run("ab12", ReplaceStep(find=r"(\w)(\d+)", replace=r"\2\1", regex=True)), "a12b")
        self.assertEqual(run("ab12", ReplaceStep(find=r"(\w)(\d+)", replace="$2-${1}", regex=True)), "a12-b")
        self.assertEqual(run("ab", ReplaceStep(find="", replace="x")), "ab")

    def test_invalid_regex_is_reported_and_the_step_skipped(self):
        name, problems = apply_steps("abc", [ReplaceStep(find="(", replace="x", regex=True), CaseStep(mode="upper")])
        self.assertEqual(name, "ABC")
        self.assertEqual([index for index, _ in problems], [0])
        self.assertIn("regular expression", problems[0][1])
        self.assertEqual(apply_steps("abc", [ReplaceStep(find="a", replace="$3", regex=True)])[1][0][0], 0)
        # A step turned off is not applied and gives no problem.
        self.assertEqual(apply_steps("abc", [ReplaceStep(find="(", regex=True, enabled=False)]), ("abc", []))

    def test_remove(self):
        self.assertEqual(run("a-b_c!", RemoveStep(mode="characters", text="-_!")), "abc")
        self.assertEqual(run("abcdef", RemoveStep(mode="first", count=2)), "cdef")
        self.assertEqual(run("abcdef", RemoveStep(mode="last", count=2)), "abcd")
        self.assertEqual(run("abc", RemoveStep(mode="last", count=0)), "abc")
        self.assertEqual(run("abc", RemoveStep(mode="first", count=9)), "")
        self.assertEqual(run("Show (2020) [HD] {x} Name", RemoveStep(mode="brackets")), "Show Name")
        self.assertEqual(run("Show ((a) b) c", RemoveStep(mode="brackets")), "Show c")

    def test_remove_release_tags(self):
        tags = RemoveStep(mode="tags")
        self.assertEqual(run("Movie.2020.1080p.WEB-DL.DDP5.1.x264-GROUP", tags), "Movie.2020")
        self.assertEqual(run("Show S01E02 720p HEVC AAC", tags), "Show S01E02")
        self.assertEqual(run("Movie (2020) [1080p] [x265]", tags), "Movie (2020)")
        self.assertEqual(run("Movie 2160p BluRay REMUX", tags), "Movie")
        # A hyphen in a title is not a release group.
        self.assertEqual(run("Spider-Man 1080p", tags), "Spider-Man")
        self.assertEqual(run("Spider-Man", tags), "Spider-Man")
        self.assertEqual(run("The Web 4K", tags), "The Web")

    def test_insert(self):
        self.assertEqual(run("bc", InsertStep(text="a")), "abc")
        self.assertEqual(run("ab", InsertStep(text="c", where="end")), "abc")
        self.assertEqual(run("ac", InsertStep(text="b", where="position", position=2)), "abc")
        self.assertEqual(run("ab", InsertStep(text="X", where="position", position=99)), "abX")
        self.assertEqual(run("ab", InsertStep(text="", where="end")), "ab")

    def test_change_case(self):
        self.assertEqual(run("the lord of the rings", CaseStep()), "The Lord of the Rings")
        self.assertEqual(run("THE FLINTSTONES AND THE MOVIE", CaseStep()), "The Flintstones and the Movie")
        self.assertEqual(run("csi miami", CaseStep()), "Csi Miami")
        self.assertEqual(run("CSI MIAMI", CaseStep()), "CSI Miami")
        self.assertEqual(run("show - the end", CaseStep()), "Show - The End")
        self.assertEqual(run("firefly s01e02 1080p", CaseStep()), "Firefly s01e02 1080p")
        self.assertEqual(run("don't stop iPhone", CaseStep()), "Don't Stop iPhone")
        self.assertEqual(run("2001 a space odyssey", CaseStep()), "2001 a Space Odyssey")
        self.assertEqual(run("The.Big.Bang", CaseStep(mode="lower")), "the.big.bang")
        self.assertEqual(run("abc", CaseStep(mode="upper")), "ABC")
        self.assertEqual(run("hELLO. wORLD", CaseStep(mode="sentence")), "Hello. world")
        self.assertEqual(run("1984 NOW", CaseStep(mode="sentence")), "1984 Now")

    def test_separators(self):
        self.assertEqual(run("the.big_bang.theory", SeparatorStep()), "the big bang theory")
        self.assertEqual(run("Mr. Smith", SeparatorStep()), "Mr. Smith")
        self.assertEqual(run("AAC5.1.x264", SeparatorStep()), "AAC5.1 x264")
        self.assertEqual(run("s01e02.1080p", SeparatorStep()), "s01e02 1080p")
        self.assertEqual(run("a   b", SeparatorStep(to_spaces=False)), "a b")
        self.assertEqual(run(" - a  b - ", SeparatorStep(collapse=False)), "a  b")
        self.assertEqual(run("a.b  c-", SeparatorStep(to_spaces=False, collapse=False, trim=False)), "a.b  c-")

    def test_steps_apply_in_order(self):
        steps = [ReplaceStep(find="x", replace="y"), ReplaceStep(find="y", replace="z")]
        self.assertEqual(run("x", *steps), "z")
        self.assertEqual(run("x", *reversed(steps)), "y")

    def test_steps_round_trip_through_dicts_and_survive_bad_data(self):
        steps = [ReplaceStep("a", "b", True, True, False), RemoveStep("last", "", 3), InsertStep("x", "position", 4), CaseStep("sentence"),
                 SeparatorStep(False, True, False)]
        self.assertEqual(br.steps_from_list(br.steps_to_list(steps)), steps)
        loaded = br.steps_from_list([{"kind": "remove", "mode": "bogus", "count": "many"}, {"kind": "nope"}, 5, {"kind": "case", "mode": "x"},
                                     {"kind": "insert", "text": 3, "position": -1}])
        self.assertEqual(loaded, [RemoveStep(), CaseStep(), InsertStep()])
        self.assertEqual(br.steps_from_list("junk"), [])


def item_with(folder, name, **fields):
    path = folder / name
    path.write_text("video")
    item = guess(path)
    for key, value in fields.items():
        setattr(item, key, value)
    return item


class TokenTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "Firefly (2002)" / "Season 01"
        self.folder.mkdir(parents=True)

    def names(self, items, pattern, **setup):
        plan = plan_rows(items, RenameSetup(pattern=pattern, **setup), SubtitleOptions(), False, items)
        return [row.name for row in plan.rows], plan

    def episode(self, name="raw.mkv", episode=3, title="Safe"):
        item = item_with(self.folder, name, kind="tv", season=1, episode=episode, matched=True,
                         values={"series": "Firefly", "title": title, "series_year": "2002"})
        return item

    def test_match_tokens_and_number_formats_are_case_insensitive(self):
        item = self.episode()
        self.assertEqual(self.names([item], "<show> - <S00E00> - <EPISODE TITLE> (<Year>)")[0], ["Firefly - S01E03 - Safe (2002).mkv"])
        self.assertEqual(self.names([item], "<Season:00>x<Episode:000> <Title>")[0], ["01x003 Firefly.mkv"])
        self.assertEqual(self.names([item], "<Season>x<Episode>")[0], ["1x3.mkv"])

    def test_a_movie_has_its_title_and_year(self):
        movie = item_with(self.folder, "m.mkv", matched=True, values={"title": "Serenity", "date": "2005-09-30"})
        names, plan = self.names([movie], "<Title> (<Year>)")
        self.assertEqual(names, ["Serenity (2005).mkv"])
        names, plan = self.names([movie], "<Show> <Season>")
        self.assertIn("No match for <Show>", [problem.text for problem in plan.rows[0].problems if problem.kind == "missing"][0])
        self.assertFalse(plan.ready)

    def test_unsafe_characters_in_a_title_are_replaced_but_a_pattern_s_are_flagged(self):
        item = self.episode(title="Who: Me?")
        self.assertEqual(self.names([item], "<Episode title>")[0], ["Who Me.mkv"])
        self.assertEqual([problem.kind for problem in self.names([item], "a:b")[1].rows[0].problems], ["characters"])

    def test_season_and_episode_come_from_the_name_without_a_match(self):
        item = item_with(self.folder, "show.s02e05.mkv", kind="tv", season=2, episode=5)
        self.assertEqual(self.names([item], "<S00E00>")[0], ["S02E05.mkv"])
        self.assertFalse(self.names([item], "<Title>")[1].ready)

    def test_file_tokens_from_the_details_read_and_pending_ones(self):
        item = self.episode()
        names, plan = self.names([item], "<Resolution>")
        self.assertEqual((names, plan.rows[0].problems[0].kind), (["….mkv"], "wait"))
        item.media = {"quality": "4K", "resolution": "2160p", "codec": "H265", "hdr": "HDR10", "audio": "EAC3", "channels": "5.1", "minutes": 95.4}
        self.assertEqual(self.names([item], "<Resolution> <Video codec> <Audio> <HDR> <Duration>")[0], ["4K H265 EAC3 5.1 HDR10 1h35m.mkv"])
        item.media = {"quality": "1080p", "codec": "H264", "hdr": "", "audio": "AAC", "channels": "", "minutes": 42}
        names, plan = self.names([item], "<Resolution> <HDR><Duration>")
        self.assertEqual((names, plan.ready), (["1080p 42m.mkv"], True))
        item.media = {}
        names, plan = self.names([item], "<HDR> x")
        self.assertIn("No video details for <HDR>", plan.rows[0].problems[0].text)

    def test_folder_date_and_size_tokens(self):
        item = self.episode()
        os.utime(item.path, (1_700_000_000, 1_700_000_000))
        local = br.datetime.fromtimestamp(1_700_000_000)
        names, _ = self.names([item], "<Folder>|<Parent folder>")
        self.assertEqual(names, ["Season 01|Firefly (2002).mkv"])
        names, _ = self.names([item], "<Modified> <Modified:yyMMdd-HH.mm.ss> <Size>")
        self.assertEqual(names, [f"{local:%Y-%m-%d} {local:%y%m%d-%H.%M.%S} 5 KiB.mkv".replace("5 KiB", "0 KiB")])
        self.assertTrue(self.names([item], "<Created>")[1].ready)

    def test_unknown_tokens_and_bad_formats_are_pattern_problems(self):
        self.assertEqual(parse_pattern("")[1], ["Enter a filename pattern."])
        for pattern in ("<Nope>", "<Title:00>", "<Episode:1>", "<Inc Nr:>", "a <b", "a > b", "<Modified:>"):
            with self.subTest(pattern=pattern):
                self.assertTrue(parse_pattern(pattern)[1], pattern)
        item = self.episode()
        names, plan = self.names([item], "<Title> <Nope>")
        self.assertEqual(names, [""])
        self.assertFalse(plan.ready)
        self.assertIn("<Nope>", plan.pattern_problems[0])
        with self.assertRaises(ValueError):
            br.pattern_names([item], "<Nope>")
        with self.assertRaisesRegex(ValueError, "No match"):
            br.pattern_names([item_with(self.folder, "u.mkv")], "<Title>")

    def test_counter_original_steps_and_the_old_functions_still_work(self):
        items = [item_with(self.folder, f"a{n}.mkv") for n in (1, 2)]
        self.assertEqual(br.pattern_names(items, "<Original> <Inc Nr:07>", 2), ["a1 07.mkv", "a2 09.mkv"])
        self.assertEqual(br.pattern_names(items, "<Original>.<Inc Nr:1>", steps=[ReplaceStep(find="a", replace="x")]), ["x1.1.mkv", "x2.2.mkv"])
        self.assertEqual([entry.target.name for entry in br.rename_plan(items, "n<Inc Nr:1>", 1, False, SubtitleOptions(), items)], ["n1.mkv", "n2.mkv"])

    def test_excluded_rows_take_no_number_and_folders_can_restart(self):
        other = self.folder.parent / "Season 02"
        other.mkdir()
        items = [item_with(self.folder, "a.mkv"), item_with(self.folder, "b.mkv"), item_with(self.folder, "c.mkv"),
                 item_with(other, "d.mkv"), item_with(other, "e.mkv")]
        setup = RenameSetup(pattern="<Inc Nr:01>")
        plan = plan_rows(items, setup, SubtitleOptions(), False, items, excluded={id(items[1])})
        self.assertEqual([row.name for row in plan.rows], ["01.mkv", "", "02.mkv", "03.mkv", "04.mkv"])
        self.assertFalse(plan.rows[1].included)
        setup.per_folder = True
        plan = plan_rows(items, setup, SubtitleOptions(), False, items, excluded={id(items[1])})
        self.assertEqual([row.name for row in plan.rows], ["01.mkv", "", "02.mkv", "01.mkv", "02.mkv"])


class ConflictTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def plan(self, items, pattern, **setup):
        return plan_rows(items, RenameSetup(pattern=pattern, **setup), SubtitleOptions(), False, items)

    def kinds(self, plan):
        return [[problem.kind for problem in row.problems] for row in plan.rows]

    def test_same_new_name_marks_every_file_involved(self):
        items = [item_with(self.folder, "a.mkv"), item_with(self.folder, "b.mkv"), item_with(self.folder, "c.mkv")]
        plan = self.plan(items, "same")
        self.assertEqual(self.kinds(plan), [["duplicate"]] * 3)
        self.assertFalse(plan.ready)
        self.assertEqual(plan.entries, [])

    def test_name_of_a_file_that_is_not_renamed_is_taken(self):
        items = [item_with(self.folder, "a.mkv")]
        (self.folder / "x.mkv").write_text("other")
        plan = self.plan(items, "x")
        self.assertEqual(self.kinds(plan), [["taken"]])
        self.assertIn("x.mkv", plan.rows[0].problems[0].text)

    def test_a_name_freed_by_another_rename_is_not_taken(self):
        a, b = item_with(self.folder, "a.mkv"), item_with(self.folder, "b.mkv")
        plan = self.plan([a, b], "<Original>", counter_step=1, steps=[InsertStep(text="a", where="start")])
        self.assertEqual([row.name for row in plan.rows], ["aa.mkv", "ab.mkv"])
        # a -> b and b -> a: a swap.
        plan = plan_rows([a, b], RenameSetup(pattern="<Original>", steps=[ReplaceStep(find="a", replace="b")]), SubtitleOptions(), False, [a, b])
        self.assertEqual([row.name for row in plan.rows], ["b.mkv", "b.mkv"])

    def test_names_a_file_system_cannot_have(self):
        item = item_with(self.folder, "a.mkv")
        for pattern, kind in (("a:b", "characters"), ('q"<Original>', "characters"), ("x.", "edge"), (" x", "edge"), ("CON", "reserved"), ("nul.en", "reserved"),
                              ("lpt1", "reserved"), ("<Original>" + "z" * 300, "long")):
            with self.subTest(pattern=pattern):
                self.assertEqual(self.kinds(self.plan([item], pattern))[0][:1], [kind])
        plan = self.plan([item], "a?b|c")
        self.assertIn("?, |", plan.rows[0].problems[0].text)
        empty = self.plan([item], "<Original>", steps=[RemoveStep(mode="first", count=99)])
        self.assertEqual(self.kinds(empty), [["empty"]])
        self.assertFalse(empty.ready)

    def test_a_path_over_260_characters_warns_without_blocking(self):
        deep = self.folder
        while len(str(deep)) < 215:
            deep = deep / ("d" * 40)
        deep.mkdir(parents=True)
        item = item_with(deep, "a.mkv")
        plan = self.plan([item], "n" * 60)
        self.assertEqual(self.kinds(plan), [["path"]])
        self.assertFalse(plan.rows[0].blocking)
        self.assertTrue(plan.ready)

    def test_unchanged_rows_are_skipped_and_nothing_to_rename_is_not_ready(self):
        a, b = item_with(self.folder, "a.mkv"), item_with(self.folder, "01.mkv")
        plan = self.plan([a, b], "<Inc Nr:01>")
        self.assertEqual([row.changed for row in plan.rows], [True, True])
        plan = self.plan([a], "<Original>")
        self.assertEqual((plan.rows[0].changed, plan.ready, plan.entries), (False, False, []))
        # A name that stays still blocks another file from taking it.
        plan = self.plan([item_with(self.folder, "c.mkv"), item_with(self.folder, "02.mkv")], "<Inc Nr:01>")
        self.assertEqual(self.kinds(plan), [["taken"], []])
        self.assertEqual([row.name for row in plan.rows], ["01.mkv", "02.mkv"])

    def test_subtitle_problems_block_their_row(self):
        item = item_with(self.folder, "a.mkv")
        (self.folder / "a.srt").write_text("s")
        plan = plan_rows([item], RenameSetup(pattern="b"), SubtitleOptions(), True, [item])
        self.assertEqual(self.kinds(plan), [["subtitle"]])
        (self.folder / "a.srt").rename(self.folder / "a.en.srt")
        plan = plan_rows([item], RenameSetup(pattern="b"), SubtitleOptions(), True, [item])
        self.assertEqual(plan.rows[0].subtitles, ((self.folder / "a.en.srt", self.folder / "b.en.srt"),))


class SwapTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "lib"
        self.folder.mkdir()

    def make(self, *names):
        items = []
        for name in names:
            (self.folder / name).write_text(name)
            items.append(guess(self.folder / name))
        return items

    def entries(self, items, names):
        return order_plan([br.RenameEntry(item, self.folder / name, ()) for item, name in zip(items, names)])

    def test_a_swap_is_one_group_and_is_done_through_temporary_names(self):
        a, b = self.make("a.mkv", "b.mkv")
        entries = self.entries([a, b], ["b.mkv", "a.mkv"])
        self.assertEqual([entry.group for entry in entries], [1, 1])
        rename_together(entries)
        self.assertEqual((self.folder / "a.mkv").read_text(), "b.mkv")
        self.assertEqual((self.folder / "b.mkv").read_text(), "a.mkv")
        self.assertEqual((a.path.name, b.path.name), ("b.mkv", "a.mkv"))
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["a.mkv", "b.mkv"])

    def test_a_chain_and_independent_renames_are_grouped_apart(self):
        a, b, d = self.make("a.mkv", "b.mkv", "d.mkv")
        entries = self.entries([a, d, b], ["b.mkv", "e.mkv", "c.mkv"])
        self.assertEqual([(entry.item.path.name, entry.group) for entry in entries], [("a.mkv", 1), ("b.mkv", 1), ("d.mkv", 0)])
        rename_together([entry for entry in entries if entry.group])
        self.assertEqual([(self.folder / name).read_text() for name in ("b.mkv", "c.mkv")], ["a.mkv", "b.mkv"])
        self.assertFalse((self.folder / "a.mkv").exists())

    def test_a_failure_puts_everything_back(self):
        a, b, c = self.make("a.mkv", "b.mkv", "c.mkv")
        entries = self.entries([a, b, c], ["b.mkv", "c.mkv", "a.mkv"])
        real = os.rename
        calls = []

        def failing(old, new):
            calls.append(old)
            if len(calls) == 5:
                raise OSError("disk went away")
            return real(old, new)

        with patch("mediaflo.fileops.os.rename", failing), self.assertRaisesRegex(OSError, "disk went away"):
            rename_together(entries)
        self.assertEqual({name: (self.folder / name).read_text() for name in ("a.mkv", "b.mkv", "c.mkv")},
                         {"a.mkv": "a.mkv", "b.mkv": "b.mkv", "c.mkv": "c.mkv"})
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["a.mkv", "b.mkv", "c.mkv"])
        self.assertEqual([item.path.name for item in (a, b, c)], ["a.mkv", "b.mkv", "c.mkv"])

    def test_a_name_taken_by_another_file_stops_before_anything_moves(self):
        a, b = self.make("a.mkv", "b.mkv")
        (self.folder / "z.mkv").write_text("z")
        with self.assertRaises(FileExistsError):
            rename_together(self.entries([a, b], ["b.mkv", "z.mkv"]))
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["a.mkv", "b.mkv", "z.mkv"])

    def test_subtitles_move_with_a_swap_and_undo_puts_everything_back(self):
        a, b = self.make("a.mkv", "b.mkv")
        (self.folder / "a.en.srt").write_text("sa")
        (self.folder / "b.en.srt").write_text("sb")
        entries = order_plan([
            br.RenameEntry(a, self.folder / "b.mkv", ((self.folder / "a.en.srt", self.folder / "b.en.srt"),)),
            br.RenameEntry(b, self.folder / "a.mkv", ((self.folder / "b.en.srt", self.folder / "a.en.srt"),))])
        old = [entry.item.path for entry in entries]
        rename_together(entries)
        self.assertEqual((self.folder / "b.en.srt").read_text(), "sa")
        moves = [(str(old_path), str(entry.target)) for entry, old_path in zip(entries, old)]
        moves += [(str(x), str(y)) for entry in entries for x, y in entry.subtitles]
        history = History(self.root / "history")
        history.record("Renamed 2 files", [{"original": moves[0][0], "current": moves[0][1], "renames": moves, "created": [], "tags": None,
                                            "had_artwork": False, "artwork": None, "together": True}])
        batch = history.batches()[-1]
        self.assertTrue(batch["entries"][0]["together"])
        steps = undo_steps(batch["entries"][0])
        self.assertFalse(any(problem for _, problem in steps), steps)
        description, problems = history.undo(batch["id"])
        self.assertEqual(problems, [])
        self.assertEqual({path.name: path.read_text() for path in self.folder.iterdir()},
                         {"a.mkv": "a.mkv", "b.mkv": "b.mkv", "a.en.srt": "sa", "b.en.srt": "sb"})

    def test_a_case_only_rename_on_a_filesystem_that_ignores_case_is_a_group(self):
        a, = self.make("a.mkv")
        with patch.object(br, "path_key", lambda path: str(path).casefold()):
            entries = order_plan([br.RenameEntry(a, self.folder / "A.mkv", ())])
        self.assertEqual(entries[0].group, 1)
        rename_together(entries)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["A.mkv"])

    def test_a_counter_that_reverses_two_files_is_a_swap_the_plan_allows(self):
        two, one = self.make("2.mkv", "1.mkv")
        plan = plan_rows([two, one], RenameSetup(pattern="<Inc Nr:1>"), SubtitleOptions(), False, [two, one])
        self.assertEqual([[problem.kind for problem in row.problems] for row in plan.rows], [[], []])
        self.assertTrue(plan.ready)
        entries = plan.entries
        self.assertEqual({entry.group for entry in entries}, {1})
        rename_together(entries)
        self.assertEqual((two.path.name, one.path.name), ("1.mkv", "2.mkv"))
        self.assertEqual((self.folder / "1.mkv").read_text(), "2.mkv")


class PresetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.settings = QSettings(str(Path(temporary.name) / "s.ini"), QSettings.Format.IniFormat)

    def test_presets_round_trip_and_bad_stored_data_is_ignored(self):
        setup = RenameSetup("<Show> <Inc Nr:001>", 5, 3, 2, False, True, [ReplaceStep("a", "b"), CaseStep("upper")], "new_desc")
        br.save_preset(self.settings, "Mine", setup)
        br.save_preset(self.settings, "Other", RenameSetup(pattern="x"))
        loaded = br.load_presets(self.settings)
        self.assertEqual(list(loaded), ["Mine", "Other"])
        self.assertEqual(loaded["Mine"], setup)
        br.delete_preset(self.settings, "Mine")
        self.assertEqual(list(br.load_presets(self.settings)), ["Other"])
        self.settings.setValue(br.PRESETS_KEY, "{not json")
        self.assertEqual(br.load_presets(self.settings), {})
        self.settings.setValue(br.PRESETS_KEY, '{"a": {"pattern": 5, "start": "x", "steps": [1]}, "": {}}')
        self.assertEqual(br.load_presets(self.settings), {"a": RenameSetup()})

    def test_the_last_setup_is_kept(self):
        self.assertIsNone(br.load_last(self.settings))
        setup = RenameSetup(pattern="p <Inc Nr:01>", steps=[InsertStep("x")])
        br.save_last(self.settings, setup)
        self.assertEqual(br.load_last(self.settings), setup)


if __name__ == "__main__":
    unittest.main()

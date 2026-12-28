from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import batch_rename as br
from mediaflo.batch_rename import CaseStep, RemoveStep, RenameSetup, SeparatorStep, plan_rows, rename_entry
from mediaflo.core import SubtitleOptions, guess
from mediaflo.dialogs import BatchRenameDialog
from mediaflo.history import History


def make(folder, name, **fields):
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(name)
    item = guess(path)
    for key, value in fields.items():
        setattr(item, key, value)
    return item


def tv(folder, name, season, episode, title="Pilot"):
    return make(folder, name, matched=True, kind="tv", season=season, episode=episode,
                values={"series": "Show", "title": title, "series_year": "2002"})


class FolderPlanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def plan(self, items, pattern, save="", **setup):
        return plan_rows(items, RenameSetup(pattern=pattern, **setup), SubtitleOptions(), True, items, save_location=save)

    def kinds(self, plan):
        return [[problem.kind for problem in row.problems] for row in plan.rows]

    def test_a_slash_makes_folders_beside_the_file_and_they_are_made_when_renaming(self):
        a = tv(self.folder, "a.mkv", 1, 1)
        (self.folder / "a.en.srt").write_text("sub")
        plan = self.plan([a], "<Show>/Season <Season:00>/<Show> - <S00E00>")
        row = plan.rows[0]
        self.assertEqual((row.folders, row.name), (("Show", "Season 01"), "Show - S01E01.mkv"))
        self.assertEqual(row.target, self.folder / "Show" / "Season 01" / "Show - S01E01.mkv")
        self.assertTrue(plan.ready)
        entries = plan.entries
        self.assertEqual(entries[0].folders, (self.folder / "Show", self.folder / "Show" / "Season 01"))
        rename_entry(entries[0])
        self.assertEqual((self.folder / "Show" / "Season 01" / "Show - S01E01.mkv").read_text(), "a.mkv")
        self.assertEqual((self.folder / "Show" / "Season 01" / "Show - S01E01.en.srt").read_text(), "sub")
        self.assertFalse((self.folder / "a.mkv").exists() or (self.folder / "a.en.srt").exists())
        self.assertEqual(a.path, entries[0].target)
        self.assertEqual(entries[0].made, [self.folder / "Show", self.folder / "Show" / "Season 01"])

    def test_undo_moves_back_and_removes_the_folders_it_made_when_empty(self):
        a = make(self.folder, "a.mkv")
        entry = self.plan([a], "Out/In/<Original>").entries[0]
        rename_entry(entry)
        moves = [(str(self.folder / "a.mkv"), str(entry.target))]
        history = History(self.folder / "history")
        history.record("Renamed", [{"original": moves[0][0], "current": moves[0][1], "renames": moves, "created": [], "tags": None,
                                    "had_artwork": False, "artwork": None, "created_folders": [str(path) for path in entry.made]}])
        (self.folder / "Out" / "keep.txt").write_text("x")
        _, problems = history.undo(history.batches()[-1]["id"])
        self.assertEqual(problems, [])
        self.assertEqual((self.folder / "a.mkv").read_text(), "a.mkv")
        self.assertFalse((self.folder / "Out" / "In").exists())
        # A folder that still has something in it stays.
        self.assertTrue((self.folder / "Out").is_dir())

    def test_dot_dot_absolute_and_empty_folder_names_are_refused(self):
        a = make(self.folder, "a.mkv")
        for pattern in ("../x", "/abs/x", "a//b", "a/", "./x"):
            plan = self.plan([a], pattern)
            self.assertFalse(plan.ready, pattern)
            self.assertTrue(plan.rows[0].blocking, pattern)
            self.assertEqual(plan.entries, [], pattern)
        self.assertFalse(self.plan([a], "bad:name/x").ready)
        self.assertFalse(self.plan([a], "CON/x").ready)

    def test_folders_from_the_save_location(self):
        a = make(self.folder / "src", "a.mkv")
        library = self.folder / "lib"
        library.mkdir()
        plan = self.plan([a], "Show/<Original>", save=str(library), folders_from="save")
        self.assertEqual(plan.rows[0].target, library / "Show" / "a.mkv")
        self.assertTrue(plan.ready)
        rename_entry(plan.entries[0])
        self.assertEqual((library / "Show" / "a.mkv").read_text(), "a.mkv")
        self.assertFalse((self.folder / "src" / "a.mkv").exists())
        # Without a save location the pattern has a problem.
        b = make(self.folder / "src", "b.mkv")
        plan = self.plan([b], "Show/<Original>", save="", folders_from="save")
        self.assertTrue(plan.pattern_problems)
        self.assertFalse(plan.ready)

    def test_conflicts_look_at_the_destination(self):
        a, b = make(self.folder, "a.mkv"), make(self.folder, "b.mkv")
        (self.folder / "S").mkdir()
        (self.folder / "S" / "x.mkv").write_text("other")
        plan = self.plan([a], "S/x")
        self.assertEqual(self.kinds(plan), [["taken"]])
        # The same name in different folders is no conflict; in the same folder it is.
        self.assertTrue(self.plan([a, b], "<Original>/x").ready)
        self.assertEqual(self.kinds(self.plan([a, b], "T/x")), [["duplicate"], ["duplicate"]])

    def test_a_file_in_the_way_of_a_folder_is_a_problem(self):
        a = make(self.folder, "a.mkv")
        (self.folder / "Show").write_text("a file")
        self.assertEqual(self.kinds(self.plan([a], "Show/x")), [["taken"]])

    def test_the_counter_restarts_by_the_destination_folder(self):
        a, b, c = (tv(self.folder, f"{n}.mkv", season, n) for n, season in ((1, 1), (2, 1), (3, 2)))
        plan = self.plan([a, b, c], "Season <Season:00>/<Inc Nr:01>", per_folder=True)
        self.assertEqual([(row.folders, row.name) for row in plan.rows],
                         [(("Season 01",), "01.mkv"), (("Season 01",), "02.mkv"), (("Season 02",), "01.mkv")])

    def test_the_remote_and_typed_names_refuse_folders_clearly(self):
        a = make(self.folder, "a.mkv")
        with self.assertRaisesRegex(ValueError, "can't make folders"):
            br.pattern_names([a], "x/<Original>")


class OriginalFirstTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def names(self, items, pattern, steps=()):
        plan = plan_rows(items, RenameSetup(pattern=pattern, steps=list(steps)), SubtitleOptions(), False, items)
        return [row.name for row in plan.rows], plan

    def test_steps_run_on_the_original_before_the_pattern(self):
        a = tv(self.folder, "the.show.1080p.WEB-DL.mkv", 1, 2)
        steps = [RemoveStep(mode="tags"), SeparatorStep(), CaseStep(mode="title")]
        self.assertEqual(self.names([a], "<Original>", steps)[0], ["The Show.mkv"])
        self.assertEqual(self.names([a], "<Original> (<Year>)", steps)[0], ["The Show (2002).mkv"])
        self.assertEqual(self.names([a], "<Show> - <Original>", steps)[0], ["Show - The Show.mkv"])
        names, plan = self.names([a], "<Show> <Episode:00>", steps)
        self.assertEqual(names, ["Show 02.mkv"])
        self.assertTrue(br.steps_unused(RenameSetup(pattern="<Show>", steps=steps)))
        self.assertFalse(br.steps_unused(RenameSetup(pattern="<original>", steps=steps)))
        self.assertFalse(br.steps_unused(RenameSetup(pattern="<Show>", steps=[CaseStep(enabled=False)])))
        self.assertEqual(plan.rows[0].cleaned, "The Show")

    def test_steps_only_cleans_existing_names(self):
        a, b = make(self.folder, "one_two.mkv"), make(self.folder, "three.four.mkv")
        self.assertEqual(self.names([a, b], "<Original>", [SeparatorStep(), CaseStep(mode="upper")])[0], ["ONE TWO.mkv", "THREE FOUR.mkv"])


class SmallWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.settings = QSettings(str(self.folder / "s.ini"), QSettings.Format.IniFormat)
        self.settings.setValue("batch_rename/show_from_names", False)
        self.items = [tv(self.folder, f"firefly.s01e0{n}.1080p.mkv", 1, n) for n in (1, 2, 3)]

    def pump(self, seconds=0.4):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def find(self, dialog, name):
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def overflowing(self, dialog):
        root = dialog.view.rootObject()
        width, found, pending = root.width(), [], [root]
        while pending:
            item = pending.pop()
            pending.extend(item.childItems())
            if not item.isVisible() or item.width() <= 0 or item.height() <= 0 or item.opacity() == 0:
                continue
            right = item.mapToScene(item.boundingRect().topLeft()).x() + item.width()
            # A list's delegates are clipped by it, and the settings scroll vertically, so only items inside the window count.
            if right > width + 1:
                found.append((item.objectName() or item.metaObject().className(), round(right), round(width)))
        return found

    def test_nothing_runs_past_the_window_at_the_small_size_with_steps_and_a_long_setup(self):
        from mediaflo.batch_rename import ReplaceStep, InsertStep
        dialog = BatchRenameDialog(self.items, self.items, SubtitleOptions(), True, None, self.settings)
        self.addCleanup(dialog.deleteLater)
        dialog.set_pattern("<Show>/Season <Season:00>/<Show> - <S00E00> - <Episode title> <Labels>")
        dialog.steps = [ReplaceStep(find="a", replace="b"), RemoveStep(mode="tags"), InsertStep(text="x"), SeparatorStep(), CaseStep()]
        dialog.update_preview()
        dialog.show()
        for size in ("small", "standard"):
            dialog.setWindowSize(size)
            self.pump(0.6)
            self.assertEqual(self.overflowing(dialog), [], size)
        dialog.setWindowSize("small")
        self.pump(0.4)
        self.assertEqual(dialog.state["windowSize"], "small")
        self.assertGreater(self.find(dialog, "renameFiles").height(), 100)
        # The setup scrolls instead of pushing the file list over the buttons.
        accept = self.find(dialog, "renameAccept")
        files = self.find(dialog, "renameFiles")
        self.assertLessEqual(files.mapToScene(files.boundingRect().bottomLeft()).y(), accept.mapToScene(accept.boundingRect().topLeft()).y())

    def test_the_steps_hint_shows_only_when_steps_have_no_original_to_go_in(self):
        dialog = BatchRenameDialog(self.items, self.items, SubtitleOptions(), True, None, self.settings)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        hint = self.find(dialog, "renameStepsHint")
        dialog.add_step("case")
        self.pump(0.2)
        self.assertFalse(hint.isVisible())
        dialog.set_pattern("<Show> <S00E00>")
        self.pump(0.2)
        self.assertTrue(hint.isVisible())
        self.assertIn("Add <Original> to the pattern", hint.property("text"))
        dialog.set_pattern("<Original> (<Year>)")
        self.pump(0.2)
        self.assertFalse(hint.isVisible())
        self.assertEqual(dialog.model.rows[0]["cleaned"], "Firefly.s01e01.1080p")

    def test_folders_from_needs_a_save_location(self):
        dialog = BatchRenameDialog(self.items, self.items, SubtitleOptions(), True, None, self.settings)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.pump(0.2)
        select = self.find(dialog, "renameFoldersFrom")
        self.assertFalse(select.property("enabled"))
        self.assertTrue(self.find(dialog, "renameFoldersHint").isVisible())
        (self.folder / "lib").mkdir()
        self.settings.setValue("output/directory", str(self.folder / "lib"))
        other = BatchRenameDialog(self.items, self.items, SubtitleOptions(), True, None, self.settings)
        self.addCleanup(other.deleteLater)
        other.show()
        self.pump(0.2)
        self.assertTrue(self.find(other, "renameFoldersFrom").property("enabled"))
        other.set_pattern("<Show>/<Original>")
        other.set_folders_from("save")
        self.assertEqual(other.plan[0].target, self.folder / "lib" / "Show" / "firefly.s01e01.1080p.mkv")
        self.assertEqual(other.model.rows[0]["folders"], "Show/")


if __name__ == "__main__":
    unittest.main()

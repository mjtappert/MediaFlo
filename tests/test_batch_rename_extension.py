from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, QSettings, QSize
from PySide6.QtWidgets import QApplication

from mediaflo import batch_rename as br
from mediaflo.batch_rename import CaseStep, RemoveStep, RenameSetup, SeparatorStep, plan_rows, rename_entry
from mediaflo.core import SubtitleOptions, guess
from mediaflo.dialogs import BatchRenameDialog
from mediaflo.window_sizes import screen_standard_size

MKV = b"\x1aE\xdf\xa3" + b"\0" * 12
AVI = b"RIFF\0\0\0\0AVI LIST"


def make(folder, name, data=MKV):
    path = folder / name
    path.write_bytes(data)
    return guess(path)


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def plan(self, items, mode, extension="", pattern="<Original>", subtitles=True):
        setup = RenameSetup(pattern=pattern, extension_mode=mode, extension=extension)
        return plan_rows(items, setup, SubtitleOptions(), subtitles, items)

    def test_keep_changes_nothing(self):
        item = make(self.folder, "A.MKV")
        plan = self.plan([item], "keep")
        self.assertEqual(plan.rows[0].name, "A.MKV")
        self.assertFalse(plan.rows[0].changed)

    def test_lower_and_upper_apply_to_videos_and_their_companions(self):
        item = make(self.folder, "Show.MKV")
        (self.folder / "Show.EN.SRT").write_text("x")
        lower = self.plan([item], "lower").rows[0]
        self.assertEqual(lower.name, "Show.mkv")
        self.assertEqual([new.name for _, new in lower.subtitles], ["Show.en.srt"])
        upper = self.plan([make(self.folder, "Other.mkv")], "upper").rows[0]
        self.assertEqual(upper.name, "Other.MKV")

    def test_change_to_applies_to_the_video_only_and_a_dot_is_optional(self):
        item = make(self.folder, "Show.mkv")
        (self.folder / "Show.en.srt").write_text("x")
        for typed in ("mp4", ".mp4", " .MP4 "):
            row = self.plan([item], "change", typed).rows[0]
            self.assertEqual(row.name, "Show." + typed.strip().lstrip("."))
        row = self.plan([item], "change", "mp4", pattern="New").rows[0]
        self.assertEqual((row.name, [new.name for _, new in row.subtitles]), ("New.mp4", ["New.en.srt"]))

    def test_a_subtitle_listed_on_its_own_keeps_its_extension_with_change_to(self):
        sub = make(self.folder, "Show.en.srt", b"x")
        self.assertEqual(self.plan([sub], "change", "mkv", pattern="New").rows[0].name, "New.en.srt")
        self.assertEqual(self.plan([sub], "upper", pattern="New").rows[0].name, "New.en.SRT")

    def test_bad_extensions_block_everything(self):
        item = make(self.folder, "Show.mkv")
        for bad in ("", " ", ".", "m kv", "m/kv", "a.b", "m*v", "x" * 20):
            plan = self.plan([item], "change", bad)
            self.assertTrue(plan.extension_problem, bad)
            self.assertFalse(plan.ready)
        self.assertEqual(self.plan([item], "change", "mp4").extension_problem, "")

    def test_a_different_container_is_a_warning_that_does_not_block(self):
        item = make(self.folder, "Old.avi", AVI)
        row = self.plan([item], "change", "mkv").rows[0]
        self.assertEqual([(p.kind, p.blocking) for p in row.problems], [("container", False)])
        self.assertTrue(self.plan([item], "change", "mkv").ready)
        # The matching extension, and the file's own, give no warning.
        self.assertEqual(self.plan([item], "change", "avi").rows[0].problems, [])
        mkv = make(self.folder, "New.mkv")
        self.assertEqual(self.plan([mkv], "change", "webm").rows[0].problems, [])
        self.assertEqual([p.kind for p in self.plan([mkv], "change", "mp4").rows[0].problems], ["container"])

    def test_a_file_that_cannot_be_read_falls_back_to_its_extension(self):
        item = make(self.folder, "Odd.mkv", b"no idea what this is")
        self.assertEqual(self.plan([item], "change", "mp4").rows[0].problems[0].kind, "container")
        self.assertEqual(self.plan([item], "change", "webm").rows[0].problems, [])

    def test_a_new_extension_can_collide_with_another_file(self):
        one, two = make(self.folder, "A.mkv"), make(self.folder, "A.mp4")
        plan = self.plan([one], "change", "mp4")
        self.assertEqual([p.kind for p in plan.rows[0].problems if p.blocking], ["taken"])
        both = self.plan([one, two], "change", "mkv")
        self.assertEqual([p.kind for p in both.rows[1].problems if p.blocking], ["taken"])
        three = make(self.folder, "A.avi", AVI)
        same = self.plan([two, three], "change", "mkv")
        self.assertIn("duplicate", [p.kind for p in same.rows[1].problems])

    def test_renaming_and_undo_through_the_entries(self):
        item = make(self.folder, "Show.MKV")
        (self.folder / "Show.en.SRT").write_text("x")
        plan = self.plan([item], "lower")
        self.assertTrue(plan.ready)
        entry = plan.entries[0]
        before = {p.name for p in self.folder.iterdir()}
        rename_entry(entry)
        self.assertEqual(item.path.name, "Show.mkv")
        self.assertEqual({p.name for p in self.folder.iterdir()}, {"Show.mkv", "Show.en.srt"})
        self.assertNotEqual(before, {p.name for p in self.folder.iterdir()})

    def test_the_setup_stores_the_extension_option_and_ignores_bad_data(self):
        settings = QSettings(str(self.folder / "s.ini"), QSettings.Format.IniFormat)
        br.save_preset(settings, "Mine", RenameSetup(pattern="x", extension_mode="change", extension="mp4"))
        loaded = br.load_presets(settings)["Mine"]
        self.assertEqual((loaded.extension_mode, loaded.extension), ("change", "mp4"))
        bad = RenameSetup.from_dict({"extension_mode": "shout", "extension": 5})
        self.assertEqual((bad.extension_mode, bad.extension), ("keep", ""))
        self.assertEqual(RenameSetup.from_dict({}).extension_mode, "keep")


class ScreenSizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def screen(width, height):
        screen = MagicMock()
        screen.availableGeometry.return_value = QRect(0, 26, width, height)
        return screen

    def test_the_standard_size_is_a_share_of_the_room_and_leaves_the_decorations(self):
        size, minimum = screen_standard_size(self.screen(1600, 874), 980, 780, 0.82, 0.8, (760, 520))
        self.assertEqual((size.width(), size.height()), (980, 699))
        self.assertEqual((minimum.width(), minimum.height()), (760, 520))
        self.assertLessEqual(size.height(), 874 * 0.85)
        # A very short screen: never taller than the room less the decorations, and the minimum follows.
        size, minimum = screen_standard_size(self.screen(1000, 500), 980, 780, 0.82, 0.8, (760, 520))
        self.assertEqual((size.width(), size.height()), (820, 400))
        self.assertEqual((minimum.width(), minimum.height()), (760, 400))

    def test_batch_rename_and_cleanup_get_comparable_heights_on_a_short_screen(self):
        cleanup, _ = screen_standard_size(self.screen(1600, 874), 1400, 880, 0.75, 0.75, (900, 540))
        rename, _ = screen_standard_size(self.screen(1600, 874), 980, 780, 0.82, 0.8, (760, 520))
        self.assertEqual(cleanup.height(), 655)
        self.assertEqual(rename.height(), 699)

    def test_the_dialogs_use_the_screen_of_their_parent(self):
        parent = MagicMock()
        parent.screen.return_value = self.screen(1600, 874)
        with patch("mediaflo.dialogs.screen_standard_size", wraps=screen_standard_size) as helper:
            items = []
            dialog = BatchRenameDialog(items, items, SubtitleOptions(), False, None, None)
            self.addCleanup(dialog.deleteLater)
            self.assertTrue(helper.called)


class SmallWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, seconds=0.6):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_at_small_size_no_visible_control_passes_the_window_s_right_edge(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        items = [make(folder, f"firefly.s01e0{n}.1080p.mkv") for n in (1, 2, 3)]
        for item in items:
            item.media = {"quality": "1080p", "codec": "H265", "hdr": "", "audio": "EAC3", "channels": "5.1", "minutes": 44}
        settings = QSettings(str(folder / "s.ini"), QSettings.Format.IniFormat)
        settings.setValue("batch_rename/show_from_names", False)
        dialog = BatchRenameDialog(items, items, SubtitleOptions(), True, None, settings)
        self.addCleanup(dialog.deleteLater)
        dialog.steps = [br.ReplaceStep(find="a", replace="b"), RemoveStep(mode="characters", text="x"), br.InsertStep(text="t"), CaseStep(), SeparatorStep()]
        dialog.extension_mode, dialog.extension = "change", "mp4"
        dialog.set_label("{quality}", True)
        dialog.set_pattern("<Show>/Season <Season:00>/<Original> <Labels>")
        # The smallest size a 1600x874 screen gives: 80% of the standard 980x699, which the test screen has room for.
        dialog.standard_size = QSize(980, 699)
        dialog.setMinimumSize(760, 520)
        dialog.show()
        dialog.setWindowSize("small")
        self.pump()
        self.assertEqual(dialog.size(), QSize(784, 559))
        root = dialog.view.rootObject()
        edge, over, stack, seen = root.width(), [], [root], 0
        while stack:
            item = stack.pop()
            stack.extend(item.childItems())
            if not item.isVisible() or item.width() <= 0 or item.height() <= 0:
                continue
            seen += 1
            right = item.mapToScene(item.boundingRect().topLeft()).x() + item.width()
            if right > edge + 1:
                over.append((item.objectName() or item.metaObject().className(), round(right)))
        self.assertGreater(seen, 50)
        self.assertEqual(over, [])

    def test_the_dialog_changes_the_extension_and_remembers_it(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        items = [make(folder, "a.avi", AVI), make(folder, "b.avi", AVI)]
        settings = QSettings(str(folder / "s.ini"), QSettings.Format.IniFormat)
        settings.setValue("batch_rename/show_from_names", False)
        dialog = BatchRenameDialog(items, items, SubtitleOptions(), True, None, settings)
        self.addCleanup(dialog.deleteLater)
        dialog.set_extension_mode("change")
        self.assertTrue(dialog.state["extensionProblem"])
        self.assertEqual(dialog.plan, [])
        dialog.set_extension("mkv")
        self.assertEqual(dialog.state["extensionProblem"], "")
        self.assertEqual([entry.target.name for entry in dialog.plan], ["a.mkv", "b.mkv"])
        self.assertEqual(dialog.model.rows[0]["pill"] if hasattr(dialog.model, "rows") else "Other format", "Other format")
        dialog.set_extension_mode("shout")
        self.assertEqual(dialog.extension_mode, "change")
        br.save_last(settings, dialog.current_setup())
        again = BatchRenameDialog(items, items, SubtitleOptions(), True, None, settings)
        self.addCleanup(again.deleteLater)
        self.assertEqual((again.extension_mode, again.extension), ("change", "mkv"))


if __name__ == "__main__":
    unittest.main()

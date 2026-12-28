from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QSize
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo import batch_rename as br
from mediaflo.batch_rename import CaseStep, RenameSetup, plan_rows, rename_entry
from mediaflo.core import SubtitleOptions, guess
from mediaflo.dialogs import BatchRenameDialog

MEDIA = {"quality": "1080p", "resolution": "1080p", "codec": "H265", "hdr": "HDR10", "audio": "EAC3", "channels": "5.1", "minutes": 42}


def make(folder, name, media=MEDIA, **fields):
    path = folder / name
    path.write_text("video")
    item = guess(path)
    item.media = dict(media) if media is not None else None
    for key, value in fields.items():
        setattr(item, key, value)
    return item


class LabelPlanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def names(self, items, pattern, labels=(), keep=False, steps=(), upper=False):
        setup = RenameSetup(pattern=pattern, labels=tuple(labels), keep_labels=keep, steps=list(steps))
        plan = plan_rows(items, setup, SubtitleOptions(), False, items, context=br.TokenContext(upper))
        return [row.name for row in plan.rows], plan

    def test_chosen_labels_follow_the_name_filled_from_each_file_s_details(self):
        first = make(self.folder, "a.mkv")
        second = make(self.folder, "b.mkv", {"quality": "720p", "codec": "H264"})
        names, plan = self.names([first, second], "Show <Inc Nr:01>", ["{quality}", "{codec}"])
        self.assertEqual(names, ["Show 01.1080p.H265.mkv", "Show 02.720p.H264.mkv"])
        self.assertTrue(plan.ready)

    def test_a_bracketed_label_is_added_as_written_and_an_empty_one_is_dropped(self):
        item = make(self.folder, "a.mkv", {"codec": "H264", "hdr": ""})
        self.assertEqual(self.names([item], "Show", ["[{codec}]", "[{hdr}]", "pt1"])[0], ["Show[H264].pt1.mkv"])

    def test_the_labels_token_places_them_and_is_case_insensitive(self):
        item = make(self.folder, "a.mkv")
        self.assertEqual(self.names([item], "Show <Labels> end", ["{quality}", "[HDR]"])[0], ["Show 1080p[HDR] end.mkv"])
        self.assertEqual(self.names([item], "Show <LABELS>", ["{quality}"])[0], ["Show 1080p.mkv"])
        # Without labels the token is empty, and the spaces around it close up.
        self.assertEqual(self.names([item], "Show <Labels> end")[0], ["Show end.mkv"])
        self.assertEqual(self.names([item], "Show <Labels>")[0], ["Show.mkv"])

    def test_labels_are_added_after_the_steps_so_they_keep_their_case(self):
        item = make(self.folder, "SHOW.mkv")
        steps = [CaseStep(mode="lower")]
        self.assertEqual(self.names([item], "<Original>", ["[HDR10]"], steps=steps)[0], ["show[HDR10].mkv"])
        self.assertEqual(self.names([item], "<Original> <Labels>", ["[HDR10]"], steps=steps)[0], ["show [HDR10].mkv"])

    def test_steps_the_pattern_leaves_out_do_not_touch_the_labels(self):
        item = make(self.folder, "a.mkv")
        steps = [br.RemoveStep(mode="last", count=1)]
        self.assertEqual(self.names([item], "Show <Labels>", ["pt1"], steps=steps)[0], ["Show pt1.mkv"])

    def test_labels_are_not_kept_unless_asked(self):
        item = make(self.folder, "Show.1080p.[HDR10].pt1.mkv")
        self.assertEqual(self.names([item], "New")[0], ["New.mkv"])

    def test_keep_adds_the_tags_of_the_old_name_after_the_new_name(self):
        item = make(self.folder, "Show 1080p [HDR10] part 2.mkv")
        self.assertEqual(self.names([item], "New", keep=True)[0], ["New.1080p [HDR10].part2.mkv"])

    def test_kept_and_chosen_labels_are_not_repeated_and_the_chosen_one_wins(self):
        item = make(self.folder, "Show 1080p [HDR10] pt1.mkv")
        # Same resolution: the chosen label's own filling wins, whatever the case.
        names = self.names([item], "New", ["{quality}"], keep=True)[0][0]
        self.assertEqual(names.casefold().count("1080p"), 1)
        self.assertIn("[HDR10]", names)
        self.assertIn("pt1", names)
        names = self.names([item], "New", ["[hdr10]", "PT1"], keep=True)[0][0]
        self.assertEqual((names.casefold().count("hdr10"), names.casefold().count("pt1")), (1, 1))
        self.assertIn("[hdr10]", names)
        self.assertIn("PT1", names)

    def test_4k_and_2160p_are_one_resolution(self):
        item = make(self.folder, "Show 2160p.mkv", {"quality": "4K"})
        self.assertEqual(self.names([item], "New", ["{quality}"], keep=True)[0], ["New.4K.mkv"])
        other = make(self.folder, "Show 4K.mkv", {"quality": "2160p"})
        self.assertEqual(self.names([other], "New", ["{quality}"], keep=True)[0], ["New.2160p.mkv"])
        self.assertEqual(self.names([other], "New", ["2160p"], keep=True)[0], ["New.2160p.mkv"])
        self.assertEqual(self.names([other], "New", ["[4K]"], keep=True)[0], ["New[4K].mkv"])

    def test_a_kept_tag_the_new_name_already_has_is_not_added_again(self):
        item = make(self.folder, "Show 1080p.mkv")
        self.assertEqual(self.names([item], "New 1080p", keep=True)[0], ["New 1080p.mkv"])
        self.assertEqual(self.names([item], "<Original>", keep=True)[0], ["Show 1080p.mkv"])

    def test_labels_in_the_labels_token_and_kept_tags_together(self):
        item = make(self.folder, "Show 1080p [HDR10].mkv")
        self.assertEqual(self.names([item], "New <Labels>", ["pt1"], keep=True)[0], ["New pt1.1080p [HDR10].mkv"])

    def test_labels_wait_for_the_details_they_need_and_work_without_them_otherwise(self):
        pending = make(self.folder, "a.mkv", None)
        names, plan = self.names([pending], "Show", ["{quality}"])
        self.assertEqual(plan.rows[0].problems[0].kind, "wait")
        self.assertFalse(plan.ready)
        self.assertEqual(self.names([pending], "Show", ["pt1"])[0], ["Show.pt1.mkv"])
        self.assertTrue(br.uses_video_details("Show", ["{codec}"]))
        self.assertFalse(br.uses_video_details("Show", ["pt1"]))
        self.assertTrue(br.uses_video_details("<HDR>", []))

    def test_details_in_capitals_follow_the_setting(self):
        item = make(self.folder, "a.mkv", {"codec": "h265", "quality": "1080p"})
        self.assertEqual(self.names([item], "Show", ["{codec}"], upper=True)[0], ["Show.H265.mkv"])
        self.assertEqual(self.names([item], "Show", ["{codec}"])[0], ["Show.h265.mkv"])

    def test_a_label_that_makes_two_names_equal_is_still_a_conflict(self):
        one = make(self.folder, "a.mkv", {"quality": "720p"})
        two = make(self.folder, "b.mkv", {"quality": "720p"})
        _, plan = self.names([one, two], "Same", ["{quality}"])
        self.assertEqual([row.problems[0].kind for row in plan.rows], ["duplicate", "duplicate"])

    def test_labels_and_the_keep_switch_are_stored_in_presets_and_bad_data_is_ignored(self):
        settings = QSettings(str(self.folder / "s.ini"), QSettings.Format.IniFormat)
        br.save_preset(settings, "Mine", RenameSetup(pattern="x", labels=("{quality}", "[HDR]"), keep_labels=True))
        loaded = br.load_presets(settings)["Mine"]
        self.assertEqual((loaded.labels, loaded.keep_labels), (("{quality}", "[HDR]"), True))
        br.save_last(settings, RenameSetup(pattern="x", labels=("pt1",)))
        self.assertEqual(br.load_last(settings).labels, ("pt1",))
        bad = RenameSetup.from_dict({"labels": "pt1", "keep_labels": "yes"})
        self.assertEqual((bad.labels, bad.keep_labels), ((), False))
        self.assertEqual(RenameSetup.from_dict({"labels": ["a", 3, "", "a", "b"]}).labels, ("a", "b"))
        self.assertEqual(RenameSetup.from_dict({"pattern": "x"}).labels, ())

    def test_the_old_functions_take_labels_for_remote_renames(self):
        item = make(self.folder, "a.mkv")
        self.assertEqual(br.pattern_names([item], "Show <Inc Nr:01>", labels=["{quality}"]), ["Show 01.1080p.mkv"])
        entries = br.rename_plan([item], "Show", 1, False, SubtitleOptions(), [item], labels=["pt1"], keep_labels=False)
        self.assertEqual(entries[0].target.name, "Show.pt1.mkv")
        self.assertEqual(br.pattern_names([item], "Show <Labels>"), ["Show.mkv"])


class DialogCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.settings = QSettings(str(self.folder / "s.ini"), QSettings.Format.IniFormat)
        self.settings.setValue("batch_rename/show_from_names", False)
        # The test screen is small, so every size would be fitted to the same one; give each its own.
        sizes = {"small": QSize(660, 530), "large": QSize(790, 790)}
        patcher = patch.object(BatchRenameDialog, "_preset_size", lambda dialog, name: sizes.get(name, dialog.standard_size))
        patcher.start()
        self.addCleanup(patcher.stop)

    def dialog(self, names=("a.mkv", "b.mkv"), settings=True, **fields):
        items = [make(self.folder, name, **fields) for name in names]
        dialog = BatchRenameDialog(items, items, SubtitleOptions(), True, None, self.settings if settings else None)
        self.addCleanup(dialog.deleteLater)
        return dialog



class LabelDialogTests(DialogCase):
    @staticmethod
    def menu(dialog):
        return {action.text().split("\t")[0]: action for action in dialog.labels_menu().actions() if action.text()}

    def test_the_menu_lists_the_labels_in_settings_with_examples_and_ticks_the_chosen(self):
        dialog = self.dialog()
        menu = self.menu(dialog)
        self.assertEqual(list(menu), ["{quality}", "{codec}", "pt1", "pt2"])
        self.assertEqual([action.isChecked() for action in menu.values()], [False] * 4)
        self.assertIn("e.g.", next(action.text() for action in dialog.labels_menu().actions() if action.text().startswith("{quality}")))
        self.settings.setValue("filenames/labels", "[Remux]\n4K")
        self.assertEqual(list(self.menu(dialog)), ["[Remux]", "4K"])

    def test_choosing_labels_changes_the_preview_and_every_included_file_gets_them(self):
        dialog = self.dialog()
        dialog.set_pattern("Show <Inc Nr:01>")
        self.menu(dialog)["{quality}"].trigger()
        self.menu(dialog)["pt1"].trigger()
        self.assertEqual(dialog.labels, ("{quality}", "pt1"))
        self.assertEqual([row["target"] for row in dialog.model.rows], ["Show 01.1080p.pt1.mkv", "Show 02.1080p.pt1.mkv"])
        self.assertTrue(self.menu(dialog)["pt1"].isChecked())
        self.assertEqual(dialog.state["chosenLabels"], "{quality}, pt1")
        self.menu(dialog)["pt1"].trigger()
        self.assertEqual(dialog.labels, ("{quality}",))
        dialog.set_included(1, False)
        self.assertEqual([row["target"] for row in dialog.model.rows], ["Show 01.1080p.mkv", ""])

    def test_labels_every_selected_file_has_start_ticked(self):
        dialog = self.dialog(labels=("{codec}",))
        self.assertEqual(dialog.labels, ("{codec}",))
        self.assertTrue(self.menu(dialog)["{codec}"].isChecked())
        items = [make(self.folder, "c.mkv", labels=("pt1", "{codec}")), make(self.folder, "d.mkv", labels=("{codec}",))]
        dialog = BatchRenameDialog(items, items, SubtitleOptions(), True, None, self.settings)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.labels, ("{codec}",))
        self.assertFalse(self.menu(dialog)["pt1"].isChecked())

    def test_a_label_a_file_has_that_settings_no_longer_lists_is_still_listed(self):
        self.settings.setValue("filenames/labels", "pt1")
        dialog = self.dialog(labels=("[Old]",))
        self.assertEqual(list(self.menu(dialog)), ["pt1", "[Old]"])

    def test_the_keep_switch_is_off_at_first_and_changes_the_preview(self):
        dialog = self.dialog(("Show 1080p [HDR10].mkv", "Other pt2.mkv"))
        dialog.set_pattern("New <Inc Nr:1>")
        self.assertFalse(dialog.state["keepLabels"])
        self.assertEqual(dialog.model.rows[0]["target"], "New 1.mkv")
        dialog.set_keep_labels(True)
        self.assertTrue(dialog.state["keepLabels"])
        self.assertEqual([row["target"] for row in dialog.model.rows], ["New 1.1080p [HDR10].mkv", "New 2.pt2.mkv"])

    def test_the_dialog_reads_details_for_labels_that_need_them(self):
        items = [make(self.folder, "a.mkv", None)]
        with patch("mediaflo.dialogs.read_media_details", return_value=MEDIA):
            dialog = BatchRenameDialog(items, items, SubtitleOptions(), True, None, self.settings)
            self.addCleanup(dialog.deleteLater)
            dialog.set_pattern("Show")
            dialog.set_label("{quality}", True)
            self.assertEqual(dialog.model.rows[0]["pill"], "Reading…")
            for _ in range(200):
                self.app.processEvents()
                if items[0].media is not None:
                    break
                import time
                time.sleep(0.01)
            self.app.processEvents()
        self.assertEqual(dialog.model.rows[0]["target"], "Show.1080p.mkv")

    def test_a_missing_value_shows_what_is_missing_and_not_a_name_that_looks_real(self):
        dialog = self.dialog()
        dialog.set_pattern("<Show> - <Episode title>")
        row = dialog.model.rows[0]
        self.assertTrue(row["noName"])
        self.assertIn("No match for <Show>", row["target"])
        self.assertIn("No match for <Show>", row["pillTip"])
        self.assertEqual(row["pill"], "No value")

    def test_presets_and_the_last_setup_keep_the_labels_and_the_switch(self):
        dialog = self.dialog()
        dialog.set_pattern("Mine <Inc Nr:01>")
        dialog.set_label("pt2", True)
        dialog.set_keep_labels(True)
        with patch("mediaflo.dialogs.QInputDialog.getText", return_value=("Tagged", True)):
            dialog.save_preset_as()
        dialog.set_label("pt2", False)
        dialog.set_keep_labels(False)
        dialog.load_preset("Tagged")
        self.assertEqual((dialog.labels, dialog.keep_labels), (("pt2",), True))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.accept()
        again = self.dialog()
        self.assertEqual((again.pattern, again.labels, again.keep_labels), ("Mine <Inc Nr:01>", ("pt2",), True))

    def test_accepting_stores_the_chosen_labels_for_each_renamed_item(self):
        dialog = self.dialog(("a.mkv", "b.mkv"))
        dialog.set_pattern("Show <Inc Nr:01>")
        self.assertEqual([entry.labels for entry in dialog.plan], [None, None])
        dialog.set_label("pt2", True)
        dialog.set_label("{codec}", True)
        self.assertEqual([entry.labels for entry in dialog.plan], [("{codec}", "pt2")] * 2)
        self.assertEqual([entry.labels_before for entry in dialog.plan], [()] * 2)
        # Files that already have a label of their own keep it, and one that was ticked at the start and then unticked goes.
        items = [make(self.folder, "c.mkv", labels=("pt1", "{codec}")), make(self.folder, "d.mkv", labels=("{codec}",))]
        both = BatchRenameDialog(items, items, SubtitleOptions(), True, None, self.settings)
        self.addCleanup(both.deleteLater)
        both.set_pattern("X <Inc Nr:1>")
        both.set_label("{codec}", False)
        both.set_label("pt2", True)
        self.assertEqual([entry.labels for entry in both.plan], [("pt1", "pt2"), ("pt2",)])
        self.assertEqual([entry.labels_before for entry in both.plan], [("pt1", "{codec}"), ("{codec}",)])

    def test_labels_chosen_equal_to_the_items_own_are_not_stored_again(self):
        dialog = self.dialog(labels=("{codec}",))
        dialog.set_pattern("X <Inc Nr:1>")
        self.assertEqual([entry.labels for entry in dialog.plan], [None, None])


class WindowSizeTests(DialogCase):
    def test_the_dialog_has_the_window_size_button_and_starts_standard(self):
        dialog = self.dialog()
        self.assertEqual((dialog.state["windowSize"], dialog.size()), ("standard", dialog.standard_size))
        self.assertEqual([choice["value"] for choice in dialog.state["windowSizes"]], ["small", "standard", "large", "maximized", "fullScreen"])
        pending = [dialog.view.rootObject()]
        names = set()
        while pending:
            item = pending.pop()
            names.add(item.objectName())
            pending.extend(item.childItems())
        self.assertIn("windowSizeButton", names)

    def test_the_chosen_size_is_remembered_across_openings(self):
        dialog = self.dialog()
        dialog.setWindowSize("small")
        self.assertEqual(dialog._window_size_name(), "small")
        dialog.reject()
        self.assertEqual(self.settings.value("batch_rename/window_size"), "small")
        again = self.dialog()
        self.assertEqual(again._window_size_name(), "small")
        self.assertEqual(again.state["windowSize"], "small")
        again.setWindowSize("large")
        again.reject()
        self.assertEqual(self.settings.value("batch_rename/window_size"), "large")
        third = self.dialog()
        self.assertEqual(third._window_size_name(), "large")
        third.setWindowSize("standard")
        third.reject()
        self.assertEqual(self.dialog()._window_size_name(), "standard")

    def test_maximized_and_full_screen_are_remembered_and_applied_when_shown(self):
        for name in ("maximized", "fullScreen"):
            self.settings.setValue("batch_rename/window_size", name)
            dialog = self.dialog()
            dialog.show()
            for _ in range(20):
                self.app.processEvents()
            self.assertEqual(dialog._window_size_name(), name)
            dialog.reject()
            self.assertEqual(self.settings.value("batch_rename/window_size"), name)

    def test_a_size_that_is_not_known_opens_standard_and_a_dragged_size_is_not_a_choice(self):
        self.settings.setValue("batch_rename/window_size", "huge")
        self.assertEqual(self.dialog()._window_size_name(), "standard")
        dialog = self.dialog()
        dialog.resize(QSize(900, 760))
        dialog.reject()
        self.assertEqual(self.settings.value("batch_rename/window_size"), "standard")

    def test_without_settings_the_dialog_opens_standard(self):
        dialog = self.dialog(settings=False)
        dialog.setWindowSize("large")
        dialog.reject()
        self.assertEqual(dialog._window_size_name(), "large")


if __name__ == "__main__":
    unittest.main()

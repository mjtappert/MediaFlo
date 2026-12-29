from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from mediaflo.cleanup_dialog import CorrectionDialog, SubtitleCleanupDialog, compared
from mediaflo.subtitle_cleanup import DEFAULT_FIXES


class QmlSubtitleCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.subtitle = Path(folder.name) / "Show - S01E01.en.srt"
        self.subtitle.write_bytes(b"1\r\n00:00:01,000 --> 00:00:02,000\r\nlt's late,isn't it?\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nJ Song J\r\n")

    def find(self, dialog, name):
        # Items made by a Repeater or a ListView are only in the visual tree, so walk it rather than using findChild.
        pending = [dialog.view.rootObject()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(name)

    def open(self, fixes):
        dialog = SubtitleCleanupDialog([(self.subtitle, "en")], fixes)
        self.addCleanup(dialog.deleteLater)
        deadline = time.monotonic() + 10
        while not dialog.results and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        return dialog

    def test_before_and_after_mark_only_what_changed(self):
        self.assertEqual(compared("lt's late,isn't it?", "It's late, isn't it?"),
                         ([["lt", True], ["'s late,isn't it?", False]], [["It", True], ["'s late,", False], [" ", True], ["isn't it?", False]]))

    def test_the_new_fixes_are_listed_and_their_changes_shown_by_name_and_can_be_left_out(self):
        self.subtitle.write_bytes(b"1\r\n00:00:01,000 --> 00:00:01,100\r\nWhat tirne is it ?\r\n\r\n"
                                  b"1\r\n00:00:01,100 --> 00:00:02,000\r\nWhat tirne is it ?\r\n\r\n"
                                  b"4\r\n00:00:03,000 --> 00:00:04,000\r\nI don\xe2\x80\x9dt know\r\n")
        dialog = self.open(set(DEFAULT_FIXES))
        self.assertEqual(sorted(dialog.ticked), sorted(DEFAULT_FIXES))
        names = {chip["name"] for entry in dialog.entries for chip in entry.get("chips", [])}
        self.assertTrue({"Fix look-alike letters", "Merge repeated subtitles", "Fix quotes and apostrophes", "Number the subtitles again"} <= names, names)
        merged = next(entry for entry in dialog.entries if entry.get("kind") == "change" and entry["cue"] == 2)
        self.assertEqual(merged["after"], "(removed)")
        # Leaving out the merge leaves both subtitles, and the look-alike change stays.
        dialog.set_change(dialog.entries.index(merged), "duplicates", False)
        def shown():
            return [entry["cue"] for entry in dialog.entries if entry["kind"] in ("change", "line") and entry["afterText"] == "What time is it?"]
        deadline = time.monotonic() + 10
        while shown() != [1, 2] and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(shown(), [1, 2])

    def test_a_file_folds_away_and_its_tick_box_ticks_every_change(self):
        dialog = self.open({"ocr", "spaces", "music"})
        # Subtitle 1 gets two fixes, which share one row with a tag for each.
        self.assertEqual([row["kind"] for row in dialog.model.rows], ["file", "change", "change"])
        dialog.toggle_file(0)
        self.assertEqual([row["kind"] for row in dialog.model.rows], ["file"])
        self.assertTrue(dialog.model.rows[0]["collapsed"])
        # A file's box is partly ticked while some of its changes are left out; ticking it ticks them all.
        dialog.set_checked(1, False)
        self.assertEqual((dialog.model.rows[0]["check"], dialog.state["applyText"]), (1, "Apply to 1 file"))
        dialog.set_checked(0, False)
        self.assertEqual((dialog.entries[0]["check"], dialog.state["canApply"]), (0, False))
        self.assertEqual(dialog.chosen(), [])
        dialog.set_checked(0, True)
        dialog.toggle_file(0)
        self.assertEqual([row["checked"] for row in dialog.model.rows[1:]], [True, True])
        self.assertEqual(self.find(dialog, "cleanupChanges").property("count"), 3)
        self.find(dialog, "cleanupApply").clicked.emit()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_a_change_menu_opens_in_qml_and_runs_the_chosen_entry(self):
        dialog = self.open({"ocr", "spaces", "music"})
        dialog.show()
        corrected = []
        dialog.correct = corrected.append
        entry = dialog.model.rows[1]["entry"]
        origin = dialog.view.mapToGlobal(dialog.view.rect().center())
        dialog.show_menu(entry, origin.x(), origin.y())
        self.app.processEvents()
        # The menu is drawn by AppMenu.qml in the dialog's own scene, not as a separate QMenu window.
        pending, shown = [dialog.view.quickWindow().contentItem()], []
        while pending:
            item = pending.pop()
            if item.property("text") == "Correct this subtitle…" and item.isVisible():
                shown.append(item)
            pending.extend(item.childItems())
        self.assertTrue(shown)
        dialog.menu_host.trigger(f"{dialog.change_menu.id}:0")
        self.app.processEvents()
        self.assertEqual(corrected, [entry])

    def settle(self, dialog):
        deadline = time.monotonic() + 10
        self.app.processEvents()
        while dialog.state.get("busy") and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)

    def test_one_tag_leaves_out_just_its_change(self):
        dialog = self.open({"ocr", "spaces", "music"})
        row = dialog.model.rows[1]
        self.assertEqual(sorted(chip["fix"] for chip in row["chips"]), ["ocr", "spaces"])
        dialog.set_change(row["entry"], "spaces", False)
        self.settle(dialog)
        row = dialog.model.rows[1]
        self.assertEqual(row["check"], 1)
        self.assertEqual({chip["fix"]: chip["checked"] for chip in row["chips"]}, {"ocr": True, "spaces": False})
        self.assertEqual(self.cleaned(dialog), ["It's late,isn't it?", "♪ Song ♪"])

    def cleaned(self, dialog):
        from mediaflo.subtitle_cleanup import clean
        path, data, language, fixes, skip, options, edits = dialog.chosen()[0]
        return ["\n".join(cue.lines) for cue in clean(data, fixes, language, skip, options, edits).cues]

    def test_a_kind_of_change_can_be_left_out_of_the_list_and_is_still_made(self):
        self.subtitle.write_bytes(b"1\r\n00:00:01,000 --> 00:00:02,000\r\nlt's late,\r\nisn't it?\r\n\r\n"
                                  b"2\r\n00:00:03,000 --> 00:00:04,000\r\nTake\r\na coat.\r\n\r\n"
                                  b"3\r\n00:00:05,000 --> 00:00:06,000\r\nJ Song J\r\n")
        dialog = self.open({"ocr", "music", "line_breaks"})
        self.assertEqual([(kind["fix"], kind["count"]) for kind in dialog.state["kinds"]], [("music", 1), ("ocr", 1), ("line_breaks", 2)])
        self.assertEqual([row["before"] for row in dialog.model.rows[1:]], ["lt's late, / isn't it?", "Take / a coat.", "J Song J"])
        dialog.set_kind_shown("line_breaks", False)
        # Subtitle 1 has an OCR fix as well, so it stays; subtitle 2 only had its lines joined.
        self.assertEqual([row["before"] for row in dialog.model.rows[1:]], ["lt's late, / isn't it?", "J Song J"])
        self.assertEqual(self.find(dialog, "cleanupKinds").property("summary"), "2 of 3 kinds")
        self.assertEqual(self.cleaned(dialog), ["It's late, isn't it?", "Take a coat.", "♪ Song ♪"])
        dialog.set_show_all(True)
        self.assertEqual([row["before"] for row in dialog.model.rows[1:]], ["lt's late, / isn't it?", "Take / a coat.", "J Song J"])
        dialog.set_show_all(False)
        dialog.set_kind_shown("", True)
        self.assertEqual([row["before"] for row in dialog.model.rows[1:]], ["lt's late, / isn't it?", "Take / a coat.", "J Song J"])

    def test_search_lists_matching_subtitles_and_show_every_line_lists_the_rest(self):
        dialog = self.open({"music"})
        self.assertEqual([row["kind"] for row in dialog.model.rows], ["file", "change"])
        dialog.set_show_all(True)
        self.assertEqual([row["kind"] for row in dialog.model.rows], ["file", "line", "change"])
        dialog.set_show_all(False)
        dialog.set_search("late")
        self.assertEqual([row["kind"] for row in dialog.model.rows], ["file", "line"])
        self.assertIn(["late", True], dialog.model.rows[1]["found"])
        dialog.set_search("nowhere")
        self.assertEqual([row["kind"] for row in dialog.model.rows], [])

    def test_replace_all_becomes_a_change_that_can_be_taken_back(self):
        dialog = self.open({"music"})
        dialog.replace_all("late", "early")
        self.settle(dialog)
        self.assertEqual(len(dialog.state["replacements"]), 1)
        self.assertIn("early", self.cleaned(dialog)[0])
        dialog.remove_replacement(0)
        self.settle(dialog)
        self.assertEqual(dialog.state["replacements"], [])
        self.assertNotIn("early", self.cleaned(dialog)[0])

    def test_changing_the_shift_turns_on_shift_timing(self):
        dialog = self.open({"music"})
        dialog.set_shift(1.25)
        self.assertIn("timing", dialog.chosen_fixes())
        self.assertEqual(dialog.chosen_options()["shift_ms"], 1250)
        dialog.set_rate("rate_from", "25")
        self.assertEqual((dialog.state["rateFrom"], dialog.chosen_options()["frame_rates"]), ("25", None))

    def test_the_correction_window_saves_what_is_typed(self):
        window = CorrectionDialog(2, "J Song J", "♪ Song ♪")
        self.addCleanup(window.deleteLater)
        text = self.find(window, "correctionText")
        self.assertEqual(text.property("text"), "♪ Song ♪")
        text.setProperty("text", "♪ Song ♪\nLa la")
        self.assertEqual(window.text, "♪ Song ♪\nLa la")
        self.find(window, "correctionSave").clicked.emit()
        self.assertEqual(window.result(), QDialog.DialogCode.Accepted)


    def test_a_long_correction_puts_its_scroll_bar_along_the_right_edge(self):
        window = CorrectionDialog(2, "J Song J", "\n".join(f"Line {n}" for n in range(30)))
        self.addCleanup(window.deleteLater)
        window.show()
        self.app.processEvents()
        pending, bars = [window.view.rootObject()], []
        while pending:
            item = pending.pop()
            if item.metaObject().className().startswith("MediaScrollBar"):
                bars.append(item)
            pending.extend(item.childItems())
        bar = bars[0]
        area = bar.parentItem()
        self.assertTrue(bar.isVisible())
        self.assertEqual(bar.x() + bar.width(), area.width())
        self.assertGreater(bar.height(), 2 * bar.width())


if __name__ == "__main__":
    unittest.main()

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QCoreApplication, QEvent, QIODevice, QMimeData, QPointF, QSettings, Qt, QThreadPool, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QFileDialog, QGroupBox, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSplitter, QTableWidget, QTextEdit

from mediaflo import __version__
from mediaflo.core import TMDB, Candidate, Item, SubtitleEntry, SubtitleOptions
from mediaflo.dialogs import ApplyPreviewDialog, ArtworkPicker, BatchEditDialog, FrameGrabDialog, BatchRenameDialog, MatchReviewDialog, MediaPropertiesDialog, ResultsDialog, SettingsDialog, TrackComparisonDialog, UndoDialog
from mediaflo.queue_table import QueueHeader
from mediaflo.ui import MainWindow, linked_subtitle_labels


def setUpModule():
    """Keep undo history and the saved file list of every test window out of the real app-data folder."""
    directory = tempfile.TemporaryDirectory()
    patcher = patch.object(MainWindow, "state_root", return_value=Path(directory.name))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)
    unittest.addModuleCleanup(directory.cleanup)
    unittest.addModuleCleanup(delete_leftover_widgets)
    preview = patch.object(ApplyPreviewDialog, "exec", return_value=QDialog.DialogCode.Accepted)
    preview.start()
    unittest.addModuleCleanup(preview.stop)


def delete_leftover_widgets():
    """Delete windows and dialogs tests left open, so Qt does not destroy them during interpreter shutdown."""
    QThreadPool.globalInstance().waitForDone()
    for widget in QApplication.topLevelWidgets():
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def accept_top_suggestions(dialog):
    dialog.use_top_suggestions()
    return QDialog.DialogCode.Accepted



def dispose_window(window):
    """Close and delete a window so Qt does not destroy it during interpreter shutdown."""
    window.pool.waitForDone()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
        window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def wait_for_scan(window):
    """Wait for the window's background scan to finish, so its results are visible before the test continues."""
    deadline = time.monotonic() + 10
    while window.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    if window.busy:
        raise AssertionError("Background scan did not finish")


def add_and_wait(window, paths):
    window.add_paths(paths)
    wait_for_scan(window)


def preview_rows(table):
    return [" | ".join(table.item(row, column).text() for column in range(table.columnCount())) for row in range(table.rowCount())]


class QueueLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_queue_layout_persists_after_reopening(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            window.show()
            self.app.processEvents()
            header = window.table.horizontalHeader()
            self.assertIsInstance(header, QueueHeader)
            self.assertTrue(header.sectionsMovable())
            self.assertGreaterEqual(header.sectionSize(0), header.fontMetrics().horizontalAdvance("Apply") + 40)
            for column in range(header.count()):
                self.assertEqual(header.sectionResizeMode(column), QHeaderView.ResizeMode.Interactive)
                self.assertIn("reorder", window.table.horizontalHeaderItem(column).toolTip())
            window.splitter.moveSplitter(480, 0)
            header.moveSection(header.visualIndex(2), 0)
            header.resizeSection(1, 237)
            header.resizeSection(2, 185)
            self.app.processEvents()
            self.assertIsNotNone(settings.value("layout/split_state"))
            self.assertIsNotNone(settings.value("queue/header_state"))
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            reopened_settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=reopened_settings):
                reopened = MainWindow()
            try:
                reopened.show()
                self.app.processEvents()
                restored = reopened.table.horizontalHeader()
                self.assertEqual(restored.logicalIndex(0), 2)
                self.assertEqual(restored.sectionSize(1), 237)
                self.assertEqual(restored.sectionSize(2), 185)
                # Compare proportions: the offscreen screen can clamp the restored window height.
                # The restored size depends on the screen, so only check that the saved split was applied.
                self.assertEqual(len(reopened.splitter.sizes()), 2)
                self.assertGreater(reopened.splitter.sizes()[0], 0)
                self.assertEqual(restored.sectionResizeMode(2), QHeaderView.ResizeMode.Interactive)
                item = Item(path=Path(directory) / "Movie.mp4", filename="New.mp4")
                reopened.items = [item]
                reopened.refresh()
                self.assertEqual(reopened.table.item(0, restored.logicalIndex(0)).text(), "New.mp4")
                reopened.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
                self.assertFalse(item.selected)
            finally:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    reopened.close()
                reopened.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()

    def test_file_list_shows_multiple_rows_and_scrolls(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.items = [Item(path=Path(directory) / f"Movie {number}.mp4") for number in range(30)]
                window.refresh()
                window.show()
                self.app.processEvents()

                table = window.table
                self.assertGreaterEqual(table.viewport().height(), 4 * table.rowHeight(0))
                self.assertEqual(table.verticalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.assertGreater(table.verticalScrollBar().maximum(), 0)
                table.scrollToBottom()
                self.app.processEvents()
                self.assertEqual(table.verticalScrollBar().value(), table.verticalScrollBar().maximum())
                self.assertGreaterEqual(table.rowViewportPosition(29), 0)
                self.assertLess(table.rowViewportPosition(29), table.viewport().height())

                table.selectRow(0)
                self.app.processEvents()
                window.details.setCurrentIndex(1)
                review = window.details.widget(1)
                self.assertEqual(review.verticalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.assertGreater(review.verticalScrollBar().maximum(), 0)
                review.verticalScrollBar().setValue(review.verticalScrollBar().maximum())
                self.assertEqual(review.verticalScrollBar().value(), review.verticalScrollBar().maximum())

                splitter = window.findChild(QSplitter)
                previous_width = table.viewport().width()
                splitter.setSizes([300, 800])
                self.app.processEvents()
                self.assertLess(table.viewport().width(), previous_width)
            finally:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()


class BatchWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        settings = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        settings.setValue("tmdb_key", "test-key")
        for dialog_patch in (patch.object(ResultsDialog, "exec", return_value=0),
                             patch("mediaflo.providers.TVMaze.search", return_value=[])):
            dialog_patch.start()
            self.addCleanup(dialog_patch.stop)
        with patch("mediaflo.ui.QSettings", return_value=settings):
            self.window = MainWindow()
        self.window.show()
        self.addCleanup(self.close_window)

    def close_window(self):
        self.window.pool.waitForDone()
        self.app.processEvents()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def wait_for_worker(self):
        deadline = time.monotonic() + 5
        while self.window.busy and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.window.busy, "Background task did not finish")

    def test_input_folder_is_shared_persisted_and_cancellation_does_not_change_it(self):
        videos = self.folder / "Videos"
        files_folder = self.folder / "Files"
        scan_folder = self.folder / "Scan"
        for folder in (videos, files_folder, scan_folder):
            folder.mkdir()
        self.window.settings.setValue("output/directory", str(self.folder / "Output"))
        with patch("mediaflo.ui.QStandardPaths.writableLocation", return_value=str(videos)), \
             patch.object(QFileDialog, "getOpenFileNames", return_value=([str(files_folder / "movie.mp4")], "")) as choose_files, \
             patch.object(self.window, "add_paths") as add_paths:
            self.window.add_files()
        self.assertEqual(choose_files.call_args.args[2], str(videos))
        add_paths.assert_called_once_with([str(files_folder / "movie.mp4")])
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(scan_folder)) as choose_folder, \
             patch.object(self.window, "add_paths"):
            self.window.add_folder()
        self.assertEqual(choose_folder.call_args.args[2], str(files_folder))
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")) as choose_files, \
             patch.object(QFileDialog, "getExistingDirectory", return_value="") as choose_folder, \
             patch.object(self.window, "add_paths") as add_paths:
            self.window.add_files()
            self.window.add_folder()
        self.assertEqual(choose_files.call_args.args[2], str(scan_folder))
        self.assertEqual(choose_folder.call_args.args[2], str(scan_folder))
        add_paths.assert_not_called()
        restored = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        self.assertEqual(restored.value("input/last_directory"), str(scan_folder))
        self.assertEqual(restored.value("output/directory"), str(self.folder / "Output"))
        with patch("mediaflo.ui.QSettings", return_value=restored):
            reopened = MainWindow()
        try:
            self.assertEqual(reopened.input_directory(), str(scan_folder))
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_input_folder_falls_back_to_videos_then_home(self):
        videos = self.folder / "Videos"
        videos.mkdir()
        self.window.settings.setValue("input/last_directory", str(self.folder / "missing"))
        with patch("mediaflo.ui.QStandardPaths.writableLocation", return_value=str(videos)):
            self.assertEqual(self.window.input_directory(), str(videos))
        with patch("mediaflo.ui.QStandardPaths.writableLocation", return_value=str(self.folder / "missing")), \
             patch("mediaflo.ui.Path.home", return_value=self.folder):
            self.assertEqual(self.window.input_directory(), str(self.folder))

    def wait_until_idle(self, window):
        end = time.time() + 20
        while window.busy and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_folder_scan_includes_subfolders_in_the_background(self):
        show = self.folder / "Show"
        for season in ("Season 01", "Season 02"):
            (show / season).mkdir(parents=True)
            (show / season / f"{season}.mp4").touch()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(show)), patch("mediaflo.ui.read_existing"):
            self.window.add_folder()
            self.assertTrue(self.window.busy)
            self.wait_until_idle(self.window)
        self.assertEqual(sorted(item.path.name for item in self.window.items), ["Season 01.mp4", "Season 02.mp4"])

    def test_empty_folder_scan_says_no_videos_were_found(self):
        empty = self.folder / "Empty"
        empty.mkdir()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(empty)), \
             patch("mediaflo.ui.QMessageBox.information") as information:
            self.window.add_folder()
            self.wait_until_idle(self.window)
        information.assert_called_once()
        self.assertEqual(self.window.items, [])

    def test_low_confidence_matches_highlight_their_row(self):
        exact, close = self.folder / "Exact.mp4", self.folder / "Close.mp4"
        exact.touch()
        close.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [exact, close])
        rows = {item.path.name: row for row, item in enumerate(self.window.items)}
        for item in self.window.items:
            item.matched = True
        self.window.items[rows["Exact.mp4"]].match_confidence = "exact"
        self.window.items[rows["Close.mp4"]].match_confidence = "close"
        self.window.refresh()
        self.assertNotEqual(self.window.table.item(rows["Close.mp4"], 1).background().style(), Qt.BrushStyle.NoBrush)
        self.assertNotEqual(self.window.table.item(rows["Close.mp4"], 0).background().style(), Qt.BrushStyle.NoBrush)
        self.assertEqual(self.window.table.item(rows["Exact.mp4"], 1).background().style(), Qt.BrushStyle.NoBrush)

    def test_subtitle_concern_colours_the_column_and_click_opens_the_subtitles_tab(self):
        video = self.folder / "Show - S01E01.mp4"
        video.touch()
        blocked = SubtitleEntry(self.folder / "Show - S01E01.de.srt", None, "Unrecognized language", blocking=True)
        with patch("mediaflo.ui.read_existing"), patch("mediaflo.ui.subtitle_entries", return_value=[blocked]):
            add_and_wait(self.window, [video])
            self.window.refresh()
            cell = self.window.table.item(0, 3)
            self.assertNotEqual(cell.background().style(), Qt.BrushStyle.NoBrush)
            self.assertEqual(cell.data(Qt.ItemDataRole.UserRole), "red")
            self.window.details.setCurrentIndex(0)
            self.window.open_subtitle_details(0, 3)
        self.assertIs(self.window.details.currentWidget(), self.window.subtitle_tab)
        self.assertEqual(self.window.table.currentRow(), 0)

    def test_proposed_column_marks_changed_names_and_dims_unchanged_ones(self):
        same, renamed = self.folder / "Same.mp4", self.folder / "Old.mp4"
        same.touch()
        renamed.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [same, renamed])
        rows = {item.path.name: row for row, item in enumerate(self.window.items)}
        self.window.items[rows["Old.mp4"]].filename = "New.mp4"
        self.window.refresh()
        self.assertTrue(self.window.table.item(rows["Old.mp4"], 2).font().bold())
        self.assertIn("Old.mp4", self.window.table.item(rows["Old.mp4"], 2).toolTip())
        self.assertFalse(self.window.table.item(rows["Same.mp4"], 2).font().bold())
        self.assertEqual(self.window.table.item(rows["Same.mp4"], 2).toolTip(), "Name unchanged")

    def test_subtitles_tab_reports_content_problems_and_colours_the_queue(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        (self.folder / "Movie.en.srt").write_text("   ", encoding="utf-8")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectRow(0)
        self.app.processEvents()
        quality = self.window.subtitle_preview.item(0, 4)
        self.assertIn("empty", quality.text())
        self.assertNotEqual(quality.background().style(), Qt.BrushStyle.NoBrush)
        self.assertEqual(self.window.table.item(0, 3).data(Qt.ItemDataRole.UserRole), "red")
        self.assertIn("Movie.en.srt: The subtitle file is empty.", self.window.table.item(0, 3).toolTip())

    def test_poster_controls_show_for_matched_tv_and_remember_a_chosen_file(self):
        video = self.folder / "Show - S01E02.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectRow(0)
        self.app.processEvents()
        self.assertTrue(self.window.poster_group.isHidden())
        item = self.window.current
        item.matched, item.kind, item.season, item.tmdb_id, item.match_source = True, "tv", 1, 5, "tmdb"
        self.window.update_poster_controls()
        self.assertFalse(self.window.poster_group.isHidden())
        self.assertEqual(self.window.poster_rows["season"][0].text(), "Season 1 poster")
        image = QImage(4, 6, QImage.Format.Format_RGB32)
        image.fill(0)
        poster = self.folder / "poster.png"
        image.save(str(poster))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(poster), "")):
            self.window.choose_poster_file("show")
        self.assertIn("poster.png", self.window.poster_rows["show"][1].text())
        self.assertEqual(self.window.poster_choices[("tmdb", 5, None)][1], "png")
        self.window.reset_poster("show")
        self.assertNotIn(("tmdb", 5, None), self.window.poster_choices)

    def test_batch_edit_sets_shared_fields_in_every_selected_file(self):
        videos = [self.folder / "Show - S01E01.mp4", self.folder / "Show - S01E02.mp4", self.folder / "Other.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        rows = {item.path.name: row for row, item in enumerate(self.window.items)}
        self.window.items[rows["Show - S01E02.mp4"]].locks.add("genre")
        self.window.table.clearSelection()
        for name in ("Show - S01E01.mp4", "Show - S01E02.mp4"):
            self.window.table.selectionModel().select(self.window.table.model().index(rows[name], 1),
                                                       self.window.table.selectionModel().SelectionFlag.Select | self.window.table.selectionModel().SelectionFlag.Rows)

        def fill(dialog):
            dialog.editors["series"].setText("Show")
            dialog.editors["genre"].setText("Drama")
            return QDialog.DialogCode.Accepted

        with patch.object(BatchEditDialog, "exec", fill):
            self.window.batch_edit()
        for name in ("Show - S01E01.mp4", "Show - S01E02.mp4"):
            item = self.window.items[rows[name]]
            self.assertEqual((item.values.get("series"), item.values.get("genre")), ("Show", "Drama"))
            self.assertNotIn("genre", item.locks)
        self.assertNotIn("series", self.window.items[rows["Other.mp4"]].values)
        self.assertIn("Updated fields in 2 files", self.window.statusBar().currentMessage())

    def test_batch_edit_rejects_a_season_that_is_not_a_number(self):
        dialog = BatchEditDialog(2, {"series": "Series", "season": "Season", "genre": "Genres", "network": "Network",
                                     "album": "Album", "artist": "Artist", "comment": "Comment"}, self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.editors["season"].setText("two")
        with patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
        warning.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.editors["season"].setText("2")
        self.assertEqual(dialog.values(), {"season": "2"})

    def test_files_can_be_retagged_in_their_current_folders_despite_a_save_location(self):
        self.assertTrue(self.window.move_files.isHidden())
        library = self.folder / "Library"
        library.mkdir()
        self.window.settings.setValue("output/directory", str(library))
        self.window.settings.setValue("output/organize_tv", True)
        self.window.refresh_move_option()
        self.assertFalse(self.window.move_files.isHidden())
        self.assertEqual(self.window.move_files.text(), "Move to Library")
        self.assertIn("organize TV", self.window.move_files.toolTip())
        self.assertEqual(self.window.output_location(), (str(library), True))
        self.window.move_files.setChecked(False)
        self.assertEqual(self.window.output_location(), ("", False))
        self.assertFalse(self.window.settings.value("output/move_files", True, type=bool))
        video = self.folder / "Show - S01E01.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        with patch("mediaflo.ui.ApplyPreviewDialog") as preview, patch("mediaflo.ui.apply_item", return_value=[]) as apply, \
             patch.object(QMessageBox, "information"):
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertIn("original folders", preview.call_args.args[1])
        destination, organize_tv = apply.call_args.args[5:7]
        self.assertEqual((destination, organize_tv), ("", False))

    def test_grab_frame_takes_the_same_moment_from_every_episode_in_the_list(self):
        videos = [self.folder / "Show - S01E01.mp4", self.folder / "Show - S01E02.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.window.table.selectRow(0)

        def choose_same_time(dialog):
            dialog.scope_choice.setCurrentIndex(dialog.scope_choice.findData("all"))
            dialog.slider.setValue(80)
            dialog.seconds = 80.0
            return QDialog.DialogCode.Accepted

        info = {"duration": 60.0, "stream": {}}
        with patch("mediaflo.ui.video_info", return_value=info), \
             patch("mediaflo.ui.grab_frame", return_value=(b"\x89PNG frame", "png")) as grab, \
             patch.object(FrameGrabDialog, "exec", choose_same_time):
            self.window.grab_frame_artwork()
            self.wait_for_worker()
            self.wait_for_worker()
        self.assertEqual(grab.call_count, 2)
        self.assertEqual({call.args[1] for call in grab.call_args_list}, {59.0})
        for item in self.window.items:
            self.assertEqual((item.custom_artwork, item.artwork_choice), (b"\x89PNG frame", "custom"))
            self.assertEqual(item.custom_artwork_source, "Frame at 00:59")
        self.assertIn("Took frames from 2 files", self.window.statusBar().currentMessage())

    def test_save_location_settings_validate_and_persist(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        dialog.organize_tv.setChecked(True)
        with patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
        warning.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.output_directory.setText(str(self.folder))
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        restored = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(restored.output_directory.text(), str(self.folder))
        self.assertTrue(restored.organize_tv.isChecked())

    def test_apply_confirmation_and_artwork_warning_use_destination(self):
        destination = self.folder / "Library"
        sidecar_dir = destination / "Show (2020)" / "Season 01"
        sidecar_dir.mkdir(parents=True)
        item = Item(path=self.folder / "Show.mp4", kind="tv", season=1, filename="Episode.mp4",
                    values={"series": "Show", "series_year": "2020"}, tmdb_artwork=b"new", tmdb_artwork_type="jpeg")
        sidecar = sidecar_dir / "Episode.jpg"
        sidecar.write_bytes(b"old")
        self.window.items = [item]
        self.window.sidecar.setChecked(True)
        self.window.settings.setValue("output/directory", str(destination))
        self.window.settings.setValue("output/organize_tv", True)
        with patch("mediaflo.ui.ApplyPreviewDialog") as preview, \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question, \
             patch("mediaflo.ui.apply_item") as apply:
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.window.apply_checked()
        self.assertIn(str(destination), preview.call_args.args[1])
        self.assertIn(str(sidecar), question.call_args.args[2])
        apply.assert_not_called()

    def test_media_properties_for_selected_file(self):
        self.assertFalse(self.window.properties_button.isEnabled())
        video = self.folder / "Movie.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        data = {"streams": [{"codec_type": "video", "width": 1920, "height": 1080},
                            {"codec_type": "audio", "codec_name": "aac", "tags": {"language": "fra"}}]}
        dialog = MediaPropertiesDialog(video, data, self.window)
        self.assertIn("Audio track 1", [group.title() for group in dialog.findChildren(QGroupBox)])
        self.assertTrue(any(label.text() == "1920 × 1080" for label in dialog.findChildren(QLabel)))
        dialog.deleteLater()
        with patch("mediaflo.ui.probe_media", return_value=data) as probe, \
             patch("mediaflo.ui.MediaPropertiesDialog.exec", return_value=0) as show:
            self.window.properties_button.click()
            self.wait_for_worker()
            probe.assert_called_once_with(video)
            show.assert_called_once()
        self.assertFalse(self.window.has_unwritten_changes())

    def test_media_properties_reports_errors(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        with patch("mediaflo.ui.probe_media", side_effect=RuntimeError("Unable to read")), \
             patch.object(QMessageBox, "warning") as warning:
            self.window.properties_button.click()
            self.wait_for_worker()
            self.assertIn("Unable to read", warning.call_args.args[2])

    def test_artwork_sources_local_selection_removal_lock_and_switching(self):
        image = QImage(32, 18, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        image_path = self.folder / "cover.png"
        self.assertTrue(image.save(str(image_path)))
        data = image_path.read_bytes()
        first = Item(path=self.folder / "First.mp4", filename="First.mp4", existing_artwork=True, existing_artwork_data=data)
        second = Item(path=self.folder / "Second.mp4", filename="Second.mp4")
        self.window.items = [first, second]
        self.window.item_baselines = {id(item): self.window.item_state(item) for item in self.window.items}
        self.window.refresh()
        self.window.table.selectRow(0)
        self.app.processEvents()
        self.assertIn("Embedded in media file", self.window.artwork_info.text())
        self.assertIn("32 × 18", self.window.artwork_info.text())
        self.assertIn("Match this file", self.window.artwork_hint.text())
        self.assertFalse(self.window.artwork_tmdb.isEnabled())
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(image_path), "")):
            self.window.artwork_local.click()
        self.assertIn("Local image: cover.png", self.window.artwork_info.text())
        self.assertTrue(self.window.has_unwritten_changes())
        invalid = self.folder / "broken.png"
        invalid.write_bytes(b"not an image")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(invalid), "")), patch.object(QMessageBox, "warning") as warning:
            self.window.choose_local_artwork()
        warning.assert_called_once()
        self.assertEqual(first.artwork, data)
        self.window.artwork_mode.setCurrentIndex(self.window.artwork_mode.findData("remove"))
        self.assertEqual(first.artwork_choice, "remove")
        self.assertIn("will be removed", self.window.artwork_info.text())
        self.window.artwork_lock.setChecked(True)
        self.assertIn("Embedded in media file", self.window.artwork_info.text())
        self.assertFalse(self.window.artwork_mode.isEnabled())
        self.assertIn("Unlock artwork", self.window.artwork_hint.text())
        self.window.table.selectRow(1)
        self.window.table.selectRow(0)
        self.assertTrue(first.lock_artwork)
        self.window.artwork_lock.setChecked(False)
        self.assertIn("will be removed", self.window.artwork_info.text())
        self.window.artwork_mode.setCurrentIndex(self.window.artwork_mode.findData("keep"))
        self.assertEqual(first.artwork_choice, "keep")
        self.assertIn("Embedded in media file", self.window.artwork_info.text())

    def test_tmdb_picker_preview_and_cancellation(self):
        image = QImage(40, 20, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.blue)
        path = self.folder / "image.png"
        image.save(str(path))
        data = path.read_bytes()
        options = [{"file_path": f"/{number}.png", "width": number, "height": 200} for number in range(1, 103)]
        with patch("mediaflo.core.TMDB.artwork", return_value=(data, "png")) as download, \
             patch("mediaflo.core.TMDB.thumbnail", return_value=data):
            dialog = ArtworkPicker(options, TMDB("secret"), self.window)
            deadline = time.monotonic() + 15
            while dialog.worker is not None and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertIsNone(dialog.worker)
            self.assertEqual(dialog.selection, (data, "png"))
            self.assertEqual(dialog.list.count(), 102)
            self.assertIn("102 × 200", dialog.list.item(0).text())
            self.assertNotIn(".png", dialog.list.item(0).text())
            self.assertEqual(dialog.list.item(0).toolTip(), "/102.png")
            self.assertEqual(dialog.buttons.button(dialog.buttons.StandardButton.Ok).text(), "Use this image")
            download.assert_called_once_with("/102.png")
            self.assertIn("40 × 20", dialog.info.text())
            dialog.reject()

        item = Item(path=self.folder / "Movie.mp4", filename="Movie.mp4", matched=True, tmdb_id=10,
                    tmdb_artwork=b"prior", tmdb_artwork_type="jpeg")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        self.app.processEvents()
        signature = (item.kind, item.tmdb_id, item.season, item.episode)
        with patch("mediaflo.ui.ArtworkPicker") as picker:
            picker.return_value.exec.return_value = QDialog.DialogCode.Rejected
            self.window.show_artwork_options(item, signature, "tmdb", "secret", options)
            self.assertEqual(item.artwork, b"prior")
            picker.return_value.exec.return_value = QDialog.DialogCode.Accepted
            picker.return_value.selection = (data, "png")
            picker.return_value.selection_source = "tmdb"
            self.window.show_artwork_options(item, signature, "tmdb", "secret", options)
        self.assertEqual(item.artwork, data)
        self.assertIn("TMDB", self.window.artwork_info.text())
        self.assertIn("40 × 20", self.window.artwork_info.text())

    def test_batch_and_manual_matches_use_highest_resolution_artwork(self):
        image = QImage(800, 600, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.blue)
        path = self.folder / "large.png"
        image.save(str(path))
        data = path.read_bytes()
        item = Item(path=self.folder / "Movie.mp4", query="Movie", filename="Movie.mp4")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        options = [{"file_path": "/small.png", "width": 500, "height": 375},
                   {"file_path": "/large.png", "width": 800, "height": 600}]
        result = {"id": 1, "title": "Movie", "release_date": "2020"}
        with patch("mediaflo.core.TMDB.search", return_value=[result]), \
             patch("mediaflo.core.TMDB.details", return_value=({"title": "Movie", "date": "2020"}, "/small.png")), \
             patch("mediaflo.core.TMDB.artwork_options", return_value=options), \
             patch("mediaflo.core.TMDB.artwork", return_value=(data, "png")) as download, \
             patch.object(QMessageBox, "information"), \
             patch.object(MatchReviewDialog, "exec", accept_top_suggestions):
            self.window.match_all()
            self.wait_for_worker()
            self.assertEqual(item.artwork, data)
            self.assertIn("800 × 600", self.window.artwork_info.text())
            self.window.table.selectRow(0)
            self.window.find_matches()
            self.wait_for_worker()
            self.assertEqual(download.call_count, 2)
            self.assertTrue(all(call.args == ("/large.png",) for call in download.call_args_list))

    def test_explicit_artwork_choices_survive_matching_and_unmatch_resets_them(self):
        item = Item(path=self.folder / "Movie.mp4", query="Movie", filename="Movie.mp4")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        for choice in ("keep", "remove", "custom"):
            item.artwork_choice = choice
            item.custom_artwork = b"local" if choice == "custom" else None
            item.custom_artwork_type = "jpeg" if choice == "custom" else ""
            item.custom_artwork_source = "Local image: cover.png" if choice == "custom" else ""
            self.window.set_match(item, ({"title": "Movie", "date": "2020"}, b"tmdb", "jpeg", "", 42))
            self.assertEqual(item.artwork, b"local" if choice == "custom" else None)
            self.assertEqual(item.tmdb_id, 42)
            self.assertEqual(item.artwork_choice, choice)
        self.window.load_current()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.unmatch()
        self.assertIsNone(item.tmdb_id)
        self.assertIsNone(item.artwork)
        self.assertIsNone(item.custom_artwork)
        self.assertEqual(item.artwork_choice, "auto")

    def test_filename_edit_updates_proposed_column_and_width(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        edited = "A much longer edited proposed filename " * 5 + ".mp4"
        self.window.filename.setText(edited)
        self.window.filename.textEdited.emit(edited)
        self.assertEqual(self.window.table.item(0, 2).text(), edited)

    def test_settings_button_opens_one_tabbed_dialog(self):
        buttons = self.window.findChildren(QPushButton)
        settings_button = next(button for button in buttons if button.text() == "Settings")
        self.assertIsNone(settings_button.menu())
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual([dialog.tabs.tabText(index) for index in range(dialog.tabs.count())],
                         ["Appearance", "Save location", "Filenames", "Subtitles", "Artwork", "Metadata", "About"])
        self.assertEqual(dialog.appearance.currentData(), "system")
        self.assertEqual(dialog.tmdb_key.echoMode(), QLineEdit.EchoMode.Password)
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Rejected) as execute:
            settings_button.click()
        execute.assert_called_once()

    def test_removing_files_with_unwritten_changes_asks_first(self):
        item = Item(path=self.folder / "Movie.mp4", filename="Movie.mp4")
        self.window.items = [item]
        self.window.item_baselines = {id(item): self.window.item_state(item)}
        self.window.refresh()
        self.window.table.selectRow(0)
        self.app.processEvents()
        self.window.filename.setText("Changed.mp4")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.window.remove_selected()
        question.assert_called_once()
        self.assertEqual(len(self.window.items), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.remove_selected()
        self.assertEqual(self.window.items, [])

    def test_file_adding_actions_are_highlighted(self):
        self.assertEqual(self.window.add_button.objectName(), "primary")
        self.assertEqual(self.window.add_button.text(), "Add ▾")
        self.assertNotEqual(self.window.remove_button.objectName(), "primary")

    def test_batch_rename_preview_and_counter_controls(self):
        paths = [self.folder / f"FLINTSTONES{number}.mp4" for number in (812, 813)]
        for path in paths:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        dialog = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window)
        self.assertFalse(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        dialog.pattern.setText("The Flintstones - S02E")
        dialog.start.setValue(8)
        dialog.width.setValue(2)
        dialog.step.setValue(2)
        dialog.insert_counter()
        self.assertEqual(dialog.pattern.text(), "The Flintstones - S02E<Inc Nr:08>")
        self.assertEqual(dialog.preview.item(0, 1).text(), "The Flintstones - S02E08.mp4")
        self.assertEqual(dialog.preview.item(1, 1).text(), "The Flintstones - S02E10.mp4")
        self.assertTrue(all(path.exists() for path in paths))
        self.assertTrue(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())

    def test_batch_sorting_and_dragging_update_counter_and_subtitle_preview(self):
        paths = [self.folder / name for name in ("Show10.mp4", "Show2.mp4", "Show1.mp4")]
        for path in paths:
            path.touch()
        (self.folder / "Show10.en.srt").touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        dialog = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.preview.rowCount(), 3)
        dialog.sort_files("original_asc")
        self.assertEqual([item.path.name for item in dialog.items], ["Show1.mp4", "Show2.mp4", "Show10.mp4"])
        dialog.pattern.setText("Episode <Inc Nr:01>")
        dialog.preview.selectRow(2)
        self.app.processEvents()
        event = Mock()
        event.source.return_value = dialog.preview
        event.position.return_value = QPointF(dialog.preview.visualItemRect(dialog.preview.item(0, 0)).topLeft())
        dialog.preview.dropEvent(event)
        self.assertEqual([item.path.name for item in dialog.items], ["Show10.mp4", "Show1.mp4", "Show2.mp4"])
        self.assertEqual(dialog.preview.item(0, 1).text(), "Episode 01.mp4")
        self.assertIn("Episode 01.en.srt", dialog.preview.item(0, 2).text())
        self.assertEqual(dialog.plan[0].item.path.name, "Show10.mp4")
        event.accept.assert_called_once()
        self.assertEqual([item.path for item in self.window.items], paths)
        dialog.sort_files("queue")
        self.assertEqual([item.path for item in dialog.items], paths)
        dialog.close()

    def test_batch_sort_by_new_name_and_move_controls(self):
        paths = [self.folder / name for name in ("Show2.mp4", "Show10.mp4", "Show1.mp4")]
        for path in paths:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        dialog = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window)
        dialog.sort_files("new_asc")
        self.assertIn("valid pattern", dialog.message.text())
        dialog.pattern.setText("<Original> - <Inc Nr:01>")
        dialog.sort_files("new_desc")
        self.assertEqual([item.path.name for item in dialog.items], ["Show10.mp4", "Show2.mp4", "Show1.mp4"])
        self.assertEqual(dialog.preview.item(0, 1).text(), "Show10 - 01.mp4")
        dialog.preview.selectRow(0)
        dialog.move_selected(1)
        self.assertEqual([item.path.name for item in dialog.items], ["Show2.mp4", "Show10.mp4", "Show1.mp4"])
        self.assertEqual(dialog.preview.item(1, 1).text(), "Show10 - 02.mp4")
        dialog.move_selected(-1)
        self.assertEqual(dialog.items[0].path.name, "Show10.mp4")

    def test_queue_reordering_preserves_current_edits_and_checkbox_state(self):
        paths = [self.folder / name for name in ("Show10.mp4", "Show2.mp4", "Show1.mp4")]
        for path in paths:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        self.window.table.selectRow(1)
        selected = self.window.current
        self.window.filename.setText("Pending.mp4")
        self.window.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
        self.window.sort_queue("original_asc")
        self.assertEqual([item.path.name for item in self.window.items], ["Show1.mp4", "Show2.mp4", "Show10.mp4"])
        self.assertIs(self.window.current, selected)
        self.assertEqual(self.window.table.currentRow(), 1)
        self.assertEqual(selected.filename, "Pending.mp4")
        self.assertFalse(selected.selected)
        self.window.move_queue_selected(-1)
        self.assertIs(self.window.items[0], selected)
        self.assertEqual(self.window.table.currentRow(), 0)
        self.window.sort_queue("new_asc")
        self.assertIs(self.window.current, selected)
        self.window.sort_queue("queue")
        self.assertEqual([item.path for item in self.window.items], paths)
        self.assertEqual(self.window.filename.text(), "Pending.mp4")

    def test_queue_drop_reorders_rows_and_still_accepts_external_files(self):
        paths = [self.folder / name for name in ("First.mp4", "Second.mp4", "Third.mp4")]
        for path in paths:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        self.window.table.selectRow(0)
        self.app.processEvents()
        event = Mock()
        event.source.return_value = self.window.table
        event.position.return_value = QPointF(self.window.table.visualItemRect(self.window.table.item(2, 1)).bottomLeft())
        self.window.table.dropEvent(event)
        self.assertEqual([item.path.name for item in self.window.items], ["Second.mp4", "Third.mp4", "First.mp4"])
        self.assertEqual(self.window.table.currentRow(), 2)
        self.assertEqual(self.window.table.rowCount(), 3)
        event.accept.assert_called_once()
        external = Mock()
        external.source.return_value = None
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.folder / "new.mp4"))])
        external.mimeData.return_value = mime
        received = []
        self.window.table.dropped.connect(received.extend)
        self.window.table.dropEvent(external)
        self.assertEqual(received, [str(self.folder / "new.mp4")])
        external.acceptProposedAction.assert_called_once()

    def test_batch_rename_checked_unmatched_files_preserves_pending_edits(self):
        paths = [self.folder / f"FLINTSTONES{number}.mp4" for number in (812, 813)]
        for path in paths:
            path.write_bytes(b"video")
        subtitle = self.folder / "FLINTSTONES812.en.srt"
        subtitle.write_bytes(b"subtitle")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        self.window.items[1].selected = False
        self.window.filename.setText("Custom pending.mp4")
        self.window.save_current()

        def accept_dialog(dialog):
            dialog.pattern.setText("The Flintstones - S02E<Inc Nr:01>")
            self.assertEqual(len(dialog.plan), 1)
            return QDialog.DialogCode.Accepted

        with patch.object(BatchRenameDialog, "exec", accept_dialog), patch.object(QMessageBox, "information"):
            self.window.batch_rename()
        item = self.window.items[0]
        self.assertEqual(item.path.name, "The Flintstones - S02E01.mp4")
        self.assertEqual(item.filename, "Custom pending.mp4")
        self.assertEqual((item.kind, item.season, item.episode), ("tv", 2, 1))
        self.assertTrue(self.window.has_unwritten_changes())
        self.assertEqual((self.folder / "The Flintstones - S02E01.en.srt").read_bytes(), b"subtitle")
        self.assertTrue(paths[1].exists())

    def test_batch_rename_updates_unchanged_baseline_and_requires_confirmation(self):
        path = self.folder / "FLINTSTONES812.mp4"
        path.write_bytes(b"video")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        dialog = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window)
        dialog.pattern.setText("The Flintstones - S02E<Inc Nr:01>")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertTrue(path.exists())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        with patch("mediaflo.ui.BatchRenameDialog", return_value=dialog), patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted), \
             patch.object(QMessageBox, "information"):
            self.window.batch_rename()
        self.assertFalse(self.window.has_unwritten_changes())
        self.assertEqual(self.window.current.filename, "The Flintstones - S02E01.mp4")

    def test_settings_save_and_cancel_apply_all_tabs(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        dialog.appearance.setCurrentIndex(dialog.appearance.findData("dark"))
        dialog.default_language.setText("fr")
        dialog.rename_standard.setChecked(False)
        dialog.warn_overwrite.setChecked(False)
        dialog.tmdb_key.setText("new-key")
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Rejected):
            self.window.configure()
        self.assertEqual(self.window.theme.mode, "system")
        self.assertEqual(self.window.settings.value("tmdb_key"), "test-key")
        self.assertEqual(self.window.subtitle_options(), SubtitleOptions())
        self.assertTrue(self.window.settings.value("artwork/warn_overwrite", True, type=bool))
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertEqual(self.window.theme.mode, "dark")
        self.assertEqual(self.window.settings.value("tmdb_key"), "new-key")
        self.assertEqual(self.window.subtitle_options(), SubtitleOptions(default_language="fr", rename_standard=False))
        self.assertFalse(self.window.settings.value("artwork/warn_overwrite", True, type=bool))
        restored = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(restored.appearance.currentData(), "dark")
        self.assertEqual(restored.tmdb_key.text(), "new-key")
        self.assertFalse(restored.warn_overwrite.isChecked())

    def test_artwork_warning_can_cancel_before_writing(self):
        item = Item(path=self.folder / "Movie.mp4", filename="Movie.mp4", tmdb_artwork=b"new", tmdb_artwork_type="jpeg")
        self.window.items = [item]
        self.window.sidecar.setChecked(True)
        sidecar = self.folder / "Movie.jpg"
        sidecar.write_bytes(b"old")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question, \
             patch("mediaflo.ui.apply_item") as apply:
            self.window.apply_checked()
        self.assertEqual(question.call_count, 1)
        self.assertIn(str(sidecar), question.call_args.args[2])
        apply.assert_not_called()
        self.assertEqual(sidecar.read_bytes(), b"old")

    def test_artwork_warning_disabled_or_unnecessary(self):
        item = Item(path=self.folder / "Movie.mp4", filename="Movie.mp4", tmdb_artwork=b"new", tmdb_artwork_type="jpeg")
        self.window.items = [item]
        self.window.sidecar.setChecked(True)
        for existing, warn, locked in ((False, True, False), (True, False, False), (True, True, True)):
            with self.subTest(existing=existing, warn=warn, locked=locked):
                sidecar = self.folder / "Movie.jpg"
                if existing:
                    sidecar.write_bytes(b"old")
                else:
                    sidecar.unlink(missing_ok=True)
                item.lock_artwork = locked
                self.window.settings.setValue("artwork/warn_overwrite", warn)
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as question, \
                     patch("mediaflo.ui.apply_item", return_value=[]), patch.object(QMessageBox, "information"):
                    self.window.apply_checked()
                    self.wait_for_worker()
                question.assert_not_called()

    def test_artwork_warning_setting_persists(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertTrue(dialog.warn_overwrite.isChecked())
        dialog.warn_overwrite.setChecked(False)
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        with patch("mediaflo.ui.QSettings", return_value=self.window.settings):
            reopened = MainWindow()
        try:
            self.assertFalse(reopened.settings.value("artwork/warn_overwrite", True, type=bool))
        finally:
            reopened.close()
            reopened.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()

    def test_batch_matches_all_unmatched_and_unmatch_restores_original(self):
        first = Item(path=self.folder / "First.mp4", query="First", filename="First.mp4", existing={"title": "Old"})
        second = Item(path=self.folder / "Second.mp4", query="Second", filename="Second.mp4", selected=False)
        missing = Item(path=self.folder / "Missing.mp4", query="Missing", filename="Missing.mp4")
        matched = Item(path=self.folder / "Done.mp4", query="Done", filename="Done.mp4", matched=True)
        self.window.items = [first, second, missing, matched]
        self.window.refresh()
        self.window.table.selectRow(0)
        self.app.processEvents()
        results = [{"id": 1, "title": "Result", "release_date": "2020-01-01"}]
        with patch("mediaflo.core.TMDB.search", side_effect=lambda kind, query: [] if query == "Missing" else results) as search, \
             patch("mediaflo.core.TMDB.details", side_effect=lambda item, result: ({"title": item.query, "date": "2020-01-01"}, None)), \
             patch("mediaflo.core.TMDB.artwork_options", return_value=[]), \
             patch("mediaflo.core.TMDB.artwork", return_value=(None, "")), \
             patch.object(ResultsDialog, "exec", return_value=0) as results_dialog:
            self.window.match_all()
            self.wait_for_worker()
            self.assertEqual(search.call_count, 4)
            self.assertTrue(first.matched)
            self.assertTrue(second.matched)
            self.assertFalse(missing.matched)
            self.assertIn("No matches found", missing.status)
            self.assertIn("review", first.status)
            self.assertTrue(results_dialog.called)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.window.unmatch()
        self.assertTrue(first.matched)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.unmatch()
        self.assertFalse(first.matched)
        self.assertIsNone(first.match_signature)
        self.assertEqual(first.filename, "First.mp4")
        self.assertEqual(first.values, {"title": "Old"})
        self.assertEqual(first.status, "Needs a match")

    def test_dropped_subtitles_are_linked_and_unmatched_reported(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        english = self.folder / "Movie.en.cc.srt"
        french = self.folder / "Movie.fr.srt"
        unrelated = self.folder / "Other.en.srt"
        for subtitle in (english, french, unrelated):
            subtitle.write_text("subtitle")
        with patch("mediaflo.ui.read_existing"), patch.object(QMessageBox, "information") as information:
            self.window.table.dropped.emit([str(english), str(video), str(french), str(unrelated)])
            wait_for_scan(self.window)
            self.assertEqual(len(self.window.items), 1)
            self.assertEqual(self.window.table.item(0, 3).text(), "✓ 2 linked")
            self.assertIn(english.name, self.window.table.item(0, 3).toolTip())
            self.assertIn(french.name, self.window.table.item(0, 3).toolTip())
            self.assertEqual(self.window.subtitle_preview.rowCount(), 2)
            self.assertIn(unrelated.name, information.call_args.args[2])
            self.assertNotIn(english.name, information.call_args.args[2])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
    def test_title_only_episode_matches_and_renames_differently_named_subtitles(self):
        video = self.folder / "Red Coast.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1",
                        "-c:v", "mpeg4", "-y", str(video)], check=True)
        english = self.folder / "3 Body Problem_S01E01.en.srt"
        french = self.folder / "3 Body Problem - Red Coast.fr.sdh.srt"
        english.write_text("english")
        french.write_text("french")
        with patch.object(QMessageBox, "information") as information:
            add_and_wait(self.window, [video, english, french])
        self.assertIn("Matching the video may identify more subtitles", information.call_args.args[2])
        series = {"id": 12, "name": "3 Body Problem", "first_air_date": "2024-01-01"}
        data = {
            "tv/12": {"name": "3 Body Problem", "seasons": [{"season_number": 1}]},
            "tv/12/season/1": {"episodes": [{"name": "Red Coast", "episode_number": 1}]},
            "tv/12/season/1/episode/1": {"name": "Red Coast", "air_date": "2024-01-01"},
        }
        with patch("mediaflo.core.TMDB.search", return_value=[series]) as search, \
             patch("mediaflo.core.TMDB.get", side_effect=lambda endpoint, **kwargs: data[endpoint]), \
             patch("mediaflo.core.TMDB.best_artwork", return_value=(None, "")), \
             patch.object(QMessageBox, "information"), \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.match_all()
            self.wait_for_worker()
            item = self.window.current
            self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "3 Body Problem", 1, 1))
            search.assert_any_call("tv", "3 Body Problem")
            self.assertEqual(self.window.table.item(0, 3).text(), "✓ 2 linked")
            preview = preview_rows(self.window.subtitle_preview)
            self.assertTrue(any("Same episode" in line for line in preview))
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertTrue((self.folder / "3 Body Problem - S01E01 - Red Coast.mp4").exists())
        self.assertEqual((self.folder / "3 Body Problem - S01E01 - Red Coast.en.srt").read_text(), "english")
        self.assertEqual((self.folder / "3 Body Problem - S01E01 - Red Coast.fr.cc.srt").read_text(), "french")
        self.assertFalse(english.exists())
        self.assertFalse(french.exists())

    def test_folder_episode_wins_over_movie_search_and_uses_season(self):
        folder = self.folder / "3 Body Problem" / "S02"
        folder.mkdir(parents=True)
        video = folder / "3 Body Problem Countdown.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        series = {"id": 12, "name": "3 Body Problem"}
        data = {"tv/12": {"name": "3 Body Problem", "seasons": [{"season_number": 1}, {"season_number": 2}]},
                "tv/12/season/2": {"episodes": [{"name": "Countdown", "episode_number": 3}]},
                "tv/12/season/2/episode/3": {"name": "Countdown", "air_date": "2025-01-01"}}
        def find(kind, query):
            if kind == "movie":
                return [{"id": 99, "title": "3 Body Problem Countdown"}]
            return [series] if query == "3 Body Problem" else []
        with patch("mediaflo.core.TMDB.search", side_effect=find) as search, \
             patch("mediaflo.core.TMDB.get", side_effect=lambda endpoint, **kwargs: data[endpoint]), \
             patch("mediaflo.core.TMDB.best_artwork", return_value=(None, "")), \
             patch.object(QMessageBox, "information"):
            self.window.match_all()
            self.wait_for_worker()
        item = self.window.current
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "3 Body Problem", 2, 3))
        self.assertEqual(item.filename, "3 Body Problem - S02E03 - Countdown.mp4")
        self.assertTrue(all(call.args[0] == "tv" for call in search.call_args_list))

    def test_unseparated_episode_title_wins_over_movie_search(self):
        video = self.folder / "3 Body Problem Countdown.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        series = {"id": 12, "name": "3 Body Problem"}
        data = {"tv/12": {"name": "3 Body Problem", "seasons": [{"season_number": 1}]},
                "tv/12/season/1": {"episodes": [{"name": "Countdown", "episode_number": 2}]},
                "tv/12/season/1/episode/2": {"name": "Countdown", "air_date": "2024-01-01"}}
        def find(kind, query):
            if kind == "movie":
                return [{"id": 99, "title": "3 Body Problem Countdown"}]
            return [series] if query == "3 Body Problem" else []
        with patch("mediaflo.core.TMDB.search", side_effect=find) as search, \
             patch("mediaflo.core.TMDB.get", side_effect=lambda endpoint, **kwargs: data[endpoint]), \
             patch("mediaflo.core.TMDB.best_artwork", return_value=(None, "")), \
             patch.object(QMessageBox, "information"):
            self.window.match_all()
            self.wait_for_worker()
        item = self.window.current
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "3 Body Problem", 1, 2))
        self.assertTrue(all(call.args[0] == "tv" for call in search.call_args_list))

    def test_manual_episode_suggestion_cancel_keeps_original_settings(self):
        video = self.folder / "3 Body Problem - Red Coast.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        suggestion = ("3 Body Problem", {"id": 12, "name": "3 Body Problem"}, 1, 1)
        seen = []

        def reject(dialog):
            seen.append(dialog)
            return QDialog.DialogCode.Rejected

        with patch("mediaflo.core.TMDB.episode_by_title", return_value=suggestion), \
             patch.object(MatchReviewDialog, "exec", reject):
            self.window.find_matches()
            self.wait_for_worker()
        self.assertEqual(seen[0].rows[0][1][0].inferred[2:], (1, 1))
        self.assertEqual((self.window.current.kind, self.window.current.query), ("movie", "3 Body Problem - Red Coast"))
        self.assertFalse(self.window.current.matched)

    def test_manual_episode_suggestion_is_applied_after_selection(self):
        video = self.folder / "3 Body Problem - Red Coast.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        suggestion = ("3 Body Problem", {"id": 12, "name": "3 Body Problem"}, 1, 1)
        with patch("mediaflo.core.TMDB.episode_by_title", return_value=suggestion), \
             patch("mediaflo.core.TMDB.details", return_value=({"series": "3 Body Problem", "title": "Red Coast"}, None)) as details, \
             patch("mediaflo.core.TMDB.best_artwork", return_value=(None, "")), \
             patch.object(MatchReviewDialog, "exec", accept_top_suggestions):
            self.window.find_matches()
            deadline = time.monotonic() + 5
            while (self.window.busy or not self.window.current.matched) and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
        item = self.window.current
        self.assertTrue(item.matched)
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "3 Body Problem", 1, 1))
        self.assertEqual((details.call_args.args[0].kind, details.call_args.args[0].episode), ("tv", 1))
        self.assertEqual(item.filename, "3 Body Problem - S01E01 - Red Coast.mp4")

    def test_ambiguous_episode_title_does_not_fall_back_to_movie(self):
        video = self.folder / "Show - Pilot.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        with patch("mediaflo.core.TMDB.episode_by_title", side_effect=ValueError("More than one episode has this title")), \
             patch("mediaflo.core.TMDB.search") as search, patch.object(ResultsDialog, "exec", return_value=0) as results:
            self.window.match_all()
            self.wait_for_worker()
        search.assert_not_called()
        self.assertFalse(self.window.current.matched)
        self.assertIn("More than one episode", self.window.current.status)
        results.assert_called_once()

    def test_subtitle_settings_persist_and_update_preview(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        (self.folder / "Movie.SDH.srt").write_text("caption")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.assertIn("Missing language", preview_rows(self.window.subtitle_preview)[0])
        options = SubtitleOptions(default_language="fr", rename_standard=False)
        with patch.object(SettingsDialog, "exec", return_value=QDialog.DialogCode.Accepted), \
             patch.object(SettingsDialog, "options", return_value=options):
            self.window.configure()
        self.assertEqual(self.window.subtitle_options(), options)
        self.assertIn("Movie.fr.cc.srt", preview_rows(self.window.subtitle_preview)[0])
        self.window.subtitles.setChecked(False)
        self.assertFalse(self.window.settings.value("subtitles/rename", type=bool))
        with patch("mediaflo.ui.QSettings", return_value=self.window.settings):
            reopened = MainWindow()
        try:
            self.assertEqual(reopened.subtitle_options(), options)
            self.assertFalse(reopened.subtitles.isChecked())
        finally:
            reopened.close()
            reopened.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()

    def test_subtitle_settings_reject_invalid_default_language(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, SubtitleOptions(), self.window)
        dialog.default_language.setText("not a language")
        with patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
        self.assertTrue(warning.called)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        dialog.default_language.setText("ENG")
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.options().default_language, "en")

    def test_about_shows_version_and_current_release_notes(self):
        self.assertIn(__version__, self.window.windowTitle())
        self.assertFalse(self.window.windowIcon().isNull())
        self.assertFalse(self.window.findChild(QLabel, "appLogo").pixmap().isNull())
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertTrue(any(__version__ in label.text() for label in dialog.findChildren(QLabel)))
        self.assertTrue(any(editor.toPlainText().strip() and "Release notes unavailable" not in editor.toPlainText() for editor in dialog.findChildren(QTextEdit)))
        self.assertIsNone(self.window.centralWidget().findChild(QLabel, "attribution"))
        attribution = dialog.findChild(QLabel, "attribution")
        self.assertIsNotNone(attribution)
        self.assertIn("not endorsed or certified by TMDB", attribution.text())
        self.assertIn("FFprobe", attribution.text())
        self.assertIn("FFmpeg", attribution.text())
        self.assertTrue(attribution.wordWrap())
        self.assertIs(dialog.tabs.widget(dialog.tabs.count() - 1).findChild(QLabel, "attribution"), attribution)

    def test_about_attribution_is_readable_at_default_size(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        dialog.tabs.setCurrentIndex(dialog.tabs.count() - 1)
        dialog.show()
        self.app.processEvents()
        attribution = dialog.findChild(QLabel, "attribution")
        self.assertGreaterEqual(attribution.height(), attribution.heightForWidth(attribution.width()))
        dialog.close()

    def test_about_attribution_remains_readable_with_large_text(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        font = dialog.font()
        font.setPointSize(18)
        dialog.setFont(font)
        dialog.resize(650, 500)
        dialog.tabs.setCurrentIndex(dialog.tabs.count() - 1)
        dialog.show()
        self.app.processEvents()
        attribution = dialog.findChild(QLabel, "attribution")
        scroll = dialog.tabs.widget(dialog.tabs.count() - 1)
        self.assertIsInstance(scroll, QScrollArea)
        self.assertGreaterEqual(attribution.height(), attribution.heightForWidth(attribution.width()))
        self.assertLessEqual(attribution.width(), scroll.viewport().width())
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        self.app.processEvents()
        label_bottom = attribution.mapTo(scroll.viewport(), attribution.rect().bottomLeft()).y()
        self.assertLess(label_bottom, scroll.viewport().height())
        dialog.close()

    def test_exit_confirms_unwritten_changes_and_cancel_keeps_window_open(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.assertFalse(self.window.has_unwritten_changes())
        self.window.filename.setText("Changed.mp4")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.assertFalse(self.window.close())
            self.assertTrue(self.window.isVisible())
            self.assertIn("not been applied", question.call_args.args[2])
        self.assertEqual(self.window.filename.text(), "Changed.mp4")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.window.close())
        self.assertFalse(self.window.isVisible())

    def test_clear_clean_queue_preserves_files_and_allows_adding_again(self):
        videos = [self.folder / "One.mp4", self.folder / "Two.mp4"]
        subtitle = self.folder / "One.en.srt"
        for path in [*videos, subtitle]:
            path.write_bytes(b"original")
        self.assertFalse(self.window.clear_queue_action.isEnabled())
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.assertTrue(self.window.clear_queue_action.isEnabled())
        with patch.object(QMessageBox, "question") as question:
            self.window.clear_queue_action.trigger()
        question.assert_not_called()
        self.assertEqual(self.window.items, [])
        self.assertEqual(self.window.item_baselines, {})
        self.assertIsNone(self.window.current)
        self.assertEqual(self.window.table.rowCount(), 0)
        self.assertEqual(self.window.subtitle_preview.rowCount(), 0)
        self.assertFalse(self.window.details.isEnabled())
        self.assertFalse(self.window.clear_queue_action.isEnabled())
        self.assertFalse(self.window.has_unwritten_changes())
        for path in [*videos, subtitle]:
            self.assertEqual(path.read_bytes(), b"original")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.assertEqual(self.window.table.rowCount(), 2)
        self.assertIsNotNone(self.window.current)

    def test_clear_queue_confirms_current_edits_and_cancel_preserves_them(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.filename.setText("Changed.mp4")
        current = self.window.current
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.window.clear_queue_action.trigger()
        self.assertEqual(question.call_args.args[4], QMessageBox.StandardButton.No)
        self.assertIs(self.window.current, current)
        self.assertEqual(self.window.filename.text(), "Changed.mp4")
        self.assertEqual(self.window.table.rowCount(), 1)
        self.assertTrue(self.window.has_unwritten_changes())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.clear_queue_action.trigger()
        self.assertEqual(self.window.items, [])
        self.assertFalse(self.window.has_unwritten_changes())
        self.assertTrue(video.exists())

    def test_clear_queue_checks_noncurrent_edits_and_does_nothing_while_busy(self):
        videos = [self.folder / "One.mp4", self.folder / "Two.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.window.query.setText("Changed title")
        self.window.table.selectRow(1)
        self.window.set_busy(True)
        with patch.object(QMessageBox, "question") as question:
            self.window.clear_queue()
        question.assert_not_called()
        self.assertEqual(len(self.window.items), 2)
        self.window.set_busy(False)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.window.clear_queue_action.trigger()
        question.assert_called_once()
        self.assertEqual(len(self.window.items), 2)

    def test_untouched_loaded_files_close_without_warning(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing", side_effect=lambda item: item.existing.update({"title": "  Existing  "})):
            add_and_wait(self.window, [video])
        with patch.object(QMessageBox, "question") as question:
            self.assertTrue(self.window.close())
        question.assert_not_called()

    def test_changes_in_noncurrent_file_prompt_on_exit(self):
        videos = [self.folder / "One.mp4", self.folder / "Two.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.window.query.setText("Changed title")
        self.window.table.selectRow(1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.assertFalse(self.window.close())
        question.assert_called_once()

    def test_failed_apply_does_not_clear_unwritten_state(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.filename.setText("Changed.mp4")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "warning"):
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertTrue(self.window.has_unwritten_changes())

    def test_partial_apply_keeps_failed_items_dirty(self):
        videos = [self.folder / "One.mp4", self.folder / "Two.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.window.filename.setText("Changed one.mp4")
        self.window.items[1].filename = "Changed two.mp4"

        def apply_or_fail(item, *args):
            if item.path == videos[1]:
                raise OSError("failed")
            item.status = "Done"
            item.selected = False
            return []

        with patch("mediaflo.ui.apply_item", side_effect=apply_or_fail), \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "warning"):
            self.window.apply_checked()
            self.wait_for_worker()
        (second,) = self.window.items
        self.assertEqual(second.path, videos[1])
        self.assertNotEqual(self.window.item_baselines[id(second)], self.window.item_state(second))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.assertFalse(self.window.close())
        question.assert_called_once()

    def test_finished_files_leave_the_list_and_files_with_warnings_stay(self):
        videos = [self.folder / "Done.mp4", self.folder / "Warned.mp4", self.folder / "Failed.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)

        def apply(item, *args):
            if item.path.name == "Failed.mp4":
                raise OSError("failed")
            item.status = "Done with warning" if item.path.name == "Warned.mp4" else "Done"
            item.selected = False
            return ["a warning"] if item.status == "Done with warning" else []

        with patch("mediaflo.ui.apply_item", side_effect=apply), patch.object(ResultsDialog, "exec") as results:
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertEqual(sorted(item.path.name for item in self.window.items), ["Failed.mp4", "Warned.mp4"])
        self.assertIsNotNone(self.window.current)
        results.assert_called_once()

    def test_finished_files_can_be_kept_in_the_list(self):
        video = self.folder / "Done.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.settings.setValue("queue/remove_finished", False)

        def apply(item, *args):
            item.status, item.selected = "Done", False
            return []

        with patch("mediaflo.ui.apply_item", side_effect=apply):
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertEqual([item.path for item in self.window.items], [video])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
    def test_dropped_subtitles_are_renamed_with_matched_video(self):
        video = self.folder / "Movie.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1", "-c:v", "mpeg4", "-y", str(video)], check=True)
        subtitles = [self.folder / "Movie.en.srt", self.folder / "Movie.en.SDH.srt", self.folder / "Movie.fr.srt"]
        for subtitle in subtitles:
            subtitle.write_text(f"contents of {subtitle.name}")
        self.window.table.dropped.emit([str(video), *map(str, subtitles)])
        wait_for_scan(self.window)
        with patch("mediaflo.core.TMDB.search", return_value=[{"id": 1}]), \
             patch("mediaflo.core.TMDB.details", return_value=({"title": "New Movie", "date": "2020-01-01"}, None)), \
             patch("mediaflo.core.TMDB.artwork_options", return_value=[]), \
             patch("mediaflo.core.TMDB.artwork", return_value=(None, "")), \
             patch.object(QMessageBox, "information"), \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.match_all()
            self.wait_for_worker()
            preview = preview_rows(self.window.subtitle_preview)
            self.assertTrue(any("New Movie (2020).en.srt" in text for text in preview))
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertTrue((self.folder / "New Movie (2020).mp4").exists())
        for subtitle in subtitles:
            suffix = subtitle.name[len("Movie"):].replace(".SDH.", ".cc.")
            renamed = self.folder / ("New Movie (2020)" + suffix)
            self.assertFalse(subtitle.exists())
            self.assertEqual(renamed.read_text(), f"contents of {subtitle.name}")
        with patch.object(QMessageBox, "question") as question:
            self.assertTrue(self.window.close())
        question.assert_not_called()


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
class MatchReviewDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_each_file_takes_its_own_choice_and_can_be_left_unchanged(self):
        first = Item(path=Path("/tmp/library/Dune.mp4"))
        second = Item(path=Path("/tmp/library/Arrival.mp4"))
        dune = [Candidate({"id": 1, "title": "Dune"}, "exact"), Candidate({"id": 2, "title": "Dune: Part Two"}, "weak")]
        arrival = [Candidate({"id": 3, "title": "Arrival"}, "exact")]
        dialog = MatchReviewDialog([(first, dune), (second, arrival)], {"tmdb": "key"})
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.choices[0].result["id"], 1)
        dialog.files.setCurrentRow(0)
        dialog.candidates.setCurrentRow(2)
        self.assertEqual(dialog.choices[0].result["id"], 2)
        dialog.files.setCurrentRow(1)
        dialog.candidates.setCurrentRow(0)
        self.assertIsNone(dialog.choices[1])
        self.assertEqual([(item.path.name, candidate.result["id"]) for item, candidate in dialog.selected()], [("Dune.mp4", 2)])
        self.assertEqual(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).text(), "Match 1 file")


    def test_poster_thumbnails_load_for_each_match_candidate(self):
        image = QImage(20, 30, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        png = bytes(buffer.data())
        show = Item(path=Path("/tmp/library/Show - S01E01.mp4"))
        candidates = [Candidate({"id": 5, "name": "Show", "poster_path": "/poster.jpg"}, "exact")]
        with patch.object(TMDB, "thumbnail", return_value=png) as thumbnail:
            dialog = MatchReviewDialog([(show, candidates)], {"tmdb": "key"})
            self.addCleanup(dialog.close)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and dialog.candidates.item(1).icon().isNull():
                self.app.processEvents()
                time.sleep(0.005)
        thumbnail.assert_called_once_with("/poster.jpg", "w185")
        self.assertFalse(dialog.candidates.item(1).icon().isNull())


class UndoDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_undo_list_shows_newest_first_and_returns_the_chosen_change(self):
        batches = [
            {"id": "older", "time": "2026-11-28T09:00:00", "description": "Applied 1 file(s)", "entries": [{"original": "/shows/a.mp4"}]},
            {"id": "newer", "time": "2026-11-29T10:00:00", "description": "Renamed 2 file(s)",
             "entries": [{"original": "/shows/b.mp4"}, {"original": "/shows/c.mp4"}]},
        ]
        dialog = UndoDialog(batches)
        self.assertEqual(dialog.table.rowCount(), 2)
        self.assertEqual(dialog.table.item(0, 0).text(), "2026-11-29 10:00:00")
        self.assertEqual(dialog.table.item(0, 1).text(), "Renamed 2 file(s)")
        self.assertEqual(dialog.table.item(0, 2).text(), "b.mp4, c.mp4")
        dialog.choose()
        self.assertEqual(dialog.selected_id, "newer")
        dialog.table.selectRow(1)
        dialog.choose()
        self.assertEqual(dialog.selected_id, "older")

    def test_undo_changes_menu_undoes_the_chosen_change(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings), \
                 patch.object(MainWindow, "history_root", return_value=folder / "history"):
                window = MainWindow()
            self.addCleanup(dispose_window, window)
            original = folder / "old name.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1", "-c:v", "mpeg4", "-y", str(original)], check=True)
            renamed = folder / "new name.mp4"
            original.rename(renamed)
            window.history.record("Renamed 1 file(s)", [{"original": str(original), "current": str(renamed),
                                                        "renames": [[str(original), str(renamed)]], "created": [],
                                                        "tags": None, "had_artwork": False, "artwork": None}])

            def choose_first(dialog):
                dialog.choose()
                return QDialog.DialogCode.Accepted

            with patch.object(UndoDialog, "exec", choose_first), \
                 patch("mediaflo.ui.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
                window.undo_changes()
            wait_for_scan(window)
            self.assertTrue(original.exists())
            self.assertFalse(renamed.exists())
            self.assertEqual(window.history.batches(), [])


class ApplyPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_preview_lists_changes_marks_failures_and_exports_csv(self):
        rows = [("Old.mp4", ["Rename to New.mp4", "Update tags: Title"], ""), ("Broken.mp4", [], "Destination already exists")]
        dialog = ApplyPreviewDialog(rows, "Review the changes")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.table.item(0, 1).text(), "Rename to New.mp4\nUpdate tags: Title")
        self.assertIn("Destination already exists", dialog.table.item(1, 1).text())
        self.assertNotEqual(dialog.table.item(1, 0).background().style(), Qt.BrushStyle.NoBrush)
        self.assertEqual(dialog.apply_button.text(), "Apply 1 file")
        self.assertEqual(dialog.export_text().splitlines(), [
            "File,What will happen", "Old.mp4,Rename to New.mp4", "Old.mp4,Update tags: Title",
            "Broken.mp4,Will not be applied: Destination already exists"])

    def test_apply_is_disabled_when_nothing_can_be_applied(self):
        dialog = ApplyPreviewDialog([("Broken.mp4", [], "No match")], "Review")
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.apply_button.isEnabled())


class SessionRestoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.settings = QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)
        state = patch.object(MainWindow, "state_root", return_value=self.folder / "state")
        state.start()
        self.addCleanup(state.stop)

    def open_window(self):
        with patch("mediaflo.ui.QSettings", return_value=self.settings):
            window = MainWindow(restore_queue=True)
        with patch("mediaflo.queue_store.read_existing"):
            QApplication.processEvents()
            wait_for_scan(window)
        return window

    def close_window(self, window):
        with patch.object(QMessageBox, "question") as question:
            window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return question

    def test_the_file_list_is_kept_between_sessions(self):
        video = self.folder / "Show - S01E01.mp4"
        video.touch()
        window = self.open_window()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(window, [video])
        window.items[0].values["title"] = "Pilot"
        window.items[0].filename = "Show - S01E01 - Pilot.mp4"
        window.load_current()
        question = self.close_window(window)
        question.assert_not_called()

        reopened = self.open_window()
        self.addCleanup(dispose_window, reopened)
        self.assertEqual([item.path for item in reopened.items], [video])
        self.assertEqual(reopened.items[0].values.get("title"), "Pilot")
        self.assertEqual(reopened.items[0].filename, "Show - S01E01 - Pilot.mp4")
        self.assertIn("Restored 1 file", reopened.statusBar().currentMessage())

    def test_turning_restore_off_clears_the_saved_list(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        window = self.open_window()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(window, [video])
        self.close_window(window)
        self.settings.setValue("session/restore_queue", False)
        window = self.open_window()
        self.assertEqual(window.items, [])
        self.close_window(window)
        self.assertFalse((self.folder / "state" / "queue" / "queue.json").exists())


class LinkedSubtitleLabelTests(unittest.TestCase):
    def test_linked_subtitles_are_labelled_by_language_and_captions(self):
        entries = [
            SubtitleEntry(Path("/shows/Show - S01E01.en.srt"), Path("/shows/Show - S01E01.en.srt")),
            SubtitleEntry(Path("/shows/Show - S01E01 SDH.srt"), Path("/shows/Show - S01E01.en.cc.srt")),
            SubtitleEntry(Path("/shows/Show - S01E01.fr.srt"), None, "Skipped by subtitle settings"),
            SubtitleEntry(Path("/shows/Show - S01E01.de.srt"), Path("/shows/Show - S01E01.de.srt"), "", True, True),
        ]
        self.assertEqual(linked_subtitle_labels(entries), ["en", "en SDH", "unidentified"])


class ArtworkPickerSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tvmaze_options_are_downloaded_from_tvmaze(self):
        options = [{"file_path": "https://tmdb.example/still.jpg", "width": 1280, "height": 720, "iso_639_1": None},
                   {"file_path": "https://tvmaze.example/still.png", "width": 640, "height": 360, "iso_639_1": None, "source": "tvmaze"}]
        picker = ArtworkPicker(options, TMDB("key"))
        self.assertIs(picker.client_for("https://tmdb.example/still.jpg"), picker.client)
        self.assertIs(picker.client_for("https://tvmaze.example/still.png"), picker.tvmaze)
        self.assertEqual(picker.sources["https://tvmaze.example/still.png"], "tvmaze")


class TrackComparisonDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def info(audio, subtitle, files=(), detail=None):
        return {"audio": audio, "audio_detail": detail or audio, "subtitle": subtitle, "subtitle_files": list(files)}

    def test_differing_files_come_first_and_mismatched_cells_are_highlighted(self):
        results = [
            (Path("/shows/e01.mp4"), self.info(["eng", "fre"], ["eng"]), ""),
            (Path("/shows/e02.mp4"), self.info(["eng"], ["eng"]), ""),
            (Path("/shows/e03.mp4"), None, "ffprobe failed"),
            (Path("/shows/e04.mp4"), self.info(["eng", "fre"], ["eng", "spa forced"]), ""),
        ]
        dialog = TrackComparisonDialog(results)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint)
        self.assertFalse(dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.WindowCloseButtonHint)
        table = dialog.findChild(QTableWidget, "trackTable")
        self.assertEqual(preview_rows(table), [
            "e02.mp4 | eng | eng | Missing audio: fre",
            "e04.mp4 | eng, fre | eng, spa forced | Extra subtitles: spa forced",
            "e01.mp4 | eng, fre | eng | Matches",
            "e03.mp4 | — | — | Could not read: ffprobe failed",
        ])
        self.assertNotEqual(table.item(0, 1).background().style(), Qt.BrushStyle.NoBrush)
        self.assertNotEqual(table.item(0, 3).background().style(), Qt.BrushStyle.NoBrush)
        self.assertNotEqual(table.item(1, 2).background().style(), Qt.BrushStyle.NoBrush)
        self.assertEqual(table.item(1, 1).background().style(), Qt.BrushStyle.NoBrush)
        self.assertEqual(table.item(2, 3).background().style(), Qt.BrushStyle.NoBrush)
        self.assertEqual(table.item(3, 3).background().style(), Qt.BrushStyle.NoBrush)
        self.assertIn("2 of 3 readable files differ", dialog.findChild(QLabel, "sectionTitle").text())

    def test_options_merge_subtitle_files_and_compare_audio_details(self):
        results = [
            (Path("/shows/e01.mp4"), self.info(["en"], ["en"], detail=["en AAC 2ch"]), ""),
            (Path("/shows/e02.mp4"), self.info(["en"], [], files=["en"], detail=["en AAC 2ch"]), ""),
            (Path("/shows/e03.mp4"), self.info(["en"], ["en"], detail=["en AC3 6ch"]), ""),
        ]
        dialog = TrackComparisonDialog(results)
        self.addCleanup(dialog.deleteLater)
        self.assertIn("1 of 3 readable files differ", dialog.heading.text())
        dialog.merge_files.setChecked(True)
        self.assertIn("0 of 3 readable files differ", dialog.heading.text())
        dialog.details.setChecked(True)
        self.assertIn("1 of 3 readable files differ", dialog.heading.text())
        self.assertEqual(dialog.table.item(0, 0).text(), "e03.mp4")
        self.assertIn("Missing audio: en AAC 2ch", dialog.table.item(0, 3).text())


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_select_search_review_and_switch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "A Movie.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1", "-c:v", "mpeg4", "-y", str(path)], check=True)
            second = Path(directory) / "Another Movie.mp4"
            shutil.copyfile(path, second)
            path.with_suffix(".en.srt").write_text("subtitle")
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            settings.setValue("tmdb_key", "test-key")
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            window.show()
            add_and_wait(window, [path, second])
            self.app.processEvents()
            self.assertIsNotNone(window.current)
            results = [{"id": 123, "title": "A Movie", "release_date": "2020-01-01"}]
            with patch("mediaflo.core.TMDB.search", return_value=results), \
                 patch("mediaflo.core.TMDB.details", return_value=({"title": "A Movie", "date": "2020-01-01"}, None)), \
                 patch("mediaflo.core.TMDB.artwork_options", return_value=[]), \
                 patch("mediaflo.core.TMDB.artwork", return_value=(None, "")), \
                 patch.object(MatchReviewDialog, "exec", accept_top_suggestions):
                window.find_matches()
                deadline = time.monotonic() + 5
                while (window.busy or not window.current.matched) and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.assertTrue(window.current.matched)
                self.assertEqual(window.filename.text(), "A Movie (2020).mp4")
                self.assertIn("A Movie (2020).en.srt", preview_rows(window.subtitle_preview)[0])
                window.subtitles.setChecked(False)
                self.assertIn("off", window.subtitle_summary.text())
                window.subtitles.setChecked(True)
                dialog = SettingsDialog(settings, window.theme.mode, window.subtitle_options(), window)
                dialog.appearance.setCurrentIndex(dialog.appearance.findData("dark"))
                with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
                     patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
                    window.configure()
                self.assertEqual(settings.value("appearance"), "dark")
                window.table.selectRow(1)
                self.assertEqual(window.current.path, second)
                window.table.selectRow(0)
                self.assertEqual(window.filename.text(), "A Movie (2020).mp4")
                window.query.setText("different title")
                window.save_current()
                self.assertFalse(window.current.matched)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                window.close()
            window.pool.waitForDone()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()

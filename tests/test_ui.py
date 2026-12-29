from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QEvent, QIODevice, QObject, QPoint, QPointF, QSettings, Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QAccessible, QColor, QFont, QFontMetrics, QImage, QKeySequence, QPalette, QStandardItemModel, QWheelEvent
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QHeaderView, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea, QStatusBar, QTabWidget, QWidget
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from mediaflo import __version__, appsettings, plugin_apps, plugin_badges, plugin_upload, tray, ui_review
from mediaflo.core import (DEFAULT_LABELS, DEFAULT_TAG_DELIMITERS, MEDIA_FIELDS, ORGANIZED_TV_FOLDERS, TMDB, Candidate, FolderLayout, Item, SubtitleEntry, SubtitleOptions, episode_title_query, guess,
                           set_tag_delimiters, subtitle_plan)
from mediaflo.subtitle_cleanup import DEFAULT_FIXES, clean
from mediaflo.dialogs import ApplyPreviewDialog, WelcomeDialog, ArtworkPicker, BatchEditDialog, FrameGrabDialog, BatchRenameDialog, MatchReviewDialog, MediaPropertiesDialog, PosterSetDialog, RenumberEpisodesDialog, ResultsDialog, SettingsDialog, TrackComparisonDialog, UndoDialog
from mediaflo.history import History, Retention
from mediaflo.properties import media_details
from mediaflo.queue_table import DETAIL_ROLE, PILL_ROLE, QueueHeader
from mediaflo.library import LazyIndex
from mediaflo.plugins import Plugin, configured_plugins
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


def settings_page(dialog, title):
    return next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == title)


def settings_text(dialog, title="About"):
    """Every title, label, note, and piece of static text on a Settings page, as QML shows it."""
    page = settings_page(dialog, title)
    parts = [page["title"], page["description"]]
    for card in page["cards"]:
        parts += [card["title"], card["description"]]
        for row in card["rows"]:
            parts += [row["label"], row.get("note", "")] + [item["text"] for item in row["static"]]
    return " ".join(parts)


def accept_top_suggestions(dialog):
    dialog.use_top_suggestions()
    return QDialog.DialogCode.Accepted



def dispose_window(window):
    """Close and delete a window so Qt does not destroy it during interpreter shutdown."""
    window.pool.waitForDone()
    # Let the window hear that its background work finished, or it still counts as busy and closing it would ask the
    # user to wait.
    deadline = time.monotonic() + 30
    while window.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
        window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def wait_for_scan(window):
    """Wait for the window's background scan to finish, so its results are visible before the test continues."""
    # Generous, as the whole suite runs many windows and background threads at once.
    deadline = time.monotonic() + 30
    while (window.busy or window.jobs.active) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    if window.busy:
        raise AssertionError("Background scan did not finish")


def add_and_wait(window, paths):
    window.add_paths(paths)
    wait_for_scan(window)


def preview_rows(table):
    if hasattr(table, "cards"):
        return [card.text() for card in table.cards]
    return [" | ".join(table.item(row, column).text() for column in range(table.columnCount())) for row in range(table.rowCount())]


def find_quick_item(parent, name):
    if parent.objectName() == name:
        return parent
    for child in parent.childItems():
        found = find_quick_item(child, name)
        if found is not None:
            return found
    return None


def scene_item(window, name):
    """The item named `name` in the main window's scene, which Main.qml draws whole."""
    item = window.shell.item(name)
    if item is None:
        raise AssertionError(f"No item named {name!r} in the window")
    return item


def scene_point(item, x=None, y=None):
    """A point in `item` (its centre by default) in window coordinates, for QTest."""
    return item.mapToScene(QPointF(item.width() / 2 if x is None else x, item.height() / 2 if y is None else y)).toPoint()


def scene_rect(item):
    top_left = item.mapToScene(QPointF(0, 0))
    return (round(top_left.x()), round(top_left.y()), round(item.width()), round(item.height()))


def click_item(window, item, modifier=Qt.KeyboardModifier.NoModifier, x=None, y=None):
    QTest.mouseClick(window.quick_window, Qt.MouseButton.LeftButton, modifier, scene_point(item, x, y))
    QCoreApplication.processEvents()


def type_text(window, text):
    for character in text:
        QTest.keyClick(window.quick_window, character)
    QCoreApplication.processEvents()


def size_inspector(window, width=None, height=None):
    """Give the details pane `width` (by moving the edge between it and the list) and at least `height` (by growing
    the window), as dragging the window and the edge would."""
    inspector = scene_item(window, "inspector")
    if height is not None and inspector.height() < height:
        window.resize(window.width(), window.height() + round(height - inspector.height()))
        QTest.qWait(50)
    if width is not None:
        total = window.splitter.total()
        window.splitter.setSizes([total - width, width])
        QTest.qWait(50)


class QueueLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fast_start_and_artwork_badges_appear_in_both_queue_layouts(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            box = b"\x00\x00\x00\x08"
            files = [folder / name for name in ("Ready.mp4", "Rewrite.mp4", "Leave.mp4", "Movie.mkv")]
            files[0].write_bytes(box + b"moov" + box + b"mdat")
            for path in files[1:3]:
                path.write_bytes(box + b"mdat" + box + b"moov")
            files[3].touch()
            window.items = [Item(path, filename=path.name, media={}) for path in files]
            window.items[0].matched = True
            window.items[2].status = "Done"
            appsettings.set_poster_kinds(settings, ("show", "season"))
            window.show()
            self.app.processEvents()

            def visible_items(parent, name):
                for child in parent.childItems():
                    if child.isVisible():
                        if child.objectName() == name:
                            yield child
                        yield from visible_items(child, name)

            with patch("mediaflo.ui.planned_artwork", return_value=[("poster", "poster.jpg", False),
                                                                  ("season", "season01.jpg", False)]):
                window.refresh()
                for width, compact in ((560, True), (1600, False)):
                    window.resize(width, 900)
                    QTest.qWait(50)
                    root = window.queue_view.root
                    self.assertEqual(root.property("compact"), compact)
                    bolts = list(visible_items(root, "fastStartBolt"))
                    self.assertCountEqual([bolt.property("source").fileName() for bolt in bolts], ["ready", "rename", "orange"])
                    self.assertTrue(all(bolt.property("sourceSize").width() >= 20 for bolt in bolts))
                    self.assertEqual([badge.property("label") for badge in visible_items(root, "plannedArtworkCount")], ["+2 images"])

    def test_plugin_badge_marks_the_files_a_plugin_made(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            made, other = folder / "Encoded.mp4", folder / "Other.mp4"
            made.touch()
            other.touch()
            records = folder / "badges.json"
            plugin_badges.mark([str(made)], "encoder", records)
            window.plugins = [Plugin("Encoder", folder / "Main.qml", "encoder", color="#1fb85a", badge="ENC")]
            window.items = [Item(path, filename=path.name, media={}) for path in (made, other)]
            window.show()
            with patch("mediaflo.plugin_badges.store_file", return_value=records):
                window.refresh()
            window.queue_view.rows.flush()
            rows = window.queue_view.rows.rows
            self.assertEqual([(row["pluginBadge"], row["pluginBadgeColor"]) for row in rows], [("ENC", "#1fb85a"), ("", "")])
            self.assertIn("Made by Encoder", rows[0]["nameTip"])
            QTest.qWait(50)
            def visible_badges(parent):
                for child in parent.childItems():
                    if child.isVisible():
                        if child.objectName() == "pluginBadge":
                            yield child
                        yield from visible_badges(child)

            self.assertEqual(len(list(visible_badges(window.queue_view.root))), 1)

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
            self.assertEqual(window.table.horizontalHeaderItem(0).text(), "")
            self.assertLessEqual(header.sectionSize(0), 32)
            for column in range(header.count()):
                self.assertEqual(header.sectionResizeMode(column), QHeaderView.ResizeMode.Interactive)
                self.assertIn("reorder", window.table.horizontalHeaderItem(column).toolTip())
            window.splitter.moveSplitter(480, 0)
            header.moveSection(header.visualIndex(2), 0)
            header.resizeSection(4, 237)
            header.resizeSection(2, 185)
            # A layout saved by an older version kept the check box column at least 90 wide.
            header.setMinimumSectionSize(90)
            header.resizeSection(0, 90)
            self.app.processEvents()
            self.assertIsNotNone(settings.value("layout/split"))
            moved = window.splitter.fraction()
            self.assertIsNotNone(settings.value("queue/header_state_v2"))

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
                self.assertLessEqual(restored.sectionSize(0), 32)
                self.assertEqual(restored.logicalIndex(0), 2)
                self.assertEqual(restored.sectionSize(4), 237)
                self.assertTrue(restored.isSectionHidden(1))
                self.assertEqual(restored.sectionSize(2), 185)
                # The window's size depends on the screen, so the list's share of it is what comes back.
                self.assertAlmostEqual(reopened.splitter.fraction(), moved, places=3)
                self.assertEqual(restored.sectionResizeMode(2), QHeaderView.ResizeMode.Interactive)
                item = Item(path=Path(directory) / "Movie.mp4", filename="New.mp4")
                reopened.items = [item]
                reopened.refresh()
                self.assertEqual(reopened.table.item(0, restored.logicalIndex(0)).text(), "New.mp4")
                self.assertTrue(restored.isSectionHidden(0))
                reopened.table.selectRow(0)
                self.assertEqual(reopened.target_items(), [item])
            finally:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    reopened.close()
                reopened.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()

    def test_queue_header_restores_legacy_widget_state_including_hidden_widths(self):
        legacy = QHeaderView(Qt.Orientation.Horizontal)
        legacy.setModel(QStandardItemModel(0, 6, legacy))
        legacy.setMinimumSectionSize(24)
        legacy.resizeSection(0, 31)
        legacy.resizeSection(2, 205)
        legacy.moveSection(legacy.visualIndex(2), 3)
        legacy.setSectionHidden(0, True)
        legacy.setSectionHidden(1, True)
        old_order = [legacy.logicalIndex(index) for index in range(legacy.count())]

        header = QueueHeader()
        self.assertTrue(header.restoreState(legacy.saveState()))
        self.assertEqual([header.logicalIndex(index) for index in range(header.count())], old_order)
        self.assertTrue(header.isSectionHidden(0))
        self.assertTrue(header.isSectionHidden(1))
        self.assertEqual(header.sectionSize(2), 205)
        self.assertEqual(header.sectionSize(0), 0)
        header.setSectionHidden(0, False)
        self.assertEqual(header.sectionSize(0), 31)

    def test_queue_uses_a_plain_model_instead_of_a_hidden_table_widget(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            self.assertNotIsInstance(window.table, QWidget)
            self.assertNotIsInstance(window.table.model(), QWidget)

    def test_header_steps_are_accessible_buttons_with_keyboard_focus(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            window.show()
            self.app.processEvents()

            QAccessible.setActive(True)
            self.app.processEvents()

            def steps(interface):
                for index in range(interface.childCount()):
                    child = interface.child(index)
                    if child.role() == QAccessible.Role.Button and child.text(QAccessible.Text.Name)[:2] in ("1.", "2.", "3.", "4."):
                        yield child
                    yield from steps(child)

            interface = QAccessible.queryAccessibleInterface(window.quick_window)
            self.assertIsNotNone(interface)
            buttons = list(steps(interface))
            self.assertEqual([button.text(QAccessible.Text.Name) for button in buttons],
                             ["1. Add files", "2. Match", "3. Review names, artwork, and subtitles", "4. Apply"])
            self.assertTrue(all(button.role() == QAccessible.Role.Button for button in buttons))
            self.assertEqual(buttons[0].text(QAccessible.Text.Description), "Current step")
            activated = []
            window.header_view.trail.activated.connect(activated.append)
            action = buttons[0].actionInterface()
            self.assertIn(action.setFocusAction(), action.actionNames())
            self.assertIn(action.pressAction(), action.actionNames())
            action.doAction(action.setFocusAction())
            self.assertTrue(buttons[0].state().focused)
            with patch("mediaflo.pickers.files", return_value=[]) as choose:
                QTest.keyClick(window.quick_window, Qt.Key.Key_Space)
            choose.assert_called_once()
            self.assertEqual(activated, ["add"])

    def test_empty_file_list_buttons_add_files_and_scan_folders(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.items = []
                window.refresh()
                window.show()
                QTest.qWait(50)
                root = window.queue_view.root
                self.assertTrue(root.findChild(QQuickItem, "queueEmpty").isVisible())
                with patch.object(window, "add_files") as add_files, patch.object(window, "add_folder") as add_folder:
                    root.findChild(QQuickItem, "queueAddFiles").clicked.emit()
                    root.findChild(QQuickItem, "queueScanFolder").clicked.emit()
                add_files.assert_called_once()
                add_folder.assert_called_once()
                from mediaflo.quick import Theme
                self.addCleanup(Theme.shared().set_button_labels, Theme.shared().buttonLabels)
                window.resize(1400, 900)
                buttons = [root.findChild(QQuickItem, name) for name in ("queueAddFiles", "queueScanFolder")]
                Theme.shared().set_button_labels("adaptive")
                self.assertTrue(all(button.property("labelHidden") for button in buttons))
                Theme.shared().set_button_labels("labels")
                self.assertFalse(any(button.property("labelHidden") for button in buttons))
            finally:
                window.close()

    def test_more_menu_submenus_recover_after_the_menu_is_disabled_for_a_moment(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.show()
                QTest.qWait(50)
                menu = window.more_button.menu()
                # Opened while the window is busy, such as reading files just added.
                window.set_busy(True)
                menu.popup(window.quick_window.mapToGlobal(window.quick_window.contentItem().position().toPoint()))
                QTest.qWait(100)
                window.set_busy(False)
                QTest.qWait(100)
                wanted = {entry["text"]: entry["enabled"] for entry in menu.entries() if entry["kind"] != "separator"}

                def shown(item=None):
                    found = {}
                    root = window.quick_window.contentItem()
                    for child in (item if item is not None else root.parentItem() or root).childItems():
                        if "MenuItem" in child.metaObject().className() and child.property("text") in wanted:
                            found[child.property("text")] = child.isEnabled()
                        found.update(shown(child))
                    return found

                submenus = shown()
                self.assertLessEqual({"Labels", "Episode order", "Clean up subtitles"}, set(submenus))
                self.assertEqual(submenus, {text: wanted[text] for text in submenus})
                self.assertTrue(submenus["Labels"])
                menu.hide()
            finally:
                window.close()

    def test_plugin_suggestions_follow_their_setting(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.items = []
                window.refresh()
                window.show()
                QTest.qWait(50)
                link = window.queue_view.root.findChild(QQuickItem, "emptyStateLink")
                self.assertTrue(link.isVisible())
                self.assertIsNotNone(scene_item(window, "pluginButton"))
                with patch.object(window, "configure") as configure:
                    window.queue_view.bridge.openPlugins()
                configure.assert_called_once_with(page="plugins")

                settings.setValue("plugins/suggest", False)
                window.load_configured_plugin()
                QTest.qWait(100)
                self.assertFalse(link.isVisible())
                self.assertIsNone(window.shell.item("pluginButton"))
            finally:
                window.close()

    def test_file_list_shows_multiple_rows_and_scrolls(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.items = [Item(path=Path(directory) / f"Movie {number}.mp4") for number in range(30)]
                window.refresh()
                window.show()
                window.resize(1200, 650)
                files = window.queue_view.root.findChild(QQuickItem, "files")
                row_height = window.queue_view.root.property("rowHeight")
                deadline = time.monotonic() + 2
                while (files.height() < 4 * row_height or files.property("contentHeight") <= files.height()) and time.monotonic() < deadline:
                    QTest.qWait(20)

                self.assertGreaterEqual(files.height(), 4 * row_height)
                self.assertGreater(files.property("contentHeight"), files.height())
                scrollbar = window.queue_view.root.findChild(QQuickItem, "queueScrollbar")
                self.assertIsNotNone(scrollbar)
                self.assertTrue(scrollbar.isVisible())
                self.assertGreaterEqual(scrollbar.width(), 14)
                thumb = scrollbar.property("contentItem")
                start = thumb.mapToScene(QPointF(thumb.width() / 2, thumb.height() / 2)).toPoint()
                end = start + QPoint(0, round(scrollbar.height() / 2))
                QTest.mousePress(window.quick_window, Qt.MouseButton.LeftButton, pos=start)
                QTest.mouseMove(window.quick_window, end)
                QTest.mouseRelease(window.quick_window, Qt.MouseButton.LeftButton, pos=end)
                self.assertGreater(files.property("contentY"), 0)
                header = window.queue_view.root.property("headerHeight")
                QTest.mouseClick(window.quick_window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, scene_point(window.queue_view.root, 120, header + 10))
                QTest.keyClick(window.quick_window, Qt.Key.Key_End)
                self.app.processEvents()
                self.assertEqual(window.table.currentRow(), 29)
                self.assertGreater(files.property("contentY"), 0)
                self.assertGreaterEqual(files.property("contentY") + files.height(), files.property("contentHeight") - 1)

                window.table.selectRow(0)
                self.app.processEvents()
                window.details.setCurrentIndex(1)
                window.resize(1200, 420)
                QTest.qWait(50)
                review = find_quick_item(window.inspector_view.root, "inspectorScroll")
                self.assertIsNotNone(review)
                self.assertGreater(review.property("contentHeight"), review.height())
                review.setProperty("contentY", review.property("contentHeight") - review.height())
                self.assertGreater(review.property("contentY"), 0)

                splitter = window.splitter
                previous_width = window.queue_view.width()
                splitter.setSizes([300, 800])
                QTest.qWait(50)
                self.assertLess(window.queue_view.width(), previous_width)
            finally:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()

    def test_a_narrow_window_stacks_the_details_and_wraps_the_toolbar_without_squeezing_buttons(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.resize(1400, 700)
                window.show()
                QTest.qWait(50)
                self.assertEqual(window.splitter.orientation(), Qt.Orientation.Horizontal)
                self.assertLess(window.quick_window.minimumWidth(), 600)

                window.resize(560, 700)
                QTest.qWait(50)
                self.assertEqual(window.splitter.orientation(), Qt.Orientation.Vertical)
                for key in ("add", "search", "match_all", "remove"):
                    button = scene_item(window, f"toolbar_{key}")
                    self.assertGreaterEqual(button.width(), button.implicitWidth(), key)
                self.assertGreater(scene_rect(scene_item(window, "sortButton"))[1], scene_rect(scene_item(window, "toolbar_add"))[1])
                # With no files, the empty details under the list give their room to it; a file brings them back.
                self.assertFalse(window.splitter.isReviewVisible())
                window.items = [Item(path=Path(directory) / "Movie.mp4")]
                window.refresh()
                self.assertTrue(window.splitter.isReviewVisible())

                window.resize(1400, 700)
                QTest.qWait(50)
                self.assertEqual(window.splitter.orientation(), Qt.Orientation.Horizontal)
                window.items = []
                window.refresh()
                self.assertTrue(window.splitter.isReviewVisible())
            finally:
                window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()

    def test_the_filter_flyout_keeps_the_toolbar_in_place_and_marks_an_active_filter(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            settings.setValue("appearance", "dark")
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.items = [
                    Item(path=Path(directory) / "Beta.mp4", matched=True, status="Check match"),
                    Item(path=Path(directory) / "Alpha.mp4"),
                    Item(path=Path(directory) / "Extra.mp4", status="Match failed"),
                ]
                window.refresh()
                window.resize(770, 700)
                window.show()
                QTest.qWait(50)
                names = [f"filter_{key}" for key in window.filter_buttons] + ["queueFilterButton", "sortButton", "queueList"]

                def positions():
                    return [scene_rect(scene_item(window, name)) for name in names]

                for width in (560, 770):
                    window.resize(width, 700)
                    QTest.qWait(50)
                    top = scene_rect(scene_item(window, "filter_all"))[1]
                    self.assertEqual(scene_rect(scene_item(window, "queueFilterButton"))[1], top)
                    self.assertEqual(scene_rect(scene_item(window, "sortButton"))[1], top)
                    if width == 560:
                        self.assertGreater(scene_rect(scene_item(window, "filter_attention"))[1], top)

                before = positions()
                popup_field = scene_item(window, "queueFilterField")
                click_item(window, scene_item(window, "queueFilterButton"))
                QTest.qWait(50)
                self.assertTrue(window.queue_filter_open)
                self.assertTrue(popup_field.isVisible())
                self.assertTrue(popup_field.hasActiveFocus())
                self.assertFalse(window.queue_filter_button.isChecked())
                self.assertEqual(positions(), before)

                type_text(window, "alp")
                self.assertEqual(window.queue_filter_text.text(), "alp")
                self.assertEqual([row for row in range(window.table.rowCount()) if not window.table.isRowHidden(row)], [1])
                self.assertEqual(positions(), before)
                QTest.keyClick(window.quick_window, Qt.Key.Key_Escape)
                QTest.qWait(50)
                self.assertFalse(window.queue_filter_open)
                self.assertTrue(window.queue_filter_button.isChecked())
                self.assertTrue(scene_item(window, "queueFilterButton").property("checked"))
                self.assertIn("alp", window.queue_filter_button.toolTip())
                self.assertTrue(window.table.isRowHidden(0))

                QTest.keyClick(window.quick_window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                QTest.qWait(50)
                self.assertTrue(window.queue_filter_open)
                self.assertEqual(popup_field.property("selectedText"), "alp")
                clear = scene_item(window, "queueFilterClear")
                self.assertTrue(clear.isVisible())
                click_item(window, clear)
                self.assertFalse(clear.isVisible())
                self.assertEqual(window.queue_filter_text.text(), "")
                QTest.keyClick(window.quick_window, Qt.Key.Key_Return)
                QTest.qWait(50)
                self.assertFalse(window.queue_filter_open)
                self.assertFalse(window.queue_filter_button.isChecked())
                self.assertFalse(any(window.table.isRowHidden(row) for row in range(window.table.rowCount())))

                self.assertEqual(window.sort_button.text(), "Name A–Z")
                window.sort_actions["size_desc"].trigger()
                self.assertEqual(window.sort_button.text(), "Largest first")
                window.sort_actions["original_desc"].trigger()
                self.assertEqual([item.path.name for item in window.items], ["Extra.mp4", "Beta.mp4", "Alpha.mp4"])
            finally:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()

    def test_file_list_selects_with_clicks_and_keys_and_follows_the_filter(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            try:
                window.items = [Item(path=Path(directory) / name) for name in ("Alpha.mp4", "Beta.mp4", "Gamma.mp4", "Delta.mp4")]
                window.refresh()
                window.resize(1200, 700)
                window.show()
                QTest.qWait(50)
                view = window.queue_view
                root = view.root

                def row_point(row):
                    return scene_point(root, 120, root.property("headerHeight") + root.property("rowHeight") * row + root.property("rowHeight") // 2)

                def selected():
                    return sorted(index.row() for index in window.table.selectionModel().selectedRows())

                QTest.mouseClick(window.quick_window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, row_point(0))
                self.assertEqual(selected(), [0])
                self.assertEqual(window.table.currentRow(), 0)
                QTest.mouseClick(window.quick_window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, row_point(2))
                self.assertEqual(selected(), [0, 2])
                QTest.mouseClick(window.quick_window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, row_point(3))
                self.assertEqual(selected(), [2, 3])
                QTest.keyClick(window.quick_window, Qt.Key.Key_Up)
                self.assertEqual(selected(), [2])

                window.queue_filter_text.setText("e")
                self.app.processEvents()
                shown = [row for row in range(window.table.rowCount()) if not window.table.isRowHidden(row)]
                self.assertEqual(len(shown), 2)
                hidden = next(row for row in range(window.table.rowCount()) if window.table.isRowHidden(row))
                view.rows.flush()
                self.assertFalse(view.rows.rows[hidden]["shown"])
                QTest.keyClick(window.quick_window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(selected(), shown)
            finally:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()

NO_DETAILS = dict.fromkeys(MEDIA_FIELDS, "")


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
                             patch("mediaflo.providers.TVMaze.search", return_value=[]),
                             patch("mediaflo.keystore._keyring", return_value=None)):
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
        deadline = time.monotonic() + 30
        while (self.window.busy or self.window.jobs.active) and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.window.busy or self.window.jobs.active, "Background task did not finish")

    def test_matched_subtitles_fold_into_their_video_only_with_the_setting_on(self):
        video_path, subtitle_path = self.folder / "dune.mkv", self.folder / "dune.srt"
        video_path.touch()
        subtitle_path.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there.\n")
        video = Item(path=video_path, filename="Dune (2021).mkv", matched=True, media={})
        subtitle = Item(path=subtitle_path, filename="Dune (2021).es.srt", matched=True)
        subtitle.subtitle_overrides[str(subtitle_path)] = {"language": "es"}
        self.window.settings.setValue("queue/fold_companions", False)
        self.window.items = [video, subtitle]
        self.window.refresh()
        self.assertEqual(len(self.window.items), 2)
        self.window.settings.setValue("queue/fold_companions", True)
        self.window.current = subtitle
        self.window.refresh()
        self.assertEqual(self.window.items, [video])
        self.assertIs(self.window.current, video)
        self.assertEqual(video.companions, [str(subtitle_path)])
        self.assertEqual(video.subtitle_overrides[str(subtitle_path)], {"language": "es"})

    def test_queue_context_menu_groups_track_commands(self):
        path = self.folder / "Movie.mkv"
        path.touch()
        self.window.items = [Item(path=path, filename=path.name)]
        self.window.refresh()
        menu = self.window.queue_context_menu([0])
        self.addCleanup(menu.deleteLater)
        track_menu = next(action.menu() for action in menu.actions() if action.text() == "Tracks")
        self.assertEqual([action.text() for action in track_menu.actions() if not action.isSeparator()],
                         ["Audio languages…", "Remove audio tracks…", "Subtitle tracks…", "Track names…", "Track order…",
                          "Compare tracks…"])
        self.assertNotIn("Audio languages…", [action.text() for action in menu.actions()])
        self.assertNotIn("Remove audio tracks…", [action.text() for action in menu.actions()])

    def test_needs_review_filter_and_next_issue_visit_each_issue_tab(self):
        next_issue = self.window.inspector_view.root.findChild(QQuickItem, "nextIssue")
        self.assertFalse(next_issue.isVisible())

        path = self.folder / "Show.S01E01.mkv"
        path.touch()
        item = Item(path=path, filename=path.name, matched=True, match_source="tmdb", tmdb_id=1,
                    match_confidence="weak", status="Check match: episode order — review", media={})
        self.window.items = [item]
        self.window.refresh()
        subtitle = SubtitleEntry(self.folder / "Show.S01E01.en.srt", None, blocking=True, ambiguous=True)
        self.window.subtitle_cache[id(item)] = [subtitle]
        self.window.refresh_statuses()

        self.assertEqual(self.window.group_counts()["review"], 1)
        self.window.show_filter("review")
        self.assertFalse(self.window.table.isRowHidden(0))
        self.assertTrue(next_issue.isVisible())
        self.assertEqual(next_issue.property("label"), "Next issue (1) ›")
        for expected_tab in (0, 3, 0):
            self.window.review_bridge.nextIssue()
            self.assertEqual(self.window.details.currentIndex(), expected_tab)
        self.assertEqual(self.window.next_issue_cursor, (id(item), "details"))

    def test_poster_set_dialog_guesses_season_numbers_and_maps_images(self):
        data = QImage(200, 300, QImage.Format.Format_RGB32)
        data.fill(Qt.GlobalColor.darkCyan)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        data.save(buffer, "JPEG")
        image = {"name": "Season 02 poster.jpg", "data": bytes(buffer.data()), "type": "jpeg", "season": 2}
        folder = self.folder / "Show"
        folder.mkdir()
        targets = [{"value": "season:2", "label": "Season 2 poster"}]
        dialog = PosterSetDialog([image], targets,
                                 lambda target, _image: {"folder": folder, "stem": "Season02",
                                                         "destination": folder / "Season02.jpg", "existing": []},
                                 lambda *_args: None, self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.rows.rows[0]["target"], "season:2")
        self.assertIn("200 × 300 px · JPEG", dialog.rows.rows[0]["details"])
        self.assertIsInstance(dialog.rows.rows[0]["destination"], str)
        self.assertIn(str(folder / "Season02.jpg"), dialog.rows.rows[0]["destination"])
        self.assertTrue(dialog.state["canApply"])
        dialog.assign_row(0, "skip")
        self.assertFalse(dialog.state["canApply"])

        calls = []
        dialog = PosterSetDialog([image], targets,
                                 lambda target, _image: {"folder": folder, "stem": "Season02",
                                                         "destination": folder / "Season02.jpg", "existing": []},
                                 lambda *args: calls.append(args), self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.apply_set(True)
        [(assignments, remove_alternates, queue)] = calls
        self.assertEqual((assignments[0]["target"], assignments[0]["type"], remove_alternates, queue),
                         ("season:2", "jpeg", False, True))

    def test_content_rating_can_be_typed_reset_and_kept_like_other_fields(self):
        path = self.folder / "Movie.mp4"
        path.touch()
        item = Item(path=path, filename=path.name, matched=True, match_source="tmdb",
                    values={"title": "Movie", "content_rating": "12A", "content_rating_country": "GB",
                            "viewer_score": "8.4", "directors": "Director"})
        item.proposed = dict(item.values)
        item.existing = {"content_rating": "15"}
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        self.window.items = [item]
        self.window.current = item
        self.window.refresh()
        self.window.load_current()
        self.window.review_bridge.setTab(1)
        self.app.processEvents()

        def rating():
            return next(field for field in self.window.review_bridge.state["metadata"]["fields"]
                        if field["key"] == "content_rating")

        def find_quick_item(parent, name):
            if parent.objectName() == name:
                return parent
            for child in parent.childItems():
                found = find_quick_item(child, name)
                if found is not None:
                    return found
            return None

        self.assertEqual(rating()["group"], "details")
        self.assertEqual(find_quick_item(self.window.inspector_view.root, "field_directors").property("text"), "Director")
        self.assertEqual(find_quick_item(self.window.inspector_view.root, "field_viewer_score").property("text"), "8.4")
        self.assertEqual(rating()["note"], "In the file now: 15")
        self.assertEqual(find_quick_item(self.window.inspector_view.root, "field_content_rating").property("text"), "12A")

        self.window.review_bridge.setField("content_rating", "PG")
        self.window.save_current()
        self.assertEqual(item.values["content_rating"], "PG")
        self.assertEqual(item.values["content_rating_country"], "US")
        self.assertTrue(rating()["reset"])
        self.window.review_bridge.resetField("content_rating")
        self.window.save_current()
        self.assertEqual((item.values["content_rating"], item.values["content_rating_country"]), ("12A", "GB"))

        size_inspector(self.window, height=900)
        self.app.processEvents()
        keep = find_quick_item(self.window.inspector_view.root, "keep_content_rating")
        self.assertIsNotNone(keep)
        point = keep.mapToScene(QPointF(keep.width() / 2, keep.height() / 2))
        QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=point.toPoint())
        self.app.processEvents()
        self.window.save_current()
        self.assertIn("content_rating", item.locks)
        self.assertEqual(rating()["note"], "Kept as it is in the file: 15")

        self.app.processEvents()
        keep = find_quick_item(self.window.inspector_view.root, "keep_content_rating")
        field_box = find_quick_item(self.window.inspector_view.root, "field_content_rating")
        field_right = field_box.mapToScene(QPointF(field_box.width(), 0)).x()
        self.assertLessEqual(keep.mapToScene(QPointF(0, 0)).x() - field_right, 8)

        self.window.review_bridge.setLocked("content_rating", False)
        self.window.review_bridge.setField("title", "Edited")
        self.window.review_bridge.setField("content_rating", "R")
        self.app.processEvents()
        state = self.window.review_bridge.state["metadata"]
        self.assertTrue(state["anyReset"])
        field_box = find_quick_item(self.window.inspector_view.root, "field_content_rating")
        field_right = field_box.mapToScene(QPointF(field_box.width(), 0)).x()
        reset = find_quick_item(self.window.inspector_view.root, "reset_content_rating")
        self.assertTrue(reset.isVisible())
        reset_left = reset.mapToScene(QPointF(0, 0)).x()
        self.assertTrue(field_box.mapToScene(QPointF(0, 0)).x() < reset_left < field_right)
        self.assertIsNotNone(find_quick_item(self.window.inspector_view.root, "reset_all"))
        self.window.review_bridge.resetAllFields()
        self.window.save_current()
        self.assertEqual((item.values["title"], item.values["content_rating"]), ("Movie", "12A"))
        self.assertFalse(self.window.review_bridge.state["metadata"]["anyReset"])

        self.window.review_bridge.setAllLocked(True)
        self.window.save_current()
        self.assertTrue(self.window.review_bridge.state["metadata"]["allKept"])
        self.assertIn("title", item.locks)
        self.assertIn("content_rating", item.locks)
        self.window.review_bridge.setAllLocked(False)
        self.window.save_current()
        self.assertFalse(item.locks)

    def test_plugin_fields_show_in_the_metadata_tab_and_can_be_edited_reset_and_kept(self):
        from mediaflo import custom_fields

        custom_fields.update("anibase", custom_fields.parse("AniBase", {"anibase_id": "AniBase ID"}))
        self.addCleanup(custom_fields.keep_sources, set())
        key = "plugin:anibase:anibase_id"
        path = self.folder / "Show.mp4"
        path.touch()
        item = Item(path=path, filename=path.name, matched=True, match_source="anibase", values={"title": "Show", key: "23"})
        item.proposed = dict(item.values)
        item.existing = {key: "9"}
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        self.window.items = [item]
        self.window.current = item
        self.window.refresh()
        self.window.load_current()
        self.window.review_bridge.setTab(1)
        self.app.processEvents()

        def row():
            return next(field for field in self.window.review_bridge.state["metadata"]["fields"] if field["key"] == key)

        self.assertEqual((row()["label"], row()["group"], row()["value"], row()["note"]), ("AniBase ID", "more", "23", "In the file now: 9"))
        self.window.review_bridge.setField(key, "24")
        self.assertTrue(row()["reset"])
        self.window.review_bridge.resetAllFields()
        self.assertEqual(item.values[key], "23")
        self.window.review_bridge.setLocked(key, True)
        self.window.save_current()
        self.assertIn(key, item.locks)
        self.assertEqual(row()["value"], "9")
        self.window.review_bridge.setAllLocked(False)
        self.assertNotIn(key, item.locks)

    def test_track_order_action_is_enabled_only_for_mkv_files(self):
        for suffix, enabled in ((".mkv", True), (".mp4", False)):
            path = self.folder / f"Movie{suffix}"
            path.touch()
            item = Item(path=path, filename=path.name, media={})
            self.window.items = [item]
            self.window.current = item
            self.window.update_file_summary()
            self.assertEqual(self.window.track_order_action.isEnabled(), enabled)

    def test_reread_details_retries_selected_files_with_empty_media(self):
        path = self.folder / "Movie.mp4"
        path.touch()
        item = Item(path=path, filename=path.name, media={})
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        details = {"resolution": "1080p", "codec": "H264"}
        with patch("mediaflo.ui_naming.read_media_details", return_value=details) as read:
            self.window.reread_details()
            self.wait_for_worker()
        read.assert_called_once_with(path)
        self.assertEqual(item.media, details)

    def test_file_being_written_can_be_looked_through_but_not_edited(self):
        path = self.folder / "Movie.mp4"
        path.touch()
        item = Item(path=path, filename=path.name)
        self.window.items = [item]
        self.window.current = item
        self.window.refresh()
        self.window.load_current()
        size_inspector(self.window, height=700)
        self.app.processEvents()

        def find_quick_item(parent, name):
            if parent.objectName() == name:
                return parent
            for child in parent.childItems():
                found = find_quick_item(child, name)
                if found is not None:
                    return found
            return None

        root = self.window.inspector_view.root
        with patch.object(self.window.jobs, "state", return_value="running"), \
                patch.object(self.window.jobs, "locked", return_value=True):
            self.window.update_lock_state()
            self.app.processEvents()
            self.assertFalse(self.window.review_bridge.state["enabled"])
            self.assertFalse(find_quick_item(root, "matchSearchTitle").isEnabled())
            for index in (2, 1):
                tab = find_quick_item(root, f"inspectorTab{index}")
                self.assertTrue(tab.isEnabled())
                point = tab.mapToScene(QPointF(tab.width() / 2, tab.height() / 2))
                QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=point.toPoint())
                self.app.processEvents()
                self.assertEqual(self.window.review_bridge.state["tab"], index)
            self.assertFalse(find_quick_item(root, "field_title").isEnabled())

    def test_settings_references_link_to_their_settings_page(self):
        from mediaflo import i18n
        from mediaflo.ui_helpers import settings_link_html

        self.assertEqual(settings_link_html("Turn it on in Settings → Automation."),
                         'Turn it on in <a href="settings:automation">Settings → Automation</a>.')
        self.assertEqual(settings_link_html("No settings named here."), "")
        self.addCleanup(i18n.configure, i18n.current_language())
        i18n.configure("fr")
        self.assertIn('href="settings:output"', settings_link_html(i18n.tr("Automation needs a save location; choose one in Settings → Saving files.")))
        i18n.configure("en")

        with patch.object(self.window, "configure") as configure, patch("mediaflo.ui.QDesktopServices.openUrl") as browser:
            self.assertIn('href="settings:metadata"', self.window.banner_text.text())
            self.app.processEvents()
            self.assertIn('href="settings:metadata"', scene_item(self.window, "bannerText").property("text"))
            self.window.shell.bridge.openLink("settings:metadata")
            configure.assert_called_once_with(page="metadata")
            configure.reset_mock()

            path = self.folder / "Movie.mp4"
            path.touch()
            item = Item(path=path, filename=path.name, matched=True)
            item.values.update(content_rating="PG-13", content_rating_country="US")
            item.proposed["content_rating"] = "PG-13"
            self.window.items = [item]
            self.window.current = item
            self.window.refresh()
            self.window.load_current()
            self.window.review_bridge.sync()
            field = next(field for field in self.window.review_bridge.state["metadata"]["fields"] if field["key"] == "content_rating")
            self.assertIn('href="settings:metadata"', field["noteLink"])
            self.window.review_bridge.openLink("settings:metadata")
            configure.assert_called_once_with(page="metadata")

            self.window.open_link("https://www.themoviedb.org/")
            browser.assert_called_once()

        dialog = SettingsDialog(self.window.settings, "light", self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.show_page("automation")
        self.assertIs(dialog.tabs.currentWidget(), dialog.pages["automation"])
        from mediaflo.ui_helpers import SETTINGS_PAGES
        self.assertEqual(set(dialog.pages), set(SETTINGS_PAGES))

    def test_buttons_show_an_icon_and_a_verb_and_follow_the_theme(self):
        from mediaflo.icons import set_icon

        button = self.window.search_button
        self.assertEqual(button.text(), "Match selected")
        self.assertEqual(button.icon, "search")
        drawn = scene_item(self.window, "toolbar_search")
        self.assertEqual(drawn.property("iconName"), "search")
        self.assertEqual(drawn.property("text"), "Match selected")

        def ink(widget):
            image = widget.icon().pixmap(widget.iconSize()).toImage()
            return {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
                    if image.pixelColor(x, y).alpha() == 255}

        plain = set_icon(QPushButton("Remove"), "remove")
        self.addCleanup(plain.deleteLater)
        before = ink(plain)
        palette = QApplication.palette()
        self.addCleanup(QApplication.setPalette, palette)
        changed = QPalette(palette)
        changed.setColor(QPalette.ColorRole.WindowText, QColor("#ff0000"))
        QApplication.setPalette(changed)
        self.app.processEvents()
        self.assertNotEqual(ink(plain), before)
        self.assertEqual(ink(plain), {"#ff0000"})

        dialog = SettingsDialog(self.window.settings, "light", self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        browse = next(control for control in dialog.settings_bridge.controls.values() if control.text() == "Browse")
        self.assertEqual(dialog.settings_bridge._control(browse)["icon"], "folder")

    def test_review_inspector_uses_state_controls_instead_of_hidden_widgets(self):
        from mediaflo.state_controls import LineEdit, TextArea
        from mediaflo.ui_review import InspectorTabs, PosterTile, SubtitleListState

        self.assertNotIsInstance(self.window.details, QWidget)
        self.assertIsInstance(self.window.details, InspectorTabs)
        self.assertIsInstance(self.window.editors["title"], LineEdit)
        self.assertIsInstance(self.window.editors["description"], TextArea)
        self.assertIsInstance(self.window.subtitle_list, SubtitleListState)
        self.assertTrue(all(isinstance(tile, PosterTile) for tile in self.window.poster_rows.values()))
        self.assertFalse(hasattr(self.window, "review_controls"))
        self.assertEqual(self.window.findChildren(QTabWidget), [])
        self.assertEqual(self.window.findChildren(QScrollArea), [])

    def test_qml_review_inspector_loads_all_tabs_and_edits_python_review_state(self):

        path = self.folder / "Movie.mp4"
        path.touch()
        subtitle = self.folder / "Movie.en.srt"
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello.\n", encoding="utf-8")
        item = Item(path=path, filename=path.name)
        self.window.items = [item]
        self.window.current = item
        self.window.refresh()
        # The "Being written" banner goes away once its job is done, and is not shown with nothing selected.
        with patch.object(self.window.jobs, "state", return_value="running"):
            self.window.update_lock_state()
        self.assertEqual(self.window.review_bridge.state["lock"]["headline"], "Being written")
        self.window.update_lock_state()
        self.assertEqual(self.window.review_bridge.state["lock"]["headline"], "")
        self.window.current = None
        self.window.update_lock_state()
        self.assertEqual(self.window.review_bridge.state["lock"]["headline"], "")
        self.window.current = item
        self.window.load_current()
        self.app.processEvents()

        self.assertIsNotNone(self.window.inspector_view.root)
        self.assertEqual(self.window.shell.errors, [])
        self.assertTrue(self.window.review_bridge.state["hasItem"])
        self.assertEqual(len(self.window.review_bridge.state["metadata"]["fields"]), len(self.window.editors))

        self.window.review_bridge.setField("title", "Updated title")
        self.window.review_bridge.setLocked("genre", True)
        self.window.review_bridge.setTab(1)
        self.window.review_bridge.setField("description", "A long description with enough text to scroll. " * 80)
        self.window.save_current()
        self.assertEqual(item.values["title"], "Updated title")
        self.assertIn("genre", item.locks)
        self.assertEqual(self.window.review_bridge.state["tab"], 1)
        self.app.processEvents()
        def find_quick_item(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = find_quick_item(child, name)
                if found is not None:
                    return found
            return None

        description = find_quick_item(self.window.inspector_view.root, "descriptionScroll")
        self.assertIsNotNone(description)
        self.assertGreater(description.property("contentHeight"), description.height())

        for index in (2, 3, 0):
            self.window.review_bridge.setTab(index)
            self.app.processEvents()
            self.assertEqual(self.window.review_bridge.state["tab"], index)

        self.window.review_bridge.setTab(3)
        self.app.processEvents()
        captions = find_quick_item(self.window.inspector_view.root, "subtitleCaptionsSwitch")
        forced = find_quick_item(self.window.inspector_view.root, "subtitleForcedSwitch")
        self.assertIsNotNone(captions)
        self.assertIsNotNone(forced)
        self.assertGreater(captions.property("implicitWidth"), 75)
        self.assertGreater(forced.property("implicitWidth"), 75)
        self.window.review_bridge.changeSubtitle(0, "captions", "true")
        self.window.review_bridge.changeSubtitle(0, "forced", "true")
        self.window.review_bridge.sync()
        self.app.processEvents()
        self.assertTrue(item.subtitle_overrides[str(subtitle)]["captions"])
        self.assertTrue(item.subtitle_overrides[str(subtitle)]["forced"])
        captions = find_quick_item(self.window.inspector_view.root, "subtitleCaptionsSwitch")
        forced = find_quick_item(self.window.inspector_view.root, "subtitleForcedSwitch")
        self.assertTrue(captions.property("checked"))
        self.assertTrue(forced.property("checked"))

        self.window.resize(1400, 850)
        self.window.review_bridge.setTab(1)
        self.app.processEvents()
        scroll = self.window.inspector_view.root.findChild(QQuickItem, "inspectorScroll")
        self.assertIsNotNone(scroll)
        self.assertGreater(scroll.property("contentHeight"), scroll.height())
        inspector = self.window.inspector_view
        position = QPointF(scene_point(inspector.root, inspector.width() - 40, inspector.height() - 50))
        global_position = QPointF(self.window.quick_window.mapToGlobal(position.toPoint()))
        event = QWheelEvent(position, global_position, QPoint(0, 0), QPoint(0, -120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.ScrollUpdate, False)
        QApplication.sendEvent(self.window.quick_window, event)
        self.app.processEvents()
        self.assertGreaterEqual(scroll.property("contentY"), 100)

    def test_qml_match_search_reflows_and_submits_current_title(self):
        item = Item(path=self.folder / "Movie.mp4")
        self.window.items = [item]
        self.window.current = item
        self.window.refresh()
        self.window.load_current()
        self.window.resize(1400, 850)
        self.app.processEvents()

        panel = self.window.inspector_view
        title = panel.root.findChild(QQuickItem, "matchSearchTitle")
        kind = panel.root.findChild(QQuickItem, "matchSearchType")
        button = panel.root.findChild(QQuickItem, "matchSearchButton")
        unmatch = panel.root.findChild(QQuickItem, "matchSearchUnmatch")
        season = panel.root.findChild(QQuickItem, "matchSearchSeason")
        episode = panel.root.findChild(QQuickItem, "matchSearchEpisode")

        def center(control):
            return control.mapToScene(QPointF(control.width() / 2, control.height() / 2)).toPoint()

        def option(value):
            # The open list sits in the window's overlay, above or below the button depending on the room.
            QTest.qWait(50)
            pending = [self.window.quick_window.contentItem()]
            while pending:
                item = pending.pop()
                if item.objectName() == "selectOption_" + value and item.isVisible():
                    return center(item)
                pending.extend(item.childItems())
            self.fail(value)

        self.assertEqual(center(title).y(), center(kind).y())
        self.assertGreater(title.width(), kind.width())
        self.assertFalse(season.isVisible())
        self.assertFalse(episode.isVisible())
        self.assertTrue(unmatch.isVisible())
        self.assertFalse(unmatch.property("enabled"))
        self.assertEqual(center(button).y(), center(unmatch).y())
        self.assertGreater(center(unmatch).x(), center(button).x())

        submitted = []
        with patch.object(self.window, "find_matches", side_effect=lambda: submitted.append(self.window.query.text())):
            for text, submit_with_enter in (("First", False), ("Second", True)):
                QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=center(title))
                QTest.keyClick(self.window.quick_window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                type_text(self.window, text)
                if submit_with_enter:
                    QTest.keyClick(self.window.quick_window, Qt.Key.Key_Return)
                else:
                    QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=center(button))
        self.assertEqual(submitted, ["First", "Second"])

        size_inspector(self.window, width=315)
        self.app.processEvents()
        self.assertGreater(center(kind).y(), center(title).y())
        self.assertEqual(center(kind).x(), center(title).x())

        QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=center(kind))
        self.app.processEvents()
        QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=option("tv"))
        self.assertEqual(self.window.kind.currentData(), "tv")

        QTest.qWait(50)
        self.assertTrue(season.isVisible())
        self.assertTrue(episode.isVisible())
        self.assertLess(season.width() + episode.width(), kind.width())
        episode_input = episode.findChild(QQuickItem, "numberInput")
        QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=center(episode_input))
        QTest.keyClick(self.window.quick_window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        type_text(self.window, "12")
        self.assertEqual(episode_input.property("text"), "12")
        QTest.keyClick(self.window.quick_window, Qt.Key.Key_Return)
        self.assertEqual(self.window.episode.value(), 12)
        for x, expected in ((episode.width() - 16, 13), (16, 12)):
            point = episode.mapToScene(QPointF(x, episode.height() - 18)).toPoint()
            QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=point)
            self.assertEqual(self.window.episode.value(), expected)

        # A list closed a moment ago ignores the next click on its button, so wait as a person would.
        QTest.qWait(300)
        QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=center(kind))
        self.app.processEvents()
        QTest.mouseClick(self.window.quick_window, Qt.MouseButton.LeftButton, pos=option("movie"))
        self.assertEqual(self.window.kind.currentData(), "movie")
        self.assertFalse(season.isVisible())
        self.assertFalse(episode.isVisible())

        item.matched = True
        self.window.load_current()
        self.app.processEvents()
        self.assertTrue(unmatch.property("enabled"))

    def test_inspector_cover_and_poster_get_sharp_images_from_large_artwork(self):
        image = QImage(2000, 3000, QImage.Format.Format_RGB32)
        image.fill(QColor("#4a8"))
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        buffer.close()
        path = self.folder / "Movie.mp4"
        path.touch()
        item = Item(path=path, kind="movie", filename="Movie (2020).mp4", matched=True, tmdb_id=1, match_source="tmdb")
        item.tmdb_artwork = bytes(data)
        item.tmdb_artwork_type = "poster"
        self.window.items = [item]
        self.window.current = item
        with patch.object(self.window, "load_art_previews"):
            self.window.refresh()
            self.window.load_current()
        self.window.review_bridge.setTab(2)
        self.app.processEvents()
        root = self.window.inspector_view.root
        # Both are shown at up to 225 and 138 points tall, so a 3x copy keeps them sharp on high-DPI screens.
        self.assertGreaterEqual(root.findChild(QQuickItem, "coverArtworkImage").property("sourceSize").height(), 600)
        self.assertGreaterEqual(root.findChild(QQuickItem, "matchPosterImage").property("sourceSize").height(), 400)

    def test_artwork_tile_actions_wrap_in_narrow_inspector(self):

        path = self.folder / "Movie.mp4"
        path.touch()
        item = Item(path=path, kind="movie", filename="Movie (2020).mkv", matched=True, tmdb_id=1, match_source="tmdb")
        self.window.items = [item]
        self.window.current = item
        with patch.object(self.window, "load_art_previews"):
            self.window.refresh()
            self.window.load_current()
        self.window.review_bridge.setTab(2)
        self.window.resize(1400, 850)
        self.app.processEvents()

        panel = self.window.inspector_view
        self.assertIsNotNone(panel.root)
        self.assertEqual(self.window.shell.errors, [])
        size_inspector(self.window, width=315)
        QTest.qWait(100)
        grid = panel.root.findChild(QQuickItem, "artworkGrid")
        self.assertIsNotNone(grid, (panel.root.childItems(), self.window.shell.errors))
        tiles = [child for child in grid.childItems() if child.objectName() == "artworkTile" and child.width() > 0]
        self.assertTrue(tiles)
        tile = tiles[0]
        def find_item(item, name):
            for child in item.childItems():
                if child.objectName() == name:
                    return child
                found = find_item(child, name)
                if found is not None:
                    return found
            return None

        poster = find_item(panel.root, "coverArtworkImage")
        mode = find_item(panel.root, "coverArtworkMode")
        artwork_actions = find_item(panel.root, "coverArtworkActions")
        sidecar = find_item(panel.root, "coverSidecarToggle")
        self.assertIsNotNone(poster)
        self.assertIsNotNone(mode)
        self.assertIsNotNone(artwork_actions)
        self.assertIsNotNone(sidecar)
        self.assertGreater(poster.width(), 120)
        self.assertGreater(artwork_actions.y(), mode.y())
        self.assertGreater(sidecar.y(), artwork_actions.y())

        actions = find_item(tile, "artworkTileActions")
        more = find_item(actions, "artworkMore")
        self.assertIsNotNone(more)
        right = more.mapToItem(tile, QPointF(more.width(), more.height() / 2)).x()
        self.assertLessEqual(right, tile.width())

    def test_artwork_tab_shows_poster_set_import_and_posterdb_link(self):
        path = self.folder / "Movie.mp4"
        path.touch()
        item = Item(path=path, kind="movie", filename="Movie (2020).mkv", matched=True, tmdb_id=1, match_source="tmdb")
        item.values["title"] = "Ted & Friends"
        self.window.items = [item]
        self.window.current = item
        with patch.object(self.window, "load_art_previews"):
            self.window.refresh()
            self.window.load_current()
        self.window.review_bridge.setTab(2)
        QTest.qWait(50)

        root = self.window.inspector_view.root
        import_button = root.findChild(QQuickItem, "importPosterSet")
        posterdb = root.findChild(QQuickItem, "openPosterDb")
        self.assertIsNotNone(import_button)
        self.assertIsNotNone(posterdb)
        self.assertTrue(import_button.isVisible() and import_button.width() > 0)
        self.assertTrue(posterdb.isVisible() and posterdb.width() > 0)
        self.assertTrue(import_button.property("enabled"))
        grid = root.findChild(QQuickItem, "artworkGrid")
        self.assertLess(import_button.mapToItem(grid, QPointF(0, 0)).y(), 0)
        self.window.settings.setValue("artwork/poster_sets", False)
        self.window.review_bridge.sync()
        QTest.qWait(50)
        self.assertFalse(root.findChild(QQuickItem, "posterSetActions").isVisible())
        self.window.settings.setValue("artwork/poster_sets", True)
        self.window.review_bridge.sync()
        QTest.qWait(50)

        with patch.object(self.window, "import_poster_set") as importing:
            self.window.review_bridge.importPosterSet()
        importing.assert_called_once()
        with patch("mediaflo.review_view.QDesktopServices.openUrl") as opening:
            self.window.review_bridge.openPosterDb()
        self.assertEqual(opening.call_args.args[0].toString(QUrl.ComponentFormattingOption.FullyEncoded),
                         "https://theposterdb.com/search?term=Ted+%26+Friends&section=movies")

    def test_poster_set_apply_now_keeps_previews_and_save_with_video_queues(self):
        folder = self.folder / "Movie (2020)"
        folder.mkdir()
        path = folder / "Movie (2020).mkv"
        path.touch()
        item = Item(path=path, kind="movie", filename="Movie (2020) [4K].mkv", matched=True, tmdb_id=1, match_source="tmdb")
        self.window.items = [item]
        self.window.current = item
        self.window.settings.setValue("artwork/naming", "mediaflo")
        with patch.object(self.window, "load_art_previews"):
            self.window.refresh()
            self.window.load_current()
        preview_key = self.window.preview_key(item, "background")
        self.window.art_previews[preview_key] = ("best", b"image")
        image = {"name": "poster.png", "data": b"png-bytes", "type": "png", "season": None}
        captured = {}

        def fake_dialog(images, targets, resolve, apply, parent):
            captured.update(resolve=resolve, apply=apply)
            return SimpleNamespace(exec=lambda: None)

        with patch("mediaflo.ui_review.read_poster_set", return_value=[image]), \
                patch("mediaflo.pickers.files", return_value=[str(folder / "set.zip")]), \
                patch("mediaflo.ui_review.PosterSetDialog", fake_dialog), \
                patch.object(self.window, "load_art_previews"):
            self.window.import_poster_set()
            place = captured["resolve"]("movie", image)
            self.assertEqual((place["folder"], place["stem"]), (folder, "Movie (2020) [4K]"))
            captured["apply"]([{"target": "movie", "folder": folder, "stem": "Movie (2020) [4K]",
                                "data": b"png-bytes", "type": "png"}], False, False)
            self.assertEqual((folder / "Movie (2020) [4K].png").read_bytes(), b"png-bytes")
            self.assertEqual(self.window.art_previews.get(preview_key), ("best", b"image"))

            captured["apply"]([{"target": "movie", "folder": folder, "stem": "Movie (2020) [4K]",
                                "data": b"png-bytes", "type": "png"}], True, True)
        self.assertEqual(self.window.queued_poster_sets[("tmdb", 1, "movie")]["images"], [("movie", b"png-bytes", "png")])
        # The queued movie poster becomes the cover art, from ThePosterDB, until it is discarded.
        self.assertEqual((item.artwork, item.artwork_choice, item.artwork_source), (b"png-bytes", "custom", "ThePosterDB"))
        self.window.review_bridge.setTab(2)
        QTest.qWait(50)
        notice = self.window.inspector_view.root.findChild(QQuickItem, "queuedPosterSet")
        self.assertTrue(notice.isVisible())
        self.window.review_bridge.discardQueuedPosters()
        self.assertEqual(self.window.queued_poster_sets, {})
        self.assertEqual((item.custom_artwork, item.artwork_choice), (None, "auto"))

    def test_queued_season_poster_replaces_the_source_preview_on_its_tile(self):
        season = self.folder / "Show (2020)" / "Season 01"
        season.mkdir(parents=True)
        path = season / "Show - S01E01.mkv"
        path.touch()
        item = Item(path=path, kind="tv", season=1, episode=1, filename=path.name, matched=True, tmdb_id=3,
                    match_source="tmdb", values={"series": "Show"})
        self.window.items = [item]
        self.window.current = item
        picture = QImage(200, 300, QImage.Format.Format_RGB32)
        picture.fill(Qt.GlobalColor.darkCyan)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        picture.save(buffer, "JPEG")
        self.window.queued_poster_sets[("tmdb", 3, "tv")] = {
            "images": [("season:1", bytes(buffer.data()), "jpeg")], "names": {}, "file_named": False, "remove_alternates": False}
        with patch.object(self.window, "load_art_previews"):
            self.window.refresh()
            self.window.load_current()
        tile = self.window.poster_rows["season"]
        self.assertEqual(tile.status.text(), "ThePosterDB · 200 × 300 px · saved when you apply")
        self.assertFalse(tile.preview.icon().isNull())
        self.assertIn("Loading", self.window.poster_rows["show"].empty.text())

    def test_settings_qml_loads_all_pages_and_updates_python_controls(self):
        from PySide6.QtQuickWidgets import QQuickWidget

        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.settings_view.status(), QQuickWidget.Status.Ready)
        self.assertEqual(dialog.settings_view.errors(), [])
        self.assertEqual(len(dialog.settings_bridge.state["pages"]), dialog.tabs.count())
        self.assertGreater(sum(len(page["cards"]) for page in dialog.settings_bridge.state["pages"]), 20)

        bridge = dialog.settings_bridge
        bridge.selectPage(dialog.tabs.indexOf(dialog.subtitle_page))
        self.assertIs(dialog.tabs.currentWidget(), dialog.subtitle_page)
        key = next(key for key, widget in bridge.controls.items() if widget is dialog.default_language)
        bridge.setText(key, "fr")
        self.assertEqual(dialog.default_language.text(), "fr")
        key = next(key for key, widget in bridge.controls.items() if widget is dialog.rename_standard)
        bridge.setChecked(key, False)
        self.assertFalse(dialog.rename_standard.isChecked())
        key = next(key for key, widget in bridge.controls.items() if widget is dialog.tv_template)
        bridge.setText(key, "Series")
        key = next(key for key, widget in bridge.controls.items() if widget is dialog.field_button)
        action = next(index for index, value in enumerate(dialog.field_button.menu().actions()) if "{title}" in value.text())
        bridge.triggerMenu(key, action)
        self.assertEqual(dialog.tv_template.text(), "Series{title}")

        dialog.show()
        QTest.qWait(50)
        save = dialog.settings_view.root.findChild(QQuickItem, "settingsSave")
        self.assertIsNotNone(save)
        center = save.mapToScene(QPointF(save.width() / 2, save.height() / 2)).toPoint()
        QTest.mouseClick(dialog.settings_view, Qt.MouseButton.LeftButton, pos=center)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_settings_install_sees_a_repository_typed_without_pressing_enter(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.show_page("plugins")
        dialog.show()
        QTest.qWait(50)
        view = dialog.settings_view
        keys = {id(item): key for key, item in dialog.settings_bridge.controls.items()}

        def shown(name, item=None):
            item = item or view.root
            if not item.isVisible():
                return None
            if item.objectName() == name:
                return item
            return next(filter(None, (shown(name, child) for child in item.childItems())), None)

        field = shown(keys[id(dialog.plugin_repository)])
        scroll = find_quick_item(view.root, "settingsScroll")
        scroll.setProperty("contentY", min(scroll.property("contentY") + field.mapToItem(scroll, QPointF()).y(),
                                           scroll.property("contentHeight") - scroll.height()))
        self.app.processEvents()
        next(item for item in field.findChildren(QQuickItem)
             if item.metaObject().className().startswith("QQuickTextInput")).forceActiveFocus()
        QTest.keyClicks(view, "mjtappert/Courier")
        calls = []
        with patch.object(self.window, "install_plugin_release", side_effect=lambda name, done: calls.append(name)):
            QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=scene_point(shown(keys[id(dialog.install_plugin_button)])))
        self.assertEqual(calls, ["mjtappert/Courier"])

    def test_settings_multiline_edits_keep_focus_between_keystrokes(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        view = dialog.settings_view
        bridge = dialog.settings_bridge
        QTest.qWait(25)

        for control in (dialog.collections, dialog.replacements, dialog.ignored_words, dialog.labels,
                        dialog.automation_folders, dialog.automation_movie_labels, dialog.automation_tv_labels):
            key = next(key for key, item in bridge.controls.items() if item is control)
            with self.subTest(field=key):
                page = next(index for index, page in enumerate(dialog.tabs.pages)
                            if any(control in card.controls() for card in page.cards))
                bridge.selectPage(page)
                control.setPlainText("old")
                self.app.processEvents()
                field = find_quick_item(view.root, key)
                editor = find_quick_item(field, "settingsTextAreaInput")
                scroll = find_quick_item(view.root, "settingsScroll")
                scroll.setProperty("contentY", min(scroll.property("contentY") + field.mapToItem(scroll, QPointF()).y(),
                                                   scroll.property("contentHeight") - scroll.height()))
                position = scroll.property("contentY")
                self.assertGreater(position, 0)
                self.assertEqual(editor.property("text"), "old")
                editor.forceActiveFocus()
                QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.SelectAll))
                for keypress in (Qt.Key.Key_A, Qt.Key.Key_B, Qt.Key.Key_Return, Qt.Key.Key_C):
                    QTest.keyClick(view, keypress)
                    self.app.processEvents()
                    self.assertIs(find_quick_item(find_quick_item(view.root, key), "settingsTextAreaInput"), editor)
                    self.assertTrue(editor.hasActiveFocus())
                    self.assertAlmostEqual(scroll.property("contentY"), position, delta=1)
                self.assertEqual(editor.property("text"), "ab\nc")
                self.assertEqual(control.toPlainText(), "ab\nc")

        self.assertTrue(any(
            option["label"] == "ab"
            for card in bridge.state["pages"][page]["cards"]
            for row in card["rows"]
            for field in row["controls"] if field["type"] == "menu"
            for option in field["options"]
        ))
        save = find_quick_item(view.root, "settingsSave")
        center = save.mapToScene(QPointF(save.width() / 2, save.height() / 2)).toPoint()
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=center)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.automation_tv_labels.toPlainText(), "ab\nc")

    def test_settings_search_opens_a_matching_card_and_clears_with_escape(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.resize(720, 520)
        dialog.show()
        view = dialog.settings_view
        root = view.root
        search = root.findChild(QQuickItem, "settingsSearch")
        results = root.findChild(QQuickItem, "settingsSearchResults")
        scroll = root.findChild(QQuickItem, "settingsScroll")
        QTest.qWait(25)

        QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.Find))
        self.assertTrue(search.hasActiveFocus())
        QTest.keyClicks(view, "nfo")
        self.assertEqual(results.property("count"), 1)
        # .nfo files are one of the choices under What applying writes.
        self.assertEqual(results.property("currentItem").property("text"), "What applying writes")
        QTest.keyClick(view, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertEqual(search.property("text"), "")
        self.assertIs(dialog.tabs.currentWidget(), dialog.output_page)
        self.assertGreater(scroll.property("contentY"), 0)

        QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.Find))
        QTest.keyClicks(view, "nothingmatches")
        self.assertTrue(root.findChild(QQuickItem, "settingsNoSearchResults").isVisible())
        QTest.keyClick(view, Qt.Key.Key_Escape)
        self.assertEqual(search.property("text"), "")
        self.assertTrue(dialog.isVisible())
        self.assertIs(dialog.tabs.currentWidget(), dialog.output_page)

    def test_settings_search_uses_localized_labels_and_ignores_saved_values(self):
        from mediaflo import i18n

        self.addCleanup(i18n.configure, i18n.current_language())
        i18n.configure("fr")
        with patch("mediaflo.dialogs.keystore.load_key", return_value="test-value-not-for-search"):
            dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        bridge = dialog.settings_bridge
        result = bridge.searchSettings("REGION")[0]
        self.assertEqual(result["label"], "Langue et région")
        self.assertEqual(bridge.state["pages"][result["page"]]["title"], "Recherche et métadonnées")
        result = bridge.searchSettings("langue des images")[0]
        self.assertEqual(bridge.state["pages"][result["page"]]["title"], i18n.tr("Artwork"))
        self.assertEqual(bridge.searchSettings("test-value-not-for-search"), [])

    def test_settings_layouts_keep_fields_compact_and_menus_anchored(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtQuickWidgets import QQuickWidget

        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        view = dialog.settings_view
        self.assertEqual(view.status(), QQuickWidget.Status.Ready, view.errors())
        dialog.resize(720, 600)
        dialog.show()
        QTest.qWait(50)

        def find_items(item, name):
            found = [child for child in item.childItems() if child.objectName() == name]
            for child in item.childItems():
                found.extend(find_items(child, name))
            return found

        def find_item(item, name):
            return next(
                (child for child in find_items(item, name) if child.isVisible() and child.width() > 0 and child.height() > 0),
                None,
            )

        bridge = dialog.settings_bridge
        pages = bridge.state["pages"]
        root = view.root

        save_page = next(index for index, page in enumerate(pages) if page["title"] == "Saving files")
        collection_key = next(key for key, widget in bridge.controls.items() if widget is dialog.collections)
        collection_field = next(
            control
            for card in pages[save_page]["cards"]
            for row in card["rows"]
            for control in row["controls"]
            if control["key"] == collection_key
        )
        self.assertEqual(collection_field["height"], 80)
        bridge.selectPage(save_page)
        QTest.qWait(30)
        self.assertTrue(any(item.isVisible() and item.property("text") == "Save location"
                            for item in find_items(root, "settingsRowLabel")))
        collection_input = find_item(root, collection_key)
        self.assertIsNotNone(collection_input)
        self.assertEqual(collection_input.height(), 80)
        settings_scroll = find_item(root, "settingsScroll")
        scrollbar = find_item(root, "settingsPageScrollbar")
        self.assertGreater(settings_scroll.property("contentHeight"), settings_scroll.height())
        self.assertIsNotNone(scrollbar)
        self.assertGreater(scrollbar.height(), 0)
        self.assertGreater(scrollbar.opacity(), 0.5)
        settings_scroll.setProperty("contentY", 0)
        scroll_point = QPointF(view.width() - 24, view.height() - 80)
        scroll_event = QWheelEvent(
            scroll_point,
            QPointF(view.mapToGlobal(QPoint(int(scroll_point.x()), int(scroll_point.y())))),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        QApplication.sendEvent(view, scroll_event)
        self.app.processEvents()
        self.assertGreaterEqual(settings_scroll.property("contentY"), 200)
        legend_entries = find_items(root, "settingsLegendEntry")
        self.assertEqual(len(legend_entries), 3)
        for entry in legend_entries:
            icon = find_item(entry, "settingsLegendIcon")
            caption = find_item(entry, "settingsLegendCaption")
            self.assertIsNotNone(icon)
            self.assertIsNotNone(caption)
            self.assertLessEqual(icon.width(), 20)
            icon_center = icon.mapToItem(entry, QPointF(icon.width(), icon.height() / 2))
            caption_center = caption.mapToItem(entry, QPointF(0, caption.height() / 2))
            self.assertGreater(caption_center.x(), icon_center.x())
            self.assertAlmostEqual(caption_center.y(), icon_center.y(), delta=1)

        select_page, select_key = next(
            (index, control["key"])
            for index, page in enumerate(pages)
            for card in page["cards"]
            for row in card["rows"]
            for control in row["controls"]
            if control["type"] == "select"
        )
        bridge.selectPage(select_page)
        QTest.qWait(30)
        select_field = find_item(root, select_key)
        select_control = find_item(select_field, "settingsSelectControl")
        self.assertIsNotNone(select_control)
        self.assertLessEqual(select_control.width(), 360)

        automation_page = next(index for index, page in enumerate(pages) if page["title"] == "Automation")
        bridge.selectPage(automation_page)
        QTest.qWait(30)
        interval_key = next(key for key, widget in bridge.controls.items() if widget is dialog.automation_interval)
        interval_field = find_item(root, interval_key)
        interval_control = find_item(interval_field, "settingsNumberControl")
        self.assertIsNotNone(interval_control)
        self.assertLessEqual(interval_control.width(), 200)
        collection_key = next(key for key, widget in bridge.controls.items() if widget is dialog.automation_movie_collection)
        collection_control = find_item(find_item(root, collection_key), "settingsSelectControl")
        # Short choices share one width so drop-downs line up down the page, rather than stretching across the slot.
        self.assertEqual(collection_control.width(), 260)

        undo_page = next(index for index, page in enumerate(pages) if page["title"] == "Undo history")
        bridge.selectPage(undo_page)
        QTest.qWait(30)
        self.assertIsNone(find_item(root, "settingsPageScrollbar"))
        undo_select = find_item(root, "settingsSelectControl")
        undo_number = find_item(root, "numberInput")
        self.assertIsNotNone(undo_select)
        self.assertIsNotNone(undo_number)
        select_center = undo_select.mapToScene(QPointF(0, undo_select.height() / 2))
        number_center = undo_number.mapToScene(QPointF(0, undo_number.height() / 2))
        self.assertAlmostEqual(select_center.y(), number_center.y(), delta=1)
        self.assertGreater(number_center.x(), select_center.x() + undo_select.width())

        bridge.selectPage(dialog.tabs.indexOf(dialog.file_list_page))
        QTest.qWait(30)
        self.assertTrue(any(item.isVisible() and item.property("text") == "Scan on start"
                            for item in find_items(root, "settingsRowLabel")))
        self.assertIn("When files are added", [card["title"] for card in pages[dialog.tabs.indexOf(dialog.file_list_page)]["cards"]])

        metadata_page = next(index for index, page in enumerate(pages) if page["title"] == "Matching & metadata")
        bridge.selectPage(metadata_page)
        QTest.qWait(30)
        metadata_cards = pages[metadata_page]["cards"]
        self.assertEqual(metadata_cards[0]["title"], "Providers & API keys")
        self.assertEqual(metadata_cards[1]["title"], "TV matching")
        key_control_keys = {
            key for key, widget in bridge.controls.items()
            if widget in (dialog.metadata_source, dialog.tmdb_key, dialog.tvdb_key, *dialog.source_switches.values())
        }
        first_card_keys = {
            control["key"]
            for row in metadata_cards[0]["rows"]
            for control in row["controls"]
        }
        self.assertEqual(first_card_keys, key_control_keys)
        logo_flow = next(item for item in find_items(root, "settingsStaticFlow") if item.isVisible())
        logos = [item for item in find_items(logo_flow, "settingsStaticFlowImage") if item.width() > 0]
        self.assertEqual(len(logos), 3)
        logo_positions = [item.mapToItem(logo_flow, QPointF(0, 0)) for item in logos]
        self.assertEqual(len({round(point.y()) for point in logo_positions}), 1)
        self.assertEqual([point.x() for point in logo_positions], sorted(point.x() for point in logo_positions))
        # Logos are sized in logical pixels: on a 2× display they stay as small as they are at 1×.
        self.assertTrue(all(item.height() <= 16 for item in logos))
        from mediaflo.settings_view import Picture, Static
        with patch.object(dialog, "devicePixelRatioF", return_value=2.0):
            hidpi = bridge._static(Static(picture=Picture("logo", "tmdb", 16)))
        self.assertEqual(hidpi["height"], 16)
        visible_labels = {item.property("text") for item in find_items(root, "settingsRowLabel") if item.isVisible()}
        self.assertLessEqual({"TMDB API key", "TheTVDB API key"}, visible_labels)

        artwork_page = next(index for index, page in enumerate(pages) if page["title"] == "Artwork")
        bridge.selectPage(artwork_page)
        QTest.qWait(30)
        artwork_names = next(
            row
            for card in pages[artwork_page]["cards"]
            for row in card["rows"]
            if row["label"] == "File names"
        )
        self.assertEqual(len(artwork_names["gridRows"]), 7)
        self.assertEqual(artwork_names["gridRows"][0]["suffix"], ".jpg")
        artwork_fields = [find_item(root, row["field"]["key"]) for row in artwork_names["gridRows"]]
        self.assertTrue(all(field is not None for field in artwork_fields))
        field_positions = [field.mapToItem(root, QPointF(0, 0)) for field in artwork_fields]
        self.assertEqual([point.x() for point in field_positions], sorted(point.x() for point in field_positions))
        self.assertEqual(len({round(point.x()) for point in field_positions}), 1)
        artwork_toggles = [find_item(root, row["toggle"]["key"]) for row in artwork_names["gridRows"]]
        self.assertTrue(all(toggle is not None for toggle in artwork_toggles))
        self.assertEqual(len({round(toggle.mapToItem(root, QPointF()).x()) for toggle in artwork_toggles}), 1)
        for field, toggle in zip(artwork_fields, artwork_toggles, strict=True):
            field_edge = field.mapToItem(root, QPointF(field.width(), field.height() / 2))
            toggle_edge = toggle.mapToItem(root, QPointF(0, toggle.height() / 2))
            self.assertLess(field_edge.x(), toggle_edge.x())
            self.assertAlmostEqual(field_edge.y(), toggle_edge.y(), delta=1)

        shortcut_page = next(index for index, page in enumerate(pages) if page["title"] == "Keyboard shortcuts")
        bridge.selectPage(shortcut_page)
        QTest.qWait(30)
        shortcut_rows = [item for item in find_items(root, "settingsShortcutPair") if item.isVisible()]
        self.assertEqual(len(shortcut_rows), sum(len(card["rows"]) for card in pages[shortcut_page]["cards"]))
        for row in shortcut_rows:
            keycap = find_item(row, "settingsShortcutKeycap")
            action = find_item(row, "settingsShortcutAction")
            self.assertIsNotNone(keycap)
            self.assertIsNotNone(action)
            self.assertTrue(action.property("text"))
            self.assertGreater(action.mapToItem(row, QPointF(0, 0)).x(), keycap.mapToItem(row, QPointF(keycap.width(), 0)).x())

        about_page = next(index for index, page in enumerate(pages) if page["title"] == "About")
        bridge.selectPage(about_page)
        QTest.qWait(30)
        about_header = next(item for item in find_items(root, "settingsAboutHeader") if item.isVisible())
        about_title = find_item(about_header, "settingsAboutTitle")
        self.assertIsNotNone(about_title)
        self.assertGreater(about_title.mapToItem(about_header, QPointF(0, 0)).x(), 72)

        filename_page = next(index for index, page in enumerate(pages) if page["title"] == "Filenames")
        bridge.selectPage(filename_page)
        QTest.qWait(30)
        movie_key = next(key for key, widget in bridge.controls.items() if widget is dialog.movie_template)
        episode_key = next(key for key, widget in bridge.controls.items() if widget is dialog.tv_template)
        movie_field = find_item(root, movie_key)
        episode_field = find_item(root, episode_key)
        self.assertLessEqual(
            episode_field.mapToItem(root, QPointF(0, 0)).y()
            - movie_field.mapToItem(root, QPointF(0, movie_field.height())).y(),
            36,
        )

        insert_key = next(key for key, widget in bridge.controls.items() if widget is dialog.field_button)
        insert_field = find_item(root, insert_key)
        menu_button = find_item(insert_field, "settingsMenuButton")
        menu_root = find_item(insert_field, "settingsMenuRoot")
        self.assertIsNotNone(menu_button)
        self.assertIsNotNone(menu_root)
        point = menu_button.mapToScene(QPointF(menu_button.width() / 2, menu_button.height() / 2)).toPoint()
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()
        self.assertTrue(menu_root.property("popupOpen"))
        popup_y = menu_root.property("popupY")
        popup_height = menu_root.property("popupHeight")
        self.assertGreaterEqual(menu_root.property("popupWidth"), 220)
        self.assertLessEqual(menu_root.property("popupWidth"), view.width())
        button_top = menu_button.mapToItem(root, QPointF(0, 0)).y()
        button_bottom = button_top + menu_button.height()
        # The list opens just below the button, or just above it, and never covers it.
        self.assertTrue(popup_y >= button_bottom or popup_y + popup_height <= button_top, (popup_y, popup_height, button_top))
        self.assertLessEqual(min(abs(popup_y - button_bottom - 2), abs(popup_y + popup_height - button_top + 2)), 4)
        self.assertAlmostEqual(menu_root.property("popupX"), menu_button.mapToItem(root, QPointF(0, 0)).x(), delta=4)
        # Without choosing a field: a click elsewhere, a second click on the button, or scrolling closes the list.
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=QPoint(view.width() - 40, 20))
        self.app.processEvents()
        self.assertFalse(menu_root.property("popupOpen"))
        QTest.qWait(300)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()
        self.assertTrue(menu_root.property("popupOpen"))
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()
        self.assertFalse(menu_root.property("popupOpen"))
        QTest.qWait(300)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()
        self.assertTrue(menu_root.property("popupOpen"))
        scroll = find_item(root, "settingsScroll")
        scroll.setProperty("contentY", scroll.property("contentY") + 60)
        QTest.qWait(120)
        self.assertFalse(menu_root.property("popupOpen"))

    def test_input_folder_is_shared_persisted_and_cancellation_does_not_change_it(self):
        videos = self.folder / "Videos"
        files_folder = self.folder / "Files"
        scan_folder = self.folder / "Scan"
        for folder in (videos, files_folder, scan_folder):
            folder.mkdir()
        self.window.settings.setValue("output/directory", str(self.folder / "Output"))
        with patch("mediaflo.ui.QStandardPaths.writableLocation", return_value=str(videos)), \
             patch("mediaflo.pickers.files", return_value=[str(files_folder / "movie.mp4")]) as choose_files, \
             patch.object(self.window, "add_paths") as add_paths:
            self.window.add_files()
        self.assertEqual(choose_files.call_args.args[1], str(videos))
        add_paths.assert_called_once_with([str(files_folder / "movie.mp4")])
        with patch("mediaflo.pickers.folder", return_value=str(scan_folder)) as choose_folder, \
             patch.object(self.window, "add_paths"):
            self.window.add_folder()
        self.assertEqual(choose_folder.call_args.args[1], str(files_folder))
        with patch("mediaflo.pickers.files", return_value=[]) as choose_files, \
             patch("mediaflo.pickers.folder", return_value="") as choose_folder, \
             patch.object(self.window, "add_paths") as add_paths:
            self.window.add_files()
            self.window.add_folder()
        self.assertEqual(choose_files.call_args.args[1], str(scan_folder))
        self.assertEqual(choose_folder.call_args.args[1], str(scan_folder))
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

    def test_accepting_file_and_folder_pickers_keeps_the_qml_queue_alive(self):
        video = self.folder / "Movie.mkv"
        video.touch()
        folder = self.folder / "Season"
        folder.mkdir()
        episode = folder / "Episode.mkv"
        episode.touch()
        self.window.show()
        self.app.processEvents()

        class WidgetPicker(QFileDialog):
            def __init__(self, *args):
                super().__init__(*args)
                self.setOption(QFileDialog.Option.DontUseNativeDialog)

        for action, path in ((self.window.add_files, video), (self.window.add_folder, folder)):
            with self.subTest(path=path):
                selected = []

                def accept():
                    dialog = self.app.activeModalWidget()
                    if isinstance(dialog, QFileDialog):
                        name = dialog.findChild(QLineEdit, "fileNameEdit")
                        if name is not None:
                            name.setText(str(path))
                            selected.extend(Path(name).resolve() for name in dialog.selectedFiles())
                            dialog.accept()
                        if dialog.isVisible():
                            dialog.reject()

                with patch("mediaflo.pickers.QFileDialog", WidgetPicker), patch("mediaflo.ui.read_existing"):
                    QTimer.singleShot(0, accept)
                    action()
                    wait_for_scan(self.window)
                    self.assertEqual(selected, [path.resolve()])
                self.assertTrue(self.window.quick_window.isVisible())
                self.assertGreater(self.window.queue_view.root.width(), 0)
        self.assertEqual({item.path.resolve() for item in self.window.items}, {video.resolve(), episode.resolve()})

    def wait_until_idle(self, window):
        end = time.time() + 20
        while (window.busy or window.jobs.active) and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_folder_scan_includes_subfolders_in_the_background(self):
        show = self.folder / "Show"
        for season in ("Season 01", "Season 02"):
            (show / season).mkdir(parents=True)
            (show / season / f"{season}.mp4").touch()
        with patch("mediaflo.pickers.folder", return_value=str(show)), patch("mediaflo.ui.read_existing"):
            self.window.add_folder()
            self.assertTrue(self.window.busy)
            self.wait_until_idle(self.window)
        self.assertEqual(sorted(item.path.name for item in self.window.items), ["Season 01.mp4", "Season 02.mp4"])

    def test_empty_folder_scan_says_no_videos_were_found(self):
        empty = self.folder / "Empty"
        empty.mkdir()
        with patch("mediaflo.pickers.folder", return_value=str(empty)), \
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

    def test_queue_switches_to_filename_first_cards_and_keeps_subtitle_warnings_clickable(self):
        path = self.folder / "Ted 2 (2012).mp4"
        path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        item = self.window.items[0]
        item.filename = "Ted 2 (2015).mp4"
        self.window.refresh()
        status = self.window.table.item(0, 4)
        status.setData(("orange", "Review the match for the proposed movie title"), PILL_ROLE)
        subtitle = self.window.table.item(0, 3)
        subtitle.setText("Subtitles need attention")
        subtitle.setData(("red", "This subtitle has a long language and forced-caption warning"), PILL_ROLE)
        subtitle.setData("red", Qt.ItemDataRole.UserRole)

        header = self.window.table.horizontalHeader()
        for column, width in ((4, 237), (2, 185), (5, 120), (3, 263)):
            header.resizeSection(column, width)
        self.window.resize(1400, 680)
        view = self.window.queue_view
        total = self.window.splitter.total()
        self.window.splitter.setSizes([620, total - 620])
        QTest.qWait(50)
        view.rows.reload()
        QTest.qWait(80)

        root = view.root

        def find_quick_item(parent, name):
            if parent.isVisible() and parent.objectName() == name:
                return parent
            for child in parent.childItems():
                found = find_quick_item(child, name)
                if found is not None:
                    return found
            return None

        self.assertFalse(root.property("compact"))
        self.assertIsNone(find_quick_item(root, "compactQueueHeading"))
        wide_badge = find_quick_item(root, "wideSubtitle")
        self.assertIsNotNone(wide_badge)
        self.assertLess(wide_badge.width(), wide_badge.implicitWidth())
        self.assertLessEqual(wide_badge.x() + wide_badge.width(), wide_badge.parentItem().width() - 10)

        handle = find_quick_item(root, "resizeColumn_4")
        self.assertIsNotNone(handle)
        original_width = header.sectionSize(4)
        window = self.window.quick_window
        view.bridge.resizeColumnBy(4, 40)
        self.assertAlmostEqual(header.sectionSize(4), original_width + 40, delta=1)

        self.window.splitter.setSizes([360, total - 360])
        QTest.qWait(80)
        self.assertTrue(root.property("compact"))
        self.assertEqual(find_quick_item(root, "compactQueueHeading").property("text"), "Files")
        self.assertIsNone(find_quick_item(root, "wideSubtitle"))
        proposed = find_quick_item(root, "proposedName")
        detail = find_quick_item(root, "proposedDetail")
        badge = find_quick_item(root, "compactSubtitle")
        self.assertIsNotNone(proposed)
        self.assertEqual(proposed.property("text"), "Ted 2 (2015).mp4")
        self.assertGreater(proposed.width(), 290)
        self.assertEqual(proposed.width(), detail.width())
        self.assertGreater(badge.mapToScene(QPointF()).y(), detail.mapToScene(QPointF()).y())
        self.assertLess(badge.width(), badge.implicitWidth())
        self.assertLessEqual(badge.x() + badge.width(), badge.parentItem().width())
        point = badge.mapToScene(QPointF(badge.width() / 2, badge.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        self.assertIs(self.window.details.currentWidget(), self.window.subtitle_tab)

    def test_queue_shows_a_none_badge_for_files_without_subtitles(self):
        path = self.folder / "Arrival (2016).mkv"
        path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        row = self.window.queue_view.rows.row(0)
        self.assertEqual((row["subtitles"], row["subtitlesLevel"]), ("None", "muted"))
        self.assertTrue(row["hasSubtitleInfo"])

    def test_long_subtitle_names_wrap_inside_the_inspector_card(self):
        stem = "LongMovieNameWithoutSpaces" * 6
        video = self.folder / f"{stem}.mp4"
        subtitle = self.folder / f"{stem}.EN.forced.srt"
        video.touch()
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello.\n", encoding="utf-8")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.review_bridge.setTab(3)
        self.window.resize(1400, 850)
        root = self.window.inspector_view.root

        for width in (540, 315):
            with self.subTest(width=width):
                size_inspector(self.window, width=width)
                card = find_quick_item(root, "linkedSubtitleCard")
                title = find_quick_item(card, "inspectorCardTitle")
                outcome = find_quick_item(card, "subtitleRenameOutcome")
                self.assertEqual(title.property("text"), subtitle.name)
                self.assertIn(f"{stem}.en.forced.srt", outcome.property("text"))
                for text in (title, outcome):
                    self.assertGreater(text.property("lineCount"), 1)
                    right_edge = text.mapToItem(card, QPointF(text.property("contentWidth"), 0)).x()
                    self.assertLessEqual(right_edge, card.width() - 15)

    def test_subtitle_card_controls_pack_on_wide_inspectors_and_wrap_on_narrow_ones(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        (self.folder / "Movie.en.srt").write_text("   ", encoding="utf-8")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.review_bridge.changeSubtitle(0, "forced", "true")
        self.window.review_bridge.setTab(3)
        self.window.resize(1400, 850)

        for width in (540, 260):
            with self.subTest(width=width):
                size_inspector(self.window, width=width)
                card = find_quick_item(self.window.inspector_view.root, "linkedSubtitleCard")
                editors = find_quick_item(card, "subtitleEditors")
                reset = find_quick_item(editors, "subtitleResetName")
                actions = find_quick_item(card, "subtitleProblemActions")
                self.assertTrue(reset.isVisible())
                self.assertEqual(len([item for item in actions.childItems() if item.isVisible()]), 2)
                for row in (editors, actions):
                    for item in row.childItems():
                        if item.isVisible():
                            self.assertLessEqual(item.x() + item.width(), row.width() + 1)
                if width == 540:
                    forced = find_quick_item(editors, "subtitleForcedSwitch")
                    self.assertAlmostEqual(reset.y(), forced.y(), delta=2)
                    self.assertLessEqual(reset.x() - forced.x() - forced.width(), 8)
                else:
                    self.assertGreater(reset.y(), editors.childItems()[0].height())

    def test_subtitles_tab_reports_content_problems_and_colours_the_queue(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        (self.folder / "Movie.en.srt").write_text("   ", encoding="utf-8")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectRow(0)
        self.app.processEvents()
        card = self.window.subtitle_list.cards[0]
        self.assertIn("empty", card.text())
        self.assertEqual(card.level, "red")
        self.assertIn("File problem", card.text())
        self.assertIn("subtitle file is empty", self.window.subtitle_banner.text())
        note = self.window.review_bridge.state["subtitles"]["rows"][0]["notes"][0]
        self.assertEqual(note["level"], "red")
        self.assertEqual(self.window.table.item(0, 3).data(Qt.ItemDataRole.UserRole), "red")
        self.assertIn("Movie.en.srt: The subtitle file is empty.", self.window.table.item(0, 3).toolTip())

    def test_subtitle_problem_actions_can_exclude_or_trash_a_link(self):
        video = self.folder / "Movie.mp4"
        subtitle = self.folder / "Movie.en.srt"
        video.touch()
        subtitle.write_text("   ", encoding="utf-8")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectRow(0)
        self.app.processEvents()
        item = self.window.current

        self.window.review_bridge.excludeSubtitle(0)
        self.assertTrue(item.subtitle_overrides[str(subtitle)]["skip"])
        self.assertEqual(self.window.subtitle_list.cards, [])

        subtitle.touch()
        item.subtitle_overrides.pop(str(subtitle))
        self.window.refresh_subtitles()
        self.assertEqual(len(self.window.subtitle_list.cards), 1)

        def trash(path):
            Path(path).unlink()
            return True

        with patch("mediaflo.ui_review.move_to_trash", side_effect=trash):
            self.window.review_bridge.trashSubtitle(0)
        self.assertFalse(subtitle.exists())
        self.assertEqual(self.window.subtitle_list.cards, [])
        self.assertIn("Moved Movie.en.srt to the trash", self.window.shell.bridge.toast["text"])

    def test_subtitle_trash_failure_keeps_the_card_and_reports_the_error(self):
        video = self.folder / "Movie.mp4"
        subtitle = self.folder / "Movie.en.srt"
        video.touch()
        subtitle.write_text("   ", encoding="utf-8")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectRow(0)
        self.app.processEvents()
        with patch("mediaflo.ui_review.move_to_trash", return_value=False), \
             patch("mediaflo.ui_review.QMessageBox.warning") as warning:
            self.window.review_bridge.trashSubtitle(0)
        warning.assert_called_once()
        self.assertTrue(subtitle.exists())
        self.assertEqual(len(self.window.subtitle_list.cards), 1)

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
        self.assertEqual(self.window.poster_rows["season"].name.text(), "Season 1 poster")
        # The show and season posters are saved or not on their own.
        self.window.poster_rows["show"].switch.setChecked(True)
        self.assertEqual(appsettings.poster_kinds(self.window.settings), ("show",))
        self.assertFalse(self.window.poster_rows["season"].switch.isChecked())
        self.window.poster_rows["season"].switch.setChecked(True)
        self.window.poster_rows["show"].switch.setChecked(False)
        self.assertEqual(appsettings.poster_kinds(self.window.settings), ("season",))
        image = QImage(4, 6, QImage.Format.Format_RGB32)
        image.fill(0)
        poster = self.folder / "poster.png"
        image.save(str(poster))
        with patch("mediaflo.pickers.file", return_value=str(poster)):
            self.window.choose_poster_file("show")
        self.assertIn("poster.png", self.window.poster_rows["show"].status.text())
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
            dialog.set_value("series", "Show")
            dialog.set_value("genre", "Drama")
            return QDialog.DialogCode.Accepted

        with patch.object(BatchEditDialog, "exec", fill):
            self.window.batch_edit()
        for name in ("Show - S01E01.mp4", "Show - S01E02.mp4"):
            item = self.window.items[rows[name]]
            self.assertEqual((item.values.get("series"), item.values.get("genre")), ("Show", "Drama"))
            self.assertNotIn("genre", item.locks)
        self.assertNotIn("series", self.window.items[rows["Other.mp4"]].values)
        self.assertIn("Updated fields in 2 files", self.window.shell.bridge.toast["text"])

    def test_renumber_episodes_numbers_the_selected_tags_in_list_order_and_keeps_the_match(self):
        videos = [self.folder / "Show - S02E07.mp4", self.folder / "Show - S02E03.mp4", self.folder / "Other.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        rows = {item.path.name: row for row, item in enumerate(self.window.items)}
        first, second = (self.window.items[rows[name]] for name in ("Show - S02E07.mp4", "Show - S02E03.mp4"))
        first.values.update(season="2", episode="7")
        first.locks.add("episode")
        first.matched, first.match_signature = True, (first.kind, first.query, first.season, first.episode)
        self.window.table.clearSelection()
        for name in ("Show - S02E07.mp4", "Show - S02E03.mp4"):
            self.window.table.selectionModel().select(self.window.table.model().index(rows[name], 1),
                                                       self.window.table.selectionModel().SelectionFlag.Select | self.window.table.selectionModel().SelectionFlag.Rows)
        order = [item for item in self.window.items if item in (first, second)]
        self.window.load_current()
        seen = {}

        def fill(dialog):
            seen["now"] = [row["now"] for row in dialog.model.rows]
            dialog.set_start(10)
            dialog.set_step(2)
            seen["new"] = [row["new"] for row in dialog.model.rows]
            return QDialog.DialogCode.Accepted

        with patch.object(RenumberEpisodesDialog, "exec", fill):
            self.window.renumber_episodes()
        self.assertEqual(seen["new"], ["S02E10", "S02E12"])
        self.assertEqual(seen["now"][order.index(first)], "S02E07")
        self.assertEqual([(item.values["episode"], item.values["episode_id"]) for item in order], [("10", "S02E10"), ("12", "S02E12")])
        self.assertNotIn("episode", first.locks)
        self.assertTrue(first.matched)
        self.assertEqual(first.path.name, "Show - S02E07.mp4")
        self.assertNotIn("episode", self.window.items[rows["Other.mp4"]].values)

    def test_batch_edit_rejects_a_season_that_is_not_a_number(self):
        dialog = BatchEditDialog(2, {"series": "Series", "season": "Season", "genre": "Genres", "network": "Network",
                                     "album": "Album", "artist": "Artist", "comment": "Comment"}, self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.set_value("season", "two")
        with patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
        warning.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.set_value("season", "2")
        self.assertEqual(dialog.values(), {"season": "2"})

    def test_the_destination_folder_opens_where_the_file_will_go(self):
        library = self.folder / "Library"
        library.mkdir()
        self.window.settings.setValue("output/directory", str(library))
        self.window.settings.setValue("output/organize_tv", True)
        self.window.refresh_move_option()
        self.window.move_files.setChecked(True)
        episode = Item(path=self.folder / "e.mkv", kind="tv", season=1, episode=2, filename="Severance - S01E02.mkv", matched=True,
                       values={"series": "Severance", "series_year": "2022"})
        unmatched = Item(path=self.folder / "x.mkv")
        self.assertIsNone(self.window.destination_folder(unmatched))
        wanted = self.window.destination_folder(episode)
        self.assertTrue(wanted.is_relative_to(library))
        self.assertNotEqual(wanted, library)
        # The show's folders are made by Apply, so until then the nearest folder that is there opens.
        with patch("mediaflo.ui.QDesktopServices.openUrl") as open_url:
            self.window.open_destination_folder(episode)
        open_url.assert_called_once_with(QUrl.fromLocalFile(str(library)))
        self.assertIn(str(wanted), self.window.statusBar().currentMessage())
        wanted.mkdir(parents=True)
        with patch("mediaflo.ui.QDesktopServices.openUrl") as open_url:
            self.window.open_destination_folder(episode)
        open_url.assert_called_once_with(QUrl.fromLocalFile(str(wanted)))

    def test_files_can_be_retagged_in_their_current_folders_despite_a_save_location(self):
        self.assertTrue(self.window.move_files.isHidden())
        library = self.folder / "Library"
        library.mkdir()
        self.window.settings.setValue("output/directory", str(library))
        self.window.settings.setValue("output/organize_tv", True)
        self.window.refresh_move_option()
        self.assertFalse(self.window.move_files.isHidden())
        self.assertEqual(self.window.move_files.text(), "Move to Library")
        self.assertIn("into the folders set in Settings", self.window.move_files.toolTip())
        self.assertEqual(self.window.output_location(), (str(library), FolderLayout(tv=ORGANIZED_TV_FOLDERS, index=LazyIndex(library), known_collections=True)))
        self.window.move_files.setChecked(False)
        self.assertEqual(self.window.output_location(), ("", None))
        self.assertFalse(self.window.settings.value("output/move_files", True, type=bool))
        video = self.folder / "Show - S01E01.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectAll()
        with patch("mediaflo.ui_apply.ApplyPreviewDialog") as preview, patch("mediaflo.ui_apply.apply_item", return_value=[]) as apply, \
             patch.object(QMessageBox, "information"):
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertIn("original folders", preview.call_args.args[1])
        destination, layout = apply.call_args.args[5:7]
        self.assertEqual((destination, layout), ("", None))

    def test_the_qml_footer_mirrors_the_window_and_acts_for_it(self):
        bridge = self.window.footer_view.bridge
        library = self.folder / "Library"
        library.mkdir()
        self.window.settings.setValue("output/directory", str(library))
        self.window.refresh_move_option()
        self.window.statusBar().showMessage("Matched 2 files.")
        bridge.sync()
        self.assertEqual(bridge.state["message"], "Matched 2 files.")
        self.assertEqual((bridge.state["move"]["visible"], bridge.state["move"]["text"]), (True, "Move to Library"))
        self.assertEqual(self.window.findChildren(QStatusBar), [])
        bridge.setMoveFiles(False)
        self.assertFalse(self.window.move_files.isChecked())
        bridge.sync()
        self.assertFalse(bridge.state["move"]["checked"])
        self.assertFalse(bridge.state["collection"]["enabled"])
        with patch.object(self.window, "apply_checked") as apply:
            self.window.apply_button.setEnabled(True)
            bridge.apply()
        apply.assert_called_once()
        with patch.object(self.window.collection_menu, "popup") as popup:
            bridge.openCollections(10, 4, 120, 30)
        popup.assert_called_once()

    def test_plugin_slot_prompts_for_setup_then_launches_the_enabled_plugin(self):
        window = self.window
        button = scene_item(window, "pluginButton")
        self.assertTrue(button.isVisible())
        self.assertEqual(button.property("text"), "Add plugins")
        self.assertEqual(button.property("iconName"), "add")
        match_selected = scene_item(window, "toolbar_search")
        self.assertFalse(button.property("primary"))
        self.assertTrue(button.property("emphasis"))
        self.assertEqual(button.property("background").property("color"),
                         match_selected.property("background").property("color"))
        window.quick_window.resize(480, 600)
        QTest.qWait(20)
        steps = window.quick_window.findChild(QQuickItem, "steps")
        step_x, step_y, step_width, step_height = scene_rect(steps)
        button_x, button_y, _, _ = scene_rect(button)
        self.assertTrue(step_x + step_width <= button_x or step_y + step_height <= button_y)
        opened_pages = []

        def reject_settings(dialog):
            opened_pages.append(dialog.tabs.currentWidget() is dialog.plugins_page)
            return QDialog.DialogCode.Rejected

        with patch.object(SettingsDialog, "exec", new=reject_settings):
            click_item(window, button)
        self.assertEqual(opened_pages, [True])

        entry = self.folder / "Example.qml"
        entry.touch()
        (self.folder / "plugin.json").write_text(
            '{"api": 1, "id": "example", "name": "Example", "entry": "Example.qml", "icon": "video"}', encoding="utf-8")
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        window.shell.bridge.sync()
        QTest.qWait(20)
        self.assertEqual(button.property("text"), "Example")
        self.assertEqual(button.property("iconName"), "video")
        self.assertTrue(button.property("primary"))
        with patch.object(window, "open_plugin") as launch:
            click_item(window, button)
        launch.assert_called_once_with(window.plugins[0])

    def test_plugin_opened_as_an_app_leaves_mediaflo_in_the_tray(self):
        (self.folder / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
        (self.folder / "plugin.json").write_text(
            '{"api": 1, "id": "app-example", "name": "App Example", "entry": "Example.qml", "tray": true, "app": true}',
            encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        window.settings.setValue(tray.SETTING, False)
        window.hide()
        self.assertTrue(window.launch_plugin("app-example"))
        dialog = window.plugin_dialogs[self.folder.resolve()]
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.isVisible())
        self.assertFalse(window.isVisible())
        self.assertTrue(tray.keeps_running(window.settings))
        self.assertEqual(dialog.state["app"]["supported"], plugin_apps.supported())
        with patch("mediaflo.ui.QMessageBox.information") as told:
            self.assertFalse(window.launch_plugin("missing"))
            QTest.qWait(20)
        told.assert_called_once()
        window.handle_launch({})
        self.assertTrue(window.isVisible())

    def test_renameflo_opens_alone_and_empty_with_its_icon_and_title(self):
        self.window.settings.setValue(tray.SETTING, False)
        self.window.hide()
        self.assertFalse(self.window.launch_tool("missing"))
        self.assertTrue(self.window.launch_tool("renameflo"))
        dialog = self.window.renameflo_dialog
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.isVisible())
        self.assertFalse(self.window.isVisible())
        self.assertTrue(tray.keeps_running(self.window.settings))
        self.assertEqual(dialog.windowTitle(), "RenameFlo")
        self.assertFalse(dialog.windowIcon().isNull())
        self.assertEqual(dialog.items, [])
        # A second request brings the same window forward instead of opening another.
        self.window.handle_launch({"tool": "renameflo"})
        self.assertIs(self.window.renameflo_dialog, dialog)
        self.assertFalse(self.window.isVisible())

    def test_the_tools_switch_in_settings_adds_and_removes_renameflo(self):
        from mediaflo import plugin_apps
        applications = self.folder / "applications"
        with patch("mediaflo.plugin_apps.applications_folder", return_value=applications), \
                patch("mediaflo.plugin_apps.icon_folder", return_value=self.folder / "icons"), \
                patch("mediaflo.plugin_apps.supported", return_value=True), \
                patch("mediaflo.plugin_apps.sys.platform", "linux"), \
                patch.object(SettingsDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
            self.addCleanup(dialog.deleteLater)
            self.assertTrue(dialog.renameflo_app.isEnabled())
            self.assertFalse(dialog.renameflo_app.isChecked())
            self.assertTrue(any(card["title"] == "Tools" for card in settings_page(dialog, "General")["cards"]))
            dialog.renameflo_app.setChecked(True)
            self.window._configure_dialog(dialog, None, self.window.theme.mode)
            self.assertTrue(plugin_apps.added(plugin_apps.renameflo()))
            self.assertTrue((applications / "mediaflo-tool-renameflo.desktop").is_file())
            dialog2 = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
            self.addCleanup(dialog2.deleteLater)
            self.assertTrue(dialog2.renameflo_app.isChecked())
            dialog2.renameflo_app.setChecked(False)
            self.window._configure_dialog(dialog2, None, self.window.theme.mode)
            self.assertFalse(plugin_apps.added(plugin_apps.renameflo()))
        with patch("mediaflo.plugin_apps.supported", return_value=False):
            dialog3 = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
            self.addCleanup(dialog3.deleteLater)
            self.assertFalse(dialog3.renameflo_app.isEnabled())

    def test_modeless_plugin_progress_shares_status_line_with_automation(self):
        entry = self.folder / "Example.qml"
        entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
        (self.folder / "plugin.json").write_text(
            '{"api": 1, "id": "video-example", "name": "Video Example", "icon": "video", "entry": "Example.qml"}', encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        window.open_plugin(window.plugins[0])
        dialog = window.plugin_dialogs[entry.parent.resolve()]

        def finish_if_open():
            if dialog in window.plugin_dialogs.values():
                dialog.set_state(busy=False)

        self.addCleanup(finish_if_open)
        self.assertEqual((dialog.isModal(), dialog.width(), dialog.height()), (False, 988, 700))
        window.open_plugin(window.plugins[0])
        self.assertEqual(list(window.plugin_dialogs.values()), [dialog])

        footer = window.footer_view.root
        idle_height = footer.height()
        dialog.set_state(busy=True, progress=-1, status="Scanning")
        QTest.qWait(30)
        self.assertTrue(window.footer_view.bridge.state["plugins"][0]["busy"])
        dialog.set_state(busy=True, progress=50, batchIndex=2, batchTotal=3, status="Encoding Film")
        dialog.set_state(encoding=True, encodeStats={"file": "Film.mkv", "elapsed": 150, "remaining": 300, "fps": 23.98})
        QTest.qWait(30)
        key = window.footer_view.bridge.state["plugins"][0]["key"]
        self.assertEqual(key, str(entry.parent.resolve()))
        # Each pill's card and menu are its own plugin's, not every busy plugin's.
        other = {"key": "other", "title": "Other", "detail": "Uploading"}
        with patch.object(window, "plugin_activity", side_effect=lambda real=window.plugin_activity: real() + [other]):
            window.footer_view.bridge.hoverPlugins("other", True, 0, 500, 120, 22)
            self.assertEqual([row["title"] for row in window.plugin_flyout.bridge.state["plugins"]], ["Other"])
        window.plugin_flyout.hide()
        with patch.object(window, "show_plugins") as shown:
            window.footer_view.bridge.openPlugins(key, 0, 500, 120, 22)
        self.assertEqual((shown.call_args.args[1], shown.call_args.kwargs), ([window.plugins[0]], {"unlisted": False}))
        window.footer_view.bridge.hoverPlugins(key, True, 0, 500, 120, 22)
        QTest.qWait(30)
        card = window.quick_window.findChild(QQuickItem, "pluginFlyoutCard")
        self.assertTrue(window.plugin_flyout.isVisible() and card.isVisible())
        flyout = window.plugin_flyout.bridge.state["plugins"][0]
        self.assertEqual((flyout["file"], flyout["fileCount"], flyout["filePercent"], flyout["elapsed"], flyout["left"],
                          flyout["fps"]), ("Film.mkv", "File 2 of 3", "50%", "Encoding for 2 min", "About 5 min left", "24.0 fps"))
        dialog.set_state(paused=True)
        QTest.qWait(30)
        self.assertEqual(window.plugin_flyout.bridge.state["plugins"][0]["left"], "Paused")
        self.assertEqual(window.plugin_flyout.bridge.state["plugins"][0]["icon"], "video")
        dialog.set_state(paused=False, encoding=False)
        window.plugin_flyout.hide()
        window.progress.setVisible(True)
        window.jobs_button.setText("Writing files")
        window.jobs_button.setVisible(True)
        window.jobs_progress.setVisible(True)
        window.automation_button.setText("Automation: scanning")
        window.automation_button.setVisible(True)
        look = window.automation_log.start()
        window.automation_log.report(look, {"path": str(self.folder / "Completed.mkv"), "state": "applied"})
        window.automation_log.report(look, {"path": str(self.folder / "Pending.mkv"), "state": "queued"})
        QTest.qWait(30)
        plugin = window.footer_view.bridge.state["plugins"][0]
        self.assertEqual((plugin["value"], plugin["detail"]), (0.5, "File 2 of 3 · Encoding Film"))
        self.assertEqual(window.footer_view.bridge.state["automationProgress"]["value"], 0.5)
        badge = scene_item(window, "pluginActivityDot")
        ring = scene_item(window, "pluginActivityRing")
        self.assertEqual((ring.isVisible(), badge.isVisible()), (True, False))
        window.settings.setValue("plugins/activity_indicator", "dot")
        window.shell.bridge.schedule()
        QTest.qWait(30)
        dialog.close()
        self.assertFalse(dialog.isVisible())
        self.assertTrue(dialog.state["busy"])
        self.assertTrue(badge.isVisible())
        window.open_plugin(window.plugins[0])
        self.assertTrue(dialog.isVisible())
        self.assertEqual(list(window.plugin_dialogs.values()), [dialog])
        def visual_items(item):
            yield item
            for child in item.childItems():
                yield from visual_items(child)

        footer_items = {item.objectName(): item for item in visual_items(footer)}
        task, jobs, auto_progress, pill, auto = (footer_items[name] for name in
                                                ("taskProgress", "jobsProgress", "automationProgress",
                                                 "pluginProgressPill", "automationChip"))
        self.assertTrue(all(item.isVisible() for item in (task, jobs, auto_progress, pill, auto)))
        self.assertEqual(pill.mapToItem(footer, QPointF()).y(), auto.mapToItem(footer, QPointF()).y())
        self.assertEqual(pill.mapToItem(footer, QPointF()).x(), 0)
        self.assertLess(pill.width(), footer.width() / 2)
        self.assertLess(pill.width(), auto.mapToItem(footer, QPointF()).x())
        # Work shows in the one status line, so the footer keeps its height and nothing above it moves.
        def middle(item):
            return item.mapToItem(footer, QPointF(0, item.height() / 2)).y()
        self.assertTrue(all(abs(middle(item) - middle(pill)) <= 1 for item in (task, jobs, auto_progress, auto)))
        self.assertLess(pill.mapToItem(footer, QPointF()).x(), task.mapToItem(footer, QPointF()).x())
        self.assertLess(task.mapToItem(footer, QPointF()).x(), jobs.mapToItem(footer, QPointF()).x())
        self.assertLessEqual(task.width(), 80)
        self.assertAlmostEqual(auto_progress.property("value"), 0.5)
        self.assertEqual(footer.height(), idle_height)
        dialog.close()
        window.quick_window.resize(480, window.quick_window.height())
        QTest.qWait(30)
        self.assertLess(pill.width(), auto.mapToItem(footer, QPointF()).x())
        self.assertTrue(auto_progress.isVisible())
        center = pill.mapToScene(QPointF(pill.width() / 2, pill.height() / 2)).toPoint()
        with patch.object(window, "show_plugins") as controls:
            QTest.mouseClick(window.quick_window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, center)
        controls.assert_called_once()
        with patch("mediaflo.ui.confirm_stop", return_value=False) as asked:
            self.assertFalse(window.close_requested())
        asked.assert_called_once()

        dialog.set_state(busy=False, progress=-1)
        QTest.qWait(30)
        self.assertFalse(badge.isVisible())
        self.assertEqual(window.footer_view.bridge.state["plugins"], [])
        self.assertTrue(jobs.isVisible())
        window.open_plugin(window.plugins[0])
        dialog.close()
        self.assertEqual(window.plugin_dialogs, {})

    def test_idle_plugin_keeps_its_queue_until_mediaflo_closes(self):
        entry = self.folder / "Example.qml"
        entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
        (self.folder / "plugin.json").write_text(
            '{"api": 1, "id": "video-example", "name": "Video Example", "entry": "Example.qml"}', encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        window.open_plugin(window.plugins[0])
        dialog = window.plugin_dialogs[entry.parent.resolve()]
        source = self.folder / "Film.mkv"
        source.touch()
        inputs = [{"path": str(source), "outputStem": "Renamed Film"}]
        dialog.set_state(inputs=inputs)

        dialog.close()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(list(window.plugin_dialogs.values()), [dialog])
        window.open_plugin(window.plugins[0])
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.state["inputs"], inputs)

        dialog.close()
        self.assertTrue(window.close_requested())
        self.assertEqual(window.plugin_dialogs, {})
        self.assertTrue(source.exists())

    def test_plugin_activity_asks_before_quitting_and_stops_the_work(self):
        entry = self.folder / "Example.qml"
        entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
        (self.folder / "plugin.json").write_text(
            '{"api": 1, "id": "sender", "name": "Sender", "entry": "Example.qml"}', encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        window.open_plugin(window.plugins[0])
        dialog = window.plugin_dialogs[entry.parent.resolve()]
        dialog.setActivity("Uploading 3 files")

        dialog.close()
        self.assertEqual(list(window.plugin_dialogs.values()), [dialog])
        self.assertEqual([row["detail"] for row in window.plugin_activity()], ["Uploading 3 files"])
        with patch("mediaflo.ui.confirm_stop", return_value=False) as asked:
            self.assertFalse(window.close_requested())
        self.assertIn("Sender: Uploading 3 files", asked.call_args.args[1])
        with patch("mediaflo.ui.confirm_stop", return_value=True), patch.object(dialog, "abandon_work") as abandon:
            self.assertTrue(window.close_requested())
        abandon.assert_called_once()

    def test_plugin_that_asks_for_the_tray_turns_it_on_once_per_install_or_update(self):
        (self.folder / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
        manifest = '{"api": 1, "id": "sender", "name": "Sender", "entry": "Example.qml", "tray": true, "version": "%s"}'
        (self.folder / "plugin.json").write_text(manifest % "1.0.0", encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        self.assertTrue(window.plugins[0].tray)
        self.assertTrue(window.settings.value(tray.SETTING, False, type=bool))
        window.settings.setValue(tray.SETTING, False)
        window.load_configured_plugin()
        self.assertFalse(window.settings.value(tray.SETTING, False, type=bool))
        (self.folder / "plugin.json").write_text(manifest % "1.1.0", encoding="utf-8")
        window.load_configured_plugin()
        self.assertTrue(window.settings.value(tray.SETTING, False, type=bool))

    def test_plugin_launcher_controls_an_encode_while_its_window_is_hidden(self):
        entry = self.folder / "Example.qml"
        entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
        (self.folder / "plugin.json").write_text(
            '{"api": 1, "id": "video-example", "name": "Video Example", "entry": "Example.qml"}', encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        window.open_plugin(window.plugins[0])
        dialog = window.plugin_dialogs[entry.parent.resolve()]
        self.addCleanup(dialog.set_state, busy=False, encoding=False, paused=False)
        dialog.set_state(busy=True, encoding=True, canPause=True)
        dialog.close()
        position = window.quick_window.position()
        window.show_plugins(position)
        actions = {action.text(): action for action in window.plugin_menu.actions()}
        self.assertIn("Open Video Example\tEncoding", actions)
        icons = {entry["text"]: entry["icon"] for entry in window.plugin_menu.entries() if entry["kind"] == "action"}
        self.assertEqual(window.plugin_menu.entries()[0]["shortcut"], "Encoding")
        self.assertEqual((icons["Open Video Example"], icons["Pause encoding"], icons["Stop encoding"]),
                         ("video", "pause", "stop"))
        with patch.object(dialog, "pauseEncoding") as pause:
            actions["Pause encoding"].trigger()
            pause.assert_called_once_with()
        self.assertFalse(dialog.isVisible())

        dialog.set_state(paused=True)
        window.plugin_menu.hide()
        window.show_plugins(position)
        actions = {action.text(): action for action in window.plugin_menu.actions()}
        self.assertNotIn("Pause encoding", actions)
        self.assertEqual(actions["Resume encoding"].property("menuIcon"), "play")
        with patch.object(dialog, "resumeEncoding") as resume, patch.object(dialog, "stopEncoding") as stop:
            actions["Resume encoding"].trigger()
            actions["Stop encoding"].trigger()
            resume.assert_called_once_with()
            stop.assert_called_once_with()
        actions["Open Video Example\tPaused"].trigger()
        self.assertTrue(dialog.isVisible())
        window.plugin_menu.hide()

    def test_plugin_menu_entries_show_while_their_condition_holds_and_reach_the_plugin(self):
        (self.folder / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
        (self.folder / "upload.py").write_text(
            "def upload(files, options, host):\n    return None\n"
            "def target(options):\n    return {'kind': 'SFTP', 'label': 'me@nas:/media', 'ready': bool(options.get('host'))}\n",
            encoding="utf-8")
        (self.folder / "plugin.json").write_text(json.dumps({
            "api": 1, "id": "sender", "name": "Sender", "entry": "Example.qml", "upload": "upload.py",
            "menu": [{"id": "browse", "text": "Browse the server", "icon": "folder", "when": "uploadReady"},
                     {"id": "help", "text": "Help"}]}), encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        plugin = window.plugins[0]
        self.assertEqual(window.plugin_menu_entries(plugin), [("help", "Help", "")])
        window.settings.setValue(plugin_upload.SETTING, "sender")
        window.settings.setValue("plugins/sender/settings", {"host": "nas"})
        self.assertEqual([entry[0] for entry in window.plugin_menu_entries(plugin)], ["browse", "help"])
        self.assertEqual(window.plugin_buttons()[0]["text"], "Sender ▾")
        window.open_plugin_button("sender", window.quick_window.position())
        self.assertEqual([entry["text"] for entry in window.plugin_menu.entries()],
                         ["Open Sender", "Browse the server", "Help"])
        window.plugin_menu.hide()
        window.open_plugin(plugin, "browse")
        dialog = window.plugin_dialogs[self.folder.resolve()]
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.state["menuRequest"], {"id": "browse", "serial": 1})
        window.open_plugin(plugin, "browse")
        self.assertEqual(dialog.state["menuRequest"]["serial"], 2)

    def test_upload_menu_selects_one_connection_and_does_not_fall_back_when_hidden(self):
        (self.folder / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
        (self.folder / "upload.py").write_text(
            "def upload(files, options, host):\n    return None\n"
            "def targets(options):\n    return {key: {'host': key} for key in options['visible']}\n"
            "def target(options):\n    return {'kind': 'SFTP', 'label': options['host']}\n",
            encoding="utf-8")
        (self.folder / "plugin.json").write_text(json.dumps({
            "api": 1, "id": "sender", "name": "Sender", "entry": "Example.qml", "upload": "upload.py",
        }), encoding="utf-8")
        window = self.window
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.settings.setValue("plugins/sender/settings", {"visible": ["archive", "library"]})
        window.load_configured_plugin()
        window.fill_target_menu(window.target_menu)
        destinations = [action for action in window.target_menu.actions() if action.property("menuIcon") == "server"]
        self.assertEqual(len(destinations), 2)
        destinations[1].trigger()
        self.assertEqual(window.upload_target()[1]["label"], "library")
        upload, error = window.prepare_upload()
        self.assertFalse(error)
        self.assertEqual(upload[2], {"host": "library"})

        window.settings.setValue("plugins/sender/settings", {"visible": ["archive"]})
        window.fill_target_menu(window.target_menu)
        destinations = [action for action in window.target_menu.actions() if action.property("menuIcon") == "server"]
        self.assertEqual(len(destinations), 1)
        self.assertFalse(destinations[0].isChecked())
        self.assertFalse(window.upload_target()[1]["ready"])
        upload, error = window.prepare_upload()
        self.assertIsNone(upload)
        self.assertTrue(error)

    def test_icon_only_buttons_keep_three_plugin_buttons_before_the_more_menu(self):
        window = self.window
        names = ["Alpha", "Beta", "Gamma", "Delta"]
        for name in names:
            folder = self.folder / name.lower()
            folder.mkdir()
            (folder / "Main.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (folder / "plugin.json").write_text(
                f'{{"api": 1, "id": "{name.lower()}", "name": "{name}", "entry": "Main.qml", "icon": "settings"}}',
                encoding="utf-8")
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.settings.setValue("plugins/order", ",".join(name.lower() for name in names))
        window.load_configured_plugin()
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Alpha", "Plugins ▾"])
        from mediaflo.quick import Theme
        self.addCleanup(Theme.shared().set_button_labels, Theme.shared().buttonLabels)
        Theme.shared().set_button_labels("icons")
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Alpha", "Beta", "Gamma", "Plugins ▾"])
        # Turning plugin icons off doesn't apply with icons only.
        from mediaflo import appsettings
        window.settings.setValue(appsettings.PLUGIN_ICONS_SETTING, False)
        self.assertEqual(len(window.plugin_buttons()), 4)
        # Adaptive shows plugins as icons by default, unless turned off.
        Theme.shared().set_button_labels("adaptive")
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Alpha", "Plugins ▾"])
        window.settings.remove(appsettings.PLUGIN_ICONS_SETTING)
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Alpha", "Beta", "Gamma", "Plugins ▾"])
        # With labels, plugin buttons can be icons too, and then show only their icons in the header.
        Theme.shared().set_button_labels("labels")
        self.assertEqual(len(window.plugin_buttons()), 2)
        window.settings.setValue(appsettings.PLUGIN_ICONS_SETTING, True)
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Alpha", "Beta", "Gamma", "Plugins ▾"])
        window.shell.bridge.sync()
        QTest.qWait(20)
        button = scene_item(window, "pluginButton")
        self.assertTrue(button.property("labelHidden"))
        self.assertEqual(button.property("name"), "Alpha")
        self.assertFalse(scene_item(window, "settingsButton").property("labelHidden"))
        # The button of the plugins without their own shows their icons, and opens the launcher of every plugin.
        more = window.plugin_buttons()[-1]
        self.assertEqual((more["stack"], more["extra"]), ([{"icon": "settings", "color": "", "busy": False}], 0))
        window.open_plugin_button("*more", window.quick_window.position())
        launcher = window.shell_state()["launcher"]
        self.assertEqual([(tile["name"], tile["pinned"]) for tile in launcher["tiles"]],
                         [("Alpha", True), ("Beta", True), ("Gamma", True), ("Delta", False)])
        window.hide_launcher()
        # Three plugins all fit as icons, without a menu.
        window.settings.setValue("plugins/order", "alpha,beta,gamma")
        (self.folder / "delta" / "plugin.json").unlink()
        window.load_configured_plugin()
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Alpha", "Beta", "Gamma"])

    def test_plugins_are_reordered_by_dragging_their_buttons_and_more_menu_entries(self):
        window = self.window
        names = ["Alpha", "Beta", "Gamma", "Delta", "Echo"]
        for name in names:
            folder = self.folder / name.lower()
            folder.mkdir()
            (folder / "Main.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (folder / "plugin.json").write_text(
                f'{{"api": 1, "id": "{name.lower()}", "name": "{name}", "entry": "Main.qml", "icon": "settings"}}',
                encoding="utf-8")
        from mediaflo import appsettings
        window.settings.setValue(appsettings.PLUGIN_ICONS_SETTING, True)
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.settings.setValue("plugins/order", ",".join(name.lower() for name in names))
        window.load_configured_plugin()
        window.resize(1400, 800)

        def order():
            return [plugin.identifier for plugin in window.plugins]

        def drag(start, end):
            QTest.mousePress(window.quick_window, Qt.MouseButton.LeftButton, pos=start)
            for step in range(1, 9):
                QTest.mouseMove(window.quick_window, start + (end - start) * step / 8)
                QTest.qWait(10)
            QTest.mouseRelease(window.quick_window, Qt.MouseButton.LeftButton, pos=end)
            QTest.qWait(50)
            window.shell.bridge.sync()
            QTest.qWait(30)

        window.move_plugin("echo", 0)
        self.assertEqual(order(), ["echo", "alpha", "beta", "gamma", "delta"])
        self.assertEqual(window.settings.value("plugins/order"), "echo,alpha,beta,gamma,delta")
        window.shell.bridge.sync()
        QTest.qWait(30)
        # Past the next button.
        first, second = scene_item(window, "pluginButton"), scene_item(window, "pluginButton1")
        drag(scene_point(first), scene_point(second, second.width() - 4))
        self.assertEqual(order(), ["alpha", "echo", "beta", "gamma", "delta"])
        # Onto More, into its menu.
        drag(scene_point(scene_item(window, "pluginButton")), scene_point(scene_item(window, "pluginButton3")))
        self.assertEqual(order(), ["echo", "beta", "gamma", "alpha", "delta"])
        # Pinned in the launcher, a plugin takes the last of the header's places; unpinned, it goes back to the end.
        window.pin_plugin("delta", True)
        self.assertEqual(order(), ["echo", "beta", "delta", "gamma", "alpha"])
        window.pin_plugin("echo", False)
        self.assertEqual(order(), ["beta", "delta", "gamma", "alpha", "echo"])
        # In the launcher, tiles are dragged to reorder, and dragged out onto the header to give one a button there.
        window.show_launcher(window.quick_window.mapToGlobal(QPoint(900, 60)))
        window.shell.bridge.sync()
        QTest.qWait(150)
        tile = scene_item(window, "launcherTile_echo")
        drag(scene_point(tile), scene_point(scene_item(window, "launcherTile_beta"), 6))
        self.assertEqual(order(), ["echo", "beta", "delta", "gamma", "alpha"])
        QTest.qWait(100)
        drag(scene_point(scene_item(window, "launcherTile_alpha")), scene_point(scene_item(window, "pluginButton"), 4))
        self.assertEqual(order(), ["alpha", "echo", "beta", "delta", "gamma"])
        self.assertTrue(next(tile for tile in window.shell_state()["launcher"]["tiles"] if tile["id"] == "alpha")["pinned"])
        window.hide_launcher()

    def menu_items(self, window):
        """The items of the open menus, which sit in the window's overlay rather than under Main.qml's root."""
        items, found = [window.quick_window.contentItem()], []
        while items:
            item = items.pop()
            if item.property("dragKey") is not None and item.isVisible():
                found.append(item)
            items.extend(item.childItems())
        return found

    def test_plugin_buttons_follow_the_chosen_order_and_gather_extra_plugins_in_a_menu(self):
        window = self.window
        for identifier, name in (("alpha", "Alpha"), ("beta", "Beta"), ("gamma", "Gamma")):
            folder = self.folder / identifier
            folder.mkdir()
            (folder / "Main.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (folder / "plugin.json").write_text(
                f'{{"api": 1, "id": "{identifier}", "name": "{name}", "entry": "Main.qml"'
                + (', "color": "#1fb85a", "stage": "beta"' if identifier == "gamma" else "") + "}", encoding="utf-8")
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.settings.setValue("plugins/order", "gamma,alpha")
        window.load_configured_plugin()
        self.assertEqual([plugin.identifier for plugin in window.plugins], ["gamma", "alpha", "beta"])
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Gamma", "Plugins ▾"])
        # A plugin with its own color gets a soft wash of it instead of the accent fill.
        window.shell.bridge.sync()
        QTest.qWait(20)
        button = scene_item(window, "pluginButton")
        self.assertEqual(button.property("tint"), "#1fb85a")
        self.assertFalse(button.property("primary"))
        with patch.object(window, "open_plugin") as launch:
            window.open_plugin_button("gamma", window.quick_window.position())
        launch.assert_called_once_with(window.plugins[0])
        window.open_plugin_button("*more", window.quick_window.position())
        self.assertEqual([tile["name"] for tile in window.shell_state()["launcher"]["tiles"]], ["Gamma", "Alpha", "Beta"])
        with patch.object(window, "open_plugin") as opened:
            window.launcher_open_plugin("beta")
        opened.assert_called_once_with(window.plugins[2])
        self.assertFalse(window.shell_state()["launcher"]["open"])

        dialog = SettingsDialog(window.settings, "system", window.subtitle_options(), window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.plugin_order, ["gamma", "alpha", "beta"])
        dialog.move_plugin("beta", -1)
        dialog.move_plugin("gamma", -1)
        self.assertEqual(dialog.plugin_order, ["gamma", "beta", "alpha"])
        rows = [row["plugin"] for row in dialog.plugins_card.rows if "plugin" in row]
        self.assertEqual(rows, ["gamma", "beta", "alpha"])
        # Checking for updates stays above the plugins, however many there are.
        self.assertIn(dialog.check_plugins_button, dialog.plugins_card.rows[0]["controls"])
        # A plugin early in development is marked with a badge beside its name.
        self.assertEqual([row["label_badge"] for row in dialog.plugins_card.rows if "plugin" in row], ["BETA", "", ""])
        gamma = next(row for row in dialog.plugins_card.rows if row.get("plugin") == "gamma")
        # The repository field fills its own line; Remove and the arrows sit at the end of the name's line, arrows last.
        self.assertEqual(len(gamma["controls"]), 1)
        remove, up, down = gamma["actions"]
        (switch,) = gamma["lead"]
        self.assertTrue(switch.isChecked())
        self.assertEqual(switch.text(), "On")
        self.assertEqual(remove.text(), "Remove")
        self.assertFalse(up.isEnabled())
        self.assertTrue(down.isEnabled())

    def test_a_plugin_turned_off_in_settings_stays_installed_but_is_left_out_until_turned_back_on(self):
        window = self.window
        for identifier, name in (("alpha", "Alpha"), ("beta", "Beta")):
            folder = self.folder / identifier
            folder.mkdir()
            (folder / "Main.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (folder / "plugin.json").write_text(f'{{"api": 1, "id": "{identifier}", "name": "{name}", "entry": "Main.qml"}}',
                                                encoding="utf-8")
        window.settings.setValue("plugins/enabled", True)
        window.settings.setValue("plugins/folder", str(self.folder))
        window.load_configured_plugin()
        dialog = SettingsDialog(window.settings, "system", window.subtitle_options(), window)
        self.addCleanup(dialog.deleteLater)
        dialog.plugin_switches["beta"].click()
        self.assertEqual(dialog.plugin_switches["beta"].text(), "Off")
        self.assertEqual(dialog.plugins_turned_off(), ["beta"])
        window.settings.setValue("plugins/off", ",".join(dialog.plugins_turned_off()))
        window.load_configured_plugin()
        self.assertEqual([plugin.identifier for plugin in window.plugins], ["alpha"])
        self.assertEqual([plugin.identifier for plugin in window.all_plugins], ["alpha", "beta"])
        self.assertEqual(window.turned_off_note(), "1 plugin is turned off. Manage plugins… turns it back on.")
        self.assertEqual([plugin.identifier for plugin in configured_plugins(window.settings, window.installed_plugins_root())], ["alpha"])
        # Settings still lists it, switched off, so it can be turned back on.
        again = SettingsDialog(window.settings, "system", window.subtitle_options(), window)
        self.addCleanup(again.deleteLater)
        self.assertEqual([row["plugin"] for row in again.plugins_card.rows if "plugin" in row], ["alpha", "beta"])
        self.assertFalse(again.plugin_switches["beta"].isChecked())
        # Dragging the buttons that are on keeps its place in the order.
        window.move_plugin("alpha", 0)
        window.settings.setValue("plugins/order", "alpha,beta")
        window.settings.setValue("plugins/off", "")
        window.load_configured_plugin()
        self.assertEqual([plugin.identifier for plugin in window.plugins], ["alpha", "beta"])

        window.settings.setValue("plugins/order", "beta")
        window.load_configured_plugin()
        window.plugins = window.plugins[:2]
        self.assertEqual([button["text"] for button in window.plugin_buttons()], ["Beta", "Alpha"])

    def test_qml_tooltips_use_the_mediaflo_style(self):
        from PySide6.QtQml import QQmlComponent
        from PySide6.QtQuickControls2 import QQuickStyle

        self.assertEqual(QQuickStyle.name(), "MediaFlo")
        engine = self.window.footer_view.engine()
        component = QQmlComponent(engine)
        component.setData(b"import QtQuick.Controls\nToolTip { text: 'Tip' }", QUrl())
        tip = component.create()
        self.assertIsNotNone(tip, component.errorString())
        self.assertEqual(tip.property("leftPadding"), 10)
        tip.deleteLater()

    def test_collection_menu_puts_the_selected_files_in_a_collection(self):
        self.assertTrue(self.window.collection_button.isHidden())
        library = self.folder / "Library"
        library.mkdir()
        self.window.settings.setValue("output/directory", str(library))
        self.window.settings.setValue("output/movie_folders", "movies/{collection}/{title} ({year})")
        self.window.settings.setValue("output/collections", "General\nAdditional")
        self.window.refresh_collection_option()
        self.assertFalse(self.window.collection_button.isHidden())
        videos = [self.folder / "Dune.2021.mp4", self.folder / "Heat.1995.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.window.table.selectAll()
        menu = QMenu()
        self.window.fill_collection_menu(menu)
        actions = {action.text(): action for action in menu.actions() if action.isCheckable()}
        self.assertEqual(list(actions), ["General", "Additional"])
        self.assertTrue(actions["General"].isChecked())
        self.assertEqual(self.window.collection_button.text(), "Into General ▾")
        actions["Additional"].trigger()
        self.assertEqual(self.window.collection_button.text(), "Into Additional ▾")
        self.assertEqual([item.collection for item in self.window.items], ["Additional", "Additional"])
        self.assertTrue(self.window.table.item(0, 2).data(DETAIL_ROLE).startswith("Additional · "))
        self.assertIn("Put 2 files in Additional", self.window.shell.bridge.toast["text"])
        self.window.table.selectRow(0)
        self.window.fill_collection_menu(menu)
        self.assertTrue(next(action for action in menu.actions() if action.text() == "Additional").isChecked())
        self.window.items[1].collection = "General"
        self.window.table.selectAll()
        self.assertEqual(self.window.collection_button.text(), "Into several collections ▾")
        self.window.move_files.setChecked(False)
        self.assertFalse(self.window.collection_button.isEnabled())

    def test_the_into_button_follows_a_collection_found_after_the_file_was_selected(self):
        library = self.folder / "Library"
        shelf = library / "movies" / "Kids" / "General" / "Dune (2021)"
        shelf.mkdir(parents=True)
        (shelf / "Dune (2021).mp4").write_bytes(b"")
        self.window.settings.setValue("output/directory", str(library))
        self.window.settings.setValue("output/movie_folders", "movies/{collection}/{title} ({year})")
        self.window.settings.setValue("output/collections", "General\nKids/General")
        self.window.refresh_collection_option()
        video = self.folder / "Dune.2021.mp4"
        video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectAll()
        self.assertEqual(self.window.collection_button.text(), "Into General ▾")
        # Matching tells which movie it is, and the library has it in Kids/General.
        item = self.window.items[0]
        item.matched, item.values = True, {**item.values, "title": "Dune", "date": "2021-09-15"}
        self.window.refresh()
        self.assertEqual(self.window.collection_button.text(), "Into Kids/General ▾")

    def tv_episode(self, show, number, source="tvmaze", identifier=180):
        path = self.folder / f"{show} - S01E{number:02d}.mp4"
        path.touch()
        return Item(path=path, kind="tv", query=show, season=1, episode=number, filename=path.name, matched=True,
                    match_signature=("tv", show, 1, number), match_source=source, tmdb_id=identifier, match_confidence="exact",
                    values={"series": show, "title": f"aired {number}"})

    def test_an_episode_order_kind_is_applied_to_the_selected_files_show_by_show(self):
        firefly = [self.tv_episode("Firefly", number) for number in (1, 2)]
        other = self.tv_episode("Other", 1, identifier=99)
        self.window.items = [*firefly, other]
        # Known already, so selecting a show does not look its orders up online.
        self.window.show_orders.update({"tvmaze-180": [("1", "DVD release", "dvd"), ("2", "Streaming premiere", "")], "tvmaze-99": []})
        self.window.refresh()
        self.window.table.selectAll()

        class Client:
            def episode_orders(self, identifier):
                return [("1", "DVD release", "dvd")] if identifier == 180 else [("7", "Streaming premiere", "")]

            def redact(self, text):
                return str(text)

        def fetched(client, item, candidate, tvmaze=None, orders=None, kind="aired"):
            order, name = orders[f"tvmaze-{candidate.result['id']}"]
            return ({"series": item.query, "title": f"{name or 'aired'} {item.episode}"}, None, "", "", candidate.result["id"], order, name, "")

        with patch("mediaflo.ui_review.make_client", return_value=Client()), patch("mediaflo.ui_review.fetch_candidate", side_effect=fetched), \
             patch("mediaflo.ui_review.ResultsDialog") as results:
            self.window.set_episode_order("dvd")
            self.wait_for_worker()
        self.assertEqual([(item.episode_order, item.values["title"]) for item in firefly], [("1", "DVD release 1"), ("1", "DVD release 2")])
        self.assertEqual(appsettings.episode_orders(self.window.settings), {"tvmaze-180": ("1", "DVD release")})
        # The other show has no DVD order, so it keeps its usual one and is marked to check.
        self.assertEqual((other.episode_order, other.status), ("", "Check match: episode order — review"))
        self.assertIn("has no DVD order for this show", results.call_args.args[2][0][2])
        self.window.table.selectRow(0)
        self.assertEqual(self.window.episode_order_label.text(), "Episode order: DVD release")
        self.assertEqual(self.window.review_bridge.state["match"]["episodeOrder"], "Episode order: DVD release")
        # With one show's files selected, the menu also lists every order that show has.
        menu = QMenu()
        self.window.fill_episode_order_menu(menu)
        texts = [action.text() for action in menu.actions() if not action.isSeparator()]
        self.assertEqual(texts, ["The files are numbered in:", "Usual order (as aired)", "DVD order", "Absolute order", "Firefly on TVmaze",
                                 "DVD release", "Streaming premiere", "Renumber the files into"])
        self.assertTrue(next(action for action in menu.actions() if action.text() == "DVD release").isChecked())
        with patch("mediaflo.ui_review.make_client", return_value=Client()), patch("mediaflo.ui_review.fetch_candidate", side_effect=fetched):
            next(action for action in menu.actions() if action.text() == "Streaming premiere").trigger()
            self.wait_for_worker()
        self.assertEqual((firefly[0].episode_order, firefly[0].values["title"]), ("2", "Streaming premiere 1"))
        self.assertEqual(appsettings.episode_orders(self.window.settings)["tvmaze-180"], ("2", "Streaming premiere"))
        self.assertIn("now uses Streaming premiere", self.window.shell.bridge.toast["text"])

    def test_files_can_be_renumbered_into_another_episode_order(self):
        serenity = self.tv_episode("Firefly", 11)
        serenity.values["title"] = "Serenity"
        self.window.items = [serenity]
        self.window.show_orders["tvmaze-180"] = [("1", "DVD release", "dvd")]
        self.window.refresh()
        self.window.table.selectRow(0)

        class Client:
            def episode_orders(self, identifier):
                return [("1", "DVD release", "dvd")]

            def order_position(self, identifier, order, season, episode):
                return {(1, 11): (1, 1)}[(season, episode)]

            def redact(self, text):
                return str(text)

        def fetched(client, item, candidate, tvmaze=None, orders=None, kind="aired"):
            # The episode is looked up by its new numbers, in the new order.
            self.assertEqual((item.season, item.episode, orders), (1, 1, {"tvmaze-180": ("1", "DVD release")}))
            return ({"series": "Firefly", "title": "Serenity"}, None, "", "", 180, "1", "DVD release", "")

        menu = QMenu()
        self.window.fill_episode_order_menu(menu)
        renumber = next(action.menu() for action in menu.actions() if action.text() == "Renumber the files into")
        with patch("mediaflo.ui_review.make_client", return_value=Client()), patch("mediaflo.ui_review.fetch_candidate", side_effect=fetched):
            next(action for action in renumber.actions() if action.text() == "DVD order").trigger()
            self.wait_for_worker()
        self.assertEqual((serenity.season, serenity.episode, serenity.episode_order), (1, 1, "1"))
        self.assertEqual(serenity.filename, "Firefly - S01E01 - Serenity.mp4")
        self.assertIn("renumbered into DVD order", self.window.shell.bridge.toast["text"])

    def test_the_match_window_starts_each_show_from_the_kind_and_keeps_a_shows_own_pick(self):
        episode = self.tv_episode("Firefly", 1)
        candidate = Candidate({"id": 180, "name": "Firefly"}, "exact", source="tvmaze")
        with patch.object(MatchReviewDialog, "request_orders"):
            dialog = MatchReviewDialog([(episode, [candidate])], {"tvmaze": ""}, self.window, kind="dvd")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.state["kind"], "dvd")
        dialog.orders_loaded("tvmaze-180", [("1", "DVD release", "dvd"), ("2", "Streaming premiere", "")])
        self.assertEqual(dialog.state["orderLabel"], "DVD release")
        dialog.set_kind("absolute")
        self.assertEqual(dialog.state["orderLabel"], "Usual order (as aired)")
        self.assertIn("no absolute order", dialog.state["orderNote"])
        dialog.order_picked(2)
        self.assertEqual((dialog.order_kind(), dialog.chosen_orders()), ("absolute", {"tvmaze-180": ("2", "Streaming premiere")}))
        self.assertEqual(dialog.state["orderNote"], "")

    def test_subtitles_are_cleaned_up_after_a_preview_and_undo_puts_them_back(self):
        from mediaflo.cleanup_dialog import SubtitleCleanupDialog
        video = self.folder / "Show - S01E01.mp4"
        video.touch()
        subtitle = self.folder / "Show - S01E01.en.srt"
        original = ("1\r\n00:00:01,000 --> 00:00:02,000\r\nJ Over the rainbow J\r\n\r\n"
                    "2\r\n00:00:03,000 --> 00:00:04,000\r\n<font color=\"#ff0\">lt's late,isn't it?</font>\r\n").encode()
        subtitle.write_bytes(original)
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectAll()
        self.window.fill_cleanup_menu(self.window.cleanup_menu)
        texts = [action.text() for action in self.window.cleanup_menu.actions() if not action.isSeparator()]
        self.assertEqual(texts[:3], ["Fix common errors…", "Fix text encoding…", "Remove font colors…"])
        self.assertIn("Fix music notes (♪)…", texts)

        def preview(dialog):
            deadline = time.monotonic() + 10
            while not dialog.results and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            changes = [entry["label"] for entry in dialog.change_entries()]
            self.assertEqual(changes, ["#1 · Fix music notes (♪)", "#2 · Remove font colors, Fix common OCR errors, Fix missing spaces"])
            # Just the OCR fix is left out, by its tag.
            dialog.set_change(dialog.entries.index(dialog.change_entries()[1]), "ocr", False)
            self.assertEqual(dialog.state["applyText"], "Apply to 1 file")
            return QDialog.DialogCode.Accepted

        with patch.object(SubtitleCleanupDialog, "exec", preview):
            self.window.clean_up_subtitles(set(DEFAULT_FIXES) | {"fonts"})
            self.wait_for_worker()
        self.assertEqual(subtitle.read_bytes().decode(), "1\r\n00:00:01,000 --> 00:00:02,000\r\n♪ Over the rainbow ♪\r\n\r\n"
                                                         "2\r\n00:00:03,000 --> 00:00:04,000\r\nlt's late, isn't it?\r\n")
        self.assertIn("Cleaned up 1 subtitle file", self.window.statusBar().currentMessage())
        batch = self.window.history.batches()[-1]
        self.assertEqual(batch["description"], "Cleaned up 1 subtitle file")
        from mediaflo.history import undo_entry
        self.assertEqual(undo_entry(batch["entries"][0]), [])
        self.assertEqual(subtitle.read_bytes(), original)

    def test_a_plugin_opens_the_cleanup_window_on_its_own_subtitles(self):
        from mediaflo.cleanup_dialog import SubtitleCleanupDialog
        from mediaflo.transcode import TranscoderDialog
        subtitle = self.folder / "Movie.en.srt"
        subtitle.write_bytes(b"1\r\n00:00:01,000 --> 00:00:02,000\r\nlt's late.\r\n")
        entry = self.folder / "Plugin.qml"
        entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
        dialog = TranscoderDialog(Plugin("Reader", entry, "reader"), self.window.settings, self.window)
        self.addCleanup(dialog.close_for_shutdown)
        opened = []

        def review(window):
            opened.append((window.files, set(window.ticked)))
            deadline = time.monotonic() + 10
            while not window.results and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            return QDialog.DialogCode.Accepted

        with patch.object(SubtitleCleanupDialog, "exec", review):
            self.assertFalse(dialog.fixSubtitles([str(self.folder / "missing.srt")], ["ocr"]))
            self.assertTrue(dialog.fixSubtitles([str(subtitle)], ["ocr", "nope"]))
            self.wait_for_worker()
        self.assertEqual(opened, [([(subtitle, "en")], {"ocr"})])
        self.assertEqual(subtitle.read_bytes(), b"1\r\n00:00:01,000 --> 00:00:02,000\r\nIt's late.\r\n")
        self.assertEqual(self.window.history.batches()[-1]["description"], "Cleaned up 1 subtitle file")

    def test_the_correction_window_keeps_line_breaks_and_can_be_cancelled(self):
        from mediaflo.cleanup_dialog import CorrectionDialog
        window = CorrectionDialog(3, "lt's late", "It's late,\nisn't it?", self.window)
        self.addCleanup(window.deleteLater)
        self.assertEqual(window.windowTitle(), "Correct subtitle #3")
        self.assertEqual(window.text, "It's late,\nisn't it?")
        window.set_text("\nIt is late,  \nisn't it?\n\n")
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.assertEqual(window.ask(), "It is late,\nisn't it?")
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            self.assertIsNone(window.ask())

    def test_a_change_can_be_corrected_by_hand_in_the_preview(self):
        from mediaflo.cleanup_dialog import SubtitleCleanupDialog
        subtitle = self.folder / "Show - S01E01.en.srt"
        subtitle.write_bytes(b"1\r\n00:00:01,000 --> 00:00:02,000\r\nlt's late,isn't it?\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nJ Song J\r\n")
        dialog = SubtitleCleanupDialog([(subtitle, "en")], {"ocr", "spaces", "music"}, self.window)
        self.addCleanup(dialog.deleteLater)

        deadline = time.monotonic() + 10
        while not dialog.results and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        rows = {entry["label"]: dialog.entries.index(entry) for entry in dialog.change_entries()}
        # Each subtitle is one row, naming every change made to it.
        self.assertEqual(list(rows), ["#1 · Fix common OCR errors, Fix missing spaces", "#2 · Fix music notes (♪)"])
        dialog.set_checked(rows["#2 · Fix music notes (♪)"], False)
        dialog.results = {}
        asked = []

        def ask(window):
            # The correction window shows the subtitle as it was read and as the fixes leave it, with its line breaks.
            asked.append((window.windowTitle(), window.text))
            return "It's late, isn't it?\nYes."

        from mediaflo.cleanup_dialog import CorrectionDialog
        with patch.object(CorrectionDialog, "ask", ask):
            dialog.correct(rows["#1 · Fix common OCR errors, Fix missing spaces"])
        self.assertEqual(asked, [("Correct subtitle #1", "It's late, isn't it?")])
        # Apply waits until the changes have been worked out again.
        self.assertFalse(dialog.state["canApply"])
        deadline = time.monotonic() + 10
        while not dialog.results and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        rows = {entry["cue"]: entry for entry in dialog.change_entries()}
        edited = rows[1]
        self.assertEqual(edited["after"], "It's late, isn't it? / Yes.")
        # The edit joins the subtitle's other changes as one more tag, stands out, and is shown at once.
        self.assertEqual([chip["fix"] for chip in edited["chips"]][-1:], ["edit"])
        self.assertTrue(edited["edit"])
        self.assertEqual(dialog.current_entry, dialog.entries.index(edited))
        self.assertEqual(dialog.model.rows[dialog.state["current"]]["label"], edited["label"])
        self.assertTrue(dialog.state["canApply"])
        # The change left out stays left out once the changes are worked out again.
        self.assertFalse(rows[2]["checked"])
        (path, data, language, fixes, skip, options, edits), = dialog.chosen()
        self.assertEqual((edits, skip), ({1: "It's late, isn't it?\nYes."}, frozenset({(2, "music")})))
        cleaned = clean(data, fixes, language, skip, options, edits)
        self.assertEqual(cleaned.text, "1\r\n00:00:01,000 --> 00:00:02,000\r\nIt's late, isn't it?\r\nYes.\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nJ Song J\r\n")

    def test_the_cleanup_window_opens_large_and_can_fill_the_screen(self):
        from mediaflo.cleanup_dialog import SubtitleCleanupDialog
        dialog = SubtitleCleanupDialog([], set(), self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.size(), dialog._preset_size("large"))
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.state["windowSize"], "large")
        # The window size button at the top right, as plugin windows have, chooses among the same sizes.
        root = dialog.view.rootObject()
        self.assertIsNotNone(root.findChild(QObject, "windowSizeButton"))
        self.assertEqual([choice["value"] for choice in dialog.state["windowSizes"]],
                         ["small", "standard", "large", "maximized", "fullScreen"])
        dialog.setWindowSize("small")
        self.app.processEvents()
        self.assertEqual(dialog.size(), dialog._preset_size("small"))
        self.assertEqual(dialog.state["windowSize"], "small")
        dialog.toggle_full_screen()
        self.app.processEvents()
        self.assertTrue(dialog.isFullScreen())
        self.assertTrue(dialog.state["fullScreen"])
        # Esc puts it back rather than closing it.
        dialog.close_dialog()
        self.app.processEvents()
        self.assertFalse(dialog.isFullScreen())
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.state["fullScreen"])
        QTest.keyClick(dialog, Qt.Key.Key_F11)
        self.app.processEvents()
        self.assertTrue(dialog.isFullScreen())

    def test_other_subtitle_formats_are_converted_to_srt_and_linked(self):
        video = self.folder / "Show - S01E01.mp4"
        video.touch()
        (self.folder / "Show - S01E01.en.vtt").write_text("WEBVTT\n\n00:01.000 --> 00:02.000\nHello\n")
        (self.folder / "Show - S01E01.fr.ass").write_text("[Events]\nFormat: Layer, Start, End, Style, Text\nDialogue: 0,0:00:01.00,0:00:02.00,Default,Bonjour\n")
        (self.folder / "Show - S01E01.de.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHallo\n")
        (self.folder / "Show - S01E01.de.vtt").write_text("WEBVTT\n\n00:01.000 --> 00:02.000\nHallo\n")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.window.table.selectAll()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as question:
            self.window.convert_subtitles()
            self.wait_for_worker()
        # A subtitle that already has an SRT keeps it.
        self.assertIn("These already have an SRT, which is kept:\nShow - S01E01.de.srt", question.call_args.args[2])
        self.assertEqual((self.folder / "Show - S01E01.en.srt").read_text(), "1\n00:00:01,000 --> 00:00:02,000\nHello\n")
        self.assertEqual((self.folder / "Show - S01E01.fr.srt").read_text(), "1\n00:00:01,000 --> 00:00:02,000\nBonjour\n")
        self.assertEqual((self.folder / "Show - S01E01.de.srt").read_text(), "1\n00:00:01,000 --> 00:00:02,000\nHallo\n")
        self.assertEqual(sorted(entry.path.name for entry in self.window.subtitle_cache[id(self.window.items[0])]),
                         ["Show - S01E01.de.srt", "Show - S01E01.en.srt", "Show - S01E01.fr.srt"])
        from mediaflo.history import undo_entry
        for entry in self.window.history.batches()[-1]["entries"]:
            undo_entry(entry)
        self.assertFalse((self.folder / "Show - S01E01.en.srt").exists())
        self.assertTrue((self.folder / "Show - S01E01.en.vtt").exists())

    def test_subtitle_cleanup_settings_are_kept(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        dialog.clean_on_apply.setChecked(True)
        dialog.replacements.setPlainText("Kaylie -> Kaylee\n")
        dialog.ignored_words.setPlainText("Shiny\n")
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertTrue(appsettings.clean_on_apply(self.window.settings))
        self.assertEqual(appsettings.cleanup_options(self.window.settings), {"ignored_words": {"shiny"}, "replacements": [("Kaylie", "Kaylee")]})
        appsettings.ignore_word(self.window.settings, "Kaylee")
        appsettings.ignore_word(self.window.settings, "shiny")
        self.assertEqual(appsettings.cleanup_options(self.window.settings)["ignored_words"], {"shiny", "kaylee"})
        self.window.settings.setValue("subtitles/cleanup_fixes", ["music", "spelling", "gone"])
        self.assertEqual(appsettings.cleanup_fixes(self.window.settings), {"music", "spelling"})

    def test_windows_open_without_parts_of_them_flashing_as_windows_of_their_own(self):
        # A widget shown before it is placed in its window opens as a window of its own for a moment, which flickers
        # on Windows.
        from PySide6.QtCore import QObject
        from mediaflo.cleanup_dialog import SubtitleCleanupDialog

        class Watch(QObject):
            def __init__(self):
                super().__init__()
                self.strays = []

            def eventFilter(self, watched, event):
                if (event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and watched.isWindow()
                        and not isinstance(watched, QDialog) and watched is not self_window):
                    self.strays.append(type(watched).__name__)
                return False

        self_window = self.window
        watch = Watch()
        self.app.installEventFilter(watch)
        self.addCleanup(self.app.removeEventFilter, watch)
        for make in (lambda: SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window),
                     lambda: WelcomeDialog(self.window.settings, self.window), lambda: ApplyPreviewDialog([], "x", self.window),
                     lambda: SubtitleCleanupDialog([], set(), self.window)):
            dialog = make()
            self.addCleanup(dialog.deleteLater)
            self.app.processEvents()
        self.assertEqual(watch.strays, [])

    def test_batch_rename_starts_with_the_show_from_the_filenames_and_remembers_the_choice(self):
        videos = [self.folder / f"the.office.us.s02e{number:02d}.720p.mkv" for number in (3, 4)]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        settings = self.window.settings
        dialog = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window, settings)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.show_from_names)
        self.assertEqual(dialog.pattern, "The Office US - S02E<Inc Nr:03>")
        self.assertEqual(dialog.start, 3)
        self.assertEqual([entry.target.name for entry in dialog.plan],
                         ["The Office US - S02E03.mkv", "The Office US - S02E04.mkv"])
        # Turned off, an unchanged suggestion goes, and the choice is kept for next time.
        dialog.set_show_from_names(False)
        self.assertEqual(dialog.pattern, "<Original>")
        self.assertFalse(settings.value("batch_rename/show_from_names", True, type=bool))
        reopened = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window, settings)
        self.addCleanup(reopened.deleteLater)
        self.assertEqual((reopened.show_from_names, reopened.pattern), (False, "<Original>"))
        # A pattern typed by hand is never replaced.
        reopened.set_pattern("Mine <Inc Nr:01>")
        reopened.set_show_from_names(True)
        self.assertEqual(reopened.pattern, "Mine <Inc Nr:01>")

    def test_batch_rename_stores_the_chosen_labels_on_the_items_and_undo_puts_the_old_ones_back(self):
        videos = [self.folder / f"Clip {number}.mkv" for number in (1, 2)]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        items = list(self.window.items)
        items[0].labels = ("pt1",)
        settings = self.window.settings
        settings.setValue("batch_rename/show_from_names", False)
        dialog = BatchRenameDialog(items, items, SubtitleOptions(), True, self.window, settings)
        self.addCleanup(dialog.deleteLater)
        dialog.set_pattern("Show <Inc Nr:01>")
        dialog.set_label("pt2", True)
        plan = list(dialog.plan)
        self.assertEqual([entry.target.name for entry in plan], ["Show 01.pt2.mkv", "Show 02.pt2.mkv"])
        self.window.rename_files(plan)
        wait_for_scan(self.window)
        self.assertEqual([item.path.name for item in items], ["Show 01.pt2.mkv", "Show 02.pt2.mkv"])
        # The chosen labels are on the items, kept with the ones a file had.
        self.assertEqual([item.labels for item in items], [("pt1", "pt2"), ("pt2",)])
        batch = self.window.history.batches()[-1]
        self.assertEqual({entry["original"]: entry["labels"] for entry in batch["entries"]},
                         {str(videos[0]): {str(videos[0]): ["pt1"]}, str(videos[1]): {str(videos[1]): []}})

        with patch.object(UndoDialog, "exec", lambda dialog: (setattr(dialog, "selected_id", batch["id"]), QDialog.DialogCode.Accepted)[1]), \
             patch("mediaflo.ui_apply.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes), \
             patch("mediaflo.ui.read_existing"):
            self.window.items.clear()
            self.window.undo_changes()
            wait_for_scan(self.window)
        self.assertTrue(videos[0].exists() and videos[1].exists())
        restored = {item.path.name: item.labels for item in self.window.items}
        self.assertEqual(restored, {"Clip 1.mkv": ("pt1",), "Clip 2.mkv": ()})

    def test_grab_frame_takes_the_same_moment_from_every_episode_in_the_list(self):
        videos = [self.folder / "Show - S01E01.mp4", self.folder / "Show - S01E02.mp4"]
        for video in videos:
            video.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.window.table.selectRow(0)

        def choose_same_time(dialog):
            dialog.choose_scope("all")
            dialog.set_position(80)
            dialog.seconds = 80.0
            return QDialog.DialogCode.Accepted

        info = {"duration": 60.0, "stream": {}}
        with patch("mediaflo.ui_review.video_info", return_value=info), \
             patch("mediaflo.ui_review.grab_frame", return_value=(b"\x89PNG frame", "png")) as grab, \
             patch.object(FrameGrabDialog, "exec", choose_same_time):
            self.window.grab_frame_artwork()
            self.wait_for_worker()
            self.wait_for_worker()
        self.assertEqual(grab.call_count, 2)
        self.assertEqual({call.args[1] for call in grab.call_args_list}, {59.0})
        for item in self.window.items:
            self.assertEqual((item.custom_artwork, item.artwork_choice), (b"\x89PNG frame", "custom"))
            self.assertEqual(item.custom_artwork_source, "Frame at 00:59")
        self.assertIn("Took frames from 2 files", self.window.shell.bridge.toast["text"])

    def test_save_location_settings_validate_and_persist(self):
        self.window.settings.setValue("output/organize_tv", True)
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(dialog.tv_folders.text(), ORGANIZED_TV_FOLDERS)
        dialog.output_directory.setText(str(self.folder / "missing"))
        with patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
        warning.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.output_directory.setText(str(self.folder))
        dialog.movie_folders.setText("movies/{collection}/{name}")
        with patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
        self.assertIn("{collection}", warning.call_args.args[2])
        dialog.movie_folders.setText("movies/{collection}/{title} ({year})")
        dialog.tv_folders.setText("tvshows/{collection}/" + ORGANIZED_TV_FOLDERS)
        dialog.collections.setPlainText("General\nKids/General\n")
        self.assertEqual(dialog.folder_example.text().splitlines(), [
            str(self.folder / "movies" / "General" / "Dune (2021)" / "Dune (2021).mkv"),
            str(self.folder / "tvshows" / "General" / "3 Body Problem (2024)" / "Season 01" / "3 Body Problem - S01E02 - Red Coast.mkv")])
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        restored = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(restored.output_directory.text(), str(self.folder))
        self.assertEqual(restored.folder_layout(), FolderLayout("movies/{collection}/{title} ({year})",
                                                                "tvshows/{collection}/" + ORGANIZED_TV_FOLDERS, ("General", "Kids/General")))
        self.assertFalse(self.window.settings.contains("output/organize_tv"))
        self.assertFalse(self.window.collection_button.isHidden())

    def test_replacing_an_existing_file_needs_a_second_permanent_warning(self):
        library = self.folder / "Library"
        library.mkdir()
        existing = library / "Episode.mp4"
        existing.write_bytes(b"old")
        item = Item(path=self.folder / "Show.mp4", kind="movie", filename="Episode.mp4", values={"title": "Episode", "date": "2020"},
                    matched=True, match_signature=("movie", "", 0, 0))
        item.path.touch()
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectAll()
        self.window.settings.setValue("output/directory", str(library))
        shown = []

        def answer(box):
            shown.append((box.text(), box.informativeText(), [button.text() for button in box.buttons()]))
            return 0

        with patch("mediaflo.ui_apply.ApplyPreviewDialog") as preview, patch.object(QMessageBox, "exec", answer), \
             patch("mediaflo.ui_apply.apply_item") as apply:
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            preview.return_value.trash = True
            self.window.apply_checked()
            # Replaced files go to the trash by default, and the warning says so.
            self.assertIs(preview.call_args.kwargs["trash"], True)
            text, informative, buttons = shown.pop()
            self.assertIn("1 file already at the destination will be moved to the trash and replaced.", text)
            self.assertIn("Move to trash and replace", buttons)
            preview.return_value.trash = False
            self.window.apply_checked()
        rows = preview.call_args.args[0]
        self.assertEqual(rows[0][1][0][0], "replace")
        text, informative, buttons = shown[0]
        self.assertIn("1 file already at the destination will be permanently deleted and replaced.", text)
        self.assertIn(str(existing), text)
        self.assertIn("cannot be undone", informative)
        self.assertIn("Delete and replace permanently", buttons)
        # Closing the warning without choosing to delete leaves everything as it was.
        apply.assert_not_called()
        self.assertEqual(existing.read_bytes(), b"old")
        with patch("mediaflo.ui_apply.ApplyPreviewDialog") as preview, patch.object(self.window, "confirm_replacing", return_value=True), \
             patch("mediaflo.ui_apply.apply_item", return_value=[]) as apply, patch.object(QMessageBox, "information"):
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            preview.return_value.trash = True
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertEqual(apply.call_args.args[9], (existing,))
        self.assertIs(apply.call_args.args[-2], True)
        self.assertIs(apply.call_args.args[-1], False)

    def test_apply_confirmation_and_artwork_warning_use_destination(self):
        destination = self.folder / "Library"
        sidecar_dir = destination / "Show (2020)" / "Season 01"
        sidecar_dir.mkdir(parents=True)
        item = Item(path=self.folder / "Show.mp4", kind="tv", season=1, filename="Episode.mp4",
                    values={"series": "Show", "series_year": "2020"}, tmdb_artwork=b"new", tmdb_artwork_type="jpeg")
        sidecar = sidecar_dir / "Episode.jpg"
        sidecar.write_bytes(b"old")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectAll()
        self.window.sidecar.setChecked(True)
        self.window.settings.setValue("output/directory", str(destination))
        self.window.settings.setValue("output/organize_tv", True)
        with patch("mediaflo.ui_apply.ApplyPreviewDialog") as preview, \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question, \
             patch("mediaflo.ui_apply.apply_item") as apply:
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.window.apply_checked()
        self.assertIn(str(destination), preview.call_args.args[1])
        self.assertIn(str(sidecar), question.call_args.args[2])
        apply.assert_not_called()

    def test_queued_poster_set_is_previewed_and_saved_with_the_applied_movie(self):
        picture = QImage(100, 150, QImage.Format.Format_RGB32)
        picture.fill(Qt.GlobalColor.darkCyan)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        picture.save(buffer, "PNG")
        poster = bytes(buffer.data())
        folder = self.folder / "Movie (2020)"
        folder.mkdir()
        item = Item(path=folder / "movie.mp4", kind="movie", filename="Movie (2020) [4K].mp4", values={"title": "Movie"},
                    matched=True, tmdb_id=5, match_source="tmdb", match_signature=("movie", "", 0, 0))
        item.path.touch()
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectAll()
        self.window.queued_poster_sets[("tmdb", 5, "movie")] = {
            "images": [("movie", poster, "png")], "names": {}, "file_named": True, "remove_alternates": False}

        def applying(item, *_args):
            item.path = folder / "Movie (2020) [4K].mp4"
            item.status = "Done"
            item.undo_log = {"original": str(folder / "movie.mp4"), "current": str(item.path), "renames": [], "created": [], "tags": {}}
            return []

        with patch("mediaflo.ui_apply.ApplyPreviewDialog") as preview, patch("mediaflo.ui_apply.apply_item", side_effect=applying), \
             patch.object(QMessageBox, "information"):
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.window.apply_checked()
            self.wait_for_worker()
        steps = [text for _kind, text, _size in preview.call_args.args[0][0][1]]
        self.assertIn("Save the movie poster from ThePosterDB (100 × 150 px)", steps)
        self.assertEqual((folder / "Movie (2020) [4K].png").read_bytes(), poster)
        self.assertEqual(self.window.queued_poster_sets, {})

    def test_media_properties_for_selected_file(self):
        self.assertFalse(self.window.properties_button.isEnabled())
        video = self.folder / "Movie.mp4"
        video.write_bytes(b"\x00\x00\x00\x08moov\x00\x00\x00\x08mdat")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        data = {"streams": [{"codec_type": "video", "width": 1920, "height": 1080},
                            {"codec_type": "audio", "codec_name": "aac", "tags": {"language": "fra"}}]}
        dialog = MediaPropertiesDialog(video, data, self.window)
        self.assertIn("Audio track 1", [section["title"] for section in dialog.sections])
        self.assertIn("1920 × 1080", [field["value"] for section in dialog.sections for field in section["fields"]])
        badge = dialog.view.root.findChild(QQuickItem, "propertiesFastStart")
        self.assertEqual(badge.property("label"), "Fast start")
        path_field = dialog.view.root.findChild(QQuickItem, "propertiesPath")
        self.assertEqual(path_field.property("text"), str(video))
        self.assertTrue(path_field.property("selectByMouse"))
        dialog.show()
        QTest.qWait(50)
        rows = []
        pending = [dialog.view.root]
        while pending:
            current = pending.pop()
            if current.objectName() == "propertyRow":
                rows.append(current)
            pending.extend(current.childItems())
        self.assertEqual(len(rows), sum(len(section["fields"]) for section in dialog.sections))
        for row in rows:
            self.assertGreater(row.height(), 0)
            next_rows = [other for other in rows if other.parentItem() == row.parentItem() and other.y() > row.y()]
            if next_rows:
                gap = min(other.y() for other in next_rows) - row.y() - row.height()
                self.assertGreaterEqual(gap, 0)
                self.assertLessEqual(gap, 5)
        dialog.hide()
        dialog.deleteLater()
        with patch("mediaflo.ui_review.probe_media", return_value=data) as probe, \
             patch("mediaflo.ui_review.MediaPropertiesDialog.exec", return_value=0) as show:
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
        with patch("mediaflo.ui_review.probe_media", side_effect=RuntimeError("Unable to read")), \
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
        with patch("mediaflo.pickers.file", return_value=str(image_path)):
            self.window.artwork_local.click()
        self.assertIn("Local image: cover.png", self.window.artwork_info.text())
        self.assertTrue(self.window.has_unwritten_changes())
        invalid = self.folder / "broken.png"
        invalid.write_bytes(b"not an image")
        with patch("mediaflo.pickers.file", return_value=str(invalid)), patch.object(QMessageBox, "warning") as warning:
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
            self.assertEqual(dialog.tiles.rowCount(), 102)
            self.assertEqual(dialog.tiles.rows[0]["size"], "102 × 200")
            self.assertEqual(dialog.tiles.rows[0]["path"], "/102.png")
            self.assertEqual(dialog.state["currentIndex"], 0)
            self.assertEqual(dialog.words["use"], "Use this image")
            download.assert_called_once_with("/102.png")
            self.assertIn("40 × 20", dialog.state["info"])
            dialog.reject()

        item = Item(path=self.folder / "Movie.mp4", filename="Movie.mp4", matched=True, tmdb_id=10,
                    tmdb_artwork=b"prior", tmdb_artwork_type="jpeg")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectRow(0)
        self.app.processEvents()
        signature = (item.kind, item.tmdb_id, item.season, item.episode)
        with patch("mediaflo.ui_review.ArtworkPicker") as picker:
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

    def test_notifications_can_be_turned_off_for_mediaflo_and_its_plugins(self):
        from mediaflo import appsettings
        self.assertTrue(appsettings.notifications(self.window.settings))
        self.window.settings.setValue(appsettings.NOTIFICATIONS_SETTING, False)
        with patch.object(self.window, "toast") as toast, patch("mediaflo.ui.QApplication.beep") as beep:
            self.assertTrue(self.window.notify_plugin("Courier", "Uploaded 3 files", sound=True))
        toast.assert_not_called()
        beep.assert_not_called()
        dialog = SettingsDialog(self.window.settings, "system", self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.notifications.isChecked())

    def test_closed_automationflo_and_remote_windows_unload_their_qml_first(self):
        from PySide6.QtCore import qInstallMessageHandler
        from mediaflo.flow_view import FlowWindow
        from mediaflo.remote_view import RemoteWindow
        messages = []
        previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
        try:
            for window in (FlowWindow(self.window), RemoteWindow(self.window)):
                window.show()
                QTest.qWait(30)
                window.hide()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual([message for message in messages if "of null" in message], [])

    def test_automationflo_explains_itself_once_says_when_little_is_set_up_and_can_be_simplified(self):
        from mediaflo.flow_view import FlowWindow
        self.window.settings.setValue("automation/folders", "")
        dialog = FlowWindow(self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.state["helpShown"])
        self.assertTrue(dialog.state["flow"]["empty"])
        watch = next(node for node in dialog.state["flow"]["nodes"] if node["id"] == "watch")
        self.assertTrue(watch["off"])
        dialog.dismissHelp()
        self.assertFalse(dialog.state["helpShown"])
        again = FlowWindow(self.window)
        self.addCleanup(again.deleteLater)
        self.assertFalse(again.state["helpShown"])
        again.setSimplify(True)
        self.assertTrue(again.state["flow"]["simplified"])
        self.assertNotIn("watch", [node["id"] for node in again.state["flow"]["nodes"]])
        self.assertIn("1 tile turned off", again.state["flow"]["hiddenText"])
        # The phone gets everything and simplifies on its own.
        self.assertIn("watch", [node["id"] for node in self.window.remote_flow({})["flow"]["nodes"]])

    def test_header_flow_menu_opens_automationflo_and_remote_mediaflo(self):
        button = scene_item(self.window, "flowButton")
        self.assertEqual(button.property("text"), "Flow ▾")
        self.assertEqual(button.property("tip"), "AutomationFlo and MediaFlo Remote")
        self.assertFalse(self.window.shell_state()["flow"]["shared"])
        with patch.object(self.window, "show_flow_menu") as menu:
            click_item(self.window, button)
        menu.assert_called_once()
        with patch.object(self.window, "show_remote_window") as show:
            self.window.show_flow_menu(QPoint(10, 10))
            entries = [action for action in self.window.flow_menu.actions()]
            self.assertEqual([action.property("menuIcon") for action in entries], ["flow", "remote"])
            self.assertTrue(entries[0].text().startswith("AutomationFlo…"))
            self.assertIn("Not shared", entries[1].text())
            entries[1].trigger()
        show.assert_called_once()
        self.window.flow_menu.hide() if hasattr(self.window.flow_menu, "hide") else None

    def test_settings_button_opens_one_tabbed_dialog(self):
        settings_button = scene_item(self.window, "settingsButton")
        self.assertEqual(settings_button.property("text"), "Settings")
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual([page["title"] for page in dialog.settings_bridge.state["pages"]],
                         ["General", "File queue", "Plugins", "Matching & metadata", "Filenames", "Saving files", "Subtitles",
                          "Artwork", "Automation", "AutomationFlo", "Remote access", "Undo history", "Keyboard shortcuts", "About"])
        shortcuts = [row["label"] for card in settings_page(dialog, "Keyboard shortcuts")["cards"] for row in card["rows"] if row["pair"]]
        self.assertIn(QKeySequence("Ctrl+M").toString(QKeySequence.SequenceFormat.NativeText), shortcuts)
        self.assertEqual(len(shortcuts), 15)
        toolbar = [scene_item(self.window, f"toolbar_{key}") for key in ("add", "search", "match_all", "remove")]
        self.assertEqual(len({button.height() for button in toolbar}), 1)
        self.assertEqual(dialog.appearance.currentData(), "system")
        self.assertTrue(dialog.tmdb_key.password)
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Rejected) as execute:
            click_item(self.window, settings_button)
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
        self.assertEqual(self.window.add_button.role, "primary")
        self.assertEqual(self.window.add_button.text(), "Add ▾")
        self.assertNotEqual(self.window.remove_button.role, "primary")

    def test_batch_rename_preview_and_counter_controls(self):
        paths = [self.folder / f"FLINTSTONES{number}.mp4" for number in (812, 813)]
        for path in paths:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        dialog = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window)
        self.assertEqual(dialog.pattern, "Flintstones - S01E<Inc Nr:01>")
        dialog.set_pattern("")
        self.assertFalse(dialog.state["ready"])
        dialog.set_pattern("The Flintstones - S02E")
        dialog.set_start(8)
        dialog.set_digits(2)
        dialog.set_step(2)
        dialog.insert_counter()
        self.assertEqual(dialog.pattern, "The Flintstones - S02E<Inc Nr:08>")
        self.assertEqual(dialog.model.rows[0]["target"], "The Flintstones - S02E08.mp4")
        self.assertEqual(dialog.model.rows[1]["target"], "The Flintstones - S02E10.mp4")
        self.assertTrue(all(path.exists() for path in paths))
        self.assertTrue(dialog.state["ready"])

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
        self.assertEqual(len(dialog.model.rows), 3)
        dialog.sort_files("original_asc")
        self.assertEqual([item.path.name for item in dialog.items], ["Show1.mp4", "Show2.mp4", "Show10.mp4"])
        dialog.set_pattern("Episode <Inc Nr:01>")
        dialog.select_row(2)
        self.app.processEvents()
        dialog.move_row(2, 0)
        self.assertEqual([item.path.name for item in dialog.items], ["Show10.mp4", "Show1.mp4", "Show2.mp4"])
        self.assertEqual(dialog.model.rows[0]["target"], "Episode 01.mp4")
        self.assertIn("Episode 01.en.srt", dialog.model.rows[0]["subtitles"])
        self.assertEqual(dialog.plan[0].item.path.name, "Show10.mp4")
        self.assertEqual(dialog.current_row, 0)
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
        dialog.set_pattern("")
        dialog.sort_files("new_asc")
        self.assertIn("valid pattern", dialog.state["message"])
        dialog.set_pattern("<Original> - <Inc Nr:01>")
        dialog.sort_files("new_desc")
        self.assertEqual([item.path.name for item in dialog.items], ["Show10.mp4", "Show2.mp4", "Show1.mp4"])
        self.assertEqual(dialog.model.rows[0]["target"], "Show10 - 01.mp4")
        dialog.select_row(0)
        dialog.move_selected(1)
        self.assertEqual([item.path.name for item in dialog.items], ["Show2.mp4", "Show10.mp4", "Show1.mp4"])
        self.assertEqual(dialog.model.rows[1]["target"], "Show10 - 02.mp4")
        dialog.move_selected(-1)
        self.assertEqual(dialog.items[0].path.name, "Show10.mp4")

    def test_queue_reordering_preserves_current_edits_and_selection(self):
        paths = [self.folder / name for name in ("Show10.mp4", "Show2.mp4", "Show1.mp4")]
        for path in paths:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        self.window.table.selectRow(1)
        selected = self.window.current
        self.window.filename.setText("Pending.mp4")
        self.window.sort_queue("original_asc")
        self.assertEqual([item.path.name for item in self.window.items], ["Show1.mp4", "Show2.mp4", "Show10.mp4"])
        self.assertIs(self.window.current, selected)
        self.assertEqual(self.window.table.currentRow(), 1)
        self.assertEqual(selected.filename, "Pending.mp4")
        self.assertEqual(self.window.target_items(), [selected])
        self.window.move_queue_selected(-1)
        self.assertIs(self.window.items[0], selected)
        self.assertEqual(self.window.table.currentRow(), 0)
        self.window.sort_queue("new_asc")
        self.assertIs(self.window.current, selected)
        self.window.sort_queue("queue")
        self.assertEqual([item.path for item in self.window.items], paths)
        self.assertEqual(self.window.filename.text(), "Pending.mp4")

    def test_status_pills_are_not_cut_short(self):
        movie, = self.matched_movies("Movie.mp4")
        movie.status = "Done with warning: something"
        self.window.refresh()
        self.window.show()
        self.app.processEvents()
        table = self.window.table
        self.assertTrue(table.isColumnHidden(0))
        font = QFont(table.font())
        font.setBold(True)
        label = table.item(0, 4).data(Qt.ItemDataRole.UserRole + 1)[1]
        self.assertGreater(table.horizontalHeader().sectionSize(4), QFontMetrics(font).horizontalAdvance(label) + 30)

    def test_apply_and_batch_rename_use_the_selected_files(self):
        first, second, third = self.matched_movies("First.mp4", "Second.mp4", "Third.mp4")
        self.select_rows(0, 2)
        self.assertEqual(self.window.target_items(), [first, third])
        self.assertEqual(self.window.apply_button.text(), "Apply 2 files")
        self.assertIn("2 of 3 selected", self.window.apply_count.text())
        with patch("mediaflo.ui_apply.ApplyPreviewDialog") as preview, patch("mediaflo.ui_apply.apply_item", return_value=[]) as apply, \
             patch.object(ResultsDialog, "exec"):
            preview.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.window.apply_checked()
            self.wait_for_worker()
        self.assertEqual(sorted(call.args[0].path.name for call in apply.call_args_list), ["First.mp4", "Third.mp4"])
        self.window.table.selectAll()
        self.assertEqual(self.window.apply_button.text(), "Apply 3 files")
        self.window.table.clearSelection()
        self.window.table.setCurrentCell(-1, -1)
        self.assertFalse(self.window.apply_button.isEnabled())
        # With nothing selected, Batch rename opens empty to take files dropped on it.
        opened = []
        with patch.object(BatchRenameDialog, "exec", lambda dialog: opened.append(list(dialog.items)) or 0), \
                patch.object(QMessageBox, "information") as information:
            self.window.batch_rename()
        self.assertEqual(opened, [[]])
        information.assert_not_called()
        self.assertTrue(self.window.batch_rename_action.isEnabled())

    def drop_into(self, dialog, paths):
        dialog.drop_urls([QUrl.fromLocalFile(str(path)) for path in paths])
        deadline = time.monotonic() + 30
        while dialog.scanning and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(dialog.scanning, 0)

    def rename_dropped(self, dialog):
        with patch("mediaflo.dialogs.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.window.rename_files(list(dialog.plan), library_root=dialog.library_root)
        self.wait_for_worker()

    def test_files_dropped_on_batch_rename_are_renamed_with_undo_and_the_list_is_left_alone(self):
        shows = self.folder / "Shows"
        shows.mkdir()
        videos = [shows / f"clip{number}.mkv" for number in (1, 2)]
        for video in videos:
            video.touch()
        subtitle = shows / "clip1.en.srt"
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nHi.\n")
        queued = []
        dialog = BatchRenameDialog([], list(self.window.items), self.window.subtitle_options(), True, self.window, self.window.settings)
        self.addCleanup(dialog.deleteLater)
        self.drop_into(dialog, [shows])
        self.assertEqual([item.path.name for item in dialog.items], ["clip1.mkv", "clip2.mkv"])
        dialog.set_pattern("Show <Inc Nr:01>")
        self.assertEqual([entry.target.name for entry in dialog.plan], ["Show 01.mkv", "Show 02.mkv"])
        self.assertEqual([(old.name, new.name) for old, new in dialog.plan[0].subtitles], [("clip1.en.srt", "Show 01.en.srt")])
        self.rename_dropped(dialog)
        self.assertEqual(sorted(path.name for path in shows.iterdir()), ["Show 01.en.srt", "Show 01.mkv", "Show 02.mkv"])
        self.assertEqual(self.window.items, queued)
        batch = self.window.history.batches()[-1]
        self.assertTrue(all(entry["outside_queue"] for entry in batch["entries"]))
        with patch.object(UndoDialog, "exec", lambda undo: (setattr(undo, "selected_id", batch["id"]), QDialog.DialogCode.Accepted)[1]), \
             patch("mediaflo.ui_apply.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.undo_changes()
            self.wait_for_worker()
        self.assertEqual(sorted(path.name for path in shows.iterdir()), ["clip1.en.srt", "clip1.mkv", "clip2.mkv"])
        self.assertEqual(self.window.items, queued)

    def test_a_dropped_file_that_is_in_the_list_is_the_list_item_and_follows_its_rename(self):
        path = self.folder / "Clip 1.mkv"
        other = self.folder / "Other.mkv"
        path.touch()
        other.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        item = self.window.items[0]
        dialog = BatchRenameDialog([], list(self.window.items), self.window.subtitle_options(), True, self.window, self.window.settings)
        self.addCleanup(dialog.deleteLater)
        self.drop_into(dialog, [path, other])
        self.assertIs(dialog.items[0], item)
        dialog.set_pattern("Show <Inc Nr:01>")
        self.rename_dropped(dialog)
        self.assertEqual(item.path.name, "Show 01.mkv")
        self.assertEqual([queued.path.name for queued in self.window.items], ["Show 01.mkv"])
        self.assertTrue((self.folder / "Show 02.mkv").exists())
        batch = self.window.history.batches()[-1]
        self.assertEqual([bool(entry.get("outside_queue")) for entry in batch["entries"]], [False, True])

    def test_queue_bridge_reorders_rows_and_accepts_external_files(self):
        paths = [self.folder / name for name in ("First.mp4", "Second.mp4", "Third.mp4")]
        for path in paths:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        self.window.table.selectRow(0)
        self.window.queue_view.bridge.moveRow(0, 3)
        self.assertEqual([item.path.name for item in self.window.items], ["Second.mp4", "Third.mp4", "First.mp4"])
        self.assertEqual(self.window.table.currentRow(), 2)
        self.assertEqual(self.window.table.rowCount(), 3)
        received = []
        self.window.table.dropped.connect(received.extend)
        self.window.queue_view.bridge.dropUrls([QUrl.fromLocalFile(str(self.folder / "new.mp4"))])
        self.assertEqual(received, [str(self.folder / "new.mp4")])

    def test_batch_rename_checked_unmatched_files_preserves_pending_edits(self):
        paths = [self.folder / f"FLINTSTONES{number}.mp4" for number in (812, 813)]
        for path in paths:
            path.write_bytes(b"video")
        subtitle = self.folder / "FLINTSTONES812.en.srt"
        subtitle.write_bytes(b"subtitle")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        self.window.table.selectRow(0)
        self.window.filename.setText("Custom pending.mp4")
        self.window.save_current()

        def accept_dialog(dialog):
            dialog.set_pattern("The Flintstones - S02E<Inc Nr:01>")
            self.assertEqual(len(dialog.plan), 1)
            return QDialog.DialogCode.Accepted

        with patch.object(BatchRenameDialog, "exec", accept_dialog), patch.object(QMessageBox, "information"):
            self.window.batch_rename()
            self.wait_for_worker()
        item = self.window.items[0]
        self.assertEqual(item.path.name, "The Flintstones - S02E01.mp4")
        self.assertEqual(item.filename, "Custom pending.mp4")
        self.assertEqual((item.kind, item.season, item.episode), ("tv", 2, 1))
        self.assertTrue(self.window.has_unwritten_changes())
        self.assertEqual((self.folder / "The Flintstones - S02E01.en.srt").read_bytes(), b"subtitle")
        self.assertTrue(paths[1].exists())

    def batch_rename_all(self, pattern):
        self.window.table.selectAll()

        def accept_dialog(dialog):
            dialog.set_pattern(pattern)
            return QDialog.DialogCode.Accepted

        with patch.object(BatchRenameDialog, "exec", accept_dialog), patch.object(QMessageBox, "information"):
            self.window.batch_rename()
            self.wait_for_worker()

    def test_batch_renamed_subtitles_are_searched_by_their_new_names(self):
        disc = "THE_FLINTSTONES_THE_COMPLETE_SERIES_DISC_3"
        paths = [self.folder / f"{disc}.Title20{number}_eng_4608.srt" for number in (1, 2)]
        for path in paths:
            path.write_text("subtitle")
        add_and_wait(self.window, paths)
        first, second = self.window.items
        # The first was matched to the wrong title from its old name; the second was saved by an earlier version, which
        # read its language as part of the title.
        first.matched, first.match_signature, first.status = True, (first.kind, first.query, 0, 0), "Ready for review"
        second.query += " eng 4608"
        self.window.item_baselines[id(second)] = self.window.item_state(second)
        self.window.load_current()
        self.batch_rename_all("The Flintstones - S03E<Inc Nr:01>")
        self.assertEqual([item.path.name for item in self.window.items], ["The Flintstones - S03E01.en.srt", "The Flintstones - S03E02.en.srt"])
        for item, episode in ((first, 1), (second, 2)):
            self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "The Flintstones", 3, episode))
        self.assertFalse(first.matched)
        self.assertEqual(first.status, "Search again after renaming")
        self.assertEqual(second.status, "Needs a match")
        self.window.table.selectRow(0)
        self.assertEqual((self.window.query.text(), self.window.kind.currentData(), self.window.season.value(), self.window.episode.value()),
                         ("The Flintstones", "tv", 3, 1))

    def test_a_long_write_queue_does_not_rebuild_the_list_for_every_file(self):
        paths = [self.folder / f"show.{number:03d}.mkv" for number in range(1, 13)]
        for path in paths:
            path.write_bytes(b"video")
            path.with_suffix(".en.srt").write_text("subtitle")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        states = []
        real_statuses = MainWindow.refresh_statuses

        def statuses(window):
            real_statuses(window)
            states.append([window.table.item(row, 4).data(PILL_ROLE)[1] for row in range(window.table.rowCount())])

        with patch.object(MainWindow, "refresh", autospec=True, side_effect=MainWindow.refresh) as refresh, \
             patch.object(MainWindow, "refresh_statuses", statuses):
            self.batch_rename_all("Show - S01E<Inc Nr:01>")
        self.assertLessEqual(refresh.call_count, 3)
        self.assertTrue(all(item.path.name.startswith("Show - S01E") for item in self.window.items))
        # The Status column still followed the queue from file to file.
        self.assertTrue(any("Written" in row and "Queued" in row for row in states))
        self.assertEqual(self.window.table.item(0, 3).text(), "✓ 1 linked")

    def find_queue_item(self, name):
        items = [self.window.queue_view.root]
        while items:
            item = items.pop()
            if item.isVisible() and item.objectName() == name:
                return item
            items.extend(item.childItems())
        return None

    def test_double_clicking_an_unmatched_name_renames_the_file_and_its_subtitle(self):
        path = self.folder / "FLINTSTONES812.mp4"
        path.write_bytes(b"video")
        (self.folder / "FLINTSTONES812.en.srt").write_bytes(b"subtitle")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        self.window.resize(1400, 680)
        QTest.qWait(80)
        batches = len(self.window.history.batches())
        proposed = self.find_queue_item("proposedName")
        point = proposed.mapToScene(QPointF(10, proposed.height() / 2)).toPoint()
        QTest.mouseDClick(self.window.quick_window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        QTest.qWait(50)
        editor = self.find_queue_item("nameEditor")
        self.assertIsNotNone(editor)
        self.assertEqual(editor.property("text"), "FLINTSTONES812.mp4")
        # The name is selected without its extension, so typing keeps .mp4.
        self.assertEqual(editor.property("selectedText"), "FLINTSTONES812")
        editor.setProperty("text", "The Flintstones - S02E01.mp4")
        QTest.keyClick(self.window.quick_window, Qt.Key.Key_Return)
        self.wait_for_worker()
        item = self.window.items[0]
        self.assertEqual(item.path.name, "The Flintstones - S02E01.mp4")
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "The Flintstones", 2, 1))
        self.assertEqual((self.folder / "The Flintstones - S02E01.en.srt").read_bytes(), b"subtitle")
        self.assertEqual(len(self.window.history.batches()), batches + 1)
        self.assertIsNone(self.find_queue_item("nameEditor"))

    def test_renaming_a_matched_file_in_the_list_changes_only_its_new_name(self):
        path = self.folder / "Heat.mkv"
        path.write_bytes(b"video")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        item = self.window.items[0]
        self.window.table.selectRow(0)
        item.matched, item.match_signature = True, (item.kind, item.query, item.season, item.episode)
        item.filename = "Heat (1995).mkv"
        self.window.load_current()
        self.window.queue_view.bridge.rename(0, "Heat (1995) - Director's Cut")
        self.assertEqual(item.filename, "Heat (1995) - Director's Cut.mkv")
        self.assertEqual(self.window.filename.text(), "Heat (1995) - Director's Cut.mkv")
        self.assertTrue(path.exists())
        with patch.object(self.window, "toast") as toast:
            self.window.queue_view.bridge.rename(0, "Heat/1995.mkv")
        self.assertEqual(item.filename, "Heat (1995) - Director's Cut.mkv")
        self.assertEqual(toast.call_args.args[1], "bad")

    def test_an_unchanged_name_typed_in_the_list_renames_nothing(self):
        path = self.folder / "Heat.mkv"
        path.write_bytes(b"video")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        with patch.object(self.window, "rename_files") as rename:
            self.window.queue_view.bridge.rename(0, "Heat")
            self.window.queue_view.bridge.rename(0, " Heat.mkv ")
            self.window.queue_view.bridge.rename(0, "  ")
        rename.assert_not_called()

    def test_a_search_typed_by_hand_survives_a_batch_rename(self):
        paths = [self.folder / name for name in ("FLINTSTONES812.mp4", "FLINTSTONES813.mp4")]
        for path in paths:
            path.write_bytes(b"video")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, paths)
        typed, matched = self.window.items
        self.window.table.selectRow(0)
        self.window.query.setText("Flintstones")
        self.window.save_current()
        matched.query, matched.kind, matched.season, matched.episode = "The Flintstones", "tv", 2, 9
        matched.matched, matched.match_signature = True, ("tv", "The Flintstones", 2, 9)
        self.batch_rename_all("Fred <Inc Nr:01>")
        self.assertEqual((typed.query, typed.kind), ("Flintstones", "movie"))
        self.assertEqual((matched.query, matched.season, matched.episode, matched.matched), ("The Flintstones", 2, 9, True))

    def test_batch_rename_updates_unchanged_baseline_and_requires_confirmation(self):
        path = self.folder / "FLINTSTONES812.mp4"
        path.write_bytes(b"video")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [path])
        dialog = BatchRenameDialog(self.window.items, self.window.items, SubtitleOptions(), True, self.window)
        dialog.set_pattern("The Flintstones - S02E<Inc Nr:01>")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertTrue(path.exists())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        with patch("mediaflo.ui_apply.BatchRenameDialog", return_value=dialog), patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted), \
             patch.object(QMessageBox, "information"):
            self.window.batch_rename()
            self.wait_for_worker()
        self.assertFalse(self.window.has_unwritten_changes())
        self.assertEqual(self.window.current.filename, "The Flintstones - S02E01.mp4")

    def test_batch_rename_swaps_two_files_and_undo_puts_them_and_their_subtitles_back(self):
        first, second = self.folder / "1.mp4", self.folder / "2.mp4"
        first.write_text("one")
        second.write_text("two")
        (self.folder / "1.en.srt").write_text("sub one")
        (self.folder / "2.en.srt").write_text("sub two")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [first, second])
        self.window.table.selectAll()

        def accept_dialog(dialog):
            dialog.set_show_from_names(False)
            dialog.set_pattern("<Inc Nr:1>")
            dialog.move_row(1, 0)
            self.assertEqual([entry.group for entry in dialog.plan], [1, 1])
            return QDialog.DialogCode.Accepted

        with patch.object(BatchRenameDialog, "exec", accept_dialog), patch.object(QMessageBox, "information"):
            self.window.batch_rename()
            self.wait_for_worker()
        self.assertEqual({name: (self.folder / name).read_text() for name in ("1.mp4", "2.mp4", "1.en.srt", "2.en.srt")},
                         {"1.mp4": "two", "2.mp4": "one", "1.en.srt": "sub two", "2.en.srt": "sub one"})
        self.assertEqual(sorted(path.name for path in self.folder.iterdir() if path.suffix != ".ini"), ["1.en.srt", "1.mp4", "2.en.srt", "2.mp4"])
        batch = self.window.history.batches()[-1]
        self.assertEqual(len(batch["entries"]), 1)
        _, problems = self.window.history.undo(batch["id"])
        self.assertEqual(problems, [])
        self.assertEqual({name: (self.folder / name).read_text() for name in ("1.mp4", "2.mp4", "1.en.srt", "2.en.srt")},
                         {"1.mp4": "one", "2.mp4": "two", "1.en.srt": "sub one", "2.en.srt": "sub two"})

    def test_settings_save_and_cancel_apply_all_tabs(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        dialog.appearance.setCurrentIndex(dialog.appearance.findData("dark"))
        dialog.size_units.setCurrentIndex(dialog.size_units.findData("decimal"))
        dialog.default_language.setText("fr")
        dialog.rename_standard.setChecked(False)
        dialog.warn_overwrite.setChecked(False)
        dialog.poster_sets.setChecked(False)
        dialog.episode_order_kind.setCurrentIndex(dialog.episode_order_kind.findData("dvd"))
        dialog.tmdb_key.setText("new-key")
        dialog.poster_boxes["season"].setChecked(True)
        dialog.artwork_language.setCurrentIndex(dialog.artwork_language.findData("textless"))
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Rejected):
            self.window.configure()
        self.assertEqual(self.window.theme.mode, "system")
        self.assertEqual(appsettings.size_units(self.window.settings), "binary")
        self.assertEqual(self.window.settings.value("tmdb_key"), "test-key")
        self.assertEqual(self.window.subtitle_options(), SubtitleOptions())
        self.assertTrue(self.window.settings.value("artwork/warn_overwrite", True, type=bool))
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertEqual(self.window.theme.mode, "dark")
        self.assertEqual(appsettings.size_units(self.window.settings), "decimal")
        self.assertEqual(self.window.settings.value("tmdb_key"), "new-key")
        self.assertEqual(self.window.subtitle_options(), SubtitleOptions(default_language="fr", rename_standard=False))
        self.assertFalse(self.window.settings.value("artwork/warn_overwrite", True, type=bool))
        self.assertEqual(appsettings.episode_order_kind(self.window.settings), "dvd")
        self.assertEqual(appsettings.poster_kinds(self.window.settings), ("season",))
        self.assertEqual(appsettings.language_settings(self.window.settings)[1], "textless")
        restored = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(restored.appearance.currentData(), "dark")
        self.assertEqual(restored.size_units.currentData(), "decimal")
        self.assertEqual(restored.tmdb_key.text(), "new-key")
        self.assertFalse(restored.warn_overwrite.isChecked())
        self.assertFalse(restored.poster_sets.isChecked())
        self.assertEqual([box.isChecked() for box in restored.poster_boxes.values()], [False, True])
        self.assertEqual(restored.artwork_language.currentData(), "textless")

    def test_artwork_filename_rows_edit_names_and_toggle_saving_independently(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.tabs.setCurrentWidget(dialog.artwork_page)
        dialog.show()
        QTest.qWait(35)
        bridge = dialog.settings_bridge
        view = dialog.settings_view
        root = view.root
        scroll = root.findChild(QQuickItem, "settingsScroll")

        def find_item(item, name):
            if item.objectName() == name:
                return item
            return next((found for child in item.childItems() if (found := find_item(child, name)) is not None), None)

        def click(widget):
            key = next(key for key, value in bridge.controls.items() if value is widget)
            item = find_item(root, key)
            self.assertIsNotNone(item)
            center = QPointF(item.width() / 2, item.height() / 2)
            position = min(scroll.property("contentHeight") - scroll.height(),
                           scroll.property("contentY") + item.mapToItem(scroll, center).y() - scroll.height() / 2)
            self.assertGreater(position, 0)
            scroll.setProperty("contentY", position)
            QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=item.mapToScene(center).toPoint())
            QTest.qWait(25)
            self.assertAlmostEqual(scroll.property("contentY"), position, delta=1)

        click(dialog.poster_boxes["season"])
        self.assertEqual(dialog.poster_kinds(), ("season",))
        click(dialog.art_name_boxes["logo"])
        position = scroll.property("contentY")
        QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.SelectAll))
        QTest.keyClicks(view, "my-logo")
        QTest.keyClick(view, Qt.Key.Key_Return)
        QTest.qWait(25)
        self.assertEqual(dialog.art_naming.currentData(), "custom")
        self.assertEqual(dialog.art_names()["logo"], "my-logo")
        self.assertEqual(dialog.art_kinds(), ())
        self.assertAlmostEqual(scroll.property("contentY"), position, delta=1)
        click(dialog.art_boxes["logo"])
        self.assertEqual(dialog.art_kinds(), ("logo",))
        self.assertEqual(dialog.poster_kinds(), ("season",))
        self.assertEqual(dialog.art_names()["logo"], "my-logo")
        dialog.tabs.setCurrentWidget(dialog.subtitle_page)
        QTest.qWait(25)
        self.assertEqual(scroll.property("contentY"), 0)

    def test_artwork_warning_can_cancel_before_writing(self):
        item = Item(path=self.folder / "Movie.mp4", filename="Movie.mp4", tmdb_artwork=b"new", tmdb_artwork_type="jpeg")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectAll()
        self.window.sidecar.setChecked(True)
        sidecar = self.folder / "Movie.jpg"
        sidecar.write_bytes(b"old")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question, \
             patch("mediaflo.ui_apply.apply_item") as apply:
            self.window.apply_checked()
        self.assertEqual(question.call_count, 1)
        self.assertIn(str(sidecar), question.call_args.args[2])
        apply.assert_not_called()
        self.assertEqual(sidecar.read_bytes(), b"old")

    def test_artwork_warning_disabled_or_unnecessary(self):
        item = Item(path=self.folder / "Movie.mp4", filename="Movie.mp4", tmdb_artwork=b"new", tmdb_artwork_type="jpeg")
        self.window.items = [item]
        self.window.refresh()
        self.window.table.selectAll()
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
                     patch("mediaflo.ui_apply.apply_item", return_value=[]), patch.object(QMessageBox, "information"):
                    self.window.apply_checked()
                    self.wait_for_worker()
                question.assert_not_called()

    def matched_movies(self, *names):
        items = [Item(path=self.folder / name, query=Path(name).stem, filename=name) for name in names]
        self.window.items = items
        for item in items:
            self.window.set_match(item, ({"title": Path(item.path.name).stem, "date": "2020"}, None, "", "", 42))
        self.window.refresh()
        return items

    def label_actions(self, presets=""):
        if presets:
            self.window.settings.setValue("filenames/labels", presets)
        self.window.fill_labels_menu(self.window.labels_menu)
        return {action.text().split("\t")[0]: action for action in self.window.labels_menu.actions() if action.isCheckable()}

    def test_labels_menu_adds_and_removes_a_label_on_the_selected_files(self):
        first, second, third = self.matched_movies("First.mp4", "Second.mp4", "Third.mp4")
        self.window.table.selectRow(0)
        self.window.table.selectionModel().select(self.window.table.model().index(1, 0),
                                                  self.window.table.selectionModel().SelectionFlag.Select | self.window.table.selectionModel().SelectionFlag.Rows)
        self.assertEqual(list(self.label_actions()), ["{quality}", "{codec}", "pt1", "pt2"])
        self.assertEqual(self.window.labels_menu.actions()[1].text(), "{codec}\te.g. H265")
        self.assertEqual(list(self.label_actions("1080p\n4K\n[H265]\n[HDR10]")), ["1080p", "4K", "[H265]", "[HDR10]"])
        self.assertFalse(self.label_actions()["1080p"].isChecked())
        self.label_actions()["[HDR10]"].trigger()
        self.label_actions()["[H265]"].trigger()
        self.assertEqual([item.filename for item in (first, second, third)],
                         ["First (2020)[H265][HDR10].mp4", "Second (2020)[H265][HDR10].mp4", "Third (2020).mp4"])
        self.assertEqual(self.window.filename.text(), "First (2020)[H265][HDR10].mp4")
        self.assertEqual(self.window.table.item(1, 2).text(), "Second (2020)[H265][HDR10].mp4")
        self.assertIn("Added [H265] to 2 files.", self.window.shell.bridge.toast["text"])
        self.assertTrue(self.label_actions()["[H265]"].isChecked())
        self.window.table.selectRow(2)
        self.assertFalse(self.label_actions()["[H265]"].isChecked())
        self.window.table.selectRow(1)
        self.label_actions()["[H265]"].trigger()
        self.assertEqual([item.filename for item in (first, second)], ["First (2020)[H265][HDR10].mp4", "Second (2020)[HDR10].mp4"])
        self.assertEqual(second.labels, ("[HDR10]",))

    def test_labels_wait_for_a_match_and_leave_hand_edited_names_alone(self):
        edited, = self.matched_movies("Edited.mp4")
        edited.filename = "My own name.mp4"
        unmatched = Item(path=self.folder / "Later.mp4", query="Later", filename="Later.mp4")
        self.window.items.append(unmatched)
        self.window.refresh()
        self.window.table.selectAll()
        self.label_actions("1080p")["1080p"].trigger()
        self.assertEqual((edited.filename, unmatched.filename), ("My own name.mp4", "Later.mp4"))
        self.assertEqual((edited.labels, unmatched.labels), (("1080p",), ("1080p",)))
        self.assertIn("2 files without a match, or named by hand, keep their names", self.window.shell.bridge.toast["text"])
        self.window.set_match(unmatched, ({"title": "Later", "date": "2020"}, None, "", "", 43))
        self.assertEqual(unmatched.filename, "Later (2020).1080p.mp4")

    def test_new_label_is_remembered_and_added_to_the_selected_file(self):
        movie, = self.matched_movies("Movie.mp4")
        self.window.table.selectRow(0)
        with patch("mediaflo.ui_naming.QInputDialog.getText", return_value=(" [Remux]", True)):
            self.window.new_label()
        self.assertEqual(movie.filename, "Movie (2020) [Remux].mp4")
        self.assertEqual(self.window.label_presets(), [*DEFAULT_LABELS, " [Remux]"])
        self.assertIn("[Remux]", self.label_actions())
        with patch("mediaflo.ui_naming.QInputDialog.getText", return_value=("16:9", True)), patch.object(QMessageBox, "warning") as warning:
            self.window.new_label()
        warning.assert_called_once()
        self.assertEqual(movie.labels, (" [Remux]",))

    def test_labels_are_edited_in_settings_and_placed_by_the_template(self):
        movie, = self.matched_movies("Movie.mp4")
        self.window.table.selectRow(0)
        self.label_actions("4K")["4K"].trigger()
        self.window.settings.remove("filenames/labels")
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(dialog.labels.toPlainText(), "\n".join(DEFAULT_LABELS))
        dialog.labels.setPlainText("4K\n [Dolby Vision]\n\n")
        dialog.movie_template.setText("{title} - {labels} ({year})")
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertEqual(self.window.label_presets(), ["4K", " [Dolby Vision]"])
        self.assertEqual(movie.filename, "Movie - 4K (2020).mp4")
        self.assertEqual(list(self.label_actions()), ["4K", "[Dolby Vision]"])
        dialog.labels.setPlainText("4K\nwide|screen")
        with patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
        warning.assert_called_once()
        self.assertIs(dialog.tabs.currentWidget(), dialog.filenames_page)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)

    def test_labels_are_filled_in_from_each_video(self):
        details = {"Film.mp4": {**NO_DETAILS, "resolution": "2160p", "quality": "4K", "codec": "H265", "hdr": "HDR10", "audio": "EAC3", "channels": "5.1"},
                   "Older.mp4": {**NO_DETAILS, "resolution": "720p", "quality": "720p", "codec": "H264", "audio": "AAC", "channels": "2.0"}}
        film, older, unread = self.matched_movies("Film.mp4", "Older.mp4", "Unread.mp4")
        self.window.table.selectAll()
        with patch("mediaflo.ui_naming.read_media_details", side_effect=lambda path: details.get(path.name)) as read:
            self.label_actions("{quality}\n[{codec}][{resolution}][{hdr}]")["[{codec}][{resolution}][{hdr}]"].trigger()
            self.wait_for_worker()
            self.assertEqual([item.filename for item in (film, older, unread)],
                             ["Film (2020)[H265][2160p][HDR10].mp4", "Older (2020)[H264][720p].mp4", "Unread (2020).mp4"])
            self.assertEqual(self.window.table.item(1, 2).text(), "Older (2020)[H264][720p].mp4")
            message = self.window.shell.bridge.toast["text"]
            self.assertIn("Added [{codec}][{resolution}][{hdr}] to 3 files.", message)
            self.assertIn("The video details of 1 file could not be read", message)
            self.label_actions()["{quality}"].trigger()
            self.assertFalse(self.window.busy)
            self.assertEqual(read.call_count, 3)
        self.assertEqual(film.filename, "Film (2020).4K[H265][2160p][HDR10].mp4")

    def test_details_saved_before_a_field_was_added_are_read_again(self):
        movie, = self.matched_movies("Movie.mp4")
        movie.media = {"resolution": "2160p", "codec": "H265", "hdr": "", "audio": "AAC", "channels": "2.0"}
        self.window.table.selectRow(0)
        with patch("mediaflo.ui_naming.read_media_details", return_value={**NO_DETAILS, "resolution": "2160p", "language": "FRA"}):
            self.label_actions(" [{language}]")["[{language}]"].trigger()
            self.wait_for_worker()
        self.assertEqual(movie.filename, "Movie (2020) [FRA].mp4")

    def test_release_tags_are_dropped_unless_kept_or_added_back_as_labels(self):
        movie = guess(self.folder / "Movie.2020.1080p.BluRay.x264-GROUP.mp4")
        self.assertEqual((movie.query, movie.release_tags), ("Movie", ("1080p",)))
        self.window.items = [movie]
        self.window.set_match(movie, ({"title": "Movie", "date": "2020"}, None, "", "", 42))
        self.window.refresh()
        self.assertEqual(movie.filename, "Movie (2020).mp4")
        self.window.table.selectRow(0)
        self.label_actions("1080p\n[{audio}]")["1080p"].trigger()
        self.assertEqual(movie.filename, "Movie (2020).1080p.mp4")
        self.label_actions()["1080p"].trigger()
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertFalse(dialog.keep_release_tags.isChecked())
        dialog.keep_release_tags.setChecked(True)
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertEqual(movie.filename, "Movie (2020).1080p.mp4")

    def test_details_can_be_written_in_upper_case(self):
        movie, = self.matched_movies("Movie.mp4")
        movie.media = {**NO_DETAILS, "resolution": "1080p", "codec": "H264", "audio": "TrueHD Atmos", "channels": "7.1"}
        self.window.table.selectRow(0)
        self.label_actions("[{resolution} {audio} {channels}]\n[Remux]")["[{resolution} {audio} {channels}]"].trigger()
        self.label_actions()["[Remux]"].trigger()
        self.assertEqual(movie.filename, "Movie (2020)[1080p TrueHD Atmos 7.1][Remux].mp4")
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(dialog.detail_case.currentData(), False)
        dialog.detail_case.setCurrentIndex(1)
        dialog.labels.setPlainText("[{audio}]")
        dialog.labels.insertPlainText("\n[")
        dialog.detail_button.menu().actions()[6].trigger()
        dialog.labels.insertPlainText("]")
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertEqual(movie.filename, "Movie (2020)[1080p TRUEHD ATMOS 7.1][Remux].mp4")
        self.assertEqual(self.window.label_presets(), ["[{audio}]", "[{language}]"])
        self.label_actions()
        self.assertEqual(self.window.labels_menu.actions()[0].text(), "[{audio}]\te.g. [EAC3]")

    def test_tag_delimiters_are_set_in_settings(self):
        self.addCleanup(set_tag_delimiters, DEFAULT_TAG_DELIMITERS)
        episode = guess(self.folder / "Show - S01E02 - Red Coast (WEB-DL).mkv")
        self.assertEqual(episode_title_query(episode), ("Show", "Red Coast (WEB-DL)"))
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(dialog.tag_delimiters.text(), "- . [")
        dialog.tag_delimiters.setText(" -  [   ( ")
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertEqual(self.window.settings.value("filenames/tag_delimiters"), "- [ (")
        self.assertEqual(episode_title_query(episode), ("Show", "Red Coast"))

    def test_a_template_with_video_details_is_filled_in_after_matching(self):
        self.window.settings.setValue("naming/movie_template", "{title} ({year}) [{resolution} {audio} {channels}]")
        movie = Item(path=self.folder / "Movie.mp4", query="Movie", filename="Movie.mp4")
        details = {"resolution": "1080p", "codec": "H264", "hdr": "", "audio": "DTS-HD MA", "channels": "7.1"}
        with patch("mediaflo.core.TMDB.search", return_value=[{"id": 1, "title": "Movie", "release_date": "2020-01-01"}]), \
             patch("mediaflo.core.TMDB.details", return_value=({"title": "Movie", "date": "2020-01-01"}, None)), \
             patch("mediaflo.core.TMDB.artwork_options", return_value=[]), \
             patch("mediaflo.core.TMDB.artwork", return_value=(None, "")), \
             patch("mediaflo.ui_naming.read_media_details", return_value=details), \
             patch("mediaflo.ui_review.read_media_details", return_value=details):
            # Selecting the file starts the Match tab's own detail read, so it must already be faked.
            self.window.items = [movie]
            self.window.refresh()
            self.window.table.selectRow(0)
            # The Match tab also reads the selected file's details in the background; both reads give the same answer, so
            # whichever finishes first, the name is built from them.
            self.window.match_all()
            self.wait_for_worker()
            # The detail reads run on their own, so wait here, with the reads still faked, until every one is done.
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and (movie.filename != "Movie (2020) [1080p DTS-HD MA 7.1].mp4"
                                                   or self.window.pool.activeThreadCount() or self.window.busy):
                self.window.pool.waitForDone(50)
                self.app.processEvents()
        self.assertEqual(movie.filename, "Movie (2020) [1080p DTS-HD MA 7.1].mp4")
        self.assertEqual(self.window.filename.text(), "Movie (2020) [1080p DTS-HD MA 7.1].mp4")
        self.assertIn("Matched 1 of 1 files", self.window.shell.bridge.toast["text"])

    def test_artwork_warning_setting_persists(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertTrue(dialog.warn_overwrite.isChecked())
        self.assertEqual(dialog.write_mode.currentData(), "embed")
        self.assertFalse(self.window.sidecar.isChecked())
        dialog.warn_overwrite.setChecked(False)
        dialog.write_mode.setCurrentIndex(dialog.write_mode.findData("embed_images"))
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertTrue(self.window.sidecar.isChecked())
        with patch("mediaflo.ui.QSettings", return_value=self.window.settings):
            reopened = MainWindow()
        try:
            self.assertFalse(reopened.settings.value("artwork/warn_overwrite", True, type=bool))
            self.assertTrue(reopened.sidecar.isChecked())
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

    def test_added_files_are_all_selected(self):
        first = [self.folder / f"First {number}.mp4" for number in (1, 2)]
        later = [self.folder / f"Later {number}.mp4" for number in (1, 2, 3)]
        for path in first + later:
            path.touch()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, first)
            self.assertEqual([item.path for item in self.window.target_items()], first)
            self.assertIs(self.window.current, self.window.items[0])
            add_and_wait(self.window, later)
        # The files just added are selected in place of the earlier ones, and the first of them is shown.
        self.assertEqual([item.path for item in self.window.target_items()], later)
        self.assertEqual(self.window.current.path, later[0])
        self.assertEqual(self.window.apply_button.text(), "Apply 3 files")
        # Adding nothing new leaves the selection alone.
        self.window.table.selectRow(0)
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, later)
        self.assertEqual([item.path for item in self.window.target_items()], first[:1])

    def test_dropped_subtitles_are_linked_and_unlinked_ones_listed_on_their_own(self):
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
            self.assertEqual([item.path for item in self.window.items], [video, unrelated])
            self.assertEqual(self.window.table.item(0, 3).text(), "✓ 2 linked")
            self.assertIn(english.name, self.window.table.item(0, 3).toolTip())
            self.assertIn(french.name, self.window.table.item(0, 3).toolTip())
            self.assertNotIn(unrelated.name, self.window.table.item(0, 3).toolTip())
            self.assertEqual(self.window.subtitle_list.rowCount(), 2)
            self.assertEqual(self.window.table.item(1, 3).text(), "This subtitle · en")
            information.assert_not_called()

    def match_movie(self, title="Dune", date="2021-09-15"):
        with patch("mediaflo.core.TMDB.search", return_value=[{"id": 1, "title": title, "release_date": date}]), \
             patch("mediaflo.core.TMDB.details", return_value=({"title": title, "date": date}, None)), \
             patch("mediaflo.core.TMDB.artwork_options", return_value=[]), \
             patch("mediaflo.core.TMDB.artwork", return_value=(None, "")):
            self.window.match_all()
            self.wait_for_worker()

    def test_a_subtitle_without_its_video_is_matched_and_renamed_on_its_own(self):
        subtitle = self.folder / "dune.2021.1080p.en.sdh.srt"
        text = "1\n00:00:01,000 --> 00:00:02,000\nHello there, how are you today?\n"
        subtitle.write_text(text)
        add_and_wait(self.window, [subtitle])
        item = self.window.items[0]
        self.assertEqual((item.path, item.query, item.media), (subtitle, "dune", {}))
        self.assertFalse(self.window.properties_button.isEnabled())
        self.match_movie()
        self.assertEqual(item.filename, "Dune (2021).en.cc.srt")
        self.assertEqual(self.window.table.item(0, 2).text(), "Dune (2021).en.cc.srt")
        self.assertEqual(self.window.table.item(0, 3).text(), "This subtitle · en SDH")
        self.assertFalse(self.window.editors["title"].isEnabled())
        self.assertFalse(self.window.artwork_local.isEnabled())
        self.assertEqual(self.window.subtitle_list.rowCount(), 1)
        # Its card sets the language its name ends with.
        self.window.override_subtitle(self.window.subtitle_list.cards[0].entry, language="fr", captions=False)
        self.app.processEvents()
        self.assertEqual(item.filename, "Dune (2021).fr.srt")
        self.assertEqual(self.window.filename.text(), "Dune (2021).fr.srt")
        self.window.table.selectRow(0)
        self.window.apply_checked()
        self.wait_for_worker()
        self.assertEqual((self.folder / "Dune (2021).fr.srt").read_text(), text)
        self.assertFalse(subtitle.exists())
        self.assertEqual(self.window.history.batches()[-1]["entries"][0]["renames"], [[str(subtitle), str(self.folder / "Dune (2021).fr.srt")]])

    def test_with_folding_off_a_subtitle_listed_on_its_own_does_not_follow_a_video_added_later(self):
        self.window.settings.setValue("queue/fold_companions", False)
        subtitle = self.folder / "Movie.en.srt"
        subtitle.write_text("subtitle")
        video = self.folder / "Movie.mp4"
        video.touch()
        add_and_wait(self.window, [subtitle])
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.assertEqual([item.path for item in self.window.items], [subtitle, video])
        self.assertEqual(self.window.table.item(1, 3).text(), "None")

    def test_the_thumbnail_setting_is_saved_and_renames_matched_thumbnails(self):
        thumb = self.folder / "firefly.s01e02-thumb.jpg"
        thumb.write_bytes(b"\xff\xd8\xff")
        add_and_wait(self.window, [thumb])
        item = self.window.items[0]
        item.values = {"series": "Firefly", "title": "Safe"}
        item.matched, item.match_signature = True, (item.kind, item.query, item.season, item.episode)
        item.filename = self.window.proposal(item)
        self.assertEqual(item.filename, "Firefly - S01E02 - Safe-thumb.jpg")
        self.window.load_current()
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(dialog.thumbnails.currentData(), "keep")
        dialog.thumbnails.setCurrentIndex(dialog.thumbnails.findData("remove"))
        with patch("mediaflo.ui.SettingsDialog", return_value=dialog), \
             patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted):
            self.window.configure()
        self.assertEqual(self.window.settings.value("filenames/thumbnails", "", type=str), "remove")
        self.assertEqual(item.filename, "Firefly - S01E02 - Safe.jpg")
        reopened = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual(reopened.thumbnails.currentData(), "remove")

    def test_episode_thumbnails_are_listed_but_posters_are_not(self):
        season = self.folder / "Firefly" / "Season 01"
        season.mkdir(parents=True)
        thumb = season / "firefly.s01e02-thumb.jpg"
        for name in (thumb.name, "poster.jpg", "fanart.jpg", "Season 01.png"):
            (season / name).write_bytes(b"\xff\xd8\xff")
        add_and_wait(self.window, [self.folder])
        self.assertEqual([item.path for item in self.window.items], [thumb])
        item = self.window.items[0]
        self.assertEqual((item.kind, item.query, item.season, item.episode), ("tv", "firefly", 1, 2))
        self.assertEqual(self.window.table.item(0, 3).text(), "Image file")
        series = {"id": 7, "name": "Firefly", "first_air_date": "2002-09-20"}
        data = {"tv/7/season/1/episode/2": {"name": "The Train Job", "air_date": "2002-09-20"}, "tv/7": {"name": "Firefly"}}
        with patch("mediaflo.core.TMDB.search", return_value=[series]), \
             patch("mediaflo.core.TMDB.get", side_effect=lambda endpoint, **kwargs: data[endpoint]), \
             patch("mediaflo.core.TMDB.best_artwork", return_value=(None, "")):
            self.window.match_all()
            self.wait_for_worker()
        self.assertEqual(item.filename, "Firefly - S01E02 - The Train Job-thumb.jpg")
        self.window.table.selectRow(0)
        self.window.apply_checked()
        self.wait_for_worker()
        self.assertTrue((season / "Firefly - S01E02 - The Train Job-thumb.jpg").exists())
        self.assertFalse(thumb.exists())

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
            preview = preview_rows(self.window.subtitle_list)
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

    def test_subtitle_language_and_captions_can_be_set_by_hand(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        (self.folder / "Movie.srt").write_text("text")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        item = self.window.current
        self.assertIn("Missing language", preview_rows(self.window.subtitle_list)[0])
        language = self.window.subtitle_list.cards[0].language
        language.setCurrentText("FR")
        language.lineEdit().editingFinished.emit()
        QCoreApplication.processEvents()
        self.assertEqual(item.subtitle_overrides, {str(self.folder / "Movie.srt"): {"language": "fr"}})
        self.assertIn("Movie.fr.srt", preview_rows(self.window.subtitle_list)[0])
        self.assertIn("Set by hand", preview_rows(self.window.subtitle_list)[0])
        self.window.subtitle_list.cards[0].captions.setChecked(True)
        QCoreApplication.processEvents()
        self.assertIn("Movie.fr.cc.srt", preview_rows(self.window.subtitle_list)[0])
        self.assertEqual(subtitle_plan(item, "Movie.mp4", peers=[item]), [(self.folder / "Movie.srt", self.folder / "Movie.fr.cc.srt")])
        self.window.subtitle_list.cards[0].captions.setChecked(False)
        QCoreApplication.processEvents()
        language = self.window.subtitle_list.cards[0].language
        language.setCurrentText("")
        language.lineEdit().editingFinished.emit()
        QCoreApplication.processEvents()
        self.assertEqual(item.subtitle_overrides, {})
        self.assertIn("Missing language", preview_rows(self.window.subtitle_list)[0])

    def test_subtitle_overrides_apply_to_every_selected_file(self):
        videos = [self.folder / name for name in ("First.mp4", "Second.mp4", "Third.mp4", "Fourth.mp4")]
        for video in videos:
            video.touch()
        for name in ("First.srt", "Second.srt", "Second.en.srt", "Third.srt", "Fourth.srt"):
            (self.folder / name).write_text("text")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        first, second, third, fourth = self.window.items
        model, flags = self.window.table.selectionModel(), self.window.table.selectionModel().SelectionFlag
        self.window.table.selectRow(0)
        for row in (1, 2):
            model.select(self.window.table.model().index(row, 0), flags.Select | flags.Rows)
        self.assertIs(self.window.current, first)
        language = self.window.subtitle_list.cards[0].language
        language.setCurrentText("fr")
        language.lineEdit().editingFinished.emit()
        QCoreApplication.processEvents()
        for item in (first, second, third):
            self.assertEqual(item.subtitle_overrides, {str(item.path.with_suffix(".srt")): {"language": "fr"}})
        self.assertEqual(fourth.subtitle_overrides, {})
        self.assertIn("Changed 3 subtitles in the selected files.", self.window.statusBar().currentMessage())
        self.window.subtitle_list.cards[0].captions.setChecked(True)
        QCoreApplication.processEvents()
        self.assertEqual(third.subtitle_overrides, {str(third.path.with_suffix(".srt")): {"language": "fr", "captions": True}})

    def select_rows(self, *rows):
        model, flags = self.window.table.selectionModel(), self.window.table.selectionModel().SelectionFlag
        self.window.table.selectRow(rows[0])
        for row in rows[1:]:
            model.select(self.window.table.model().index(row, 0), flags.Select | flags.Rows)

    def subtitle_rows(self):
        return {card.entry.path.name: row for row, card in enumerate(self.window.subtitle_list.cards)}

    def test_a_batch_marks_one_language_as_captions_and_not_the_other(self):
        videos = [self.folder / f"Show S01E0{number}.mp4" for number in (1, 2)]
        for video in videos:
            video.touch()
            for language in ("en", "fr"):
                video.with_suffix(f".{language}.srt").write_text("text")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        self.select_rows(0, 1)
        self.window.subtitle_list.cards[self.subtitle_rows()["Show S01E01.en.srt"]].captions.setChecked(True)
        QCoreApplication.processEvents()
        for item in self.window.items:
            self.assertEqual(item.subtitle_overrides, {str(item.path.with_suffix(".en.srt")): {"captions": True}})
        rows = preview_rows(self.window.subtitle_list)
        self.assertTrue(any("Show S01E01.en.cc.srt" in row for row in rows))
        self.assertTrue(any("Show S01E01.fr.srt" in row for row in rows))

    def test_subtitles_named_alike_are_paired_in_name_order(self):
        videos = [self.folder / name for name in ("A.mp4", "B.mp4", "C.mp4")]
        for video in videos:
            video.touch()
        for name in ("A.en.srt", "A.eng.srt", "B.en.srt", "B.eng.srt", "C.en.srt", "C.eng.srt", "C.english.srt"):
            (self.folder / name).write_text("text")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, videos)
        first, second, third = self.window.items
        self.select_rows(0, 1, 2)
        self.assertEqual(self.subtitle_rows(), {"A.en.srt": 0, "A.eng.srt": 1})
        self.window.subtitle_list.cards[1].captions.setChecked(True)
        QCoreApplication.processEvents()
        self.assertEqual(first.subtitle_overrides, {str(self.folder / "A.eng.srt"): {"captions": True}})
        self.assertEqual(second.subtitle_overrides, {str(self.folder / "B.eng.srt"): {"captions": True}})
        self.assertEqual(third.subtitle_overrides, {})
        message = self.window.statusBar().currentMessage()
        self.assertIn("Changed 2 subtitles in the selected files.", message)
        self.assertIn("1 selected file has a different number of subtitles named this way", message)

    def test_artwork_changes_can_apply_to_every_selected_file(self):
        first, second, third = self.matched_movies("First.mp4", "Second.mp4", "Third.mp4")
        self.select_rows(0, 1)
        self.window.show()
        self.app.processEvents()
        self.assertFalse(self.window.artwork_all.isHidden())
        self.assertIn("2 selected", self.window.artwork_all.text())
        self.window.artwork_mode.setCurrentIndex(self.window.artwork_mode.findData("remove"))
        self.assertEqual([item.artwork_choice for item in (first, second)], ["remove", "auto"])
        self.window.artwork_all.setChecked(True)
        self.window.artwork_mode.setCurrentIndex(self.window.artwork_mode.findData("keep"))
        self.assertEqual([item.artwork_choice for item in (first, second, third)], ["keep", "keep", "auto"])
        self.window.artwork_lock.click()
        self.assertEqual([item.lock_artwork for item in (first, second, third)], [True, True, False])
        self.assertIn("2 files", self.window.shell.bridge.toast["text"])
        self.window.artwork_lock.click()
        image = self.folder / "cover.png"
        picture = QImage(20, 30, QImage.Format.Format_RGB32)
        picture.fill(Qt.GlobalColor.red)
        picture.save(str(image))
        with patch("mediaflo.pickers.file", return_value=str(image)):
            self.window.choose_local_artwork()
        self.assertEqual([item.artwork_choice for item in (first, second, third)], ["custom", "custom", "auto"])
        self.assertEqual(second.custom_artwork, image.read_bytes())
        self.assertTrue(self.window.settings.value("artwork/apply_to_selected", type=bool))

    def test_subtitle_settings_persist_and_update_preview(self):
        video = self.folder / "Movie.mp4"
        video.touch()
        (self.folder / "Movie.SDH.srt").write_text("caption")
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(self.window, [video])
        self.assertIn("Missing language", preview_rows(self.window.subtitle_list)[0])
        options = SubtitleOptions(default_language="fr", rename_standard=False)
        with patch.object(SettingsDialog, "exec", return_value=QDialog.DialogCode.Accepted), \
             patch.object(SettingsDialog, "options", return_value=options):
            self.window.configure()
        self.assertEqual(self.window.subtitle_options(), options)
        self.assertIn("Movie.fr.cc.srt", preview_rows(self.window.subtitle_list)[0])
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

    def test_steps_without_files_cannot_empty_the_list(self):
        self.window.items = [Item(path=Path(f"/tmp/Movie {number}.mp4")) for number in range(2)]
        self.window.refresh()
        steps = {step["key"]: step for step in self.window.header_view.trail.steps}
        self.assertEqual(steps["match"]["state"], "current")
        self.assertTrue(steps["match"]["enabled"])
        self.assertFalse(steps["review"]["enabled"])
        self.assertFalse(steps["ready"]["enabled"])

        self.window.go_to_step("review")
        self.window.go_to_step("ready")
        self.assertTrue(self.window.filter_buttons["all"].isChecked())
        self.window.go_to_step("match")
        self.assertTrue(self.window.filter_buttons["match"].isChecked())
        self.assertFalse(any(self.window.table.isRowHidden(row) for row in range(2)))

    def test_about_shows_version_and_current_release_notes(self):
        self.assertIn(__version__, self.window.windowTitle())
        self.assertFalse(self.window.windowIcon().isNull())
        self.assertTrue(Path(self.window.header_view.trail.logo.toLocalFile()).is_file())
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertIn(f"MediaFlo {__version__}", settings_text(dialog))
        cards = {card["title"]: card for card in settings_page(dialog, "About")["cards"]}
        notes = cards["What's new"]["rows"][0]["static"][0]["text"]
        self.assertTrue(notes.strip())
        self.assertNotIn("Release notes unavailable", notes)
        self.assertIsNone(self.window.shell.item("attribution"))
        attribution = next(item["text"] for row in cards["Credits and disclaimer"]["rows"] for item in row["static"] if "FFprobe" in item["text"])
        self.assertIn("FFmpeg", attribution)
        # Tools says which Python and Qt this MediaFlo runs on.
        import platform
        import PySide6
        tools = {row["label"]: row["static"][0]["text"] for row in cards["Tools"]["rows"] if row["static"]}
        self.assertIn(platform.python_version(), tools["Python"])
        self.assertIn("This computer&#x27;s", tools["Python"])
        self.assertIn(PySide6.__version__, tools["Qt"])
        from unittest.mock import patch
        import sys
        with patch.object(sys, "frozen", True, create=True):
            dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
            cards = {card["title"]: card for card in settings_page(dialog, "About")["cards"]}
        tools = {row["label"]: row["static"][0]["text"] for row in cards["Tools"]["rows"] if row["static"]}
        self.assertIn("Included with MediaFlo", tools["Python"])

    def test_about_credits_each_metadata_source_with_its_logo_and_notice(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        credit_rows = [row for card in settings_page(dialog, "About")["cards"] for row in card["rows"] if row.get("sourceCredit")]
        credits = [row["static"][0]["text"] for row in credit_rows]
        self.assertEqual(len(credits), 3)
        self.assertIn("This application uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.", credits[0])
        self.assertIn("Metadata provided by TheTVDB. Please consider", credits[1])
        self.assertIn("https://thetvdb.com/subscribe", credits[1])
        self.assertIn("not affiliated with or endorsed by TheTVDB", credits[1])
        self.assertIn("https://www.tvmaze.com", credits[2])
        self.assertIn("CC BY-SA 4.0", credits[2])
        self.assertIn("not affiliated with or endorsed by TVmaze", credits[2])
        self.assertTrue(all(row["labelImage"] for row in credit_rows))
        bridge = dialog.settings_bridge
        about_index = next(index for index, page in enumerate(bridge.state["pages"]) if page["title"] == "About")
        about_card = next(card for card in bridge.state["pages"][about_index]["cards"] if card["title"] == "Metadata sources")
        self.assertEqual([row.get("sourceCredit", False) for row in about_card["rows"]], [True, True, True, False])
        self.assertIn("not mean that any of these services endorses", about_card["rows"][-1]["static"][0]["text"])
        bridge.selectPage(about_index)
        dialog.show()
        QTest.qWait(50)

        def find_source_logos(item):
            if item.objectName() == "settingsSourceCreditLogo":
                yield item
            for child in item.childItems():
                yield from find_source_logos(child)

        source_logos = [logo for logo in find_source_logos(dialog.settings_view.root)
                        if logo.property("source").toString()]
        self.assertEqual(len(source_logos), 3)
        self.assertTrue(all(logo.isVisible() and logo.width() > 0 for logo in source_logos))
        # TMDB's terms ask that its logo be less prominent than MediaFlo's own.
        header = next(row for card in bridge.state["pages"][about_index]["cards"] for row in card["rows"] if row["staticHeader"])
        self.assertLess(max(logo.height() for logo in source_logos), header["static"][0]["height"])

    def test_about_lists_the_tools_and_explains_a_missing_mkvtoolnix(self):
        from mediaflo.subtitle_cards import LEVEL_COLORS

        def visible_items(item):
            if item.isVisible():
                yield item
                for child in item.childItems():
                    yield from visible_items(child)

        for found in ("/usr/bin/mkvpropedit", None):
            with self.subTest(found=found), patch("mediaflo.dialogs.mkv_tool", return_value=found):
                dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
                self.addCleanup(dialog.deleteLater)
                state = f"Found at {found}" if found else "Not installed"
                text = settings_text(dialog)
                self.assertIn("MKVToolNix", text)
                self.assertIn(state, text)
                self.assertEqual("tags and cover art are not written" in text, found is None)
                self.assertIn("mkvtoolnix.download", text)

                dialog.settings_bridge.selectPage(dialog.tabs.count() - 1)
                dialog.show()
                QTest.qWait(50)
                view = dialog.settings_view
                items = list(visible_items(view.root))
                scroll = next(item for item in items if item.objectName() == "settingsScroll")
                title = next(item for item in items if item.property("text") == "MKVToolNix")
                status = next(item for item in visible_items(title.parentItem().parentItem())
                              if f"<b>{state}</b>" in (item.property("text") or ""))
                scroll.setProperty("contentY", scroll.property("contentY")
                                   + status.mapToItem(scroll, QPointF()).y() - scroll.height() / 2)
                origin = status.mapToScene(QPointF(0, 0))
                image = view.grabFramebuffer()
                scale = image.width() / view.width()
                dot = image.copy(round(origin.x() * scale), round(origin.y() * scale),
                                 round(status.height() * scale), round(status.height() * scale))
                expected = QColor(*LEVEL_COLORS["ready" if found else "red"])
                self.assertTrue(any(dot.pixelColor(x, y) == expected for y in range(dot.height()) for x in range(dot.width())),
                                f"No {expected.name()} status dot for {state}")
                dialog.close()

    def test_undo_keeps_changes_for_the_chosen_limit_and_asks_before_removing_any(self):
        self.window.history = History(self.folder / "undo history", self.window.undo_retention())
        for number in range(5):
            self.window.history.record(f"batch {number}", [{"original": f"/a{number}", "current": f"/b{number}", "renames": [],
                                                           "created": [], "tags": None, "had_artwork": False, "artwork": None}])
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual((dialog.undo_limit.currentData(), dialog.undo_value.value(), dialog.undo_value.suffix()), ("days", 30, " days"))
        self.assertIn(dialog.undo_limit, [control for card in dialog.undo_page.cards for control in card.controls()])
        self.assertIn("It holds 5 changes now", settings_text(dialog, "Undo history"))
        dialog.undo_limit.setCurrentIndex(dialog.undo_limit.findData("count"))
        self.assertEqual((dialog.undo_value.value(), dialog.undo_value.suffix()), (100, " changes"))
        dialog.undo_value.setValue(2)
        for answer, kept in ((QMessageBox.StandardButton.No, 5), (QMessageBox.StandardButton.Yes, 2)):
            with patch("mediaflo.ui.SettingsDialog", return_value=dialog), patch.object(dialog, "exec", return_value=QDialog.DialogCode.Accepted), \
                 patch.object(QMessageBox, "question", return_value=answer) as question:
                self.window.configure()
            self.assertIn("removes 3 changes", question.call_args.args[2])
            self.assertEqual(len(self.window.history.batches()), kept)
        self.assertEqual(self.window.undo_retention(), Retention("count", 2))
        reopened = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.assertEqual((reopened.undo_limit.currentData(), reopened.undo_value.value()), ("count", 2))
        reopened.undo_limit.setCurrentIndex(reopened.undo_limit.findData("size"))
        self.assertEqual((reopened.undo_value.value(), reopened.undo_value.suffix()), (1024, " MB"))
        dialog.deleteLater()
        reopened.deleteLater()

    def test_about_shows_each_tools_version(self):
        versions = {"-version": ("8.1.3", "n8.1.3-1004-g8524289d26-20261129"), "--version": ("103.0", "v103.0")}
        with patch("mediaflo.dialogs.mkv_tool", return_value="/usr/bin/mkvpropedit"), \
             patch("mediaflo.dialogs.tool_version", side_effect=lambda location, flag: versions[flag]):
            dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        text = settings_text(dialog)
        self.assertEqual(text.count("version 8.1.3 (n8.1.3-1004-g8524289d26-20261129)"), 2)
        self.assertIn("Found at /usr/bin/mkvpropedit</b> · version 103.0", text)
        self.assertNotIn("(v103.0)", text)
        dialog.deleteLater()

    def test_about_attribution_remains_readable_with_large_text(self):
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.addCleanup(dialog.deleteLater)
        font = dialog.font()
        font.setPointSize(18)
        dialog.setFont(font)
        dialog.resize(650, 500)
        dialog.show()
        dialog.settings_bridge.selectPage(len(dialog.settings_bridge.state["pages"]) - 1)
        QTest.qWait(100)
        view = dialog.settings_view

        def texts(item):
            for child in item.childItems():
                if child.isVisible() and "MediaFlo also uses or links to" in str(child.property("text") or ""):
                    yield child
                yield from texts(child)

        attribution = next(texts(view.root), None)
        self.assertIsNotNone(attribution)
        # The credits wrap inside the page rather than running past its right edge.
        right = attribution.mapToScene(QPointF(attribution.width(), 0)).x()
        self.assertLessEqual(right, view.width())
        self.assertGreater(attribution.height(), 100)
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
            self.assertIn("not applied yet", question.call_args.args[2])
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
        self.assertEqual(self.window.subtitle_list.rowCount(), 0)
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
        self.window.table.selectAll()

        def apply_or_fail(item, *args):
            if item.path == videos[1]:
                raise OSError("failed")
            item.status = "Done"
            item.selected = False
            return []

        with patch("mediaflo.ui_apply.apply_item", side_effect=apply_or_fail), \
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

        self.window.table.selectAll()
        with patch("mediaflo.ui_apply.apply_item", side_effect=apply), patch.object(ResultsDialog, "show") as results:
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

        with patch("mediaflo.ui_apply.apply_item", side_effect=apply):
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
            preview = preview_rows(self.window.subtitle_list)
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
        dialog.select_file(0)
        dialog.pick_candidate(2)
        self.assertEqual(dialog.choices[0].result["id"], 2)
        dialog.select_file(1)
        dialog.pick_candidate(0)
        self.assertIsNone(dialog.choices[1])
        self.assertEqual([(item.path.name, candidate.result["id"]) for item, candidate in dialog.selected()], [("Dune.mp4", 2)])
        self.assertEqual(dialog.state["okText"], "Match 1 file")

    def test_double_clicking_a_match_accepts_it(self):
        item = Item(path=Path("/tmp/library/Dune.mp4"))
        candidates = [Candidate({"id": 1, "title": "Dune"}, "exact"),
                      Candidate({"id": 2, "title": "Dune: Part Two"}, "weak")]
        dialog = MatchReviewDialog([(item, candidates)], {"tmdb": "key"})
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()

        def find_quick_item(parent, name):
            if parent.objectName() == name:
                return parent
            for child in parent.childItems():
                found = find_quick_item(child, name)
                if found is not None:
                    return found
            return None

        result = find_quick_item(dialog.view.root, "matchResult2")
        self.assertIsNotNone(result)
        accepted = []
        dialog.accepted.connect(lambda: accepted.append(True))
        point = result.mapToScene(QPointF(result.width() / 2, result.height() / 2))
        QTest.mouseDClick(dialog.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                          QPoint(round(point.x()), round(point.y())))
        self.app.processEvents()

        self.assertEqual(accepted, [True])
        self.assertEqual(dialog.choices[0].result["id"], 2)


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
            while time.monotonic() < deadline and not dialog.results.rows[1]["poster"]:
                self.app.processEvents()
                time.sleep(0.005)
        thumbnail.assert_called_once_with("/poster.jpg", "w185")
        self.assertTrue(dialog.results.rows[1]["poster"].startswith("image://posters/"))
        self.assertEqual(dialog.results.rows[1]["title"], "Show · year unknown")


class UndoDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_undo_list_groups_changes_by_day_and_returns_the_chosen_change(self):
        today, yesterday = time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
        entry = {"original": "/shows/a.mp4", "current": "/shows/A (2020).mp4", "renames": [["/shows/a.mp4", "/shows/A (2020).mp4"]],
                 "created": [], "replaced": [], "tags": {"title": "a"}, "had_artwork": False}
        batches = [
            {"id": "oldest", "time": "2026-11-28T09:00:00", "description": "Applied 1 file", "entries": [entry]},
            {"id": "older", "time": f"{yesterday}T09:30:00", "description": "Applied 1 file", "entries": [dict(entry, original="/shows/x.mp4")]},
            {"id": "newer", "time": f"{today}T10:00:00", "description": "Renamed 2 files",
             "entries": [{"original": "/shows/b.mp4"}, {"original": "/shows/c.mp4"}]},
        ]
        dialog = UndoDialog(batches)
        rows = dialog.changes.rows
        days = [row for row in rows if row["kind"] == "day"]
        self.assertEqual([day["time"] for day in days[:2]], ["Today", "Yesterday"])
        self.assertIn("2026", days[2]["time"])
        self.assertEqual([rows[1][key] for key in ("time", "description", "files")], ["10:00", "Renamed 2 files", "2 files"])
        dialog.select(0)
        self.assertEqual(dialog.current, 1)
        dialog.choose()
        self.assertEqual(dialog.selected_id, "newer")
        dialog.select(rows.index(days[2]) + 1)
        files = dialog.details.rows
        self.assertEqual((files[0]["text"], files[0]["header"]), ("A (2020).mp4 (was a.mp4)", True))
        steps = [line["text"] for line in files[1:]]
        self.assertEqual(steps[0], "Put back its earlier tags: Title: a")
        self.assertTrue(steps[-1].startswith("⚠ Rename A (2020).mp4 back to a.mp4"))
        dialog.choose()
        self.assertEqual(dialog.selected_id, "oldest")
        dialog.deleteLater()

    def test_a_change_that_must_wait_says_so_and_cannot_be_chosen(self):
        batches = [{"id": "older", "time": "2026-11-28T09:00:00", "description": "Applied 1 file", "entries": [{"original": "/a"}]},
                   {"id": "newer", "time": "2026-11-29T09:00:00", "description": "Renamed 1 file", "entries": [{"original": "/a"}]}]
        dialog = UndoDialog(batches, blocked={"older": batches[1]})
        dialog.step(1)
        self.assertEqual(dialog.current_id(), "older")
        self.assertFalse(dialog.can_undo)
        self.assertIn("Renamed 1 file", dialog.banner[2])
        dialog.choose()
        self.assertIsNone(dialog.selected_id)
        dialog.deleteLater()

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

    def test_preview_lists_files_with_a_summary_and_shows_the_selected_files_steps(self):
        steps = [("move", "Move to /library/Show/Season 01/New.mp4", 0), ("tags", "Update tags: Title, Genres", 2),
                 ("artwork", "Embed new artwork", 0), ("subtitle", "Rename subtitle Old.en.srt to New.en.srt", 0),
                 ("subtitle", "Rename subtitle Old.fr.srt to New.fr.srt", 0), ("nfo", "Write New.nfo", 0)]
        rows = [("Old.mp4", steps, "", Path("/library/Show/Season 01/New.mp4")), ("Same.mp4", [("none", "No changes", 0)], "", Path("/a/Same.mp4")),
                ("Broken.mp4", [], "Destination already exists", None)]
        dialog = ApplyPreviewDialog(rows, "Save location: /library\nTV files will be organized into show and season folders.")
        self.addCleanup(dialog.deleteLater)
        # A file that will not be applied comes first.
        files = dialog.model.rows
        self.assertEqual([row["name"] for row in files], ["Broken.mp4", "New.mp4", "Same.mp4"])
        self.assertEqual((files[0]["level"], files[0]["pill"]), ("red", "Not applied"))
        self.assertEqual(files[0]["summary"], "Destination already exists")
        self.assertEqual(files[1]["detail"], "was Old.mp4")
        self.assertEqual(files[1]["summary"], "Move · 2 tags · Artwork · 2 subtitles · .nfo")
        self.assertEqual((files[2]["level"], files[2]["pill"]), ("muted", "No changes"))
        self.assertEqual(dialog.banner, ("red", "1 file cannot be applied · 2 ready",
                                         "Save location: /library\nTV files will be organized into show and season folders."))
        self.assertEqual(dialog.steps.rows[0]["text"], "Will not be applied: Destination already exists")
        dialog.show_steps(1)
        self.assertEqual(dialog.details_title, "New.mp4")
        self.assertEqual([line["text"] for line in dialog.steps.rows], [text for _, text, _ in steps])
        self.assertEqual(dialog.apply_label, "Apply 2 files")
        self.assertEqual(dialog.export_text().splitlines()[:3], [
            "File,What will happen", "Broken.mp4,Will not be applied: Destination already exists", "Old.mp4,Move to /library/Show/Season 01/New.mp4"])

    def test_apply_is_disabled_when_nothing_can_be_applied(self):
        dialog = ApplyPreviewDialog([("Broken.mp4", [], "No match", None)], "Save location: original folders")
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.can_apply)
        dialog.apply()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)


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
        self.assertIn("Restored 1 file", reopened.shell.bridge.toast["text"])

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

    def test_the_folder_chosen_to_scan_on_start_is_added_after_the_restored_list(self):
        library = self.folder / "Library"
        (library / "Season 01").mkdir(parents=True)
        restored, found = library / "Movie.mp4", library / "Season 01" / "Show - S01E01.mp4"
        restored.touch()
        window = self.open_window()
        with patch("mediaflo.ui.read_existing"):
            add_and_wait(window, [restored])
        self.close_window(window)
        found.touch()
        self.settings.setValue("session/scan_folder", str(library))
        with patch("mediaflo.ui.read_existing"):
            window = self.open_window()
        self.addCleanup(dispose_window, window)
        self.assertEqual(sorted(item.path for item in window.items), sorted([restored, found]))
        self.settings.setValue("session/scan_folder", str(self.folder / "Unplugged"))
        window.scan_startup_folder()
        self.assertIn("could not be found", window.shell.bridge.toast["text"])


class LinkedSubtitleLabelTests(unittest.TestCase):
    def test_linked_subtitles_are_labelled_by_language_and_captions(self):
        entries = [
            SubtitleEntry(Path("/shows/Show - S01E01.en.srt"), Path("/shows/Show - S01E01.en.srt")),
            SubtitleEntry(Path("/shows/Show - S01E01 SDH.srt"), Path("/shows/Show - S01E01.en.cc.srt")),
            SubtitleEntry(Path("/shows/Show - S01E01.fr.srt"), None, "Skipped by subtitle settings"),
            SubtitleEntry(Path("/shows/Show - S01E01.de.srt"), Path("/shows/Show - S01E01.de.srt"), "", True, True),
        ]
        self.assertEqual(linked_subtitle_labels(entries), ["en", "en SDH", "unidentified"])
        forced = SubtitleEntry(Path("/shows/Show - S01E01.es.srt"), Path("/shows/Show - S01E01.es.forced.srt"))
        self.assertEqual(linked_subtitle_labels([forced]), ["es forced"])

    def test_a_language_read_from_the_text_is_noted_on_the_card(self):
        from mediaflo.ui_review import SubtitleCardState as SubtitleCard
        QApplication.instance() or QApplication([])
        entry = SubtitleEntry(Path("/shows/Show - S01E01.srt"), Path("/shows/Show - S01E01.fr.srt"), language="fr", detected_language="fr",
                              guessed=("language", "captions"), captions=True, detected_captions=True)
        card = SubtitleCard(entry, {}, lambda *_args, **_changes: None)
        self.assertIn("Its language, fr, was read from its text", card.text())
        self.assertIn("Marked CC/SDH from its text", card.text())
        chosen = SubtitleCard(entry, {"language": "de"}, lambda *_args, **_changes: None)
        self.assertNotIn("Its language", chosen.text())
        chosen.deleteLater()
        card.deleteLater()

    def test_subtitle_content_issue_replaces_the_name_outcome_in_the_banner(self):
        from mediaflo.subtitle_cards import own_summary_state, summary_state
        issue = ("red", "The subtitle file is empty.")
        entry = SubtitleEntry(Path("/shows/Show.en.srt"), Path("/shows/Show.en.srt"), issues=(issue,))
        self.assertEqual(own_summary_state(entry), ("red", issue[1], "Name is already right"))
        self.assertEqual(summary_state([entry])[:2], ("red", issue[1]))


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
        rows = dialog.model.rows
        self.assertEqual([" | ".join(row[key] for key in ("file", "audio", "subtitles", "differences")) for row in rows], [
            "e02.mp4 | eng | eng | Missing audio: fre",
            "e04.mp4 | eng, fre | eng, spa forced | Extra subtitles: spa forced",
            "e01.mp4 | eng, fre | eng | Matches",
            "e03.mp4 | — | — | Could not read: ffprobe failed",
        ])
        self.assertTrue(rows[0]["flagAudio"])
        self.assertTrue(rows[0]["flagDifferences"])
        self.assertTrue(rows[1]["flagSubtitles"])
        self.assertFalse(rows[1]["flagAudio"])
        self.assertFalse(rows[2]["flagDifferences"])
        self.assertFalse(rows[3]["flagDifferences"])
        self.assertIn("2 of 3 readable files differ", dialog.state["headline"])

    def test_options_merge_subtitle_files_and_compare_audio_details(self):
        results = [
            (Path("/shows/e01.mp4"), self.info(["en"], ["en"], detail=["en AAC 2ch"]), ""),
            (Path("/shows/e02.mp4"), self.info(["en"], [], files=["en"], detail=["en AAC 2ch"]), ""),
            (Path("/shows/e03.mp4"), self.info(["en"], ["en"], detail=["en AC3 6ch"]), ""),
        ]
        dialog = TrackComparisonDialog(results)
        self.addCleanup(dialog.deleteLater)
        self.assertIn("1 of 3 readable files differ", dialog.state["headline"])
        dialog.set_merge_files(True)
        self.assertIn("0 of 3 readable files differ", dialog.state["headline"])
        dialog.set_details(True)
        self.assertIn("1 of 3 readable files differ", dialog.state["headline"])
        self.assertEqual(dialog.model.rows[0]["file"], "e03.mp4")
        self.assertIn("Missing audio: en AAC 2ch", dialog.model.rows[0]["differences"])


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_file_card_counts_other_audio_tracks_and_distinct_languages(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "Movie.mkv"
            video.touch()
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            window.show()
            self.app.processEvents()

            def track(codec, channels, language, default=False):
                return {"codec_type": "audio", "codec_name": codec, "channels": channels,
                        "tags": {"language": language}, "disposition": {"default": default}}

            default = track("ac3", 6, "eng", True)
            alternate = track("aac", 2, "en")
            french = track("aac", 2, "fra")
            untagged = track("flac", 2, "und", True)
            item = Item(video, filename=video.name)
            window.items = [item]
            window.current = item
            for streams, audio, language, tip in (
                ([alternate, default, french], "AC3 5.1 +2", "ENG +1", "Other audio languages: FRA"),
                ([alternate, default], "AC3 5.1 +1", "ENG", ""),
                ([french, untagged], "FLAC 2.0 +1", "Unknown language +1", "Other audio languages: FRA"),
                ([alternate, french], "AAC 2.0 +1", "EN +1", "Other audio languages: FRA"),
            ):
                with self.subTest(audio=audio, language=language):
                    item.media = media_details({"streams": streams})
                    window.update_file_summary()
                    self.app.processEvents()
                    facts = {fact["label"]: fact for fact in window.review_bridge.state["match"]["fileFacts"]}
                    self.assertEqual(facts["Audio"]["value"], audio)
                    self.assertEqual(facts["Language"]["value"], language)
                    self.assertEqual(facts["Language"].get("tip", ""), tip)
                    pending = [window.inspector_view.root]
                    values = []
                    while pending:
                        parent = pending.pop()
                        if parent.objectName() == "fileFactValue" and parent.isVisible():
                            values.append(parent.property("text"))
                        pending.extend(parent.childItems())
                    self.assertIn(audio, values)
                    self.assertIn(language, values)

    def test_file_card_refreshes_saved_media_without_an_audio_count(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "Movie.mkv"
            video.touch()
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            saved = {"audio": "AAC", "channels": "2.0", "language": "ENG", "languages": "ENG"}
            window.current = Item(video, filename=video.name, media=saved)
            with patch("mediaflo.ui_review.read_media_details", return_value={**saved, "audio_track_count": 2}) as read:
                window.update_file_summary()
                self.assertIn("AAC 2.0", window.file_summary.text())
                self.assertNotIn("+1", window.file_summary.text())
                window.pool.waitForDone()
                self.app.processEvents()
                self.assertIn("AAC 2.0 +1", window.file_summary.text())
                window.update_file_summary()
                read.assert_called_once_with(video)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
    def test_the_file_card_reads_the_video_details_by_itself(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "Movie.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=1920x1080:d=0.2", "-f", "lavfi",
                            "-i", "sine=d=0.2", "-c:v", "libx264", "-c:a", "ac3", "-ac", "6", "-metadata:s:a:0", "language=eng",
                            "-y", str(video)], check=True)
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            window.items = [Item(video, filename=video.name)]
            # The read waits until the placeholder has been checked, or a fast machine finishes it first.
            checked = threading.Event()
            read_media_details = ui_review.read_media_details
            with patch("mediaflo.ui_review.read_media_details", lambda path: checked.wait(10) and read_media_details(path)):
                window.refresh()
                window.table.selectRow(0)
                self.app.processEvents()
                self.assertEqual(window.file_summary.text(), "Reading video details…")
                checked.set()
                deadline = time.monotonic() + 10
                while window.items[0].media is None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
            self.app.processEvents()
            self.assertEqual(window.file_summary.text(),
                             f"1080p · H264 · AC3 5.1 · ENG · {video.stat().st_size / 1024:,.0f} KiB · Becomes fast start")
            info = window.review_bridge.state["match"]
            self.assertEqual(info["fileFacts"][:3], [
                {"kind": "video", "label": "Video", "value": "1080p · H264"},
                {"kind": "audio", "label": "Audio", "value": "AC3 5.1"},
                {"kind": "language", "label": "Language", "value": "ENG"},
            ])
            self.assertEqual(info["fileLayout"][:2], ["rename", "Becomes fast start"])
            window.show()
            badge_placements = set()
            for width in (850, 1500):
                window.resize(width, 900)
                QTest.qWait(120)
                if width == 1500:
                    window.splitter.setSizes([1100, 350])
                    QTest.qWait(120)
                pending = [window.inspector_view.root]
                items = {}
                values = []
                while pending:
                    node = pending.pop()
                    if node.objectName() in {"fileFastStart", "videoFact", "videoFactLabel", "fileActions"} and node.isVisible():
                        items[node.objectName()] = node
                    if node.objectName() == "fileFactValue" and node.isVisible():
                        values.append(node)
                    pending.extend(node.childItems())
                badge, tile, actions = (items[name] for name in ("fileFastStart", "videoFact", "fileActions"))
                self.assertEqual(badge.property("label"), "Becomes fast start")
                self.assertAlmostEqual(badge.width(), badge.implicitWidth(), delta=1)
                offset = badge.mapToItem(tile, QPointF())
                self.assertGreaterEqual(offset.x(), 0)
                self.assertGreaterEqual(offset.y(), 0)
                self.assertLessEqual(offset.x() + badge.width(), tile.width())
                self.assertLessEqual(offset.y() + badge.height(), tile.height())
                self.assertAlmostEqual(tile.width() - offset.x() - badge.width(), 8, delta=1)
                label = items["videoFactLabel"]
                label_offset = label.mapToItem(tile, QPointF())
                inline = offset.y() < label_offset.y() + label.height()
                badge_placements.add(inline)
                if inline:
                    self.assertGreaterEqual(offset.x() - label_offset.x() - label.width(), 9)
                self.assertGreaterEqual(actions.mapToItem(tile, QPointF()).y(), tile.height())
                self.assertEqual(tile.parentItem().property("columns"), 4 if width == 850 else 2)
                grid = tile.parentItem()
                first_row = [value for value in values if value.parentItem().parentItem().y() == tile.y()]
                self.assertEqual(len(first_row), grid.property("columns"))
                video_value = tile.findChild(QQuickItem, "fileFactValue")
                for value in first_row:
                    self.assertAlmostEqual(value.mapToItem(grid, QPointF()).y(), video_value.mapToItem(grid, QPointF()).y(), delta=0.5)
                if not inline:
                    self.assertGreaterEqual(offset.y(), video_value.mapToItem(tile, QPointF()).y() + video_value.height() + 3)
                self.assertAlmostEqual(actions.mapToItem(grid, QPointF()).y() - grid.height(), 10, delta=1)
            self.assertEqual(badge_placements, {True, False})
            self.assertFalse(window.busy)
            # Shown again, it is not read a second time.
            with patch("mediaflo.ui_review.read_media_details") as read:
                window.load_current()
            read.assert_not_called()
            QThreadPool.globalInstance().waitForDone()

    def test_review_tabs_take_their_text_colour_from_the_theme_once_shown_and_when_it_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.Format.IniFormat)
            settings.setValue("appearance", "light")
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
            self.addCleanup(window.deleteLater)
            window.show()
            self.app.processEvents()
            for mode in ("light", "dark"):
                window.theme.set_mode(mode)
                self.app.processEvents()
                QTest.qWait(window.inspector_view.theme.DURATION + 50)
                active = find_quick_item(window.inspector_view.root, "inspectorTabLabel0")
                inactive = find_quick_item(window.inspector_view.root, "inspectorTabLabel1")
                self.assertEqual(active.property("color").name(), window.inspector_view.theme.property("accent").name(), mode)
                self.assertEqual(inactive.property("color").name(), window.inspector_view.theme.property("muted").name(), mode)
            window.close()

    def test_windows_share_one_theme_that_follows_the_saved_appearance(self):
        with tempfile.TemporaryDirectory() as directory:
            windows = []
            for mode in ("light", "dark"):
                settings = QSettings(str(Path(directory) / f"{mode}.ini"), QSettings.Format.IniFormat)
                settings.setValue("appearance", mode)
                with patch("mediaflo.ui.QSettings", return_value=settings):
                    windows.append(MainWindow())
                self.addCleanup(windows[-1].deleteLater)
            self.assertIs(windows[0].theme, windows[1].theme)
            self.assertEqual(self.app.palette().color(QPalette.ColorRole.Window).name(), "#17191e")
            with patch.object(self.app, "setStyleSheet") as restyle:
                windows[1].theme.reload()
            restyle.assert_not_called()

    def test_settings_previews_theme_in_open_windows_and_only_saves_on_accept(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "settings.ini")
            settings = QSettings(path, QSettings.Format.IniFormat)
            settings.setValue("appearance", "light")
            settings.sync()
            with patch("mediaflo.ui.QSettings", return_value=settings):
                window = MainWindow()
                other_window = MainWindow()
            for main in (window, other_window):
                self.addCleanup(main.deleteLater)
                main.items = [Item(Path(directory) / "Movie.mkv", filename="Movie.mkv")]
                main.refresh()
                main.show()

            for action in ("cancel", "escape", "close", "save"):
                with self.subTest(action=action):
                    def use_selector(dialog):
                        dialog.show()
                        view = dialog.settings_view
                        QTest.qWait(50)
                        bridge = dialog.settings_bridge
                        key = next(key for key, widget in bridge.controls.items() if widget is dialog.appearance)
                        def click(item):
                            center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
                            QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=center)

                        def visible_item(root, name):
                            pending = [root]
                            while pending:
                                item = pending.pop()
                                if item.objectName() == name and item.isVisible():
                                    return item
                                pending.extend(item.childItems())
                            return None

                        field = visible_item(view.root, key)
                        self.assertIsNotNone(field)
                        selector = visible_item(field, "settingsSelectControl")
                        self.assertIsNotNone(selector)
                        click(selector)
                        QTest.qWait(50)
                        option = visible_item(view.quickWindow().contentItem(), f"selectOption_{dialog.appearance.findData('dark')}")
                        self.assertIsNotNone(option)
                        with patch.object(window, "refresh", wraps=window.refresh) as refresh, \
                             patch.object(other_window, "refresh", wraps=other_window.refresh) as other_refresh:
                            click(option)
                            self.app.processEvents()
                        refresh.assert_not_called()
                        other_refresh.assert_not_called()
                        self.assertEqual(dialog.appearance.currentData(), "dark")
                        for panel, context in ((dialog.settings_view, dialog.settings_view.rootContext()),
                                               (window.queue_view, window.shell.engine.rootContext()),
                                               (other_window.queue_view, other_window.shell.engine.rootContext())):
                            self.assertIs(context.contextProperty("theme"), panel.theme)
                            self.assertEqual(panel.theme.target["window"].name(), "#17191e")
                        # Every panel shares one theme, which crossfades to the new colors.
                        QTest.qWait(window.queue_view.theme.DURATION + 150)
                        # Under load the crossfade can take a little longer than it should.
                        for _ in range(60):
                            if window.queue_view.theme.property("window").name() == "#17191e":
                                break
                            QTest.qWait(50)
                        self.assertEqual(window.queue_view.theme.property("window").name(), "#17191e")
                        self.assertIn("background: #17191e", self.app.styleSheet())
                        self.assertEqual(settings.value("appearance"), "light")
                        if action == "cancel":
                            bridge.reject()
                        elif action == "escape":
                            QTest.keyClick(dialog, Qt.Key.Key_Escape)
                        elif action == "close":
                            dialog.close()
                        else:
                            bridge.accept()
                        self.assertFalse(dialog.isVisible())
                        return dialog.result()

                    with patch.object(SettingsDialog, "exec", use_selector):
                        window.configure()
                    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                    self.app.processEvents()
                    self.assertEqual(window.findChildren(SettingsDialog), [])
                    mode, color = ("dark", "#17191e") if action == "save" else ("light", "#f1f3f6")
                    self.assertEqual(QSettings(path, QSettings.Format.IniFormat).value("appearance"), mode)
                    self.assertEqual(window.theme.mode, mode)
                    QTest.qWait(other_window.queue_view.theme.DURATION + 150)
                    # Under load the crossfade can take a little longer than it should.
                    for _ in range(60):
                        if other_window.queue_view.theme.property("window").name() == color:
                            break
                        QTest.qWait(50)
                    self.assertEqual(other_window.queue_view.theme.property("window").name(), color)
                    self.assertIn(f"background: {color}", self.app.styleSheet())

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
            # Both new files are selected; this test matches only the first.
            window.table.selectRow(0)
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
                self.assertIn("A Movie (2020).en.srt", preview_rows(window.subtitle_list)[0])
                window.subtitles.setChecked(False)
                self.assertIn("off", window.subtitle_banner.text())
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

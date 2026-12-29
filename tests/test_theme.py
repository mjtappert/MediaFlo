from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QSize
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel, QMessageBox, QStyleFactory, QWidget

from mediaflo import theme as theme_module
from mediaflo.quick import Theme, theme_colors
from mediaflo.theme import CORNERS, MenuStyle, ThemeController, make_palette, read_omarchy_colors


def wait_for(done, milliseconds):
    """Process events until `done()` is true or `milliseconds` have passed."""
    deadline = time.monotonic() + milliseconds / 1000
    while not done() and time.monotonic() < deadline:
        QTest.qWait(10)


class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_reads_colors_and_aliases_with_comments(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "colors.toml"
            path.write_text('bg = "#010203" # comment\nfg = \'#f0f1f2\'\ncolor4 = #aabbcc\n')
            colors = read_omarchy_colors(path)
            self.assertEqual(colors["background"].name(), "#010203")
            self.assertEqual(colors["foreground"].name(), "#f0f1f2")
            self.assertEqual(colors["accent"].name(), "#aabbcc")
            path.write_text('background = "invalid"\n')
            self.assertEqual(read_omarchy_colors(path), {})

    def test_message_boxes_use_30_pixel_icons_or_no_info_icon(self):
        style = MenuStyle(QStyleFactory.create("Fusion"))
        dialog = QMessageBox()
        dialog.setStyle(style)
        dialog.setIcon(QMessageBox.Icon.Information)
        self.assertTrue(dialog.iconPixmap().isNull())
        for icon in (QMessageBox.Icon.Warning, QMessageBox.Icon.Critical, QMessageBox.Icon.Question):
            with self.subTest(icon=icon):
                dialog.setIcon(icon)
                self.assertEqual(dialog.iconPixmap().deviceIndependentSize().toSize(), QSize(30, 30))

    def test_message_box_content_sits_closer_to_its_buttons_than_to_the_window_edge(self):
        style = MenuStyle(QStyleFactory.create("Fusion"))
        for icon, details in ((QMessageBox.Icon.Information, ""), (QMessageBox.Icon.Information, "Check your selection."),
                              (QMessageBox.Icon.Warning, "")):
            with self.subTest(icon=icon, details=details):
                dialog = QMessageBox(QMessageBox.Icon.NoIcon, "MediaFlo", "Check the selected files.", QMessageBox.StandardButton.Ok)
                dialog.setStyle(style)
                dialog.setIcon(icon)
                if details:
                    dialog.setInformativeText(details)
                dialog.show()
                try:
                    QTest.qWait(20)
                    labels = [label for label in dialog.findChildren(QLabel) if label.isVisible()]
                    buttons = dialog.findChild(QDialogButtonBox)
                    top = min(label.y() for label in labels)
                    bottom = dialog.height() - buttons.geometry().bottom() - 1
                    gap = buttons.y() - max(label.geometry().bottom() for label in labels) - 1
                    self.assertEqual(top, bottom)
                    self.assertGreater(gap, 0)
                    self.assertLess(gap, top)
                    if icon == QMessageBox.Icon.Information:
                        self.assertEqual(len(labels), 2 if details else 1)
                        self.assertTrue(all(label.x() == buttons.x() for label in labels))
                        self.assertEqual(buttons.x(), top)
                finally:
                    dialog.close()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Omarchy runs on Linux")
    def test_system_theme_tracks_replaced_theme_file_and_manual_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            theme = root / "current" / "theme"
            theme.mkdir(parents=True)
            path = theme / "colors.toml"
            path.write_text('background = "#000000"\nforeground = "#ffffff"\naccent = "#8d8d8d"\n')
            settings = QSettings(str(root / "settings.ini"), QSettings.Format.IniFormat)
            controller = ThemeController(self.app, settings, path)
            role = QPalette.ColorRole.Window
            self.assertEqual(self.app.palette().color(role).name(), "#000000")
            self.assertEqual(self.app.palette().color(QPalette.ColorRole.Highlight).name(), "#8d8d8d")
            replacement = theme / "replacement"
            replacement.write_text('background = "#fafafa"\nforeground = "#101010"\naccent = "#2244aa"\n')
            os.replace(replacement, path)
            deadline = time.monotonic() + 3
            while self.app.palette().color(role).name() != "#fafafa" and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertEqual(self.app.palette().color(role).name(), "#fafafa")
            controller.set_mode("dark")
            self.assertEqual(self.app.palette().color(role).name(), "#17191e")
            self.assertEqual(settings.value("appearance"), "dark")
            controller.set_mode("light")
            self.assertEqual(self.app.palette().color(role).name(), "#f1f3f6")
            controller.preview_mode("system")
            self.assertEqual(self.app.palette().color(role).name(), "#fafafa")
            self.assertEqual(settings.value("appearance"), "light")
            controller.deleteLater()
            self.app.processEvents()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Omarchy runs on Linux")
    def test_omarchy_corners_follow_hyprland_rounding_and_square_off(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "current" / "theme" / "colors.toml"
            path.parent.mkdir(parents=True)
            path.write_text('background = "#000000"\nforeground = "#ffffff"\naccent = "#8d8d8d"\n')
            settings = QSettings(str(root / "settings.ini"), QSettings.Format.IniFormat)
            try:
                with patch.object(theme_module, "hyprland_rounding", return_value=0):
                    controller = ThemeController(self.app, settings, path)
                    self.assertEqual(theme_colors()["corner"], 0)
                    self.assertIn("border-radius: 0px", self.app.styleSheet())
                    self.assertNotRegex(self.app.styleSheet(), r"border-radius: [1-9]")
                corner_signals = []
                controller.cornersChanged.connect(lambda: corner_signals.append(1))
                with patch.object(theme_module, "hyprland_rounding", return_value=6):
                    controller.reload()
                    # The main window hears of a corners-only change by this signal; no palette event is sent to it.
                    self.assertEqual(corner_signals, [1])
                    self.assertEqual(theme_colors()["corner"], 0.75)
                    controller.set_mode("dark")
                    self.assertEqual(theme_colors()["corner"], 1.0)
            finally:
                CORNERS["scale"] = 1.0
                controller.deleteLater()
                self.app.processEvents()

    def test_qml_colors_crossfade_to_a_new_theme_while_a_window_shows(self):
        self.addCleanup(QApplication.setPalette, QApplication.palette())
        theme = Theme.shared()
        window = QWidget()
        window.show()
        self.addCleanup(window.close)
        QApplication.setPalette(make_palette(QColor("#000000"), QColor("#ffffff"), QColor("#3366ff")))
        theme.follow_palette()
        # A loaded machine can run the fade's last frames late, so wait for it to end rather than a fixed time.
        wait_for(lambda: theme.property("window").name() == "#000000", theme.DURATION + 3000)
        self.assertEqual(theme.property("window").name(), "#000000")

        QApplication.setPalette(make_palette(QColor("#ffffff"), QColor("#000000"), QColor("#3366ff")))
        theme.follow_palette()
        self.assertEqual(theme.target["window"].name(), "#ffffff")
        self.assertEqual(theme.property("window").name(), "#000000")
        self.assertFalse(theme.property("dark"))
        # The fade starts once the rest of the palette change has run, which takes longer with more windows open.
        deadline = time.monotonic() + 2
        while theme.animation.state() != theme.animation.State.Running and time.monotonic() < deadline:
            QTest.qWait(5)
        # Somewhere during the fade the color is between the two; a busy machine can skip the exact middle.
        between = []
        deadline = time.monotonic() + theme.DURATION / 1000 + 2
        while not between and time.monotonic() < deadline and theme.animation.state() == theme.animation.State.Running:
            lightness = theme.property("window").lightness()
            if 0 < lightness < 255:
                between.append(lightness)
            QTest.qWait(5)
        self.assertTrue(between, "the color jumped instead of fading")
        wait_for(lambda: theme.property("window").name() == "#ffffff", theme.DURATION + 3000)
        self.assertEqual(theme.property("window").name(), "#ffffff")

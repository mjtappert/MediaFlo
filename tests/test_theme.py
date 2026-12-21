from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from mediaflo import theme as theme_module
from mediaflo.quick import theme_colors
from mediaflo.theme import CORNERS, ThemeController, read_omarchy_colors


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
                with patch.object(theme_module, "hyprland_rounding", return_value=6):
                    controller.reload()
                    self.assertEqual(theme_colors()["corner"], 0.75)
                    controller.set_mode("dark")
                    self.assertEqual(theme_colors()["corner"], 1.0)
            finally:
                CORNERS["scale"] = 1.0
                controller.deleteLater()
                self.app.processEvents()

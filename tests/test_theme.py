from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from mediaflo.theme import ThemeController, read_omarchy_colors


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
            controller.set_mode("system")
            self.assertEqual(self.app.palette().color(role).name(), "#fafafa")
            controller.deleteLater()
            self.app.processEvents()

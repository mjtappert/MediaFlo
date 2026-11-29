import re
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QPoint, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import QStyleFactory


def read_omarchy_colors(path):
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    values = {}
    for line in text.splitlines():
        match = re.match(r'^\s*([\w-]+)\s*=\s*(?:["\']([^"\']*)["\']|([^\s]+))', line)
        if match:
            values[match.group(1)] = match.group(2) or match.group(3)
    result = {}
    for key, names in {
        "background": ("background", "bg", "color0"),
        "foreground": ("foreground", "fg", "color7"),
        "accent": ("accent", "blue", "color4"),
        "selection": ("selection", "selection_background", "color8"),
    }.items():
        for name in names:
            color = QColor(values.get(name, ""))
            if color.isValid():
                result[key] = color
                break
    if not {"background", "foreground"}.issubset(result):
        return {}
    return result


ARROW_DIR = Path(tempfile.gettempdir()) / "mediaflo-theme"


def chevron_image(color, direction):
    """Render a chevron as a PNG so style sheets can use it for dropdown and spin box arrows."""
    ARROW_DIR.mkdir(exist_ok=True)
    path = ARROW_DIR / f"chevron-{direction}-{color.lstrip('#')}.png"
    if not path.exists():
        pixmap = QPixmap(24, 24)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        points = [QPoint(6, 9), QPoint(12, 15), QPoint(18, 9)] if direction == "down" else [QPoint(6, 15), QPoint(12, 9), QPoint(18, 15)]
        painter.drawPolyline(QPolygon(points))
        painter.end()
        pixmap.save(str(path))
    return path


def mix(first, second, amount):
    return QColor.fromRgbF(*(first.getRgbF()[index] * (1 - amount) +
                             second.getRgbF()[index] * amount for index in range(3)))


def luminance(color):
    def linear(channel):
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
    return sum(weight * linear(channel) for weight, channel in
               zip((0.2126, 0.7152, 0.0722), color.getRgbF()[:3]))


def contrast_text(color):
    return QColor("black" if luminance(color) > 0.179 else "white")


def make_palette(background, foreground, accent, selection=None):
    panel = mix(background, foreground, 0.07)
    field = mix(background, foreground, 0.12)
    if selection:
        high, low = sorted((luminance(selection), luminance(foreground)), reverse=True)
        if (high + 0.05) / (low + 0.05) >= 4.5:
            panel = selection
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: background,
        QPalette.ColorRole.WindowText: foreground,
        QPalette.ColorRole.Base: field,
        QPalette.ColorRole.AlternateBase: panel,
        QPalette.ColorRole.Text: foreground,
        QPalette.ColorRole.Button: field,
        QPalette.ColorRole.ButtonText: foreground,
        QPalette.ColorRole.Highlight: accent,
        QPalette.ColorRole.HighlightedText: contrast_text(accent),
        QPalette.ColorRole.ToolTipBase: field,
        QPalette.ColorRole.ToolTipText: foreground,
        QPalette.ColorRole.PlaceholderText: mix(background, foreground, 0.68),
        QPalette.ColorRole.Link: accent,
    }
    for role, color in colors.items():
        palette.setColor(role, color)
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, mix(background, foreground, 0.48))
    return palette


class ThemeController(QObject):
    def __init__(self, app, settings, theme_path=None, parent=None):
        super().__init__(parent)
        self.app = app
        self.settings = settings
        self.mode = settings.value("appearance", "system", type=str)
        if self.mode not in {"system", "light", "dark"}:
            self.mode = "system"
        self.theme_path = Path(theme_path) if theme_path else Path.home() / ".local/state/omarchy/current/theme/colors.toml"
        self.system_palette = QPalette(app.palette())
        self.watcher = QFileSystemWatcher(self)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.reload)
        self.watcher.fileChanged.connect(self.schedule_reload)
        self.watcher.directoryChanged.connect(self.schedule_reload)
        app.styleHints().colorSchemeChanged.connect(self.system_changed)
        app.setStyle(QStyleFactory.create("Fusion"))
        self.reload()

    def schedule_reload(self, path):
        self.timer.start()

    def system_changed(self, scheme):
        if self.mode == "system":
            self.reload()

    def set_mode(self, mode):
        if mode not in {"system", "light", "dark"}:
            return
        self.mode = mode
        self.settings.setValue("appearance", mode)
        self.settings.sync()
        self.reload()

    def reload(self):
        watched = self.watcher.files() + self.watcher.directories()
        if watched:
            self.watcher.removePaths(watched)
        if sys.platform.startswith("linux"):
            current = self.theme_path.parent.parent
            ancestor = current
            while not ancestor.exists() and ancestor != ancestor.parent:
                ancestor = ancestor.parent
            candidates = {ancestor, ancestor.parent, current, self.theme_path.parent, self.theme_path}
            self.watcher.addPaths([str(path) for path in candidates if path.exists()])
        colors = read_omarchy_colors(self.theme_path) if sys.platform.startswith("linux") else {}
        if self.mode == "system" and colors:
            background = colors["background"]
            foreground = colors["foreground"]
            accent = colors.get("accent", QColor("#4d83df"))
            palette = make_palette(background, foreground, accent, colors.get("selection"))
        elif self.mode == "dark" or (self.mode == "system" and self.app.styleHints().colorScheme() == Qt.ColorScheme.Dark):
            palette = make_palette(QColor("#17191e"), QColor("#f0f2f5"), QColor("#8cb4ff"))
        elif self.mode == "light" or (self.mode == "system" and self.app.styleHints().colorScheme() == Qt.ColorScheme.Light):
            palette = make_palette(QColor("#f1f3f6"), QColor("#202631"), QColor("#285db4"))
        else:
            palette = QPalette(self.system_palette)
        self.app.setPalette(palette)
        self.app.setStyleSheet(self.stylesheet(palette))

    @staticmethod
    def stylesheet(palette):
        background = palette.color(QPalette.ColorRole.Window)
        foreground = palette.color(QPalette.ColorRole.WindowText)
        panel = mix(background, foreground, 0.07).name()
        border = mix(background, foreground, 0.24).name()
        muted = mix(background, foreground, 0.72).name()
        accent = palette.color(QPalette.ColorRole.Highlight).name()
        accent_text = contrast_text(QColor(accent)).name()
        field = palette.color(QPalette.ColorRole.Base).name()
        handle = mix(background, foreground, 0.32).name()
        arrow = mix(background, foreground, 0.78).name()
        up = chevron_image(arrow, "up").as_posix()
        down = chevron_image(arrow, "down").as_posix()
        return f"""
            QMainWindow, QScrollArea, QWidget#page {{ background: {background.name()}; }}
            QGroupBox {{ background: {panel}; border: 1px solid {border}; border-radius: 10px;
                         margin-top: 14px; padding: 16px 14px 12px; font-weight: 600; }}
            QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 12px; padding: 0 6px; background: {panel}; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; }}
            QLabel#welcome {{ color: {muted}; font-size: 14px; line-height: 150%; }}
            QToolButton {{ padding: 7px 12px; border: 1px solid {border}; border-radius: 6px; }}
            QToolButton:hover {{ border-color: {accent}; }}
            QToolButton#primary {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: 600; }}
            QToolButton::menu-indicator {{ image: none; width: 0px; }}
            QPushButton::menu-indicator {{ image: none; width: 0px; }}
            QTabWidget#inspector::pane {{ border: 0; border-top: 1px solid {border}; top: -1px; }}
            QTabBar#inspectorTabs::tab {{ padding: 9px 16px; border: 0; background: transparent; }}
            QTabBar#inspectorTabs::tab:selected {{ font-weight: 600; border-bottom: 2px solid {accent}; }}
            QListWidget#settingsNav {{ background: {panel}; border: 0; border-radius: 8px; padding: 6px; outline: 0; }}
            QListWidget#settingsNav::item {{ padding: 9px 12px; border-radius: 6px; }}
            QListWidget#settingsNav::item:selected {{ background: {accent}; color: {accent_text}; }}
            QListWidget#matchFiles::item, QListWidget#matchCandidates::item, QListWidget#artworkOptions::item {{ padding: 8px 10px; min-height: 24px; }}
            QListWidget#matchFiles, QListWidget#matchCandidates {{ padding: 4px; }}
            QLabel#appTitle {{ font-size: 24px; font-weight: 700; }}
            QLabel#subtitle, QLabel#hint, QLabel#attribution {{ color: {muted}; }}
            QLabel#fieldNote {{ color: {muted}; font-size: 12px; }}
            QLabel#sectionTitle {{ font-size: 15px; font-weight: 600; }}
            QLabel#artworkPreview {{ background: {background.name()}; border: 1px solid {border};
                                     border-radius: 6px; color: {muted}; }}
            QListWidget#artworkOptions::item {{ padding: 7px; border-bottom: 1px solid {border}; }}
            QPushButton {{ padding: 7px 12px; border: 1px solid {border}; border-radius: 5px; }}
            QPushButton:hover {{ border-color: {accent}; }}
            QPushButton#primary {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: 600; }}
            QPushButton#emphasis {{ border: 2px solid {accent}; color: {accent}; font-weight: 600; padding: 6px 13px; }}
            QPushButton#emphasis:hover {{ background: {panel}; }}
            QPushButton#emphasis:disabled {{ color: {muted}; background: {panel}; border: 1px solid {border}; }}
            QPushButton:disabled {{ color: {muted}; background: {panel}; border-color: {border}; }}
            QLineEdit, QTextEdit {{ padding: 5px; border: 1px solid {border}; border-radius: 6px; }}
            QLineEdit:focus, QTextEdit:focus {{ border-color: {accent}; }}
            QComboBox {{ padding: 5px 10px; padding-right: 30px; border: 1px solid {border}; border-radius: 6px; min-height: 18px; }}
            QComboBox:hover {{ border-color: {muted}; }}
            QComboBox:focus, QComboBox:on {{ border-color: {accent}; }}
            QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 28px; border: 0; background: transparent; }}
            QComboBox::down-arrow {{ image: url({down}); width: 12px; height: 12px; }}
            QComboBox QAbstractItemView {{ background: {field}; border: 1px solid {border}; border-radius: 6px; padding: 4px;
                                           outline: 0; selection-background-color: {accent}; selection-color: {accent_text}; }}
            QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 4px 8px; border-radius: 4px; }}
            QSpinBox {{ padding: 5px 10px; padding-right: 30px; border: 1px solid {border}; border-radius: 6px; }}
            QSpinBox:hover {{ border-color: {muted}; }}
            QSpinBox:focus {{ border-color: {accent}; }}
            QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 26px; border: 0; background: transparent; }}
            QSpinBox::up-button {{ subcontrol-position: top right; height: 13px; margin: 3px 3px 0 0; border-top-right-radius: 4px; }}
            QSpinBox::down-button {{ subcontrol-position: bottom right; height: 13px; margin: 0 3px 3px 0; border-bottom-right-radius: 4px; }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {panel}; }}
            QSpinBox::up-arrow {{ image: url({up}); width: 12px; height: 12px; }}
            QSpinBox::down-arrow {{ image: url({down}); width: 12px; height: 12px; }}
            QScrollBar:vertical {{ background: transparent; width: 14px; margin: 2px 2px 2px 0; }}
            QScrollBar:horizontal {{ background: transparent; height: 14px; margin: 0 2px 2px 2px; }}
            QScrollBar::handle:vertical {{ background: {handle}; min-height: 36px; margin: 0 3px; border-radius: 4px; }}
            QScrollBar::handle:horizontal {{ background: {handle}; min-width: 36px; margin: 3px 0; border-radius: 4px; }}
            QScrollBar::handle:hover {{ background: {muted}; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: 0; background: none; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
            QLineEdit[changed="true"], QTextEdit[changed="true"] {{ border: 2px solid {accent}; }}
            QTableWidget {{ border: 1px solid {border}; border-radius: 4px; gridline-color: {border}; }}
            QHeaderView::section {{ padding: 7px; border: 0; border-bottom: 1px solid {border}; font-weight: 600; }}
            QHeaderView#queueHeader::section {{ padding-left: 22px; padding-right: 14px; }}
            QCheckBox {{ spacing: 6px; }}
            QTabWidget#settingsTabs::pane {{ border: 1px solid {border}; border-radius: 6px; background: {panel}; }}
            QTabWidget#settingsTabs QTabBar::tab {{ padding: 9px 14px; border: 1px solid {border};
                                                    border-bottom: 0; border-top-left-radius: 5px;
                                                    border-top-right-radius: 5px; background: {background.name()}; }}
            QTabWidget#settingsTabs QTabBar::tab:selected {{ background: {panel}; border-top: 3px solid {accent}; }}
            QTabWidget#settingsTabs QTabBar::tab:hover {{ color: {accent}; }}
        """

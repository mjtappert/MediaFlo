import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QObject, QPoint, QRectF, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import QApplication, QMenu, QProxyStyle, QStyleFactory, QWidget


# How much to scale MediaFlo's corners. With the Omarchy theme it follows Hyprland's window rounding, so square
# windows get a square MediaFlo; 1 keeps MediaFlo's own corners.
CORNERS = {"scale": 1.0}
# The window rounding that matches MediaFlo's own corners: its buttons and fields use 8 px.
BASE_ROUNDING = 8


def hyprland_rounding():
    """Hyprland's window rounding in pixels, or None outside Hyprland or when it cannot be read."""
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or not shutil.which("hyprctl"):
        return None
    try:
        result = subprocess.run(["hyprctl", "-j", "getoption", "decoration:rounding"], capture_output=True, text=True,
                                timeout=1)
        return max(0, int(json.loads(result.stdout)["int"]))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def corner_scale(rounding):
    """The scale for MediaFlo's corners from a window rounding: 0 for square, up to 1.5 for very round windows."""
    return 1.0 if rounding is None else min(1.5, rounding / BASE_ROUNDING)


def scale_radii(css, scale):
    """The stylesheet with every border-radius scaled."""
    return re.sub(r"border-radius: (\d+)px", lambda match: f"border-radius: {round(int(match.group(1)) * scale)}px", css)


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
        points = {"down": [QPoint(6, 9), QPoint(12, 15), QPoint(18, 9)], "up": [QPoint(6, 15), QPoint(12, 9), QPoint(18, 15)],
                  "right": [QPoint(9, 6), QPoint(15, 12), QPoint(9, 18)]}[direction]
        painter.drawPolyline(QPolygon(points))
        painter.end()
        pixmap.save(str(path))
    return path


def switch_image(track, knob, on):
    """Render a pill switch as a PNG, at normal and double resolution, for check boxes shown as switches."""
    ARROW_DIR.mkdir(exist_ok=True)
    name = f"switch-40x24-{'on' if on else 'off'}-{track.lstrip('#')}-{knob.lstrip('#')}"
    for scale, suffix in ((1, ""), (2, "@2x")):
        path = ARROW_DIR / f"{name}{suffix}.png"
        if path.exists():
            continue
        pixmap = QPixmap(40 * scale, 24 * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(track))
        painter.drawRoundedRect(QRectF(1 * scale, 1 * scale, 38 * scale, 22 * scale), 11 * scale, 11 * scale)
        painter.setBrush(QColor(knob))
        painter.drawEllipse(QRectF((19 if on else 3) * scale, 3 * scale, 18 * scale, 18 * scale))
        painter.end()
        pixmap.save(str(path))
    return ARROW_DIR / f"{name}.png"


def check_image(color):
    """Render a checkmark as a PNG, at normal and double resolution, for ticked menu items."""
    ARROW_DIR.mkdir(exist_ok=True)
    name = f"check-{color.lstrip('#')}"
    for scale, suffix in ((1, ""), (2, "@2x")):
        path = ARROW_DIR / f"{name}{suffix}.png"
        if path.exists():
            continue
        pixmap = QPixmap(16 * scale, 16 * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color), 2 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(QPolygon([QPoint(3 * scale, 8 * scale), QPoint(7 * scale, 12 * scale), QPoint(13 * scale, 4 * scale)]))
        painter.end()
        pixmap.save(str(path))
    return ARROW_DIR / f"{name}.png"


def search_icon(color):
    """A small magnifying glass for search fields."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawEllipse(QRectF(6, 6, 15, 15))
    painter.drawLine(QPoint(19, 19), QPoint(26, 26))
    painter.end()
    return QIcon(pixmap)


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


class MenuStyle(QProxyStyle):
    """Fusion, with menus, dropdown lists, and tooltips in see-through windows so their rounded corners show no square edges,
    and dialog button icons in the button text colour."""

    def polish(self, target):
        if isinstance(target, QWidget) and (isinstance(target, QMenu) or target.inherits("QComboBoxPrivateContainer")
                                            or target.inherits("QTipLabel")):
            target.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            target.setWindowFlags(target.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        return super().polish(target)

    # The text colour standard dialog icons are drawn in; the theme sets it.
    icon_color = None

    def standardIcon(self, icon, option=None, widget=None):
        # The icon theme's Close, Cancel, OK, and other dialog icons are drawn in one colour, often near black, which
        # hardly shows on a dark button; they take the colour of the button text instead.
        result = super().standardIcon(icon, option, widget)
        if self.icon_color is None or not icon.name.startswith("SP_Dialog") or result.isNull():
            return result
        tinted = QIcon()
        for size in result.availableSizes() or [QSize(16, 16)]:
            for ratio in (1.0, 2.0):
                tinted.addPixmap(tinted_pixmap(result.pixmap(size, ratio), self.icon_color))
        return tinted


def tinted_pixmap(pixmap, color):
    """`pixmap` with every visible pixel in `color`, keeping its shape and edges."""
    tinted = QPixmap(pixmap.size())
    tinted.setDevicePixelRatio(pixmap.devicePixelRatio())
    tinted.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tinted)
    painter.drawPixmap(0, 0, pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(tinted.rect(), color)
    painter.end()
    return tinted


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
        # Long enough for Hyprland to reload its config after Omarchy's corners toggle.
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.reload)
        self.watcher.fileChanged.connect(self.schedule_reload)
        self.watcher.directoryChanged.connect(self.schedule_reload)
        app.styleHints().colorSchemeChanged.connect(self.system_changed)
        app.setStyle(MenuStyle(QStyleFactory.create("Fusion")))
        self.reload()

    def schedule_reload(self, path):
        self.timer.start()

    @classmethod
    def shared(cls, app, settings):
        """The app's one controller, so windows share one theme and one set of watched files."""
        controller = app.findChild(cls, "mediaflo-theme")
        if controller is None:
            controller = cls(app, settings, parent=app)
            controller.setObjectName("mediaflo-theme")
            return controller
        controller.settings = settings
        mode = settings.value("appearance", "system", type=str)
        controller.mode = mode if mode in {"system", "light", "dark"} else "system"
        controller.reload()
        return controller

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
            candidates = {ancestor, ancestor.parent, current, self.theme_path.parent, self.theme_path,
                          # Omarchy's corners toggle adds or removes a file here.
                          current.parent / "toggles" / "hypr"}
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
        style = self.app.style()
        if isinstance(style, MenuStyle):
            style.icon_color = QColor(palette.color(QPalette.ColorRole.ButtonText))
        omarchy = self.mode == "system" and bool(colors)
        scale = corner_scale(hyprland_rounding()) if omarchy else 1.0
        corners_changed = scale != CORNERS["scale"]
        CORNERS["scale"] = scale
        # Setting either one restyles every widget in the app, so leave them alone when the theme has not changed,
        # such as when another window opens or an unrelated file changes next to the Omarchy theme.
        if palette != self.app.palette():
            self.app.setPalette(palette)
        sheet = scale_radii(self.stylesheet(palette), scale)
        if sheet != self.app.styleSheet():
            self.app.setStyleSheet(sheet)
        if corners_changed:
            # QML panels take the theme again on a palette change; tell them when only the corners changed.
            for widget in QApplication.allWidgets():
                if hasattr(widget, "rootContext") and hasattr(widget, "images"):
                    QApplication.sendEvent(widget, QEvent(QEvent.Type.ApplicationPaletteChange))

    @staticmethod
    def stylesheet(palette):
        background = palette.color(QPalette.ColorRole.Window)
        foreground = palette.color(QPalette.ColorRole.WindowText)
        panel = mix(background, foreground, 0.07).name()
        border = mix(background, foreground, 0.24).name()
        muted = mix(background, foreground, 0.72).name()
        accent = palette.color(QPalette.ColorRole.Highlight).name()
        accent_text = contrast_text(QColor(accent)).name()
        # Titles are sized from the interface font, so they stay larger than the text under them at any size.
        base = QApplication.font().pointSizeF() if QApplication.instance() and QApplication.font().pointSizeF() > 0 else 10
        selected = mix(background, QColor(accent), 0.28).name()
        field = palette.color(QPalette.ColorRole.Base).name()
        handle = mix(background, foreground, 0.62).name()
        arrow = mix(background, foreground, 0.78).name()
        up = chevron_image(arrow, "up").as_posix()
        tick = check_image(accent).as_posix()
        right = chevron_image(arrow, "right").as_posix()
        switch_off = switch_image(mix(background, foreground, 0.32).name(), "#ffffff", False).as_posix()
        switch_on = switch_image(accent, accent_text, True).as_posix()
        switch_disabled = switch_image(mix(background, foreground, 0.16).name(), mix(background, foreground, 0.4).name(), False).as_posix()
        switch_disabled_on = switch_image(mix(background, QColor(accent), 0.4).name(), mix(background, foreground, 0.5).name(), True).as_posix()
        down = chevron_image(arrow, "down").as_posix()
        # Softer outlines and hover fills for buttons, chips, and cards.
        line = mix(background, foreground, 0.17).name()
        hover = mix(background, foreground, 0.08).name()
        raised = mix(QColor(field), foreground, 0.06).name()
        well = mix(background, QColor("black") if background.lightnessF() < 0.5 else QColor("white"), 0.22 if background.lightnessF() < 0.5 else 0.55).name()
        return f"""
            QWidget#page * {{ font-size: {base * 0.9:.1f}pt; }}
            QMainWindow, QScrollArea, QWidget#page {{ background: {background.name()}; }}
            QGroupBox {{ background: {panel}; border: 1px solid {border}; border-radius: 10px;
                         margin-top: 14px; padding: 16px 14px 12px; font-weight: 600; }}
            QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 12px; padding: 0 6px; background: {panel}; }}
            QCheckBox::indicator {{ width: 40px; height: 24px; image: url({switch_off}); }}
            QCheckBox::indicator:checked {{ image: url({switch_on}); }}
            QCheckBox::indicator:disabled {{ image: url({switch_disabled}); }}
            QCheckBox::indicator:checked:disabled {{ image: url({switch_disabled_on}); }}
            QLabel#welcome {{ color: {muted}; font-size: 14px; line-height: 150%; }}
            QToolButton {{ padding: 7px 12px; border: 1px solid {border}; border-radius: 6px; }}
            QToolButton:hover {{ border-color: {accent}; }}
            QToolButton#primary {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: 600; }}
            QToolButton::menu-indicator {{ image: none; width: 0px; }}
            QPushButton::menu-indicator {{ image: none; width: 0px; }}
            QTabWidget#inspector::pane {{ border: 0; border-top: 1px solid {border}; top: -1px; }}
            QTabBar#inspectorTabs::tab {{ padding: 9px 16px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: {muted}; }}
            QTabBar#inspectorTabs::tab:hover {{ color: {foreground.name()}; }}
            QTabBar#inspectorTabs::tab:selected {{ font-weight: 600; color: {accent}; border-bottom: 2px solid {accent}; }}
            QFrame#settingsSide {{ background: {panel}; border-right: 1px solid {border}; }}
            QListWidget#settingsNav {{ background: transparent; border: 0; outline: 0; }}
            QListWidget#settingsNav::item {{ padding: 9px 12px; border-radius: 6px; margin: 1px 0; }}
            QListWidget#settingsNav::item:hover {{ background: {mix(background, foreground, 0.12).name()}; }}
            QListWidget#settingsNav::item:selected {{ background: {selected}; color: {foreground.name()}; font-weight: 600; }}
            QFrame#card {{ background: {panel}; border: 1px solid {mix(background, foreground, 0.1).name()}; border-radius: 14px; }}
            QFrame#card QLabel {{ background: transparent; }}
            QFrame#flyout {{ background: {field}; border: 1px solid {border}; border-radius: 10px; }}
            QFrame#flyout QLabel {{ background: transparent; }}
            QLabel#flyoutTitle {{ font-size: {base * 1.05:.1f}pt; font-weight: 600; }}
            QLabel#flyoutFile {{ font-weight: 600; }}
            QLabel#flyoutHeading {{ color: {muted}; font-size: {base * 0.85:.1f}pt; font-weight: 600; letter-spacing: 1px; }}
            QLabel#flyoutWarning {{ color: {mix(foreground, QColor("#e27d1e"), 0.7).name()}; }}
            QFrame#flyoutRule {{ background: {mix(QColor(field), foreground, 0.14).name()}; border: 0; }}
            QProgressBar#flyoutBar {{ background: {mix(QColor(field), foreground, 0.16).name()}; border: 0; border-radius: 3px; }}
            QProgressBar#flyoutBar::chunk {{ background: {accent}; border-radius: 3px; }}
            QLabel#cardTitle {{ font-size: {base * 1.1:.1f}pt; font-weight: 600; }}
            QLabel#pageTitle {{ font-size: {base * 1.55:.1f}pt; font-weight: 700; }}
            QFrame#card QLabel#example, QLabel#example {{ font-family: monospace; background: {field}; border-radius: 6px; padding: 6px 9px; }}
            QFrame#card QLabel#example[problem="true"] {{ color: #d64541; }}
            QFrame#dialogBar {{ border-top: 1px solid {border}; }}
            QMenu {{ background: {field}; border: 1px solid {border}; border-radius: 9px; padding: 6px; }}
            QToolTip {{ background: {raised}; color: {foreground.name()}; border: 1px solid {line}; border-radius: 8px;
                        padding: 6px 10px; font-size: {base * 0.9:.1f}pt; }}
            QMenu::item {{ padding: 7px 28px 7px 12px; border-radius: 6px; margin: 1px 0; }}
            QMenu::item:selected {{ background: {selected}; color: {foreground.name()}; }}
            QMenu::item:disabled {{ color: {muted}; }}
            QMenu::separator {{ height: 1px; background: {border}; margin: 5px 10px; }}
            QMenu::indicator {{ width: 16px; height: 16px; left: 8px; }}
            QMenu::indicator:checked {{ image: url({tick}); }}
            QMenu::right-arrow {{ image: url({right}); width: 12px; height: 12px; right: 8px; }}
            QFrame#card QLabel#keycap {{ font-family: monospace; font-weight: 600; background: {field}; border: 1px solid {border};
                                         border-bottom-width: 2px; border-radius: 5px; padding: 2px 8px; }}
            QToolButton#icon {{ padding: 0; border: 0; border-radius: 5px; min-width: 26px; min-height: 26px; }}
            QToolButton#icon:hover {{ background: {mix(background, foreground, 0.14).name()}; }}
            QToolButton#keep {{ padding: 3px 10px; border-radius: 10px; }}
            QToolButton#keep:checked {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: 600; }}
            QFrame#dialogBar QLabel {{ background: transparent; }}
            QListWidget#matchFiles::item, QListWidget#matchCandidates::item, QListWidget#artworkOptions::item {{ padding: 8px 10px; min-height: 24px; }}
            QListWidget#matchFiles, QListWidget#matchCandidates {{ padding: 4px; }}
            QLabel#appTitle {{ font-size: 24px; font-weight: 700; }}
            QLabel#subtitle, QLabel#hint, QLabel#attribution {{ color: {muted}; }}
            QLabel#fieldNote {{ color: {muted}; font-size: 12px; }}
            QLabel#sectionTitle {{ font-size: 15px; font-weight: 600; }}
            QLabel#artworkPreview {{ background: {background.name()}; border: 1px solid {border};
                                     border-radius: 6px; color: {muted}; }}
            QListWidget#artworkOptions::item {{ padding: 7px; border-bottom: 1px solid {border}; }}
            QPushButton {{ padding: 7px 14px; border: 1px solid {line}; border-radius: 8px; font-weight: 500; }}
            QPushButton:hover {{ background: {hover}; border-color: {border}; }}
            QPushButton:pressed {{ background: {mix(background, foreground, 0.14).name()}; }}
            QPushButton#primary {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: 600; }}
            QPushButton#primary:hover {{ background: {QColor(accent).lighter(112).name()}; border-color: {QColor(accent).lighter(112).name()}; }}
            QPushButton#emphasis {{ border: 1px solid {accent}; color: {accent}; font-weight: 600; background: transparent; }}
            QPushButton#emphasis:hover {{ background: {mix(background, QColor(accent), 0.14).name()}; }}
            QPushButton#emphasis:disabled {{ color: {muted}; background: {panel}; border: 1px solid {border}; }}
            QPushButton:disabled, QPushButton#primary:disabled {{ color: {muted}; background: {panel}; border-color: {border}; }}
            QLineEdit, QTextEdit {{ padding: 5px 8px; border: 1px solid {line}; border-radius: 8px; }}
            QLineEdit#queueFilter {{ background: {well}; padding: 6px 10px; }}
            QLineEdit:focus, QTextEdit:focus {{ border-color: {accent}; }}
            QComboBox {{ padding: 5px 10px; padding-right: 30px; border: 1px solid {line}; border-radius: 8px; min-height: 18px; }}
            QComboBox:hover {{ border-color: {muted}; }}
            QComboBox:focus, QComboBox:on {{ border-color: {accent}; }}
            QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 28px; border: 0; background: transparent; }}
            QComboBox::down-arrow {{ image: url({down}); width: 12px; height: 12px; }}
            QComboBox {{ combobox-popup: 0; }}
            QComboBoxPrivateContainer {{ background: transparent; border: 0; }}
            QComboBox QAbstractItemView {{ background: {field}; border: 1px solid {border}; border-radius: 9px; padding: 6px;
                                           outline: 0; selection-background-color: {selected}; selection-color: {foreground.name()}; }}
            QComboBox QAbstractItemView::item {{ min-height: 20px; padding: 5px 12px; border-radius: 6px; margin: 1px 0; }}
            QComboBox QAbstractItemView::item:hover {{ background: {selected}; }}
            QComboBox QAbstractItemView::item:selected {{ background: {selected}; color: {foreground.name()}; }}
            QSpinBox {{ padding: 5px 10px; padding-right: 30px; border: 1px solid {border}; border-radius: 6px; }}
            QSpinBox:hover {{ border-color: {muted}; }}
            QSpinBox:focus {{ border-color: {accent}; }}
            QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 26px; border: 0; background: transparent; }}
            QSpinBox::up-button {{ subcontrol-position: top right; height: 13px; margin: 3px 3px 0 0; border-top-right-radius: 4px; }}
            QSpinBox::down-button {{ subcontrol-position: bottom right; height: 13px; margin: 0 3px 3px 0; border-bottom-right-radius: 4px; }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {panel}; }}
            QSpinBox::up-arrow {{ image: url({up}); width: 12px; height: 12px; }}
            QSpinBox::down-arrow {{ image: url({down}); width: 12px; height: 12px; }}
            QScrollBar:vertical {{ background: {border}; width: 14px; margin: 2px 2px 2px 0; border-radius: 7px; }}
            QScrollBar:horizontal {{ background: {border}; height: 14px; margin: 0 2px 2px 2px; border-radius: 7px; }}
            QScrollBar::handle:vertical {{ background: {handle}; min-height: 36px; margin: 2px; border-radius: 5px; }}
            QScrollBar::handle:horizontal {{ background: {handle}; min-width: 36px; margin: 2px; border-radius: 5px; }}
            QScrollBar::handle:hover {{ background: {muted}; }}
            QScrollBar::handle:pressed {{ background: {foreground.name()}; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: 0; background: none; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
            QLineEdit[changed="true"], QTextEdit[changed="true"] {{ border: 2px solid {accent}; }}
            QTableWidget {{ border: 1px solid {border}; border-radius: 4px; gridline-color: {border}; }}
            QTableWidget#queue {{ border-radius: 8px; background: {panel}; selection-background-color: {selected};
                                  selection-color: {foreground.name()}; }}
            QPushButton#chip, QPushButton#queueFilterButton {{ border-radius: 14px; padding: 5px 13px; background: transparent; }}
            QPushButton#chip:hover, QPushButton#queueFilterButton:hover {{ background: {hover}; }}
            QPushButton#queueFilterButton:checked {{ background: {selected}; border-color: {accent}; }}
            QTableWidget#reviewTable, QTableWidget#applyPreview, QTableWidget#resultsTable, QTreeWidget#undoTable, QTreeWidget#undoDetails, QTreeWidget#automationActivity, QTableWidget#trackTable,
            QListWidget#reviewList, QListWidget#matchFiles, QListWidget#matchCandidates, QListWidget#artworkOptions {{ border: 1px solid {border}; border-radius: 8px;
                background: {panel}; outline: 0; selection-background-color: {selected}; selection-color: {foreground.name()}; }}
            QPushButton#chip:checked {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: 600; }}
            QHeaderView::section {{ padding: 7px; border: 0; border-bottom: 1px solid {border}; font-weight: 600; }}
            QTableWidget#resultsTable::item, QTreeWidget#undoTable::item, QTreeWidget#automationActivity::item, QTableWidget#trackTable::item {{ padding: 4px 8px; }}
            QTreeWidget#undoDetails::item {{ padding: 2px 4px; }}
            QListWidget#applySteps {{ border: 1px solid {border}; border-radius: 8px; background: {panel}; padding: 4px; }}
            QListWidget#applySteps::item {{ padding: 5px 6px; }}
            QHeaderView#queueHeader::section {{ padding-left: 10px; padding-right: 14px; }}
            QCheckBox {{ spacing: 8px; }}
            QTabWidget#settingsTabs::pane {{ border: 1px solid {border}; border-radius: 6px; background: {panel}; }}
            QTabWidget#settingsTabs QTabBar::tab {{ padding: 9px 14px; border: 1px solid {border};
                                                    border-bottom: 0; border-top-left-radius: 5px;
                                                    border-top-right-radius: 5px; background: {background.name()}; }}
            QTabWidget#settingsTabs QTabBar::tab:selected {{ background: {panel}; border-top: 3px solid {accent}; }}
            QTabWidget#settingsTabs QTabBar::tab:hover {{ color: {accent}; }}
        """

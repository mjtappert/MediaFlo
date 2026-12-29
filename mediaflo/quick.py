"""Qt Quick (QML) panels shown inside the regular dialogs: a QQuickWidget that loads a file from assets/qml, gets the
app's colors as `theme`, and shows images handed to it from Python. The dialogs keep their Python interface; QML only
draws the panel and reports what was picked."""

from pathlib import Path

from PySide6.QtCore import (Property, QAbstractListModel, QByteArray, QEasingCurve, QEvent, QModelIndex, QObject, QSettings, Qt, QTimer,
                            QUrl, QVariantAnimation, Signal, Slot)
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPalette
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget

from .icons import ICONS
from .menus import MenuHost
from .subtitle_cards import LEVEL_COLORS
from .theme import CORNERS, contrast_text, mix

QML_DIR = Path(__file__).resolve().parent / "assets" / "qml"
# Fusion with MediaFlo's own tooltips. It is chosen when the first panel is made: creating the application resets
# the style, and Qt Quick Controls keep the one they first load with.
STYLE_DIR = QML_DIR / "style"


def theme_colors(palette=None):
    """The colors the QML panels draw with, from the app palette, so they follow Light, Dark, and the Omarchy theme."""
    palette = palette or QApplication.palette()
    background = palette.color(QPalette.ColorRole.Window)
    foreground = palette.color(QPalette.ColorRole.WindowText)
    accent = palette.color(QPalette.ColorRole.Highlight)
    colors = {
        "window": background, "text": foreground, "accent": accent, "accentText": contrast_text(accent),
        "panel": mix(background, foreground, 0.07), "raised": mix(background, foreground, 0.11),
        "border": mix(background, foreground, 0.2), "muted": mix(background, foreground, 0.62),
        "selected": mix(background, accent, 0.22), "dark": QColor(background).lightnessF() < 0.5,
    }
    # A well a little deeper than the window for lists: darker on dark themes, paler on light ones.
    colors["sunken"] = mix(background, QColor("black") if colors["dark"] else QColor("white"), 0.22 if colors["dark"] else 0.55)
    colors.update({level: QColor(*rgb) for level, rgb in LEVEL_COLORS.items()})
    # Anything that leaves this computer, such as files uploaded to a server: a color no status or theme accent uses.
    colors["remote"] = QColor(150, 88, 226)
    # One set of status names for MediaFlo and plugins alike.
    colors.update({status: QColor(colors[level]) for status, level in STATUS_LEVELS.items()})
    colors["corner"] = CORNERS["scale"]
    return colors


STATUS_LEVELS = {"good": "ready", "warning": "orange", "bad": "red", "info": "rename"}
COLOR_KEYS = ("window", "text", "accent", "accentText", "panel", "raised", "border", "muted", "selected", "sunken",
              "remote", *LEVEL_COLORS, *STATUS_LEVELS)


def _color(key, notify):
    return Property(QColor, lambda self: self.shown[key], notify=notify)


class Theme(QObject):
    """The app's one `theme` for every QML panel. When the theme changes, its colors fade from the old ones to the new
    over DURATION ms, so every panel crossfades together; `dark` and `corner` change at once. `target` holds the
    colors it is heading to."""

    colorsChanged = Signal()
    shapeChanged = Signal()
    buttonLabelsChanged = Signal()
    sizeUnitsChanged = Signal()
    DURATION = 260
    # Below this window width, buttons in the adaptive label mode show just their icon.
    COMPACT_WIDTH = 760

    def __init__(self, parent=None):
        super().__init__(parent)
        from . import appsettings
        self._button_labels = appsettings.button_labels(QSettings())
        self._size_units = appsettings.size_units(QSettings())
        self.target = theme_colors()
        self.shown = dict(self.target)
        self.start = dict(self.target)
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setDuration(self.DURATION)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.animation.valueChanged.connect(self._step)

    @classmethod
    def shared(cls):
        app = QApplication.instance()
        theme = app.findChild(cls, "mediaflo-qml-theme")
        if theme is None:
            theme = cls(app)
            theme.setObjectName("mediaflo-qml-theme")
        return theme

    def follow_palette(self):
        """Head for the app palette's colors: fading when a window is showing, at once when none is."""
        colors = theme_colors()
        if colors == self.target:
            return
        shape = (colors["dark"], colors["corner"]) != (self.target["dark"], self.target["corner"])
        self.target = colors
        self.animation.stop()
        if shape:
            self.shown.update(dark=colors["dark"], corner=colors["corner"])
            self.shapeChanged.emit()
        if any(window.isVisible() for window in QGuiApplication.topLevelWindows()):
            self.start = {key: QColor(self.shown[key]) for key in COLOR_KEYS}
            # Start once the rest of the theme change has run, so none of the fade is spent waiting on it.
            QTimer.singleShot(0, self.animation.start)
        else:
            self._step(1.0)

    def _step(self, progress):
        self.shown.update({key: mix(self.start[key], self.target[key], progress) if progress < 1 else QColor(self.target[key])
                           for key in COLOR_KEYS})
        self.colorsChanged.emit()

    @Property(bool, notify=shapeChanged)
    def dark(self):
        return self.shown["dark"]

    @Property(float, notify=shapeChanged)
    def corner(self):
        return self.shown["corner"]

    def set_size_units(self, units):
        """Show file sizes in decimal (GB) or binary (GiB) units, as Settings → General → Appearance says, in every
        panel and plugin window at once."""
        if units in ("decimal", "binary") and units != self._size_units:
            self._size_units = units
            self.sizeUnitsChanged.emit()

    @Property(str, constant=True)
    def language(self):
        """MediaFlo's interface language, such as "en" or "fr", read when MediaFlo starts."""
        from .i18n import current_language
        return current_language()

    @Property(str, notify=sizeUnitsChanged)
    def sizeUnits(self):
        """"decimal" or "binary": how MediaFlo shows file sizes."""
        return self._size_units

    @Slot("QVariant", result=str)
    def sizeText(self, size):
        """A size in bytes as MediaFlo shows sizes, such as 4.37 GiB or 4.69 GB. Bind to sizeUnits as well to follow a
        change: `theme.sizeUnits, theme.sizeText(bytes)`."""
        from .properties import size_text
        try:
            size = max(0, int(float(size or 0)))
        except (TypeError, ValueError):
            return ""
        if 0 < size < 1000:
            size = 1024 if self._size_units != "decimal" else 1000  # never "0 KB" for something that is there
        return size_text(size, self._size_units)

    def set_button_labels(self, mode):
        """Show buttons with an icon with their labels ("labels"), as just the icon ("icons"), or with their labels
        only while there is room ("adaptive"), in every panel and plugin window at once."""
        from .appsettings import BUTTON_LABELS
        if mode in BUTTON_LABELS and mode != self._button_labels:
            self._button_labels = mode
            self.buttonLabelsChanged.emit()

    @Property(str, notify=buttonLabelsChanged)
    def buttonLabels(self):
        return self._button_labels

    @Property(int, constant=True)
    def compactWidth(self):
        return self.COMPACT_WIDTH

    window = _color("window", colorsChanged)
    text = _color("text", colorsChanged)
    accent = _color("accent", colorsChanged)
    accentText = _color("accentText", colorsChanged)
    panel = _color("panel", colorsChanged)
    raised = _color("raised", colorsChanged)
    border = _color("border", colorsChanged)
    muted = _color("muted", colorsChanged)
    selected = _color("selected", colorsChanged)
    sunken = _color("sunken", colorsChanged)
    red = _color("red", colorsChanged)
    orange = _color("orange", colorsChanged)
    yellow = _color("yellow", colorsChanged)
    rename = _color("rename", colorsChanged)
    ready = _color("ready", colorsChanged)
    remote = _color("remote", colorsChanged)
    good = _color("good", colorsChanged)
    warning = _color("warning", colorsChanged)
    bad = _color("bad", colorsChanged)
    info = _color("info", colorsChanged)


class ImageStore(QQuickImageProvider):
    """Images for one panel, by name. put() returns a new image:// address each time, so QML shows the new image."""

    def __init__(self, scheme):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.scheme = scheme
        self.images = {}
        self.version = 0

    def put(self, name, image):
        self.version += 1
        self.images[name] = image
        return f"image://{self.scheme}/{self.version}/{name}"

    def requestImage(self, image_id, size, requested_size):
        image = self.images.get(image_id.split("/", 1)[-1])
        return image if image is not None else QImage()


class RowModel(QAbstractListModel):
    """A list of dicts for QML, one role per key."""

    def __init__(self, keys, parent=None):
        super().__init__(parent)
        self.keys = list(keys)
        self.rows = []

    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + number: QByteArray(key.encode()) for number, key in enumerate(self.keys)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        number = role - Qt.ItemDataRole.UserRole
        return self.rows[index.row()].get(self.keys[number]) if 0 <= number < len(self.keys) else None

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = [dict(row) for row in rows]
        self.endResetModel()

    def sync_rows(self, rows):
        """Show `rows`, changing only what differs, so a list that is asked again every few seconds keeps its scroll
        position and its rows are not rebuilt: rows that changed are updated in place, and rows are added or taken
        away at the end."""
        rows = [dict(row) for row in rows]
        shared = min(len(rows), len(self.rows))
        for number in range(shared):
            old, new = self.rows[number], rows[number]
            if old != new:
                changed = [key for key in self.keys if old.get(key) != new.get(key)]
                self.rows[number] = new
                self.dataChanged.emit(self.index(number), self.index(number), [Qt.ItemDataRole.UserRole + self.keys.index(key) for key in changed])
        if len(rows) > shared:
            self.beginInsertRows(QModelIndex(), shared, len(rows) - 1)
            self.rows.extend(rows[shared:])
            self.endInsertRows()
        elif len(self.rows) > shared:
            self.beginRemoveRows(QModelIndex(), shared, len(self.rows) - 1)
            del self.rows[shared:]
            self.endRemoveRows()

    def update(self, row, **values):
        self.rows[row].update(values)
        roles = [Qt.ItemDataRole.UserRole + self.keys.index(key) for key in values]
        self.dataChanged.emit(self.index(row), self.index(row), roles)


class QuickPanel(QQuickWidget):
    """A QML file from assets/qml, given `theme`, an image store at image://<scheme>/, and `properties` as
    context properties (such as models). `root` is its top item; its signals are connected by the dialog."""

    def __init__(self, name, scheme, properties=None, parent=None):
        if QQuickStyle.name() != "MediaFlo":
            QQuickStyle.setStyle("MediaFlo")
        super().__init__(parent)
        self.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self.theme = Theme.shared()
        self.setClearColor(self.theme.shown["window"])
        self.theme.colorsChanged.connect(self._follow_window_color)
        self.images = ImageStore(scheme)
        self.engine().addImageProvider(scheme, self.images)
        self.engine().addImportPath(str(STYLE_DIR))
        context = self.rootContext()
        context.setContextProperty("theme", self.theme)
        context.setContextProperty("icons", ICONS)
        for key, value in (properties or {}).items():
            context.setContextProperty(key, value)
        self.prepare()
        # Unloaded as MediaFlo quits, while the objects its QML reads are still there.
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.release)
        source = name if isinstance(name, Path) else QML_DIR / f"{name}.qml"
        self.setSource(QUrl.fromLocalFile(str(source)))
        if self.status() == QQuickWidget.Status.Error:
            raise RuntimeError("; ".join(error.toString() for error in self.errors()))
        self.root = self.rootObject()

    def prepare(self):
        """Called before the QML is loaded, to give it more context properties or images."""

    @staticmethod
    def release_all(window):
        """Unload every QML panel inside `window`, before it is deleted: a panel deleted after the window it reads,
        as `dialog` or `settings`, has its bindings read again with that gone, and each warns that it is null."""
        for panel in window.findChildren(QuickPanel):
            panel.release()

    def release(self):
        """Unload the QML while the objects it reads, such as its dialog, are still there. Deleted after them, its
        bindings are read again with them gone, and warn that they are null."""
        if not self.source().isEmpty():
            self.setSource(QUrl())

    def event(self, event):
        # Light, Dark, and Omarchy theme changes reach QML as the palette changes.
        if event.type() in (QEvent.Type.ApplicationPaletteChange, QEvent.Type.PaletteChange):
            self.theme.follow_palette()
        return super().event(event)

    @Slot()
    def _follow_window_color(self):
        self.setClearColor(self.theme.shown["window"])


def qml_errors(folder=QML_DIR):
    """Compile every QML file under `folder` as the panels would, and return the errors, such as a module the packaged
    app left out. Nothing is shown."""
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    if QQuickStyle.name() != "MediaFlo":
        QQuickStyle.setStyle("MediaFlo")
    engine = QQmlEngine()
    engine.addImportPath(str(STYLE_DIR))
    errors = []
    for path in sorted(Path(folder).rglob("*.qml")):
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(path)))
        errors += [error.toString() for error in component.errors()]
    return errors


_kept = set()


def dialog_parent(dialog_owner):
    """The parent widget for a dialog opened by `dialog_owner`: the main window is a QML window, not a widget, so its
    dialogs are top-level windows that pickers.keep_dialogs_over_window() keeps above it."""
    return dialog_owner if isinstance(dialog_owner, QWidget) else None


def keep_open(dialog, dialog_owner):
    """Keep a dialog with no parent widget alive until it is closed, as a parent would have."""
    if dialog_owner is not None and not isinstance(dialog_owner, QWidget):
        _kept.add(dialog)
        dialog.finished.connect(lambda *_args: _kept.discard(dialog))


class QuickDialog(QDialog):
    """A dialog drawn entirely in QML. The Python class keeps the dialog's logic and its interface to callers; QML
    gets the dialog as `dialog`, its translated text as `words`, and whatever models the subclass passes to show().
    QML reads `dialog.state`, which set_state() updates, and calls the dialog's slots, accept(), and reject()."""

    changed = Signal()

    def __init__(self, title, parent=None, size=(820, 520), minimum=(480, 320)):
        super().__init__(dialog_parent(parent))
        self.owner = parent
        keep_open(self, parent)
        self.setWindowTitle(title)
        self.resize(*size)
        self.setMinimumSize(*minimum)
        self._state = {}
        self.view = None

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    def set_state(self, **values):
        state = {**self._state, **values}
        if state != self._state:
            self._state = state
            self.changed.emit()

    def show_qml(self, name, words=None, scheme="dialog", **properties):
        """Load assets/qml/<name>.qml as the dialog's whole contents."""
        # The dialog's own menus (menus.Menu made with the dialog as parent) open over it, in DialogPage.qml.
        self.menu_host = MenuHost(None, self)
        self.view = QuickPanel(name, scheme, {"dialog": self, "words": words or {}, "menus": self.menu_host, **properties}, self)
        self.menu_host.window = self.view
        self.view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.setFocusProxy(self.view)
        return self.view

    def deleteLater(self):
        if self.view is not None:
            self.view.release()
        super().deleteLater()

    @Slot()
    def close_dialog(self):
        self.reject()

    @Slot()
    def accept_dialog(self):
        self.accept()

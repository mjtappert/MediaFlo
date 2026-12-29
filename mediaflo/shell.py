"""The main window as one Qt Quick window. Main.qml draws all of it; the window's Python code keeps its state in
plain objects (see state_controls) and its menus in menus.Menu, as it did when it was made of widgets. `Shell` loads
the window, `ScenePart` is one QML part of it with its own bridge and images, `Splitter` is where the file list ends
and the details begin, and `ShellBridge` is what Main.qml reads and calls as `shell`."""

from PySide6.QtCore import (Property, QByteArray, QDataStream, QIODevice, QObject, QPoint, QPointF, QRect, Qt, QTimer,
                            QUrl, Signal, Slot)
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle

from .icons import ICONS
from .menus import MenuHost
from .quick import QML_DIR, STYLE_DIR, ImageStore, Theme


class ScenePart(QObject):
    """One part of the window's scene, such as the header or the file list: `root` is its top item in Main.qml,
    found by `object_name`, and `images` its image store at image://<scheme>/. `properties` are given to QML."""

    def __init__(self, shell, object_name, scheme, properties=None):
        super().__init__(shell)
        self.shell = shell
        self.object_name = object_name
        self.theme = Theme.shared()
        self.images = ImageStore(scheme)
        self.root = None
        shell.engine.addImageProvider(scheme, self.images)
        for key, value in (properties or {}).items():
            shell.engine.rootContext().setContextProperty(key, value)
        shell.parts.append(self)

    def prepare(self):
        """Called before the QML is loaded, to give it more context properties or images."""

    def attach(self):
        self.root = self.shell.item(self.object_name)

    def engine(self):
        return self.shell.engine

    def window(self):
        return self.shell.window

    def devicePixelRatioF(self):
        if self.shell.window is not None:
            return self.shell.window.devicePixelRatio()
        screen = QGuiApplication.primaryScreen()
        return screen.devicePixelRatio() if screen is not None else 1.0

    def width(self):
        return round(self.root.width()) if self.root is not None else 0

    def height(self):
        return round(self.root.height()) if self.root is not None else 0

    def isVisible(self):
        return bool(self.root is not None and self.root.isVisible() and self.shell.window.isVisible())

    def mapToGlobal(self, point):
        """A point in this part, in screen coordinates."""
        return self.root.mapToGlobal(QPointF(point)).toPoint()

    def scene_to_global(self, x, y):
        """A point in the window, as QML's mapToItem(null, …) gives it, in screen coordinates."""
        return self.shell.window.mapToGlobal(QPoint(round(x), round(y)))

    def global_rect(self, x, y, width, height):
        top_left = self.scene_to_global(x, y)
        return QRect(top_left.x(), top_left.y(), round(width), round(height))


class Splitter(QObject):
    """Where the file list ends and the details begin, as the share of the room the list takes; Main.qml lays the
    two out side by side, or one above the other when `orientation` is vertical, and reports how much room it has."""

    changed = Signal()
    splitterMoved = Signal(int, int)
    MINIMUM = 260

    def __init__(self, fraction=5 / 11, parent=None):
        super().__init__(parent)
        self._orientation = Qt.Orientation.Horizontal
        self._fraction = fraction
        self._total = 1200
        self._review_visible = True

    def orientation(self):
        return self._orientation

    def setOrientation(self, orientation):
        if orientation != self._orientation:
            self._orientation = orientation
            self.changed.emit()

    def fraction(self):
        return self._fraction

    def setFraction(self, fraction):
        fraction = min(max(float(fraction), 0.05), 0.95)
        if abs(fraction - self._fraction) > 1e-6:
            self._fraction = fraction
            self.changed.emit()

    def total(self):
        return self._total

    def set_total(self, total):
        self._total = max(int(total), 0)

    def sizes(self):
        if not self._review_visible:
            return [self._total, 0]
        first = self.first_size()
        return [first, self._total - first]

    def first_size(self):
        limit = min(self.MINIMUM, self._total // 2)
        return max(limit, min(self._total - limit, round(self._total * self._fraction)))

    def setSizes(self, sizes):
        total = sum(sizes)
        if len(sizes) == 2 and total > 0:
            self.setFraction(sizes[0] / total)

    def moveSplitter(self, position, _index=1):
        """Move the edge between the list and the details to `position`, as dragging it does."""
        if self._total > 0:
            self.setFraction(position / self._total)
        self.splitterMoved.emit(self.first_size(), 1)

    def isReviewVisible(self):
        return self._review_visible

    def setReviewVisible(self, visible):
        if bool(visible) != self._review_visible:
            self._review_visible = bool(visible)
            self.changed.emit()

    @staticmethod
    def legacy_fraction(state):
        """The list's share from a QSplitter.saveState() that MediaFlo 1.11 and earlier saved, or None."""
        if not isinstance(state, QByteArray) or state.isEmpty():
            return None
        stream = QDataStream(state, QIODevice.OpenModeFlag.ReadOnly)
        magic = stream.readInt32()
        stream.readInt32()
        count = stream.readUInt32()
        if magic != 0xFF or count != 2:
            return None
        sizes = [stream.readInt32(), stream.readInt32()]
        if stream.status() != QDataStream.Status.Ok or sum(sizes) <= 0 or min(sizes) < 0:
            return None
        return sizes[0] / sum(sizes)


class ShellBridge(QObject):
    """What Main.qml shows and calls as `shell`. The window keeps its toolbar, filters, banner, and layout in plain
    objects; sync() copies them here whenever one of them changes."""

    stateChanged = Signal()
    splitChanged = Signal()
    filterTextChanged = Signal()
    filterOpenRequested = Signal()
    filterCloseRequested = Signal()
    tipRequested = Signal(str, float, float)
    tipHidden = Signal()
    toastChanged = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.controls = {}
        self._state = {}
        self._toast = {"text": "", "level": "info", "serial": 0, "milliseconds": 0}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self.sync)

    def get_state(self):
        return self._state

    state = Property("QVariantMap", get_state, notify=stateChanged)

    def get_toast(self):
        return self._toast

    toast = Property("QVariantMap", get_toast, notify=toastChanged)

    def show_toast(self, text, level="good", milliseconds=6000):
        """Shows `text` in the note that floats over the bottom of the window, with a dot in its level's colour."""
        self._toast = {"text": text, "level": level, "serial": self._toast["serial"] + 1, "milliseconds": milliseconds}
        self.toastChanged.emit()

    def watch(self, key, control):
        """Show `control` (a state_controls object) in QML as `key`."""
        self.controls[key] = control
        control.changed.connect(self.schedule)

    def schedule(self, *_args):
        self.timer.start()

    def sync(self):
        self.timer.stop()
        state = self.window.shell_state()
        if state != self._state:
            self._state = state
            self.stateChanged.emit()

    def get_filter_text(self):
        return self.window.queue_filter_text.text() if hasattr(self.window, "queue_filter_text") else ""

    filterText = Property(str, get_filter_text, notify=filterTextChanged)

    def get_fraction(self):
        return self.window.splitter.fraction()

    def get_stacked(self):
        return self.window.splitter.orientation() == Qt.Orientation.Vertical

    def get_review_visible(self):
        return self.window.splitter.isReviewVisible()

    fraction = Property(float, get_fraction, notify=splitChanged)
    stacked = Property(bool, get_stacked, notify=splitChanged)
    reviewVisible = Property(bool, get_review_visible, notify=splitChanged)

    @Slot(result=bool)
    def closeRequested(self):
        return self.window.close_requested()

    @Slot(str, float, float, float, float)
    def press(self, key, x, y, width, height):
        """A toolbar button was clicked: open its menu under it, or run it."""
        control = self.controls.get(key)
        if control is None or not control.isEnabled() or self.window.busy:
            return
        menu = control.menu()
        if menu is not None:
            menu.popup(self.window.shell.window.mapToGlobal(QPoint(round(x), round(y + height + 2))))
        else:
            control.click()

    @Slot(str)
    def chooseFilter(self, key):
        button = self.window.filter_buttons.get(key)
        if button is not None and not self.window.busy:
            button.click()

    @Slot(str)
    def setFilterText(self, text):
        self.window.queue_filter_text.edit(text)

    @Slot()
    def openFilter(self):
        self.window.open_queue_filter()

    @Slot(bool)
    def filterShown(self, shown):
        self.window.queue_filter_shown(shown)

    @Slot(float, float)
    def moveSplit(self, position, total):
        splitter = self.window.splitter
        splitter.set_total(total)
        splitter.moveSplitter(round(position))

    @Slot(float)
    def setSplitTotal(self, total):
        self.window.splitter.set_total(total)

    @Slot(str)
    def openLink(self, link):
        self.window.open_link(link)

    @Slot()
    def openKeySettings(self):
        self.window.configure(page="metadata")

    @Slot()
    def dismissBanner(self):
        self.window.dismiss_key_banner()

    @Slot()
    def undo(self):
        if not self.window.busy:
            self.window.undo_changes()

    @Slot()
    def settings(self):
        if not self.window.busy:
            self.window.configure()

    @Slot()
    def remote(self):
        self.window.show_remote_window()

    @Slot(str)
    def launchPlugin(self, identifier):
        self.window.launcher_open_plugin(identifier)

    @Slot(str, bool)
    def pinPlugin(self, identifier, pinned):
        self.window.pin_plugin(identifier, pinned)

    @Slot()
    def closeLauncher(self):
        self.window.hide_launcher()

    @Slot()
    def launcherManage(self):
        self.window.hide_launcher()
        if not self.window.busy:
            self.window.configure(page="plugins")

    @Slot()
    def launcherFlow(self):
        self.window.hide_launcher()
        self.window.show_flow_window()

    @Slot(float, float)
    def flowMenu(self, x, y):
        self.window.show_flow_menu(self.window.shell.window.mapToGlobal(QPoint(round(x), round(y))))

    @Slot(float, float)
    def openPlugin(self, x, y):
        self.window.show_plugins(self.window.shell.window.mapToGlobal(QPoint(round(x), round(y))))

    @Slot(str, float, float)
    def openPluginButton(self, key, x, y):
        self.window.open_plugin_button(key, self.window.shell.window.mapToGlobal(QPoint(round(x), round(y))))

    @Slot(str, int)
    def movePlugin(self, identifier, index):
        self.window.move_plugin(identifier, index)

    def show_tip(self, text, x, y):
        """Show `text` as a tooltip at (x, y) in the window."""
        if text:
            self.tipRequested.emit(text, float(x), float(y))
        else:
            self.tipHidden.emit()


class Shell(QObject):
    """Loads Main.qml into one QML engine with every part's bridge and images; `window` is the QQuickWindow."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        if QQuickStyle.name() != "MediaFlo":
            QQuickStyle.setStyle("MediaFlo")
        self.controller = controller
        self.engine = QQmlApplicationEngine(self)
        self.engine.addImportPath(str(STYLE_DIR))
        self.window = None
        self.parts = []
        # What QML reported while loading or running, such as a binding to something missing.
        self.errors = []
        self.engine.warnings.connect(lambda warnings: self.errors.extend(warning.toString() for warning in warnings))
        self.theme = Theme.shared()
        self.bridge = ShellBridge(controller, self)
        self.menus = MenuHost(None, self)
        # Menus made with the window as their parent find their host here.
        controller.menu_host = self.menus
        context = self.engine.rootContext()
        context.setContextProperty("theme", self.theme)
        context.setContextProperty("icons", ICONS)
        context.setContextProperty("shell", self.bridge)
        context.setContextProperty("menus", self.menus)

    def load(self):
        for part in self.parts:
            part.prepare()
        self.engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        roots = self.engine.rootObjects()
        if not roots:
            raise RuntimeError("Main.qml could not be loaded")
        self.window = roots[0]
        self.menus.window = self.window
        for part in self.parts:
            part.attach()
        # The application announces a palette change as a signal; a filter on the window would send every event it gets,
        # each frame's update requests and every mouse move, through Python.
        QGuiApplication.instance().paletteChanged.connect(self.palette_changed)
        from .theme import ThemeController
        controller = QGuiApplication.instance().findChild(ThemeController, "mediaflo-theme")
        if controller is not None:
            controller.cornersChanged.connect(self.palette_changed)
        return self.window

    def item(self, name):
        if self.window is None:
            return None
        found = self.window.findChild(QQuickItem, name)
        if found is not None:
            return found
        # Items a Repeater makes have no QObject parent, so only the visual tree leads to them.
        pending = [self.window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        return None

    def palette_changed(self, _palette=None):
        self.theme.follow_palette()
        self.controller.palette_changed()

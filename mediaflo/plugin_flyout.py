"""The QML card over a plugin's status-line pill: that plugin's current file, progress, time spent, time left,
and frames per second."""

from PySide6.QtCore import Property, QObject, QRect, QTimer, Signal, Slot

from .i18n import tr
from .shell import ScenePart


class PluginFlyoutBridge(QObject):
    changed = Signal()
    shownChanged = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self._state = {}
        self._shown = False
        self._anchor = QRect()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    def set_state(self, **state):
        if state != self._state:
            self._state = state
            self.changed.emit()

    def get_shown(self):
        return self._shown

    shown = Property(bool, get_shown, notify=shownChanged)

    @Property(float, notify=shownChanged)
    def anchorLeft(self):
        return float(self._anchor.x())

    @Property(float, notify=shownChanged)
    def anchorTop(self):
        return float(self._anchor.y())

    def set_shown(self, shown, anchor=None):
        anchor = QRect(anchor) if anchor is not None else self._anchor
        if shown != self._shown or anchor != self._anchor:
            self._shown, self._anchor = shown, anchor
            self.shownChanged.emit()

    @Slot()
    def openControls(self):
        flyout = self.window.plugin_flyout
        anchor = QRect(flyout.anchor)
        flyout.hide()
        self.window.show_plugin_activity(flyout.key, self.window.footer_view.bridge.global_rect(
            anchor.x(), anchor.y(), anchor.width(), anchor.height()).topLeft())

    @Slot(bool)
    def hover(self, inside):
        """The pointer moved onto or off the card."""
        self.window.plugin_flyout.card_hovered(inside)

    @Slot()
    def closed(self):
        """The card closed itself, such as when Escape was pressed."""
        self.set_shown(False)


class PluginFlyout(ScenePart):
    """Shown above the plugin pill in the status line while the pointer is over it (reported with `hover`) or over
    the card itself, and refreshed with `refresh` as plugins report progress. Clicking the card opens the plugin
    controls. Main.qml draws it as a popup; `anchor` is the pill's place in the window."""

    def __init__(self, shell, window):
        self.bridge = PluginFlyoutBridge(window)
        super().__init__(shell, "pluginFlyout", "plugin-flyout", {"pluginFlyout": self.bridge})
        self.bridge.setParent(self)
        self.owner = window
        self.anchor = QRect()
        # The pill's plugin, as plugin_activity keys it; the card shows only that plugin.
        self.key = ""
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        # Long enough to move the pointer from the status bar up onto the card.
        self.hide_timer.setInterval(400)
        self.hide_timer.timeout.connect(self.hide)

    def hover(self, inside, anchor, key=""):
        """The pointer moved onto (`inside`) or off the pill of the plugin `key`, whose QRect in the window is
        `anchor`."""
        if inside:
            self.anchor = QRect(anchor)
            self.key = key
            self.hide_timer.stop()
            self.popup()
        else:
            self.hide_timer.start()

    def card_hovered(self, inside):
        if inside:
            self.hide_timer.stop()
        else:
            self.hide_timer.start()

    def popup(self):
        if not self.refresh():
            return
        self.bridge.set_shown(True, self.anchor)

    def hide(self):
        self.hide_timer.stop()
        self.bridge.set_shown(False)

    def isVisible(self):
        return self.bridge.get_shown()

    def refresh(self):
        """Fill the card from the pill's plugin, hiding it once it is no longer busy; returns whether it is."""
        rows = [row for row in self.owner.plugin_activity() if not self.key or row.get("key") == self.key]
        self.bridge.set_state(plugins=rows, optionsText=tr("Click for plugin controls"))
        if not rows:
            self.hide()
        return bool(rows)

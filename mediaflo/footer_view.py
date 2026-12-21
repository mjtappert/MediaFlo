"""The bottom of the main window in QML: the move switch, the collection, Apply, and the status line beneath them."""

from PySide6.QtCore import Property, QObject, QPoint, QPointF, QRect, QTimer, Signal, Slot
from PySide6.QtWidgets import QSizePolicy, QToolTip

from .quick import QuickPanel


def bar_state(bar):
    """[visible, busy, fraction] of a hidden QProgressBar."""
    busy = bar.maximum() == 0
    span = max(bar.maximum() - bar.minimum(), 1)
    return {"visible": not bar.isHidden(), "busy": busy,
            "value": 0.0 if busy else max(0.0, min(1.0, (bar.value() - bar.minimum()) / span)), "tip": bar.toolTip()}


def button_state(button):
    return {"visible": not button.isHidden(), "enabled": button.isEnabled(), "text": button.text().replace("&&", "&"),
            "tip": button.toolTip()}


class FooterBridge(QObject):
    """What AppFooter.qml shows. The window keeps its footer and status bar widgets, hidden, as the state it reads and
    writes; sync() copies them here, so every existing caller of those widgets keeps working."""

    stateChanged = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.panel = None
        self._state = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self.sync)

    def get_state(self):
        return self._state

    state = Property("QVariantMap", get_state, notify=stateChanged)

    def schedule(self):
        """Sync once the current burst of changes is over."""
        self.timer.start()

    def sync(self):
        self.timer.stop()
        w = self.window
        if not hasattr(w, "summary_label"):
            return
        move = w.move_files
        state = {
            "move": {"visible": not move.isHidden(), "checked": move.isChecked(), "text": move.text(), "tip": move.toolTip()},
            "collection": button_state(w.collection_button),
            "warning": w.apply_warning.text(),
            "count": w.apply_count.text(),
            "apply": button_state(w.apply_button),
            "message": w.statusBar().currentMessage(),
            "progress": bar_state(w.progress),
            "cancel": button_state(w.cancel_button),
            "automation": button_state(w.automation_button),
            "jobsProgress": bar_state(w.jobs_progress),
            "jobs": button_state(w.jobs_button),
            "summary": w.summary_label.text(),
        }
        if state != self._state:
            self._state = state
            self.stateChanged.emit()

    def global_rect(self, x, y, width, height):
        top_left = self.panel.mapToGlobal(QPoint(round(x), round(y)))
        return QRect(top_left.x(), top_left.y(), round(width), round(height))

    @Slot(str, float, float, float, float)
    def showTip(self, text, x, y, width, height):
        area = self.global_rect(x, y, width, height)
        QToolTip.showText(area.topLeft() + QPoint(0, -8), text, self.panel, self.panel.rect())

    @Slot()
    def hideTip(self):
        QToolTip.hideText()

    @Slot(bool)
    def setMoveFiles(self, checked):
        self.window.move_files.setChecked(checked)

    @Slot(float, float, float, float)
    def openCollections(self, x, y, width, height):
        self.window.collection_menu.popup(self.global_rect(x, y, width, height).bottomLeft())

    @Slot()
    def apply(self):
        if self.window.apply_button.isEnabled():
            self.window.apply_checked()

    @Slot()
    def cancel(self):
        if self.window.cancel_button.isEnabled():
            self.window.cancel_task()

    @Slot()
    def showAutomation(self):
        self.window.show_automation_activity()

    @Slot(float, float, float, float)
    def openJobs(self, x, y, width, height):
        self.window.jobs_flyout.hide()
        self.window.open_jobs_menu(self.global_rect(x, y, width, height))

    @Slot(bool, float, float, float, float)
    def hoverJobs(self, inside, x, y, width, height):
        self.window.jobs_flyout.hover(inside, self.global_rect(x, y, width, height))


class AppFooter(QuickPanel):
    def __init__(self, window, parent=None):
        self.bridge = FooterBridge(window)
        super().__init__("AppFooter", "footer", {"footer": self.bridge}, parent)
        self.bridge.setParent(self)
        self.bridge.panel = self
        self.setObjectName("appFooter")
        self.setFixedHeight(70)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def jobs_rect(self):
        """The write queue chip's global QRect, for its menu when it is opened from the keyboard or the card."""
        chip = self.root.findChild(QObject, "jobsChip")
        if chip is None or not chip.property("visible"):
            return QRect(self.mapToGlobal(QPoint(self.width() - 8, self.height() - 26)), self.mapToGlobal(QPoint(self.width(), self.height())))
        point = chip.mapToItem(None, QPointF(0, 0))
        return self.bridge.global_rect(point.x(), point.y(), chip.width(), chip.height())

"""The top of the main window in QML: the logo, the name, and the step trail."""

from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtWidgets import QSizePolicy

from .i18n import tr
from .quick import QuickPanel


class StepTrail(QObject):
    """What AppHeader.qml shows; `activated` gives the key of a clicked step."""

    stepsChanged = Signal()
    activated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._steps = []

    def get_steps(self):
        return self._steps

    def set_steps(self, steps):
        if steps != self._steps:
            self._steps = steps
            self.stepsChanged.emit()

    steps = Property("QVariantList", get_steps, notify=stepsChanged)

    @Property(str, constant=True)
    def title(self):
        return tr("MediaFlo")

    @Property(QUrl, constant=True)
    def logo(self):
        return QUrl.fromLocalFile(str(Path(__file__).with_name("assets") / "mediaflo.svg"))

    @Slot(str)
    def activate(self, key):
        self.activated.emit(key)


class AppHeader(QuickPanel):
    def __init__(self, parent=None):
        self.trail = StepTrail()
        super().__init__("AppHeader", "header", {"header": self.trail}, parent)
        self.trail.setParent(self)
        self.setObjectName("appHeader")
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(tr("Click a step to show the files at that step"))

"""The top of the main window in QML: the logo, the name, and the step trail."""

import math
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Property, QObject, QPointF, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QPainter
from PySide6.QtWidgets import QApplication, QSizePolicy

from .i18n import tr
from .quick import QuickPanel


@lru_cache(maxsize=64)
def ink_nudge(text, family, pixel_size, bold=True):
    """How far (x, y) to move `text`, laid out as a QML Text, so the ink itself is centred rather than its advance
    width and line height: digits sit high in their line, and a 1 leans left. Measured by drawing it four times larger."""
    scale = 4
    font = QFont(family)
    font.setPixelSize(pixel_size * scale)
    font.setBold(bold)
    metrics = QFontMetricsF(font)
    pad = 8 * scale
    image = QImage(int(metrics.horizontalAdvance(text) + 2 * pad), int(metrics.height() + 2 * pad), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setFont(font)
    painter.setPen(Qt.GlobalColor.black)
    painter.drawText(QPointF(pad, pad + metrics.ascent()), text)
    painter.end()
    rows = [y for y in range(image.height()) if any(image.pixelColor(x, y).alpha() > 96 for x in range(image.width()))]
    columns = [x for x in range(image.width()) if any(image.pixelColor(x, y).alpha() > 96 for y in rows)]
    if not rows:
        return [0.0, 0.0]
    line = math.ceil((metrics.ascent() + metrics.descent()) / scale) * scale
    dx = pad + metrics.horizontalAdvance(text) / 2 - (columns[0] + columns[-1] + 1) / 2
    dy = pad + line / 2 - (rows[0] + rows[-1] + 1) / 2
    return [round(dx / scale, 2), round(dy / scale, 2)]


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
        family = QApplication.font().family()
        steps = [dict(step, nudge=ink_nudge(str(number), family, 11)) for number, step in enumerate(steps, 1)]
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

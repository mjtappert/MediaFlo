"""The square art crop editor: the whole poster with the square that will be saved over it, to drag, resize, or put
back where MediaFlo chose."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from .artwork import auto_square
from .cards import dialog_shell
from .i18n import tr


class CropView(QWidget):
    """The image, fitted to the view, with a square to drag; the mouse wheel makes it larger or smaller."""

    changed = Signal()

    def __init__(self, image, parent=None):
        super().__init__(parent)
        self.image = image
        self.setMinimumSize(360, 420)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        x, y, side = auto_square(image)
        self.square = QRectF(x, y, side, side)
        self.drag = None

    def fitted(self):
        """Where the image is drawn, and how much smaller than it really is."""
        scale = min(self.width() / self.image.width(), self.height() / self.image.height())
        width, height = self.image.width() * scale, self.image.height() * scale
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height), scale

    def set_square(self, x, y, side):
        largest = min(self.image.width(), self.image.height())
        side = max(largest * 0.25, min(side, largest))
        x = min(max(0, x), self.image.width() - side)
        y = min(max(0, y), self.image.height() - side)
        self.square = QRectF(x, y, side, side)
        self.update()
        self.changed.emit()

    def resize_square(self, side):
        """Keep the middle of the square where it is while its size changes."""
        centre = self.square.center()
        self.set_square(centre.x() - side / 2, centre.y() - side / 2, side)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area, scale = self.fitted()
        painter.drawImage(area, self.image)
        shown = QRectF(area.left() + self.square.left() * scale, area.top() + self.square.top() * scale,
                       self.square.width() * scale, self.square.height() * scale)
        outside = QPainterPath()
        outside.addRect(area)
        inside = QPainterPath()
        inside.addRect(shown)
        painter.fillPath(outside.subtracted(inside), QColor(0, 0, 0, 150))
        painter.setPen(QPen(QColor(255, 255, 255), 2))
        painter.drawRect(shown)
        # Thirds, as a guide for where faces sit well.
        painter.setPen(QPen(QColor(255, 255, 255, 90), 1))
        for third in (1, 2):
            painter.drawLine(QPointF(shown.left() + shown.width() * third / 3, shown.top()),
                             QPointF(shown.left() + shown.width() * third / 3, shown.bottom()))
            painter.drawLine(QPointF(shown.left(), shown.top() + shown.height() * third / 3),
                             QPointF(shown.right(), shown.top() + shown.height() * third / 3))

    def mousePressEvent(self, event):
        self.drag = (event.position(), QPointF(self.square.topLeft()))
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag is None:
            return
        start, corner = self.drag
        _area, scale = self.fitted()
        moved = (event.position() - start) / scale
        self.set_square(corner.x() + moved.x(), corner.y() + moved.y(), self.square.width())

    def mouseReleaseEvent(self, _event):
        self.drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        self.resize_square(self.square.width() * (1 - 0.05 * steps))


class SquareCropDialog(QDialog):
    """Choose the square of a poster to save as square art. `crop` then holds (left, top, side) as shares of the
    image's width, height, and shorter side."""

    def __init__(self, data, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Square art"))
        self.resize(560, 760)
        layout, bar = dialog_shell(self, tr("Square art"), tr("Drag the square to choose what is kept, or use the mouse wheel or the slider to change its size."))
        self.image = QImage.fromData(data)
        self.view = CropView(self.image)
        layout.addWidget(self.view, 1)
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel(tr("Size")))
        self.size = QSlider(Qt.Orientation.Horizontal)
        self.size.setRange(25, 100)
        self.size.valueChanged.connect(lambda value: self.view.resize_square(min(self.image.width(), self.image.height()) * value / 100))
        size_row.addWidget(self.size, 1)
        layout.addLayout(size_row)
        self.view.changed.connect(self.follow_view)
        self.follow_view()
        auto = QPushButton(tr("Auto"))
        auto.setToolTip(tr("Put the square back where MediaFlo chose, avoiding the poster's words where it can."))
        auto.clicked.connect(lambda: self.view.set_square(*auto_square(self.image)))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Use this square"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bar.addWidget(auto)
        bar.addStretch()
        bar.addWidget(buttons)

    def follow_view(self):
        self.size.blockSignals(True)
        self.size.setValue(round(self.view.square.width() / min(self.image.width(), self.image.height()) * 100))
        self.size.blockSignals(False)

    @property
    def crop(self):
        square = self.view.square
        return square.left() / self.image.width(), square.top() / self.image.height(), square.width() / min(self.image.width(), self.image.height())

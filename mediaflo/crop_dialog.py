"""The square art crop editor: the whole poster with the square that will be saved over it, to drag, resize, or put
back where MediaFlo chose. The poster and square are drawn in QML (SquareCrop.qml); the square is kept here."""

from PySide6.QtCore import QRectF, Slot
from PySide6.QtGui import QImage

from .artwork import auto_square
from .i18n import tr
from .quick import QuickDialog


class SquareCropDialog(QuickDialog):
    """Choose the square of a poster to save as square art. `crop` then holds (left, top, side) as shares of the
    image's width, height, and shorter side."""

    def __init__(self, data, parent=None):
        super().__init__(tr("Square art"), parent, size=(560, 760), minimum=(420, 560))
        self.image = QImage.fromData(data)
        x, y, side = auto_square(self.image)
        self.square = QRectF(x, y, side, side)
        words = {"title": tr("Square art"), "summary": tr("Drag the square to choose what is kept, or use the mouse wheel or the slider to change its size."),
                 "size": tr("Size"), "auto": tr("Auto"), "autoTip": tr("Put the square back where MediaFlo chose, avoiding the poster's words where it can."),
                 "use": tr("Use this square"), "cancel": tr("Cancel"), "poster": tr("Poster")}
        self.show_qml("SquareCrop", words)
        self.set_state(source=self.view.images.put("poster", self.image), imageWidth=self.image.width(), imageHeight=self.image.height())
        self.show_square()

    def shorter(self):
        return min(self.image.width(), self.image.height())

    def show_square(self):
        self.set_state(x=self.square.left(), y=self.square.top(), side=self.square.width(),
                       size=round(self.square.width() / self.shorter() * 100) if self.shorter() else 100)

    @Slot(float, float, float)
    def set_square(self, x, y, side):
        largest = self.shorter()
        side = max(largest * 0.25, min(side, largest))
        x = min(max(0, x), self.image.width() - side)
        y = min(max(0, y), self.image.height() - side)
        self.square = QRectF(x, y, side, side)
        self.show_square()

    @Slot(float)
    def resize_square(self, side):
        """Keep the middle of the square where it is while its size changes."""
        centre = self.square.center()
        self.set_square(centre.x() - side / 2, centre.y() - side / 2, side)

    @Slot(int)
    def set_size(self, percent):
        self.resize_square(self.shorter() * percent / 100)

    @Slot()
    def auto(self):
        self.set_square(*auto_square(self.image))

    @property
    def crop(self):
        square = self.square
        return square.left() / self.image.width(), square.top() / self.image.height(), square.width() / self.shorter()

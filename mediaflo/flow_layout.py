from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QWidgetItem


class FlowLayout(QLayout):
    """Lays widgets out in a row and wraps them onto further rows when they do not fit, so a narrow window never
    squeezes a button smaller than its text. Items in a row are centred on each other, and with `last_right` the last
    item sits at the right edge of its row, like one after a stretch in a box layout."""

    def __init__(self, parent=None, spacing=8, row_spacing=None, last_right=False):
        super().__init__(parent)
        self.items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)
        self.row_spacing = spacing if row_spacing is None else row_spacing
        self.last_right = last_right

    def addItem(self, item):
        self.items.append(item)

    def insertWidget(self, index, widget):
        self.addChildWidget(widget)
        self.items.insert(max(0, min(index, len(self.items))), QWidgetItem(widget))
        self.invalidate()

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, apply=True)

    def sizeHint(self):
        visible = [item for item in self.items if not item.isEmpty()]
        width = sum(item.sizeHint().width() for item in visible) + self.spacing() * max(0, len(visible) - 1)
        height = max((item.sizeHint().height() for item in visible), default=0)
        margins = self.contentsMargins()
        return QSize(width + margins.left() + margins.right(), height + margins.top() + margins.bottom())

    def minimumSize(self):
        size = QSize()
        for item in self.items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def rows(self, width):
        rows, row, used = [], [], 0
        for item in self.items:
            if item.isEmpty():
                continue
            hint = item.sizeHint().width()
            if row and used + self.spacing() + hint > width:
                rows.append(row)
                row, used = [], 0
            used += (self.spacing() if row else 0) + hint
            row.append(item)
        if row:
            rows.append(row)
        return rows

    def arrange(self, rect, apply):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        y = area.y()
        last = next((item for item in reversed(self.items) if not item.isEmpty()), None)
        for number, row in enumerate(self.rows(area.width())):
            if number:
                y += self.row_spacing
            height = max(item.sizeHint().height() for item in row)
            if apply:
                x = area.x()
                for item in row:
                    hint = item.sizeHint()
                    width = min(hint.width(), area.width())
                    if self.last_right and item is last:
                        x = max(x, area.right() + 1 - width)
                    item.setGeometry(QRect(QPoint(x, y + (height - hint.height()) // 2), QSize(width, hint.height())))
                    x += width + self.spacing()
            y += height
        return y - area.y() + margins.top() + margins.bottom()

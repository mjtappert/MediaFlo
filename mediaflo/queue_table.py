from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QLabel, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget

from .i18n import register, tr


class QueueHeader(QHeaderView):
    """Plain header; drag a heading to reorder columns and drag its edge to resize."""


# A cell's pill, as (level, text), and the muted second line under its text.
PILL_ROLE = Qt.ItemDataRole.UserRole + 1
DETAIL_ROLE = Qt.ItemDataRole.UserRole + 2
# A lightning bolt at the right of a name, for whether an MP4 is fast start: "ready" (it is), "rename" (it becomes
# so when applied), or "orange" (it is not, drawn crossed out).
BADGE_ROLE = Qt.ItemDataRole.UserRole + 3
BOLT = ((9.5, 1), (3, 9.2), (7.6, 9.2), (6, 15), (13, 6.6), (8.4, 6.6), (10.6, 1))


class QueueDelegate(QStyledItemDelegate):
    """Draws status and subtitle cells as coloured pills, and names with a muted second line. The cell text stays
    as it is, for sorting, tooltips, and screen readers."""

    def paint(self, painter, option, index):
        pill, detail = index.data(PILL_ROLE), index.data(DETAIL_ROLE)
        # A faint line between rows, in place of the grid.
        painter.save()
        line = option.palette.color(QPalette.ColorRole.Text)
        line.setAlphaF(0.1)
        painter.setPen(line)
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()
        if pill is None and detail is None:
            alignment = index.data(Qt.ItemDataRole.TextAlignmentRole)
            if alignment is None or not Qt.AlignmentFlag(int(alignment)) & Qt.AlignmentFlag.AlignRight:
                super().paint(painter, option, index)
                return
            # A right-aligned value, such as a size, ends where its heading does, clear of the next column's pill.
            view = QStyleOptionViewItem(option)
            self.initStyleOption(view, index)
            text = view.text
            view.text = ""
            option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, view, painter, option.widget)
            painter.save()
            painter.setFont(view.font)
            painter.setPen(option.palette.color(QPalette.ColorRole.HighlightedText if option.state & QStyle.StateFlag.State_Selected
                                                else QPalette.ColorRole.Text))
            painter.drawText(option.rect.adjusted(10, 0, -14, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
            painter.restore()
            return
        view = QStyleOptionViewItem(option)
        self.initStyleOption(view, index)
        # Copies: clearing the option below would otherwise clear these too.
        text, font, icon = view.text, QFont(view.font), QIcon(view.icon)
        view.text = ""
        view.icon = type(view.icon)()
        view.features &= ~QStyleOptionViewItem.ViewItemFeature.HasDecoration
        widget = option.widget
        widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, view, painter, widget)
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(10, 0, -8, 0)
        foreground = option.palette.color(QPalette.ColorRole.Text)
        if detail is None:
            self.draw_pill(painter, rect, pill, font, foreground)
            painter.restore()
            return
        if not icon.isNull():
            size = view.decorationSize
            top = rect.top() + (rect.height() - size.height()) // 2
            icon.paint(painter, QRect(rect.left(), top, size.width(), size.height()))
            rect.setLeft(rect.left() + size.width() + 12)
        if pill is not None:
            width = self.draw_pill(painter, rect, pill, font, foreground, right=True)
            rect.setRight(rect.right() - width - 10)
        badge = index.data(BADGE_ROLE)
        if badge:
            self.draw_bolt(painter, QRectF(rect.right() - 22, rect.center().y() - 11, 22, 22), badge)
            rect.setRight(rect.right() - 30)
        lines = [text, *(str(detail).split("\n") if detail else [])]
        painter.setFont(font)
        height = painter.fontMetrics().height()
        top = rect.center().y() - (height * len(lines) + 2 * (len(lines) - 1)) // 2
        for number, line_text in enumerate(lines):
            if number:
                small = QFont(font)
                small.setBold(False)
                painter.setFont(small)
                painter.setPen(option.palette.color(QPalette.ColorRole.PlaceholderText))
            else:
                unchanged = index.column() == 2 and text == index.siblingAtColumn(1).data()
                painter.setPen(option.palette.color(QPalette.ColorRole.PlaceholderText) if unchanged else foreground)
            painter.drawText(rect.left(), top, rect.width(), height, Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(line_text, Qt.TextElideMode.ElideRight if number else Qt.TextElideMode.ElideMiddle, rect.width()))
            top += height + 2
        painter.restore()

    @staticmethod
    def draw_bolt(painter, box, level):
        """A lightning bolt in `box` in the colour for `level`; crossed out for "orange", a file that is not fast start."""
        from .subtitle_cards import LEVEL_COLORS
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        color = QColor(*LEVEL_COLORS[level])
        # A tinted circle, like the dots in the pills, with the bolt in it.
        fill = QColor(color)
        fill.setAlphaF(0.24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawEllipse(box)
        inner = box.adjusted(box.width() * 0.2, box.height() * 0.2, -box.width() * 0.2, -box.height() * 0.2)
        scale = inner.width() / 16
        bolt = QPolygonF([QPointF(inner.left() + x * scale, inner.top() + y * scale) for x, y in BOLT])
        painter.setBrush(color)
        painter.drawPolygon(bolt)
        if level == "orange":
            pen = QPen(color, 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(box.left() + box.width() * 0.2, box.bottom() - box.height() * 0.2),
                             QPointF(box.right() - box.width() * 0.2, box.top() + box.height() * 0.2))
        painter.restore()

    @staticmethod
    def draw_pill(painter, rect, pill, font, foreground, right=False):
        """Draw a pill for (level, text) at the left of `rect`, or its right; returns its width."""
        from .subtitle_cards import LEVEL_COLORS
        level, label = pill
        bold = QFont(font)
        bold.setBold(True)
        painter.setFont(bold)
        metrics = painter.fontMetrics()
        label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, max(rect.width() - 30, 20))
        height = metrics.height() + 6
        width = metrics.horizontalAdvance(label) + 30
        box = QRectF(rect.right() - width if right else rect.left(), rect.center().y() - height / 2 + 1, width, height)
        color = QColor(*LEVEL_COLORS[level])
        fill = QColor(color)
        fill.setAlphaF(0.24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(box, height / 2, height / 2)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(box.left() + 9, box.center().y() - 3.5, 7, 7))
        painter.setPen(foreground)
        painter.drawText(box.adjusted(21, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        return width



def bolt_pixmap(level, size=20, ratio=1.0):
    """The list's lightning bolt for `level` as a picture, for the legend in Settings."""
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QueueDelegate.draw_bolt(painter, QRectF(0, 0, size, size), level)
    painter.end()
    return pixmap


WELCOME_HTML = (
    "<div style='font-size:34px; margin-bottom:4px'>⇣</div>"
    "<div style='font-size:18px; font-weight:600; margin-bottom:4px'>Drop videos or folders here</div>"
    "<div style='margin-bottom:14px'>or press Ctrl+O to add files, Ctrl+Shift+O to scan a folder</div>"
    "<div>1 &nbsp; Add videos, subtitles, or folders</div>"
    "<div>2 &nbsp; Match each file with its metadata sources</div>"
    "<div>3 &nbsp; Review its metadata, artwork, and subtitles</div>"
    "<div>4 &nbsp; Apply to write the changes</div>"
    "<div style='margin-top:10px'>Ctrl+M match &nbsp;·&nbsp; Ctrl+Return apply &nbsp;·&nbsp; Ctrl+K all commands</div>"
)


FRENCH_WELCOME_HTML = (
    "<div style='font-size:34px; margin-bottom:4px'>⇣</div>"
    "<div style='font-size:18px; font-weight:600; margin-bottom:4px'>Déposez ici des vidéos ou des dossiers</div>"
    "<div style='margin-bottom:14px'>ou appuyez sur Ctrl+O pour ajouter des fichiers, Ctrl+Maj+O pour parcourir un dossier</div>"
    "<div>1 &nbsp; Ajoutez des vidéos, des sous-titres ou des dossiers</div>"
    "<div>2 &nbsp; Associez chaque fichier à ses sources de métadonnées</div>"
    "<div>3 &nbsp; Vérifiez ses métadonnées, ses images et ses sous-titres</div>"
    "<div>4 &nbsp; Appliquez pour écrire les modifications</div>"
    "<div style='margin-top:10px'>Ctrl+M associer &nbsp;·&nbsp; Ctrl+Entrée appliquer &nbsp;·&nbsp; Ctrl+K toutes les commandes</div>"
)
register(WELCOME_HTML, FRENCH_WELCOME_HTML)

class DropZone(QLabel):
    """The empty list: a dashed outline around how to start, which lights up while files are dragged over it."""

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.active = False

    def set_active(self, active):
        if active != self.active:
            self.active = active
            self.update()

    def paintEvent(self, event):
        from .subtitle_cards import LEVEL_COLORS
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(*LEVEL_COLORS["rename"]) if self.active else self.palette().color(QPalette.ColorRole.PlaceholderText)
        if self.active:
            fill = QColor(color)
            fill.setAlphaF(0.12)
            painter.setBrush(fill)
        pen = QPen(color, 2, Qt.PenStyle.DashLine)
        pen.setDashPattern([5, 4])
        painter.setPen(pen)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(18, 18, -18, -18), 14, 14)
        painter.end()
        super().paintEvent(event)


class ReorderableTable(QTableWidget):
    dropped = Signal(list)
    rowMoveRequested = Signal(int, int)

    def __init__(self, columns, accept_files=False):
        super().__init__(0, columns)
        self.accept_files = accept_files
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)

    def startDrag(self, supported_actions):
        indexes = self.selectedIndexes()
        if not indexes:
            return
        drag = QDrag(self)
        drag.setMimeData(self.model().mimeData(indexes))
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, event):
        if event.source() is self:
            super().dragEnterEvent(event)
        elif self.accept_files and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.source() is self:
            super().dragMoveEvent(event)
        elif self.accept_files and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        if event.source() is not self:
            if self.accept_files and event.mimeData().hasUrls():
                self.dropped.emit([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
                event.acceptProposedAction()
            else:
                event.ignore()
            return
        source = self.currentRow()
        if source < 0:
            event.ignore()
            return
        position = event.position().toPoint()
        target = self.rowAt(position.y())
        if target < 0:
            target = 0 if position.y() < 0 else self.rowCount()
        elif position.y() > self.visualRect(self.model().index(target, 0)).center().y():
            target += 1
        self.rowMoveRequested.emit(source, target)
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()


class DropTable(ReorderableTable):
    removeRequested = Signal()
    # Rows were hidden or shown again, as the filter does; QueueView follows.
    rowsShown = Signal()

    def __init__(self):
        super().__init__(6, accept_files=True)
        header = QueueHeader(Qt.Orientation.Horizontal, self)
        header.setObjectName("queueHeader")
        self.setHorizontalHeader(header)
        self.setObjectName("queue")
        self.setItemDelegate(QueueDelegate(self))
        self.setShowGrid(False)
        self.setHorizontalHeaderLabels(["", tr("Original"), tr("New name"), tr("Subtitles"), tr("Status"), tr("Size")])
        for column in range(self.columnCount()):
            self.horizontalHeaderItem(column).setToolTip(tr("Drag the heading to reorder columns; drag its edge to change the width."))
            # Headings line up with their cells: pills and names start at the left, sizes end at the right.
            self.horizontalHeaderItem(column).setTextAlignment(
                (Qt.AlignmentFlag.AlignRight if column == 5 else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(24)
        header.setResizeContentsPrecision(-1)
        for column, width in enumerate((24, 170, 340, 130, 150, 90)):
            header.resizeSection(column, width)
        # Status comes first, and the original name shows under the new one. The first column held check boxes
        # before files were chosen by selecting them; it stays hidden so saved layouts keep their meaning.
        header.moveSection(header.visualIndex(4), 1)
        # Size sits before Subtitles, which stretches to fill the row.
        header.moveSection(header.visualIndex(5), header.visualIndex(3))
        self.setColumnHidden(0, True)
        self.setColumnHidden(1, True)
        self.verticalHeader().setDefaultSectionSize(54)
        self.verticalHeader().hide()
        self.empty_label = DropZone(tr(WELCOME_HTML), self.viewport())
        self.empty_label.setObjectName("welcome")
        self.empty_label.setTextFormat(Qt.TextFormat.RichText)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.set_empty(True)

    def setRowHidden(self, row, hide):
        if self.isRowHidden(row) != hide:
            super().setRowHidden(row, hide)
            self.rowsShown.emit()

    def set_empty(self, empty):
        self.empty_label.setVisible(empty)
        self.empty_label.setGeometry(self.viewport().rect())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty_label.setGeometry(self.viewport().rect())

    def dragEnterEvent(self, event):
        super().dragEnterEvent(event)
        self.empty_label.set_active(event.isAccepted() and event.source() is not self)

    def dragLeaveEvent(self, event):
        super().dragLeaveEvent(event)
        self.empty_label.set_active(False)

    def dropEvent(self, event):
        self.empty_label.set_active(False)
        super().dropEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Delete:
            self.removeRequested.emit()
        else:
            super().keyPressEvent(event)

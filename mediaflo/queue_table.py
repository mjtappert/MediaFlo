import json

from PySide6.QtCore import QByteArray, QItemSelection, QItemSelectionModel, QModelIndex, QObject, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtGui import QFontMetrics, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QAbstractItemView, QHeaderView, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget

from .i18n import register, tr


class QueueHeader(QObject):
    """Column order and widths for QueueList.qml, without a hidden QHeaderView."""

    sectionMoved = Signal(int, int, int)
    sectionResized = Signal(int, int, int)

    LABELS = ("", tr("Original"), tr("New name"), tr("Subtitles"), tr("Status"), tr("Size"))
    DEFAULT_WIDTHS = (24, 170, 340, 130, 150, 90)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._order = [0, 4, 1, 2, 5, 3]
        self._widths = list(self.DEFAULT_WIDTHS)
        self._hidden = {0, 1}
        self._minimum = 24

    def count(self):
        return len(self.LABELS)

    def logicalIndex(self, visual):
        return self._order[visual] if 0 <= visual < self.count() else -1

    def visualIndex(self, logical):
        return self._order.index(logical) if logical in self._order else -1

    def moveSection(self, old_visual, new_visual):
        if not (0 <= old_visual < self.count() and 0 <= new_visual < self.count()) or old_visual == new_visual:
            return
        logical = self._order.pop(old_visual)
        self._order.insert(new_visual, logical)
        self.sectionMoved.emit(logical, old_visual, new_visual)

    def resizeSection(self, logical, width):
        if not 0 <= logical < self.count():
            return
        width = max(int(width), self._minimum)
        old_width = self._widths[logical]
        if width != old_width:
            self._widths[logical] = width
            self.sectionResized.emit(logical, old_width, width)

    def sectionSize(self, logical):
        return self._widths[logical] if 0 <= logical < self.count() and logical not in self._hidden else 0

    def isSectionHidden(self, logical):
        return logical in self._hidden

    def setSectionHidden(self, logical, hidden):
        if 0 <= logical < self.count():
            if hidden:
                self._hidden.add(logical)
            else:
                self._hidden.discard(logical)

    def setMinimumSectionSize(self, width):
        self._minimum = max(1, int(width))

    def sectionResizeMode(self, _logical):
        return QHeaderView.ResizeMode.Interactive

    def sectionsMovable(self):
        return True

    def fontMetrics(self):
        return QFontMetrics(QApplication.font())

    def horizontalHeaderItem(self, logical):
        if not 0 <= logical < self.count():
            return None
        item = QStandardItem(self.LABELS[logical])
        item.setToolTip(tr("Drag the heading to reorder columns; drag its edge to change the width."))
        item.setTextAlignment((Qt.AlignmentFlag.AlignRight if logical == 5 else Qt.AlignmentFlag.AlignLeft)
                              | Qt.AlignmentFlag.AlignVCenter)
        return item

    def saveState(self):
        return QByteArray(json.dumps({"order": self._order, "widths": self._widths,
                                      "hidden": sorted(self._hidden)}).encode())

    def restoreState(self, state):
        try:
            saved = json.loads(bytes(state))
            order, widths, hidden = saved["order"], saved["widths"], saved["hidden"]
            if sorted(order) != list(range(self.count())) or len(widths) != self.count():
                return False
            self._order = list(order)
            self._widths = [max(int(width), self._minimum) for width in widths]
            self._hidden = set(hidden)
            return True
        except (TypeError, ValueError, KeyError):
            return self._restore_legacy_state(state)

    def _restore_legacy_state(self, state):
        header = QHeaderView(Qt.Orientation.Horizontal)
        header.setMinimumSectionSize(self._minimum)
        model = QStandardItemModel(0, self.count(), header)
        header.setModel(model)
        if not header.restoreState(state):
            header.deleteLater()
            return False
        self._order = [header.logicalIndex(index) for index in range(self.count())]
        self._hidden = {logical for logical in range(self.count()) if header.isSectionHidden(logical)}
        self._widths = []
        for logical in range(self.count()):
            hidden = logical in self._hidden
            if hidden:
                header.setSectionHidden(logical, False)
            self._widths.append(max(header.sectionSize(logical), self._minimum))
            if hidden:
                header.setSectionHidden(logical, True)
        header.deleteLater()
        return True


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


class DropTable(QObject):
    """Queue rows, selection, and column preferences for QueueList.qml."""

    customContextMenuRequested = Signal(QPoint)
    dropped = Signal(list)
    rowMoveRequested = Signal(int, int)
    currentCellChanged = Signal(int, int, int, int)
    itemSelectionChanged = Signal()
    cellClicked = Signal(int, int)
    removeRequested = Signal()
    rowsShown = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._model = QStandardItemModel(0, 6, self)
        self._selection = QItemSelectionModel(self._model, self)
        self._header = QueueHeader(self)
        self._hidden_rows = set()
        self._tooltip = tr("Drop videos, subtitles, thumbnails, or folders here. Drag rows to reorder.")
        for column in range(self.columnCount()):
            item = self._header.horizontalHeaderItem(column)
            self._model.setHorizontalHeaderItem(column, item)
        self._selection.currentChanged.connect(self._current_changed)
        self._selection.selectionChanged.connect(lambda *_: self.itemSelectionChanged.emit())

    def model(self):
        return self._model

    def selectionModel(self):
        return self._selection

    def horizontalHeader(self):
        return self._header

    def horizontalHeaderItem(self, column):
        return self._model.horizontalHeaderItem(column)

    def rowCount(self):
        return self._model.rowCount()

    def columnCount(self):
        return self._model.columnCount()

    def setRowCount(self, count):
        self._model.setRowCount(count)
        self._hidden_rows = {row for row in self._hidden_rows if row < count}

    def setItem(self, row, column, item):
        self._model.setItem(row, column, item)

    def item(self, row, column):
        return self._model.item(row, column)

    def setColumnHidden(self, column, hidden):
        self._header.setSectionHidden(column, hidden)

    def isColumnHidden(self, column):
        return self._header.isSectionHidden(column)

    def setRowHidden(self, row, hidden):
        was_hidden = self.isRowHidden(row)
        if hidden:
            self._hidden_rows.add(row)
        else:
            self._hidden_rows.discard(row)
        if was_hidden != hidden:
            self.rowsShown.emit()

    def isRowHidden(self, row):
        return row in self._hidden_rows

    def setCurrentCell(self, row, column):
        index = self._model.index(row, column) if 0 <= row < self.rowCount() and 0 <= column < self.columnCount() else QModelIndex()
        self._selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)

    def currentRow(self):
        return self._selection.currentIndex().row()

    def selectRow(self, row):
        if not 0 <= row < self.rowCount():
            return
        selection = QItemSelection(self._model.index(row, 0), self._model.index(row, self.columnCount() - 1))
        flags = QItemSelectionModel.SelectionFlag
        self._selection.select(selection, flags.ClearAndSelect | flags.Rows)
        self._selection.setCurrentIndex(self._model.index(row, 2), flags.NoUpdate)

    def selectAll(self):
        if self.rowCount():
            selection = QItemSelection(self._model.index(0, 0), self._model.index(self.rowCount() - 1, self.columnCount() - 1))
            self._selection.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)

    def clearSelection(self):
        self._selection.clearSelection()

    def selectedIndexes(self):
        return self._selection.selectedIndexes()

    def toolTip(self):
        return self._tooltip

    def setToolTip(self, tooltip):
        self._tooltip = tooltip

    @staticmethod
    def font():
        return QApplication.font()

    def _current_changed(self, current, previous):
        self.currentCellChanged.emit(current.row(), current.column(), previous.row(), previous.column())

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDrag, QPalette
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QLabel, QTableWidget


class QueueHeader(QHeaderView):
    def paintSection(self, painter, rect, logical_index):
        super().paintSection(painter, rect, logical_index)
        if not rect.isValid():
            return
        painter.save()
        painter.setClipRect(rect)
        color = self.palette().color(QPalette.ColorRole.WindowText)
        color.setAlpha(145)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        middle = rect.center().y()
        for offset_x in (8, 12):
            for offset_y in (-4, 0, 4):
                painter.drawEllipse(rect.left() + offset_x, middle + offset_y, 2, 2)
        painter.setPen(color)
        for offset in (5, 8):
            painter.drawLine(rect.right() - offset, middle - 5, rect.right() - offset, middle + 5)
        painter.restore()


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
    checkToggleRequested = Signal()
    removeRequested = Signal()

    def __init__(self):
        super().__init__(5, accept_files=True)
        header = QueueHeader(Qt.Orientation.Horizontal, self)
        header.setObjectName("queueHeader")
        self.setHorizontalHeader(header)
        self.setHorizontalHeaderLabels(["Apply", "Original", "Proposed", "Subtitles", "Status"])
        for column in range(self.columnCount()):
            self.horizontalHeaderItem(column).setToolTip("Drag the heading to reorder columns; drag its edge to change the width.")
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(90)
        header.setResizeContentsPrecision(-1)
        apply_width = max(115, header.fontMetrics().horizontalAdvance("Apply") + 70)
        for column, width in enumerate((apply_width, 300, 300, 110, 150)):
            header.resizeSection(column, width)
        self.verticalHeader().hide()
        self.empty_label = QLabel("Drop videos, matching subtitles, or folders here.\nOr use Add files or Scan folder to start.", self.viewport())
        self.empty_label.setObjectName("hint")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.set_empty(True)

    def set_empty(self, empty):
        self.empty_label.setVisible(empty)
        self.empty_label.setGeometry(self.viewport().rect())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty_label.setGeometry(self.viewport().rect())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.checkToggleRequested.emit()
        elif event.key() == Qt.Key.Key_Delete:
            self.removeRequested.emit()
        else:
            super().keyPressEvent(event)

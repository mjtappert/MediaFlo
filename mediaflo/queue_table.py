from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QLabel, QTableWidget

from .i18n import register, tr


class QueueHeader(QHeaderView):
    """Plain header; drag a heading to reorder columns and drag its edge to resize."""


WELCOME_HTML = (
    "<div style='font-size:16px; font-weight:600; margin-bottom:8px'>Start a review</div>"
    "<div>1 &nbsp; Add files, or drop videos, subtitles, or folders here</div>"
    "<div>2 &nbsp; Match each file with its metadata sources</div>"
    "<div>3 &nbsp; Review its metadata, artwork, and subtitles</div>"
    "<div>4 &nbsp; Apply to write the changes</div>"
    "<div style='margin-top:10px'>Ctrl+O add files &nbsp;·&nbsp; Ctrl+M match &nbsp;·&nbsp; Ctrl+Return apply</div>"
)


FRENCH_WELCOME_HTML = (
    "<div style='font-size:16px; font-weight:600; margin-bottom:8px'>Commencer une révision</div>"
    "<div>1 &nbsp; Ajoutez des fichiers, ou déposez ici des vidéos, des sous-titres ou des dossiers</div>"
    "<div>2 &nbsp; Associez chaque fichier à ses sources de métadonnées</div>"
    "<div>3 &nbsp; Vérifiez ses métadonnées, ses images et ses sous-titres</div>"
    "<div>4 &nbsp; Appliquez pour écrire les modifications</div>"
    "<div style='margin-top:10px'>Ctrl+O ajouter des fichiers &nbsp;·&nbsp; Ctrl+M associer &nbsp;·&nbsp; Ctrl+Entrée appliquer</div>"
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


class DropTable(ReorderableTable):
    checkToggleRequested = Signal()
    removeRequested = Signal()

    def __init__(self):
        super().__init__(5, accept_files=True)
        header = QueueHeader(Qt.Orientation.Horizontal, self)
        header.setObjectName("queueHeader")
        self.setHorizontalHeader(header)
        self.setHorizontalHeaderLabels([tr("Apply"), tr("Original"), tr("Proposed"), tr("Subtitles"), tr("Status")])
        for column in range(self.columnCount()):
            self.horizontalHeaderItem(column).setToolTip(tr("Drag the heading to reorder columns; drag its edge to change the width."))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(90)
        header.setResizeContentsPrecision(-1)
        apply_width = max(76, header.fontMetrics().horizontalAdvance("Apply") + 40)
        for column, width in enumerate((apply_width, 170, 170, 96, 110)):
            header.resizeSection(column, width)
        self.verticalHeader().hide()
        self.empty_label = QLabel(tr(WELCOME_HTML), self.viewport())
        self.empty_label.setObjectName("welcome")
        self.empty_label.setTextFormat(Qt.TextFormat.RichText)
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

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QIcon, QPalette
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QLabel, QStyle, QStyledItemDelegate, QStyleOptionButton, QStyleOptionViewItem, QTableWidget

from .i18n import register, tr


class QueueHeader(QHeaderView):
    """Plain header; drag a heading to reorder columns and drag its edge to resize. The first column's heading is a
    check box for every file, showing whether all, none, or some are checked."""

    checkClicked = Signal()

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.check_state = Qt.CheckState.Unchecked

    def set_check_state(self, state):
        if state != self.check_state:
            self.check_state = state
            self.viewport().update()

    def paintSection(self, painter, rect, logical):
        painter.save()
        super().paintSection(painter, rect, logical)
        painter.restore()
        if logical != 0:
            return
        option = QStyleOptionButton()
        size = self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, option, self)
        option.rect = QRect(rect.center().x() - size // 2, rect.center().y() - size // 2, size, size)
        option.state = QStyle.StateFlag.State_Enabled | {Qt.CheckState.Checked: QStyle.StateFlag.State_On,
                                                          Qt.CheckState.PartiallyChecked: QStyle.StateFlag.State_NoChange}.get(self.check_state, QStyle.StateFlag.State_Off)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorCheckBox, option, painter, self)

    def mousePressEvent(self, event):
        if self.logicalIndexAt(event.position().toPoint()) == 0 and event.button() == Qt.MouseButton.LeftButton:
            self.checkClicked.emit()
            return
        super().mousePressEvent(event)


# A cell's pill, as (level, text), and the muted second line under its text.
PILL_ROLE = Qt.ItemDataRole.UserRole + 1
DETAIL_ROLE = Qt.ItemDataRole.UserRole + 2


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
        if index.column() == 0 and index.data(Qt.ItemDataRole.CheckStateRole) is not None:
            self.paint_check(painter, option, index)
            return
        if pill is None and detail is None:
            super().paint(painter, option, index)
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
                brush = index.data(Qt.ItemDataRole.ForegroundRole)
                painter.setPen(brush.color() if brush else foreground)
            painter.drawText(rect.left(), top, rect.width(), height, Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(line_text, Qt.TextElideMode.ElideRight if number else Qt.TextElideMode.ElideMiddle, rect.width()))
            top += height + 2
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

    @staticmethod
    def check_rect(option):
        """The check box, centred in its cell under the Apply heading."""
        widget = option.widget
        size = widget.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, option, widget) if widget else 16
        return QRect(option.rect.center().x() - size // 2, option.rect.center().y() - size // 2, size, size)

    def paint_check(self, painter, option, index):
        view = QStyleOptionViewItem(option)
        self.initStyleOption(view, index)
        checked = view.checkState == Qt.CheckState.Checked
        view.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        view.text = ""
        widget = option.widget
        style = widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, view, painter, widget)
        box = QStyleOptionViewItem(option)
        box.rect = self.check_rect(option)
        box.state = (option.state & ~QStyle.StateFlag.State_HasFocus) | (QStyle.StateFlag.State_On if checked else QStyle.StateFlag.State_Off)
        style.drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck, box, painter, widget)

    def editorEvent(self, event, model, option, index):
        """Clicking the centred check box toggles it; clicking elsewhere in the cell just selects the row."""
        if index.column() != 0 or not index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return super().editorEvent(event, model, option, index)
        if event.type() not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            return False
        if event.button() != Qt.MouseButton.LeftButton or not self.check_rect(option).contains(event.position().toPoint()):
            return False
        if event.type() == QEvent.Type.MouseButtonRelease:
            # The model may hand back the state as a plain number.
            checked = Qt.CheckState(index.data(Qt.ItemDataRole.CheckStateRole)) == Qt.CheckState.Checked
            model.setData(index, Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
        return True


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
        self.setObjectName("queue")
        self.setItemDelegate(QueueDelegate(self))
        self.setShowGrid(False)
        self.setHorizontalHeaderLabels(["", tr("Original"), tr("New name"), tr("Subtitles"), tr("Status")])
        for column in range(self.columnCount()):
            self.horizontalHeaderItem(column).setToolTip(tr("Drag the heading to reorder columns; drag its edge to change the width."))
        self.horizontalHeaderItem(0).setToolTip(tr("Click to check every file, then none, then the files you had checked. Checked files are written when you press Apply."))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(24)
        header.setResizeContentsPrecision(-1)
        # The check box column needs no heading: it is only as wide as the box.
        for column, width in enumerate((self.check_width(), 170, 340, 130, 150)):
            header.resizeSection(column, width)
        # Status comes first after the check box, and the original name shows under the new one.
        header.moveSection(header.visualIndex(4), 1)
        self.setColumnHidden(1, True)
        self.verticalHeader().setDefaultSectionSize(54)
        self.verticalHeader().hide()
        self.empty_label = QLabel(tr(WELCOME_HTML), self.viewport())
        self.empty_label.setObjectName("welcome")
        self.empty_label.setTextFormat(Qt.TextFormat.RichText)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.set_empty(True)

    def check_width(self):
        """Just wide enough for the check box, so the names get the room."""
        return self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth) + 12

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

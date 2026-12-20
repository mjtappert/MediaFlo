"""The file list drawn with Qt Quick. The window keeps its DropTable as the list's data, selection, and column layout,
which the rest of the app and its tests use as before; the table itself is not shown. QueueRows presents its rows to
QML, and QueueView shows them and sends clicks, keys, drops, and column changes back to the table."""

from PySide6.QtCore import (QAbstractListModel, QByteArray, QItemSelection, QItemSelectionModel, QModelIndex, QObject, QPoint,
                            Property, Qt, QTimer, Signal, Slot)
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QToolTip

from .i18n import tr
from .queue_table import BADGE_ROLE, DETAIL_ROLE, PILL_ROLE, WELCOME_HTML
from .quick import QuickPanel

ROLES = ("status", "statusLevel", "statusTip", "name", "detail", "nameMuted", "nameBold", "nameTip", "bolt", "images",
         "imagesLevel", "subtitles", "subtitlesLevel", "subtitlesTip", "concern", "concernTint", "size", "sizeTip", "tint",
         "shown", "selected", "current")
KEYS = {"status": 4, "name": 2, "subtitles": 3, "size": 5}


def tint_color(brush):
    """The colour a cell's background brush is painted in, or transparent when it has none."""
    if isinstance(brush, QBrush) and brush.style() != Qt.BrushStyle.NoBrush:
        return brush.color()
    return QColor(0, 0, 0, 0)


class QueueRows(QAbstractListModel):
    """The table's rows, one QML row each, with the cells of the columns QML draws."""

    def __init__(self, table, parent=None):
        super().__init__(parent)
        self.table = table
        self.rows = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self.reload)
        model = table.model()
        for signal in (model.dataChanged, model.rowsInserted, model.rowsRemoved, model.modelReset, model.layoutChanged,
                       model.rowsMoved):
            signal.connect(self.schedule)
        # The filter hides rows one by one, so they are gathered into one update.
        table.rowsShown.connect(self.schedule)
        table.selectionModel().selectionChanged.connect(self.reload_selection)
        table.currentCellChanged.connect(self.reload_selection)

    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + number: QByteArray(key.encode()) for number, key in enumerate(ROLES)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        number = role - Qt.ItemDataRole.UserRole
        if not index.isValid() or not 0 <= index.row() < len(self.rows) or not 0 <= number < len(ROLES):
            return None
        return self.rows[index.row()][ROLES[number]]

    def schedule(self, *_args):
        self.timer.start()

    def flush(self):
        """Bring the rows up to date now, rather than when control next returns to the event loop."""
        if self.timer.isActive():
            self.timer.stop()
            self.reload()

    def row(self, number):
        table = self.table
        selected = {index.row() for index in table.selectionModel().selectedRows()}
        status, name, subtitles, size = (table.item(number, column) for column in (4, 2, 3, 5))
        status_pill = status.data(PILL_ROLE) if status is not None else None
        subtitle_pill = subtitles.data(PILL_ROLE) if subtitles is not None else None
        image_pill = name.data(PILL_ROLE) if name is not None else None
        foreground = name.data(Qt.ItemDataRole.ForegroundRole) if name is not None else None
        concern = subtitles.data(Qt.ItemDataRole.UserRole) if subtitles is not None else None
        return {
            "status": status_pill[1] if status_pill else (status.text() if status is not None else ""),
            "statusLevel": status_pill[0] if status_pill else "muted",
            "statusTip": status.toolTip() if status is not None else "",
            "name": name.text() if name is not None else "",
            "detail": str(name.data(DETAIL_ROLE) or "") if name is not None else "",
            "nameMuted": isinstance(foreground, QBrush),
            "nameBold": bool(name is not None and name.font().bold()),
            "nameTip": name.toolTip() if name is not None else "",
            "bolt": (name.data(BADGE_ROLE) or "") if name is not None else "",
            "images": image_pill[1] if image_pill else "",
            "imagesLevel": image_pill[0] if image_pill else "muted",
            "subtitles": subtitle_pill[1] if subtitle_pill else (subtitles.text() if subtitles is not None else ""),
            "subtitlesLevel": subtitle_pill[0] if subtitle_pill else "muted",
            "subtitlesTip": subtitles.toolTip() if subtitles is not None else "",
            "concern": bool(concern),
            "concernTint": tint_color(subtitles.background()) if subtitles is not None else QColor(0, 0, 0, 0),
            "size": size.text() if size is not None else "",
            "sizeTip": size.toolTip() if size is not None else "",
            "tint": tint_color(name.background()) if name is not None else QColor(0, 0, 0, 0),
            "shown": not table.isRowHidden(number),
            "selected": number in selected,
            "current": number == table.currentRow(),
        }

    def reload(self):
        self.timer.stop()
        rows = [self.row(number) for number in range(self.table.rowCount())]
        if len(rows) == len(self.rows):
            changed = [number for number, row in enumerate(rows) if row != self.rows[number]]
            self.rows = rows
            if changed:
                self.dataChanged.emit(self.index(min(changed)), self.index(max(changed)))
            return
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def refresh_role(self, key, values):
        changed = [number for number, value in enumerate(values) if number < len(self.rows) and self.rows[number][key] != value]
        for number in changed:
            self.rows[number][key] = values[number]
        if changed:
            self.dataChanged.emit(self.index(min(changed)), self.index(max(changed)), [Qt.ItemDataRole.UserRole + ROLES.index(key)])

    def reload_selection(self, *_args):
        if self.timer.isActive() or len(self.rows) != self.table.rowCount():
            self.reload()
            return
        selected = {index.row() for index in self.table.selectionModel().selectedRows()}
        self.refresh_role("selected", [number in selected for number in range(len(self.rows))])
        self.refresh_role("current", [number == self.table.currentRow() for number in range(len(self.rows))])


class QueueBridge(QObject):
    """What the QML list calls: clicks, keys, drops, menus, and column changes, carried out on the table."""

    columnsChanged = Signal()
    currentRowChanged = Signal(int)

    def __init__(self, table, panel_getter, parent=None):
        super().__init__(parent)
        self.table = table
        self.panel = panel_getter
        self.anchor = -1
        header = table.horizontalHeader()
        header.sectionMoved.connect(lambda *_args: self.columnsChanged.emit())
        header.sectionResized.connect(lambda *_args: self.columnsChanged.emit())
        table.currentCellChanged.connect(lambda row, *_args: self.currentRowChanged.emit(row))

    def get_columns(self):
        header = self.table.horizontalHeader()
        columns = []
        for visual in range(header.count()):
            logical = header.logicalIndex(visual)
            key = next((name for name, column in KEYS.items() if column == logical), None)
            if key is None or header.isSectionHidden(logical):
                continue
            columns.append({"key": key, "title": self.table.horizontalHeaderItem(logical).text(),
                            "width": header.sectionSize(logical), "logical": logical})
        return columns

    columns = Property("QVariantList", get_columns, notify=columnsChanged)

    @Property(str, constant=True)
    def welcome(self):
        return tr(WELCOME_HTML)

    @Property(str, constant=True)
    def welcomeShort(self):
        """The welcome without its numbered steps and shortcuts, for a list too short for them."""
        return tr(WELCOME_HTML).split("<div>")[0]

    @Property(str, constant=True)
    def headerTip(self):
        return tr("Drag the heading to reorder columns; drag its edge to change the width.")

    def model_index(self, row, column=2):
        return self.table.model().index(row, column)

    def row_selection(self, first, last):
        model = self.table.model()
        selection = QItemSelection()
        for row in range(min(first, last), max(first, last) + 1):
            if not self.table.isRowHidden(row):
                selection.select(model.index(row, 0), model.index(row, model.columnCount() - 1))
        return selection

    @Slot(int, int)
    def click(self, row, modifiers):
        """Select as a click in a list does: on its own, Ctrl to add or take away, Shift for a range."""
        if not 0 <= row < self.table.rowCount():
            return
        flags = QItemSelectionModel.SelectionFlag
        selection = self.table.selectionModel()
        if modifiers & Qt.KeyboardModifier.ShiftModifier.value and self.anchor >= 0:
            selection.select(self.row_selection(self.anchor, row), flags.ClearAndSelect | flags.Rows)
            selection.setCurrentIndex(self.model_index(row), flags.NoUpdate)
        elif modifiers & Qt.KeyboardModifier.ControlModifier.value:
            selection.setCurrentIndex(self.model_index(row), flags.Toggle | flags.Rows)
            self.anchor = row
        else:
            self.table.selectRow(row)
            self.anchor = row
        self.table.cellClicked.emit(row, 2)

    @Slot(int, int)
    def cellClicked(self, row, column):
        if 0 <= row < self.table.rowCount():
            self.table.cellClicked.emit(row, column)

    @Slot(int, int, int)
    def contextMenu(self, row, x, y):
        """Right-clicking a file that is not selected selects it alone, then the window shows its menu."""
        if 0 <= row < self.table.rowCount() and not self.table.selectionModel().isRowSelected(row, QModelIndex()):
            self.table.selectRow(row)
            self.anchor = row
        position = self.panel().mapToGlobal(QPoint(x, y))
        self.table.customContextMenuRequested.emit(self.table.viewport().mapFromGlobal(position))

    @Slot(int, int, int, int, str)
    def tip(self, row, column, x, y, text):
        if text:
            QToolTip.showText(self.panel().mapToGlobal(QPoint(x, y)), text, self.panel())
        else:
            QToolTip.hideText()

    def shown_rows(self):
        return [row for row in range(self.table.rowCount()) if not self.table.isRowHidden(row)]

    @Slot(int, int, int, result=bool)
    def key(self, key, modifiers, page):
        """Move through the list with the arrow keys, Home, End, and Page Up or Down; Shift extends the selection,
        Ctrl+A selects every file shown, and Delete removes the selected files from the list."""
        if key == Qt.Key.Key_Delete.value:
            self.table.removeRequested.emit()
            return True
        if key == Qt.Key.Key_A.value and modifiers & Qt.KeyboardModifier.ControlModifier.value:
            shown = self.shown_rows()
            if shown:
                self.table.selectionModel().select(self.row_selection(shown[0], shown[-1]),
                                                   QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
            return True
        shown = self.shown_rows()
        if not shown:
            return False
        current = self.table.currentRow()
        position = shown.index(current) if current in shown else -1
        steps = {Qt.Key.Key_Up.value: -1, Qt.Key.Key_Down.value: 1, Qt.Key.Key_PageUp.value: -max(page, 1),
                 Qt.Key.Key_PageDown.value: max(page, 1), Qt.Key.Key_Home.value: -len(shown), Qt.Key.Key_End.value: len(shown)}
        if key not in steps:
            return False
        target = shown[max(0, min(len(shown) - 1, position + steps[key]))] if position >= 0 else shown[0]
        if modifiers & Qt.KeyboardModifier.ShiftModifier.value:
            if self.anchor < 0:
                self.anchor = current if current >= 0 else target
            flags = QItemSelectionModel.SelectionFlag
            self.table.selectionModel().select(self.row_selection(self.anchor, target), flags.ClearAndSelect | flags.Rows)
            self.table.selectionModel().setCurrentIndex(self.model_index(target), flags.NoUpdate)
        else:
            self.table.selectRow(target)
            self.anchor = target
        return True

    @Slot(int, int)
    def moveRow(self, source, target):
        if 0 <= source < self.table.rowCount() and source != target:
            self.table.setCurrentCell(source, 2)
            self.table.rowMoveRequested.emit(source, target)

    @Slot("QVariantList")
    def dropUrls(self, urls):
        paths = [url.toLocalFile() for url in urls if hasattr(url, "isLocalFile") and url.isLocalFile()]
        if paths:
            self.table.dropped.emit(paths)

    @Slot(int, int)
    def resizeColumn(self, logical, width):
        self.table.horizontalHeader().resizeSection(logical, max(width, 48))

    @Slot(int, int)
    def moveColumn(self, logical, position):
        """Put the column at `position` among the columns shown."""
        header = self.table.horizontalHeader()
        shown = [header.logicalIndex(visual) for visual in range(header.count()) if not header.isSectionHidden(header.logicalIndex(visual))]
        position = max(0, min(len(shown) - 1, position))
        if shown[position] != logical:
            header.moveSection(header.visualIndex(logical), header.visualIndex(shown[position]))


class QueueView(QuickPanel):
    """The file list as drawn: QueueList.qml over the window's DropTable."""

    def __init__(self, table, parent=None):
        self.rows = QueueRows(table)
        self.bridge = QueueBridge(table, lambda: self)
        super().__init__("QueueList", "queue", {"files": self.rows, "queue": self.bridge}, parent)
        self.rows.setParent(self)
        self.bridge.setParent(self)
        self.setObjectName("queueView")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("Files"))
        self.setToolTip(table.toolTip())
        self.rows.reload()
        self.bridge.currentRowChanged.connect(lambda row: self.root.showRow(row) if row >= 0 else None)

    def prepare(self):
        from .queue_table import bolt_pixmap
        from .subtitle_cards import LEVEL_COLORS
        ratio = max(self.devicePixelRatioF(), 2.0)
        self.rootContext().setContextProperty("bolts", {level: self.images.put(f"bolt-{level}", bolt_pixmap(level, 22, ratio).toImage())
                                                        for level in LEVEL_COLORS})

    def event(self, event):
        # The list draws its own tooltips, cell by cell.
        if event.type() == event.Type.ToolTip:
            return True
        return super().event(event)

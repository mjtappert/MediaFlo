"""The file list drawn with Qt Quick. The window keeps its DropTable as the list's data, selection, and column layout,
which the rest of the app and its tests use as before; the table itself is not shown. QueueRows presents its rows to
QML, and QueueView shows them and sends clicks, keys, drops, and column changes back to the table."""

from PySide6.QtCore import (QAbstractListModel, QByteArray, QItemSelection, QItemSelectionModel, QModelIndex, QObject,
                            Property, Qt, QTimer, Signal, Slot)
from PySide6.QtGui import QBrush, QColor

from .i18n import tr
from .queue_table import BADGE_ROLE, DETAIL_ROLE, MATCH_FLAG_ROLE, PILL_ROLE, PLUGIN_BADGE_ROLE, bolt_pixmap
from .shell import ScenePart

ROLES = ("status", "statusLevel", "statusTip", "name", "detail", "nameBold", "nameTip", "fastStartLevel", "pluginBadge", "pluginBadgeColor", "artworkCount", "matchFlag", "matchFlagLevel", "matchFlagTip",
         "subtitles", "subtitlesLevel", "subtitlesTip", "hasSubtitleInfo", "concern", "size", "sizeTip", "tint",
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
        artwork_pill = name.data(PILL_ROLE) if name is not None else None
        subtitle_pill = subtitles.data(PILL_ROLE) if subtitles is not None else None
        concern = subtitles.data(Qt.ItemDataRole.UserRole) if subtitles is not None else None
        plugin_badge = (name.data(PLUGIN_BADGE_ROLE) if name is not None else None) or ("", "", "")
        flag = (name.data(MATCH_FLAG_ROLE) if name is not None else None) or ("", "muted", "")
        return {
            "status": status_pill[1] if status_pill else (status.text() if status is not None else ""),
            "statusLevel": status_pill[0] if status_pill else "muted",
            "statusTip": status.toolTip() if status is not None else "",
            "name": name.text() if name is not None else "",
            "detail": str(name.data(DETAIL_ROLE) or "") if name is not None else "",
            "nameBold": bool(name is not None and name.font().bold()),
            "nameTip": "\n".join(filter(None, (name.text(), name.toolTip(), "\n" + tr("Double-click to change the name."))))
                       if name is not None else "",
            "fastStartLevel": str(name.data(BADGE_ROLE) or "") if name is not None else "",
            "pluginBadge": plugin_badge[0],
            "pluginBadgeColor": plugin_badge[1],
            "artworkCount": artwork_pill[1] if artwork_pill else "",
            "matchFlag": flag[0],
            "matchFlagLevel": flag[1],
            "matchFlagTip": flag[2],
            "subtitles": subtitle_pill[1] if subtitle_pill else (subtitles.text() if subtitles is not None else ""),
            "subtitlesLevel": subtitle_pill[0] if subtitle_pill else "muted",
            "subtitlesTip": subtitles.toolTip() if subtitles is not None else "",
            "hasSubtitleInfo": bool(subtitles is not None and subtitles.text()),
            "concern": bool(concern),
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
    addFilesRequested = Signal()
    scanFolderRequested = Signal()
    pluginsRequested = Signal()
    pluginHintChanged = Signal()
    # A name was changed in the list: (row, the new name).
    renameRequested = Signal(int, str)

    def __init__(self, table, panel_getter, parent=None):
        super().__init__(parent)
        self.table = table
        self.panel = panel_getter
        self.anchor = -1
        self._plugin_hint = False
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
    def welcomeTitle(self):
        return tr("Drop videos or folders here")

    @Property(str, constant=True)
    def welcomeHint(self):
        return tr("Videos, subtitles, and thumbnails, or whole folders of them.")

    @Property(str, constant=True)
    def welcomeDropTitle(self):
        return tr("Drop to add to the list")

    @Property(str, constant=True)
    def addFilesText(self):
        return tr("Add files…")

    @Property(str, constant=True)
    def addFilesTip(self):
        return tr("Add videos and subtitles (Ctrl+O)")

    @Property(str, constant=True)
    def scanFolderText(self):
        return tr("Scan folder…")

    @Property(str, constant=True)
    def scanFolderTip(self):
        return tr("Scan a folder (Ctrl+Shift+O)")

    @Slot()
    def addFiles(self):
        self.addFilesRequested.emit()

    @Slot()
    def scanFolder(self):
        self.scanFolderRequested.emit()

    def set_plugin_hint(self, shown):
        """Offer plugins under the empty list while none are installed."""
        if shown != self._plugin_hint:
            self._plugin_hint = shown
            self.pluginHintChanged.emit()

    @Property(str, notify=pluginHintChanged)
    def pluginHint(self):
        return tr("Do more with plugins →") if self._plugin_hint else ""

    @Slot()
    def openPlugins(self):
        self.pluginsRequested.emit()

    @Property(str, constant=True)
    def headerTip(self):
        return tr("Drag the heading to reorder columns; drag its edge to change the width.")

    @Property(str, constant=True)
    def filesTitle(self):
        return tr("Files")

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

    @Slot(int, str)
    def rename(self, row, name):
        """A name double-clicked in the list was changed: an unmatched file is renamed, a matched one gets the new
        name when it is applied."""
        if 0 <= row < self.table.rowCount():
            self.renameRequested.emit(row, name)

    @Property(str, constant=True)
    def renameName(self):
        return tr("New name")

    @Slot(int, int, int)
    def contextMenu(self, row, x, y):
        """Right-clicking a file that is not selected selects it alone, then the window shows its menu."""
        if 0 <= row < self.table.rowCount() and not self.table.selectionModel().isRowSelected(row, QModelIndex()):
            self.table.selectRow(row)
            self.anchor = row
        self.table.customContextMenuRequested.emit(self.panel().scene_to_global(x, y))

    @Slot(int, int, int, int, str)
    def tip(self, row, column, x, y, text):
        self.panel().shell.bridge.show_tip(text, x, y)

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
    def resizeColumnBy(self, logical, delta):
        header = self.table.horizontalHeader()
        header.resizeSection(logical, max(header.sectionSize(logical) + delta, 48))

    @Slot(int, int)
    def moveColumn(self, logical, position):
        """Put the column at `position` among the columns shown."""
        header = self.table.horizontalHeader()
        shown = [header.logicalIndex(visual) for visual in range(header.count()) if not header.isSectionHidden(header.logicalIndex(visual))]
        position = max(0, min(len(shown) - 1, position))
        if shown[position] != logical:
            header.moveSection(header.visualIndex(logical), header.visualIndex(shown[position]))


class QueueView(ScenePart):
    """The file list as drawn: QueueList.qml in Main.qml, over the window's DropTable."""

    def __init__(self, shell, table):
        self.rows = QueueRows(table)
        self.bridge = QueueBridge(table, lambda: self)
        super().__init__(shell, "queueList", "queue", {"files": self.rows, "queue": self.bridge})
        self.rows.setParent(self)
        self.bridge.setParent(self)
        self.rows.reload()
        self.bridge.currentRowChanged.connect(self.show_row)

    def show_row(self, row):
        if row >= 0 and self.root is not None:
            self.root.showRow(row)

    def prepare(self):
        self.prepared_ratio = self.devicePixelRatioF()
        self.shell.engine.rootContext().setContextProperty("fastStartIcons", {
            level: self.images.put(level, bolt_pixmap(level, ratio=self.prepared_ratio).toImage())
            for level in ("ready", "rename", "orange")
        })

    def attach(self):
        super().attach()
        # The bolts are drawn for the screen the window is on.
        self.shell.window.screenChanged.connect(lambda *_args: self.prepare())
        if abs(self.devicePixelRatioF() - self.prepared_ratio) > 1e-3:
            self.prepare()

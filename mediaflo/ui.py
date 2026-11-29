import os
import re
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, QRunnable, QSettings, QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QDrag, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGroupBox,
    QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from . import __version__
from .batch_rename import pattern_names, rename_entry, rename_plan
from .core import (FIELDS, TMDB, SubtitleOptions, apply_item, artwork_sidecar_path, collect, guess, proposed_filename,
                   rank_artwork_options, read_existing, subtitle_entries, subtitle_language)
from .properties import media_property_sections, probe_media
from .theme import ThemeController


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class Worker(QRunnable):
    def __init__(self, function, secret=""):
        super().__init__()
        self.function = function
        self.secret = secret
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.finished.emit(self.function())
        except Exception as error:
            message = str(error)
            if self.secret:
                message = message.replace(self.secret, "[redacted]")
            self.signals.failed.emit(message)


class MediaPropertiesDialog(QDialog):
    def __init__(self, path, data, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Media properties")
        self.resize(620, 620)
        layout = QVBoxLayout(self)
        heading = QLabel("Media properties")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        filename = QLabel(str(path))
        filename.setTextFormat(Qt.TextFormat.PlainText)
        filename.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        filename.setWordWrap(True)
        filename.setObjectName("hint")
        layout.addWidget(filename)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        sections = QVBoxLayout(content)
        sections.setContentsMargins(0, 0, 0, 0)
        for title, fields in media_property_sections(data):
            group = QGroupBox(title)
            form = QFormLayout(group)
            for name, value in fields:
                label = QLabel(str(value))
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                label.setWordWrap(True)
                form.addRow(name, label)
            sections.addWidget(group)
        sections.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ArtworkPicker(QDialog):
    def __init__(self, options, key, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose TMDB artwork")
        self.resize(700, 460)
        self.key = key
        self.options = rank_artwork_options(options)
        self.selection = None
        self.worker = None
        layout = QHBoxLayout(self)
        left = QVBoxLayout()
        heading = QLabel("Available images")
        heading.setObjectName("sectionTitle")
        left.addWidget(heading)
        hint = QLabel("Largest resolution first · Select an image to preview")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left.addWidget(hint)
        self.list = QListWidget()
        self.list.setObjectName("artworkOptions")
        for index, option in enumerate(self.options, 1):
            language_code = option.get("iso_639_1")
            language = {"en": "English", "fr": "French"}.get(language_code, language_code or "No language")
            entry = QListWidgetItem(f"Image {index}  ·  {option.get('width', '?')} × {option.get('height', '?')}  ·  {language}")
            entry.setToolTip(option["file_path"])
            self.list.addItem(entry)
        left.addWidget(self.list)
        layout.addLayout(left, 1)
        right = QVBoxLayout()
        self.preview = QLabel("Select artwork")
        self.preview.setObjectName("artworkPreview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(270, 280)
        right.addWidget(self.preview, 1)
        self.info = QLabel("Downloading the original-resolution image.")
        self.info.setWordWrap(True)
        right.addWidget(self.info)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Use this image")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        right.addWidget(self.buttons)
        layout.addLayout(right)
        self.list.currentRowChanged.connect(self.preview_row)
        if self.options:
            self.list.setCurrentRow(0)

    def preview_row(self, row):
        if not 0 <= row < len(self.options):
            return
        self.selection = None
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.list.setEnabled(False)
        self.preview.setText("Downloading preview…")
        path = self.options[row]["file_path"]
        self.worker = Worker(lambda: TMDB(self.key).artwork(path), self.key)
        self.worker.signals.finished.connect(self.preview_finished)
        self.worker.signals.failed.connect(self.preview_failed)
        QThreadPool.globalInstance().start(self.worker)

    @Slot(object)
    def preview_finished(self, result):
        self.worker = None
        self.list.setEnabled(True)
        data, image_type = result
        pixmap = QPixmap()
        if not data or not pixmap.loadFromData(data):
            self.preview.setText("Could not decode image")
            return
        self.selection = (data, image_type)
        self.preview.setPixmap(pixmap.scaled(260, 270, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.info.setText(f"Image to embed: {pixmap.width()} × {pixmap.height()} pixels")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)

    @Slot(str)
    def preview_failed(self, error):
        self.worker = None
        self.list.setEnabled(True)
        self.preview.setText("Preview unavailable")
        self.info.setText(error)

    def reject(self):
        if self.worker is None:
            super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
        else:
            super().closeEvent(event)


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
    def __init__(self):
        super().__init__(5, accept_files=True)
        header = QueueHeader(Qt.Orientation.Horizontal, self)
        header.setObjectName("queueHeader")
        self.setHorizontalHeader(header)
        self.setHorizontalHeaderLabels(["Apply", "Original", "Proposed", "Subtitles", "Status"])
        for column in range(self.columnCount()):
            self.horizontalHeaderItem(column).setToolTip("Drag the heading to reorder columns; drag its edge to change the width.")
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setMinimumSectionSize(90)
        header.setResizeContentsPrecision(-1)
        apply_width = max(115, header.fontMetrics().horizontalAdvance("Apply") + 70)
        for column, width in enumerate((apply_width, 300, 300, 110, 150)):
            header.resizeSection(column, width)
        self.verticalHeader().hide()

def release_notes():
    try:
        changelog = Path(__file__).with_name("CHANGELOG.md").read_text(encoding="utf-8")
        _, marker, notes = changelog.partition(f"## {__version__}\n")
        return notes.split("\n## ", 1)[0].strip() if marker else "Release notes unavailable."
    except OSError:
        return "Release notes unavailable."


def natural_filename_key(name):
    return tuple((1, int(part)) if part.isdecimal() else (0, part.casefold()) for part in re.split(r"(\d+)", name))


class FileOrderControls(QWidget):
    sortRequested = Signal(str)
    moveRequested = Signal(int)

    def __init__(self, new_label="New name"):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Sort:"))
        self.sort_order = QComboBox()
        for label, value in (("Original name: A–Z", "original_asc"), ("Original name: Z–A", "original_desc"),
                             (f"{new_label}: A–Z", "new_asc"), (f"{new_label}: Z–A", "new_desc"), ("Original queue order", "queue")):
            self.sort_order.addItem(label, value)
        layout.addWidget(self.sort_order)
        sort_button = QPushButton("Sort files")
        sort_button.clicked.connect(lambda: self.sortRequested.emit(self.sort_order.currentData()))
        layout.addWidget(sort_button)
        layout.addStretch()
        move_up = QPushButton("Move up")
        move_up.clicked.connect(lambda: self.moveRequested.emit(-1))
        layout.addWidget(move_up)
        move_down = QPushButton("Move down")
        move_down.clicked.connect(lambda: self.moveRequested.emit(1))
        layout.addWidget(move_down)


class BatchRenameDialog(QDialog):
    def __init__(self, items, peers, options, include_subtitles, parent=None):
        super().__init__(parent)
        self.items = list(items)
        self.queue_order = list(items)
        self.peers = peers
        self.options = options
        self.plan = []
        self.setWindowTitle("Batch rename files")
        self.resize(820, 570)
        layout = QVBoxLayout(self)
        heading = QLabel("Rename checked files")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        hint = QLabel("Files are numbered in the order shown. Names exclude the extension; original extensions are kept. Metadata is not changed.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.pattern = QLineEdit()
        self.pattern.setPlaceholderText("Example: The Flintstones - S02E<Inc Nr:01>")
        layout.addWidget(self.pattern)
        counters = QHBoxLayout()
        self.start = QSpinBox()
        self.start.setRange(0, 999999999)
        self.start.setValue(1)
        self.width = QSpinBox()
        self.width.setRange(1, 10)
        self.width.setValue(2)
        self.step = QSpinBox()
        self.step.setRange(1, 999999999)
        self.step.setValue(1)
        for label, control in (("Start", self.start), ("Digits", self.width), ("Step", self.step)):
            counters.addWidget(QLabel(label))
            counters.addWidget(control)
        counter_button = QPushButton("Insert counter")
        counter_button.clicked.connect(self.insert_counter)
        counters.addWidget(counter_button)
        original_button = QPushButton("Insert original name")
        original_button.clicked.connect(lambda: self.pattern.insert("<Original>"))
        counters.addWidget(original_button)
        counters.addStretch()
        layout.addLayout(counters)
        counter_hint = QLabel("The inserted counter contains its start and padding; Step controls how much it increases per file.")
        counter_hint.setObjectName("hint")
        counter_hint.setWordWrap(True)
        layout.addWidget(counter_hint)
        self.subtitles = QCheckBox("Rename matching subtitles using subtitle settings")
        self.subtitles.setChecked(include_subtitles)
        layout.addWidget(self.subtitles)
        self.order_controls = FileOrderControls()
        self.order_controls.sortRequested.connect(self.sort_files)
        self.order_controls.moveRequested.connect(self.move_selected)
        layout.addWidget(self.order_controls)
        order_hint = QLabel("Drag rows or use Move up/down to change their order. New-name sorting uses the current preview; counters then update.")
        order_hint.setObjectName("hint")
        order_hint.setWordWrap(True)
        layout.addWidget(order_hint)
        self.preview = ReorderableTable(3)
        self.preview.rowMoveRequested.connect(self.move_row)
        self.preview.setHorizontalHeaderLabels(["Original", "New name", "Subtitles"])
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.preview, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Rename files")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.pattern.textChanged.connect(self.update_preview)
        self.step.valueChanged.connect(self.update_preview)
        self.subtitles.toggled.connect(self.update_preview)
        self.update_preview()

    def insert_counter(self):
        start = str(self.start.value()).zfill(self.width.value())
        self.pattern.insert(f"<Inc Nr:{start}>")
        self.pattern.setFocus()

    def move_selected(self, direction):
        source = self.preview.currentRow()
        if source < 0 or not 0 <= source + direction < len(self.items):
            return
        self.move_row(source, source - 1 if direction < 0 else source + 2)

    def move_row(self, source, target):
        if not 0 <= source < len(self.items) or not 0 <= target <= len(self.items):
            return
        item = self.items.pop(source)
        if target > source:
            target -= 1
        self.items.insert(target, item)
        self.update_preview()
        self.preview.selectRow(target)

    def sort_files(self, choice):
        if choice == "queue":
            self.items = list(self.queue_order)
        elif choice.startswith("original"):
            self.items.sort(key=lambda item: natural_filename_key(item.path.name), reverse=choice.endswith("desc"))
        else:
            try:
                names = pattern_names(self.items, self.pattern.text(), self.step.value())
            except ValueError:
                self.message.setText("Enter a valid pattern before sorting by new name.")
                return
            names_by_item = {id(item): name for item, name in zip(self.items, names)}
            self.items.sort(key=lambda item: natural_filename_key(names_by_item[id(item)]), reverse=choice.endswith("desc"))
        self.update_preview()

    def update_preview(self):
        self.plan = []
        selected_row = self.preview.currentRow()
        names = ["" for item in self.items]
        subtitle_names = ["" for item in self.items]
        try:
            names = pattern_names(self.items, self.pattern.text(), self.step.value())
            self.plan = rename_plan(self.items, self.pattern.text(), self.step.value(), self.subtitles.isChecked(), self.options, self.peers)
        except (ValueError, OSError) as error:
            self.message.setText(str(error))
        else:
            subtitle_names = [", ".join(f"{old.name} → {new.name}" for old, new in entry.subtitles) or "None" for entry in self.plan]
            self.message.setText(f"Previewing {len(self.plan)} checked file(s). No files have been changed yet.")
        self.preview.setRowCount(0)
        self.preview.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            self.preview.setVerticalHeaderItem(row, QTableWidgetItem(str(row + 1)))
            for column, text in enumerate((f"≡  {item.path.name}", names[row], subtitle_names[row])):
                cell = QTableWidgetItem(text)
                cell.setToolTip(item.path.name if column == 0 else text)
                self.preview.setItem(row, column, cell)
        if 0 <= selected_row < len(self.items):
            self.preview.selectRow(selected_row)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.plan))

    def accept(self):
        self.update_preview()
        if not self.plan:
            return
        if QMessageBox.question(self, "Rename files", f"Rename {len(self.plan)} checked file(s) and the subtitles shown in the preview? Metadata will not be changed.",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            super().accept()


class SettingsDialog(QDialog):
    def __init__(self, settings, appearance, options, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MediaFlo settings")
        self.resize(650, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        heading = QLabel("Settings")
        heading.setObjectName("appTitle")
        layout.addWidget(heading)
        intro = QLabel("Customize how MediaFlo looks and handles your files.")
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("settingsTabs")
        layout.addWidget(self.tabs, 1)

        appearance_page = QWidget()
        appearance_layout = QVBoxLayout(appearance_page)
        appearance_group = QGroupBox("Theme")
        appearance_form = QFormLayout(appearance_group)
        self.appearance = QComboBox()
        for label, mode in (("Follow system", "system"), ("Light", "light"), ("Dark", "dark")):
            self.appearance.addItem(label, mode)
        self.appearance.setCurrentIndex(self.appearance.findData(appearance))
        appearance_form.addRow("Appearance", self.appearance)
        appearance_hint = QLabel("System follows your desktop theme. On Omarchy, MediaFlo also follows the active color palette.")
        appearance_hint.setObjectName("hint")
        appearance_hint.setWordWrap(True)
        appearance_form.addRow(appearance_hint)
        appearance_layout.addWidget(appearance_group)
        appearance_layout.addStretch()
        self.tabs.addTab(appearance_page, "Appearance")

        file_list_page = QWidget()
        file_list_layout = QVBoxLayout(file_list_page)
        file_list_group = QGroupBox("Column widths")
        file_list_group_layout = QVBoxLayout(file_list_group)
        file_list_hint = QLabel("Original and Proposed normally fit the filenames. Manually resizing either column keeps your chosen width.")
        file_list_hint.setWordWrap(True)
        file_list_group_layout.addWidget(file_list_hint)
        self.reset_filename_widths = QCheckBox("Reset Original and Proposed widths to automatic on Save")
        file_list_group_layout.addWidget(self.reset_filename_widths)
        reset_hint = QLabel("Column order and other column widths stay unchanged.")
        reset_hint.setObjectName("hint")
        reset_hint.setWordWrap(True)
        file_list_group_layout.addWidget(reset_hint)
        file_list_layout.addWidget(file_list_group)
        file_list_layout.addStretch()
        self.tabs.addTab(file_list_page, "File list")

        self.output_page = QWidget()
        output_layout = QVBoxLayout(self.output_page)
        output_group = QGroupBox("Save location")
        output_group_layout = QVBoxLayout(output_group)
        output_row = QHBoxLayout()
        self.output_directory = QLineEdit(settings.value("output/directory", "", type=str))
        self.output_directory.setPlaceholderText("Original folder (default)")
        output_row.addWidget(self.output_directory, 1)
        browse_output = QPushButton("Browse…")
        browse_output.clicked.connect(self.browse_output_directory)
        output_row.addWidget(browse_output)
        output_group_layout.addLayout(output_row)
        self.organize_tv = QCheckBox("Organize TV into show and season folders")
        self.organize_tv.setChecked(settings.value("output/organize_tv", False, type=bool))
        output_group_layout.addWidget(self.organize_tv)
        output_hint = QLabel("Matched TV: Show Name (Year) / Season 01. If the year is unknown, the show folder has no year. Movies go directly in the save location. Leave the location blank to save beside the original; organizing TV requires a save location. Batch rename stays in the original folder.")
        output_hint.setWordWrap(True)
        output_hint.setObjectName("hint")
        output_group_layout.addWidget(output_hint)
        output_layout.addWidget(output_group)
        output_layout.addStretch()
        self.tabs.addTab(self.output_page, "Save location")

        self.subtitle_page = QWidget()
        subtitle_layout = QVBoxLayout(self.subtitle_page)
        subtitle_group = QGroupBox("Subtitle renaming")
        subtitle_group_layout = QVBoxLayout(subtitle_group)
        description = QLabel("Subtitle files are renamed, not tagged. CC and SDH are normalized to .cc after the language code.")
        description.setWordWrap(True)
        subtitle_group_layout.addWidget(description)
        form = QFormLayout()
        self.default_language = QLineEdit(options.default_language)
        self.default_language.setPlaceholderText("None (require a language in each filename)")
        self.default_language.setToolTip("Optional two- or three-letter language code, such as en or fr, for filenames without one.")
        form.addRow("Default language", self.default_language)
        subtitle_group_layout.addLayout(form)
        self.rename_standard = QCheckBox("Rename regular subtitles")
        self.rename_standard.setChecked(options.rename_standard)
        subtitle_group_layout.addWidget(self.rename_standard)
        self.rename_captions = QCheckBox("Rename CC / SDH captions")
        self.rename_captions.setChecked(options.rename_captions)
        subtitle_group_layout.addWidget(self.rename_captions)
        hint = QLabel("Without a default language, a subtitle missing its language prevents that video from being changed. You can also turn off subtitle renaming for the batch.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        subtitle_group_layout.addWidget(hint)
        subtitle_layout.addWidget(subtitle_group)
        subtitle_layout.addStretch()
        self.tabs.addTab(self.subtitle_page, "Subtitles")

        artwork_page = QWidget()
        artwork_layout = QVBoxLayout(artwork_page)
        artwork_group = QGroupBox("Sidecar artwork")
        artwork_group_layout = QVBoxLayout(artwork_group)
        artwork_description = QLabel("When sidecar artwork is enabled, an existing image with the same destination name is replaced.")
        artwork_description.setWordWrap(True)
        artwork_group_layout.addWidget(artwork_description)
        self.warn_overwrite = QCheckBox("Warn before overwriting existing artwork sidecars")
        self.warn_overwrite.setChecked(settings.value("artwork/warn_overwrite", True, type=bool))
        artwork_group_layout.addWidget(self.warn_overwrite)
        artwork_layout.addWidget(artwork_group)
        artwork_layout.addStretch()
        self.tabs.addTab(artwork_page, "Artwork")

        tmdb_page = QWidget()
        tmdb_layout = QVBoxLayout(tmdb_page)
        tmdb_group = QGroupBox("TMDB connection")
        tmdb_form = QFormLayout(tmdb_group)
        self.tmdb_key = QLineEdit(settings.value("tmdb_key", "", type=str))
        self.tmdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tmdb_key.setPlaceholderText("Enter your TMDB API key")
        tmdb_form.addRow("API key", self.tmdb_key)
        key_hint = QLabel("Use your API key, not the API Read Access Token. The key is stored locally in your user settings, not encrypted.")
        key_hint.setObjectName("hint")
        key_hint.setWordWrap(True)
        tmdb_form.addRow(key_hint)
        tmdb_layout.addWidget(tmdb_group)
        tmdb_layout.addStretch()
        self.tabs.addTab(tmdb_page, "TMDB")

        about_page = QWidget()
        about_layout = QVBoxLayout(about_page)
        about_group = QGroupBox("About MediaFlo")
        about_group_layout = QVBoxLayout(about_group)
        version = QLabel(f"MediaFlo {__version__}")
        version.setObjectName("sectionTitle")
        about_group_layout.addWidget(version)
        about_group_layout.addWidget(QLabel("What's new"))
        notes = QTextEdit()
        notes.setReadOnly(True)
        notes.setMaximumHeight(160)
        notes.setPlainText(release_notes())
        about_group_layout.addWidget(notes)
        attribution = QLabel("Metadata and artwork provided by TMDB. This product uses the TMDB API but is not endorsed or certified by TMDB.\n\nMedia properties use FFprobe from the FFmpeg project, distributed under the GNU LGPL version 3. See the bundled third-party notices for source and license details.")
        attribution.setObjectName("attribution")
        attribution.setWordWrap(True)
        attribution.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        about_group_layout.addWidget(attribution)
        about_layout.addWidget(about_group)
        about_layout.addStretch()
        about_scroll = QScrollArea()
        about_scroll.setWidgetResizable(True)
        about_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        about_scroll.setWidget(about_page)
        self.tabs.addTab(about_scroll, "About")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        directory = self.output_directory.text().strip()
        if (directory and (not Path(directory).is_absolute() or not Path(directory).is_dir())) or (self.organize_tv.isChecked() and not directory):
            self.tabs.setCurrentWidget(self.output_page)
            self.output_directory.setFocus()
            QMessageBox.warning(self, "Invalid save location", "Choose an existing folder using an absolute path. A save location is required to organize TV folders.")
            return
        value = self.default_language.text().strip()
        if value and not subtitle_language(value):
            self.tabs.setCurrentWidget(self.subtitle_page)
            self.default_language.setFocus()
            QMessageBox.warning(self, "Invalid language", "Enter a two- or three-letter language code, such as en or fr, or leave it blank.")
            return
        super().accept()

    def browse_output_directory(self):
        directory = QFileDialog.getExistingDirectory(self, "Choose save location", self.output_directory.text().strip())
        if directory:
            self.output_directory.setText(directory)

    def options(self):
        return SubtitleOptions(subtitle_language(self.default_language.text()),
                               self.rename_standard.isChecked(), self.rename_captions.isChecked())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"MediaFlo {__version__}")
        self.setWindowIcon(QIcon(str(Path(__file__).with_name("assets") / "mediaflo.svg")))
        self.resize(1250, 850)
        self.settings = QSettings()
        self.theme = ThemeController(QApplication.instance(), self.settings, parent=self)
        self.pool = QThreadPool.globalInstance()
        self.items = []
        self.queue_order = []
        self.item_baselines = {}
        self.current = None
        self.busy = False
        self.worker = None
        self.worker_success = None
        self.editors = {}
        self.locks = {}
        self.build_ui()

    def build_ui(self):
        root = QWidget()
        root.setObjectName("page")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(18, 14, 18, 10)
        layout.setSpacing(10)

        header = QHBoxLayout()
        logo = QLabel()
        logo.setObjectName("appLogo")
        logo.setAccessibleName("MediaFlo logo")
        logo.setPixmap(self.windowIcon().pixmap(48, 48))
        header.addWidget(logo)
        branding = QVBoxLayout()
        title = QLabel("MediaFlo")
        title.setObjectName("appTitle")
        subtitle = QLabel("Organize your movies and TV, one review at a time.")
        subtitle.setObjectName("subtitle")
        branding.addWidget(title)
        branding.addWidget(subtitle)
        header.addLayout(branding)
        header.addStretch()
        settings_button = QPushButton("Settings")
        settings_button.clicked.connect(self.configure)
        header.addWidget(settings_button)
        layout.addLayout(header)

        splitter = self.splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        queue = QGroupBox("1  Add files")
        queue_layout = QVBoxLayout(queue)
        toolbar = QHBoxLayout()
        for label, callback in [("Add files", self.add_files), ("Scan folder", self.add_folder),
                                ("Remove selected", self.remove)]:
            button = QPushButton(label)
            if label in {"Add files", "Scan folder"}:
                button.setObjectName("primary")
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        self.clear_queue_button = QPushButton("Clear queue")
        self.clear_queue_button.setToolTip("Remove all files from the list without deleting or modifying them.")
        self.clear_queue_button.setEnabled(False)
        self.clear_queue_button.clicked.connect(self.clear_queue)
        toolbar.addWidget(self.clear_queue_button)
        self.batch_rename_button = QPushButton("Batch rename…")
        self.batch_rename_button.setToolTip("Preview and rename checked files without changing metadata.")
        self.batch_rename_button.setEnabled(False)
        self.batch_rename_button.clicked.connect(self.batch_rename)
        toolbar.addWidget(self.batch_rename_button)
        toolbar.addStretch()
        queue_layout.addLayout(toolbar)
        self.queue_order_controls = FileOrderControls("Proposed name")
        self.queue_order_controls.setToolTip("Sort or drag rows to change the queue order.")
        self.queue_order_controls.sortRequested.connect(self.sort_queue)
        self.queue_order_controls.moveRequested.connect(self.move_queue_selected)
        queue_layout.addWidget(self.queue_order_controls)
        self.table = DropTable()
        self.table.setToolTip("Drop videos, matching SRTs, or folders here. Drag a row to change its order.")
        self.table.setAlternatingRowColors(True)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.dropped.connect(self.add_paths)
        self.table.rowMoveRequested.connect(self.move_queue_row)
        self.table.currentCellChanged.connect(self.change_current)
        self.table.itemChanged.connect(self.checked_changed)
        queue_layout.addWidget(self.table)
        splitter.addWidget(queue)

        details = QWidget()
        panel = QVBoxLayout(details)
        panel.setContentsMargins(0, 0, 0, 0)
        panel.setSpacing(8)
        match_group = QGroupBox("2  Find the right match")
        match_layout = QVBoxLayout(match_group)
        match_hint = QLabel("Match all suggests TMDB matches, including episodes identified by title. Review every result.")
        match_hint.setObjectName("hint")
        match_hint.setWordWrap(True)
        match_layout.addWidget(match_hint)
        search = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem("Movie", "movie")
        self.kind.addItem("TV episode", "tv")
        self.query = QLineEdit()
        self.query.setPlaceholderText("Movie or series title")
        self.season = QSpinBox()
        self.season.setRange(0, 999)
        self.season.setPrefix("Season ")
        self.episode = QSpinBox()
        self.episode.setRange(0, 9999)
        self.episode.setPrefix("Episode ")
        self.search_button = QPushButton("Find match for selected")
        self.search_button.setObjectName("primary")
        self.search_button.clicked.connect(self.search)
        for widget in (self.kind, self.query, self.season, self.episode):
            search.addWidget(widget)
        match_layout.addLayout(search)
        match_actions = QHBoxLayout()
        self.match_all_button = QPushButton("Match all files")
        self.match_all_button.setObjectName("primary")
        self.match_all_button.clicked.connect(self.match_all)
        self.unmatch_button = QPushButton("Unmatch selected")
        self.unmatch_button.setToolTip("Clear the selected match and restore its original filename and embedded metadata.")
        self.unmatch_button.clicked.connect(self.unmatch)
        for button in (self.match_all_button, self.search_button, self.unmatch_button):
            match_actions.addWidget(button)
        match_actions.addStretch()
        self.properties_button = QPushButton("Media properties")
        self.properties_button.setToolTip("Inspect the selected file's video, audio, and subtitle tracks.")
        self.properties_button.clicked.connect(self.show_media_properties)
        match_actions.addWidget(self.properties_button)
        match_layout.addLayout(match_actions)
        panel.addWidget(match_group)

        metadata_group = QGroupBox("3  Review filename and metadata")
        metadata_layout = QVBoxLayout(metadata_group)
        metadata_hint = QLabel("Edit proposed values. Lock a field to keep its existing embedded value.")
        metadata_hint.setObjectName("hint")
        metadata_hint.setWordWrap(True)
        metadata_layout.addWidget(metadata_hint)
        form = QFormLayout()
        form.setSpacing(8)
        self.filename = QLineEdit()
        self.filename.setPlaceholderText("Proposed filename")
        self.filename.textEdited.connect(self.filename_edited)
        self.filename.editingFinished.connect(self.refresh_subtitles)
        form.addRow("Filename", self.filename)
        self.subtitles = QCheckBox("Rename matching subtitles for all checked videos")
        self.subtitles.setChecked(self.settings.value("subtitles/rename", True, type=bool))
        self.subtitles.toggled.connect(self.subtitle_rename_changed)
        form.addRow("Subtitles", self.subtitles)
        self.subtitle_preview = QListWidget()
        self.subtitle_preview.setMaximumHeight(90)
        self.subtitle_preview.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        form.addRow("Subtitle preview", self.subtitle_preview)
        for name, (label, _) in FIELDS.items():
            row = QHBoxLayout()
            editor = QTextEdit() if name == "description" else QLineEdit()
            if name == "description":
                editor.setFixedHeight(65)
            lock = QCheckBox("Lock existing")
            lock.setToolTip("Preserve this field's current embedded value, even if it is empty.")
            row.addWidget(editor, 1)
            row.addWidget(lock)
            self.editors[name] = editor
            self.locks[name] = lock
            form.addRow(label, row)
        metadata_layout.addLayout(form)
        panel.addWidget(metadata_group)

        artwork_group = QGroupBox("4  Review artwork")
        artwork_layout = QHBoxLayout(artwork_group)
        artwork_layout.setSpacing(18)
        self.artwork_label = QLabel("No artwork")
        self.artwork_label.setObjectName("artworkPreview")
        self.artwork_label.setFixedSize(150, 150)
        self.artwork_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.artwork_lock = QCheckBox("Lock existing artwork")
        artwork_layout.addWidget(self.artwork_label, 0, Qt.AlignmentFlag.AlignTop)
        artwork_controls = QVBoxLayout()
        artwork_controls.setSpacing(8)
        artwork_heading = QLabel("Artwork to embed")
        artwork_heading.setObjectName("sectionTitle")
        artwork_controls.addWidget(artwork_heading)
        self.artwork_info = QLabel()
        self.artwork_info.setWordWrap(True)
        artwork_controls.addWidget(self.artwork_info)
        artwork_actions_widget = QWidget()
        artwork_actions_widget.setMaximumWidth(540)
        artwork_actions = QGridLayout(artwork_actions_widget)
        artwork_actions.setContentsMargins(0, 0, 0, 0)
        artwork_actions.setSpacing(8)
        self.artwork_tmdb = QPushButton("Browse TMDB…")
        self.artwork_tmdb.setToolTip("Choose a poster or episode thumbnail from TMDB.")
        self.artwork_tmdb.clicked.connect(self.choose_tmdb_artwork)
        artwork_actions.addWidget(self.artwork_tmdb, 0, 0)
        self.artwork_local = QPushButton("Choose image file…")
        self.artwork_local.setToolTip("Choose a JPEG or PNG image from your computer.")
        self.artwork_local.clicked.connect(self.choose_local_artwork)
        artwork_actions.addWidget(self.artwork_local, 0, 1)
        self.artwork_existing = QPushButton("Keep embedded")
        self.artwork_existing.setToolTip("Discard the selection and use the artwork already embedded in the video, if any.")
        self.artwork_existing.clicked.connect(self.use_embedded_artwork)
        artwork_actions.addWidget(self.artwork_existing, 1, 0)
        self.artwork_remove = QPushButton("No artwork")
        self.artwork_remove.setToolTip("Remove embedded artwork when changes are applied. Existing sidecar files are not deleted.")
        self.artwork_remove.clicked.connect(self.remove_artwork)
        artwork_actions.addWidget(self.artwork_remove, 1, 1)
        artwork_controls.addWidget(artwork_actions_widget)
        self.artwork_lock.toggled.connect(self.update_artwork_preview)
        artwork_controls.addWidget(self.artwork_lock)
        self.artwork_hint = QLabel()
        self.artwork_hint.setObjectName("hint")
        self.artwork_hint.setWordWrap(True)
        artwork_controls.addWidget(self.artwork_hint)
        artwork_layout.addLayout(artwork_controls, 1)
        panel.addWidget(artwork_group)
        panel.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(details)
        splitter.addWidget(scroll)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([400, 300])
        splitter_state = self.settings.value("queue/splitter_state")
        if isinstance(splitter_state, QByteArray):
            splitter.restoreState(splitter_state)
        splitter.splitterMoved.connect(self.save_queue_splitter)
        splitter.handle(1).setToolTip("Drag to resize the file list and review panel")
        layout.addWidget(splitter)

        table_header = self.table.horizontalHeader()
        header_state = self.settings.value("queue/header_state")
        if isinstance(header_state, QByteArray):
            table_header.restoreState(header_state)
        table_header.setSectionsMovable(True)
        table_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        if not self.settings.value("queue/apply_width_migrated", False, type=bool):
            if isinstance(header_state, QByteArray) and table_header.sectionSize(0) <= 90:
                table_header.resizeSection(0, max(115, table_header.fontMetrics().horizontalAdvance("Apply") + 70))
                self.settings.setValue("queue/header_state", table_header.saveState())
            self.settings.setValue("queue/apply_width_migrated", True)
        self.manual_filename_widths = {
            column: self.settings.value(f"queue/manual_width_{column}",
                                        bool(header_state and table_header.sectionSize(column) != 300), type=bool)
            for column in (1, 2)
        }
        for column, manual in self.manual_filename_widths.items():
            self.settings.setValue(f"queue/manual_width_{column}", manual)
        self.fitting_filename_widths = False
        table_header.sectionMoved.connect(self.save_queue_header)
        table_header.sectionResized.connect(self.queue_column_resized)

        footer = QHBoxLayout()
        self.sidecar = QCheckBox("Save artwork sidecar")
        self.sidecar.setToolTip("Also save the selected replacement image beside the renamed file, replacing an existing sidecar with the same name.")
        footer.addWidget(self.sidecar)
        footer.addStretch()
        self.apply_button = QPushButton("Apply checked files")
        self.apply_button.setObjectName("primary")
        self.apply_button.clicked.connect(self.apply_checked)
        footer.addWidget(self.apply_button)
        layout.addLayout(footer)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Ready")
        self.details = details
        self.details.setEnabled(False)

    def save_queue_splitter(self, *args):
        self.settings.setValue("queue/splitter_state", self.splitter.saveState())

    def save_queue_header(self, *args):
        self.settings.setValue("queue/header_state", self.table.horizontalHeader().saveState())

    def queue_column_resized(self, column, old_size, new_size):
        if self.fitting_filename_widths:
            return
        if column in self.manual_filename_widths:
            self.manual_filename_widths[column] = True
            self.settings.setValue(f"queue/manual_width_{column}", True)
        self.save_queue_header()

    def fit_filename_columns(self):
        header = self.table.horizontalHeader()
        self.fitting_filename_widths = True
        try:
            for column in (1, 2):
                if self.manual_filename_widths[column]:
                    continue
                width = max((self.table.sizeHintForColumn(column), 300))
                header.resizeSection(column, width)
        finally:
            self.fitting_filename_widths = False
        self.save_queue_header()

    def filename_edited(self, text):
        row = self.table.currentRow()
        cell = self.table.item(row, 2) if row >= 0 else None
        if cell is not None:
            cell.setText(text)
            cell.setToolTip(text)
            self.fit_filename_columns()

    def configure(self):
        dialog = SettingsDialog(self.settings, self.theme.mode, self.subtitle_options(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            options = dialog.options()
            self.settings.setValue("tmdb_key", dialog.tmdb_key.text().strip())
            self.settings.setValue("artwork/warn_overwrite", dialog.warn_overwrite.isChecked())
            self.settings.setValue("output/directory", dialog.output_directory.text().strip())
            self.settings.setValue("output/organize_tv", dialog.organize_tv.isChecked())
            self.settings.setValue("subtitles/default_language", options.default_language)
            self.settings.setValue("subtitles/rename_standard", options.rename_standard)
            self.settings.setValue("subtitles/rename_captions", options.rename_captions)
            if dialog.reset_filename_widths.isChecked():
                for column in (1, 2):
                    self.manual_filename_widths[column] = False
                    self.settings.setValue(f"queue/manual_width_{column}", False)
            self.theme.set_mode(dialog.appearance.currentData())
            self.settings.sync()
            self.save_current()
            self.refresh()
            self.refresh_subtitles()

    def subtitle_options(self):
        return SubtitleOptions(
            self.settings.value("subtitles/default_language", "", type=str),
            self.settings.value("subtitles/rename_standard", True, type=bool),
            self.settings.value("subtitles/rename_captions", True, type=bool),
        )

    def subtitle_rename_changed(self, enabled):
        self.settings.setValue("subtitles/rename", enabled)
        self.settings.sync()
        self.refresh_subtitles()

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add videos and subtitles", "", "Video and subtitles (*.mp4 *.m4v *.srt *.MP4 *.M4V *.SRT)")
        self.add_paths(paths)

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Scan folder (not recursive)")
        if path:
            self.add_paths([path])

    def add_paths(self, paths):
        if self.busy:
            return
        known = {str(item.path.absolute()) for item in self.items}
        errors = []
        for path in collect(paths):
            if str(path.absolute()) in known:
                continue
            item = guess(path)
            try:
                read_existing(item)
            except Exception as error:
                errors.append(f"{path.name}: {error}")
                continue
            item.values = item.existing.copy()
            self.items.append(item)
            self.queue_order.append(item)
            self.item_baselines[id(item)] = self.item_state(item)
            known.add(str(path.absolute()))
        self.refresh()
        if self.current is None and self.items:
            self.table.selectRow(0)
        self.refresh_subtitles()
        associated = set()
        for item in self.items:
            try:
                associated.update(os.path.normcase(os.path.abspath(entry.path)) for entry in subtitle_entries(item, item.path.name, peers=self.items) if not entry.ambiguous)
            except OSError:
                continue
        unmatched_subtitles = [Path(path).name for path in paths if Path(path).suffix.lower() == ".srt"
                               and os.path.normcase(os.path.abspath(path)) not in associated]
        if unmatched_subtitles:
            QMessageBox.information(self, "Subtitles not linked yet", "These subtitles could not be linked unambiguously to a video in the list. Matching the video with TMDB may identify more subtitles. Review the subtitle preview before applying changes:\n\n" + "\n".join(unmatched_subtitles))
        if errors:
            QMessageBox.warning(self, "Could not read some files", "\n".join(errors))

    def refresh(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            check = QTableWidgetItem()
            check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            check.setCheckState(Qt.CheckState.Checked if item.selected else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, check)
            try:
                subtitle_names = [entry.path.name for entry in subtitle_entries(item, item.path.name, peers=self.items)]
                subtitles = f"{len(subtitle_names)} file(s)" if subtitle_names else "None"
            except OSError:
                subtitle_names = []
                subtitles = "Could not inspect"
            for column, text in enumerate((item.path.name, item.filename, subtitles, item.status), 1):
                cell = QTableWidgetItem(text)
                cell.setToolTip(str(item.path) if column == 1 else "\n".join(subtitle_names) if column == 3 and subtitle_names else text)
                self.table.setItem(row, column, cell)
        self.table.blockSignals(False)
        self.clear_queue_button.setEnabled(bool(self.items))
        self.batch_rename_button.setEnabled(bool(self.items))
        self.fit_filename_columns()

    def checked_changed(self, cell):
        if cell.column() == 0 and cell.row() < len(self.items):
            self.items[cell.row()].selected = cell.checkState() == Qt.CheckState.Checked

    def refresh_queue_order(self):
        self.refresh()
        row = next((index for index, item in enumerate(self.items) if item is self.current), -1)
        if row >= 0:
            self.table.blockSignals(True)
            self.table.selectRow(row)
            self.table.blockSignals(False)

    def move_queue_selected(self, direction):
        source = self.table.currentRow()
        if source < 0 or not 0 <= source + direction < len(self.items):
            return
        self.move_queue_row(source, source - 1 if direction < 0 else source + 2)

    def move_queue_row(self, source, target):
        if not 0 <= source < len(self.items) or not 0 <= target <= len(self.items):
            return
        self.save_current()
        item = self.items.pop(source)
        if target > source:
            target -= 1
        self.items.insert(target, item)
        self.refresh_queue_order()

    def sort_queue(self, choice):
        self.save_current()
        if choice == "queue":
            positions = {id(item): index for index, item in enumerate(self.queue_order)}
            self.items.sort(key=lambda item: positions.get(id(item), len(positions)))
        elif choice.startswith("original"):
            self.items.sort(key=lambda item: natural_filename_key(item.path.name), reverse=choice.endswith("desc"))
        else:
            self.items.sort(key=lambda item: natural_filename_key(item.filename), reverse=choice.endswith("desc"))
        self.refresh_queue_order()

    def batch_rename(self):
        self.save_current()
        selected = [item for item in self.items if item.selected]
        if not selected:
            QMessageBox.information(self, "Nothing selected", "Check the files you want to rename.")
            return
        dialog = BatchRenameDialog(selected, self.items, self.subtitle_options(), self.subtitles.isChecked(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        warnings = []
        errors = []
        completed = 0
        for entry in dialog.plan:
            item = entry.item
            old_path = item.path
            old_guess = guess(old_path)
            try:
                warnings.extend(rename_entry(entry))
            except OSError as error:
                errors.append(f"{old_path.name}: {error}")
                break
            baseline = list(self.item_baselines[id(item)])
            if baseline[4] == old_path.name:
                baseline[4] = item.path.name
            if item.filename == old_path.name:
                item.filename = item.path.name
            old_search = (old_guess.query, old_guess.kind, old_guess.season, old_guess.episode)
            if not item.matched and (item.query, item.kind, item.season, item.episode) == old_search:
                new_guess = guess(item.path)
                new_search = (new_guess.query, new_guess.kind, new_guess.season, new_guess.episode)
                if tuple(baseline[:4]) == old_search:
                    baseline[:4] = new_search
                item.query, item.kind, item.season, item.episode = new_search
            self.item_baselines[id(item)] = tuple(baseline)
            completed += 1
        self.refresh()
        self.load_current()
        self.refresh_subtitles()
        summary = f"Renamed {completed} of {len(dialog.plan)} files."
        if warnings or errors:
            QMessageBox.warning(self, "Batch rename results", summary + "\n\n" + "\n".join(errors + warnings))
        else:
            QMessageBox.information(self, "Batch rename results", summary)

    @staticmethod
    def item_state(item):
        values = tuple(sorted((name, value.strip()) for name, value in item.values.items() if value.strip()))
        return (item.query, item.kind, item.season, item.episode, item.filename.strip(), values,
                frozenset(item.locks), item.lock_artwork, item.artwork, item.artwork_type,
                item.remove_artwork, item.keep_artwork, item.artwork_source, item.tmdb_id,
                item.selected, item.matched, item.match_signature)

    def has_unwritten_changes(self):
        return any(self.item_baselines.get(id(item)) != self.item_state(item) for item in self.items)

    def save_current(self):
        item = self.current
        if item is None:
            return
        item.query = self.query.text()
        item.kind = self.kind.currentData()
        item.season = self.season.value()
        item.episode = self.episode.value()
        item.filename = self.filename.text().strip()
        for name, editor in self.editors.items():
            item.values[name] = editor.toPlainText().strip() if isinstance(editor, QTextEdit) else editor.text().strip()
        item.locks = {name for name, lock in self.locks.items() if lock.isChecked()}
        item.lock_artwork = self.artwork_lock.isChecked()
        if item.matched and item.match_signature != (item.kind, item.query, item.season, item.episode):
            item.matched = False
            item.status = "Search again after changing the match"

    def load_current(self):
        item = self.current
        self.details.setEnabled(item is not None and not self.busy)
        if item is None:
            return
        self.query.setText(item.query)
        self.kind.setCurrentIndex(self.kind.findData(item.kind))
        self.season.setValue(item.season)
        self.episode.setValue(item.episode)
        self.filename.setText(item.filename)
        for name, editor in self.editors.items():
            value = item.values.get(name, "")
            if isinstance(editor, QTextEdit):
                editor.setPlainText(value)
            else:
                editor.setText(value)
            existing = item.existing.get(name, "(empty)")
            self.locks[name].setChecked(name in item.locks)
            self.locks[name].setToolTip(f"Preserve existing: {existing}")
        self.artwork_lock.setChecked(item.lock_artwork)
        self.artwork_lock.setToolTip("Existing embedded artwork: " + ("yes" if item.existing_artwork else "no"))
        self.refresh_subtitles()
        self.update_artwork_preview()

    def update_artwork_preview(self):
        item = self.current
        if item is None:
            return
        locked = self.artwork_lock.isChecked()
        if locked or (not item.remove_artwork and not item.artwork):
            data = item.existing_artwork_data
            source = "Embedded in media file" if item.existing_artwork else "No artwork"
        elif item.remove_artwork:
            data = None
            source = "No artwork — embedded artwork will be removed"
        else:
            data = item.artwork
            source = item.artwork_source or "Selected artwork"
        pixmap = QPixmap()
        if data and pixmap.loadFromData(data):
            self.artwork_label.setPixmap(pixmap.scaled(136, 136, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            source += f"\n{pixmap.width()} × {pixmap.height()} pixels"
        else:
            self.artwork_label.clear()
            self.artwork_label.setText("Preview unavailable" if data else "No artwork")
            if data:
                source += "\nResolution unavailable"
        if locked:
            source += "\nLocked: existing artwork will be preserved."
        self.artwork_info.setText(source)
        self.artwork_tmdb.setEnabled(not locked and item.matched and item.tmdb_id is not None)
        can_browse = item.matched and item.tmdb_id is not None
        self.artwork_tmdb.setToolTip("Choose a poster or episode thumbnail from TMDB." if can_browse else "Match the file with TMDB first.")
        self.artwork_hint.setText("Unlock artwork to choose a different option." if locked else
                                  "Match this file to browse TMDB artwork." if not can_browse else
                                  "Changes are written when you apply the file.")
        self.artwork_local.setEnabled(not locked)
        self.artwork_existing.setEnabled(not locked)
        self.artwork_remove.setEnabled(not locked)

    def choose_local_artwork(self):
        item = self.current
        if item is None or self.artwork_lock.isChecked():
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Choose artwork", str(item.path.parent), "Images (*.jpg *.jpeg *.png)")
        if not filename:
            return
        try:
            with open(filename, "rb") as image:
                data = image.read(20 * 1024 * 1024 + 1)
            if len(data) > 20 * 1024 * 1024:
                raise ValueError("Artwork exceeds the 20 MB limit.")
            image_type = "jpeg" if data.startswith(b"\xff\xd8\xff") else "png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ""
            if not image_type or not QPixmap().loadFromData(data):
                raise ValueError("Choose a valid JPEG or PNG image.")
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Invalid artwork", str(error))
            return
        item.artwork, item.artwork_type = data, image_type
        item.artwork_source = f"Local image: {Path(filename).name}"
        item.remove_artwork = False
        item.keep_artwork = False
        self.update_artwork_preview()

    def use_embedded_artwork(self):
        item = self.current
        if item is None or self.artwork_lock.isChecked():
            return
        item.artwork, item.artwork_type, item.artwork_source = None, "", ""
        item.remove_artwork = False
        item.keep_artwork = True
        self.update_artwork_preview()

    def remove_artwork(self):
        item = self.current
        if item is None or self.artwork_lock.isChecked():
            return
        item.artwork, item.artwork_type, item.artwork_source = None, "", ""
        item.remove_artwork = True
        item.keep_artwork = False
        self.update_artwork_preview()

    def choose_tmdb_artwork(self):
        self.save_current()
        item = self.current
        if item is None or item.lock_artwork or not item.matched or item.tmdb_id is None:
            return
        key = self.settings.value("tmdb_key", "", type=str)
        signature = (item.kind, item.tmdb_id, item.season, item.episode)
        self.run_worker(lambda: TMDB(key).artwork_options(*signature),
                        lambda options: self.show_artwork_options(item, signature, key, options),
                        key, "Loading TMDB artwork options…")

    def show_artwork_options(self, item, signature, key, options):
        if not any(candidate is item for candidate in self.items) or not item.matched or signature != (item.kind, item.tmdb_id, item.season, item.episode):
            return
        if not any(option.get("file_path") for option in options):
            QMessageBox.information(self, "TMDB artwork", "No alternative artwork is available for this title.")
            return
        dialog = ArtworkPicker(options, key, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selection:
            item.artwork, item.artwork_type = dialog.selection
            item.artwork_source = "TMDB"
            item.remove_artwork = False
            item.keep_artwork = False
            if self.current is item:
                self.update_artwork_preview()

    def refresh_subtitles(self):
        self.subtitle_preview.clear()
        if self.current is None:
            return
        if not self.subtitles.isChecked():
            self.subtitle_preview.addItem("Subtitle renaming is off.")
            return
        try:
            entries = subtitle_entries(self.current, self.filename.text().strip(), self.subtitle_options(), self.items)
            if not entries:
                self.subtitle_preview.addItem("No matching subtitles found in this folder.")
            for entry in entries:
                if entry.destination is None:
                    self.subtitle_preview.addItem(f"{entry.path.name}  —  {entry.message}")
                elif entry.path == entry.destination:
                    self.subtitle_preview.addItem(f"{entry.path.name}  (unchanged)")
                else:
                    note = f"  ({entry.message})" if entry.message else ""
                    self.subtitle_preview.addItem(f"{entry.path.name}  →  {entry.destination.name}{note}")
        except OSError as error:
            self.subtitle_preview.addItem(f"Could not inspect subtitles: {error}")

    def change_current(self, row, column, previous_row, previous_column):
        self.save_current()
        self.current = self.items[row] if 0 <= row < len(self.items) else None
        self.load_current()

    def remove(self):
        row = self.table.currentRow()
        if row < 0:
            return
        self.current = None
        removed = self.items.pop(row)
        self.queue_order = [item for item in self.queue_order if item is not removed]
        self.item_baselines.pop(id(removed), None)
        self.refresh()
        if self.items:
            row = min(row, len(self.items) - 1)
            self.table.selectRow(row)
            self.current = self.items[row]
        self.load_current()

    def clear_queue(self):
        if self.busy or not self.items:
            return
        self.save_current()
        if self.has_unwritten_changes() and QMessageBox.question(
            self, "Clear queue", "Discard unwritten changes for all files and clear the queue? "
            "The original files will not be modified or deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.current = None
        self.items.clear()
        self.queue_order.clear()
        self.item_baselines.clear()
        self.refresh()
        self.load_current()
        self.refresh_subtitles()

    def set_busy(self, busy, message="Ready"):
        self.busy = busy
        self.centralWidget().setEnabled(not busy)
        self.statusBar().showMessage(message)

    def run_worker(self, function, success, secret="", message="Working…"):
        self.set_busy(True, message)
        self.worker = Worker(function, secret)
        self.worker_success = success
        self.worker.signals.finished.connect(self.worker_finished)
        self.worker.signals.failed.connect(self.worker_failed)
        self.pool.start(self.worker)

    @Slot(object)
    def worker_finished(self, result):
        success = self.worker_success
        self.worker = None
        self.worker_success = None
        self.set_busy(False)
        success(result)

    @Slot(str)
    def worker_failed(self, error):
        self.worker = None
        self.worker_success = None
        self.set_busy(False)
        QMessageBox.warning(self, "MediaFlo", error)

    def search(self):
        self.save_current()
        item = self.current
        if item is None:
            return
        key = self.settings.value("tmdb_key", "", type=str)
        def find():
            client = TMDB(key)
            inferred = client.episode_by_title(item, include_folder=True) or client.episode_by_title(item)
            if inferred:
                return [inferred[1]], inferred
            results = client.search(item.kind, item.query)
            return ([inferred[1]], inferred) if inferred else (results, None)

        self.run_worker(find, lambda result: self.choose_match(item, result[0], key, result[1]), key, "Searching TMDB…")

    def show_media_properties(self):
        if self.busy or self.current is None:
            return
        path = self.current.path
        self.run_worker(lambda: probe_media(path), lambda data: MediaPropertiesDialog(path, data, self).exec(),
                        message="Reading media properties…")

    def match_all(self):
        self.save_current()
        items = [item for item in self.items if not item.matched]
        if not items:
            QMessageBox.information(self, "Match all", "All files are already matched. Unmatch a file to match it again.")
            return
        key = self.settings.value("tmdb_key", "", type=str)

        def fetch_all():
            client = TMDB(key)
            outcomes = []
            for item in items:
                try:
                    inferred = client.episode_by_title(item, include_folder=True) or client.episode_by_title(item)
                    results = [inferred[1]] if inferred else client.search(item.kind, item.query)
                    candidate = self.episode_candidate(item, inferred)
                    if not results:
                        outcomes.append((item, None, "No matches found", None))
                        continue
                    values, image = client.details(candidate, results[0])
                    try:
                        artwork, image_type = client.best_artwork(candidate, results[0]["id"], image)
                        warning = ""
                    except Exception as error:
                        artwork, image_type, warning = None, "", str(error).replace(key, "[redacted]")
                    outcomes.append((item, (values, artwork, image_type, warning, results[0]["id"]), "", inferred))
                except Exception as error:
                    outcomes.append((item, None, str(error).replace(key, "[redacted]"), None))
            return outcomes

        self.run_worker(fetch_all, self.batch_matched, key, "Matching all files with TMDB…")

    def batch_matched(self, outcomes):
        issues = []
        count = 0
        for item, result, error, inferred in outcomes:
            if error:
                item.status = "Match failed: " + error
                issues.append(f"{item.path.name}: {error}")
                continue
            self.use_episode_candidate(item, inferred)
            warning = self.set_match(item, result)
            item.status = "Auto-matched — review"
            count += 1
            if warning:
                issues.append(f"{item.path.name}: artwork unavailable: {warning}")
        self.refresh()
        self.load_current()
        message = f"Matched {count} of {len(outcomes)} files. Review each match and its subtitles before applying."
        if issues:
            QMessageBox.warning(self, "Match results", message + "\n\n" + "\n".join(issues))
        else:
            QMessageBox.information(self, "Match results", message)

    def unmatch(self):
        self.save_current()
        item = self.current
        if item is None:
            return
        if QMessageBox.question(self, "Unmatch file", "Remove this match and restore the original filename, embedded metadata, and artwork? Unsaved edits for this file will be discarded.") != QMessageBox.StandardButton.Yes:
            return
        item.matched = False
        item.match_signature = None
        item.values = item.existing.copy()
        item.filename = item.path.name
        item.artwork = None
        item.artwork_type = ""
        item.artwork_source = ""
        item.remove_artwork = False
        item.keep_artwork = False
        item.tmdb_id = None
        item.status = "Needs a match"
        self.refresh()
        self.load_current()

    @staticmethod
    def episode_candidate(item, inferred):
        if not inferred:
            return item
        series, _, season, episode = inferred
        return replace(item, kind="tv", query=series, season=season, episode=episode)

    @staticmethod
    def use_episode_candidate(item, inferred):
        if inferred:
            item.query, _, item.season, item.episode = inferred
            item.kind = "tv"

    def choose_match(self, item, results, key, inferred=None):
        if not results:
            QMessageBox.information(self, "TMDB", "No matches found. Try a different search term.")
            return
        labels = []
        for result in results:
            title = result.get("title") or result.get("name") or "Untitled"
            date = result.get("release_date") or result.get("first_air_date") or "date unknown"
            episode_label = f"  S{inferred[2]:02d}E{inferred[3]:02d}" if inferred else ""
            labels.append(f"{title} — {date}{episode_label}  [TMDB {result['id']}]")
        label, accepted = QInputDialog.getItem(self, "Choose a match", "Select the correct title:", labels, 0, False)
        if not accepted:
            return
        selected = results[labels.index(label)]
        candidate = self.episode_candidate(item, inferred)
        def fetch():
            client = TMDB(key)
            values, image = client.details(candidate, selected)
            try:
                artwork, image_type = client.best_artwork(candidate, selected["id"], image)
                warning = ""
            except Exception as error:
                artwork, image_type, warning = None, "", str(error).replace(key, "[redacted]")
            return values, artwork, image_type, warning, selected["id"]
        self.run_worker(fetch, lambda result: self.matched(item, result, inferred), key, "Fetching metadata and artwork…")

    def matched(self, item, result, inferred=None):
        self.use_episode_candidate(item, inferred)
        warning = self.set_match(item, result)
        self.load_current()
        self.refresh()
        if warning:
            QMessageBox.warning(self, "Artwork unavailable", f"Metadata was loaded, but artwork could not be downloaded: {warning}")

    def set_match(self, item, result):
        values, artwork, image_type, warning, item.tmdb_id = result
        if not item.remove_artwork and not item.keep_artwork and not item.artwork_source.startswith("Local image:"):
            item.artwork, item.artwork_type = artwork, image_type
            item.artwork_source = "TMDB" if artwork else ""
        item.values = {**item.existing, **values}
        try:
            item.filename = proposed_filename(item)
        except ValueError:
            item.filename = item.path.name
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.status = "Ready for review"
        return warning

    def apply_checked(self):
        self.save_current()
        selected = [item for item in self.items if item.selected]
        if not selected:
            QMessageBox.information(self, "Nothing selected", "Check the files you want to apply.")
            return
        subtitle_message = "Matching subtitles will also be renamed." if self.subtitles.isChecked() else "Subtitles will be left unchanged."
        destination = self.settings.value("output/directory", "", type=str)
        organize_tv = self.settings.value("output/organize_tv", False, type=bool)
        location_message = f"Save location: {destination}" if destination else "Save location: original folders"
        if organize_tv:
            location_message += "\nTV files will be organized into show and season folders."
        if QMessageBox.question(self, "Apply changes", f"Tag and rename {len(selected)} checked file(s)?\n{subtitle_message}\n{location_message}\n\nFiles are copied before changes are committed. This requires free disk space equal to the largest file.") != QMessageBox.StandardButton.Yes:
            return
        sidecar = self.sidecar.isChecked()
        if sidecar and self.settings.value("artwork/warn_overwrite", True, type=bool):
            seen = set()
            overwritten = []
            for item in selected:
                try:
                    path = artwork_sidecar_path(item, destination, organize_tv)
                except ValueError:
                    continue
                if path is None:
                    continue
                key = os.path.normcase(os.path.abspath(path))
                if path.is_file() and not path.is_symlink() or key in seen:
                    if str(path) not in overwritten:
                        overwritten.append(str(path))
                seen.add(key)
            if overwritten and QMessageBox.question(
                    self, "Overwrite artwork?", "These artwork sidecars may be overwritten:\n\n" + "\n".join(overwritten) + "\n\nContinue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        subtitles = self.subtitles.isChecked()
        subtitle_options = self.subtitle_options()
        peers = [replace(item, values=item.values.copy()) for item in self.items]
        def apply_all():
            errors = []
            warnings = []
            for item in selected:
                try:
                    warnings.extend(apply_item(item, sidecar, subtitles, subtitle_options, peers, destination, organize_tv))
                except Exception as error:
                    item.status = "Failed: " + str(error)
                    errors.append(f"{item.path.name}: {error}")
            return errors, warnings
        self.run_worker(apply_all, lambda result: self.applied(selected, *result), message="Applying changes; please wait…")

    def applied(self, selected, errors, warnings):
        for item in selected:
            if item.status in {"Done", "Done with warning"}:
                self.item_baselines[id(item)] = self.item_state(item)
        self.refresh()
        self.load_current()
        summary = f"Completed {len(selected) - len(errors)} of {len(selected)} files."
        if errors or warnings:
            QMessageBox.warning(self, "Batch results", summary + "\n\n" + "\n".join(errors + warnings))
        else:
            QMessageBox.information(self, "Batch results", summary)

    def closeEvent(self, event):
        if self.busy:
            QMessageBox.information(self, "MediaFlo", "Please wait for the current operation to finish.")
            event.ignore()
            return
        self.save_current()
        if self.has_unwritten_changes():
            answer = QMessageBox.question(
                self, "Unwritten changes", "You have changes that have not been applied to your files. Close MediaFlo and discard them?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.save_queue_splitter()
        self.save_queue_header()
        self.settings.sync()
        event.accept()

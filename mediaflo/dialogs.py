import csv
import io
import re
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QSlider, QSpinBox, QTableWidget, QTabWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from .i18n import plural, tr
from . import __version__, keystore
from .batch_rename import pattern_names, rename_plan
from .core import CONFIDENCE_ORDER, DEFAULT_TEMPLATES, Candidate, SubtitleOptions, match_confidence, rank_artwork_options, subtitle_language, template_error
from .core import COUNTRIES, LANGUAGES, SOURCE_NAMES
from .frames import grab_frame, timestamp
from .providers import make_client
from .properties import compare_tracks, media_property_sections, track_labels
from .queue_table import ReorderableTable
from .workers import Worker


def close_only(dialog):
    """Keep only the close button in the title bar, for windows with nothing to choose."""
    dialog.setWindowFlags(dialog.windowFlags() & ~Qt.WindowType.WindowMinimizeButtonHint & ~Qt.WindowType.WindowMaximizeButtonHint)


class MediaPropertiesDialog(QDialog):
    def __init__(self, path, data, parent=None):
        super().__init__(parent)
        close_only(self)
        self.setWindowTitle(tr("Media properties"))
        self.resize(620, 620)
        layout = QVBoxLayout(self)
        heading = QLabel(tr("Media properties"))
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
            group = QGroupBox(tr(title))
            form = QFormLayout(group)
            for name, value in fields:
                label = QLabel(str(value))
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                label.setWordWrap(True)
                form.addRow(tr(name), tr(label))
            sections.addWidget(group)
        sections.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def tile_icon(pixmap, size=150):
    """Center an image in a square tile so posters of different shapes line up."""
    tile = QPixmap(size, size)
    tile.fill(Qt.GlobalColor.transparent)
    scaled = pixmap.scaled(size - 10, size - 10, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(tile)
    painter.drawPixmap((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    painter.end()
    return QIcon(tile)


def loading_icon(size=150):
    tile = QPixmap(size, size)
    tile.fill(QColor(128, 128, 128, 60))
    return QIcon(tile)


LANGUAGE_NAMES = {"en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian", "ja": "Japanese"}


class FrameGrabDialog(QDialog):
    """Pick a moment in a video and take that frame at full quality as artwork. The same moment can also be used for
    the selected files or for every file in the list; the window then returns the time and the caller takes the frames."""

    PREVIEW_WIDTH = 480

    def __init__(self, path, info, selected=1, total=1, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Grab a frame"))
        self.path, self.stream, self.duration = path, info["stream"], info["duration"]
        self.selection = None
        self.seconds = self.duration * 0.2
        self.requested = None
        self.alive = True
        self.workers = set()
        layout = QVBoxLayout(self)
        heading = QLabel(tr("Choose a moment in {v0}. The frame is taken at the video's full resolution.").format(v0=Path(path).name))
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.preview = QLabel(tr("Loading preview…"))
        self.preview.setObjectName("artworkPreview")
        self.preview.setFixedSize(self.PREVIEW_WIDTH, self.PREVIEW_WIDTH * 9 // 16)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        position = QHBoxLayout()
        back, forward = QPushButton(tr("−5 s")), QPushButton(tr("+5 s"))
        back.clicked.connect(lambda: self.slider.setValue(self.slider.value() - 5))
        forward.clicked.connect(lambda: self.slider.setValue(self.slider.value() + 5))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, max(int(self.duration) - 1, 0))
        self.slider.setValue(int(self.seconds))
        self.slider.valueChanged.connect(self.position_changed)
        self.time = QLabel()
        position.addWidget(back)
        position.addWidget(self.slider, 1)
        position.addWidget(forward)
        position.addWidget(self.time)
        layout.addLayout(position)
        scope_row = QHBoxLayout()
        scope_label = QLabel(tr("Take this frame from"))
        self.scope_choice = QComboBox()
        self.scope_choice.addItem(tr("This file"), "current")
        if selected > 1:
            self.scope_choice.addItem(tr("Selected files ({v0})").format(v0=selected), "selected")
        if total > 1:
            self.scope_choice.addItem(tr("All files in the list ({v0})").format(v0=total), "all")
        self.scope_choice.setToolTip(tr("Take the frame at the same time from each file, for example the same moment in every episode. Files shorter than that time use their last second."))
        scope_row.addWidget(scope_label)
        scope_row.addWidget(self.scope_choice)
        scope_row.addStretch()
        layout.addLayout(scope_row)
        for widget in (scope_label, self.scope_choice):
            widget.setVisible(self.scope_choice.count() > 1)
        self.info = QLabel()
        self.info.setObjectName("hint")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.use_button = self.buttons.addButton(tr("Use this frame"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.use_button.setObjectName("primary")
        self.buttons.accepted.connect(self.use_frame)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(200)
        self.debounce.timeout.connect(self.request_preview)
        self.position_changed(self.slider.value())

    def position_changed(self, value):
        self.seconds = float(value)
        self.time.setText(f"{timestamp(value)} / {timestamp(self.duration)}")
        self.debounce.start()

    def start(self, function, finished):
        worker = Worker(function)
        self.workers.add(worker)
        worker.signals.finished.connect(finished)
        worker.signals.failed.connect(self.failed)
        worker.signals.done.connect(lambda done: self.workers.discard(done))
        worker.start()

    def request_preview(self):
        seconds = self.seconds
        self.requested = seconds
        self.start(lambda: (seconds, grab_frame(self.path, seconds, self.stream, self.PREVIEW_WIDTH)), self.preview_loaded)

    @Slot(object)
    def preview_loaded(self, result):
        seconds, (data, _) = result
        if not self.alive or seconds != self.requested:
            return
        pixmap = QPixmap()
        if pixmap.loadFromData(data):
            self.preview.setPixmap(pixmap.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.info.setText("")

    @Slot(str)
    def failed(self, error):
        if self.alive:
            self.info.setText(tr(error))
            self.use_button.setEnabled(True)

    def scope(self):
        return self.scope_choice.currentData()

    def use_frame(self):
        if self.scope() != "current":
            self.accept()
            return
        seconds = self.seconds
        self.use_button.setEnabled(False)
        self.info.setText(tr("Taking the full-quality frame…"))
        self.start(lambda: grab_frame(self.path, seconds, self.stream), self.frame_taken)

    @Slot(object)
    def frame_taken(self, result):
        if not self.alive:
            return
        self.selection = result
        self.accept()

    def done(self, result):
        self.alive = False
        self.debounce.stop()
        super().done(result)


class ArtworkPicker(QDialog):
    """Browse artwork from the matched source (and TVMaze for TV) as a thumbnail grid; the selected image is downloaded at full resolution for the preview."""

    def __init__(self, options, client, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Choose artwork"))
        self.resize(940, 640)
        self.client = client
        self.tvmaze = make_client("tvmaze")
        self.key = getattr(client, "key", "")
        self.options = rank_artwork_options(options, preferred_language=client.artwork_language)
        self.sources = {option["file_path"]: option.get("source", "") for option in self.options}
        self.selection = None
        self.selection_source = ""
        self.worker = None
        self.current_path = None
        self.alive = True
        self.entries = {}
        self.thumbnail_requests = set()
        layout = QVBoxLayout(self)
        heading = QLabel(tr("Choose an image"))
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        body = QHBoxLayout()
        body.setSpacing(18)
        left = QVBoxLayout()
        filters = QHBoxLayout()
        filters.addWidget(QLabel(tr("Language")))
        self.language = QComboBox()
        self.language.addItem(tr("All languages"), "")
        codes = []
        for option in self.options:
            code = option.get("iso_639_1") or ""
            if code not in codes:
                codes.append(code)
        for code in codes:
            self.language.addItem(tr(LANGUAGE_NAMES.get(code, code or "No language")), code)
        self.language.currentIndexChanged.connect(self.apply_filter)
        filters.addWidget(self.language)
        filters.addStretch()
        count = QLabel(tr("{v0} images · largest first").format(v0=len(self.options)))
        count.setObjectName("hint")
        filters.addWidget(count)
        left.addLayout(filters)
        self.list = QListWidget()
        self.list.setObjectName("artworkOptions")
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(150, 150))
        self.list.setGridSize(QSize(176, 206))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSpacing(6)
        self.list.setWordWrap(True)
        for index, option in enumerate(self.options, 1):
            code = option.get("iso_639_1") or ""
            language = tr(LANGUAGE_NAMES.get(code, code or "No language"))
            size = tr("{v0} × {v1}").format(v0=option['width'], v1=option['height']) if option.get("width") and option.get("height") else tr(option.get("label", "Unknown size"))
            entry = QListWidgetItem(tr("{v0}\n{v1}").format(v0=size, v1=language))
            entry.setToolTip(option["file_path"])
            entry.setData(Qt.ItemDataRole.UserRole, option["file_path"])
            entry.setData(Qt.ItemDataRole.UserRole + 1, code)
            entry.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            entry.setIcon(loading_icon())
            self.list.addItem(entry)
            self.entries[option["file_path"]] = entry
        left.addWidget(self.list, 1)
        body.addLayout(left, 3)
        right = QVBoxLayout()
        self.preview = QLabel(tr("Select an image to preview it at full resolution"))
        self.preview.setObjectName("artworkPreview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setWordWrap(True)
        self.preview.setMinimumSize(320, 340)
        right.addWidget(self.preview, 1)
        self.info = QLabel()
        self.info.setObjectName("hint")
        self.info.setWordWrap(True)
        right.addWidget(self.info)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Use this image"))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        right.addWidget(self.buttons)
        body.addLayout(right, 2)
        layout.addLayout(body, 1)
        self.list.currentRowChanged.connect(self.preview_row)
        self.list.itemDoubleClicked.connect(self.accept_double_click)
        for option in self.options:
            self.request_thumbnail(option["file_path"])
        first = next((row for row in range(self.list.count()) if not self.list.item(row).isHidden()), -1)
        if first >= 0:
            self.list.setCurrentRow(first)

    def apply_filter(self):
        code = self.language.currentData()
        for row in range(self.list.count()):
            entry = self.list.item(row)
            entry.setHidden(bool(code) and entry.data(Qt.ItemDataRole.UserRole + 1) != code)
        if self.list.currentItem() is None or self.list.currentItem().isHidden():
            first = next((row for row in range(self.list.count()) if not self.list.item(row).isHidden()), -1)
            self.list.setCurrentRow(first)

    def request_thumbnail(self, path):
        if path in self.thumbnail_requests:
            return
        self.thumbnail_requests.add(path)
        worker = Worker(lambda: self.fetch_thumbnail(path), self.key)
        worker.signals.finished.connect(self.thumbnail_loaded)
        worker.start()

    def client_for(self, path):
        return self.tvmaze if self.sources.get(path) == "tvmaze" else self.client

    def fetch_thumbnail(self, path):
        try:
            return path, self.client_for(path).thumbnail(path, "w342")
        except Exception:
            return path, None

    @Slot(object)
    def thumbnail_loaded(self, result):
        path, data = result
        pixmap = QPixmap()
        if not self.alive or not data or not pixmap.loadFromData(data):
            self.thumbnail_requests.discard(path)
            return
        entry = self.entries.get(path)
        if entry is not None:
            entry.setIcon(tile_icon(pixmap))

    def preview_row(self, row):
        entry = self.list.item(row) if 0 <= row < self.list.count() else None
        if entry is None:
            return
        path = entry.data(Qt.ItemDataRole.UserRole)
        self.current_path = path
        self.selection = None
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.preview.setPixmap(QPixmap())
        self.preview.setText(tr("Downloading the full-resolution image…"))
        self.info.setText("")
        self.worker = Worker(lambda: self.fetch_full(path), self.key)
        self.worker.signals.finished.connect(self.preview_loaded)
        self.worker.start()

    def fetch_full(self, path):
        client = self.client_for(path)
        try:
            data, image_type = client.artwork(path)
            return path, data, image_type, ""
        except Exception as error:
            return path, None, "", client.redact(error)

    @Slot(object)
    def preview_loaded(self, result):
        path, data, image_type, error = result
        if path != self.current_path:
            return
        self.worker = None
        if not self.alive:
            return
        pixmap = QPixmap()
        if error or not data:
            self.preview.setText(tr("Preview unavailable"))
            self.info.setText(tr(error))
            return
        if not pixmap.loadFromData(data):
            self.preview.setText(tr("Could not decode image"))
            return
        self.selection = (data, image_type)
        self.selection_source = self.sources.get(path) or self.client.source
        self.preview.setPixmap(pixmap.scaled(340, 340, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        language = tr(LANGUAGE_NAMES.get(self.list.currentItem().data(Qt.ItemDataRole.UserRole + 1), "no language"))
        self.info.setText(tr("{v0} × {v1} pixels · {v2}. Images are embedded at this size.").format(v0=pixmap.width(), v1=pixmap.height(), v2=language))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)

    def accept_double_click(self, entry):
        if self.selection is not None and entry.data(Qt.ItemDataRole.UserRole) == self.current_path:
            self.accept()

    def done(self, result):
        self.alive = False
        super().done(result)


def release_notes():
    try:
        changelog = Path(__file__).with_name("CHANGELOG.md").read_text(encoding="utf-8")
        _, marker, notes = changelog.partition(f"## {__version__}\n")
        return notes.split("\n## ", 1)[0].strip() if marker else "Release notes unavailable."
    except OSError:
        return "Release notes unavailable."


def disclaimer_text():
    return tr("MediaFlo is provided on a best-effort basis, with no warranty. It can rename, retag, and move files, and metadata sources can be wrong. Back up your media before applying changes. The authors accept zero liability for lost, damaged, or incorrectly named files, wrong metadata, or any other loss from using this app.")


class WelcomeDialog(QDialog):
    """First-run welcome: the disclaimer and optional TMDB and TheTVDB keys in one window."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        close_only(self)
        self.settings = settings
        self.setWindowTitle(tr("Welcome to MediaFlo"))
        self.setMinimumWidth(580)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        heading = QLabel(tr("Welcome to MediaFlo"))
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        disclaimer = QLabel(disclaimer_text())
        disclaimer.setWordWrap(True)
        layout.addWidget(disclaimer)
        keys = QGroupBox(tr("Metadata keys"))
        keys_layout = QVBoxLayout(keys)
        keys_layout.setSpacing(10)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        keys_layout.addLayout(form)
        self.tmdb_key = QLineEdit(keystore.load_key(settings))
        self.tmdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tmdb_key.setPlaceholderText(tr("Enter your TMDB API key"))
        self.tmdb_key.setMinimumHeight(32)
        form.addRow(tr("TMDB API key"), self.tmdb_key)
        self.tvdb_key = QLineEdit(keystore.load_key(settings, "tvdb"))
        self.tvdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tvdb_key.setPlaceholderText(tr("Enter your TheTVDB API key"))
        self.tvdb_key.setMinimumHeight(32)
        form.addRow(tr("TheTVDB API key"), self.tvdb_key)
        hint = QLabel(tr("A TMDB or TheTVDB key is needed to search movies; add one or both. TVMaze searches TV without a key. You can change these later in Settings → Metadata."))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        keys_layout.addWidget(hint)
        layout.addWidget(keys)
        buttons = QDialogButtonBox()
        start = buttons.addButton(tr("Get started"), QDialogButtonBox.ButtonRole.AcceptRole)
        start.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        self.adjustSize()

    def accept(self):
        """Save any keys that were entered. Empty fields leave a saved key alone."""
        for field, source in ((self.tmdb_key, "tmdb"), (self.tvdb_key, "tvdb")):
            if field.text().strip():
                keystore.save_key(self.settings, field.text().strip(), source)
        super().accept()


def show_welcome_once(parent, settings):
    """Show the welcome window on the first run only. Returns True if it was shown."""
    if settings.value("legal/disclaimer_accepted", False, type=bool):
        return False
    dialog = WelcomeDialog(settings, parent)
    dialog.exec()
    dialog.deleteLater()
    settings.setValue("legal/disclaimer_accepted", True)
    settings.setValue("setup/key_notice_shown", True)
    return True


def natural_filename_key(name):
    return tuple((1, int(part)) if part.isdecimal() else (0, part.casefold()) for part in re.split(r"(\d+)", name))


class FileOrderControls(QWidget):
    sortRequested = Signal(str)
    moveRequested = Signal(int)

    def __init__(self, new_label="New name"):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(tr("Sort:")))
        self.sort_order = QComboBox()
        for label, value in (("Original name: A–Z", "original_asc"), ("Original name: Z–A", "original_desc"),
                             (tr("{v0}: A–Z").format(v0=new_label), "new_asc"), (tr("{v0}: Z–A").format(v0=new_label), "new_desc"), ("Original queue order", "queue")):
            self.sort_order.addItem(tr(label), value)
        layout.addWidget(self.sort_order)
        sort_button = QPushButton(tr("Sort files"))
        sort_button.clicked.connect(lambda: self.sortRequested.emit(self.sort_order.currentData()))
        layout.addWidget(sort_button)
        layout.addStretch()
        move_up = QPushButton(tr("Move up"))
        move_up.clicked.connect(lambda: self.moveRequested.emit(-1))
        layout.addWidget(move_up)
        move_down = QPushButton(tr("Move down"))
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
        self.setWindowTitle(tr("Batch rename files"))
        self.resize(820, 570)
        layout = QVBoxLayout(self)
        heading = QLabel(tr("Rename checked files"))
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        hint = QLabel(tr("Files are numbered in the order shown. Names exclude the extension; original extensions are kept. Metadata is not changed."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.pattern = QLineEdit()
        series = next((item.query for item in self.items if item.kind == "tv" and item.query), "Firefly")
        self.pattern.setPlaceholderText(tr("Example: {v0} - S01E<Inc Nr:01>").format(v0=series))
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
            counters.addWidget(QLabel(tr(label)))
            counters.addWidget(control)
        counter_button = QPushButton(tr("Insert counter"))
        counter_button.clicked.connect(self.insert_counter)
        counters.addWidget(counter_button)
        original_button = QPushButton(tr("Insert original name"))
        original_button.clicked.connect(lambda: self.pattern.insert("<Original>"))
        counters.addWidget(original_button)
        counters.addStretch()
        layout.addLayout(counters)
        counter_hint = QLabel(tr("The inserted counter contains its start and padding; Step controls how much it increases per file."))
        counter_hint.setObjectName("hint")
        counter_hint.setWordWrap(True)
        layout.addWidget(counter_hint)
        self.include_subtitles = include_subtitles
        subtitle_note = QLabel("Matching subtitles: " + ("renamed with each video, using your subtitle settings."
                                                         if include_subtitles else "left unchanged; turn subtitle renaming on in the main window."))
        subtitle_note.setObjectName("hint")
        subtitle_note.setWordWrap(True)
        layout.addWidget(subtitle_note)
        self.order_controls = FileOrderControls()
        self.order_controls.sortRequested.connect(self.sort_files)
        self.order_controls.moveRequested.connect(self.move_selected)
        layout.addWidget(self.order_controls)
        order_hint = QLabel(tr("Drag rows or use Move up/down to change their order. New-name sorting uses the current preview; counters then update."))
        order_hint.setObjectName("hint")
        order_hint.setWordWrap(True)
        layout.addWidget(order_hint)
        self.preview = ReorderableTable(3)
        self.preview.rowMoveRequested.connect(self.move_row)
        self.preview.setHorizontalHeaderLabels([tr("Original"), tr("New name"), tr("Subtitles")])
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.preview, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Rename files"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.pattern.textChanged.connect(self.update_preview)
        self.step.valueChanged.connect(self.update_preview)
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
                self.message.setText(tr("Enter a valid pattern before sorting by new name."))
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
            self.plan = rename_plan(self.items, self.pattern.text(), self.step.value(), self.include_subtitles, self.options, self.peers)
        except (ValueError, OSError) as error:
            self.message.setText(str(error))
        else:
            subtitle_names = [", ".join(tr("{v0} → {v1}").format(v0=old.name, v1=new.name) for old, new in entry.subtitles) or "None" for entry in self.plan]
            self.message.setText(plural(len(self.plan), "Previewing {v0} checked file. No files have been changed yet.", "Previewing {v0} checked files. No files have been changed yet.").format(v0=len(self.plan)))
        self.preview.setRowCount(0)
        self.preview.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            self.preview.setVerticalHeaderItem(row, QTableWidgetItem(str(row + 1)))
            for column, text in enumerate((tr("≡  {v0}").format(v0=item.path.name), names[row], subtitle_names[row])):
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
        if QMessageBox.question(self, tr("Rename files"), plural(len(self.plan), "Rename {v0} checked file and the subtitles shown in the preview? Metadata will not be changed.", "Rename {v0} checked files and the subtitles shown in the preview? Metadata will not be changed.").format(v0=len(self.plan)),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            super().accept()


class SettingsDialog(QDialog):
    def __init__(self, settings, appearance, options, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("MediaFlo settings"))
        self.resize(650, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        heading = QLabel(tr("Settings"))
        heading.setObjectName("appTitle")
        layout.addWidget(heading)
        intro = QLabel(tr("Customize how MediaFlo looks and handles your files."))
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("settingsTabs")
        self.tabs.tabBar().setVisible(False)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setFixedWidth(170)
        body.addWidget(self.nav)
        body.addWidget(self.tabs, 1)
        layout.addLayout(body, 1)

        appearance_page = QWidget()
        appearance_layout = QVBoxLayout(appearance_page)
        appearance_group = QGroupBox(tr("Theme"))
        appearance_form = QFormLayout(appearance_group)
        self.appearance = QComboBox()
        for label, mode in (("Follow system", "system"), ("Light", "light"), ("Dark", "dark")):
            self.appearance.addItem(tr(label), mode)
        self.appearance.setCurrentIndex(self.appearance.findData(appearance))
        appearance_form.addRow(tr("Appearance"), self.appearance)
        self.interface_language = QComboBox()
        for label, value in ((tr("Follow the system"), "system"), ("English", "en"), ("Français", "fr")):
            self.interface_language.addItem(label, value)
        self.interface_language.setCurrentIndex(max(0, self.interface_language.findData(settings.value("appearance/language", "system", type=str))))
        appearance_form.addRow(tr("Interface language"), self.interface_language)
        language_note = QLabel(tr("MediaFlo restarts its menus and messages in the chosen language the next time you open it."))
        language_note.setObjectName("hint")
        language_note.setWordWrap(True)
        appearance_form.addRow(language_note)
        appearance_hint = QLabel(tr("System follows your desktop theme. On Omarchy, MediaFlo also follows the active color palette."))
        appearance_hint.setObjectName("hint")
        appearance_hint.setWordWrap(True)
        appearance_form.addRow(appearance_hint)
        appearance_layout.addWidget(appearance_group)
        session_group = QGroupBox(tr("File list"))
        session_layout = QVBoxLayout(session_group)
        self.restore_queue = QCheckBox(tr("Restore the file list when MediaFlo starts"))
        self.restore_queue.setChecked(settings.value("session/restore_queue", True, type=bool))
        session_layout.addWidget(self.restore_queue)
        session_hint = QLabel(tr("Files, matches, and edits are kept when MediaFlo closes. Files that were moved or deleted are left out."))
        session_hint.setObjectName("hint")
        session_hint.setWordWrap(True)
        session_layout.addWidget(session_hint)
        self.remove_finished = QCheckBox(tr("Remove files from the list once they are applied without problems"))
        self.remove_finished.setChecked(settings.value("queue/remove_finished", True, type=bool))
        self.remove_finished.setToolTip(tr("Files with warnings or failures stay in the list. Undo adds files back."))
        session_layout.addWidget(self.remove_finished)
        appearance_layout.addWidget(session_group)
        appearance_layout.addStretch()
        self.tabs.addTab(appearance_page, tr("Appearance"))


        self.output_page = QWidget()
        output_layout = QVBoxLayout(self.output_page)
        output_group = QGroupBox(tr("Save location"))
        output_group_layout = QVBoxLayout(output_group)
        output_row = QHBoxLayout()
        self.output_directory = QLineEdit(settings.value("output/directory", "", type=str))
        self.output_directory.setPlaceholderText(tr("Original folder (default)"))
        output_row.addWidget(self.output_directory, 1)
        browse_output = QPushButton(tr("Browse…"))
        browse_output.clicked.connect(self.browse_output_directory)
        output_row.addWidget(browse_output)
        output_group_layout.addLayout(output_row)
        self.organize_tv = QCheckBox(tr("Organize TV into show and season folders"))
        self.organize_tv.setChecked(settings.value("output/organize_tv", False, type=bool))
        output_group_layout.addWidget(self.organize_tv)
        self.write_nfo = QCheckBox(tr("Write .nfo files for Kodi, Plex, and Jellyfin"))
        self.write_nfo.setChecked(settings.value("output/write_nfo", False, type=bool))
        self.write_nfo.setToolTip(tr("Writes a small XML file beside each applied video with its title, plot, and TMDB or TheTVDB ID. Off by default."))
        output_group_layout.addWidget(self.write_nfo)
        self.write_in_place = QCheckBox(tr("Write tags without copying the video when possible"))
        self.write_in_place.setChecked(settings.value("output/write_in_place", True, type=bool))
        self.write_in_place.setToolTip(tr("Faster, and needs no extra disk space. MediaFlo backs up the part of the file it changes while writing. Files that are renamed are moved afterwards; moving to another drive copies the tagged file."))
        output_group_layout.addWidget(self.write_in_place)
        self.write_posters = QCheckBox(tr("Save show and season posters (Poster, Season 01, …)"))
        self.write_posters.setChecked(settings.value("output/write_posters", False, type=bool))
        self.write_posters.setToolTip(tr("Saves posters in the show folder when it is known: when TV is organized, or when the episode is in a Season folder. Existing posters are kept unless you choose one in the Artwork tab."))
        output_group_layout.addWidget(self.write_posters)
        output_hint = QLabel(tr("Matched TV: Show Name (Year) / Season 01. If the year is unknown, the show folder has no year. Movies go directly in the save location. Leave the location blank to save beside the original; organizing TV requires a save location. Batch rename stays in the original folder."))
        output_hint.setWordWrap(True)
        output_hint.setObjectName("hint")
        output_group_layout.addWidget(output_hint)
        output_layout.addWidget(output_group)
        output_layout.addStretch()
        self.tabs.addTab(self.output_page, tr("Save location"))

        filenames_page = QWidget()
        self.filenames_page = filenames_page
        filenames_layout = QVBoxLayout(filenames_page)
        filenames_group = QGroupBox(tr("Release tags"))
        filenames_group_layout = QVBoxLayout(filenames_group)
        self.keep_release_tags = QCheckBox(tr("Keep release tags such as 1080p, 4K, or pt1 in new filenames"))
        self.keep_release_tags.setChecked(settings.value("filenames/keep_release_tags", True, type=bool))
        filenames_group_layout.addWidget(self.keep_release_tags)
        filenames_hint = QLabel(tr("Tags are left out of the title search either way. When kept, they follow the title, for example Dune (2021).1080p.mp4."))
        filenames_hint.setObjectName("hint")
        filenames_hint.setWordWrap(True)
        filenames_group_layout.addWidget(filenames_hint)
        template_group = QGroupBox(tr("Name templates"))
        template_form = QFormLayout(template_group)
        self.movie_template = QLineEdit(settings.value("naming/movie_template", DEFAULT_TEMPLATES["movie"], type=str))
        self.tv_template = QLineEdit(settings.value("naming/tv_template", DEFAULT_TEMPLATES["tv"], type=str))
        self.movie_template.setPlaceholderText(DEFAULT_TEMPLATES["movie"])
        self.tv_template.setPlaceholderText(DEFAULT_TEMPLATES["tv"])
        template_form.addRow(tr("Movies"), self.movie_template)
        template_form.addRow(tr("TV episodes"), self.tv_template)
        template_hint = QLabel(tr("Fields: {title}, {year}, {series}, {season}, {episode}. Use {season:02d} for two digits. Leave a box empty for the default."))
        template_hint.setObjectName("hint")
        template_hint.setWordWrap(True)
        template_form.addRow(template_hint)
        filenames_layout.addWidget(template_group)
        filenames_layout.addWidget(filenames_group)
        filenames_layout.addStretch()
        self.tabs.addTab(filenames_page, tr("Filenames"))

        self.subtitle_page = QWidget()
        subtitle_layout = QVBoxLayout(self.subtitle_page)
        subtitle_group = QGroupBox(tr("Subtitle renaming"))
        subtitle_group_layout = QVBoxLayout(subtitle_group)
        description = QLabel(tr("Subtitle files are renamed, not tagged. CC and SDH are normalized to .cc after the language code."))
        description.setWordWrap(True)
        subtitle_group_layout.addWidget(description)
        form = QFormLayout()
        self.default_language = QLineEdit(options.default_language)
        self.default_language.setPlaceholderText(tr("None (require a language in each filename)"))
        self.default_language.setToolTip(tr("Optional two- or three-letter language code, such as en or fr, for filenames without one."))
        form.addRow(tr("Default language"), self.default_language)
        subtitle_group_layout.addLayout(form)
        self.rename_standard = QCheckBox(tr("Rename regular subtitles"))
        self.rename_standard.setChecked(options.rename_standard)
        subtitle_group_layout.addWidget(self.rename_standard)
        self.rename_captions = QCheckBox(tr("Rename CC / SDH captions"))
        self.rename_captions.setChecked(options.rename_captions)
        subtitle_group_layout.addWidget(self.rename_captions)
        hint = QLabel(tr("Without a default language, a subtitle missing its language prevents that video from being changed. You can also turn off subtitle renaming for the batch."))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        subtitle_group_layout.addWidget(hint)
        subtitle_layout.addWidget(subtitle_group)
        subtitle_layout.addStretch()
        self.tabs.addTab(self.subtitle_page, tr("Subtitles"))

        artwork_page = QWidget()
        artwork_layout = QVBoxLayout(artwork_page)
        artwork_group = QGroupBox(tr("Sidecar artwork"))
        artwork_group_layout = QVBoxLayout(artwork_group)
        artwork_description = QLabel(tr("When sidecar artwork is enabled, an existing image with the same destination name is replaced."))
        artwork_description.setWordWrap(True)
        artwork_group_layout.addWidget(artwork_description)
        self.warn_overwrite = QCheckBox(tr("Warn before overwriting existing artwork sidecars"))
        self.warn_overwrite.setChecked(settings.value("artwork/warn_overwrite", True, type=bool))
        artwork_group_layout.addWidget(self.warn_overwrite)
        artwork_layout.addWidget(artwork_group)
        artwork_layout.addStretch()
        self.tabs.addTab(artwork_page, tr("Artwork"))

        metadata_page = QWidget()
        metadata_layout = QVBoxLayout(metadata_page)
        source_group = QGroupBox(tr("Metadata sources"))
        source_form = QFormLayout(source_group)
        self.metadata_source = QComboBox()
        for label, value in (("TMDB (movies and TV)", "tmdb"), ("TVMaze (TV only, no key needed)", "tvmaze"),
                             ("TheTVDB (movies and TV, needs a key)", "tvdb")):
            self.metadata_source.addItem(tr(label), value)
        self.metadata_source.setCurrentIndex(self.metadata_source.findData(settings.value("metadata/source", "tmdb", type=str)))
        source_form.addRow(tr("Preferred source"), self.metadata_source)
        self.match_episodes = QComboBox()
        self.match_episodes.addItem(tr("Season and episode number"), "number")
        self.match_episodes.addItem(tr("Episode title (TMDB only)"), "title")
        self.match_episodes.setCurrentIndex(self.match_episodes.findData(settings.value("metadata/match_episodes", "number", type=str)))
        source_form.addRow(tr("Match episodes by"), self.match_episodes)
        source_hint = QLabel(tr("Every source with a key is searched, and TVMaze is always included. The preferred source is listed first and wins ties. TMDB can also find an episode from its title; the others match by season and episode number."))
        source_hint.setObjectName("hint")
        source_hint.setWordWrap(True)
        source_form.addRow(source_hint)
        metadata_layout.addWidget(source_group)
        language_group = QGroupBox(tr("Languages"))
        language_form = QFormLayout()
        language_form.setVerticalSpacing(12)
        language_form.setHorizontalSpacing(14)
        self.metadata_language = QComboBox()
        self.metadata_language.setMinimumHeight(34)
        for code, name in LANGUAGES:
            self.metadata_language.addItem(tr(name), code)
        self.metadata_language.setCurrentIndex(max(0, self.metadata_language.findData(settings.value("metadata/language", "en", type=str))))
        language_form.addRow(tr("Titles and episode details"), self.metadata_language)
        self.metadata_country = QComboBox()
        self.metadata_country.setMinimumHeight(34)
        for code, name in COUNTRIES:
            self.metadata_country.addItem(tr(name), code)
        self.metadata_country.setCurrentIndex(max(0, self.metadata_country.findData(settings.value("metadata/country", "US", type=str))))
        language_form.addRow(tr("Country"), self.metadata_country)
        self.artwork_language = QComboBox()
        self.artwork_language.setMinimumHeight(34)
        self.artwork_language.addItem(tr("Any language"), "")
        for code, name in LANGUAGES:
            self.artwork_language.addItem(tr(name), code)
        self.artwork_language.setCurrentIndex(max(0, self.artwork_language.findData(settings.value("artwork/language", "en", type=str))))
        language_form.addRow(tr("Artwork"), self.artwork_language)
        language_hint = QLabel(tr("Artwork in the chosen language is preferred, then images without a language, then the rest; within each group the largest image wins. Country affects TMDB only; TVMaze and TheTVDB do not offer languages or countries."))
        language_hint.setObjectName("hint")
        language_hint.setWordWrap(True)
        language_group_layout = QVBoxLayout(language_group)
        language_group_layout.addLayout(language_form)
        language_group_layout.addWidget(language_hint)
        metadata_layout.addWidget(language_group)
        tmdb_group = QGroupBox(tr("TMDB"))
        tmdb_form = QFormLayout(tmdb_group)
        self.tmdb_key = QLineEdit(keystore.load_key(settings))
        self.tmdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tmdb_key.setPlaceholderText(tr("Enter your TMDB API key"))
        tmdb_form.addRow(tr("API key"), self.tmdb_key)
        key_hint = QLabel(tr("Use your API key, not the API Read Access Token. The key is stored in the {v0}.").format(v0=keystore.storage_name()))
        key_hint.setObjectName("hint")
        key_hint.setWordWrap(True)
        tmdb_form.addRow(key_hint)
        metadata_layout.addWidget(tmdb_group)
        tvdb_group = QGroupBox(tr("TheTVDB"))
        tvdb_form = QFormLayout(tvdb_group)
        self.tvdb_key = QLineEdit(keystore.load_key(settings, "tvdb"))
        self.tvdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tvdb_key.setPlaceholderText(tr("Enter your TheTVDB API key"))
        tvdb_form.addRow(tr("API key"), self.tvdb_key)
        tvdb_hint = QLabel(tr("Create a project key at thetvdb.com. It is stored in the {v0}.").format(v0=keystore.storage_name()))
        tvdb_hint.setObjectName("hint")
        tvdb_hint.setWordWrap(True)
        tvdb_form.addRow(tvdb_hint)
        metadata_layout.addWidget(tvdb_group)
        metadata_layout.addStretch()
        metadata_scroll = QScrollArea()
        metadata_scroll.setWidgetResizable(True)
        metadata_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        metadata_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        metadata_scroll.setWidget(metadata_page)
        self.tabs.addTab(metadata_scroll, tr("Metadata"))


        about_page = QWidget()
        about_layout = QVBoxLayout(about_page)
        about_group = QGroupBox(tr("About MediaFlo"))
        about_group_layout = QVBoxLayout(about_group)
        version = QLabel(tr("MediaFlo {v0}").format(v0=__version__))
        version.setObjectName("sectionTitle")
        about_group_layout.addWidget(version)
        self.check_updates_on_start = QCheckBox(tr("Check for updates when MediaFlo starts"))
        self.check_updates_on_start.setChecked(settings.value("updates/check_on_start", True, type=bool))
        about_group_layout.addWidget(self.check_updates_on_start)
        check_now = QPushButton(tr("Check for updates now"))
        check_now.setToolTip(tr("Look for a newer MediaFlo release on GitHub."))
        check_now.clicked.connect(lambda: self.parent().start_update_check(manual=True) if hasattr(self.parent(), "start_update_check") else None)
        about_group_layout.addWidget(check_now, 0, Qt.AlignmentFlag.AlignLeft)
        about_group_layout.addWidget(QLabel(tr("What's new")))
        notes = QTextEdit()
        notes.setReadOnly(True)
        notes.setMaximumHeight(160)
        notes.setPlainText(release_notes())
        about_group_layout.addWidget(notes)
        attribution = QLabel(tr("Metadata and artwork provided by TMDB, TheTVDB, and TVMaze, depending on the sources you enable. This product uses the TMDB API but is not endorsed or certified by TMDB. TheTVDB and TVMaze are not endorsed by this product.\n\nMedia properties use FFprobe from the FFmpeg project, distributed under the GNU LGPL version 3. See the bundled third-party notices for source and license details."))
        attribution.setObjectName("attribution")
        attribution.setWordWrap(True)
        attribution.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        about_group_layout.addWidget(attribution)
        disclaimer = QLabel(disclaimer_text())
        disclaimer.setObjectName("attribution")
        disclaimer.setWordWrap(True)
        disclaimer.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        about_group_layout.addWidget(disclaimer)
        about_layout.addWidget(about_group)
        about_layout.addStretch()
        about_scroll = QScrollArea()
        about_scroll.setWidgetResizable(True)
        about_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        about_scroll.setWidget(about_page)
        self.tabs.addTab(about_scroll, tr("About"))

        for index in range(self.tabs.count()):
            self.nav.addItem(QListWidgetItem(self.tabs.tabText(index)))
            self.nav.item(index).setSizeHint(QSize(160, 36))
        self.nav.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.nav.setCurrentRow(0)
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
            QMessageBox.warning(self, tr("Invalid save location"), tr("Choose an existing folder using an absolute path. A save location is required to organize TV folders."))
            return
        value = self.default_language.text().strip()
        if value and not subtitle_language(value):
            self.tabs.setCurrentWidget(self.subtitle_page)
            self.default_language.setFocus()
            QMessageBox.warning(self, tr("Invalid language"), tr("Enter a two- or three-letter language code, such as en or fr, or leave it blank."))
            return
        for box, kind, page in ((self.movie_template, "movie", self.filenames_page), (self.tv_template, "tv", self.filenames_page)):
            template = box.text().strip() or DEFAULT_TEMPLATES[kind]
            problem = template_error(template, kind)
            if problem:
                self.tabs.setCurrentWidget(page)
                box.setFocus()
                QMessageBox.warning(self, tr("Invalid name template"), problem)
                return
        super().accept()

    def browse_output_directory(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Choose save location"), self.output_directory.text().strip())
        if directory:
            self.output_directory.setText(directory)

    def options(self):
        return SubtitleOptions(subtitle_language(self.default_language.text()),
                               self.rename_standard.isChecked(), self.rename_captions.isChecked())


CONFIDENCE_LABELS = {"exact": "Exact title", "close": "Similar title", "weak": "Different title"}
CONFIDENCE_REASONS = {
    "exact": "The title matches the filename.",
    "close": "The title is similar to the filename. Check it before applying.",
    "weak": "The title differs from the filename. Check it before applying.",
}


def confidence_label(confidence):
    return tr(CONFIDENCE_LABELS[confidence])


def confidence_reason(confidence):
    return tr(CONFIDENCE_REASONS[confidence])


class MatchReviewDialog(QDialog):
    """Pick a match for each file from every available source; nothing is downloaded until the choices are accepted."""

    def __init__(self, rows, keys, parent=None, languages=("en", "en", "US")):
        super().__init__(parent)
        self.setWindowTitle(tr("Choose matches"))
        self.languages = languages
        self.resize(1040, 660)
        self.rows = [(item, list(candidates)) for item, candidates in rows]
        self.keys = dict(keys)
        self.choices = [candidates[0] if candidates else None for _, candidates in self.rows]
        self.pixmaps = {}
        self.requested = set()
        self.alive = True
        layout = QVBoxLayout(self)
        heading = QLabel(plural(len(self.rows), "Choose matches for {v0} file", "Choose matches for {v0} files").format(v0=len(self.rows)))
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        sources = ", ".join(SOURCE_NAMES[source] for source in self.keys)
        hint = QLabel(tr("Results from {v0}. Pick one for each file, or leave it unchanged. Nothing is written until you apply the files.").format(v0=sources))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        body = QHBoxLayout()
        body.setSpacing(16)
        left = QVBoxLayout()
        self.files = QListWidget()
        self.files.setObjectName("matchFiles")
        self.files.setMinimumWidth(260)
        left.addWidget(self.files, 1)
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Search another title…"))
        self.search_edit.returnPressed.connect(self.search_title)
        self.search_button = QPushButton(tr("Search"))
        self.search_button.clicked.connect(self.search_title)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.search_button)
        left.addLayout(search_row)
        body.addLayout(left, 3)
        self.candidates = QListWidget()
        self.candidates.setObjectName("matchCandidates")
        self.candidates.setIconSize(QSize(60, 90))
        self.candidates.setSpacing(4)
        body.addWidget(self.candidates, 4)
        detail = QVBoxLayout()
        detail.setSpacing(6)
        self.poster = QLabel(tr("No poster"))
        self.poster.setObjectName("artworkPreview")
        self.poster.setFixedSize(150, 225)
        self.poster.setAlignment(Qt.AlignmentFlag.AlignCenter)
        detail.addWidget(self.poster, 0, Qt.AlignmentFlag.AlignHCenter)
        self.detail_title = QLabel()
        self.detail_title.setObjectName("sectionTitle")
        self.detail_title.setWordWrap(True)
        detail.addWidget(self.detail_title)
        self.detail_meta = QLabel()
        self.detail_meta.setObjectName("hint")
        self.detail_meta.setWordWrap(True)
        detail.addWidget(self.detail_meta)
        self.detail_reason = QLabel()
        self.detail_reason.setWordWrap(True)
        detail.addWidget(self.detail_reason)
        self.overview = QLabel()
        self.overview.setWordWrap(True)
        self.overview.setAlignment(Qt.AlignmentFlag.AlignTop)
        overview_scroll = QScrollArea()
        overview_scroll.setWidgetResizable(True)
        overview_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        overview_scroll.setWidget(self.overview)
        detail.addWidget(overview_scroll, 1)
        body.addLayout(detail, 3)
        layout.addLayout(body, 1)
        actions = QHBoxLayout()
        top = QPushButton(tr("Use top suggestions"))
        top.setToolTip(tr("Choose the first suggestion for every file that has one."))
        top.clicked.connect(self.use_top_suggestions)
        leave = QPushButton(tr("Leave all unchanged"))
        leave.clicked.connect(self.leave_all_unchanged)
        actions.addWidget(top)
        actions.addWidget(leave)
        actions.addStretch()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        actions.addWidget(self.buttons)
        layout.addLayout(actions)
        for row in range(len(self.rows)):
            self.files.addItem(QListWidgetItem())
            self.files.item(row).setSizeHint(QSize(0, 52))
            self.update_file_row(row)
        self.files.currentRowChanged.connect(self.show_candidates)
        self.candidates.currentRowChanged.connect(self.choose)
        self.update_summary()
        if self.rows:
            self.files.setCurrentRow(0)

    def client(self, source):
        return make_client(source, self.keys.get(source, ""), *self.languages)

    def file_label(self, row):
        item, candidates = self.rows[row]
        choice = self.choices[row]
        if choice is not None:
            outcome = tr("{v0} ({v1}) · {v2}").format(v0=choice.title, v1=choice.year or 'year unknown', v2=SOURCE_NAMES[choice.source])
        else:
            outcome = "Leave unchanged" if candidates else "No match found"
        return tr("{v0}\n→ {v1}").format(v0=item.path.name, v1=outcome)

    def update_file_row(self, row):
        self.files.item(row).setText(self.file_label(row))

    def show_candidates(self, row):
        self.candidates.blockSignals(True)
        self.candidates.clear()
        if 0 <= row < len(self.rows):
            _, candidates = self.rows[row]
            leave = QListWidgetItem("Leave unchanged")
            leave.setData(Qt.ItemDataRole.UserRole, None)
            leave.setSizeHint(QSize(0, 34))
            self.candidates.addItem(leave)
            for candidate in candidates:
                entry = QListWidgetItem(tr("{v0} ({v1})\n{v2} · {v3}").format(v0=candidate.title, v1=candidate.year or 'year unknown', v2=SOURCE_NAMES[candidate.source], v3=confidence_label(candidate.confidence)))
                entry.setToolTip(candidate.result.get("overview") or "No overview available.")
                poster = candidate.result.get("poster_path")
                key = (candidate.source, poster) if poster else None
                entry.setData(Qt.ItemDataRole.UserRole, key)
                entry.setSizeHint(QSize(0, 100))
                if key in self.pixmaps:
                    entry.setIcon(QIcon(self.pixmaps[key]))
                elif key:
                    self.request_thumbnail(*key)
                self.candidates.addItem(entry)
            choice = self.choices[row]
            self.candidates.setCurrentRow(0 if choice is None else candidates.index(choice) + 1)
        self.candidates.blockSignals(False)
        self.show_detail(row)

    @staticmethod
    def episode_note(candidate):
        if candidate.inferred:
            _, _, season, episode = candidate.inferred
            return tr("Episode S{v0:02d}E{v1:02d} was found from the title.").format(v0=season, v1=episode)
        return confidence_reason(candidate.confidence)

    def choose(self, index):
        row = self.files.currentRow()
        if not 0 <= row < len(self.rows) or index < 0:
            return
        candidates = self.rows[row][1]
        self.choices[row] = candidates[index - 1] if index > 0 else None
        self.update_file_row(row)
        self.show_detail(row)
        self.update_summary()

    def show_detail(self, row):
        choice = self.choices[row] if 0 <= row < len(self.rows) else None
        if choice is None:
            self.poster.setPixmap(QPixmap())
            self.poster.setText(tr("No poster"))
            self.detail_title.setText("Leave unchanged" if 0 <= row < len(self.rows) and self.rows[row][1] else "No match found")
            self.detail_meta.setText("")
            self.detail_reason.setText("This file will be left unchanged. Search for another title above." if 0 <= row < len(self.rows) and not self.rows[row][1]
                                       else "This file will be left unchanged.")
            self.overview.setText("")
            return
        self.detail_title.setText(choice.title)
        self.detail_meta.setText(tr("{v0} · {v1} {v2}").format(v0=choice.year or 'Year unknown', v1=SOURCE_NAMES[choice.source], v2=choice.result.get('id')))
        self.detail_reason.setText(self.episode_note(choice))
        self.overview.setText(choice.result.get("overview") or "No overview available.")
        poster = choice.result.get("poster_path")
        key = (choice.source, poster) if poster else None
        if key in self.pixmaps:
            self.poster.setPixmap(self.pixmaps[key].scaled(150, 225, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.poster.setPixmap(QPixmap())
            self.poster.setText("Loading poster…" if key else "No poster")
            if key:
                self.request_thumbnail(*key)

    def update_summary(self):
        count = sum(choice is not None for choice in self.choices)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(plural(count, "Match {v0} file", "Match {v0} files").format(v0=count) if count else "Match files")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(count > 0)

    def set_all(self, choices):
        self.choices = choices
        for row in range(len(self.rows)):
            self.update_file_row(row)
        self.show_candidates(self.files.currentRow())
        self.update_summary()

    def use_top_suggestions(self):
        self.set_all([candidates[0] if candidates else None for _, candidates in self.rows])

    def leave_all_unchanged(self):
        self.set_all([None for _ in self.rows])

    def search_title(self):
        row = self.files.currentRow()
        query = self.search_edit.text().strip()
        if not 0 <= row < len(self.rows) or not query:
            return
        self.search_button.setEnabled(False)
        self.detail_reason.setText(tr("Searching {v0} for “{v1}”…").format(v0=', '.join((SOURCE_NAMES[source] for source in self.keys)), v1=query))
        kind = self.rows[row][0].kind
        worker = Worker(lambda: self.run_search(row, query, kind))
        worker.signals.finished.connect(self.search_finished)
        worker.start()

    def run_search(self, row, query, kind):
        found, errors = [], []
        for index, source in enumerate(self.keys):
            client = self.client(source)
            try:
                for result in client.search(kind, query):
                    confidence = match_confidence(query, result.get("title") or result.get("name") or "")
                    found.append((index, Candidate(result, confidence, source=source)))
            except Exception as error:
                errors.append(tr("{v0}: {v1}").format(v0=SOURCE_NAMES[source], v1=client.redact(error)))
        found.sort(key=lambda pair: (CONFIDENCE_ORDER[pair[1].confidence], pair[0]))
        return row, [candidate for _, candidate in found], "; ".join(errors)

    @Slot(object)
    def search_finished(self, result):
        row, candidates, error = result
        self.search_button.setEnabled(True)
        if not self.alive or not 0 <= row < len(self.rows):
            return
        if error and not candidates:
            self.detail_reason.setText(tr("Search failed: {v0}").format(v0=error))
            return
        self.rows[row] = (self.rows[row][0], candidates)
        self.choices[row] = candidates[0] if candidates else None
        self.update_file_row(row)
        self.show_candidates(row)
        self.update_summary()

    def request_thumbnail(self, source, path):
        if (source, path) in self.requested:
            return
        self.requested.add((source, path))
        worker = Worker(lambda: self.fetch_thumbnail(source, path))
        worker.signals.finished.connect(self.thumbnail_loaded)
        worker.start()

    def fetch_thumbnail(self, source, path):
        try:
            return source, path, self.client(source).thumbnail(path, "w185")
        except Exception:
            return source, path, None

    @Slot(object)
    def thumbnail_loaded(self, result):
        source, path, data = result
        key = (source, path)
        self.requested.discard(key)
        pixmap = QPixmap()
        if not self.alive or not data or not pixmap.loadFromData(data):
            return
        self.pixmaps[key] = pixmap
        for index in range(self.candidates.count()):
            entry = self.candidates.item(index)
            if entry.data(Qt.ItemDataRole.UserRole) == key:
                entry.setIcon(QIcon(pixmap))
        row = self.files.currentRow()
        choice = self.choices[row] if 0 <= row < len(self.rows) else None
        if choice is not None and (choice.source, choice.result.get("poster_path")) == key:
            self.show_detail(row)

    def selected(self):
        return [(item, choice) for (item, _), choice in zip(self.rows, self.choices) if choice is not None]

    def done(self, result):
        self.alive = False
        super().done(result)


class BatchEditDialog(QDialog):
    """Set the same value in several files at once. Fields left blank are not changed."""

    FIELDS = ("series", "season", "genre", "network", "album", "artist", "comment")

    def __init__(self, count, labels, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Edit fields"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        heading = QLabel(plural(count, "Set fields for {v0} selected file. Blank fields are left as they are.",
                                "Set fields for {v0} selected files. Blank fields are left as they are.").format(v0=count))
        heading.setWordWrap(True)
        layout.addWidget(heading)
        form = QFormLayout()
        self.editors = {}
        for name in self.FIELDS:
            editor = QLineEdit()
            editor.setPlaceholderText(tr("Leave unchanged"))
            form.addRow(tr(labels[name]), editor)
            self.editors[name] = editor
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = buttons.addButton(tr("Set fields"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return {name: editor.text().strip() for name, editor in self.editors.items() if editor.text().strip()}

    def accept(self):
        season = self.values().get("season")
        if season is not None and not season.isdecimal():
            QMessageBox.warning(self, tr("Edit fields"), tr("Season must be a whole number."))
            self.editors["season"].setFocus()
            return
        super().accept()


class ApplyPreviewDialog(QDialog):
    """What applying will do to each checked file, shown before anything is written. `rows` holds
    (file name, change lines, error); a file with an error will not be applied."""

    def __init__(self, rows, summary, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Review changes"))
        self.resize(900, 520)
        self.rows = rows
        layout = QVBoxLayout(self)
        heading = QLabel(summary)
        heading.setObjectName("sectionTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.table = QTableWidget(len(rows), 2)
        self.table.setObjectName("applyPreview")
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setHorizontalHeaderLabels([tr("File"), tr("What will happen")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        failing = QColor(214, 69, 65, 90)
        for row, (name, changes, error) in enumerate(rows):
            text = tr("Will not be applied: {v0}").format(v0=error) if error else "\n".join(changes)
            for column, value in enumerate((name, text)):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if error:
                    cell.setBackground(failing)
                self.table.setItem(row, column, cell)
        self.table.resizeColumnToContents(0)
        self.table.resizeRowsToContents()
        layout.addWidget(self.table, 1)
        ready = sum(1 for _, _, error in rows if not error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        export = buttons.addButton(tr("Export…"), QDialogButtonBox.ButtonRole.ActionRole)
        export.clicked.connect(self.export)
        self.apply_button = buttons.addButton(plural(ready, "Apply {v0} file", "Apply {v0} files").format(v0=ready), QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setObjectName("primary")
        self.apply_button.setEnabled(ready > 0)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def export_text(self):
        """The preview as CSV, one line per change."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([tr("File"), tr("What will happen")])
        for name, changes, error in self.rows:
            for change in ([tr("Will not be applied: {v0}").format(v0=error)] if error else changes):
                writer.writerow([name, change])
        return output.getvalue()

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export the planned changes"), "MediaFlo changes.csv", tr("CSV files (*.csv)"))
        if not path:
            return
        try:
            Path(path).write_text(self.export_text(), encoding="utf-8-sig")
        except OSError as error:
            QMessageBox.warning(self, tr("Export"), tr("The changes could not be exported: {v0}").format(v0=error))


class ResultsDialog(QDialog):
    """Per-file outcomes after matching, applying, or renaming."""

    def __init__(self, title, summary, rows, parent=None):
        super().__init__(parent)
        close_only(self)
        self.setWindowTitle(tr(title))
        self.resize(780, 440)
        layout = QVBoxLayout(self)
        heading = QLabel(tr(summary))
        heading.setObjectName("sectionTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        table = QTableWidget(len(rows), 3)
        table.setObjectName("resultsTable")
        table.setHorizontalHeaderLabels([tr("File"), tr("Result"), tr("Details")])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setStretchLastSection(True)
        for row, values in enumerate(rows):
            for column, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(tr(text))
                table.setItem(row, column, cell)
        table.resizeColumnsToContents()
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)


class UndoDialog(QDialog):
    """Recent changes, newest first. Choosing one sets `selected_id`."""

    def __init__(self, batches, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Undo changes"))
        self.resize(780, 440)
        self.batch_ids = [batch["id"] for batch in reversed(batches)]
        self.selected_id = None
        layout = QVBoxLayout(self)
        heading = QLabel(tr("Recent changes, newest first. Choose one to undo; its names and tags are put back as they were."))
        heading.setObjectName("sectionTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.table = QTableWidget(len(batches), 3)
        self.table.setObjectName("undoTable")
        self.table.setHorizontalHeaderLabels([tr("When"), tr("Change"), tr("Files")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        for row, batch in enumerate(reversed(batches)):
            names = ", ".join(Path(entry["original"]).name for entry in batch["entries"])
            for column, text in enumerate([batch["time"].replace("T", " "), batch["description"], names]):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                self.table.setItem(row, column, cell)
        self.table.resizeColumnsToContents()
        self.table.selectRow(0)
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        undo_button = QPushButton(tr("Undo"))
        undo_button.clicked.connect(self.choose)
        buttons.addButton(undo_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def choose(self):
        row = self.table.currentRow()
        if row >= 0:
            self.selected_id = self.batch_ids[row]
            self.accept()


class TrackComparisonDialog(QDialog):
    """Audio and subtitle tracks for each file. Files that differ from the most common set are listed first."""

    def __init__(self, results, parent=None):
        super().__init__(parent)
        close_only(self)
        self.setWindowTitle(tr("Compare tracks"))
        self.resize(900, 500)
        self.results = results
        layout = QVBoxLayout(self)
        self.heading = QLabel()
        self.heading.setObjectName("sectionTitle")
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)
        options = QHBoxLayout()
        self.merge_files = QCheckBox(tr("Treat subtitle files like embedded tracks"))
        self.merge_files.setToolTip(tr("Count a linked subtitle file the same as an embedded subtitle track in that language."))
        self.details = QCheckBox(tr("Compare codecs and channels"))
        self.details.setToolTip(tr("Compare audio by codec and channel count as well as language, for example en AAC 2ch."))
        for box in (self.merge_files, self.details):
            box.toggled.connect(self.rebuild)
            options.addWidget(box)
        options.addStretch()
        layout.addLayout(options)
        self.table = QTableWidget(0, 4)
        self.table.setObjectName("trackTable")
        self.table.setHorizontalHeaderLabels([tr("File"), tr("Audio"), tr("Subtitles"), tr("Differences")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)
        self.rebuild()

    def rebuild(self):
        merge, details = self.merge_files.isChecked(), self.details.isChecked()
        labels = {str(path): track_labels(info, merge, details) for path, info, _ in self.results if info is not None}
        common, differences = compare_tracks(labels)
        differing = {name for name in differences if any(any(pair) for pair in differences[name].values())}
        self.heading.setText(tr("{v0} of {v1} readable files differ from the most common tracks. Most common audio: {v2}. Most common subtitles: {v3}.").format(
            v0=len(differing), v1=len(labels), v2=", ".join(sorted(common["audio"])) or tr("None"),
            v3=", ".join(sorted(common["subtitle"])) or tr("None")))
        highlight = QColor("#c98a1b")
        highlight.setAlpha(90)
        rows = sorted(self.results, key=lambda result: (result[1] is None, str(result[0]) not in differing))
        self.table.setRowCount(len(rows))
        for row, (path, info, error) in enumerate(rows):
            name = str(path)
            if info is None:
                values = [path.name, "—", "—", tr("Could not read: {v0}").format(v0=error)]
                flagged = set()
            else:
                parts = []
                for kind, label in (("audio", tr("audio")), ("subtitle", tr("subtitles"))):
                    missing, extra = differences[name][kind]
                    if missing:
                        parts.append(tr("Missing {v0}: {v1}").format(v0=label, v1=", ".join(missing)))
                    if extra:
                        parts.append(tr("Extra {v0}: {v1}").format(v0=label, v1=", ".join(extra)))
                values = [path.name, ", ".join(labels[name]["audio"]) or tr("None"), ", ".join(labels[name]["subtitle"]) or tr("None"),
                          "; ".join(parts) or tr("Matches")]
                flagged = {column for column, kind in ((1, "audio"), (2, "subtitle")) if any(differences[name][kind])}
                if flagged:
                    flagged.add(3)
            for column, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(name if column == 0 else text)
                if column in flagged:
                    cell.setBackground(highlight)
                self.table.setItem(row, column, cell)
        self.table.resizeColumnsToContents()



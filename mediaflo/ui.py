import os
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings, QStandardPaths, QThreadPool, QTimer, QUrl, Qt, Slot
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPalette, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QMenu,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from .i18n import plural, tr
from . import __version__, keystore
from .batch_rename import rename_entry
from .core import (CONFIDENCE_ORDER, DEFAULT_TEMPLATES, FIELDS, SOURCE_NAMES, SubtitleOptions, apply_item, artwork_sidecar_path, collect, fetch_candidate, find_candidates,
                   guess, proposed_filename, read_existing, subtitle_concern, subtitle_entries, subtitle_link_concern, tvmaze_still_option, describe_apply, plan_apply)
from .dialogs import (ArtworkPicker, BatchRenameDialog, MatchReviewDialog, MediaPropertiesDialog,
                      ResultsDialog, SettingsDialog, TrackComparisonDialog, UndoDialog, natural_filename_key, ApplyPreviewDialog,
                      BatchEditDialog, FrameGrabDialog)
from .properties import probe_media, read_track_languages
from .providers import make_client
from .frames import grab_frame, timestamp, video_info
from .history import History
from .posters import best_poster, existing_posters, poster_jobs, poster_options, write_poster
from .inplace import recover_interrupted
from .queue_store import QueueStore
from .updates import download, fetch_latest, is_newer
from .queue_table import DropTable
from .theme import ThemeController
from .workers import Worker


CONFIDENCE_TEXT = {"exact": "exact title", "close": "similar title", "weak": "different title"}
STATUS_COLORS = {"✓": "#2e9d5b", "⚠": "#c98a1b", "✗": "#d64541"}
LOW_CONFIDENCE = {"close", "weak"}
SUBTITLE_CONCERN_COLORS = {"yellow": QColor(242, 194, 48, 120), "orange": QColor(232, 135, 30, 120), "red": QColor(214, 69, 65, 120)}
LOW_CONFIDENCE_BACKGROUND = QColor(201, 138, 27, 90)


def display_status(status):
    """Status values are stored in English; only the text shown to the user is translated."""
    glyph = ""
    if status.startswith("Done with warning") or status.startswith("Check match"):
        glyph = "⚠ "
    elif status == "Done":
        glyph = "✓ "
    elif status.startswith(("Failed", "Match failed")):
        glyph = "✗ "
    return glyph + tr(status)


def use_candidate_identity(item, candidate):
    if candidate.inferred:
        item.query, _, item.season, item.episode = candidate.inferred
        item.kind = "tv"


def make_clients(keys, languages=("en", "en", "US")):
    return {source: make_client(source, key, *languages) for source, key in keys.items()}


def gather_candidates(clients, item, match_by_title=False):
    """Search every source for one file. Returns (item, candidates best first, error text if nothing was found)."""
    candidates, errors = [], []
    for index, (source, client) in enumerate(clients.items()):
        try:
            candidates += [(index, candidate) for candidate in find_candidates(client, item, match_by_title)]
        except Exception as error:
            errors.append(tr("{v0}: {v1}").format(v0=SOURCE_NAMES[source], v1=client.redact(error)))
    candidates.sort(key=lambda pair: (CONFIDENCE_ORDER[pair[1].confidence], pair[0]))
    ordered = [candidate for _, candidate in candidates]
    return item, ordered, "" if ordered else "; ".join(errors)


def read_image_file(filename):
    """(bytes, "jpeg" or "png") for a local image. Raises ValueError for anything else or anything over 20 MB."""
    with open(filename, "rb") as image:
        data = image.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise ValueError(tr("Artwork exceeds the 20 MB limit."))
    image_type = "jpeg" if data.startswith(b"\xff\xd8\xff") else "png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ""
    if not image_type or not QPixmap().loadFromData(data):
        raise ValueError(tr("Choose a valid JPEG or PNG image."))
    return data, image_type


def subtitle_problem_lines(entries):
    """One line per problem with linked subtitles, for tooltips: how each was linked and what its contents show."""
    lines = []
    for entry in entries:
        link = subtitle_link_concern(entry)
        if link == "orange":
            lines.append(tr("{v0}: linked by episode number only").format(v0=entry.path.name))
        elif link:
            lines.append(tr("{v0}: {v1}").format(v0=entry.path.name, v1=tr(entry.message)))
        lines.extend(tr("{v0}: {v1}").format(v0=entry.path.name, v1=message) for _, message in entry.issues)
    return lines


def linked_subtitle_labels(entries):
    """Language labels for the subtitle files linked to a video, such as "en" or "en SDH"."""
    labels = []
    for entry in entries:
        if entry.ambiguous:
            continue
        if entry.destination is None:
            code = tr("unidentified")
        else:
            tokens = Path(entry.destination.name).stem.split(".")
            code = f"{tokens[-2]} SDH" if tokens[-1] == "cc" else tokens[-1]
        labels.append(code)
    return labels

class MainWindow(QMainWindow):
    def __init__(self, check_updates=False, restore_queue=False):
        super().__init__()
        self.setWindowTitle(tr("MediaFlo {v0}").format(v0=__version__))
        self.setWindowIcon(QIcon(str(Path(__file__).with_name("assets") / "mediaflo.svg")))
        self.resize(1250, 850)
        self.settings = QSettings()
        self.theme = ThemeController(QApplication.instance(), self.settings, parent=self)
        self.pool = QThreadPool.globalInstance()
        self.items = []
        self.queue_order = []
        self.item_baselines = {}
        self.subtitle_cache = {}
        self.current = None
        self.busy = False
        self.worker = None
        self.worker_success = None
        self.last_cancelled = False
        self.editors = {}
        self.locks = {}
        self.field_notes = {}
        self.reset_buttons = {}
        self.update_worker = None
        self.update_manual = False
        self.history = History(self.history_root())
        self.keeps_queue = restore_queue
        self.poster_choices = {}
        self.queue_store = QueueStore(self.state_root() / "queue")
        self.build_ui()
        self.build_shortcuts()
        if restore_queue:
            QTimer.singleShot(0, self.restore_saved_queue)
        if check_updates and self.settings.value("updates/check_on_start", True, type=bool):
            QTimer.singleShot(3000, lambda: self.start_update_check(manual=False))
        geometry = self.settings.value("window/geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        self.refresh_key_banner()

    def build_ui(self):
        root = QWidget()
        root.setObjectName("page")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(18, 12, 18, 10)
        layout.setSpacing(10)

        header = QHBoxLayout()
        logo = QLabel()
        logo.setObjectName("appLogo")
        logo.setAccessibleName(tr("MediaFlo logo"))
        logo.setPixmap(self.windowIcon().pixmap(40, 40))
        header.addWidget(logo)
        branding = QVBoxLayout()
        branding.setSpacing(0)
        title = QLabel(tr("MediaFlo"))
        title.setObjectName("appTitle")
        subtitle = QLabel(tr("Organize your movies and TV, one review at a time."))
        subtitle.setObjectName("subtitle")
        branding.addWidget(title)
        branding.addWidget(subtitle)
        header.addLayout(branding)
        header.addStretch()
        settings_button = QPushButton(tr("Settings"))
        settings_button.setToolTip(tr("Open settings (Ctrl+,)"))
        settings_button.clicked.connect(self.configure)
        header.addWidget(settings_button)
        layout.addLayout(header)

        self.key_banner = QWidget()
        banner = QHBoxLayout(self.key_banner)
        banner.setContentsMargins(0, 0, 0, 0)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        banner.addWidget(self.banner_text, 1)
        banner_button = QPushButton(tr("Open Settings"))
        banner_button.clicked.connect(self.configure)
        banner.addWidget(banner_button)
        layout.addWidget(self.key_banner)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(10)
        self.splitter.addWidget(self.build_queue_pane())
        self.splitter.addWidget(self.build_inspector())
        self.splitter.setStretchFactor(0, 5)
        self.splitter.setStretchFactor(1, 6)
        self.splitter.setSizes([660, 540])
        splitter_state = self.settings.value("layout/split_state")
        if isinstance(splitter_state, QByteArray):
            self.splitter.restoreState(splitter_state)
        self.splitter.splitterMoved.connect(self.save_queue_splitter)
        layout.addWidget(self.splitter, 1)

        footer = QHBoxLayout()
        self.sidecar = QCheckBox(tr("Save artwork sidecar"))
        self.sidecar.setToolTip(tr("Also save the selected replacement image beside the renamed file, replacing an existing sidecar with the same name."))
        footer.addWidget(self.sidecar)
        self.move_files = QCheckBox()
        self.move_files.setChecked(self.settings.value("output/move_files", True, type=bool))
        self.move_files.toggled.connect(lambda checked: self.settings.setValue("output/move_files", checked))
        footer.addWidget(self.move_files)
        self.refresh_move_option()
        footer.addStretch()
        self.apply_count = QLabel()
        self.apply_count.setObjectName("hint")
        footer.addWidget(self.apply_count)
        self.apply_button = QPushButton(tr("Apply checked files"))
        self.apply_button.setObjectName("primary")
        self.apply_button.setToolTip(tr("Write the checked files (Ctrl+Return)"))
        self.apply_button.clicked.connect(self.apply_checked)
        footer.addWidget(self.apply_button)
        layout.addLayout(footer)
        self.setCentralWidget(root)

        self.summary_label = QLabel()
        self.summary_label.setObjectName("hint")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(220)
        self.progress.setVisible(False)
        self.cancel_button = QPushButton(tr("Cancel"))
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self.cancel_task)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.cancel_button)
        self.statusBar().addPermanentWidget(self.summary_label)
        self.update_summary()
        self.update_episode_fields()

    def build_queue_pane(self):
        pane = QWidget()
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        add_menu = QMenu(self)
        add_menu.addAction(tr("Add files…"), self.add_files).setShortcut(QKeySequence("Ctrl+O"))
        add_menu.addAction(tr("Scan folder…"), self.add_folder).setShortcut(QKeySequence("Ctrl+Shift+O"))
        self.add_button = QPushButton()
        self.add_button.setObjectName("primary")
        self.add_button.setText(tr("Add ▾"))
        self.add_button.setToolTip(tr("Add videos and subtitles (Ctrl+O), or scan a folder (Ctrl+Shift+O)"))
        self.add_button.setMenu(add_menu)
        toolbar.addWidget(self.add_button)
        self.remove_button = QPushButton(tr("Remove"))
        self.remove_button.setToolTip(tr("Remove the selected files from the list (Delete). Files on disk are not changed."))
        self.remove_button.clicked.connect(self.remove_selected)
        toolbar.addWidget(self.remove_button)
        more_menu = QMenu(self)
        self.clear_queue_action = more_menu.addAction(tr("Clear queue"), self.clear_queue)
        self.clear_queue_action.setToolTip(tr("Remove all files from the list without deleting or modifying them."))
        self.clear_queue_action.setEnabled(False)
        self.batch_rename_action = more_menu.addAction(tr("Batch rename…"), self.batch_rename)
        self.batch_edit_action = more_menu.addAction(tr("Edit fields…"), self.batch_edit)
        self.batch_edit_action.setShortcut(QKeySequence("Ctrl+E"))
        self.batch_edit_action.setToolTip(tr("Set the same series, season, genre, or other field in every selected file."))
        more_menu.addAction(tr("Undo changes…"), self.undo_changes)
        self.batch_rename_action.setShortcut(QKeySequence("Ctrl+B"))
        self.batch_rename_action.setEnabled(False)
        more = QPushButton()
        more.setText(tr("More ▾"))
        more.setToolTip(tr("Clear the queue or batch rename the checked files"))
        more.setMenu(more_menu)
        toolbar.addWidget(more)
        toolbar.addStretch()
        self.sort_combo = QComboBox()
        self.sort_combo.setToolTip(tr("Sort the list. Drag a row or use the row menu to move it."))
        for label, value in (("Original name A–Z", "original_asc"), ("Original name Z–A", "original_desc"),
                             ("Proposed name A–Z", "new_asc"), ("Proposed name Z–A", "new_desc"),
                             ("Queue order", "queue")):
            self.sort_combo.addItem(tr(label), value)
        self.sort_combo.currentIndexChanged.connect(lambda _index: self.sort_queue(self.sort_combo.currentData()))
        toolbar.addWidget(QLabel(tr("Sort")))
        toolbar.addWidget(self.sort_combo)
        layout.addLayout(toolbar)
        self.table = DropTable()
        self.table.setToolTip(tr("Drop videos, matching SRTs, or folders here. Drag a row to change its order. Space checks the selected rows."))
        self.table.setAlternatingRowColors(True)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_queue_menu)
        self.table.dropped.connect(self.add_paths)
        self.table.rowMoveRequested.connect(self.move_queue_row)
        self.table.currentCellChanged.connect(self.change_current)
        self.table.cellClicked.connect(self.open_subtitle_details)
        self.table.setMouseTracking(True)
        self.table.cellEntered.connect(self.update_cell_cursor)
        self.table.itemChanged.connect(self.checked_changed)
        self.table.checkToggleRequested.connect(self.toggle_checked)
        self.table.removeRequested.connect(self.remove_selected)
        table_header = self.table.horizontalHeader()
        header_state = self.settings.value("queue/header_state")
        if isinstance(header_state, QByteArray):
            table_header.restoreState(header_state)
        table_header.sectionMoved.connect(self.save_queue_header)
        table_header.sectionResized.connect(self.save_queue_header)
        layout.addWidget(self.table, 1)
        return pane

    def build_inspector(self):
        self.details = QTabWidget()
        self.details.setObjectName("inspector")
        self.details.tabBar().setObjectName("inspectorTabs")
        self.details.currentChanged.connect(self.mark_inspector_tab)
        self.details.addTab(self.scrolled(self.build_match_page()), tr("Match"))
        self.details.addTab(self.scrolled(self.build_metadata_page()), tr("Metadata"))
        self.details.addTab(self.scrolled(self.build_artwork_page()), tr("Artwork"))
        self.subtitle_tab = self.scrolled(self.build_subtitle_page())
        self.details.addTab(self.subtitle_tab, tr("Subtitles"))
        self.details.setEnabled(False)
        self.mark_inspector_tab(0)
        self.placeholder = QLabel(tr("Select a file in the list to review its match, metadata, artwork, and subtitles."))
        self.placeholder.setObjectName("welcome")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.review_stack = QStackedWidget()
        self.review_stack.addWidget(self.placeholder)
        self.review_stack.addWidget(self.details)
        self.review_page = self.details
        return self.review_stack

    def mark_inspector_tab(self, index=None):
        """Show the active inspector tab in the full text colour and the others muted."""
        active = self.details.currentIndex() if index is None else index
        bright = self.palette().color(QPalette.ColorRole.WindowText)
        muted = QColor(bright)
        muted.setAlphaF(0.7)
        for tab in range(self.details.count()):
            self.details.tabBar().setTabTextColor(tab, bright if tab == active else muted)

    @staticmethod
    def scrolled(widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def build_match_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        hint = QLabel(tr("Choose matches for the selected files, or match every unmatched file at once. Nothing is written until you apply the files."))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        search = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem(tr("Movie"), "movie")
        self.kind.addItem(tr("TV episode"), "tv")
        self.kind.currentIndexChanged.connect(self.update_episode_fields)
        self.query = QLineEdit()
        self.query.setPlaceholderText(tr("Movie or series title"))
        self.query.returnPressed.connect(self.find_matches)
        self.season = QSpinBox()
        self.season.setRange(0, 999)
        self.season.setPrefix("Season ")
        self.episode = QSpinBox()
        self.episode.setRange(0, 9999)
        self.episode.setPrefix("Episode ")
        self.episode_fields = QWidget()
        episode_layout = QHBoxLayout(self.episode_fields)
        episode_layout.setContentsMargins(0, 0, 0, 0)
        episode_layout.addWidget(self.season)
        episode_layout.addWidget(self.episode)
        search.addWidget(self.kind)
        search.addWidget(self.query, 1)
        layout.addLayout(search)
        layout.addWidget(self.episode_fields, 0, Qt.AlignmentFlag.AlignLeft)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.search_button = QPushButton(tr("Match selected…"))
        self.search_button.setObjectName("primary")
        self.search_button.setToolTip(tr("Find matches for the selected files from every available source and review them together (Ctrl+M)."))
        self.search_button.clicked.connect(self.find_matches)
        match_all_menu = QMenu(self)
        match_all_menu.addAction(tr("All sources"), lambda: self.match_all(None))
        for source in ("tmdb", "tvdb", "tvmaze"):
            match_all_menu.addAction(tr("{v0} only").format(v0=SOURCE_NAMES[source]), lambda _checked=False, name=source: self.match_all(name))
        self.match_all_button = QPushButton()
        self.match_all_button.setText(tr("Match all ▾"))
        self.match_all_button.setToolTip(tr("Take the top result for every unmatched file (Ctrl+Shift+M). Choose a source to use only that one. Matches with a different title are flagged for checking."))
        self.match_all_button.setMenu(match_all_menu)
        self.unmatch_button = QPushButton(tr("Unmatch"))
        self.unmatch_button.setToolTip(tr("Clear the selected match and restore its original filename and embedded metadata."))
        self.unmatch_button.clicked.connect(self.unmatch)
        actions.addWidget(self.search_button)
        actions.addWidget(self.match_all_button)
        actions.addWidget(self.unmatch_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.properties_button = QPushButton(tr("Media properties"))
        self.properties_button.setToolTip(tr("Inspect the selected file's video, audio, and subtitle tracks."))
        self.properties_button.setObjectName("emphasis")
        self.properties_button.clicked.connect(self.show_media_properties)
        self.compare_tracks_button = QPushButton(tr("Compare tracks"))
        self.compare_tracks_button.setToolTip(tr("Check which audio and subtitle tracks match and which differ across the files in the list."))
        self.compare_tracks_button.setObjectName("emphasis")
        self.compare_tracks_button.clicked.connect(self.show_track_comparison)
        self.compare_tracks_button.setEnabled(False)
        tracks = QHBoxLayout()
        tracks.addWidget(self.properties_button)
        tracks.addWidget(self.compare_tracks_button)
        tracks.addStretch()
        layout.addLayout(tracks)
        self.match_detail = QLabel()
        self.match_detail.setObjectName("hint")
        self.match_detail.setWordWrap(True)
        layout.addWidget(self.match_detail)
        layout.addStretch()
        return page

    def build_metadata_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        hint = QLabel(tr("Changed fields are outlined. Keep existing preserves a field's embedded value; ↺ returns it to the proposed value."))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        form.setSpacing(8)
        self.filename = QLineEdit()
        self.filename.setPlaceholderText(tr("Proposed filename"))
        self.filename.textEdited.connect(self.filename_edited)
        self.filename.editingFinished.connect(self.refresh_subtitles)
        form.addRow(tr("Filename"), self.filename)
        for name, (label, _) in FIELDS.items():
            column = QVBoxLayout()
            column.setSpacing(2)
            row = QHBoxLayout()
            editor = QTextEdit() if name == "description" else QLineEdit()
            if name == "description":
                editor.setFixedHeight(84)
            editor.textChanged.connect(self.update_field_states)
            reset = QToolButton()
            reset.setText("↺")
            reset.setToolTip(tr("Reset to the proposed value"))
            reset.setAccessibleName(tr("Reset {v0}").format(v0=label))
            reset.clicked.connect(lambda _checked=False, field_name=name: self.reset_field(field_name))
            lock = QCheckBox(tr("Keep existing"))
            lock.setToolTip(tr("Preserve this field's current embedded value, even if it is empty."))
            lock.toggled.connect(self.update_field_states)
            row.addWidget(editor, 1)
            row.addWidget(reset)
            row.addWidget(lock)
            note = QLabel()
            note.setObjectName("fieldNote")
            note.setWordWrap(False)
            column.addLayout(row)
            column.addWidget(note)
            self.editors[name] = editor
            self.locks[name] = lock
            self.field_notes[name] = note
            self.reset_buttons[name] = reset
            form.addRow(tr(label), column)
        layout.addLayout(form)
        layout.addStretch()
        return page

    def build_artwork_page(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(14)
        layout = QHBoxLayout()
        layout.setSpacing(18)
        outer.addLayout(layout)
        self.artwork_label = QLabel(tr("No artwork"))
        self.artwork_label.setObjectName("artworkPreview")
        self.artwork_label.setFixedSize(170, 170)
        self.artwork_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.artwork_label, 0, Qt.AlignmentFlag.AlignTop)
        controls = QVBoxLayout()
        controls.setSpacing(8)
        self.artwork_info = QLabel()
        self.artwork_info.setWordWrap(True)
        controls.addWidget(self.artwork_info)
        self.artwork_mode = QComboBox()
        self.artwork_mode.setObjectName("artworkMode")
        for label, value in (("Use matched image", "auto"), ("Keep embedded", "keep"),
                             ("Remove artwork", "remove"), ("Chosen image", "custom")):
            self.artwork_mode.addItem(tr(label), value)
        self.artwork_mode.setToolTip(tr("Matched image uses the poster or still from the matched source. Remove deletes embedded artwork when changes are applied. Existing sidecar files are not deleted."))
        self.artwork_mode.currentIndexChanged.connect(self.artwork_mode_changed)
        controls.addWidget(self.artwork_mode)
        buttons = QVBoxLayout()
        buttons.setSpacing(6)
        self.artwork_tmdb = QPushButton(tr("Browse artwork…"))
        self.artwork_tmdb.setToolTip(tr("Choose a poster or episode image from the source this file was matched with."))
        self.artwork_tmdb.clicked.connect(self.choose_tmdb_artwork)
        self.artwork_local = QPushButton(tr("Choose file…"))
        self.artwork_local.setToolTip(tr("Choose a JPEG or PNG image from your computer."))
        self.artwork_local.clicked.connect(self.choose_local_artwork)
        self.artwork_frame = QPushButton(tr("Grab frame…"))
        self.artwork_frame.setToolTip(tr("Take a frame from the video at full quality and use it as artwork."))
        self.artwork_frame.clicked.connect(self.grab_frame_artwork)
        for button in (self.artwork_tmdb, self.artwork_local, self.artwork_frame):
            buttons.addWidget(button)
        controls.addLayout(buttons)
        self.artwork_lock = QCheckBox(tr("Keep existing artwork"))
        self.artwork_lock.setToolTip(tr("Preserve the artwork already embedded in the video, whatever is selected here."))
        self.artwork_lock.toggled.connect(self.update_artwork_preview)
        controls.addWidget(self.artwork_lock)
        self.artwork_hint = QLabel()
        self.artwork_hint.setObjectName("hint")
        self.artwork_hint.setWordWrap(True)
        controls.addWidget(self.artwork_hint)
        controls.addStretch()
        layout.addLayout(controls, 1)
        outer.addWidget(self.build_poster_group())
        outer.addStretch()
        return page

    def build_poster_group(self):
        self.poster_group = QGroupBox(tr("Show and season posters"))
        group = QVBoxLayout(self.poster_group)
        group.setSpacing(6)
        self.poster_rows = {}
        for which in ("show", "season"):
            name, status = QLabel(), QLabel()
            name.setObjectName("sectionTitle")
            status.setObjectName("hint")
            status.setWordWrap(True)
            browse, local, best = QPushButton(tr("Browse…")), QPushButton(tr("Choose file…")), QPushButton(tr("Use best"))
            browse.setToolTip(tr("Choose a poster from the source this show was matched with."))
            local.setToolTip(tr("Choose a JPEG or PNG image from your computer, such as one downloaded from ThePosterDB."))
            best.setToolTip(tr("Go back to the best poster available from the matched source."))
            browse.clicked.connect(lambda _=False, which=which: self.browse_poster(which))
            local.clicked.connect(lambda _=False, which=which: self.choose_poster_file(which))
            best.clicked.connect(lambda _=False, which=which: self.reset_poster(which))
            buttons = QHBoxLayout()
            for button in (browse, local, best):
                buttons.addWidget(button)
            buttons.addStretch()
            if which == "season":
                group.addSpacing(10)
            group.addWidget(name)
            group.addWidget(status)
            group.addLayout(buttons)
            self.poster_rows[which] = (name, status)
        posterdb = QPushButton(tr("Open ThePosterDB"))
        posterdb.setToolTip(tr("Open ThePosterDB in your browser. Download a poster there, then use Choose file."))
        posterdb.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://theposterdb.com/")))
        posterdb_row = QHBoxLayout()
        posterdb_row.addWidget(posterdb)
        posterdb_row.addStretch()
        group.addSpacing(6)
        group.addLayout(posterdb_row)
        self.poster_hint = QLabel()
        self.poster_hint.setObjectName("hint")
        self.poster_hint.setWordWrap(True)
        group.addWidget(self.poster_hint)
        self.poster_group.setVisible(False)
        return self.poster_group

    def poster_key(self, item, which):
        return (item.match_source or self.metadata_source(), item.tmdb_id, None if which == "show" else item.season)

    def update_poster_controls(self):
        item = self.current
        visible = item is not None and item.matched and item.kind == "tv" and item.tmdb_id is not None
        self.poster_group.setVisible(visible)
        if not visible:
            return
        for which, (name, status) in self.poster_rows.items():
            name.setText(tr("Show poster") if which == "show" else tr("Season {v0} poster").format(v0=item.season))
            choice = self.poster_choices.get(self.poster_key(item, which))
            status.setText(tr("Chosen: {v0}").format(v0=choice[2]) if choice else tr("Best available from the matched source"))
        if self.settings.value("output/write_posters", False, type=bool):
            self.poster_hint.setText(tr("Saved in the show folder as Poster and Season 01, Season 02, and so on, when the show folder is known. Existing posters are kept unless you choose one here."))
        else:
            self.poster_hint.setText(tr("Turn on Save show and season posters in Settings → Save location to write these."))

    def choose_poster_file(self, which):
        item = self.current
        if item is None:
            return
        filename, _ = QFileDialog.getOpenFileName(self, tr("Choose a poster"), str(item.path.parent), tr("Images (*.jpg *.jpeg *.png)"))
        if not filename:
            return
        try:
            data, image_type = read_image_file(filename)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Invalid artwork"), str(error))
            return
        self.poster_choices[self.poster_key(item, which)] = (data, image_type, Path(filename).name)
        self.update_poster_controls()

    def reset_poster(self, which):
        if self.current is not None:
            self.poster_choices.pop(self.poster_key(self.current, which), None)
            self.update_poster_controls()

    def browse_poster(self, which):
        item = self.current
        if item is None or self.busy or not item.matched or item.tmdb_id is None:
            return
        source, series_id, season = self.poster_key(item, which)
        key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
        if source != "tvmaze" and not key:
            QMessageBox.information(self, tr("API key needed"), tr("Add your {v0} API key in Settings first.").format(v0=SOURCE_NAMES[source]))
            return
        languages = self.language_settings()
        self.run_worker(lambda: poster_options(make_client(source, key, *languages), series_id, season),
                        lambda options: self.show_poster_options(item, which, source, key, options), key, "Loading posters…")

    def show_poster_options(self, item, which, source, key, options):
        if not options:
            QMessageBox.information(self, tr("Posters"), tr("No posters are available for this show from {v0}.").format(v0=SOURCE_NAMES[source]))
            return
        dialog = ArtworkPicker(options, make_client(source, key, *self.language_settings()), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selection:
            data, image_type = dialog.selection
            self.poster_choices[self.poster_key(item, which)] = (data, image_type, SOURCE_NAMES[dialog.selection_source])
            self.update_poster_controls()

    def write_show_posters(self, applied, organize_tv, keys, languages, choices):
        """Write show and season posters for applied episodes. Runs in the apply worker. Returns {id(item): warnings}."""
        warnings, clients = {}, {}
        for folder, stem, (source, series_id), season, item in poster_jobs(applied, organize_tv):
            choice = choices.get((source, series_id, season))
            try:
                if choice:
                    data, image_type = choice[0], choice[1]
                elif existing_posters(folder, stem) or source not in keys:
                    continue
                else:
                    if source not in clients:
                        clients[source] = make_client(source, keys[source], *languages)
                    data, image_type = best_poster(clients[source], series_id, season)
                    if not data:
                        continue
                created, replaced = write_poster(folder, stem, data, image_type, bool(choice))
                item.undo_log.setdefault("created", []).extend(created)
                item.undo_log.setdefault("replaced", []).extend(replaced)
            except Exception as error:
                warnings.setdefault(id(item), []).append(tr("The {v0} poster could not be saved: {v1}").format(v0=stem, v1=error))
        return warnings

    def build_subtitle_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.subtitles = QCheckBox(tr("Rename matching subtitles for all checked videos"))
        self.subtitles.setChecked(self.settings.value("subtitles/rename", True, type=bool))
        self.subtitles.toggled.connect(self.subtitle_rename_changed)
        layout.addWidget(self.subtitles)
        self.subtitle_summary = QLabel()
        self.subtitle_summary.setObjectName("subtitleSummary")
        self.subtitle_summary.setWordWrap(True)
        layout.addWidget(self.subtitle_summary)
        self.subtitle_preview = QTableWidget(0, 5)
        self.subtitle_preview.setObjectName("subtitlePreview")
        self.subtitle_preview.setHorizontalHeaderLabels([tr("Status"), tr("Subtitle file"), tr("Will be renamed to"), tr("Details"), tr("Quality")])
        self.subtitle_preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.subtitle_preview.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.subtitle_preview.verticalHeader().hide()
        self.subtitle_preview.horizontalHeader().setStretchLastSection(True)
        self.subtitle_preview.horizontalHeader().setMinimumSectionSize(120)
        self.subtitle_preview.setWordWrap(False)
        self.subtitle_preview.setMinimumHeight(160)
        layout.addWidget(self.subtitle_preview, 1)
        return page

    def start_update_check(self, manual=True):
        self.update_manual = manual
        self.update_worker = Worker(fetch_latest)
        self.update_worker.signals.finished.connect(self.update_checked)
        self.update_worker.signals.failed.connect(self.update_failed)
        self.update_worker.start()

    @Slot(object)
    def update_checked(self, latest):
        self.update_worker = None
        if not is_newer(latest["version"]):
            if self.update_manual:
                QMessageBox.information(self, tr("Up to date"), tr("You have the latest version ({v0}).").format(v0=__version__))
            return
        if not self.update_manual and self.settings.value("updates/last_offered", "", type=str) == latest["version"]:
            return
        self.settings.setValue("updates/last_offered", latest["version"])
        self.offer_update(latest)

    @Slot(str)
    def update_failed(self, message):
        self.update_worker = None
        if self.update_manual:
            QMessageBox.warning(self, tr("Update check failed"), tr("MediaFlo could not check for updates: {v0}").format(v0=message))

    def offer_update(self, latest):
        box = QMessageBox(self)
        box.setWindowTitle(tr("Update available"))
        box.setText(tr("MediaFlo {v0} is available. You have {v1}.").format(v0=latest['version'], v1=__version__))
        notes = latest["notes"].strip()
        if notes:
            box.setInformativeText(notes[:800] + ("…" if len(notes) > 800 else ""))
        download_button = box.addButton(tr("Download update"), QMessageBox.ButtonRole.AcceptRole)
        page_button = box.addButton(tr("Release page"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(tr("Later"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is download_button:
            self.download_update(latest)
        elif clicked is page_button:
            QDesktopServices.openUrl(QUrl(latest["page"]))

    def download_update(self, latest):
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or Path.home() / "Downloads")
        self.run_worker(lambda: download(latest["zip_url"], folder, latest["version"]),
                        self.update_downloaded, message="Downloading the update…")

    def update_downloaded(self, path):
        QMessageBox.information(self, tr("Update downloaded"), tr("The new version is saved at:\n{v0}\n\nClose MediaFlo, unzip the file, and copy its contents over this folder, keeping .venv. Then run the installer or launcher again to update the dependencies.").format(v0=path))

    def build_shortcuts(self):
        for key, slot in (("Ctrl+O", self.add_files), ("Ctrl+Shift+O", self.add_folder), ("Ctrl+Return", self.apply_checked),
                          ("Ctrl+M", self.find_matches), ("Ctrl+Shift+M", self.match_all), ("Ctrl+B", self.batch_rename),
                          ("Ctrl+,", self.configure), ("Ctrl+E", self.batch_edit)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(slot)

    def save_queue_splitter(self, *args):
        self.settings.setValue("layout/split_state", self.splitter.saveState())

    def save_queue_header(self, *args):
        self.settings.setValue("queue/header_state", self.table.horizontalHeader().saveState())

    def filename_edited(self, text):
        row = self.table.currentRow()
        cell = self.table.item(row, 2) if row >= 0 else None
        if cell is not None:
            cell.setText(tr(text))
            cell.setToolTip(tr(text))

    def refresh_move_option(self):
        """Show the option to move files to the save location only when one is set."""
        destination = self.settings.value("output/directory", "", type=str)
        self.move_files.setVisible(bool(destination))
        if destination:
            self.move_files.setText(tr("Move to {v0}").format(v0=Path(destination).name or destination))
            organize = tr(" and organize TV into show and season folders") if self.settings.value("output/organize_tv", False, type=bool) else ""
            self.move_files.setToolTip(tr("Move applied files to {v0}{v1}. Uncheck to tag and rename files in their current folders.").format(
                v0=destination, v1=organize))

    def output_location(self):
        """(save location, organize TV) for Apply. Both are off when files are to stay in their current folders."""
        destination = self.settings.value("output/directory", "", type=str)
        if not destination or not self.move_files.isChecked():
            return "", False
        return destination, self.settings.value("output/organize_tv", False, type=bool)

    def configure(self):
        dialog = SettingsDialog(self.settings, self.theme.mode, self.subtitle_options(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            options = dialog.options()
            previous_keep = self.keep_release_tags()
            previous_templates = self.name_templates()
            keystore.save_key(self.settings, dialog.tmdb_key.text().strip())
            keystore.save_key(self.settings, dialog.tvdb_key.text().strip(), "tvdb")
            self.settings.setValue("metadata/source", dialog.metadata_source.currentData())
            self.settings.setValue("metadata/match_episodes", dialog.match_episodes.currentData())
            self.settings.setValue("filenames/keep_release_tags", dialog.keep_release_tags.isChecked())
            self.settings.setValue("artwork/warn_overwrite", dialog.warn_overwrite.isChecked())
            self.settings.setValue("output/directory", dialog.output_directory.text().strip())
            self.settings.setValue("output/organize_tv", dialog.organize_tv.isChecked())
            self.settings.setValue("output/write_nfo", dialog.write_nfo.isChecked())
            self.settings.setValue("output/write_in_place", dialog.write_in_place.isChecked())
            self.settings.setValue("output/write_posters", dialog.write_posters.isChecked())
            self.refresh_move_option()
            self.settings.setValue("subtitles/default_language", options.default_language)
            self.settings.setValue("subtitles/rename_standard", options.rename_standard)
            self.settings.setValue("subtitles/rename_captions", options.rename_captions)
            self.settings.setValue("updates/check_on_start", dialog.check_updates_on_start.isChecked())
            self.settings.setValue("session/restore_queue", dialog.restore_queue.isChecked())
            self.settings.setValue("queue/remove_finished", dialog.remove_finished.isChecked())
            self.settings.setValue("metadata/language", dialog.metadata_language.currentData())
            self.settings.setValue("metadata/country", dialog.metadata_country.currentData())
            self.settings.setValue("artwork/language", dialog.artwork_language.currentData())
            self.theme.set_mode(dialog.appearance.currentData())
            previous_language = self.settings.value("appearance/language", "system", type=str)
            self.settings.setValue("appearance/language", dialog.interface_language.currentData())
            if dialog.interface_language.currentData() != previous_language:
                QMessageBox.information(self, tr("Language"), tr("Restart MediaFlo to show the menus and messages in the new language."))
            self.settings.sync()
            self.save_current()
            self.settings.setValue("naming/movie_template", dialog.movie_template.text().strip() or DEFAULT_TEMPLATES["movie"])
            self.settings.setValue("naming/tv_template", dialog.tv_template.text().strip() or DEFAULT_TEMPLATES["tv"])
            self.update_proposed_filenames(previous_keep, previous_templates)
            self.refresh()
            self.load_current()
            self.refresh_subtitles()
            self.refresh_key_banner()

    def keep_release_tags(self):
        return self.settings.value("filenames/keep_release_tags", True, type=bool)

    def name_templates(self):
        return {"movie": self.settings.value("naming/movie_template", DEFAULT_TEMPLATES["movie"], type=str),
                "tv": self.settings.value("naming/tv_template", DEFAULT_TEMPLATES["tv"], type=str)}

    def update_proposed_filenames(self, previous_keep, previous_templates):
        """Apply a changed release-tag setting to matched files whose filename was not edited by hand."""
        for item in self.items:
            if not item.matched:
                continue
            try:
                old = proposed_filename(item, previous_keep, previous_templates)
                new = proposed_filename(item, self.keep_release_tags(), self.name_templates())
            except ValueError:
                continue
            if item.filename == old:
                item.filename = new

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
        self.refresh()

    def metadata_source(self):
        return self.settings.value("metadata/source", "tmdb", type=str)

    def match_episodes_by_title(self):
        return self.settings.value("metadata/match_episodes", "number", type=str) == "title"



    def language_settings(self):
        """(metadata language, artwork language, country) from Settings → Metadata."""
        return (self.settings.value("metadata/language", "en", type=str),
                self.settings.value("artwork/language", "en", type=str),
                self.settings.value("metadata/country", "US", type=str))

    def source_keys(self):
        """Keys for each source that can search, preferred source first. TVMaze needs no key and is always included."""
        keys = {}
        for source in [self.metadata_source(), "tmdb", "tvdb", "tvmaze"]:
            if source in keys:
                continue
            key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
            if key or source == "tvmaze":
                keys[source] = key
        return keys

    def refresh_key_banner(self):
        missing = not (keystore.load_key(self.settings, "tmdb") or keystore.load_key(self.settings, "tvdb"))
        self.banner_text.setText(tr("Add a TMDB or TheTVDB key in Settings → Metadata to search movies and more sources. TVMaze searches TV without a key."))
        self.key_banner.setVisible(missing)

    def input_directory(self):
        previous = self.settings.value("input/last_directory", "", type=str)
        if previous and Path(previous).is_dir():
            return previous
        videos = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)
        if videos and Path(videos).is_dir():
            return videos
        return str(Path.home())

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Add videos and subtitles"), self.input_directory(), tr("Video and subtitles (*.mp4 *.m4v *.mkv *.srt *.MP4 *.M4V *.MKV *.SRT)"))
        if paths:
            self.settings.setValue("input/last_directory", str(Path(paths[0]).absolute().parent))
            self.settings.sync()
            self.add_paths(paths)

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, tr("Scan folder and subfolders"), self.input_directory())
        if path:
            self.settings.setValue("input/last_directory", str(Path(path).absolute()))
            self.settings.sync()
            self.add_paths([path])

    def add_paths(self, paths):
        if self.busy:
            return
        known = {str(item.path.absolute()) for item in self.items}

        def scan(control):
            found = collect(paths)
            loaded, errors = [], []
            for number, path in enumerate(found, 1):
                if control.cancelled:
                    break
                control.report(number, len(found))
                if str(path.absolute()) in known:
                    continue
                item = guess(path)
                try:
                    read_existing(item)
                except Exception as error:
                    errors.append(tr("{v0}: {v1}").format(v0=path.name, v1=error))
                    continue
                item.values = item.existing.copy()
                loaded.append(item)
            return found, loaded, errors

        message = tr("Scanning {v0}…").format(v0=Path(paths[0]).name) if len(paths) == 1 else tr("Scanning…")
        self.run_worker(scan, lambda result: self.paths_added(paths, *result), message=message, progress=True)

    def paths_added(self, paths, found, loaded, errors):
        known = {str(item.path.absolute()) for item in self.items}
        added = [item for item in loaded if str(item.path.absolute()) not in known]
        self.items.extend(added)
        self.queue_order.extend(added)
        for item in added:
            self.item_baselines[id(item)] = self.item_state(item)
        self.refresh()
        if self.current is None and self.items:
            self.table.selectRow(0)
        self.refresh_subtitles()
        associated = {os.path.normcase(os.path.abspath(entry.path))
                      for entries in self.subtitle_cache.values() for entry in entries if not entry.ambiguous}
        unmatched_subtitles = [Path(path).name for path in paths if Path(path).suffix.lower() == ".srt"
                               and os.path.normcase(os.path.abspath(path)) not in associated]
        if unmatched_subtitles:
            QMessageBox.information(self, tr("Subtitles not linked yet"), "These subtitles could not be linked unambiguously to a video in the list. Matching the video may identify more subtitles. Review the subtitle preview before applying changes:\n\n" + "\n".join(unmatched_subtitles))
        if errors:
            QMessageBox.warning(self, tr("Could not read some files"), "\n".join(errors))
        folders = [Path(path).name for path in paths if Path(path).is_dir()]
        if not found and folders:
            QMessageBox.information(self, tr("No videos found"), tr("No MP4 or M4V files were found in {v0} or its subfolders.").format(v0=folders[0]))
        if self.last_cancelled:
            self.statusBar().showMessage(plural(len(added), "Scan cancelled. Added {v0} file.", "Scan cancelled. Added {v0} files.").format(v0=len(added)), 8000)
        else:
            self.statusBar().showMessage(plural(len(added), "Added {v0} file.", "Added {v0} files.").format(v0=len(added)), 8000)

    def refresh(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.items))
        listings = {}
        self.subtitle_cache = {}
        for row, item in enumerate(self.items):
            check = QTableWidgetItem()
            check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            check.setCheckState(Qt.CheckState.Checked if item.selected else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, check)
            concern = ""
            try:
                entries = subtitle_entries(item, item.path.name, peers=self.items, listings=listings)
                self.subtitle_cache[id(item)] = entries
                concern = subtitle_concern(entries)
                subtitle_names = [entry.path.name for entry in entries]
                if not entries:
                    subtitles = "None"
                elif any(entry.blocking for entry in entries):
                    subtitles = tr("⚠ {v0} linked, needs attention").format(v0=len(entries))
                else:
                    subtitles = tr("✓ {v0} linked").format(v0=len(entries))
            except OSError:
                subtitle_names = []
                subtitles = "Could not inspect"
            low_confidence = item.matched and item.match_confidence in LOW_CONFIDENCE
            if low_confidence:
                check.setBackground(LOW_CONFIDENCE_BACKGROUND)
            for column, text in enumerate((item.path.name, item.filename, subtitles, display_status(item.status)), 1):
                cell = QTableWidgetItem(text)
                if low_confidence:
                    cell.setBackground(LOW_CONFIDENCE_BACKGROUND)
                if column == 1:
                    tooltip = str(item.path)
                elif column == 3 and subtitle_names:
                    tooltip = "\n".join(subtitle_names)
                elif column == 2:
                    tooltip = tr("Will be renamed from {v0}").format(v0=item.path.name) if text != item.path.name else tr("Name unchanged")
                elif column == 4:
                    tooltip = item.status
                else:
                    tooltip = text
                cell.setToolTip(tr(tooltip))
                if column == 2 and text == item.path.name:
                    cell.setForeground(self.palette().color(QPalette.ColorRole.PlaceholderText))
                elif column == 2:
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
                if column == 3 and concern:
                    cell.setBackground(SUBTITLE_CONCERN_COLORS[concern])
                    cell.setData(Qt.ItemDataRole.UserRole, concern)
                    font = cell.font()
                    font.setUnderline(True)
                    cell.setFont(font)
                    cell.setToolTip("\n".join([tr("Click to open the Subtitles tab for details."), *subtitle_problem_lines(entries)]))
                if column == 4 and STATUS_COLORS.get(cell.text()[:1]):
                    cell.setForeground(QColor(STATUS_COLORS[cell.text()[:1]]))
                self.table.setItem(row, column, cell)
        self.table.blockSignals(False)
        self.table.set_empty(not self.items)
        self.clear_queue_action.setEnabled(bool(self.items))
        self.batch_rename_action.setEnabled(bool(self.items))
        self.compare_tracks_button.setEnabled(bool(self.items))
        self.batch_edit_action.setEnabled(bool(self.items))
        self.update_summary()

    def update_cell_cursor(self, row, column):
        """Show a pointing hand over Subtitles cells that open the Subtitles tab."""
        cell = self.table.item(row, column)
        if column == 3 and cell is not None and cell.data(Qt.ItemDataRole.UserRole):
            self.table.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.table.viewport().unsetCursor()

    def open_subtitle_details(self, row, column):
        cell = self.table.item(row, 3)
        if column == 3 and cell is not None and cell.data(Qt.ItemDataRole.UserRole):
            self.table.selectRow(row)
            self.details.setCurrentWidget(self.subtitle_tab)

    def update_summary(self):
        checked = sum(item.selected for item in self.items)
        self.apply_count.setText(tr("{v0} checked").format(v0=checked) if self.items else "")
        self.apply_button.setText(plural(checked, "Apply {v0} file", "Apply {v0} files").format(v0=checked) if checked else tr("Apply checked files"))
        if not self.items:
            self.summary_label.setText(tr("No files in the list"))
            return
        matched = sum(item.matched for item in self.items)
        needs_check = sum(item.status.startswith("Check match") for item in self.items)
        text = plural(len(self.items), "{v0} file · {v1} matched", "{v0} files · {v1} matched").format(v0=len(self.items), v1=matched)
        if needs_check:
            text += tr(" · {v0} to check").format(v0=needs_check)
        self.summary_label.setText(text)

    def show_queue_menu(self, position):
        rows = self.selected_rows()
        if not rows:
            return
        menu = QMenu(self)
        menu.addAction(tr("Match selected…"), self.find_matches)
        menu.addAction(tr("Unmatch"), self.unmatch)
        menu.addAction(tr("Edit fields…"), self.batch_edit)
        menu.addSeparator()
        menu.addAction(tr("Check or uncheck"), self.toggle_checked)
        menu.addAction(tr("Move up"), lambda: self.move_queue_selected(-1))
        menu.addAction(tr("Move down"), lambda: self.move_queue_selected(1))
        menu.addSeparator()
        folder = self.items[rows[0]].path.parent
        menu.addAction(tr("Show in folder"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
        menu.addAction(tr("Remove from list"), self.remove_selected)
        menu.exec(self.table.viewport().mapToGlobal(position))

    def checked_changed(self, cell):
        if cell.column() == 0 and cell.row() < len(self.items):
            self.items[cell.row()].selected = cell.checkState() == Qt.CheckState.Checked
            self.update_summary()

    def selected_rows(self):
        """Selected row numbers in list order, or the current row when nothing is selected."""
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        return [row for row in rows if row < len(self.items)]

    def batch_edit(self):
        """Set the same field values in every selected file."""
        if self.busy:
            return
        self.save_current()
        items = self.target_items()
        if not items:
            return
        dialog = BatchEditDialog(len(items), {name: label for name, (label, _) in FIELDS.items()}, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.values():
            return
        for item in items:
            for name, value in dialog.values().items():
                item.values[name] = value
                item.locks.discard(name)
        self.refresh()
        self.load_current()
        self.statusBar().showMessage(plural(len(items), "Updated fields in {v0} file.", "Updated fields in {v0} files.").format(v0=len(items)), 8000)

    def target_items(self):
        return [self.items[row] for row in self.selected_rows()]

    def toggle_checked(self):
        rows = self.selected_rows()
        if not rows:
            return
        new_state = Qt.CheckState.Unchecked if self.items[rows[0]].selected else Qt.CheckState.Checked
        self.table.blockSignals(True)
        for row in rows:
            self.table.item(row, 0).setCheckState(new_state)
        self.table.blockSignals(False)
        for row in rows:
            self.items[row].selected = new_state == Qt.CheckState.Checked
        self.update_summary()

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
            QMessageBox.information(self, tr("Nothing selected"), tr("Check the files you want to rename."))
            return
        dialog = BatchRenameDialog(selected, self.items, self.subtitle_options(), self.subtitles.isChecked(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        rows = []
        rename_logs = []
        completed = 0
        for index, entry in enumerate(dialog.plan):
            item = entry.item
            old_path = item.path
            old_guess = guess(old_path)
            try:
                warnings = rename_entry(entry)
            except OSError as error:
                rows.append((old_path.name, tr("Failed"), str(error)))
                rows.extend((later.item.path.name, tr("Not renamed"), tr("Stopped after an earlier failure")) for later in dialog.plan[index + 1:])
                break
            completed += 1
            moves = [(str(old_path), str(entry.target))] + [(str(old), str(new)) for old, new in entry.subtitles]
            rename_logs.append({"original": str(old_path), "current": str(entry.target), "renames": moves, "created": [],
                                "tags": None, "had_artwork": False, "artwork": None})
            rows.append((old_path.name, tr("Renamed with warning") if warnings else tr("Renamed"), "\n".join(warnings) or entry.target.name))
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
        self.refresh()
        self.load_current()
        if rename_logs:
            self.history.record(plural(len(rename_logs), "Renamed {v0} file", "Renamed {v0} files").format(v0=len(rename_logs)), rename_logs)
        summary = tr("Renamed {v0} of {v1} files.").format(v0=completed, v1=len(dialog.plan))
        if any(outcome != "Renamed" for _, outcome, _ in rows):
            ResultsDialog("Batch rename results", summary, rows, self).exec()
        else:
            self.statusBar().showMessage(summary, 8000)

    @staticmethod
    def item_state(item):
        values = tuple(sorted((name, value.strip()) for name, value in item.values.items() if value.strip()))
        return (item.query, item.kind, item.season, item.episode, item.filename.strip(), values,
                frozenset(item.locks), item.lock_artwork, item.artwork, item.artwork_type, item.artwork_choice,
                item.artwork_source, item.tmdb_id, item.selected, item.matched, item.match_signature)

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
        for name in self.editors:
            item.values[name] = self.current_value(name)
        item.locks = {name for name, lock in self.locks.items() if lock.isChecked()}
        item.lock_artwork = self.artwork_lock.isChecked()
        if item.matched and item.match_signature != (item.kind, item.query, item.season, item.episode):
            item.matched = False
            item.status = "Search again after changing the match"

    def current_value(self, name):
        editor = self.editors[name]
        return editor.toPlainText().strip() if isinstance(editor, QTextEdit) else editor.text().strip()

    def load_current(self):
        item = self.current
        self.review_stack.setCurrentWidget(self.review_page if item is not None else self.placeholder)
        self.details.setEnabled(item is not None and not self.busy)
        if item is None:
            return
        self.query.setText(item.query)
        self.kind.setCurrentIndex(self.kind.findData(item.kind))
        self.update_episode_fields()
        self.season.setValue(item.season)
        self.episode.setValue(item.episode)
        self.filename.setText(item.filename)
        for name, editor in self.editors.items():
            value = item.values.get(name, "")
            if isinstance(editor, QTextEdit):
                editor.setPlainText(value)
            else:
                editor.setText(value)
            self.locks[name].setChecked(name in item.locks)
        self.artwork_lock.setChecked(item.lock_artwork)
        self.artwork_lock.setToolTip("Existing embedded artwork: " + ("yes" if item.existing_artwork else "no"))
        if item.matched:
            confidence = CONFIDENCE_TEXT.get(item.match_confidence, "checked")
            source = SOURCE_NAMES.get(item.match_source, "")
            self.match_detail.setText(tr("Matched to {v0}{v1} · {v2}.").format(v0=source + ' ' if source else '', v1=item.tmdb_id, v2=confidence))
        else:
            self.match_detail.setText(tr("Not matched yet. Choose Match selected to find results."))
        self.refresh_subtitles()
        self.update_field_states()
        self.update_artwork_preview()

    def update_episode_fields(self):
        self.episode_fields.setVisible(self.kind.currentData() == "tv")

    def update_field_states(self):
        item = self.current
        if item is None:
            return
        for name, editor in self.editors.items():
            value = self.current_value(name)
            existing = item.existing.get(name, "")
            locked = self.locks[name].isChecked()
            editor.setProperty("changed", not locked and value != existing)
            editor.style().unpolish(editor)
            editor.style().polish(editor)
            proposed = item.proposed.get(name, "")
            self.reset_buttons[name].setEnabled(item.matched and value != proposed)
            note = self.field_notes[name]
            text = "Embedded: " + (existing or "(empty)") + ("  ·  kept" if locked else "")
            note.setText(note.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(editor.width(), 200)))
            note.setToolTip(existing or "No embedded value")

    def reset_field(self, name):
        item = self.current
        if item is None or not item.matched:
            return
        value = item.proposed.get(name, "")
        editor = self.editors[name]
        if isinstance(editor, QTextEdit):
            editor.setPlainText(value)
        else:
            editor.setText(value)

    def artwork_mode_changed(self, index):
        item = self.current
        if item is None or self.busy:
            return
        item.artwork_choice = self.artwork_mode.itemData(index)
        self.update_artwork_preview()

    def update_artwork_preview(self):
        item = self.current
        self.update_poster_controls()
        if item is None:
            return
        locked = self.artwork_lock.isChecked()
        choice = item.artwork_choice
        if locked or choice == "keep" or (choice in {"auto", "custom"} and not item.artwork):
            data = item.existing_artwork_data
            source = "Embedded in media file" if item.existing_artwork else "No artwork"
        elif choice == "remove":
            data = None
            source = "No artwork — embedded artwork will be removed"
        else:
            data = item.artwork
            source = item.artwork_source or "Selected artwork"
        pixmap = QPixmap()
        if data and pixmap.loadFromData(data):
            self.artwork_label.setPixmap(pixmap.scaled(136, 136, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            source += tr("\n{v0} × {v1} pixels").format(v0=pixmap.width(), v1=pixmap.height())
        else:
            self.artwork_label.clear()
            self.artwork_label.setText("Preview unavailable" if data else "No artwork")
            if data:
                source += "\nResolution unavailable"
        if locked:
            source += "\nLocked: existing artwork will be preserved."
        self.artwork_info.setText(source)
        self.artwork_mode.blockSignals(True)
        self.artwork_mode.setCurrentIndex(self.artwork_mode.findData(choice))
        self.artwork_mode.blockSignals(False)
        self.artwork_mode.model().item(self.artwork_mode.findData("custom")).setEnabled(item.custom_artwork is not None)
        can_browse = item.matched and item.tmdb_id is not None
        self.artwork_tmdb.setEnabled(not locked and can_browse)
        source = SOURCE_NAMES.get(item.match_source, "")
        self.artwork_tmdb.setText(tr("Browse artwork…"))
        self.artwork_tmdb.setToolTip("Choose a poster or episode image from the source this file was matched with." if can_browse
                                     else "Match the file first.")
        self.artwork_hint.setText("Unlock artwork to choose a different option." if locked else
                                  "Match this file to browse its artwork." if not can_browse else
                                  "Changes are written when you apply the file.")
        self.artwork_mode.setEnabled(not locked)
        self.artwork_local.setEnabled(not locked)
        self.artwork_frame.setEnabled(not locked)

    def choose_local_artwork(self):
        item = self.current
        if item is None or self.artwork_lock.isChecked():
            return
        filename, _ = QFileDialog.getOpenFileName(self, tr("Choose artwork"), str(item.path.parent), tr("Images (*.jpg *.jpeg *.png)"))
        if not filename:
            return
        try:
            data, image_type = read_image_file(filename)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Invalid artwork"), str(error))
            return
        item.custom_artwork, item.custom_artwork_type = data, image_type
        item.custom_artwork_source = tr("Local image: {v0}").format(v0=Path(filename).name)
        item.artwork_choice = "custom"
        self.update_artwork_preview()

    def grab_frame_artwork(self):
        """Take a frame from the current video, or from every selected video at the same time, as artwork."""
        self.save_current()
        item = self.current
        if item is None or self.busy or item.lock_artwork:
            return
        path = item.path
        self.run_worker(lambda: video_info(path), lambda info: self.show_frame_grab(item, info), message="Reading the video…")

    def show_frame_grab(self, item, info):
        selected = [target for target in self.target_items() if not target.lock_artwork]
        everything = [target for target in self.items if not target.lock_artwork]
        dialog = FrameGrabDialog(item.path, info, len(selected), len(everything), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.selection:
            self.use_frame(item, dialog.selection, dialog.seconds)
            return
        targets = everything if dialog.scope() == "all" else selected
        seconds = dialog.seconds

        def grab_all(control):
            frames = []
            for index, target in enumerate(targets):
                if control.cancelled:
                    break
                control.report(index, len(targets))
                try:
                    target_info = video_info(target.path)
                    moment = min(seconds, max(target_info["duration"] - 1, 0))
                    frames.append((target, grab_frame(target.path, moment, target_info["stream"]), moment, ""))
                except RuntimeError as error:
                    frames.append((target, None, seconds, str(error)))
            control.report(len(targets), len(targets))
            return frames

        self.run_worker(grab_all, self.frames_grabbed, message="Taking frames…", progress=True)

    def use_frame(self, item, frame, seconds):
        item.custom_artwork, item.custom_artwork_type = frame
        item.custom_artwork_source = tr("Frame at {v0}").format(v0=timestamp(seconds))
        item.artwork_choice = "custom"
        if self.current is item:
            self.load_current()

    def frames_grabbed(self, frames):
        problems = []
        for item, frame, seconds, error in frames:
            if frame is None:
                problems.append((item.path.name, tr("Not taken"), error))
            else:
                self.use_frame(item, frame, seconds)
        self.refresh()
        taken = sum(frame is not None for _, frame, _, _ in frames)
        summary = plural(taken, "Took a frame from {v0} file.", "Took frames from {v0} files.").format(v0=taken)
        if problems:
            ResultsDialog("Grab frames", summary, problems, self).exec()
        else:
            self.statusBar().showMessage(summary, 8000)

    def choose_tmdb_artwork(self):
        self.save_current()
        item = self.current
        if item is None or item.lock_artwork or not item.matched or item.tmdb_id is None:
            return
        source = item.match_source or self.metadata_source()
        key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
        if source != "tvmaze" and not key:
            QMessageBox.information(self, tr("API key needed"), tr("Add your {v0} API key in Settings first.").format(v0=SOURCE_NAMES[source]))
            return
        signature = (item.kind, item.tmdb_id, item.season, item.episode)
        languages = self.language_settings()
        series = item.values.get("series") or item.query

        def load_options():
            options = make_client(source, key, *languages).artwork_options(*signature)
            if signature[0] == "tv" and source != "tvmaze":
                still = tvmaze_still_option(make_client("tvmaze", "", *languages), series, signature[2], signature[3])
                options = [*options, still] if still else options
            return options

        self.run_worker(load_options, lambda options: self.show_artwork_options(item, signature, source, key, options),
                        key, "Loading artwork options…")

    def show_artwork_options(self, item, signature, source, key, options):
        if not any(candidate is item for candidate in self.items) or not item.matched or signature != (item.kind, item.tmdb_id, item.season, item.episode):
            return
        if not any(option.get("file_path") for option in options):
            QMessageBox.information(self, tr("Artwork"), tr("No alternative artwork is available for this title."))
            return
        dialog = ArtworkPicker(options, make_client(source, key, *self.language_settings()), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selection:
            item.custom_artwork, item.custom_artwork_type = dialog.selection
            item.custom_artwork_source = SOURCE_NAMES[dialog.selection_source]
            item.artwork_choice = "custom"
            if self.current is item:
                self.update_artwork_preview()

    def refresh_subtitles(self):
        self.subtitle_preview.setRowCount(0)
        self.subtitle_preview.setVisible(False)
        self.subtitle_summary.clear()
        if self.current is None:
            return
        if not self.subtitles.isChecked():
            self.subtitle_summary.setText(tr("Subtitle renaming is off for this batch. Turn it on above to rename matching subtitles."))
            return
        try:
            entries = subtitle_entries(self.current, self.filename.text().strip(), self.subtitle_options(), self.items)
        except OSError as error:
            self.subtitle_summary.setText(tr("Could not inspect subtitles: {v0}").format(v0=error))
            return
        self.subtitle_preview.setVisible(bool(entries))
        if not entries:
            self.subtitle_summary.setText(tr("No subtitles are linked to this file. Subtitles must be in the same folder and match this video's name or episode."))
            return
        renamed = sum(entry.destination is not None and entry.destination != entry.path for entry in entries)
        blocked = sum(entry.blocking for entry in entries)
        summary = plural(len(entries), "{v0} subtitle linked to this file: {v1} will be renamed", "{v0} subtitles linked to this file: {v1} will be renamed").format(v0=len(entries), v1=renamed)
        if blocked:
            summary += tr(" · {v0} need attention before this file can be renamed").format(v0=blocked)
        self.subtitle_summary.setText(tr(summary))
        self.subtitle_preview.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            if entry.blocking:
                status, target, details = tr("⚠ Needs attention"), "—", entry.message
            elif entry.destination is None:
                status, target, details = tr("– Not renamed"), "—", entry.message
            elif entry.destination == entry.path:
                status, target, details = tr("✓ Already named"), entry.path.name, entry.reason
            else:
                status, target, details = tr("✓ Will rename"), entry.destination.name, entry.reason or entry.message
            will_rename = entry.destination is not None and entry.destination != entry.path and not entry.blocking
            quality = "\n".join(message for _, message in entry.issues) or tr("No problems found")
            for column, text in enumerate((status, entry.path.name, target, details, quality)):
                cell = QTableWidgetItem(text.replace("\n", "; ") if column == 4 else text)
                cell.setToolTip(tr(text))
                if column == 4 and entry.issues:
                    cell.setBackground(SUBTITLE_CONCERN_COLORS[entry.issues[0][0]])
                elif column == 0 and subtitle_link_concern(entry):
                    cell.setBackground(SUBTITLE_CONCERN_COLORS[subtitle_link_concern(entry)])
                if column == 2 and will_rename:
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
                self.subtitle_preview.setItem(row, column, cell)
        header = self.subtitle_preview.horizontalHeader()
        for column, width in enumerate((150, 330, 330)):
            header.resizeSection(column, width)

    def change_current(self, row, column, previous_row, previous_column):
        self.save_current()
        self.current = self.items[row] if 0 <= row < len(self.items) else None
        self.load_current()

    def remove_selected(self):
        if self.busy:
            return
        rows = self.selected_rows()
        if not rows:
            return
        self.save_current()
        removing = [self.items[row] for row in rows]
        if any(self.item_baselines.get(id(item)) != self.item_state(item) for item in removing):
            if QMessageBox.question(self, tr("Remove files"), tr("Remove the selected files and discard their unwritten changes? The files on disk are not changed."), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        self.current = None
        for row in reversed(rows):
            removed = self.items.pop(row)
            self.queue_order = [queued for queued in self.queue_order if queued is not removed]
            self.item_baselines.pop(id(removed), None)
        self.refresh()
        if self.items:
            row = min(rows[0], len(self.items) - 1)
            self.table.selectRow(row)
            self.current = self.items[row]
        self.load_current()

    def clear_queue(self):
        if self.busy or not self.items:
            return
        self.save_current()
        if self.has_unwritten_changes() and QMessageBox.question(
            self, tr("Clear queue"), tr("Discard unwritten changes for all files and clear the queue? The original files will not be modified or deleted."),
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

    def set_busy(self, busy, message=""):
        self.busy = busy
        self.centralWidget().setEnabled(not busy)
        self.statusBar().showMessage(message)

    def run_worker(self, function, success, secret="", message="Working…", progress=False):
        self.set_busy(True, message)
        self.worker = Worker(function, secret, reports_progress=progress)
        self.worker_success = success
        self.worker.signals.finished.connect(self.worker_finished)
        self.worker.signals.failed.connect(self.worker_failed)
        self.worker.signals.progress.connect(self.update_progress)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.cancel_button.setVisible(progress)
        self.cancel_button.setEnabled(True)
        self.cancel_button.setText(tr("Cancel"))
        self.worker.start(self.pool)

    @Slot(int, int)
    def update_progress(self, done, total):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)

    def cancel_task(self):
        if self.worker is not None:
            self.worker.cancel()
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText(tr("Cancelling…"))

    def end_task(self):
        self.worker = None
        self.worker_success = None
        self.progress.setVisible(False)
        self.cancel_button.setVisible(False)
        self.set_busy(False)

    @Slot(object)
    def worker_finished(self, result):
        success = self.worker_success
        self.last_cancelled = self.worker.control.cancelled
        self.end_task()
        success(result)

    @Slot(str)
    def worker_failed(self, error):
        self.end_task()
        QMessageBox.warning(self, tr("MediaFlo"), tr(error))

    def find_matches(self):
        if self.busy:
            return
        self.save_current()
        items = self.target_items()
        if not items:
            self.statusBar().showMessage("Select one or more files to find matches for.", 8000)
            return
        keys = self.source_keys()
        languages = self.language_settings()
        by_title = self.match_episodes_by_title()

        def search_all(control):
            clients = make_clients(keys, languages)
            rows = []
            for index, item in enumerate(items):
                if control.cancelled:
                    break
                control.report(index, len(items))
                rows.append(gather_candidates(clients, item, by_title))
            control.report(len(items), len(items))
            return rows

        self.run_worker(search_all, lambda rows: self.review_matches(rows, keys), message="Searching…", progress=True)

    def review_matches(self, rows, keys):
        for item, candidates, error in rows:
            if error:
                item.status = "Match failed: " + error
            elif not candidates:
                item.status = "No matches found"
        self.refresh()
        self.load_current()
        languages = self.language_settings()
        dialog = MatchReviewDialog([(item, candidates) for item, candidates, _ in rows], keys, self, languages)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = dialog.selected()
        if not chosen:
            return

        def fetch_chosen(control):
            clients = make_clients(keys, languages)
            tvmaze = make_client("tvmaze", "", *languages)
            outcomes = []
            for index, (item, candidate) in enumerate(chosen):
                if control.cancelled:
                    break
                control.report(index, len(chosen))
                client = clients[candidate.source]
                try:
                    outcomes.append((item, candidate, fetch_candidate(client, item, candidate, tvmaze)))
                except Exception as error:
                    outcomes.append((item, candidate, client.redact(error)))
            control.report(len(chosen), len(chosen))
            return outcomes

        self.run_worker(fetch_chosen, self.batch_matched, message="Fetching metadata and artwork…", progress=True)

    def show_media_properties(self):
        if self.busy or self.current is None:
            return
        path = self.current.path
        self.run_worker(lambda: probe_media(path), lambda data: MediaPropertiesDialog(path, data, self).exec(),
                        message="Reading media properties…")

    def show_track_comparison(self):
        if self.busy or not self.items:
            return
        files = [(item.path, linked_subtitle_labels(self.subtitle_cache.get(id(item), []))) for item in self.items]
        self.run_worker(lambda: read_track_languages(files), lambda results: TrackComparisonDialog(results, self).exec(),
                        message="Comparing audio and subtitle tracks…")

    def match_all(self, only=None):
        """Match every unmatched file with the top result from all sources, or from one source when `only` is given."""
        if self.busy:
            return
        self.save_current()
        items = [item for item in self.items if not item.matched]
        if not items:
            if not self.items:
                return
            if QMessageBox.question(self, tr("Re-match all"), tr("Every file is already matched. Re-match all {v0} files? Their current matches and unapplied metadata edits will be replaced.").format(v0=len(self.items)),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            items = list(self.items)
        keys = self.source_keys()
        languages = self.language_settings()
        by_title = self.match_episodes_by_title()
        if only is not None:
            if only not in keys:
                QMessageBox.information(self, tr("API key needed"), tr("Add your {v0} API key in Settings → Metadata first.").format(v0=SOURCE_NAMES[only]))
                return
            keys = {only: keys[only]}

        def match_everything(control):
            clients = make_clients(keys, languages)
            tvmaze = make_client("tvmaze", "", *languages)
            outcomes = []
            for index, item in enumerate(items):
                if control.cancelled:
                    break
                control.report(index, len(items))
                _, candidates, error = gather_candidates(clients, item, by_title)
                if not candidates:
                    outcomes.append((item, None, error or "No matches found"))
                    continue
                candidate = candidates[0]
                client = clients[candidate.source]
                try:
                    outcomes.append((item, candidate, fetch_candidate(client, item, candidate, tvmaze)))
                except Exception as error:
                    outcomes.append((item, None, client.redact(error)))
            control.report(len(items), len(items))
            return outcomes

        self.run_worker(match_everything, self.batch_matched, message="Matching all files…", progress=True)

    def batch_matched(self, outcomes):
        rows = []
        count = 0
        for item, candidate, outcome in outcomes:
            if candidate is None or isinstance(outcome, str):
                item.status = outcome if outcome == "No matches found" else "Match failed: " + outcome
                rows.append((item.path.name, tr("Not matched"), outcome))
                continue
            use_candidate_identity(item, candidate)
            item.match_source = candidate.source
            warning = self.set_match(item, outcome)
            item.match_confidence = candidate.confidence
            if candidate.confidence == "exact":
                item.status = "Ready for review"
            else:
                item.status = "Check match: title differs — review"
                rows.append((item.path.name, tr("Check match"), tr("Matched to “{v0}”. Confirm it is correct.").format(v0=candidate.title)))
            count += 1
            if warning:
                rows.append((item.path.name, tr("Artwork missing"), warning))
        self.refresh()
        self.load_current()
        note = "Cancelled. " if self.last_cancelled else ""
        message = tr("{v0}Matched {v1} of {v2} files. Review each match and its subtitles before applying.").format(v0=note, v1=count, v2=len(outcomes))
        if rows:
            ResultsDialog("Match results", message, rows, self).exec()
        else:
            self.statusBar().showMessage(message, 8000)

    def unmatch(self):
        self.save_current()
        item = self.current
        if item is None:
            return
        if QMessageBox.question(self, tr("Unmatch file"), tr("Remove this match and restore the original filename, embedded metadata, and artwork? Unsaved edits for this file will be discarded.")) != QMessageBox.StandardButton.Yes:
            return
        item.matched = False
        item.match_signature = None
        item.match_confidence = ""
        item.match_source = ""
        item.values = item.existing.copy()
        item.proposed = {}
        item.filename = item.path.name
        item.tmdb_artwork = None
        item.tmdb_artwork_type = ""
        item.custom_artwork = None
        item.custom_artwork_type = ""
        item.custom_artwork_source = ""
        item.artwork_choice = "auto"
        item.tmdb_id = None
        item.status = "Needs a match"
        self.refresh()
        self.load_current()

    def set_match(self, item, result):
        values, artwork, image_type, warning, item.tmdb_id = result
        item.tmdb_artwork, item.tmdb_artwork_type = artwork, image_type
        item.values = {**item.existing, **values}
        item.proposed = dict(item.values)
        try:
            item.filename = proposed_filename(item, self.keep_release_tags(), self.name_templates())
        except ValueError:
            item.filename = item.path.name
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.status = "Ready for review"
        return warning

    def apply_checked(self):
        if self.busy:
            return
        self.save_current()
        selected = [item for item in self.items if item.selected]
        if not selected:
            QMessageBox.information(self, tr("Nothing selected"), tr("Check the files you want to apply."))
            return
        destination, organize_tv = self.output_location()
        sidecar = self.sidecar.isChecked()
        if not self.confirm_apply(selected, sidecar, destination, organize_tv):
            return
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
                    self, tr("Overwrite artwork?"), "These artwork sidecars may be overwritten:\n\n" + "\n".join(overwritten) + "\n\nContinue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        subtitles = self.subtitles.isChecked()
        subtitle_options = self.subtitle_options()
        write_nfo_files = self.settings.value("output/write_nfo", False, type=bool)
        backup_folder = self.recovery_root() if self.settings.value("output/write_in_place", True, type=bool) else None
        write_posters = self.settings.value("output/write_posters", False, type=bool)
        keys, languages, choices = self.source_keys(), self.language_settings(), dict(self.poster_choices)
        peers = [replace(item, values=item.values.copy()) for item in self.items]

        def apply_all(control):
            outcomes = []
            for index, item in enumerate(selected):
                if control.cancelled:
                    break
                control.report(index, len(selected))
                try:
                    warnings = apply_item(item, sidecar, subtitles, subtitle_options, peers, destination, organize_tv, write_nfo_files,
                                          backup_folder)
                    outcomes.append((item, None, warnings))
                except Exception as error:
                    item.status = "Failed: " + str(error)
                    outcomes.append((item, str(error), []))
            if write_posters and not control.cancelled:
                applied = [item for item, error, _ in outcomes if error is None]
                poster_warnings = self.write_show_posters(applied, organize_tv, keys, languages, choices)
                outcomes = [(item, error, warnings + poster_warnings.get(id(item), [])) for item, error, warnings in outcomes]
            control.report(len(selected), len(selected))
            return outcomes

        self.run_worker(apply_all, lambda outcomes: self.applied(selected, outcomes), message="Applying changes…", progress=True)

    def confirm_apply(self, selected, sidecar, destination, organize_tv):
        """Show what applying will do to each checked file. Returns True if the user chooses Apply."""
        peers = [replace(item, values=item.values.copy()) for item in self.items]
        nfo = self.settings.value("output/write_nfo", False, type=bool)
        rows = []
        for item in selected:
            try:
                plan = plan_apply(item, sidecar, self.subtitles.isChecked(), self.subtitle_options(), peers, destination, organize_tv)
                rows.append((item.path.name, describe_apply(item, plan, nfo), ""))
            except (OSError, ValueError) as error:
                rows.append((item.path.name, [], str(error)))
        lines = [plural(len(selected), "Review the changes to {v0} checked file before applying.",
                        "Review the changes to {v0} checked files before applying.").format(v0=len(selected))]
        lines.append(tr("Save location: {v0}").format(v0=destination) if destination else tr("Save location: original folders"))
        if organize_tv:
            lines.append(tr("TV files will be organized into show and season folders."))
        return ApplyPreviewDialog(rows, "\n".join(lines), self).exec() == QDialog.DialogCode.Accepted

    @staticmethod
    def state_root():
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        return Path(base or Path.home() / ".mediaflo")

    @classmethod
    def history_root(cls):
        return cls.state_root() / "history"

    @classmethod
    def recovery_root(cls):
        return cls.state_root() / "recovery"

    def recover_interrupted_writes(self):
        """Restore files whose tags were being written when MediaFlo last closed unexpectedly."""
        restored = recover_interrupted(self.recovery_root())
        if restored:
            QMessageBox.information(self, tr("Files restored"), plural(
                len(restored), "MediaFlo closed while writing tags to this file, so it was put back the way it was:",
                "MediaFlo closed while writing tags to these files, so they were put back the way they were:") + "\n\n" + "\n".join(restored))
        return restored

    def restores_queue(self):
        return self.keeps_queue and self.settings.value("session/restore_queue", True, type=bool)

    def restore_saved_queue(self):
        if self.busy or not self.restores_queue():
            return
        self.run_worker(self.queue_store.load, self.queue_restored, message="Restoring the file list…")

    def queue_restored(self, result):
        items, missing = result
        known = {str(item.path.absolute()) for item in self.items}
        restored = [item for item in items if str(item.path.absolute()) not in known]
        self.items.extend(restored)
        self.queue_order.extend(restored)
        for item in restored:
            self.item_baselines[id(item)] = self.item_state(item)
        self.refresh()
        if self.current is None and self.items:
            self.table.selectRow(0)
        message = plural(len(restored), "Restored {v0} file from your last session.", "Restored {v0} files from your last session.").format(v0=len(restored))
        if missing:
            message += " " + plural(len(missing), "{v0} file was moved or deleted and was left out.", "{v0} files were moved or deleted and were left out.").format(v0=len(missing))
        if restored or missing:
            self.statusBar().showMessage(message, 10000)

    def undo_changes(self):
        if self.busy:
            return
        batches = self.history.batches()
        if not batches:
            QMessageBox.information(self, tr("Undo"), tr("There is nothing to undo."))
            return
        dialog = UndoDialog(batches, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        batch = next(batch for batch in batches if batch["id"] == dialog.selected_id)
        blockers = self.history.blockers(batch["id"])
        if blockers:
            QMessageBox.warning(self, tr("Undo changes"), tr("“{v0}” from {v1} changed some of the same files. Undo the newer changes first.").format(
                v0=blockers[-1]["description"], v1=blockers[-1]["time"].replace("T", " ")))
            return
        if QMessageBox.question(self, tr("Undo changes"), tr("Undo “{v0}” from {v1}? Names and tags are put back as they were.").format(
                v0=batch["description"], v1=batch["time"].replace("T", " ")),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        originals = [entry["original"] for entry in batch["entries"]]
        description, problems = self.history.undo(batch["id"])
        self.add_paths(originals)
        if problems:
            QMessageBox.warning(self, tr("Undo finished with problems"), "\n".join(problems))
        else:
            self.statusBar().showMessage(tr("Undid “{v0}”.").format(v0=description), 8000)

    def applied(self, selected, outcomes):
        logs = [item.undo_log for item in selected if item.status in {"Done", "Done with warning"} and item.undo_log]
        if logs:
            self.history.record(plural(len(logs), "Applied {v0} file", "Applied {v0} files").format(v0=len(logs)), logs)
        for item in selected:
            if item.status in {"Done", "Done with warning"}:
                self.item_baselines[id(item)] = self.item_state(item)
        removed = self.remove_finished(selected) if self.settings.value("queue/remove_finished", True, type=bool) else 0
        self.refresh()
        if removed and self.current is None and self.items:
            self.table.selectRow(0)
            self.current = self.items[0]
        self.load_current()
        done = sum(1 for _, error, _ in outcomes if error is None)
        rows = []
        for item, error, warnings in outcomes:
            if error is not None:
                rows.append((item.path.name, tr("Failed"), error))
            elif warnings:
                rows.append((item.path.name, tr("Done with warning"), "\n".join(warnings)))
        if self.last_cancelled:
            rows.extend((item.path.name, tr("Not applied"), tr("Cancelled before this file was processed."))
                        for item in selected[len(outcomes):])
        summary = tr("Completed {v0} of {v1} files.").format(v0=done, v1=len(selected))
        if self.last_cancelled:
            summary = "Cancelled. " + summary
        if removed:
            summary += " " + plural(removed, "{v0} finished file was removed from the list.", "{v0} finished files were removed from the list.").format(v0=removed)
        if rows:
            ResultsDialog("Apply results", summary, rows, self).exec()
        else:
            self.statusBar().showMessage(summary, 8000)

    def remove_finished(self, items):
        """Take files that were applied without problems out of the list. Returns how many were removed."""
        finished = {id(item) for item in items if item.status == "Done"}
        if not finished:
            return 0
        if self.current is not None and id(self.current) in finished:
            self.current = None
        self.items = [item for item in self.items if id(item) not in finished]
        self.queue_order = [item for item in self.queue_order if id(item) not in finished]
        for key in finished:
            self.item_baselines.pop(key, None)
        return len(finished)

    def closeEvent(self, event):
        if self.busy:
            QMessageBox.information(self, tr("MediaFlo"), tr("Please wait for the current operation to finish."))
            event.ignore()
            return
        self.save_current()
        if self.restores_queue():
            try:
                self.queue_store.save(self.items)
            except OSError as error:
                QMessageBox.warning(self, tr("MediaFlo"), tr("The file list could not be saved: {v0}").format(v0=error))
        elif self.keeps_queue:
            self.queue_store.clear()
        if not self.restores_queue() and self.has_unwritten_changes():
            answer = QMessageBox.question(
                self, tr("Unwritten changes"), tr("You have changes that have not been applied to your files. Close MediaFlo and discard them?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.save_queue_splitter()
        self.save_queue_header()
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.sync()
        event.accept()

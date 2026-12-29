"""The main window: the file list, its toolbar and filters, settings, and background tasks. The review tabs,
naming, matching, and applying live in the ui_* modules it is built from."""

import os
import shlex
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from PySide6.QtCore import (QAbstractNativeEventFilter, QByteArray, QEvent, QItemSelection, QItemSelectionModel, QObject, QPoint, QProcess,
                            QRect, QSettings, QSize, QStandardPaths, QThreadPool, QTimer, QUrl, Qt, Slot)
from PySide6.QtGui import (QActionGroup, QCloseEvent, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon, QKeySequence,
                           QPainter, QPixmap, QShortcut, QStandardItem)
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QSystemTrayIcon

from .i18n import plural, tr
from .icons import ICONS
from . import __version__, appsettings, automation, autostart, custom_fields, keystore, lazy, library, mediaserver, metadata_cache, pickers, queue_rules, plugin_apps, plugin_badges, plugin_events, plugin_idle, plugin_index, plugin_metadata, plugin_upload, plugin_watch, remote, system_package, tray
from .core import (match_flags, match_flag_summary, score_text, DEFAULT_TAG_DELIMITERS, DEFAULT_TEMPLATES, FIELDS, collect, collect_sidecars, companion_folds, guess, item_collection, parse_labels,
                   pending_change,
                   set_tag_delimiters, read_existing, sidecar_kind, subtitle_concern, subtitle_entries, unlinked_sidecars)
from .cards import set_banner
from .footer_view import AppFooter
from .header_view import AppHeader
from .queue_view import QueueView
from .dialogs import SettingsDialog, natural_filename_key, BatchEditDialog, CommandPalette, RenumberEpisodesDialog, ResultsDialog, save_button_labels, show_welcome
from .artwork import planned_artwork
from .automation_activity import ActivityDialog, ActivityLog, status as automation_words
from .taskbar_progress import BUSY as TASKBAR_BUSY, TaskbarProgress, WindowsProgress
from .history import History
from .fileops import same_drive
from .inplace import fast_start as is_fast_start
from .properties import read_media_details, size_text
from .plugins import (ISOLATE_KEY, OFF_KEY, ORDER_KEY, UPDATE_FOLDER_KEY, accepts_files, plugins_isolated, configured_plugins, load_plugin,
                      saved_order, tray_key, turned_off, update_key)
from .transcode import SOURCE_SUFFIXES, TranscoderDialog, metadata_state
from .inplace import recover_interrupted
from .jobs import JobQueue
from .plugin_flyout import PluginFlyout
from .queue_flyout import QueueFlyout, duration_words, size_words
from .queue_store import QueueStore
from .menus import Menu
from .shell import Shell, Splitter
from .state_controls import Button, Control, Label, LineEdit, Progress, StatusLine, Switch, TextArea
from .updates import (download, fetch_latest, fetch_plugin_updates, folder_plugin_updates, install_plugin, install_plugin_archive,
                      installer_name, is_newer, merge_plugin_updates)
from .queue_table import BADGE_ROLE, DETAIL_ROLE, MATCH_FLAG_ROLE, PILL_ROLE, PLUGIN_BADGE_ROLE, DropTable
from .quick import Theme, dialog_parent
from .theme import ThemeController
from .workers import Worker
from .ui_apply import Applying
from .ui_helpers import (LOW_CONFIDENCE, LOW_CONFIDENCE_BACKGROUND, QUEUE_FILTERS, SUBTITLE_CONCERN_COLORS,
                         display_status, fast_start_state, gather_candidates, linked_subtitle_labels, queue_state, review_issues, sidecar_pill,
                         settings_link_html, settings_page, subtitle_pill, subtitle_problem_lines)
from .ui_matching import Matching
from .ui_naming import Naming
from .ui_remote import RemoteControl
from .ui_review import ReviewTabs

# Other modules and tests import these helpers from here.
__all__ = ["MainWindow", "gather_candidates", "linked_subtitle_labels"]

# Narrower than this, the details go under the file list instead of beside it.
STACK_BELOW_WIDTH = 1080


def confirm_stop(title, text):
    """Ask before quitting stops work in progress. Keeping it running is the default, so it takes a deliberate click."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, text)
    stop = box.addButton(tr("Close and stop it"), QMessageBox.ButtonRole.DestructiveRole)
    keep = box.addButton(tr("Keep working"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(keep)
    box.setEscapeButton(keep)
    box.exec()
    return box.clickedButton() is stop


def logos_pixmap(icons):
    """The `icons` for a message box: one at 64 pixels, or up to four at 30 pixels, two to a row. None for none."""
    icons = [icon for icon in icons if not icon.isNull()][:4]
    if len(icons) < 2:
        return icons[0].pixmap(64, 64) if icons else None
    size, gap = 30, 4
    ratio = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1.0
    rows = (len(icons) + 1) // 2
    pixmap = QPixmap(round((2 * size + gap) * ratio), round((rows * size + (rows - 1) * gap) * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    for index, icon in enumerate(icons):
        icon.paint(painter, (index % 2) * (size + gap), (index // 2) * (size + gap), size, size)
    painter.end()
    return pixmap


def file_size(item):
    """A listed file's size in bytes, or 0 when it cannot be read."""
    try:
        return item.path.stat().st_size
    except OSError:
        return 0


class TaskbarButtonFilter(QAbstractNativeEventFilter):
    """On Windows, the taskbar button can be made again (when Explorer restarts); its progress is shown again then."""

    def __init__(self, window):
        super().__init__()
        self.window = window

    def nativeEventFilter(self, event_type, message):
        progress = self.window.taskbar_progress.backend
        if isinstance(progress, WindowsProgress) and bytes(event_type) == b"windows_generic_MSG" and progress.is_button_created(message):
            QTimer.singleShot(0, self.window, self.window.resend_taskbar_progress)
        return False, 0


class PaintOnce(QObject):
    """Runs `action` on the turn of the event loop after `widget` first paints, or after `limit` milliseconds if it never
    does, then goes away."""

    def __init__(self, widget, action, limit=1500):
        super().__init__(widget)
        self.action = action
        self.done = False
        widget.installEventFilter(self)
        QTimer.singleShot(limit, self, self.run)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Paint:
            self.run()
        return False

    def run(self):
        if not self.done:
            self.done = True
            QTimer.singleShot(0, self.action)
            self.deleteLater()


class MainWindow(ReviewTabs, Naming, Matching, Applying, RemoteControl, QObject):
    """The main window. Main.qml draws all of it (see shell.py); this object keeps its state and logic, and offers the
    few window functions callers use (show, close, geometry, and so on), which act on the QML window."""

    def __init__(self, check_updates=False, restore_queue=False, automate=False, defer_startup=False):
        """`defer_startup` is for a launch that shows its first window before MediaFlo has finished starting, as the real
        app does: the tray icon, the plugins' metadata sources, and what only the main window needs (the saved file
        list, the missing-key note) wait until finish_startup() and until the main window is first shown."""
        super().__init__()
        self.setObjectName("mainController")
        self.status_line = StatusLine(self)
        self.quick_window = None
        self._title = tr("MediaFlo {v0}").format(v0=__version__)
        self._icon = QIcon(str(Path(__file__).with_name("assets") / "mediaflo.svg"))
        self._size = QSize(1250, 850)
        self.shown_once = False
        self.defer_startup = defer_startup
        # finish_startup() has run, and the main window's own startup work (complete_main_startup) has been started.
        self.startup_finished = not defer_startup
        self.main_startup_done = not defer_startup
        # The saved file list is left on disk until the main window is first shown, or another computer asks for it.
        self.queue_restore_pending = False
        self.settings = QSettings()
        self.plugin_dialogs = {}
        # Looks for hidden, idle plugin windows to close while any plugin window exists (plugin_idle).
        self.plugin_idle_timer = QTimer(self)
        self.plugin_idle_timer.setInterval(plugin_idle.CHECK_MS)
        self.plugin_idle_timer.timeout.connect(self.unload_idle_plugins)
        self.settings_dialog = None
        self.pending_plugin_reloads = set()
        # Plugin updates the last check found, by plugin identifier, which each plugin's About popup offers.
        self.known_plugin_updates = {}
        self.plugin_reloads = {}
        self.load_configured_plugin()
        set_tag_delimiters(self.settings.value("filenames/tag_delimiters", DEFAULT_TAG_DELIMITERS, type=str))
        # Saved metadata answers serve when the sources can't be reached, or always with Work offline on.
        metadata_cache.configure(self.settings)
        Worker(metadata_cache.prune).start()
        self.theme = ThemeController.shared(QApplication.instance(), self.settings)
        self.pool = QThreadPool.globalInstance()
        self.items = []
        self.queue_order = []
        self.item_baselines = {}
        # Labels to give files read again after an Undo, by path.
        self.restored_labels = {}
        self.subtitle_cache = {}
        self.current = None
        self.busy = False
        self.worker = None
        self.worker_success = None
        self.last_cancelled = False
        self.jobs = JobQueue(self.pool, self)
        # Automation runs only in the real app, not in tests or the smoke test, and only when turned on in Settings.
        self.automate = automate
        self.automation_worker = None
        self.taskbar_progress = TaskbarProgress(self)
        self.automation_paused = False
        self.tray = None
        self.plugin_notification_icon = None
        self.plugin_notification_timer = QTimer(self)
        self.plugin_notification_timer.setSingleShot(True)
        self.plugin_notification_timer.timeout.connect(self.hide_plugin_notification_icon)
        self.automation_owner = automation.Owner()
        self.automation_owned = False
        # What the running look and the recent ones did, for the status bar and the Automation activity window.
        self.automation_log = ActivityLog(self)
        self.activity_dialog = None
        self.quitting = False
        self.automation_timer = QTimer(self)
        self.automation_timer.timeout.connect(self.run_automation)
        if automate:
            QApplication.instance().commitDataRequest.connect(self.session_ending)
            plugin_apps.refresh(self.plugins)
        self.close_when_written = False
        self.ending_session = False
        self.details_reading = set()
        self.next_issue_cursor = None
        self.review_issue_count = 0
        # Each show's own episode orders, by core.order_key(), looked up once a session, and the Episode order menu
        # open while they are.
        self.show_orders = {}
        self.show_orders_loading = set()
        self.open_order_menu = None
        self.result_windows = []
        self.editors = {}
        self.locks = {}
        self.field_notes = {}
        self.reset_buttons = {}
        self.update_worker = None
        self.update_manual = False
        self.history = History(self.history_root(), self.undo_retention(), appsettings.keep_fast_start(self.settings))
        try:
            self.history.prune()
        except (OSError, ValueError):
            # An unreadable history is left as it is; Undo says so when it is opened.
            pass
        self.keeps_queue = restore_queue
        self.poster_choices = {}
        # Poster sets saved to be written with their videos, by poster_sets.poster_set_key().
        self.queued_poster_sets = {}
        self.queue_store = QueueStore(self.state_root() / "queue")
        self.build_ui()
        self.build_shortcuts()
        if restore_queue and defer_startup:
            self.queue_restore_pending = True
        elif restore_queue:
            QTimer.singleShot(0, self.restore_saved_queue)
        if check_updates and self.settings.value("updates/check_on_start", True, type=bool):
            QTimer.singleShot(3000, lambda: self.start_update_check(manual=False))
        self.restore_window_rect()
        if not defer_startup:
            self.refresh_key_banner()
        self.schedule_automation()
        self.setup_remote(start=not defer_startup)
        plugin_upload.activity_hub().changed.connect(self.sync_plugin_activity)
        if automate:
            # Transfers a plugin left unfinished when MediaFlo last quit carry on, once the window is up.
            QTimer.singleShot(2000, self, self.resume_plugin_uploads)
        self.prepare_library()
        if automate and automation.options(self.settings).enabled:
            # The first look comes soon after opening rather than a whole interval later.
            QTimer.singleShot(30_000, self.run_automation)

    def build_ui(self):
        # The whole window is Main.qml; what it shows is kept here in plain objects and menus.Menu, which it mirrors.
        self.shell = Shell(self, self)
        # The logo, the name, and the step trail are drawn in QML. Each step shows the files at that step, with how
        # many there are; the first one with files is the current step.
        self.header_view = AppHeader(self.shell)
        self.header_view.trail.activated.connect(self.go_to_step)
        self.update_steps(self.group_counts())
        self.key_banner = Control(parent=self)
        self.banner_text = Label(rich=True, parent=self)
        self.key_banner_dismissed = False
        for control in (self.key_banner, self.banner_text):
            self.shell.bridge.watch(f"banner{id(control)}", control)

        self.splitter = Splitter(parent=self)
        state = self.settings.value("layout/split")
        fraction = state if isinstance(state, (int, float, str)) else Splitter.legacy_fraction(self.settings.value("layout/split_state"))
        try:
            self.splitter.setFraction(float(fraction))
        except (TypeError, ValueError):
            pass
        self.splitter.changed.connect(self.shell.bridge.splitChanged)
        self.splitter.splitterMoved.connect(self.save_queue_splitter)
        self.build_queue_pane()
        self.build_inspector()
        for key, control in (("search", self.search_button), ("match_all", self.match_all_button)):
            self.shell.bridge.watch(key, control)

        # The footer and the status line are drawn in QML; these objects are the state it shows, so the rest of the
        # window sets them as it would widgets.
        self.move_files = Switch("", self.settings.value("output/move_files", True, type=bool), parent=self)
        self.move_files.toggled.connect(lambda checked: (self.settings.setValue("output/move_files", checked), self.refresh()))
        # Where moved files go inside the save location, so it sits beside the switch that moves them.
        self.target_menu = Menu(self)
        self.target_menu.aboutToShow.connect(lambda: self.fill_target_menu(self.target_menu))
        self.collection_menu = Menu(self)
        self.collection_menu.aboutToShow.connect(lambda: self.fill_collection_menu(self.collection_menu))
        self.collection_button = Button("", tr("Choose the collection folder the selected files are moved into"), parent=self)
        self.move_files.toggled.connect(self.collection_button.setEnabled)
        self.collection_button.setEnabled(self.move_files.isChecked())
        self.refresh_move_option()
        self.refresh_collection_option()
        self.apply_warning = Label(parent=self)
        self.apply_count = Label(parent=self)
        self.apply_button = Button(tr("Apply selected files"), tr("Write the selected files (Ctrl+Return)"), parent=self)
        self.apply_button.clicked.connect(self.apply_checked)
        self.footer_view = AppFooter(self.shell, self)
        self.summary_label = Label(parent=self)
        self.progress = Progress(self)
        self.progress.setVisible(False)
        self.cancel_button = Button(tr("Cancel"), parent=self)
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self.cancel_task)
        # What automation is doing, or when it looks next; clicking it shows each file of the recent looks.
        self.automation_button = Button(parent=self)
        self.automation_button.setAccessibleDescription(tr("What automation is doing. Click to see each file it is working on."))
        self.automation_button.clicked.connect(self.show_automation_activity)
        self.automation_button.setVisible(False)
        self.automation_log.changed.connect(self.update_automation_status)
        # The write queue: what is being written now and what waits its turn.
        self.jobs_progress = Progress(self)
        self.jobs_progress.setVisible(False)
        self.jobs_menu = Menu(self)
        self.jobs_menu.aboutToShow.connect(self.fill_jobs_menu)
        self.jobs_button = Button(parent=self)
        self.jobs_button.setAccessibleDescription(tr("Files being written, one job at a time. Click to stop or remove a job."))
        self.jobs_button.setVisible(False)
        # Hovering over the queue's progress shows the details of the running job and what waits.
        self.jobs_flyout = QueueFlyout(self.shell, self)
        # Hovering over a busy plugin's pill shows its current file, time spent, time left, and frame rate.
        self.plugin_flyout = PluginFlyout(self.shell, self)
        self.status_line.messageChanged.connect(self.sync_footer)
        for control in (self.move_files, self.collection_button, self.apply_warning, self.apply_count, self.apply_button,
                        self.summary_label, self.progress, self.cancel_button, self.automation_button, self.jobs_progress,
                        self.jobs_button):
            control.changed.connect(self.sync_footer)
        self.jobs.changed.connect(self.jobs_changed)
        self.jobs.progressed.connect(self.update_jobs_status)
        self.jobs.failed.connect(self.job_failed)
        self.update_summary()
        self.update_episode_fields()
        self.footer_view.bridge.sync()
        self.shell.bridge.sync()
        Theme.shared().buttonLabelsChanged.connect(self.shell.bridge.sync)

        self.quick_window = self.shell.load()
        self.quick_window.setTitle(self._title)
        self.quick_window.setIcon(self._icon)
        self.quick_window.resize(self._size)
        self.quick_window.widthChanged.connect(lambda _width: self.fit_layout_to_width())
        self.quick_window.visibleChanged.connect(self.visibility_changed)
        QApplication.instance().fontChanged.connect(self.font_changed)
        if sys.platform == "win32":
            self.taskbar_filter = TaskbarButtonFilter(self)
            QApplication.instance().installNativeEventFilter(self.taskbar_filter)
        # Every dialog opened while this window is up stays over it.
        pickers.keep_dialogs_over_window()

    def toast(self, text, level="good", milliseconds=6000):
        """Shows the outcome of something done, such as files added or applied, in a note that floats over the bottom
        of the window and fades away, rather than in the status line. `level` is good, warning, bad, or info."""
        self.shell.bridge.show_toast(text, level, milliseconds)

    def shell_state(self):
        """What Main.qml shows, from the window's controls: see shell.ShellBridge."""
        def button(key, control):
            return {"key": key, "text": control.text().replace("&&", "&"), "icon": control.icon, "tip": control.toolTip(),
                    "enabled": control.isEnabled(), "visible": control.isVisible(), "role": control.role,
                    "accessible": control.accessibleName() or control.text()}

        toolbar = [button(key, getattr(self, name)) for key, name in self.toolbar_order]
        filters = [{"key": key, "text": button.text(), "checked": button.isChecked(), "visible": button.isVisible()}
                   for key, button in self.filter_buttons.items()]
        return {
            "busy": self.busy,
            "pluginButtons": self.plugin_buttons(),
            "pluginIcons": self.plugin_icons(),
            "pluginSetupLabel": tr("Add plugins"),
            "pluginSetupTip": tr("Open plugin settings. Enabled plugins will appear here."),
            "pluginSuggest": self.settings.value("plugins/suggest", True, type=bool),
            "pluginIndicator": self.settings.value("plugins/activity_indicator", "ring", type=str),
            "words": self.shell_words,
            "remote": self.remote_button_state(),
            "flow": self.flow_button_state(),
            "launcher": self.launcher_state(),
            "toolbar": toolbar,
            "filters": filters,
            "filterButton": {"checked": self.queue_filter_button.isChecked(), "tip": self.queue_filter_button.toolTip(),
                             "accessible": self.queue_filter_button.accessibleName(),
                             "placeholder": self.queue_filter_text.placeholderText(), "clear": tr("Clear search")},
            "sort": {"text": self.sort_button.text(), "tip": self.sort_button.toolTip(), "accessible": self.sort_button.accessibleName()},
            "banner": {"visible": self.key_banner.isVisible(), "html": self.banner_text.text(), "open": tr("Open Settings"),
                       "dismissTip": tr("Hide"), "dismissName": tr("Hide the key notice")},
        }

    def statusBar(self):
        """The status line's message, which the QML footer shows; there is no QStatusBar."""
        return self.status_line

    def sync_footer(self, *_):
        view = getattr(self, "footer_view", None)
        if view is not None:
            view.bridge.schedule()

    def open_jobs_menu(self, anchor=None):
        """Open the write queue's menu above `anchor` (a global QRect), or above the queue chip."""
        if not self.jobs.active:
            return
        if anchor is None:
            anchor = self.footer_view.jobs_rect()
        self.jobs_menu.popup(anchor.topLeft())

    def build_queue_pane(self):
        """The toolbar, the filter chips with the name filter and the sort menu, and the file list; QueuePane.qml
        draws them."""
        self.shell_words = {"title": tr("MediaFlo"), "undo": tr("Undo"), "undoTip": tr("Undo"),
                            "settings": tr("Settings"), "settingsTip": tr("Settings"), "review": tr("File review"),
                            "remote": tr("MediaFlo Remote"), "flow": tr("Flow"),
                            "remoteTip": tr("See and control MediaFlo on another of your computers over Tailscale.")}
        add_menu = Menu(self)
        add_files = add_menu.addAction(tr("Add files"), self.add_files)
        add_files.setShortcut(QKeySequence("Ctrl+O"))
        add_files.setProperty("menuIcon", "file")
        scan_folder = add_menu.addAction(tr("Scan folder"), self.add_folder)
        scan_folder.setShortcut(QKeySequence("Ctrl+Shift+O"))
        scan_folder.setProperty("menuIcon", "folder")
        self.add_button = Button(tr("Add ▾"), tr("Add files (Ctrl+O) or scan a folder (Ctrl+Shift+O)"), "add", parent=self)
        self.add_button.role = "primary"
        self.add_button.setMenu(add_menu)
        self.remove_button = Button(tr("Remove"), tr("Remove the selected files from the list (Delete). Files on disk are not changed."),
                                    "trash", parent=self)
        self.remove_button.clicked.connect(self.remove_selected)
        # The More menu is grouped by what each option touches: the selected files' details, the files on disk,
        # automation, and the list itself.
        more_menu = Menu(self)
        more_menu.setToolTipsVisible(True)
        self.batch_edit_action = more_menu.addAction(tr("Edit fields…"), self.batch_edit)
        self.batch_edit_action.setShortcut(QKeySequence("Ctrl+E"))
        self.batch_edit_action.setToolTip(tr("Set the same series, season, genre, or other field in every selected file."))
        self.renumber_action = more_menu.addAction(tr("Renumber episodes…"), self.renumber_episodes)
        self.renumber_action.setToolTip(tr("Number the embedded episode tags of the selected files in list order. "
                                           "The match and filenames are not changed."))
        self.batch_rename_action = more_menu.addAction(tr("Batch rename…"), self.batch_rename)
        self.batch_rename_action.setShortcut(QKeySequence("Ctrl+B"))
        self.labels_menu = more_menu.addMenu(tr("Labels"))
        self.labels_menu.aboutToShow.connect(lambda: self.fill_labels_menu(self.labels_menu))
        self.episode_order_menu = more_menu.addMenu(tr("Episode order"))
        self.episode_order_menu.aboutToShow.connect(lambda: self.fill_episode_order_menu(self.episode_order_menu))
        more_menu.addSeparator()
        self.cleanup_menu = more_menu.addMenu(tr("Clean up subtitles"))
        self.cleanup_menu.aboutToShow.connect(lambda: self.fill_cleanup_menu(self.cleanup_menu))
        self.fast_start_action = more_menu.addAction(tr("Make fast start"), self.make_fast_start)
        self.fast_start_action.setToolTip(tr("Write the selected MP4s again with their index first, so they play while they download or stream. "
                                             "No match is needed, and nothing else about them changes."))
        self.reread_details_action = more_menu.addAction(tr("Re-read video details"), self.reread_details)
        self.reread_details_action.setToolTip(tr("Read details again for selected videos whose details could not be read."))
        self.health_action = more_menu.addAction(tr("Health check…"), self.health_check)
        self.health_action.setToolTip(tr("Look for files that are not fast start, audio with no language, no single default audio track, "
                                         "or duplicates, and fix them in one go."))
        self.library_check_action = more_menu.addAction(tr("Check the library…"), self.check_library)
        self.library_check_action.setToolTip(tr("Look over the shows and movies in the save location for episodes there twice, gaps in "
                                                "a season, episodes in the wrong season folder, and movie folders with more than one copy."))
        more_menu.addSeparator()
        self.automation_action = more_menu.addAction(tr("Run automation now"), lambda: self.run_automation(manual=True))
        self.automation_action.setToolTip(tr("Look through the watched folders now and apply what can be applied on its own."))
        automation_activity = more_menu.addAction(tr("Automation activity…"), self.show_automation_activity)
        automation_activity.setToolTip(tr("See what automation is doing now, file by file, and what its recent looks did."))
        flow_action = more_menu.addAction("AutomationFlo…", self.show_flow_window)
        flow_action.setShortcut(QKeySequence("Ctrl+Shift+F"))
        flow_action.setToolTip(tr("See how files move into, through, and out of MediaFlo, with your plugins."))
        remote_action = more_menu.addAction(tr("MediaFlo Remote…"), self.show_remote_window)
        remote_action.setShortcut(QKeySequence("Ctrl+Shift+R"))
        remote_action.setToolTip(tr("See and control MediaFlo on another of your computers over Tailscale."))
        more_menu.addSeparator()
        self.clear_queue_action = more_menu.addAction(tr("Clear queue"), self.clear_queue)
        self.clear_queue_action.setToolTip(tr("Clear the list. Files on disk are not touched."))
        self.clear_queue_action.setEnabled(False)
        for action, icon in ((self.batch_edit_action, "edit"), (self.renumber_action, "sort"), (self.batch_rename_action, "rename"),
                             (self.labels_menu.menuAction(), "tag"), (self.episode_order_menu.menuAction(), "tv"),
                             (self.cleanup_menu.menuAction(), "wand"), (self.fast_start_action, "bolt"),
                             (self.reread_details_action, "info"), (self.health_action, "check"), (self.library_check_action, "search"),
                             (self.automation_action, "play"), (automation_activity, "history"), (flow_action, "flow"), (remote_action, "remote"),
                             (self.clear_queue_action, "clear")):
            action.setProperty("menuIcon", icon)
        self.more_button = Button(tr("More ▾"), tr("Edit, renumber, or rename the selected files, fix them on disk, run automation, "
                                                   "or clear the queue"), parent=self)
        self.more_button.setMenu(more_menu)
        # Matching is the step after adding files, so its buttons sit beside Add; the overflow menu comes last.
        self.toolbar_order = [("add", "add_button"), ("search", "search_button"), ("match_all", "match_all_button"),
                              ("remove", "remove_button"), ("more", "more_button")]
        self.filter_buttons = {}
        self.filter_group = []
        for key, label in QUEUE_FILTERS:
            button = Button(tr(label), parent=self)
            button.role = "chip"
            button.setCheckable(True)
            button.join(self.filter_group)
            button.setChecked(key == "all")
            button.clicked.connect(self.apply_queue_filter)
            self.filter_buttons[key] = button
            self.shell.bridge.watch(f"filter_{key}", button)
        self.queue_filter_button = Button("", tr("Search"), "search", parent=self)
        self.queue_filter_button.role = "chip"
        self.queue_filter_button.setCheckable(True)
        self.queue_filter_button.setAccessibleName(tr("Filter files by name"))
        self.queue_filter_text = LineEdit(placeholder=tr("Filter files… or codec:hevc, length:>90"), parent=self)
        self.queue_filter_text.setAccessibleName(tr("Filter files by name or by rules"))
        self.queue_filter_open = False
        self.queue_filter_text.textChanged.connect(self.apply_queue_filter)
        self.queue_filter_text.textChanged.connect(self.update_queue_filter_button)
        self.queue_filter_text.textChanged.connect(lambda _text: self.shell.bridge.filterTextChanged.emit())
        self.queue_filter_text.returnPressed.connect(self.close_queue_filter)
        sort_menu = Menu(self)
        self.sort_group = QActionGroup(self)
        self.sort_actions = {}
        for short, label, value in (("Name A–Z", "Original name A–Z", "original_asc"), ("Name Z–A", "Original name Z–A", "original_desc"),
                                    ("New name A–Z", "Proposed name A–Z", "new_asc"), ("New name Z–A", "Proposed name Z–A", "new_desc"),
                                    ("Largest first", "Size, largest first", "size_desc"), ("Smallest first", "Size, smallest first", "size_asc"),
                                    ("Queue order", "Queue order", "queue")):
            action = sort_menu.addAction(tr(label))
            action.setCheckable(True)
            action.setData((value, tr(short)))
            action.triggered.connect(lambda _checked=False, value=value: self.choose_sort(value))
            self.sort_group.addAction(action)
            self.sort_actions[value] = action
        self.sort_button = Button("", tr("Sort"), "sort", parent=self)
        self.sort_button.role = "chip"
        self.sort_button.setMenu(sort_menu)
        self.show_sort("original_asc")
        for key, control in (("add", self.add_button), ("remove", self.remove_button), ("more", self.more_button),
                             ("queue_filter", self.queue_filter_button), ("sort", self.sort_button)):
            self.shell.bridge.watch(key, control)
        self.table = DropTable(self)
        self.table.customContextMenuRequested.connect(self.show_queue_menu)
        self.table.dropped.connect(self.add_paths)
        self.table.rowMoveRequested.connect(self.move_queue_row)
        self.table.currentCellChanged.connect(self.change_current)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.table.cellClicked.connect(self.open_subtitle_details)
        self.table.removeRequested.connect(self.remove_selected)
        table_header = self.table.horizontalHeader()
        header_state = self.settings.value("queue/header_state_v2")
        if isinstance(header_state, QByteArray):
            table_header.restoreState(header_state)
            # A layout saved before the Size column existed gets it at its end; it goes before Subtitles instead, once.
            if not self.settings.value("queue/size_column", False, type=bool):
                table_header.moveSection(table_header.visualIndex(5), table_header.visualIndex(3))
        self.settings.setValue("queue/size_column", True)
        # A layout saved by 1.0.0 still shows the check box column, which selecting files replaced.
        table_header.setMinimumSectionSize(24)
        self.table.setColumnHidden(0, True)
        table_header.sectionMoved.connect(self.save_queue_header)
        table_header.sectionResized.connect(self.save_queue_header)
        self.queue_view = QueueView(self.shell, self.table)
        self.queue_view.bridge.addFilesRequested.connect(lambda: self.add_files())
        self.queue_view.bridge.scanFolderRequested.connect(lambda: self.add_folder())
        self.queue_view.bridge.pluginsRequested.connect(lambda: self.configure(page="plugins"))
        self.queue_view.bridge.renameRequested.connect(self.rename_in_list)
        self.queue_view.bridge.set_plugin_hint(self.suggest_plugins())

    def start_update_check(self, manual=True):
        self.update_manual = manual
        self.update_worker = Worker(fetch_latest)
        self.update_worker.signals.finished.connect(self.update_checked)
        self.update_worker.signals.failed.connect(self.update_failed)
        self.update_worker.start()

    @Slot(object)
    def update_checked(self, latest):
        self.update_worker = None
        self.answer_update_check(latest)
        self.start_plugin_update_check()

    def answer_update_check(self, latest):
        if not is_newer(latest["version"]):
            if self.update_manual:
                QMessageBox.information(None, tr("Up to date"), tr("You have the latest version ({v0}).").format(v0=__version__))
            return
        if not self.update_manual and self.settings.value("updates/last_offered", "", type=str) == latest["version"]:
            return
        self.settings.setValue("updates/last_offered", latest["version"])
        self.offer_update(latest)

    @Slot(str)
    def update_failed(self, message):
        self.update_worker = None
        if self.update_manual:
            QMessageBox.warning(None, tr("Update check failed"), tr("MediaFlo could not check for updates: {v0}").format(v0=message))
        self.start_plugin_update_check()

    def plugin_update_job(self, folder=None, unreadable=None):
        """A job finding plugin updates: newer releases on GitHub of plugins whose manifest names a repository, and
        newer release .zip files of installed plugins in the plugin updates folder, `folder` or the saved one. None
        when there is nowhere to look."""
        folder = (self.settings.value(UPDATE_FOLDER_KEY, "", type=str) if folder is None else folder).strip()
        plugins = [plugin for plugin in getattr(self, "plugins", []) if plugin.version]
        online = [plugin for plugin in plugins if plugin.updates]
        if not online and not (folder and plugins):
            return None
        return lambda: merge_plugin_updates(folder_plugin_updates(plugins, folder) if folder else [],
                                            fetch_plugin_updates(online, unreadable=unreadable) if online else [])

    def start_plugin_update_check(self):
        """After MediaFlo's own check, look for newer releases of plugins."""
        job = self.plugin_update_job()
        if job is None:
            return
        self.plugin_update_worker = Worker(job)
        self.plugin_update_worker.signals.finished.connect(self.plugin_updates_checked)
        self.plugin_update_worker.start()

    def remember_plugin_updates(self, found):
        for item in found:
            self.known_plugin_updates[item["id"]] = item
            self.show_plugin_update(item["id"])

    def known_plugin_update(self, plugin):
        """The update found for `plugin`, while it is still newer than the installed version, or {}."""
        update = self.known_plugin_updates.get(plugin.identifier, {})
        return update if plugin.version and is_newer(update.get("version", "0"), plugin.version) else {}

    def show_plugin_update(self, identifier):
        for dialog in self.plugin_dialogs.values():
            if dialog.plugin.identifier == identifier:
                dialog.set_state(pluginUpdate=self.known_plugin_update(dialog.plugin))

    @Slot(object)
    def plugin_updates_checked(self, found):
        self.plugin_update_worker = None
        self.remember_plugin_updates(found)
        offered = [item for item in found if self.update_manual
                   or self.settings.value(f"plugins/last_offered/{item['id']}", "", type=str) != item["version"]]
        for item in offered:
            self.settings.setValue(f"plugins/last_offered/{item['id']}", item["version"])
        if offered:
            self.offer_plugin_updates(offered)
        elif self.update_manual and not found:
            # Asked for: say the plugins were checked too, not only MediaFlo.
            self.toast(tr("Your plugins are up to date."))

    def offer_plugin_updates(self, found, installed=None):
        """Offer `found` plugin updates; `installed(plugin, problem)`, when given, is told as each one finishes, after
        the plugins reload, so an open Settings window can show the new version."""
        box = QMessageBox()
        box.setWindowTitle(tr("Plugin update available") if len(found) == 1 else tr("Plugin updates available"))
        logos = {plugin.identifier: plugin.logo for plugin in self.plugins if plugin.logo}
        pixmap = logos_pixmap([QIcon(str(logos[item["id"]])) for item in found if item.get("id") in logos])
        if pixmap is not None:
            box.setIconPixmap(pixmap)
        box.setText("\n".join(tr("{v0} {v1} is available. You have {v2}.").format(v0=item["name"], v1=item["version"], v2=item["current"])
                              for item in found))
        root = self.installed_plugins_root().resolve()
        # Plugins MediaFlo installed itself it can update itself; others live where you keep them.
        installable = [item for item in found if Path(item.get("folder", "")).resolve().parent == root]
        install_button = box.addButton(tr("Install update") if len(installable) == 1 else tr("Install updates"),
                                       QMessageBox.ButtonRole.AcceptRole) if installable else None
        pages = [item for item in found if item.get("page")]
        page_button = box.addButton(tr("Release page") if len(pages) == 1 else tr("Release pages"),
                                    QMessageBox.ButtonRole.ActionRole if installable else QMessageBox.ButtonRole.AcceptRole) if pages else None
        box.addButton(tr("Later"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if install_button is not None and box.clickedButton() is install_button:
            def done(plugin, problem):
                self.plugin_update_installed(plugin, problem)
                if installed is not None:
                    installed(plugin, problem)

            for item in installable:
                if item.get("archive"):
                    self.install_plugin_file(item["archive"], done)
                else:
                    self.install_plugin_release(item["repository"], done)
        elif page_button is not None and box.clickedButton() is page_button:
            for item in pages:
                QDesktopServices.openUrl(QUrl(item["page"]))

    def plugin_update_installed(self, plugin, problem):
        if problem:
            QMessageBox.warning(None, tr("Plugin update failed"), tr("The plugin could not be updated: {v0}").format(v0=problem))
            return
        self.show_plugin_update(plugin.identifier)
        message = tr("{v0} {v1} is installed.").format(v0=plugin.name, v1=plugin.version)
        note = self.plugin_reload_note(plugin)
        self.toast(f"{message} {note}" if note else message)
        if self.settings_dialog is not None:
            # An update offered by a check from Settings → About still shows on the Plugins page.
            self.settings_dialog.refresh_installed_plugins()

    def offer_update(self, latest):
        box = QMessageBox()
        box.setWindowTitle(tr("Update available"))
        box.setIconPixmap(self.windowIcon().pixmap(64, 64))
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

    @staticmethod
    def installed():
        """Whether this copy is a packaged MediaFlo.exe, MediaFlo.app, AppImage, .deb, or pacman package rather than
        run from the MediaFlo folder; packaged copies update with the release file of the same kind."""
        return bool(getattr(sys, "frozen", False)) or bool(system_package())

    def download_update(self, latest):
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or Path.home() / "Downloads")
        if self.installed():
            if not latest.get("installer_url"):
                QDesktopServices.openUrl(QUrl(latest["page"]))
                return
            self.run_worker(lambda: download(latest["installer_url"], folder, latest["version"], name=installer_name(latest["version"]),
                                             sha256=latest.get("installer_sha256", "")),
                            self.installer_downloaded, message=tr("Downloading the update…"))
            return
        self.run_worker(lambda: download(latest["zip_url"], folder, latest["version"], sha256=latest.get("zip_sha256", "")),
                        self.update_downloaded, message="Downloading the update…")

    def installer_downloaded(self, path):
        """Offer to run the new installer now; MediaFlo closes so the installer can replace it. On a Mac, the disk
        image is opened, and the new MediaFlo is dragged over the old one. On Linux, a new AppImage replaces the one
        MediaFlo runs from, and a .deb or .rpm is opened in the system's software installer."""
        path = Path(path)
        if path.suffix == ".AppImage":
            self.replace_appimage(path)
            return
        if path.name.endswith(".pkg.tar.zst"):
            # pacman needs root, so MediaFlo says how rather than starting it.
            box = QMessageBox(QMessageBox.Icon.Information, tr("Update downloaded"),
                              tr("The package for the new version is saved at:\n{v0}\n\nInstall it from a terminal with:\n\n{v1}\n\n"
                                 "With the MediaFlo repository in pacman.conf, sudo pacman -Syu updates MediaFlo along with everything else.").format(
                                  v0=path, v1=f"sudo pacman -U {shlex.quote(str(path))}"))
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.exec()
            return
        if path.suffix in (".deb", ".rpm"):
            if QMessageBox.question(None, tr("Update downloaded"), tr("The package for the new version is saved at:\n{v0}\n\nOpen it in your software installer now? MediaFlo closes first.").format(v0=path),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes) == QMessageBox.StandardButton.Yes and self.close_for_update():
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                    command = "sudo apt install" if path.suffix == ".deb" else "sudo dnf install"
                    QMessageBox.warning(None, tr("Update downloaded"), tr("No program could open the package. Install it from a terminal with:\n\n{v0}").format(v0=f"{command} {shlex.quote(str(path))}"))
            return
        if sys.platform == "darwin":
            if QMessageBox.question(None, tr("Update downloaded"), tr("The new version is saved at:\n{v0}\n\nOpen it now? MediaFlo closes first; drag the new MediaFlo to Applications to replace this one.").format(v0=path),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes) == QMessageBox.StandardButton.Yes and self.close_for_update():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            return
        if QMessageBox.question(None, tr("Update downloaded"),
                                tr("The installer for the new version is saved at:\n{v0}\n\nInstall it now? MediaFlo closes first, and your settings and file list are kept.").format(v0=path),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.Yes) != QMessageBox.StandardButton.Yes:
            return
        if not self.close_for_update():
            return
        started, _process = QProcess.startDetached(str(path), [])
        if not started:
            QMessageBox.warning(None, tr("Update downloaded"), tr("The installer could not be started. Run it from:\n{v0}").format(v0=path))

    def replace_appimage(self, path):
        """Put a downloaded AppImage in place of the one MediaFlo runs from, keeping that one's name and folder so
        links and menu entries to it still work, and start it."""
        current = Path(os.environ.get("APPIMAGE", ""))
        if not current.name:
            QMessageBox.information(None, tr("Update downloaded"), tr("The new version is saved at:\n{v0}").format(v0=path))
            return
        if QMessageBox.question(None, tr("Update downloaded"), tr("The new version is saved at:\n{v0}\n\nReplace this copy of MediaFlo with it now? MediaFlo restarts, and your settings and file list are kept.").format(v0=path),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes) != QMessageBox.StandardButton.Yes:
            return
        staged = current.with_name(f".{current.name}.new")
        try:
            shutil.move(path, staged)
            staged.chmod(0o755)
            # Renaming over the old file leaves the running copy intact until it closes.
            os.replace(staged, current)
        except OSError as error:
            QMessageBox.warning(None, tr("Update downloaded"), tr("{v0} could not be replaced: {v1}\n\nThe new version is at:\n{v2}").format(
                v0=current, v1=error.strerror or error, v2=staged if staged.exists() else path))
            return
        if self.close_for_update():
            QProcess.startDetached(str(current), [])

    def close_for_update(self):
        """Close MediaFlo so an update can replace it: for real, even when the tray would keep it running."""
        self.quitting = True
        if not self.close():
            self.quitting = False
            return False
        if self.tray is not None:
            QApplication.instance().quit()
        return True

    def update_downloaded(self, path):
        QMessageBox.information(None, tr("Update downloaded"), tr("The new version is saved at:\n{v0}\n\nClose MediaFlo, unzip the file, and copy its contents over this folder, keeping .venv. Then run the installer or launcher again to update the dependencies.").format(v0=path))

    def schedule_automation(self):
        """Start or stop looking through the watched folders, as Settings → Automation says."""
        chosen = automation.options(self.settings)
        # Only one MediaFlo runs automation and has the tray icon; another one open works as usual otherwise.
        wanted = self.automate and (chosen.enabled or tray.keeps_running(self.settings))
        owner = wanted and self.automation_owner.claim()
        if not wanted:
            self.automation_owner.release()
        self.automation_owned = owner
        self.automation_action.setEnabled(chosen.enabled and (owner or not self.automate))
        self.automation_action.setToolTip(tr("Look through the watched folders now and apply what can be applied on its own.") if owner or not wanted
                                          else tr("Automation is running in another MediaFlo window."))
        if chosen.enabled and owner and not self.automation_paused:
            self.automation_timer.start(chosen.interval * 60_000)
        else:
            self.automation_timer.stop()
        self.update_tray(chosen, owner)
        self.update_automation_status()

    def automation_status(self):
        """(level, headline, details, words for the status bar) for what automation is doing."""
        chosen = automation.options(self.settings)
        next_look = (datetime.now() + timedelta(milliseconds=self.automation_timer.remainingTime())
                     if self.automation_timer.isActive() else None)
        return automation_words(self.automation_log, chosen.enabled, self.automation_paused, self.automation_owned or not self.automate, next_look)

    def update_automation_status(self):
        _, headline, details, words = self.automation_status()
        self.automation_button.setText(words)
        self.automation_button.setToolTip("\n".join(filter(None, [headline, details, tr("Click to see each file automation is working on.")])))
        on = self.automate and self.automation_owned and automation.options(self.settings).enabled
        self.automation_button.setVisible(on or self.automation_log.current is not None)
        if self.activity_dialog is not None and self.activity_dialog.isVisible():
            self.activity_dialog.refresh()
        self.update_taskbar_progress()

    def show_automation_activity(self):
        if self.activity_dialog is None:
            self.activity_dialog = ActivityDialog(self)
        self.activity_dialog.refresh()
        self.activity_dialog.show()
        self.activity_dialog.raise_()
        self.activity_dialog.activateWindow()

    def finish_startup(self):
        """What a launch that showed its first window before finishing (defer_startup) still had to do: the tray icon
        and the metadata sources plugins supply. Does nothing the second time."""
        if self.startup_finished:
            return
        self.startup_finished = True
        self.sync_metadata_plugins()
        self.fill_match_all_menu(self.match_all_menu)
        self.schedule_automation()
        self.update_remote_server()
        # What the first metadata search and the update check will import, loaded while nobody waits for it.
        lazy.preload("requests")

    def finish_startup_after_paint(self, widget):
        """finish_startup() once `widget`, the window the launch asked for, has painted."""
        PaintOnce(widget, self.finish_startup)

    def complete_main_startup(self):
        """What only the main window needs, done once it is first shown, or at once when another computer asks for
        its file list: the saved file list (or the startup folder) and the missing-key note."""
        self.finish_startup()
        if self.main_startup_done:
            return
        self.main_startup_done = True
        self.refresh_key_banner()
        self.ensure_queue_restored()

    def ensure_queue_restored(self):
        """Read the saved file list now if it was left for later (defer_startup). It arrives a moment later, as at start."""
        if self.queue_restore_pending:
            self.queue_restore_pending = False
            QTimer.singleShot(0, self, self.restore_saved_queue)

    def after_first_frame(self, action):
        """Run `action` once the window has drawn its first frame, so work that is not needed to see the window does not
        delay it; after a second and a half at most, if no frame comes (a window kept hidden)."""
        done = []

        def run(*_args):
            if not done:
                done.append(True)
                try:
                    self.quick_window.frameSwapped.disconnect(run)
                except (RuntimeError, TypeError):
                    pass
                QTimer.singleShot(0, self, action)

        self.quick_window.frameSwapped.connect(run)
        QTimer.singleShot(1500, self, run)

    def prepare_library(self):
        """Read the save location's shows and movies in the background if MediaFlo has not yet, so the first file
        applied does not wait while a large library or network share is read."""
        layout = appsettings.folder_layout(self.settings)
        if self.automate and layout.index is not None and layout.index.ready():
            library.prepare(layout.index.root)

    def update_tray(self, chosen, owner=True):
        """Show MediaFlo's tray icon when it is to keep running with its window closed, and say in its tooltip what
        automation is doing."""
        wanted = owner and self.automate and tray.keeps_running(self.settings) and tray.available()
        # Made by finish_startup() when the first window should not wait for it; MediaFlo keeps running meanwhile.
        coming = wanted and self.tray is None and not self.startup_finished
        if coming:
            wanted = False
        if wanted and self.tray is None:
            self.tray = tray.Tray(self)
            self.tray.show()
        elif not wanted and self.tray is not None:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
        if self.tray is not None:
            self.tray.automation_changed(chosen.enabled)
            if not chosen.enabled:
                status = tr("Automation off")
            elif self.automation_paused:
                status = tr("Automation paused")
            else:
                status = plural(chosen.interval, "Automation on, looking every {v0} minute", "Automation on, looking every {v0} minutes").format(v0=chosen.interval)
            self.tray.icon.setToolTip(tr("MediaFlo: {v0}").format(v0=status))
        # With the window hidden, closing a message box must not end MediaFlo.
        QApplication.instance().setQuitOnLastWindowClosed(self.tray is None and not coming)

    def pause_automation(self, paused):
        self.automation_paused = paused
        self.schedule_automation()
        self.toast(tr("Automation is paused.") if paused else tr("Automation is on again."), "info")

    def quit_from_tray(self):
        """Quit for real, asking about unwritten changes as closing the window otherwise would."""
        self.quitting = True
        if self.close():
            QApplication.instance().quit()
        else:
            self.quitting = False

    def run_automation(self, manual=False, *, bypass_settle=None, quiet=False):
        """One look through the watched folders, in the background. Files in the list are left to you; a look waits
        for the next interval if the window is busy or writing files. A `quiet` look, asked for from another computer,
        opens nothing here."""
        if self.automation_worker is not None or not automation.options(self.settings).enabled or (self.automation_paused and not manual):
            return
        if self.automation_owned or not self.automate:
            self.check_plugin_watches()
        if self.busy or self.jobs.active:
            if manual and not quiet:
                QMessageBox.information(None, tr("Automation"), tr("Wait until MediaFlo has finished writing files, then try again."))
            # The look waits for the next interval, which the status bar says.
            self.update_automation_status()
            return
        skip = [item.path for item in self.items]
        look = self.automation_log.start(manual)

        def run(control):
            # Each file's progress goes to the window as it happens.
            def report(path, state, why=""):
                control.describe(path=str(path), state=state, why=why)

            # A settings object of its own, as QSettings is not shared between threads.
            return automation.run_pass(QSettings(), skip=skip, report=report, bypass_settle=bypass_settle, background=True)

        self.automation_worker = Worker(run, reports_progress=True)
        self.automation_worker.signals.detail.connect(lambda detail: self.automation_log.report(look, detail))
        self.automation_worker.signals.finished.connect(lambda result: self.automation_done(result, manual, look))
        self.automation_worker.signals.failed.connect(lambda message: self.automation_failed(message, look))
        self.statusBar().showMessage(tr("Automation is looking for new files…"))
        self.automation_worker.start(self.pool)
        if manual and not quiet and self.isVisible():
            self.show_automation_activity()

    def look_again(self):
        """Run a look now that tries the files earlier looks set aside, as if they were new."""
        if self.automation_worker is not None:
            return
        try:
            automation.forget_set_aside()
        except OSError as error:
            QMessageBox.warning(None, tr("Automation"), tr("The files set aside could not be forgotten: {v0}").format(v0=error))
            return
        self.run_automation(manual=True)

    def automation_done(self, result, manual=False, look=None):
        self.automation_worker = None
        if look is not None:
            self.automation_log.finish(look, result)
        self.toast(result.summary())
        self.broadcast_plugin_event("automationPass", plugin_events.pass_details(result, manual))
        hidden = self.tray is not None and not self.isVisible()
        if hidden and (result.applied or result.left or result.failed or result.problem or manual):
            self.tray.notify(result.summary())
        left = [str(path) for path, _ in result.left if path.exists()]
        if left and automation.options(self.settings).list_left and not self.busy:
            self.add_paths(left)

    def automation_failed(self, message, look=None):
        self.automation_worker = None
        if look is not None:
            self.automation_log.fail(look, message)
        self.broadcast_plugin_event("automationPass", {"ok": False, "manual": False, "error": str(message), "applied": 0, "left": 0,
                                                       "failed": 0, "waiting": 0, "setAside": 0, "listed": 0, "summary": str(message), "files": []})
        if self.tray is not None and not self.isVisible():
            self.tray.notify(tr("Automation stopped: {v0}").format(v0=message))
        self.toast(tr("Automation stopped: {v0}").format(v0=message), "bad", 10_000)

    def build_shortcuts(self):
        for key, slot in (("Ctrl+O", self.add_files), ("Ctrl+Shift+O", self.add_folder), ("Ctrl+Return", self.apply_checked),
                          ("Ctrl+M", self.find_matches), ("Ctrl+Shift+M", self.match_all), ("Ctrl+B", self.batch_rename),
                          ("Ctrl+,", self.configure), ("Ctrl+E", self.batch_edit), ("Ctrl+K", self.show_command_palette),
                          ("Ctrl+Shift+R", self.show_remote_window), ("Ctrl+Shift+F", self.show_flow_window)):
            shortcut = QShortcut(QKeySequence(key), self.quick_window)
            shortcut.activated.connect(slot)
        QShortcut(QKeySequence.StandardKey.Find, self.quick_window, self.open_queue_filter)

    def palette_actions(self):
        """(name, shortcut, function) for each command the command palette offers."""
        return [
            (tr("Add files…"), "Ctrl+O", self.add_files), (tr("Scan folder…"), "Ctrl+Shift+O", self.add_folder),
            (tr("Match selected…"), "Ctrl+M", self.find_matches), (tr("Match all"), "Ctrl+Shift+M", self.match_all),
            (tr("Apply selected files"), "Ctrl+Return", self.apply_checked), (tr("Undo…"), "", self.undo_changes),
            (tr("Edit fields…"), "Ctrl+E", self.batch_edit), (tr("Renumber episodes…"), "", self.renumber_episodes),
            (tr("Batch rename…"), "Ctrl+B", self.batch_rename),
            (tr("Re-read video details"), "", self.reread_details),
            (tr("Media properties…"), "", self.show_media_properties), (tr("Compare tracks…"), "", self.show_track_comparison),
            (tr("Remove audio tracks…"), "", self.change_audio_tracks), (tr("Audio languages…"), "", self.change_audio_languages),
            (tr("Subtitle tracks…"), "", self.change_subtitle_tracks), (tr("Track names…"), "", self.change_track_names),
            (tr("Track order…"), "", self.change_track_order),
            (tr("Make fast start"), "", self.make_fast_start), (tr("Health check…"), "", self.health_check),
            (tr("Check the library…"), "", self.check_library),
            (tr("Remove from list"), "Delete", self.remove_selected), (tr("Clear queue"), "", self.clear_queue),
            (tr("Run automation now"), "", lambda: self.run_automation(manual=True)),
            (tr("Automation activity…"), "", self.show_automation_activity), (tr("MediaFlo Remote…"), "Ctrl+Shift+R", self.show_remote_window),
            ("AutomationFlo…", "Ctrl+Shift+F", self.show_flow_window),
            (tr("Settings"), "Ctrl+,", self.configure),
            *((tr("Show: {v0}").format(v0=tr(label)), "", lambda key=key: self.show_filter(key)) for key, label in QUEUE_FILTERS),
        ]

    def show_command_palette(self):
        if self.busy:
            return
        palette = CommandPalette(self.palette_actions(), self)
        palette.move(self.geometry().center().x() - palette.width() // 2, self.geometry().top() + 80)
        if palette.exec() == QDialog.DialogCode.Accepted and palette.chosen is not None:
            palette.chosen()

    def show_filter(self, key):
        self.filter_buttons[key].setChecked(True)
        self.apply_queue_filter()

    def go_to_step(self, step):
        """Show the files at a step of the trail: Add files opens the file picker; the others filter the list. A step
        with no files does nothing, rather than empty the list."""
        counts = self.group_counts()
        if step == "add":
            self.add_files()
        elif step == "review":
            if counts["review"]:
                self.show_filter("review")
        elif counts.get(step):
            self.show_filter(step)

    def group_counts(self):
        counts = {key: 0 for key, _ in QUEUE_FILTERS}
        for item in self.items:
            counts["all"] += 1
            group = getattr(self, "queue_groups", {}).get(id(item), "match")
            if group in counts and group != "review":
                counts[group] += 1
            if review_issues(item, self.subtitle_cache.get(id(item), [])):
                counts["review"] += 1
        return counts

    def update_steps(self, counts):
        steps = [("add", tr("Add files"), counts["all"]), ("match", tr("Match"), counts["match"]),
                 ("review", tr("Review names, artwork, and subtitles"), counts["check"] + counts["attention"]),
                 ("ready", tr("Apply"), counts["ready"])]
        # The step to work on next: the first after adding that has files, or adding when the list is empty.
        current = next((key for key, _, count in steps[1:] if count), "add" if not counts["all"] else "")
        position = [key for key, _, _ in steps].index(current) if current else len(steps)
        self.header_view.trail.set_steps([
            {"key": key, "label": words, "count": count, "enabled": key == "add" or count > 0,
             "state": "current" if number == position else ("done" if number < position and counts["all"] else "")}
            for number, (key, words, count) in enumerate(steps)])

    def save_queue_splitter(self, *args):
        key = "layout/split" if self.splitter.orientation() == Qt.Orientation.Horizontal else "layout/split_stacked"
        self.settings.setValue(key, self.splitter.fraction())

    def fit_layout_to_width(self):
        """Put the details under the file list when the window is too narrow for them to sit side by side, as when it
        is tiled to half a screen, and back beside it when there is room again."""
        if not hasattr(self, "splitter"):
            return
        stacked = self.width() < STACK_BELOW_WIDTH
        orientation = Qt.Orientation.Vertical if stacked else Qt.Orientation.Horizontal
        if self.splitter.orientation() != orientation:
            saved = self.settings.value("layout/split_stacked" if stacked else "layout/split")
            if saved is None:
                saved = Splitter.legacy_fraction(self.settings.value("layout/split_state_stacked" if stacked else "layout/split_state"))
            try:
                fraction = float(saved)
            except (TypeError, ValueError):
                fraction = 11 / 20 if stacked else 5 / 11
            self.splitter.setOrientation(orientation)
            self.splitter.setFraction(fraction)
        self.fit_review_pane()

    def fit_review_pane(self):
        """With the details under the list and no files yet, they have nothing to show: the list takes their room."""
        if hasattr(self, "splitter"):
            stacked = self.splitter.orientation() == Qt.Orientation.Vertical
            self.splitter.setReviewVisible(not (stacked and not self.items))

    def save_queue_header(self, *args):
        self.settings.setValue("queue/header_state_v2", self.table.horizontalHeader().saveState())

    def filename_edited(self, text):
        row = self.table.currentRow()
        cell = self.table.item(row, 2) if row >= 0 else None
        if cell is not None:
            cell.setText(tr(text))
            cell.setToolTip(tr(text))

    def configure(self, _checked=False, page="", pairing=False, repository=""):
        """Open Settings, at `page` if given; `pairing` shows Remote access's QR code straight away, and `repository`
        fills in Settings → Plugins → From GitHub."""
        previous_theme = self.theme.mode
        dialog = SettingsDialog(self.settings, previous_theme, self.subtitle_options(), self)
        self.settings_dialog = dialog
        if repository:
            dialog.plugin_repository.setText(repository)
        if pairing:
            dialog.toggle_remote_qr(show=True)
        try:
            self._configure_dialog(dialog, page, previous_theme)
            requested = dialog.open_plugin_after
            setup = dialog.open_setup_after
        finally:
            self.settings_dialog = None
            dialog.deleteLater()
        if setup:
            QTimer.singleShot(0, self, self.show_setup)
        if requested is not None:
            entry = next((plugin for plugin in self.plugins if plugin.identifier == requested.identifier), None)
            if entry is not None:
                self.open_plugin(entry)

    def show_setup(self):
        """The welcome and setup again, from Settings → General."""
        show_welcome(self, self.settings)
        self.refresh_key_banner()

    def load_configured_plugin(self):
        self.plugins = []
        # Every installed plugin, those turned off in Settings → Plugins included, for Settings to list.
        self.all_plugins = []
        if self.settings.value("plugins/enabled", False, type=bool):
            try:
                self.all_plugins = configured_plugins(self.settings, self.installed_plugins_root(), include_off=True)
            except (OSError, ValueError, RuntimeError) as error:
                self.toast(tr("Could not load plugin: {v0}").format(v0=error), "bad", 10_000)
        off = turned_off(self.settings)
        self.plugins = [plugin for plugin in self.all_plugins if plugin.identifier not in off]
        # A plugin turned off closes its window, as if it were not installed.
        for folder, dialog in list(getattr(self, "plugin_dialogs", {}).items()):
            if dialog.plugin.identifier in off:
                dialog.close()
        if getattr(self, "startup_finished", True):
            self.sync_metadata_plugins()
        self.enable_tray_for_plugins()
        if getattr(self, "automate", False):
            plugin_apps.refresh(self.plugins)
        if hasattr(self, "shell"):
            # Plugin symbols join the icons as plugins load, after the main window's QML was given them.
            self.shell.engine.rootContext().setContextProperty("icons", ICONS)
        if getattr(self, "tray", None) is not None:
            self.tray.plugins_changed(self.plugins)
        if hasattr(self, "move_files"):
            self.refresh_targets()
        if hasattr(self, "queue_view"):
            self.queue_view.bridge.set_plugin_hint(self.suggest_plugins())

    def suggest_plugins(self):
        """Whether to point to plugins, under the empty file list and in the header, while none are installed."""
        return not getattr(self, "plugins", []) and self.settings.value("plugins/suggest", True, type=bool)

    def sync_metadata_plugins(self):
        """Offer the metadata sources plugins supply, with the options each plugin last saved."""
        errors = plugin_metadata.sync(self.settings, self.plugins)
        if errors:
            self.toast(tr("Could not load plugin: {v0}").format(v0="; ".join(errors.values())), "bad", 10_000)

    def resume_plugin_uploads(self):
        plugins, prompts = list(self.plugins), plugin_upload.Prompts(dialog_parent(self))
        self.resume_prompts = prompts
        worker = Worker(lambda: plugin_upload.resume_uploads(plugins, QSettings(), prompts))
        worker.start(self.pool)
        self.resume_worker = worker

    def enable_tray_for_plugins(self):
        """Turn on Keep MediaFlo running in the system tray when a plugin that asks for it is installed or updated, so its
        background work can go on with the window closed. Turning it off again sticks until the plugin's next version."""
        def stamp(plugin):
            return plugin.version or "installed"

        asking = [plugin for plugin in self.plugins
                  if plugin.tray and self.settings.value(tray_key(plugin.identifier), "", type=str) != stamp(plugin)]
        if not asking:
            return
        for plugin in asking:
            self.settings.setValue(tray_key(plugin.identifier), stamp(plugin))
        if tray.keeps_running(self.settings):
            return
        self.settings.setValue(tray.SETTING, True)
        names = ", ".join(plugin.name for plugin in asking)
        self.statusBar().showMessage(tr("{v0} turned on Keep MediaFlo running in the system tray, so it can keep working with "
                                        "the window closed. Turn it off in Settings → General.").format(v0=names), 20_000)
        if hasattr(self, "automation_owner"):
            QTimer.singleShot(0, self, self.schedule_automation)

    def selected_destination_plugin(self):
        identifier = self.settings.value("plugins/destination", "", type=str)
        return next((plugin for plugin in self.plugins
                     if plugin.identifier == identifier and plugin.destination is not None), None)

    @classmethod
    def installed_plugins_root(cls):
        """Where plugins installed from GitHub in Settings → Plugins are kept, each in a folder named by its ID."""
        return cls.state_root() / "plugins"

    def save_plugin_repositories(self, chosen):
        """Keep the repository typed for each plugin in Settings, or forget it when it is what the manifest says, so a
        manifest that later names another repository is followed."""
        for plugin in self.plugins:
            if plugin.identifier not in chosen:
                continue
            try:
                manifest = load_plugin(plugin.entry.parent).updates
            except (OSError, ValueError):
                manifest = ""
            if chosen[plugin.identifier] == manifest:
                self.settings.remove(update_key(plugin.identifier))
            else:
                self.settings.setValue(update_key(plugin.identifier), chosen[plugin.identifier])

    def remove_plugin(self, plugin, forget_settings=False):
        """Delete a plugin's folder and what MediaFlo remembers about it; with `forget_settings`, also the settings and
        presets it saved. A plugin whose window is open is left alone. Raises OSError or ValueError on failure."""
        folder = plugin.entry.parent
        if folder in self.plugin_dialogs:
            raise ValueError(tr("Close {v0} before removing it.").format(v0=plugin.name))
        if any(dialog.state["busy"] and dialog.destination_plugin is not None
               and dialog.destination_plugin.identifier == plugin.identifier
               for dialog in self.plugin_dialogs.values()):
            raise ValueError(tr("Cannot remove {v0} while it is handling an active transcode.").format(v0=plugin.name))
        if plugin.app and plugin_apps.supported() and plugin_apps.added(plugin):
            try:
                plugin_apps.set_added(plugin, False)
            except OSError:
                pass
        shutil.rmtree(folder)
        chosen = self.settings.value("plugins/folder", "", type=str).strip()
        if chosen and Path(chosen).expanduser().resolve() == folder:
            self.settings.setValue("plugins/folder", "")
        if self.settings.value("plugins/destination", "", type=str) == plugin.identifier:
            self.settings.remove("plugins/destination")
        if self.settings.value(plugin_upload.SETTING, "", type=str) == plugin.identifier:
            self.settings.remove(plugin_upload.SETTING)
            self.settings.remove(plugin_upload.TARGET_SETTING)
        self.settings.remove(update_key(plugin.identifier))
        self.settings.remove(f"plugins/last_offered/{plugin.identifier}")
        self.settings.remove(f"plugins/app_offered/{plugin.identifier}")
        # Plugin settings share the plugins/ group with MediaFlo's own plugin settings, which are never removed here.
        if forget_settings and plugin.identifier not in ("enabled", "folder", "updates", "last_offered", "app_offered", "destination", "upload", "order", "activity_indicator", "update_folder"):
            self.settings.remove(f"plugins/{plugin.identifier}")
        self.load_configured_plugin()
        self.shell.bridge.schedule()

    def check_plugin_updates_now(self, done, folder=None):
        """Look for newer plugin releases now, on GitHub and in the plugin updates folder (`folder`, or the saved
        one), for Settings → Plugins; `done(found, unreadable, problem)` is told."""
        unreadable = []
        job = self.plugin_update_job(folder, unreadable)
        if job is None:
            done([], [])
            return
        worker = Worker(job)
        self.plugin_check_worker = worker

        def finished(found):
            self.plugin_check_worker = None
            self.remember_plugin_updates(found)
            for item in found:
                self.settings.setValue(f"plugins/last_offered/{item['id']}", item["version"])
            done(found, unreadable)

        def failed(problem):
            self.plugin_check_worker = None
            done([], [], problem)

        worker.signals.finished.connect(finished)
        worker.signals.failed.connect(failed)
        worker.start()

    def install_plugin_release(self, repository, done):
        """Download and install the latest release of the plugin in `repository` in the background, then remember the
        repository for its updates, turn plugins on, and reload them. `done(plugin, problem)` is told how it went."""
        self.run_plugin_install(lambda: install_plugin(repository, self.installed_plugins_root()), repository, done)

    def install_plugin_file(self, archive, done):
        """Install, or update, a plugin from a .zip file you downloaded, in the background, then turn plugins on and
        reload them. Its updates come from the repository its manifest names. `done(plugin, problem)` is told how it went."""
        self.run_plugin_install(lambda: install_plugin_archive(archive, self.installed_plugins_root()), "", done)

    def run_plugin_install(self, job, repository, done):
        worker = Worker(job)
        self.plugin_install_workers = getattr(self, "plugin_install_workers", set())
        self.plugin_install_workers.add(worker)

        def finished(plugin):
            self.plugin_install_workers.discard(worker)
            if repository:
                self.settings.setValue(update_key(plugin.identifier), repository)
            self.settings.setValue("plugins/enabled", True)
            self.load_configured_plugin()
            self.plugin_reloads[plugin.entry.parent] = self.reload_updated_plugin(plugin.entry.parent)
            self.shell.bridge.schedule()
            done(plugin, "")

        def failed(problem):
            self.plugin_install_workers.discard(worker)
            done(None, problem)

        worker.signals.finished.connect(finished)
        worker.signals.failed.connect(failed)
        worker.start()

    def active_plugin_encodes(self):
        return {folder: dialog for folder, dialog in self.plugin_dialogs.items() if dialog.state["encoding"]}

    # More plugins than this share one menu after the first plugin's button; as icons, after the first three.
    PLUGIN_BUTTONS = 2
    ICON_PLUGIN_BUTTONS = 3

    def plugin_icons(self):
        """Whether the header's plugin buttons show just their icons: see appsettings.plugin_icon_buttons."""
        return appsettings.plugin_icon_buttons(self.settings, Theme.shared().buttonLabels)

    def plugin_button_groups(self):
        """(key, plugins, takes unlisted windows) for each plugin button in the header, in the chosen order. Windows
        of plugins no longer listed, such as one removed while encoding, are controlled from the last button."""
        if not self.plugins:
            return [("*", [], True)] if self.active_plugin_encodes() else []
        # With labels, two plugins get their own buttons and from three, the first beside More. Icon buttons are
        # small, so as icons the first three keep their own beside More once there are more than three.
        icons = self.plugin_icons()
        own = self.ICON_PLUGIN_BUTTONS if icons else self.PLUGIN_BUTTONS - 1
        if len(self.plugins) <= (self.ICON_PLUGIN_BUTTONS if icons else self.PLUGIN_BUTTONS):
            return [(plugin.identifier, [plugin], index == len(self.plugins) - 1)
                    for index, plugin in enumerate(self.plugins)]
        return [(plugin.identifier, [plugin], False) for plugin in self.plugins[:own]] + [("*more", self.plugins[own:], True)]

    def plugin_windows(self, plugins, unlisted):
        """The open plugin windows belonging to `plugins`, plus those of unlisted plugins when `unlisted`."""
        folders = {plugin.entry.parent for plugin in plugins}
        listed = {plugin.entry.parent for plugin in self.plugins}
        return {folder: dialog for folder, dialog in self.plugin_dialogs.items()
                if folder in folders or (unlisted and folder not in listed)}

    def plugin_buttons(self):
        """What each plugin button in the header shows: a plugin's name and icon, or a menu of the rest."""
        buttons = []
        for key, plugins, unlisted in self.plugin_button_groups():
            windows = self.plugin_windows(plugins, unlisted)
            encoding = any(dialog.state["encoding"] for dialog in windows.values())
            background = plugin_upload.background_activity()
            active = any(dialog.state["busy"] for dialog in windows.values()) or any(plugin.identifier in background for plugin in plugins)
            color = ""
            if key == "*more":
                # The plugins in the launcher, as their own icons, a few overlapping with a count of the rest.
                text, icon, idle_tip = tr("Plugins ▾"), "apps", tr("Plugins: {v0}").format(v0=", ".join(p.name for p in plugins))
            elif key == "*":
                text, icon, idle_tip = tr("Plugins ▾"), "", ""
            else:
                text = plugins[0].name + (" ▾" if encoding or self.plugin_menu_entries(plugins[0]) else "")
                icon, idle_tip = plugins[0].icon, ""
                color = plugins[0].color
            tip = (tr("Open plugin and encoding controls") if encoding else tr("Plugin work is in progress")) if active \
                else idle_tip
            entry = {"key": key, "text": text, "icon": icon, "active": active, "tip": tip, "primary": key != "*more" and not color,
                     "color": color}
            if key == "*more":
                busy = self.busy_plugin_ids()
                entry["stack"] = [{"icon": plugin.icon or "apps", "color": plugin.color, "busy": plugin.identifier in busy}
                                  for plugin in plugins[:3]]
                entry["extra"] = max(0, len(plugins) - 3)
            buttons.append(entry)
        return buttons

    def plugin_menu_entries(self, plugin):
        """The manifest menu entries `plugin` shows now: (id, text, icon) for each whose condition holds."""
        if not plugin.menu:
            return []
        ready = False
        if any(when == "uploadReady" for *_rest, when in plugin.menu):
            chosen, target = self.upload_target()
            ready = chosen is not None and chosen.identifier == plugin.identifier and bool(target and target["ready"])
        from .plugin_i18n import translate
        return [(identifier, translate(plugin, text), icon) for identifier, text, icon, when in plugin.menu
                if when == "" or (when == "uploadReady" and ready)]

    def open_plugin_button(self, key, position):
        """A plugin button in the header was clicked; the button of the plugins without their own opens the launcher."""
        if key == "*more":
            self.show_launcher(position)
            return
        for button, plugins, unlisted in self.plugin_button_groups():
            if button == key:
                self.show_plugins(position, plugins, unlisted)
                return
        self.show_plugins(position)

    # The plugin launcher: every plugin as a tile with what it is doing, a pin for its own header button, and the ways
    # to Settings → Plugins and AutomationFlo. Main.qml draws it from shell_state()["launcher"].

    def busy_plugin_ids(self):
        from .flow import busy_plugins
        return busy_plugins(self)

    def show_launcher(self, position=None):
        self.launcher_open = True
        if position is not None:
            point = self.shell.window.mapFromGlobal(position)
            self.launcher_at = (point.x(), point.y())
        self.shell.bridge.schedule()

    def hide_launcher(self):
        self.launcher_open = False
        self.shell.bridge.schedule()

    def launcher_state(self):
        """What the plugin launcher shows: each plugin with its icon, color, what it is doing, and whether it is pinned."""
        if not getattr(self, "launcher_open", False):
            return {"open": False}
        own = {key for key, _plugins, _unlisted in self.plugin_button_groups() if key not in ("*more", "*")}
        busy = self.busy_plugin_ids()
        activity = {row["key"]: row["detail"] for row in self.plugin_activity()}
        tiles = []
        for plugin in self.plugins:
            status = activity.get(plugin.identifier) or activity.get(str(plugin.entry.parent)) or ""
            tiles.append({"id": plugin.identifier, "name": plugin.name, "icon": plugin.icon or "apps", "color": plugin.color,
                          "status": status or (tr("Working") if plugin.identifier in busy else tr("Ready")),
                          "busy": plugin.identifier in busy, "pinned": plugin.identifier in own})
        x, y = getattr(self, "launcher_at", (0, 0))
        return {"open": True, "x": x, "y": y, "tiles": tiles,
                "words": {"title": tr("Plugins"), "pin": tr("Give it a button in the header"), "unpin": tr("Keep it in Plugins"),
                          "manage": tr("Manage plugins…"), "flow": "AutomationFlo…", "pinned": tr("In the header"),
                          "hint": tr("Drag to reorder. Drag one onto the header, or pin it, to give it a button there."),
                          "off": self.turned_off_note()}}

    def turned_off_note(self):
        """How many installed plugins are turned off, for the launcher: "" when none are."""
        off = len(getattr(self, "all_plugins", []) or []) - len(self.plugins)
        return plural(off, "{v0} plugin is turned off. Manage plugins… turns it back on.",
                      "{v0} plugins are turned off. Manage plugins… turns them back on.").format(v0=off) if off > 0 else ""

    def launcher_open_plugin(self, identifier):
        """A tile in the launcher was chosen: open the plugin's window at its home, never a menu, even for a plugin
        with menu entries of its own or an encode under way; its window has those controls."""
        self.hide_launcher()
        plugin = next((plugin for plugin in self.plugins if plugin.identifier == identifier), None)
        if plugin is not None:
            self.open_plugin(plugin)

    def pin_plugin(self, identifier, pinned):
        """Give a plugin its own header button, in the last of those places, or move it back into the launcher."""
        own = len([key for key, _plugins, _unlisted in self.plugin_button_groups() if key not in ("*more", "*")])
        index = self.ICON_PLUGIN_BUTTONS - 1 if self.plugin_icons() else self.PLUGIN_BUTTONS - 2
        self.move_plugin(identifier, max(0, min(index, own)) if pinned else len(self.plugins))
        self.shell.bridge.schedule()

    def show_plugin_activity(self, key, position):
        """A plugin's pill in the status line was clicked: open that plugin, or its own menu with its encode controls.
        `key` is the plugin's ID or its window's folder, as plugin_activity gives it."""
        plugin = next((plugin for plugin in self.plugins if key in (plugin.identifier, str(plugin.entry.parent))), None)
        if plugin is not None:
            self.show_plugins(position, [plugin], unlisted=False)
        elif Path(key) in self.plugin_dialogs:
            # A plugin removed from Settings while its window still works.
            self.show_plugins(position, [], unlisted=True)
        else:
            self.show_plugins(position)

    def show_plugins(self, position, plugins=None, unlisted=True, menu=False, popup=True):
        """Open the one plugin, or a menu of `plugins` (all of them by default) with controls for their encodes; a
        menu even for one plugin when `menu`. Without `popup`, just refill the menu, already open."""
        if not self.plugins and not self.active_plugin_encodes():
            if not self.busy:
                self.configure(page="plugins")
            return
        plugins = self.plugins if plugins is None else plugins
        encodes = {folder: dialog for folder, dialog in self.plugin_windows(plugins, unlisted).items()
                   if dialog.state["encoding"]}
        entries = {plugin.identifier: self.plugin_menu_entries(plugin) for plugin in plugins}
        if len(plugins) == 1 and not menu and not encodes and not entries[plugins[0].identifier]:
            self.open_plugin(plugins[0])
            return
        if not plugins and not encodes:
            return
        if not hasattr(self, "plugin_menu"):
            self.plugin_menu = Menu(self)
        self.plugin_menu.clear()
        self.plugin_menu_more = menu
        for plugin in plugins:
            label = tr("Open {v0}").format(v0=plugin.name) if encodes or (len(plugins) == 1 and not menu) else plugin.name
            window = self.plugin_dialogs.get(plugin.entry.parent)
            if window is not None and window.state["busy"]:
                # Shown at the right of the entry, where a shortcut would be.
                state = window.state
                label += "\t" + (tr("Paused") if state.get("paused") else tr("Encoding") if state.get("encoding")
                                 else tr("Working"))
            action = self.plugin_menu.addAction(label, lambda plugin=plugin: self.open_plugin(plugin))
            if menu and len(self.plugins) > 1:
                action.setProperty("dragKey", plugin.identifier)
            if plugin.icon or encodes:
                action.setProperty("menuIcon", plugin.icon or "video")
            for identifier, text, icon in entries[plugin.identifier]:
                action = self.plugin_menu.addAction(
                    text if len(plugins) == 1 else f"{text}\t{plugin.name}",
                    lambda plugin=plugin, identifier=identifier: self.open_plugin(plugin, identifier))
                if icon:
                    action.setProperty("menuIcon", icon)
        configured = {plugin.entry.parent for plugin in self.plugins}
        for folder, dialog in encodes.items():
            if folder not in configured:
                action = self.plugin_menu.addAction(tr("Open {v0}").format(v0=dialog.windowTitle()),
                                                    lambda folder=folder: self.show_plugin_dialog(folder))
                action.setProperty("menuIcon", "video")
        if encodes:
            self.plugin_menu.addSeparator()
        for folder, dialog in encodes.items():
            menu = self.plugin_menu
            if len(encodes) > 1:
                menu = menu.addMenu(dialog.windowTitle())
            state = dialog.state
            paused = state["paused"]
            command = "resumeEncoding" if paused else "pauseEncoding"
            action = menu.addAction(tr("Resume encoding") if paused else tr("Pause encoding"),
                                    lambda folder=folder, command=command: self.control_plugin_encode(folder, command))
            action.setProperty("menuIcon", "play" if paused else "pause")
            action.setEnabled(not state["stopping"] and (paused or state["canPause"]))
            action = menu.addAction(tr("Stop encoding"),
                                    lambda folder=folder: self.control_plugin_encode(folder, "stopEncoding"))
            action.setProperty("menuIcon", "stop")
            action.setEnabled(not state["stopping"])
        if popup:
            self.plugin_menu.popup(position)

    def move_plugin(self, identifier, index):
        """A plugin's header button, or its tile in the Plugins ▾ launcher, was dragged to `index` in the plugin order
        without it. The order is saved as Settings → Plugins saves it, and the More menu, when open, is refilled."""
        plugin = next((plugin for plugin in self.plugins if plugin.identifier == identifier), None)
        if plugin is None:
            return
        order = [other for other in self.plugins if other is not plugin]
        order.insert(max(0, min(index, len(order))), plugin)
        if order == self.plugins:
            return
        self.plugins = order
        # Plugins turned off keep their places after those on.
        rest = [identifier for identifier in saved_order(self.settings) if identifier not in {plugin.identifier for plugin in order}]
        self.settings.setValue(ORDER_KEY, ",".join([plugin.identifier for plugin in order] + rest))
        if getattr(self, "tray", None) is not None:
            self.tray.plugins_changed(self.plugins)
        self.shell.bridge.schedule()
        menu = getattr(self, "plugin_menu", None)
        if menu is not None and menu.isVisible() and getattr(self, "plugin_menu_more", False):
            more = next((group for group in self.plugin_button_groups() if group[0] == "*more"), None)
            if more is None:
                menu.hide()
            else:
                self.show_plugins(None, more[1], more[2], menu=True, popup=False)

    def control_plugin_encode(self, folder, command):
        dialog = self.plugin_dialogs.get(folder)
        if dialog is not None:
            if command == "pauseEncoding":
                dialog.pauseEncoding()
            elif command == "resumeEncoding":
                dialog.resumeEncoding()
            elif command == "stopEncoding":
                dialog.stopEncoding()

    def show_plugin_dialog(self, folder):
        dialog = self.plugin_dialogs.get(folder)
        if dialog is not None:
            if dialog.isMinimized():
                dialog.showNormal()
            elif not dialog.isVisible():
                dialog.show()
            dialog.raise_()
            dialog.activateWindow()

    def open_plugin(self, entry, request=""):
        """Open the plugin's window; `request` is the id of a menu entry it was opened from, passed to its QML."""
        folder = entry.entry.parent
        if folder in self.plugin_dialogs:
            self.show_plugin_dialog(folder)
            if request:
                self.plugin_dialogs[folder].request_menu(request)
            return True
        try:
            dialog = self.plugin_window(folder)
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(None, tr("Could not open plugin"), str(error))
            return False
        dialog.show()
        if request:
            dialog.request_menu(request)
        QTimer.singleShot(400, dialog, lambda: self.offer_plugin_app(entry, dialog))
        return True

    def configure_plugin(self, identifier, key=""):
        """Open the plugin `identifier` on its settings, at the setting `key` from its flow when the plugin shows one,
        as AutomationFlo's Open plugin does."""
        plugin = next((plugin for plugin in self.plugins if plugin.identifier == identifier), None)
        if plugin is None or not self.open_plugin(plugin):
            return False
        dialog = self.plugin_dialogs.get(plugin.entry.parent)
        if dialog is not None and hasattr(dialog, "show_settings"):
            QTimer.singleShot(150, dialog, lambda: dialog.show_settings(key))
        return True

    def apply_remote_choices(self, enabled, port, code, plugins, lan, tailscale=True):
        """Share this MediaFlo as Settings → Remote access says, now rather than when Settings is saved, as when a
        phone is about to scan the QR code."""
        remote.save_options(self.settings, enabled, port, code, plugins, lan, tailscale)
        self.settings.sync()
        self.update_remote_server()
        if hasattr(self, "shell"):
            self.shell.bridge.schedule()

    def show_flow_window(self):
        """Open AutomationFlo in its own window, or bring it forward."""
        from .flow_view import FlowWindow

        if getattr(self, "flow_window", None) is None:
            self.flow_window = FlowWindow(self)
            self.flow_window.finished.connect(self.flow_window_closed)
        self.flow_window.show()
        self.flow_window.raise_()
        self.flow_window.activateWindow()

    def flow_window_closed(self, _result=0):
        if getattr(self, "flow_window", None) is not None:
            self.flow_window.deleteLater()
            self.flow_window = None

    def flow_problems(self):
        """How many things AutomationFlo marks, worked out at most every two seconds: the header asks often, and with
        many plugins building the whole schematic each time would slow it."""
        import time
        from . import flow
        now = time.monotonic()
        cached = getattr(self, "_flow_problems", None)
        if cached is not None and now - cached[0] < 2:
            return cached[1]
        try:
            problems = flow.build(self)["problems"]
        except Exception:  # noqa: BLE001  The header must draw even when a plugin's flow can't be read.
            problems = 0
        self._flow_problems = (now, problems)
        return problems

    def flow_button_state(self):
        """The header's Flow ▾ button: whether this MediaFlo is shared, how many things AutomationFlo marks, and its tip."""
        remote = self.remote_button_state()
        problems = self.flow_problems()
        # Just what it holds; what needs a look and whether this MediaFlo is shared are said in its menu.
        return {"shared": remote["shared"], "problems": problems, "tip": tr("AutomationFlo and MediaFlo Remote")}

    def show_flow_menu(self, position):
        """The header's Flow ▾ menu: AutomationFlo and MediaFlo Remote, each with how it is now."""
        menu = Menu(self)
        problems = self.flow_problems()
        found = menu.addAction("AutomationFlo…" + ("  ·  " + plural(problems, "{v0} needs a look", "{v0} need a look").format(v0=problems)
                                                   if problems else ""), self.show_flow_window)
        found.setShortcut(QKeySequence("Ctrl+Shift+F"))
        found.setProperty("menuIcon", "flow")
        shared = self.remote_button_state()["shared"]
        remote_entry = menu.addAction(tr("MediaFlo Remote…") + "  ·  " + (tr("Shared") if shared else tr("Not shared")), self.show_remote_window)
        remote_entry.setShortcut(QKeySequence("Ctrl+Shift+R"))
        remote_entry.setProperty("menuIcon", "remote")
        menu.popup(position)
        self.flow_menu = menu

    def flow_changed(self):
        """A plugin said something new about its flow: AutomationFlo, where it is open, draws it again."""
        self._flow_problems = None
        window = getattr(self, "flow_window", None)
        if window is not None:
            window.refresh()
        dialog = getattr(self, "settings_dialog", None)
        if dialog is not None and hasattr(dialog, "refresh_flow"):
            dialog.refresh_flow()

    def open_plugin_id(self, identifier):
        """Open the enabled plugin `identifier`'s window, for another plugin. False when it isn't installed and on."""
        plugin = next((plugin for plugin in self.plugins if plugin.identifier == identifier), None)
        return plugin is not None and self.open_plugin(plugin)

    def handle_launch(self, request):
        """Another launch of MediaFlo asked this one to show its window, open a plugin as an app, or (from the tray at
        login) nothing at all."""
        if request.get("plugin") and self.launch_plugin(str(request["plugin"])):
            return
        if request.get("tool") and self.launch_tool(str(request["tool"])):
            return
        if request.get("tray") and not request.get("plugin") and not request.get("tool"):
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def launch_tool(self, name):
        """Open one of MediaFlo's own tools as an app: RenameFlo, its window alone. False for a tool MediaFlo does not have."""
        if name != "renameflo":
            return False
        return self.launch_renameflo()

    def launch_plugin(self, identifier):
        """Open a plugin as an app: its window alone, with MediaFlo kept in the system tray. False when it cannot be,
        with the reason shown once the main window is."""
        plugin = next((plugin for plugin in self.plugins if plugin.identifier == identifier), None)
        if plugin is None or not plugin.app:
            message = (tr("{v0} is not installed, or plugins are turned off in Settings → Plugins.") if plugin is None
                       else tr("{v0} cannot be opened as an app.")).format(v0=plugin.name if plugin else identifier)
            QTimer.singleShot(0, self, lambda: QMessageBox.information(dialog_parent(self), tr("Open plugin"), message))
            return False
        self.keep_running_for(plugin)
        folder = plugin.entry.parent
        if folder in self.plugin_dialogs:
            self.show_plugin_dialog(folder)
            return True
        return bool(self.open_plugin(plugin))

    def keep_running_for(self, plugin):
        """Turn on Keep MediaFlo running in the system tray, which a plugin opened as an app needs."""
        if not tray.keeps_running(self.settings):
            self.settings.setValue(tray.SETTING, True)
            self.statusBar().showMessage(tr("{v0} turned on Keep MediaFlo running in the system tray, so it can open as an "
                                            "app. Turn it off in Settings → General.").format(v0=plugin.name), 20_000)
            if hasattr(self, "automation_owner"):
                self.schedule_automation()

    def set_plugin_app(self, plugin, on):
        """Add the plugin to the app launcher, or remove it. Returns "" when done, else why not."""
        try:
            plugin_apps.set_added(plugin, on)
        except OSError as error:
            return tr("Could not change {v0} in the app launcher: {v1}").format(v0=plugin.name, v1=error)
        if on:
            self.keep_running_for(plugin)
        self.statusBar().showMessage(
            tr("{v0} is now in your app launcher. Open it from there to use it on its own.").format(v0=plugin.name) if on
            else tr("Removed {v0} from your app launcher.").format(v0=plugin.name), 20_000)
        for dialog in self.plugin_dialogs.values():
            dialog.refresh_app()
        return ""

    def set_tool_app(self, tool, on):
        """Add RenameFlo (or another tool) to the app launcher, or remove it. Returns "" when done, else why not."""
        try:
            plugin_apps.set_added(tool, on)
        except OSError as error:
            return tr("Could not change {v0} in the app launcher: {v1}").format(v0=tool.name, v1=error)
        if on:
            self.keep_running_for(tool)
        self.statusBar().showMessage(
            tr("{v0} is now in your app launcher. Open it from there to use it on its own.").format(v0=tool.name) if on
            else tr("Removed {v0} from your app launcher.").format(v0=tool.name), 20_000)
        return ""

    def offer_plugin_app(self, plugin, parent=None):
        """Once per plugin that can be an app, the first time it opens: offer to add it to the app launcher."""
        key = f"plugins/app_offered/{plugin.identifier}"
        if (not self.automate or not plugin.app or not plugin_apps.supported()
                or self.settings.value(key, False, type=bool) or plugin_apps.added(plugin)):
            return
        self.settings.setValue(key, True)
        box = QMessageBox(QMessageBox.Icon.Question, tr("Add {v0} as an app?").format(v0=plugin.name),
                          tr("{v0} can open on its own, like any other app, without the MediaFlo window.").format(v0=plugin.name),
                          QMessageBox.StandardButton.NoButton, parent or dialog_parent(self))
        box.setInformativeText(tr("Add it to your app launcher, then open {v0} from there. MediaFlo starts in the system "
                                  "tray when {v0} needs it. You can change this later in Settings → Plugins.").format(v0=plugin.name))
        if plugin.logo:
            box.setIconPixmap(QIcon(str(plugin.logo)).pixmap(64, 64))
        add = box.addButton(tr("Add {v0} as an app").format(v0=plugin.name), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Not now"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(add)
        box.exec()
        if box.clickedButton() is add:
            problem = self.set_plugin_app(plugin, True)
            if problem:
                QMessageBox.warning(parent or dialog_parent(self), tr("Add {v0} as an app?").format(v0=plugin.name), problem)

    def plugin_window(self, folder):
        """The plugin's window, made (and left hidden) if it is not open yet."""
        if folder in self.plugin_dialogs:
            return self.plugin_dialogs[folder]
        dialog = TranscoderDialog(load_plugin(folder), self.settings, self)
        self.plugin_dialogs[folder] = dialog
        self.plugin_idle_timer.start()
        dialog.changed.connect(self.sync_plugin_activity)
        dialog.pluginSettingsSaved.connect(self.refresh_targets)
        dialog.pluginSettingsSaved.connect(self.sync_metadata_plugins)
        dialog.finished.connect(lambda _result: self.plugin_closed(folder))
        return dialog

    def broadcast_plugin_event(self, name, details, exclude=None):
        """Tell the plugin windows, open or hidden, what happened in MediaFlo: `name` (see plugin_events) with `details`
        as plain values. `exclude` is the window that caused it, which is not told. It never raises, and a plugin that
        fails to handle it does not stop the others."""
        try:
            details = plugin_events.plain(details)
        except (TypeError, ValueError):
            return
        for dialog in list(getattr(self, "plugin_dialogs", {}).values()):
            if dialog is not exclude:
                try:
                    dialog.deliver_event(name, details)
                except Exception:
                    pass

    def close_plugin_window(self, folder):
        """Close the plugin's window and forget it, as when its plugin is replaced or its memory is freed. The next
        plugin_window makes a new one."""
        dialog = self.plugin_dialogs.get(folder)
        if dialog is None:
            return
        dialog.close_for_shutdown()
        if self.plugin_dialogs.get(folder) is dialog:
            self.plugin_closed(folder)

    def unload_idle_plugins(self):
        """Close the plugin windows that have been hidden and idle for a while, to free their QML engines (see
        plugin_idle). A window in use has its idle time start again. Returns how many were closed."""
        now = plugin_idle.clock()
        closed = 0
        for folder, dialog in list(self.plugin_dialogs.items()):
            reason = plugin_idle.keep_reason(self, dialog, now)
            if reason in plugin_idle.ACTIVE:
                dialog.last_active = now
            if not reason:
                self.close_plugin_window(folder)
                closed += 1
        return closed

    def remote_client_seen(self):
        """Another computer just asked this MediaFlo something through Remote access."""
        self.remote_client_at = plugin_idle.clock()

    def plugin_window_busy(self, dialog):
        """Whether reloading the plugin's window now would lose something: work running, files queued, or work its
        adapter is doing in the background."""
        return bool(dialog.state.get("busy") or dialog.state.get("inputs") or dialog.work_in_progress()
                    or dialog.plugin.identifier in plugin_upload.background_activity())

    def reload_updated_plugin(self, folder):
        """Swap the open window of a plugin that was just updated for one made from the new version, so the update is
        used without restarting MediaFlo. An idle window is swapped at once and stays shown or hidden as it was; one
        that is busy is swapped once its work and queue are done. Returns "reloaded", "waiting", "failed", or "" when
        the plugin's window is not open."""
        dialog = self.plugin_dialogs.get(folder)
        if dialog is None:
            self.pending_plugin_reloads.discard(folder)
            return ""
        if self.plugin_window_busy(dialog):
            self.pending_plugin_reloads.add(folder)
            return "waiting"
        self.pending_plugin_reloads.discard(folder)
        shown = dialog.isVisible()
        self.close_plugin_window(folder)
        try:
            dialog = self.plugin_window(folder)
        except (OSError, ValueError, RuntimeError) as error:
            self.toast(tr("Could not reopen the updated plugin: {v0}").format(v0=error), "bad", 10_000)
            return "failed"
        if shown:
            dialog.show()
        return "reloaded"

    def plugin_reload_note(self, plugin):
        """What happened to the plugin's open window after its update installed, to add to the "is installed" message."""
        result = self.plugin_reloads.get(plugin.entry.parent, "")
        if result == "reloaded":
            return tr("Its open window now uses the new version.")
        if result == "waiting":
            return tr("{v0} switches to the new version once its current work and queue are done, or when MediaFlo "
                      "restarts.").format(v0=plugin.name)
        if result == "failed":
            return tr("Restart MediaFlo to use it.")
        return ""

    def finish_plugin_reloads(self):
        for folder in list(self.pending_plugin_reloads):
            dialog = self.plugin_dialogs.get(folder)
            if dialog is None:
                self.pending_plugin_reloads.discard(folder)
            elif not self.plugin_window_busy(dialog):
                name = dialog.plugin.name
                if self.reload_updated_plugin(folder) == "reloaded":
                    self.toast(tr("{v0} now uses its new version.").format(v0=name))

    def has_plugin(self, identifier):
        """Whether the plugin `identifier` is installed and on."""
        return any(plugin.identifier == identifier for plugin in self.plugins)

    def plugin_receivers(self, sender):
        """The enabled plugins other than `sender` that the user lets other plugins send files to; none while plugins
        are kept apart."""
        if plugins_isolated(self.settings):
            return []
        return [{"id": plugin.identifier, "name": plugin.name} for plugin in self.plugins
                if plugin.identifier != sender.identifier and accepts_files(self.settings, plugin)]

    def send_plugin_files(self, sender, identifier, paths, details=None):
        """Hand `paths` and the sender's `details` from the plugin `sender` to the enabled plugin `identifier`, which
        the user must have let take files, opening its window hidden when it is closed. True once it has them."""
        target = next((plugin for plugin in self.plugins if plugin.identifier == identifier
                       and plugin.identifier != sender.identifier and accepts_files(self.settings, plugin)), None)
        if target is None or not (paths or details) or plugins_isolated(self.settings):
            return False
        try:
            dialog = self.plugin_window(target.entry.parent)
        except (OSError, ValueError, RuntimeError) as error:
            self.toast(tr("Could not open plugin: {v0}").format(v0=error), "bad", 10_000)
            return False
        dialog.receive_files(sender, paths, details)
        self.broadcast_plugin_event("pluginFinished", {"id": sender.identifier, "name": sender.name, "kind": "sentFiles",
                                                       "ok": True, "result": f"sent {len(paths)} files to {target.identifier}",
                                                       "to": target.identifier, "paths": list(paths)[:plugin_events.MAX_FILES]},
                                    exclude=self.plugin_dialogs.get(sender.entry.parent))
        if not paths:
            # Only a note between plugins, such as that some work failed; the receiver says so itself.
            return True
        names = ", ".join(Path(path).name for path in paths[:3]) + ("…" if len(paths) > 3 else "")
        message = tr("{v0} sent {v1} to {v2}.").format(v0=sender.name, v1=names, v2=target.name)
        self.statusBar().showMessage(message, 20_000)
        if self.tray is not None and not self.isVisible():
            self.tray.notify(message)
        return True

    def set_plugins_isolated(self, isolated):
        self.settings.setValue(ISOLATE_KEY, bool(isolated))
        self.settings.sync()
        for dialog in self.plugin_dialogs.values():
            dialog.set_state(pluginsIsolated=bool(isolated))

    def ask_connect_plugins(self, plugin):
        """Ask whether to let plugins send each other files, for `plugin`, which asked. True when the user allows it."""
        box = QMessageBox(QMessageBox.Icon.Question, tr("Let plugins share files?"),
                          tr("{v0} asks to let plugins send files to each other.").format(v0=plugin.name))
        box.setInformativeText(tr("Plugins are kept apart until you allow this. Each plugin still needs its own setting "
                                  "turned on, and you can keep them apart again in Settings → Plugins."))
        allow = box.addButton(tr("Allow"), QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton(tr("Not now"), QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is not allow:
            return False
        self.set_plugins_isolated(False)
        return True

    def check_plugin_watches(self):
        """Hand each plugin the videos that have finished arriving in the folder it watches, opening its window
        hidden when it is closed. Runs with each Automation look."""
        chosen = automation.options(self.settings)
        memory = None
        for plugin in self.plugins:
            watch = plugin_watch.load(self.settings, plugin.identifier)
            if not watch["enabled"] or not watch["folder"]:
                continue
            if memory is None:
                memory = plugin_watch.Memory()
            if plugin_watch.folder_problem(watch["folder"], chosen, self.settings.value("output/directory", "", type=str).strip()):
                continue
            found = plugin_watch.ready(plugin.identifier, watch["folder"], chosen.settle, memory, suffixes=SOURCE_SUFFIXES)
            if not found:
                continue
            try:
                dialog = self.plugin_window(plugin.entry.parent)
            except (OSError, ValueError, RuntimeError) as error:
                self.toast(tr("Could not open plugin: {v0}").format(v0=error), "bad", 10_000)
                continue
            if not dialog.receive_watched([entry for entry, _ in found], watch["minMinutes"] * 60):
                continue
            for entry, current in found:
                memory.remember(plugin.identifier, entry, current)
            names = ", ".join(entry.name for entry, _ in found[:3]) + ("…" if len(found) > 3 else "")
            message = tr("{v0} is adding new videos from {v1}: {v2}").format(v0=plugin.name, v1=watch["folder"], v2=names)
            self.statusBar().showMessage(message, 20_000)
            if self.tray is not None and not self.isVisible():
                self.tray.notify(message)
        if memory is not None:
            try:
                memory.save()
            except OSError as error:
                self.toast(tr("Could not save what plugin watch folders handed over: {v0}").format(v0=error), "bad", 10_000)

    def sync_plugin_activity(self):
        self.update_taskbar_progress()
        for dialog in self.plugin_dialogs.values():
            dialog.update_taskbar()
        if self.plugin_flyout.isVisible():
            self.plugin_flyout.refresh()
        self.shell.bridge.schedule()
        if self.pending_plugin_reloads:
            # Not while the plugin's own signal that called this is still running.
            QTimer.singleShot(0, self, self.finish_plugin_reloads)

    def notify_plugin(self, title, message, sound=False):
        # Turned off in Settings → General: the plugin is told it was shown, so it doesn't fall back on its own.
        if not appsettings.notifications(self.settings):
            return True
        if sound:
            QApplication.beep()
        if self.tray is not None and self.tray.icon.isVisible() and QSystemTrayIcon.supportsMessages():
            self.tray.notify(message, title=title)
        elif tray.available() and QSystemTrayIcon.supportsMessages():
            if self.plugin_notification_icon is None:
                self.plugin_notification_icon = QSystemTrayIcon(self._icon, self)
                self.plugin_notification_icon.setToolTip(tr("MediaFlo"))
            self.plugin_notification_icon.show()
            self.plugin_notification_icon.showMessage(title, message, self.windowIcon(), 10_000)
            self.plugin_notification_timer.start(11_000)
        else:
            self.toast(f"{title}: {message}", "info")
        return True

    def hide_plugin_notification_icon(self):
        if self.plugin_notification_icon is not None:
            self.plugin_notification_icon.hide()

    def plugin_closed(self, folder):
        dialog = self.plugin_dialogs.pop(folder)
        if not self.plugin_dialogs:
            self.plugin_idle_timer.stop()
        if dialog.taskbar is not None:
            dialog.taskbar.update(None, force=True)
        dialog.deleteLater()
        self.sync_plugin_activity()

    def plugin_activity(self):
        rows = []
        icons = {plugin.identifier: plugin.icon for plugin in self.plugins}
        progress = plugin_upload.background_progress()
        for identifier, (name, activity) in plugin_upload.background_activity().items():
            known = identifier in progress
            rows.append({"key": identifier, "title": name, "icon": icons.get(identifier, ""), "detail": activity, "visible": True,
                         "busy": not known, "value": progress.get(identifier, 0), "tip": activity, "status": activity, "file": "", "fileCount": "",
                         "filePercent": "", "fileProgress": 0, "paused": False, "elapsed": "", "left": "", "fps": ""})
        for folder, dialog in self.plugin_dialogs.items():
            state = dialog.state
            activity = state.get("pluginActivity", "")
            if not state["busy"]:
                if activity:
                    fraction = state.get("activityProgress", -1)
                    rows.append({"key": str(folder), "title": dialog.windowTitle(), "icon": dialog.plugin_icon, "detail": activity, "visible": True,
                                 "busy": fraction < 0, "value": max(0, fraction), "tip": activity, "status": activity, "file": "", "fileCount": "",
                                 "filePercent": "", "fileProgress": 0, "paused": False, "elapsed": "", "left": "", "fps": ""})
                continue
            progress = state["progress"]
            total = state.get("batchTotal", 0)
            detail = state["status"]
            value = max(0, progress) / 100
            if total:
                index = state["batchIndex"]
                detail = tr("File {v0} of {v1}").format(v0=index, v1=total) + " · " + detail
                value = (index - 1 + value) / total
            stats = state.get("encodeStats") or {}
            encoding = state.get("encoding") and stats.get("elapsed", -1) >= 0
            remaining, fps = stats.get("remaining", -1), stats.get("fps", -1)
            rows.append({"key": str(folder), "title": dialog.windowTitle(), "icon": dialog.plugin_icon, "detail": detail, "visible": True,
                         "busy": progress < 0 and not state["paused"], "value": value, "tip": detail,
                         "status": state["status"], "file": stats.get("file", "") if encoding else "",
                         "fileCount": tr("File {v0} of {v1}").format(v0=state["batchIndex"], v1=total) if total else "",
                         "filePercent": f"{progress}%" if encoding and progress >= 0 else "",
                         "fileProgress": max(0, progress) / 100, "paused": state["paused"],
                         "elapsed": tr("Encoding for {v0}").format(v0=duration_words(stats["elapsed"])) if encoding else "",
                         "left": "" if not encoding else tr("Paused") if state["paused"]
                         else tr("Working out time left…") if remaining < 0 else tr("Less than a minute left")
                         if remaining < 60 else tr("About {v0} left").format(v0=duration_words(remaining)),
                         "fps": tr("{v0} fps").format(v0=f"{fps:.1f}" if fps < 100 else f"{fps:.0f}") if encoding and fps >= 0 else ""})
        return rows

    def fetch_plugin_index(self, done):
        """Read the newer plugin index from GitHub in the background, for Settings → Plugins; when it can't be read,
        the copy bundled with MediaFlo stays. `done(entries)` is called with the entries when it can."""
        worker = Worker(plugin_index.fetch_online)
        self.plugin_index_worker = worker

        def finished(entries):
            try:
                done(entries)
            except RuntimeError:
                # Settings was closed while the list was on its way.
                pass

        worker.signals.finished.connect(finished)
        worker.signals.failed.connect(lambda _problem: None)
        worker.start()

    def _configure_dialog(self, dialog, page, previous_theme):
        dialog.index_fetcher = self.fetch_plugin_index
        dialog.show_page(page)
        dialog.appearance.currentIndexChanged.connect(lambda _: self.theme.preview_mode(dialog.appearance.currentData()))
        labels = Theme.shared()
        previous_labels = labels.buttonLabels
        dialog.button_labels.currentIndexChanged.connect(lambda _: labels.set_button_labels(dialog.button_labels.currentData()))
        accepted = False
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            if not accepted:
                self.theme.preview_mode(previous_theme)
                labels.set_button_labels(previous_labels)
        if accepted:
            options = dialog.options()
            previous = self.naming()
            keystore.save_key(self.settings, dialog.tmdb_key.text().strip())
            keystore.save_key(self.settings, dialog.tvdb_key.text().strip(), "tvdb")
            self.settings.setValue(appsettings.DISABLED_SOURCES, ",".join(dialog.disabled_built_in()))
            self.settings.setValue("metadata/source", dialog.metadata_source.currentData())
            self.settings.setValue("metadata/match_episodes", dialog.match_episodes.currentData())
            self.settings.setValue("metadata/episode_order", dialog.episode_order_kind.currentData())
            self.settings.setValue("filenames/keep_tags", dialog.keep_release_tags.isChecked())
            self.settings.setValue("filenames/tag_delimiters", " ".join(dialog.tag_delimiters.text().split()))
            set_tag_delimiters(dialog.tag_delimiters.text())
            self.settings.setValue("filenames/upper_case_details", dialog.detail_case.currentData())
            self.settings.setValue("filenames/labels", "\n".join(parse_labels(dialog.labels.toPlainText())))
            self.settings.setValue("artwork/warn_overwrite", dialog.warn_overwrite.isChecked())
            self.settings.setValue("artwork/poster_sets", dialog.poster_sets.isChecked())
            mode = dialog.write_mode.currentData()
            if mode != appsettings.write_mode(self.settings) or not self.settings.contains("output/write_mode"):
                # A changed choice takes effect now, Sidecar image on the Artwork tab with it; otherwise the choice
                # made on the Artwork tab is kept.
                changed = mode != appsettings.write_mode(self.settings)
                appsettings.set_write_mode(self.settings, mode)
                if changed:
                    self.sidecar.setChecked(appsettings.WRITE_MODE_PARTS[mode][1])
            self.settings.setValue("output/strip_embedded", dialog.strip_embedded.isChecked() and mode == "images_nfo")
            self.settings.setValue("output/directory", dialog.output_directory.text().strip())
            self.settings.setValue("plugins/destination", dialog.transcode_destination.currentData() or "")
            uploader = dialog.upload_plugin.currentData() or ""
            if uploader != self.settings.value(plugin_upload.SETTING, "", type=str):
                self.settings.remove(plugin_upload.TARGET_SETTING)
            self.settings.setValue(plugin_upload.SETTING, uploader)
            layout = dialog.folder_layout()
            self.settings.setValue("output/movie_folders", layout.movie)
            self.settings.setValue("output/tv_folders", layout.tv)
            self.settings.setValue("output/collections", "\n".join(layout.collections))
            self.settings.setValue("output/existing_folders", dialog.existing_folders.isChecked())
            self.settings.setValue("output/existing_collection", dialog.existing_collection.isChecked())
            self.settings.setValue("output/specials_folder", dialog.specials_folder.currentData())
            # Replaced by the TV folder template, which starts out as what it did.
            self.settings.remove("output/organize_tv")
            self.settings.setValue("output/write_in_place", dialog.write_in_place.isChecked())
            self.settings.setValue("output/fast_start", dialog.keep_fast_start.isChecked())
            self.settings.setValue("output/trash_replaced", dialog.trash_replaced.isChecked())
            self.settings.setValue(metadata_cache.SETTING, dialog.work_offline.isChecked())
            metadata_cache.configure(self.settings)
            server = dialog.media_server_config()
            mediaserver.save_settings(self.settings, server["kind"], server["url"], server["token"], server["remote"],
                                      server["metadata"], server["analyze"])
            self.history.keep_fast_start = dialog.keep_fast_start.isChecked()
            appsettings.set_poster_kinds(self.settings, dialog.poster_kinds())
            self.settings.setValue("output/write_art", " ".join(dialog.art_kinds()))
            self.settings.setValue("artwork/naming", dialog.art_naming.currentData())
            for key, name in dialog.art_names().items():
                if dialog.art_naming.currentData() == "custom":
                    self.settings.setValue(f"artwork/names/{key}", name)
                else:
                    self.settings.remove(f"artwork/names/{key}")
            self.refresh_move_option()
            self.refresh_collection_option()
            self.settings.setValue("subtitles/default_language", options.default_language)
            self.settings.setValue("subtitles/rename_standard", options.rename_standard)
            self.settings.setValue("subtitles/rename_captions", options.rename_captions)
            self.settings.setValue("subtitles/clean_on_apply", dialog.clean_on_apply.isChecked())
            self.settings.setValue("queue/fold_companions", dialog.fold_companions.isChecked())
            self.settings.setValue("subtitles/replacements", dialog.replacements.toPlainText().strip())
            self.settings.setValue("subtitles/ignored_words", dialog.ignored_words.toPlainText().strip())
            self.settings.setValue("filenames/thumbnails", options.thumbnails)
            self.settings.setValue("updates/check_on_start", dialog.check_updates_on_start.isChecked())
            self.settings.setValue(appsettings.NOTIFICATIONS_SETTING, dialog.notifications.isChecked())
            self.settings.setValue("session/restore_queue", dialog.restore_queue.isChecked())
            scan_folder = dialog.scan_folder.text().strip()
            scan_now = scan_folder and scan_folder != self.settings.value("session/scan_folder", "", type=str)
            self.settings.setValue("session/scan_folder", scan_folder)
            self.settings.setValue("queue/remove_finished", dialog.remove_finished.isChecked())
            self.settings.setValue("plugins/enabled", dialog.plugin_enabled.isChecked())
            self.settings.setValue("plugins/folder", dialog.plugin_folder.text().strip())
            self.settings.setValue(UPDATE_FOLDER_KEY, dialog.plugin_update_folder.text().strip())
            self.settings.setValue("plugins/activity_indicator", dialog.plugin_indicator.currentData())
            self.settings.setValue("plugins/suggest", dialog.plugin_suggest.isChecked())
            if dialog.plugin_icons_choice is not None:
                self.settings.setValue(appsettings.PLUGIN_ICONS_SETTING, dialog.plugin_icons_choice)
            if dialog.plugins_isolated.isChecked() != plugins_isolated(self.settings):
                self.set_plugins_isolated(dialog.plugins_isolated.isChecked())
            self.settings.setValue(ORDER_KEY, ",".join(dialog.plugin_order))
            self.settings.setValue(OFF_KEY, ",".join(dialog.plugins_turned_off()))
            self.save_plugin_repositories(dialog.plugin_repository_choices())
            self.load_configured_plugin()
            destination = self.selected_destination_plugin()
            destination_name = destination.name if destination is not None else ""
            for plugin_dialog in self.plugin_dialogs.values():
                plugin_dialog.set_destination_name(destination_name)
                plugin_dialog.set_state(**metadata_state(plugin_dialog.plugin, self.settings))
            self.shell.bridge.schedule()
            automation.save_options(self.settings, dialog.automation_options())
            remote.save_options(self.settings, dialog.remote_sharing(), dialog.remote_port.value(), dialog.remote_code,
                                dialog.remote_plugins.isChecked(), dialog.remote_lan.isChecked(), dialog.remote_tailscale.isChecked())
            # A plugin may have turned the tray on while Settings was open, so only a change made here is saved.
            if dialog.keep_in_tray.isChecked() != dialog.keep_in_tray_was:
                self.settings.setValue(tray.SETTING, dialog.keep_in_tray.isChecked())
            if dialog.automation_login.isChecked() != autostart.enabled():
                try:
                    autostart.set_enabled(dialog.automation_login.isChecked())
                except OSError as error:
                    QMessageBox.warning(None, tr("Automation"), tr("Starting MediaFlo when you log in could not be changed: {v0}").format(v0=error))
            if dialog.renameflo_app.isChecked() != dialog.renameflo_app_was and plugin_apps.supported():
                problem = self.set_tool_app(plugin_apps.renameflo(), dialog.renameflo_app.isChecked())
                if problem:
                    QMessageBox.warning(None, tr("Tools"), problem)
            self.save_undo_retention(dialog.undo_retention())
            self.settings.setValue("metadata/language", dialog.metadata_language.currentData())
            self.settings.setValue("metadata/country", dialog.metadata_country.currentData())
            self.settings.setValue("artwork/language", dialog.artwork_language.currentData())
            self.settings.setValue("appearance/size_units", dialog.size_units.currentData())
            Theme.shared().set_size_units(dialog.size_units.currentData())
            self.theme.set_mode(dialog.appearance.currentData())
            save_button_labels(self.settings, dialog.button_labels.currentData())
            previous_language = self.settings.value("appearance/language", "system", type=str)
            self.settings.setValue("appearance/language", dialog.interface_language.currentData())
            if dialog.interface_language.currentData() != previous_language:
                QMessageBox.information(None, tr("Language"), tr("Restart MediaFlo to show the menus and messages in the new language."))
            self.settings.sync()
            self.schedule_automation()
            self.update_remote_server()
            self.prepare_library()
            self.save_current()
            self.settings.setValue("naming/movie_template", dialog.movie_template.text().strip() or DEFAULT_TEMPLATES["movie"])
            self.settings.setValue("naming/tv_template", dialog.tv_template.text().strip() or DEFAULT_TEMPLATES["tv"])
            self.update_proposed_filenames(previous)
            self.refresh()
            self.load_current()
            self.refresh_subtitles()
            self.refresh_key_banner()
            self.read_details_for_names(self.items)
            if scan_now:
                # A newly chosen folder is scanned now rather than at the next start.
                self.scan_startup_folder()

    def undo_retention(self):
        """How long Undo keeps changes, from Settings → Undo history: 30 days unless chosen otherwise."""
        return appsettings.undo_retention(self.settings)

    def save_undo_retention(self, retention):
        """Keep changes for as long as Settings now say. Changes Undo holds now are only removed after asking."""
        if retention == self.history.retention:
            return
        dropped = self.history.would_drop(retention)
        if dropped and QMessageBox.question(
                None, tr("Undo history"), plural(dropped, "The new limit removes {v0} change from Undo now. It cannot be undone after that. Continue?",
                                                 "The new limit removes {v0} changes from Undo now. They cannot be undone after that. Continue?").format(v0=dropped),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            self.statusBar().showMessage(tr("Undo keeps changes as before."), 8000)
            return
        self.settings.setValue("undo/limit", retention.kind)
        self.settings.setValue(f"undo/{retention.kind}", retention.value)
        self.history.retention = retention
        removed = self.history.prune()
        if removed:
            self.statusBar().showMessage(plural(removed, "Removed {v0} older change from Undo.", "Removed {v0} older changes from Undo.").format(v0=removed), 8000)

    def subtitle_options(self):
        return appsettings.subtitle_options(self.settings)

    def subtitle_rename_changed(self, enabled):
        self.settings.setValue("subtitles/rename", enabled)
        self.settings.sync()
        self.refresh_subtitles()
        self.refresh()

    def open_link(self, link):
        """Open a link from text in the window: `settings:<key>` opens that Settings page, anything else the browser."""
        key = settings_page(link)
        if key:
            self.configure(page=key)
        else:
            QDesktopServices.openUrl(QUrl(link))

    def explain_settings(self, title, text, page):
        """Say what needs changing in Settings, with a button that opens the page it is on."""
        box = QMessageBox(QMessageBox.Icon.Information, title, text, QMessageBox.StandardButton.Ok)
        go = box.addButton(tr("Open Settings"), QMessageBox.ButtonRole.ActionRole)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is go:
            self.configure(page=page)

    def refresh_key_banner(self):
        missing = not (keystore.load_key(self.settings, "tmdb") or keystore.load_key(self.settings, "tvdb"))
        self.banner_text.setText(settings_link_html(tr("Add a TMDB or TheTVDB key in Settings → Matching & metadata to search movies. "
                                                       "TVmaze searches TV without one.")))
        self.key_banner.setVisible(missing and not self.key_banner_dismissed)

    def input_directory(self):
        previous = self.settings.value("input/last_directory", "", type=str)
        if previous and Path(previous).is_dir():
            return previous
        videos = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)
        if videos and Path(videos).is_dir():
            return videos
        return str(Path.home())

    def add_files(self):
        paths = pickers.files(tr("Add videos and subtitles"), self.input_directory(), tr("Videos, subtitles, and thumbnails (*.mp4 *.m4v *.mkv *.srt *.jpg *.jpeg *.png *.MP4 *.M4V *.MKV *.SRT *.JPG *.JPEG *.PNG)"))
        if paths:
            self.settings.setValue("input/last_directory", str(Path(paths[0]).absolute().parent))
            self.settings.sync()
            self.add_paths(paths)

    def add_folder(self):
        path = pickers.folder(tr("Scan folder and subfolders"), self.input_directory())
        if path:
            self.settings.setValue("input/last_directory", str(Path(path).absolute()))
            self.settings.sync()
            self.add_paths([path])

    def add_paths(self, paths, startup=False):
        if self.busy:
            return
        known = {str(item.path.absolute()) for item in self.items}
        listed_videos = [item for item in self.items if not sidecar_kind(item.path)]

        def scan(control):
            found = collect(paths)
            sidecars = collect_sidecars(paths)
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
            # Subtitles and thumbnails no video in the list claims are listed as files of their own.
            if not control.cancelled:
                videos = listed_videos + [item for item in loaded if not sidecar_kind(item.path)]
                new = [path for path in sidecars if str(path.absolute()) not in known]
                loaded += [guess(path) for path in unlinked_sidecars(new, videos, chosen=paths)]
            return found + sidecars, loaded, errors

        message = tr("Scanning {v0}…").format(v0=Path(paths[0]).name) if len(paths) == 1 else tr("Scanning…")
        self.run_worker(scan, lambda result: self.paths_added(paths, *result, startup=startup), message=message, progress=True)

    def paths_added(self, paths, found, loaded, errors, startup=False):
        known = {str(item.path.absolute()) for item in self.items}
        added = [item for item in loaded if str(item.path.absolute()) not in known]
        for item in added:
            labels = self.restored_labels.pop(str(item.path.absolute()), None)
            if labels is not None:
                item.labels = labels
        self.items.extend(added)
        self.queue_order.extend(added)
        for item in added:
            self.item_baselines[id(item)] = self.item_state(item)
        self.refresh()
        if added:
            self.broadcast_plugin_event("filesAdded", {"count": len(added), "kinds": sorted({item.kind for item in added}),
                                                       "paths": [str(item.path) for item in added[:plugin_events.MAX_FILES]]})
            self.select_items(added)
        elif self.current is None and self.items:
            self.table.selectRow(0)
        self.refresh_subtitles()
        associated = {os.path.normcase(os.path.abspath(entry.path))
                      for entries in self.subtitle_cache.values() for entry in entries if not entry.ambiguous}
        associated |= {os.path.normcase(os.path.abspath(item.path)) for item in self.items if sidecar_kind(item.path)}
        unmatched_subtitles = [Path(path).name for path in paths if Path(path).suffix.lower() == ".srt"
                               and os.path.normcase(os.path.abspath(path)) not in associated]
        if unmatched_subtitles:
            QMessageBox.information(None, tr("Subtitles not linked yet"), "These subtitles could not be linked unambiguously to a video in the list. Matching the video may identify more subtitles. Review the subtitle preview before applying changes:\n\n" + "\n".join(unmatched_subtitles))
        if errors:
            QMessageBox.warning(None, tr("Could not read some files"), "\n".join(errors))
        folders = [Path(path).name for path in paths if Path(path).is_dir()]
        if not found and folders and startup:
            self.toast(tr("No videos, subtitles, or episode thumbnails were found in {v0} or its subfolders.").format(v0=folders[0]), "warning")
            return
        if not found and folders:
            QMessageBox.information(None, tr("No videos found"), tr("No videos, subtitles, or episode thumbnails were found in {v0} or its subfolders.").format(v0=folders[0]))
        if self.last_cancelled:
            self.toast(plural(len(added), "Scan cancelled. Added {v0} file.", "Scan cancelled. Added {v0} files.").format(v0=len(added)), "warning")
        else:
            self.toast(plural(len(added), "Added {v0} file.", "Added {v0} files.").format(v0=len(added)))

    def plugin_badges(self):
        """{path key: (badge, colour, plugin name)} for the files in the list that a plugin with a badge made."""
        plugins = {plugin.identifier: plugin for plugin in getattr(self, "plugins", []) if plugin.badge}
        if not plugins or not self.items:
            return {}
        return {path: (plugins[owner].badge, plugins[owner].color, plugins[owner].name)
                for path, owner in plugin_badges.load().items() if owner in plugins}

    def fold_companions(self):
        """With the setting on, subtitles and images listed on their own that are matched to the same name as a video
        leave the list and go with that video, keeping the language and flags chosen for them. Returns the videos
        that took files, and those selected or being reviewed, so they can be selected again."""
        if self.busy or not appsettings.fold_companions(self.settings):
            return []
        folds = [(file, video) for file, video in companion_folds(self.items, self.subtitle_options())
                 if not self.jobs.locked(file) and not self.jobs.locked(video)]
        if not folds:
            return []
        selected = [self.items[row] for row in self.selected_rows()]
        if any(file is self.current for file, _ in folds):
            self.save_current()
        gone = set()
        for file, video in folds:
            key = str(file.path)
            if key not in video.companions:
                video.companions.append(key)
            if key in file.subtitle_overrides:
                video.subtitle_overrides.setdefault(key, file.subtitle_overrides[key])
            gone.add(id(file))
            if self.current is file:
                self.current = video
                selected.append(video)
            selected = [video if chosen is file else chosen for chosen in selected]
        self.items = [item for item in self.items if id(item) not in gone]
        self.queue_order = [item for item in self.queue_order if id(item) not in gone]
        for file, _ in folds:
            self.item_baselines.pop(id(file), None)
        self.toast(plural(len(folds), "{v0} file now goes with its video.", "{v0} files now go with their videos.").format(v0=len(folds)))
        return list({id(item): item for item in selected}.values())

    def refresh(self):
        reselect = self.fold_companions()
        self.refresh_rows()
        if reselect:
            current = self.current
            self.select_items([current, *[item for item in reselect if item is not current]] if current in reselect else reselect)
            self.load_current()

    def refresh_rows(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.items))
        listings = {}
        self.subtitle_cache = {}
        self.queue_groups = {}
        self.change_cache = {}
        options = self.subtitle_options()
        # Where each file goes is shown beside its new name while files are moved into collections.
        destination, layout = self.output_location()
        collections = layout if layout and layout.collections else None
        keep_fast_start = appsettings.keep_fast_start(self.settings)
        posters_on, art_kinds = appsettings.poster_kinds(self.settings), appsettings.art_kinds(self.settings)
        art_names = appsettings.art_names(self.settings)
        made_by = self.plugin_badges()
        for row, item in enumerate(self.items):
            check = QStandardItem()
            self.table.setItem(row, 0, check)
            concern = ""
            try:
                if sidecar_kind(item.path):
                    # A subtitle listed on its own shows its own language, and an image what it is.
                    entries = subtitle_entries(item, item.filename or item.path.name, options)
                    pill = sidecar_pill(item, entries)
                    subtitles, subtitle_names = pill[1], []
                else:
                    entries = subtitle_entries(item, item.path.name, peers=self.items, listings=listings)
                    pill = subtitle_pill(entries)
                    subtitle_names = [entry.path.name for entry in entries]
                    if not entries:
                        subtitles = "None"
                    elif any(entry.blocking for entry in entries):
                        subtitles = tr("⚠ {v0} linked, needs attention").format(v0=len(entries))
                    else:
                        subtitles = tr("✓ {v0} linked").format(v0=len(entries))
                self.subtitle_cache[id(item)] = entries
                concern = subtitle_concern(entries)
            except OSError:
                entries, subtitle_names = [], []
                subtitles = "Could not inspect"
                pill = ("red", tr("Could not inspect"))
            # Whether applying would change anything: a file already named, filed, and tagged as matched says so.
            try:
                self.change_cache[id(item)] = pending_change(item, self.planned_target(item)[0].path, entries, appsettings.embeds(self.settings)) if item.matched else ""
            except (OSError, ValueError):
                self.change_cache[id(item)] = ""
            group, level, state = self.status_state(item, entries)
            self.queue_groups[id(item)] = group
            check.setData(group, Qt.ItemDataRole.UserRole)
            low_confidence = item.matched and item.match_confidence in LOW_CONFIDENCE
            if low_confidence:
                check.setBackground(LOW_CONFIDENCE_BACKGROUND)
            for column, text in enumerate((item.path.name, item.filename, subtitles, display_status(item.status)), 1):
                cell = QStandardItem(text)
                if low_confidence:
                    cell.setBackground(LOW_CONFIDENCE_BACKGROUND)
                if column == 1:
                    tooltip = str(item.path)
                elif column == 3 and subtitle_names:
                    tooltip = "\n".join(subtitle_names)
                elif column == 2:
                    tooltip = tr("Will be renamed from {v0}").format(v0=item.path.name) if text != item.path.name else tr("Name unchanged")
                elif column == 4:
                    reasons = [reason for _kind, _tab, reason in review_issues(item, entries)]
                    tooltip = tr(item.status) + ("\n\n" + "\n".join(reasons) if reasons else "")
                else:
                    tooltip = text
                cell.setToolTip(tooltip if column == 4 else tr(tooltip))
                if column == 2:
                    # A bolt beside the new name says whether the MP4 will be fast start once applied, or once
                    # applied, whether it is.
                    fast = fast_start_state(item, keep_fast_start)
                    if fast is not None:
                        cell.setData(fast[0], BADGE_ROLE)
                        cell.setToolTip(cell.toolTip() + "\n\n" + fast[2])
                    if badge := made_by.get(plugin_badges.key(item.path)):
                        cell.setData(badge, PLUGIN_BADGE_ROLE)
                        cell.setToolTip(cell.toolTip() + "\n\n" + tr("Made by {v0}").format(v0=badge[2]))
                if column == 2 and text != item.path.name:
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
                if column == 3 and concern:
                    cell.setBackground(SUBTITLE_CONCERN_COLORS[concern])
                    cell.setData(concern, Qt.ItemDataRole.UserRole)
                    cell.setToolTip("\n".join([tr("Click to open the Subtitles tab for details."), *subtitle_problem_lines(entries)]))
                if column == 2:
                    if not item.matched and text == item.path.name:
                        detail = tr("Match it to propose a new name")
                    else:
                        detail = tr("was {v0}").format(v0=item.path.name) if text != item.path.name else tr("Name unchanged")
                    if collections:
                        detail = item_collection(item, collections) + " · " + detail
                    cell.setData(detail, DETAIL_ROLE)
                    flags = match_flags(item.match_reasons) if item.matched and not item.status.startswith("Done") else []
                    if flags:
                        label, flag_level = match_flag_summary(flags)
                        cell.setData((label, flag_level, self.match_flag_tip(item, flags)), MATCH_FLAG_ROLE)
                    if (posters_on or art_kinds) and item.matched and not item.status.startswith("Done"):
                        # The artwork for media servers applying it will save, so it shows before anything is written.
                        target, art_layout = self.planned_target(item)
                        planned = planned_artwork(target, art_layout, posters_on, art_kinds, self.poster_choices, self.art_unavailable, art_names)
                        if planned:
                            cell.setData(("rename", plural(len(planned), "+{v0} image", "+{v0} images").format(v0=len(planned))), PILL_ROLE)
                            cell.setToolTip(cell.toolTip() + "\n\n" + tr("Also saves for media servers: {v0}").format(
                                v0=", ".join(filename + (" " + tr("(replaces the one there)") if replacing else "") for _, filename, replacing in planned)))
                if column == 3:
                    cell.setData(pill, PILL_ROLE)
                if column == 4:
                    cell.setData((level, state), PILL_ROLE)
                self.table.setItem(row, column, cell)
            size = file_size(item)
            size_cell = QStandardItem(size_text(size, appsettings.size_units(self.settings)) if size else "")
            size_cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            size_cell.setToolTip(tr("{v0} bytes").format(v0=f"{size:,}") if size else "")
            self.table.setItem(row, 5, size_cell)
        self.table.blockSignals(False)
        self.fit_review_pane()
        self.clear_queue_action.setEnabled(bool(self.items))
        self.compare_tracks_action.setEnabled(bool(self.items))
        self.batch_edit_action.setEnabled(bool(self.items))
        self.renumber_action.setEnabled(bool(self.items))
        self.fit_pill_columns()
        self.apply_queue_filter()
        self.update_summary()
        # A file's collection can change after it is selected, as when matching finds its show in Kids/General.
        self.update_collection_button()

    @staticmethod
    def match_flag_tip(item, flags):
        """What a row's weak-match pill says on hover: each weak point, then the score and every reason for it."""
        return "\n".join([*(label for _key, label, _level in flags), "", tr("Match score {v0} of 100").format(v0=item.match_score),
                          score_text(item.match_reasons)])

    def status_state(self, item, entries):
        """(group, level, text) for a file's Status pill, including where it is in the write queue."""
        group, level, state = queue_state(item, entries, getattr(self, "change_cache", {}).get(id(item), ""))
        writing = self.jobs.state(item)
        if writing:
            level, state = {"running": ("rename", tr("Writing…")), "written": ("ready", tr("Written"))}.get(writing, ("muted", tr("Queued")))
        return group, level, state

    def refresh_statuses(self):
        """Update the Status column and the filter counts from what is already known, without looking at any file
        again. The write queue does this as it moves from file to file: reading every folder again each time keeps
        the window from responding while a long queue runs, most of all on a network drive."""
        if self.table.rowCount() != len(self.items):
            self.refresh()
            return
        self.table.blockSignals(True)
        for row, item in enumerate(self.items):
            try:
                self.change_cache[id(item)] = (pending_change(item, self.planned_target(item)[0].path, self.subtitle_cache.get(id(item), []), appsettings.embeds(self.settings))
                                               if item.matched else "")
            except (OSError, ValueError):
                self.change_cache[id(item)] = ""
            group, level, state = self.status_state(item, self.subtitle_cache.get(id(item), []))
            self.queue_groups[id(item)] = group
            check, cell = self.table.item(row, 0), self.table.item(row, 4)
            if check is not None:
                check.setData(group, Qt.ItemDataRole.UserRole)
            if cell is not None:
                cell.setText(display_status(item.status))
                reasons = [reason for _kind, _tab, reason in review_issues(item, self.subtitle_cache.get(id(item), []))]
                cell.setToolTip(tr(item.status) + ("\n\n" + "\n".join(reasons) if reasons else ""))
                cell.setData((level, state), PILL_ROLE)
        self.table.blockSignals(False)
        self.fit_pill_columns()
        self.apply_queue_filter()
        self.update_summary()

    def fit_pill_columns(self):
        """Widen the Status and Subtitles columns so no pill is cut short. A column the user made wider stays so."""
        font = QFont(self.table.font())
        font.setBold(True)
        metrics = QFontMetrics(font)
        header = self.table.horizontalHeader()
        for column in (3, 4):
            texts = [self.table.item(row, column).data(PILL_ROLE)[1] for row in range(self.table.rowCount())
                     if self.table.item(row, column) is not None and self.table.item(row, column).data(PILL_ROLE)]
            needed = max((metrics.horizontalAdvance(text) for text in texts), default=0) + 30 + 18 + 8
            needed = max(needed, header.fontMetrics().horizontalAdvance(self.table.horizontalHeaderItem(column).text()) + 30)
            if header.sectionSize(column) < needed:
                header.resizeSection(column, needed)

    def apply_queue_filter(self, *_args):
        """Show only the files in the chosen group whose names contain the filter text, and count each group."""
        counts = self.group_counts()
        self.update_steps(counts)
        for key, label in QUEUE_FILTERS:
            button = self.filter_buttons[key]
            button.setText(f"{tr(label)}  {counts[key]}")
            button.setVisible(key == "all" or counts[key] > 0 or button.isChecked())
        chosen = next((key for key, button in self.filter_buttons.items() if button.isChecked()), "all")
        rules = queue_rules.parse(self.queue_filter_text.text())
        if rules.needs_media:
            self.read_details_for_rules()
        if counts["review"] != getattr(self, "review_issue_count", 0):
            # The review panel's Next issue button shows the count.
            self.review_issue_count = counts["review"]
            self.sync_review()
        for row, item in enumerate(self.items):
            shown = (chosen in ("all", self.queue_groups.get(id(item), "match"))
                     if chosen != "review" else bool(review_issues(item, self.subtitle_cache.get(id(item), []))))
            shown = shown and (not rules or queue_rules.fits(item, rules, file_size(item) if any(name == "size" for name, _ in rules.rules) else None))
            self.table.setRowHidden(row, not shown)
        self.queue_filter_text.setToolTip(rules.error or tr("Words in the name, or rules such as codec:hevc, res:2160p, length:>90, "
                                                            "size:>4g, score:<70, kind:tv, or /a pattern/. Select all then picks just these."))

    def read_details_for_rules(self):
        """Read the video details a filter rule such as codec:hevc needs, once, for the videos not read yet."""
        if not hasattr(self, "rules_tried"):
            self.rules_tried = set()
        tried = self.rules_tried
        pending = [item for item in self.items if item.media is None and id(item) not in tried
                   and not sidecar_kind(item.path) and not self.jobs.locked(item)]
        if not pending or self.busy:
            return
        tried.update(id(item) for item in pending)

        def read_all(control):
            results = []
            for index, item in enumerate(pending):
                if control.cancelled:
                    break
                control.report(index, len(pending))
                results.append(read_media_details(item.path))
            return results

        def read(results):
            for item, details in zip(pending, results):
                item.media = details or {}
            self.apply_queue_filter()

        self.run_worker(read_all, read, message=tr("Reading video details for the filter…"), progress=True)

    def next_review_issue(self):
        issues = [(row, item, kind, tab, reason)
                  for row, item in enumerate(self.items)
                  for kind, tab, reason in review_issues(item, self.subtitle_cache.get(id(item), []))]
        if not issues:
            return
        current = next((index for index, (_, item, kind, _, _) in enumerate(issues)
                        if self.next_issue_cursor == (id(item), kind)), None)
        if current is None:
            row = self.table.currentRow()
            next_index = next((index for index, issue in enumerate(issues) if issue[0] > row), 0)
        else:
            next_index = (current + 1) % len(issues)
        row, item, kind, tab, reason = issues[next_index]
        self.show_filter("review")
        self.select_items([item])
        self.details.setCurrentIndex(tab)
        self.queue_view.show_row(row)
        self.next_issue_cursor = (id(item), kind)
        self.statusBar().showMessage(reason, 7000)

    def dismiss_key_banner(self):
        self.key_banner_dismissed = True
        self.key_banner.setVisible(False)

    def open_subtitle_details(self, row, column):
        cell = self.table.item(row, 3)
        if column == 3 and cell is not None and cell.data(Qt.ItemDataRole.UserRole):
            self.table.selectRow(row)
            self.details.setCurrentWidget(self.subtitle_tab)

    def update_summary(self):
        selected = self.target_items() if hasattr(self, "filter_buttons") else []
        attention = sum(any(entry.blocking for entry in self.subtitle_cache.get(id(item), [])) for item in selected)
        self.apply_warning.setText(plural(attention, "⚠ {v0} selected file has subtitles that need attention",
                                          "⚠ {v0} selected files have subtitles that need attention").format(v0=attention) if attention else "")
        self.apply_count.setText(tr("{v0} of {v1} selected · Ctrl+A selects all").format(v0=len(selected), v1=len(self.items)) if self.items else "")
        if hasattr(self, "move_target") and self.uploading():
            self.apply_button.setText(plural(len(selected), "Apply and upload {v0} file", "Apply and upload {v0} files").format(v0=len(selected))
                                      if selected else tr("Apply and upload selected files"))
        else:
            self.apply_button.setText(plural(len(selected), "Apply {v0} file", "Apply {v0} files").format(v0=len(selected)) if selected else tr("Apply selected files"))
        self.apply_button.setEnabled(bool(selected))
        rewrites = self.full_writes(selected)
        tip = tr("Write the selected files (Ctrl+Return)")
        if rewrites:
            total = sum(size for _, size in rewrites)
            tip += "\n\n" + plural(len(rewrites), "{v0} file is written again in full, {v1} in all:", "{v0} files are written again in full, {v1} in all:").format(
                v0=len(rewrites), v1=size_text(total, appsettings.size_units(self.settings))) + "\n" + "\n".join(f"• {reason}" for reason in sorted({reason for reason, _ in rewrites}))
            self.apply_count.setText(self.apply_count.text() + " · " + tr("copies {v0}").format(
                v0=size_text(total, appsettings.size_units(self.settings))))
        elif selected:
            tip += "\n\n" + tr("Every selected file is changed in place or renamed; nothing is copied.")
        self.apply_button.setToolTip(tip)
        if not self.items:
            self.summary_label.setText(tr("No files in the list"))
            self.sync_footer()
            return
        matched = sum(item.matched for item in self.items)
        needs_check = sum(item.status.startswith("Check match") for item in self.items)
        text = plural(len(self.items), "{v0} file · {v1} matched", "{v0} files · {v1} matched").format(v0=len(self.items), v1=matched)
        if needs_check:
            text += tr(" · {v0} to check").format(v0=needs_check)
        self.summary_label.setText(text)
        self.sync_footer()

    def full_writes(self, items):
        """[(why, size)] for the files applying writes again in full rather than changing in place or renaming: tags
        written to a copy (Settings → Saving files), MP4s made fast start, and files moved to another drive. Rare MP4
        layouts that cannot be changed in place are copied too, and are only found when applying."""
        in_place = self.settings.value("output/write_in_place", True, type=bool)
        keep_fast_start = appsettings.keep_fast_start(self.settings)
        destination, _layout = self.output_location()
        found = []
        for item in items:
            if sidecar_kind(item.path) or not item.matched:
                continue
            size = file_size(item)
            if not size:
                continue
            if destination and not same_drive(item.path, destination):
                found.append((tr("moved to another drive"), size))
            elif not in_place:
                found.append((tr("tags are written to a copy, as Settings → Saving files says"), size))
            elif keep_fast_start and is_fast_start(item.path) is False:
                found.append((tr("made fast start"), size))
        return found

    def show_queue_menu(self, position):
        rows = self.selected_rows()
        if not rows:
            return
        menu = self.queue_context_menu(rows)
        # Its chosen entry runs just after it closes, so it goes a moment later.
        menu.aboutToHide.connect(lambda: QTimer.singleShot(1000, menu.deleteLater))
        menu.exec(position)

    def queue_context_menu(self, rows):
        menu = Menu(self)
        menu.addAction(tr("Match selected…"), self.find_matches)
        menu.addAction(tr("Unmatch"), self.unmatch)
        menu.addAction(tr("Edit fields…"), self.batch_edit)
        menu.addAction(tr("Renumber episodes…"), self.renumber_episodes)
        menu.addAction(tr("Re-read video details"), self.reread_details)
        tracks_menu = menu.addMenu(tr("Tracks"))
        tracks_menu.addAction(tr("Audio languages…"), self.change_audio_languages)
        tracks_menu.addAction(tr("Remove audio tracks…"), self.change_audio_tracks)
        tracks_menu.addAction(tr("Subtitle tracks…"), self.change_subtitle_tracks)
        tracks_menu.addAction(tr("Track names…"), self.change_track_names)
        tracks_menu.addAction(tr("Track order…"), self.change_track_order)
        tracks_menu.addSeparator()
        tracks_menu.addAction(tr("Compare tracks…"), self.show_track_comparison)
        tracks_menu.setToolTipsVisible(True)
        menu.addAction(tr("Make fast start"), self.make_fast_start)
        self.fill_labels_menu(menu.addMenu(tr("Labels")))
        self.fill_episode_order_menu(menu.addMenu(tr("Episode order")))
        self.fill_cleanup_menu(menu.addMenu(tr("Clean up subtitles")))
        if not self.collection_button.isHidden():
            self.fill_collection_menu(menu.addMenu(tr("Collection")))
        menu.addSeparator()
        menu.addAction(tr("Move up"), lambda: self.move_queue_selected(-1))
        menu.addAction(tr("Move down"), lambda: self.move_queue_selected(1))
        menu.addSeparator()
        item = self.items[rows[0]]
        folder = item.path.parent
        menu.addAction(tr("Show original in folder"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
        destination = self.destination_folder(item)
        go = menu.addAction(tr("Open destination folder"), lambda: self.open_destination_folder(item))
        go.setEnabled(destination is not None)
        go.setToolTip(str(destination) if destination else tr("Match the file first to see where it goes."))
        menu.setToolTipsVisible(True)
        menu.addAction(tr("Remove from list"), self.remove_selected)
        return menu

    def destination_folder(self, item):
        """The folder `item` goes to when applied, from the save location and its folders, or None before it is
        matched, when where it goes is not known yet."""
        if not item.matched or not item.filename:
            return None
        target, _layout = self.planned_target(item)
        return target.path.parent

    def open_destination_folder(self, item):
        """Open the folder `item` goes to. A folder Apply has not made yet opens the nearest one that is there."""
        wanted = folder = self.destination_folder(item)
        if folder is None:
            return
        while not folder.is_dir() and folder.parent != folder:
            folder = folder.parent
        if folder != wanted:
            self.statusBar().showMessage(tr("{v0} is made when the file is applied; opened {v1}.").format(v0=wanted, v1=folder), 8000)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def selection_changed(self):
        """Apply and the batch options act on the selected files, so their counts follow the selection."""
        if hasattr(self, "artwork_all"):
            self.update_artwork_scope()
        if hasattr(self, "apply_button"):
            self.update_summary()
            self.update_collection_button()

    def select_items(self, items):
        """Select just these files, so the next Match, Apply, or batch change acts on them, and review the first."""
        wanted = {id(item) for item in items}
        rows = [row for row, item in enumerate(self.items) if id(item) in wanted]
        if not rows:
            return
        model = self.table.model()
        selection = QItemSelection()
        for row in rows:
            selection.select(model.index(row, 0), model.index(row, model.columnCount() - 1))
        self.table.setCurrentCell(rows[0], 0)
        self.table.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def visible_items(self):
        return [item for row, item in enumerate(self.items) if not self.table.isRowHidden(row)]

    def selected_rows(self):
        """Selected row numbers in list order, or the current row when nothing is selected."""
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        # Files hidden by the filter are left out, so Select all and a batch change only touch what is shown.
        return [row for row in rows if row < len(self.items) and not self.table.isRowHidden(row)]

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
        self.toast(plural(len(items), "Updated fields in {v0} file.", "Updated fields in {v0} files.").format(v0=len(items)))

    @staticmethod
    def tag_number(item, name, fallback):
        value = item.values.get(name, "").strip()
        return int(value) if value.isdecimal() else fallback

    def renumber_episodes(self):
        """Number the embedded episode tags of the selected files in list order. The match and filenames are left
        alone, so nothing has to be searched again."""
        if self.busy:
            return
        self.save_current()
        items = [item for item in self.target_items() if not sidecar_kind(item.path)]
        if not items:
            return
        rows = []
        for item in items:
            current = item.values.get("episode", "").strip()
            rows.append((item.path.name, self.tag_number(item, "season", item.season), int(current) if current.isdecimal() else None))
        dialog = RenumberEpisodesDialog(rows, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        for item, (_, season, _), number in zip(items, rows, dialog.numbers()):
            item.values["episode"] = str(number)
            item.values["episode_id"] = RenumberEpisodesDialog.episode_id(season, number)
            item.locks -= {"episode", "episode_id"}
        self.refresh()
        self.load_current()
        self.statusBar().showMessage(plural(len(items), "Renumbered the episode tag in {v0} file. Apply to write it.",
                                            "Renumbered the episode tags in {v0} files. Apply to write them.").format(v0=len(items)), 8000)

    def target_items(self):
        """The selected files that can be changed: files waiting to be written, or being written, are left out."""
        return [self.items[row] for row in self.selected_rows() if not self.jobs.locked(self.items[row])]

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

    def show_sort(self, choice):
        action = self.sort_actions[choice]
        action.setChecked(True)
        self.sort_button.setText(action.data()[1])
        self.sort_button.setAccessibleName(tr("Sort: {v0}").format(v0=action.text()))

    def choose_sort(self, choice):
        self.show_sort(choice)
        self.sort_queue(choice)

    def open_queue_filter(self):
        """Open the name filter under its button, with its text selected to type over."""
        self.shell.bridge.filterOpenRequested.emit()

    def close_queue_filter(self):
        self.shell.bridge.filterCloseRequested.emit()

    def queue_filter_shown(self, shown):
        self.queue_filter_open = shown

    def update_queue_filter_button(self, text):
        query = text.strip()
        self.queue_filter_button.setChecked(bool(query))
        self.queue_filter_button.setToolTip(tr("Search: {v0}").format(v0=query)
                                           if query else tr("Search"))

    def sort_queue(self, choice):
        self.save_current()
        if choice == "queue":
            positions = {id(item): index for index, item in enumerate(self.queue_order)}
            self.items.sort(key=lambda item: positions.get(id(item), len(positions)))
        elif choice.startswith("original"):
            self.items.sort(key=lambda item: natural_filename_key(item.path.name), reverse=choice.endswith("desc"))
        elif choice.startswith("size"):
            self.items.sort(key=file_size, reverse=choice.endswith("desc"))
        else:
            self.items.sort(key=lambda item: natural_filename_key(item.filename), reverse=choice.endswith("desc"))
        self.refresh_queue_order()

    @staticmethod
    def item_state(item):
        values = tuple(sorted((name, value.strip()) for name, value in item.values.items() if value.strip()))
        return (item.query, item.kind, item.season, item.episode, item.filename.strip(), values,
                frozenset(item.locks), item.lock_artwork, item.artwork, item.artwork_type, item.artwork_choice,
                item.artwork_source, item.tmdb_id, item.selected, item.matched, item.match_signature, tuple(item.labels), item.collection, item.episode_order,
                tuple(sorted((path, tuple(sorted(choice.items()))) for path, choice in item.subtitle_overrides.items())))

    def has_unwritten_changes(self):
        return any(self.item_baselines.get(id(item)) != self.item_state(item) for item in self.items)

    def save_current(self):
        item = self.current
        # A file in the write queue is not changed until it has been written.
        if item is None or self.jobs.locked(item):
            return
        item.query = self.query.text()
        item.kind = self.kind.currentData()
        item.season = self.season.value()
        item.episode = self.episode.value()
        item.filename = self.filename.text().strip()
        for name in self.editors:
            item.values[name] = self.current_value(name)
        # A rating typed for a file is from the country chosen in Settings, unless the match gave its own.
        rating = item.values.get("content_rating", "")
        if rating and rating != item.proposed.get("content_rating", ""):
            item.values["content_rating_country"] = appsettings.language_settings(self.settings)[2]
        elif item.proposed.get("content_rating_country"):
            item.values["content_rating_country"] = item.proposed["content_rating_country"]
        # Plugin fields are kept or not in the Metadata tab itself, without a lock here.
        item.locks = {name for name, lock in self.locks.items() if lock.isChecked()} | {
            name for name in item.locks if name.startswith(custom_fields.PREFIX)}
        item.lock_artwork = self.artwork_lock.isChecked()
        if item.matched and item.match_signature != (item.kind, item.query, item.season, item.episode):
            item.matched = False
            item.status = "Search again after changing the match"

    def current_value(self, name):
        editor = self.editors[name]
        return editor.toPlainText().strip() if isinstance(editor, TextArea) else editor.text().strip()

    def load_current(self):
        item = self.current
        self.update_lock_state()
        if item is None:
            return
        self.update_inspector_header()
        self.query.setText(item.query)
        self.kind.setCurrentIndex(self.kind.findData(item.kind))
        self.update_episode_fields()
        self.season.setValue(item.season)
        self.episode.setValue(item.episode)
        self.filename.setText(item.filename)
        for name, editor in self.editors.items():
            value = item.values.get(name, "")
            if isinstance(editor, TextArea):
                editor.setPlainText(value)
            else:
                editor.setText(value)
            self.locks[name].setChecked(name in item.locks)
        self.artwork_lock.setChecked(item.lock_artwork)
        self.artwork_lock.setToolTip("Existing embedded artwork: " + ("yes" if item.existing_artwork else "no"))
        self.update_match_summary()
        self.refresh_subtitles()
        self.update_field_states()
        self.update_artwork_preview()

    def change_current(self, row, column, previous_row, previous_column):
        self.save_current()
        self.current = self.items[row] if 0 <= row < len(self.items) else None
        self.load_current()
        # With nothing selected, Apply acts on the current file, so its count follows it too.
        self.update_summary()

    def remove_selected(self):
        if self.busy:
            return
        rows = self.selected_rows()
        if not rows:
            return
        self.save_current()
        kept = [row for row in rows if self.jobs.locked(self.items[row])]
        rows = [row for row in rows if row not in kept]
        if kept:
            self.statusBar().showMessage(plural(len(kept), "{v0} file is waiting to be written and stays in the list.",
                                                "{v0} files are waiting to be written and stay in the list.").format(v0=len(kept)), 8000)
        if not rows:
            return
        removing = [self.items[row] for row in rows]
        if any(self.item_baselines.get(id(item)) != self.item_state(item) for item in removing):
            if QMessageBox.question(None, tr("Remove files"), tr("Remove the selected files and discard their unwritten changes? The files on disk are not changed."), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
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
            None, tr("Clear queue"), tr("Clear the list and discard unapplied changes? Your files are not touched."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.current = None
        kept = [item for item in self.items if self.jobs.locked(item)]
        for item in self.items:
            if item not in kept:
                self.item_baselines.pop(id(item), None)
        self.items = kept
        self.queue_order = [item for item in self.queue_order if item in kept]
        if kept:
            self.statusBar().showMessage(plural(len(kept), "{v0} file is waiting to be written and stays in the list.",
                                                "{v0} files are waiting to be written and stay in the list.").format(v0=len(kept)), 8000)
        self.refresh()
        self.load_current()
        self.refresh_subtitles()

    def set_busy(self, busy, message=""):
        self.busy = busy
        self.shell.bridge.sync()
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
        self.update_taskbar_progress()
        self.cancel_button.setVisible(progress)
        self.cancel_button.setEnabled(True)
        self.cancel_button.setText(tr("Cancel"))
        self.worker.start(self.pool)

    @Slot(int, int)
    def update_progress(self, done, total):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.progress.setToolTip(tr("{v0} of {v1}").format(v0=done, v1=total))
        self.update_taskbar_progress()

    def cancel_task(self):
        if self.worker is not None:
            self.worker.cancel()
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText(tr("Cancelling…"))
            self.sync_footer()

    def end_task(self):
        self.worker = None
        self.worker_success = None
        self.progress.setVisible(False)
        self.cancel_button.setVisible(False)
        self.set_busy(False)
        self.update_taskbar_progress()

    @Slot(object)
    def worker_finished(self, result):
        success = self.worker_success
        self.last_cancelled = self.worker.control.cancelled
        self.end_task()
        success(result)

    @Slot(str)
    def worker_failed(self, error):
        self.end_task()
        QMessageBox.warning(None, tr("MediaFlo"), tr(error))

    def run_job(self, description, items, run, finished):
        """Add a write to the queue. `run(control)` writes the files in the background; `finished(result, cancelled)`
        runs in the window afterwards. The files stay locked until then, while the rest of the window can be used."""
        self.save_current()
        waiting = self.jobs.active
        self.jobs.add(description, items, run, finished)
        self.refresh()
        self.update_lock_state()
        if waiting:
            self.toast(tr("Added “{v0}” to the write queue.").format(v0=description))

    def finish_job(self, items):
        """After a write: keep any edits in progress, show what changed, and reload the file being reviewed only if the
        write changed it, so typing in another file is not interrupted. The tabs of a file that was written still show
        it as it was before, so they are not saved over it."""
        if not any(item is self.current for item in items):
            self.save_current()
        self.refresh()
        if self.current is None or any(item is self.current for item in items) or self.current not in self.items:
            if self.current is not None and self.current not in self.items:
                self.current = None
            self.load_current()
        else:
            self.update_lock_state()

    def update_lock_state(self):
        """The review tabs can be edited unless a task is running or the file is waiting to be written. A file in the
        write queue can still be looked through tab by tab, with its controls greyed out."""
        item = self.current
        writing = self.jobs.state(item) if item is not None else ""
        self.details.setEnabled(item is not None and not self.busy and not writing)
        self.lock_banner.setVisible(bool(writing))
        if writing:
            headline = {"running": tr("Being written"), "written": tr("Written")}.get(writing, tr("Waiting to be written"))
            set_banner(self.lock_banner, "ready" if writing == "written" else "rename", headline,
                       tr("Its tabs show what is being written. You can edit it again once its job finishes."))
        self.sync_review()

    @Slot()
    def jobs_changed(self):
        # A job's own finish rebuilds the list; moving through the queue only changes the Status column.
        self.update_jobs_status()
        self.refresh_statuses()
        self.update_lock_state()
        if not self.jobs.active and self.close_when_written:
            QTimer.singleShot(0, self.close)

    @Slot()
    def update_jobs_status(self):
        job = self.jobs.current
        self.jobs_button.setVisible(self.jobs.active)
        self.jobs_progress.setVisible(job is not None)
        if not self.jobs.active:
            self.jobs_flyout.hide()
            self.update_taskbar_progress()
            return
        waiting = len(self.jobs.jobs) - (1 if job else 0)
        text = job.description if job else tr("Waiting")
        done, total = job.progress if job else (0, 0)
        detail = job.detail if job else {}
        if total:
            # A file being copied to another drive moves the bar along as it goes, not only when it is done.
            moving = detail.get("percent", 0) if detail.get("size") and detail.get("index") == done else 0
            self.jobs_progress.setRange(0, total * 100)
            self.jobs_progress.setValue(done * 100 + moving)
        else:
            self.jobs_progress.setRange(0, 0)
        self.update_taskbar_progress()
        if detail.get("uploading"):
            text += " · " + detail["uploading"]
        elif detail.get("size") and detail.get("speed"):
            text += " · " + tr("{v0}/s").format(v0=size_words(detail["speed"]))
        if waiting:
            text += " · " + tr("{v0} more queued").format(v0=waiting)
        self.jobs_button.setText(text + " ▾")
        if self.jobs_flyout.isVisible():
            self.jobs_flyout.show_queue(self.jobs)

    def update_taskbar_progress(self, *, force=False):
        self.sync_footer()
        # Prefer work initiated in this window to unattended automation, then plugins' work.
        if self.worker is not None or self.jobs.active:
            bar = self.progress if self.worker is not None else self.jobs_progress
            progress = TASKBAR_BUSY if bar.maximum() == 0 else max(0.0, min(1.0, bar.value() / bar.maximum()))
        elif (look := self.automation_log.current) is not None:
            done, total = look.progress()
            progress = done / total if total else TASKBAR_BUSY
        else:
            progress = self.plugin_fraction()
        self.taskbar_progress.update(progress, force=force)

    def plugin_fraction(self):
        """How far along plugins' work is, for the taskbar: the least finished, BUSY when one cannot say, or None."""
        fractions = [fraction for dialog in self.plugin_dialogs.values() if (fraction := dialog.activity_fraction()) is not None]
        background, progress = plugin_upload.background_activity(), plugin_upload.background_progress()
        opened = {dialog.plugin.identifier for dialog in self.plugin_dialogs.values()}
        fractions += [progress.get(identifier, TASKBAR_BUSY) for identifier in background if identifier not in opened]
        if not fractions:
            return None
        known = [fraction for fraction in fractions if fraction != TASKBAR_BUSY]
        return min(known) if known else TASKBAR_BUSY

    def resend_taskbar_progress(self):
        """Explorer made a taskbar button again: show the progress on every window's button again."""
        self.update_taskbar_progress(force=True)
        for dialog in self.plugin_dialogs.values():
            dialog.update_taskbar(force=True)

    def fill_jobs_menu(self):
        self.jobs_menu.clear()
        for job in self.jobs.jobs:
            if job.running:
                stopping = job.worker.control.cancelled
                action = self.jobs_menu.addAction(tr("Stopping: {v0}").format(v0=job.description) if stopping
                                                  else tr("Stop after the current file: {v0}").format(v0=job.description))
                action.setEnabled(not stopping)
            else:
                action = self.jobs_menu.addAction(tr("Remove from the queue: {v0}").format(v0=job.description))
            action.triggered.connect(lambda _checked=False, job=job: self.jobs.cancel(job))

    @Slot(object, str)
    def job_failed(self, job, error):
        self.finish_job(job.items)
        self.show_results(job.description, tr("The write could not finish: {v0}").format(v0=tr(error)), [])

    def show_results(self, title, summary, rows):
        """Show the results of a write in their own window, so they do not stop work on other files."""
        dialog = ResultsDialog(title, summary, rows, self)
        dialog.setModal(False)
        dialog.finished.connect(lambda _result, dialog=dialog: self.result_windows.remove(dialog) if dialog in self.result_windows else None)
        self.result_windows.append(dialog)
        dialog.show()
        return dialog

    @staticmethod
    def state_root():
        return appsettings.state_root()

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
            QMessageBox.information(None, tr("Files restored"), plural(
                len(restored), "MediaFlo closed while writing tags to this file, so it was put back the way it was:",
                "MediaFlo closed while writing tags to these files, so they were put back the way they were:") + "\n\n" + "\n".join(restored))
        return restored

    def restores_queue(self):
        return self.keeps_queue and self.settings.value("session/restore_queue", True, type=bool)

    def restore_saved_queue(self):
        self.queue_restore_pending = False
        if self.busy:
            return
        if not self.restores_queue():
            self.scan_startup_folder()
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
            self.toast(message, "info")
        self.scan_startup_folder()

    def scan_startup_folder(self):
        """Add the videos in the folder chosen in Settings to scan on start; files already in the list are skipped."""
        folder = self.settings.value("session/scan_folder", "", type=str)
        if not folder:
            return
        if not Path(folder).is_dir():
            self.toast(tr("{v0} could not be found, so it was not scanned.").format(v0=folder), "warning")
            return
        self.add_paths([folder], startup=True)

    # The window functions callers use, as QMainWindow had them, acting on the QML window.

    def show(self):
        self.quick_window.show()

    def hide(self):
        self.quick_window.hide()

    def isVisible(self):
        return self.quick_window is not None and self.quick_window.isVisible()

    def isHidden(self):
        return not self.isVisible()

    def showNormal(self):
        self.quick_window.showNormal()

    def raise_(self):
        self.quick_window.raise_()

    def activateWindow(self):
        self.quick_window.requestActivate()

    def isActiveWindow(self):
        return self.quick_window is not None and self.quick_window.isActive()

    def windowHandle(self):
        return self.quick_window

    def winId(self):
        return self.quick_window.winId()

    def geometry(self):
        return self.quick_window.geometry() if self.quick_window is not None else QRect(QPoint(), self._size)

    def width(self):
        return self.quick_window.width() if self.quick_window is not None else self._size.width()

    def height(self):
        return self.quick_window.height() if self.quick_window is not None else self._size.height()

    def size(self):
        return QSize(self.width(), self.height())

    def resize(self, *size):
        self._size = QSize(*size)
        if self.quick_window is not None:
            self.quick_window.resize(self._size)
            self.fit_layout_to_width()

    def screen(self):
        screen = self.quick_window.screen() if self.quick_window is not None else None
        return screen or QGuiApplication.primaryScreen()

    def palette(self):
        return QGuiApplication.palette()

    def windowIcon(self):
        return self._icon

    def setWindowIcon(self, window_icon):
        self._icon = QIcon(window_icon)
        if self.quick_window is not None:
            self.quick_window.setIcon(self._icon)

    def windowTitle(self):
        return self._title

    def setWindowTitle(self, title):
        self._title = title
        if self.quick_window is not None:
            self.quick_window.setTitle(title)

    def close(self):
        """Close the window as its close button does: True when it closed, False when it was kept open (to ask about
        unwritten changes, to wait for work, or to hide to the tray)."""
        if self.quick_window is None:
            return True
        if not self.quick_window.isVisible():
            # A window that was never shown, or is in the tray, still goes through what closing does.
            if not self.close_requested():
                return False
            self.quick_window.hide()
            return True
        closed = self.quick_window.close()
        if not closed and self.tray is not None and not self.quitting:
            self.quick_window.hide()
        return closed

    def restore_window_rect(self):
        rect = self.settings.value("window/rect")
        if isinstance(rect, QRect) and rect.width() > 200 and rect.height() > 200:
            self.resize(rect.size())
            if any(screen.availableGeometry().intersects(rect) for screen in QGuiApplication.screens()):
                self.quick_window.setPosition(rect.topLeft())
        if self.settings.value("window/maximized", False, type=bool):
            self.quick_window.setWindowStates(Qt.WindowState.WindowMaximized)

    def save_window_rect(self):
        window = self.quick_window
        maximized = bool(window.windowStates() & Qt.WindowState.WindowMaximized)
        self.settings.setValue("window/maximized", maximized)
        if not maximized:
            self.settings.setValue("window/rect", window.geometry())

    def visibility_changed(self, visible):
        if visible and not self.shown_once:
            self.shown_once = True
            self.fit_pill_columns()
            self.fit_layout_to_width()
        if visible and not self.main_startup_done:
            self.after_first_frame(self.complete_main_startup)
        if visible:
            self.update_taskbar_progress(force=True)

    def font_changed(self, _font):
        # A new font changes how wide the pills are, so the columns are fitted again once it has applied.
        QTimer.singleShot(0, self, self.fit_pill_columns)

    def palette_changed(self):
        """The theme changed: the review tab colours are picked from it, so they are picked again."""
        if hasattr(self, "details"):
            self.mark_inspector_tab()
            self.update_inspector_header()

    def close_requested(self):
        """Whether the window may close now; Main.qml asks when it is closed."""
        event = QCloseEvent()
        self.closeEvent(event)
        return event.isAccepted()

    def closeEvent(self, event):
        if self.tray is not None and not self.quitting:
            # Automation keeps working with the window hidden; Quit in the tray's menu ends MediaFlo.
            event.ignore()
            self.save_session()
            QTimer.singleShot(0, self, self.hide)
            self.tray.hidden_to_tray()
            return
        plugin_work = [(dialog.windowTitle(), dialog.work_in_progress()) for dialog in self.plugin_dialogs.values()]
        plugin_work = [(name, work) for name, work in plugin_work if work]
        plugin_work += [(name, [activity]) for name, activity in plugin_upload.background_activity().values()]
        if plugin_work and not self.ending_session and not self.close_when_written:
            lines = "\n".join(f"• {name}: {', '.join(work)}" for name, work in plugin_work)
            if not confirm_stop(tr("Plugins are still working"), tr(
                    "Closing MediaFlo now stops this work before it finishes:\n\n{v0}\n\nWhat is not finished is lost and has "
                    "to be started again.").format(v0=lines)):
                event.ignore()
                return
        if self.automation_worker is not None:
            QMessageBox.information(None, tr("MediaFlo"), tr("Automation is applying files. Close MediaFlo when it has finished."))
            event.ignore()
            return
        if self.busy:
            QMessageBox.information(None, tr("MediaFlo"), tr("Please wait for the current operation to finish."))
            event.ignore()
            return
        if self.jobs.active:
            event.ignore()
            if self.close_when_written:
                return
            uploader = self.jobs.current.detail.get("uploader") if self.jobs.current is not None else ""
            if uploader:
                confirmed = self.ending_session or confirm_stop(tr("Files are being uploaded"), tr(
                    "{v0} is uploading applied files. Closing MediaFlo stops the upload; files not uploaded yet stay on this "
                    "computer, and you can upload them again later.").format(v0=uploader))
            else:
                confirmed = QMessageBox.question(None, tr("Files are being written"),
                                                 tr("MediaFlo is still writing files. Finish the current file, cancel the rest, and close?"),
                                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                                 QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
            if confirmed:
                self.close_when_written = True
                self.jobs.cancel_all()
                self.statusBar().showMessage(tr("Closing once the current file has been written…"))
            return
        self.save_current()
        if self.restores_queue() and self.queue_restore_pending:
            # Never read this session, so there is nothing newer than what is saved.
            pass
        elif self.restores_queue():
            try:
                self.queue_store.save(self.items)
            except OSError as error:
                QMessageBox.warning(None, tr("MediaFlo"), tr("The file list could not be saved: {v0}").format(v0=error))
        elif self.keeps_queue:
            self.queue_store.clear()
        if not self.restores_queue() and self.has_unwritten_changes():
            answer = QMessageBox.question(
                None, tr("Unwritten changes"), tr("Some changes are not applied yet. Close MediaFlo and discard them?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.save_queue_splitter()
        self.save_queue_header()
        self.save_window_rect()
        self.settings.sync()
        for dialog in list(self.plugin_dialogs.values()):
            if dialog.work_in_progress():
                dialog.abandon_work()
            dialog.close_for_shutdown()
        event.accept()
        self.automation_timer.stop()
        self.automation_owner.release()
        self.stop_remote()

    def save_session(self):
        """Save the file list and layout when the window is hidden to the tray, as closing it would."""
        self.save_current()
        if self.restores_queue() and not self.queue_restore_pending:
            try:
                self.queue_store.save(self.items)
            except OSError:
                pass
        self.save_queue_splitter()
        self.save_queue_header()
        self.save_window_rect()
        self.settings.sync()

    def session_ending(self, _manager):
        """Logging out or shutting down closes MediaFlo for real, rather than hiding it to the tray and holding up
        the logout."""
        self.quitting = True
        self.ending_session = True

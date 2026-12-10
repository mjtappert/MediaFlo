"""What automation is doing: the look through the watched folders running now, file by file, and what the recent looks
did, kept until MediaFlo is closed. The window shows it in a button in the status bar and in the Automation activity
window; a look that found nothing new is only mentioned as the last look, so a quiet day does not fill the list."""

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QDialog, QDialogButtonBox, QPushButton, QTreeWidget, QTreeWidgetItem

from .cards import banner_label, dialog_shell, set_banner
from .core import path_key
from .i18n import plural, tr
from .queue_table import PILL_ROLE, QueueDelegate

# The colour and words for each state automation.run_pass reports, and "stopped" for a file a failed look left.
STATES = {"settling": ("muted", "Still being written"), "queued": ("muted", "Waiting"), "matching": ("rename", "Matching"),
          "applying": ("rename", "Applying"), "applied": ("ready", "Applied"), "left": ("orange", "Left for you"),
          "failed": ("red", "Failed"), "stopped": ("muted", "Not finished")}
UNFINISHED = ("queued", "matching", "applying")
KEEP = 25


class Look:
    """One look through the watched folders. `files` maps each file's key to [path, state, why], in the order the look
    first mentioned them."""

    def __init__(self, manual):
        self.started = datetime.now()
        self.ended = None
        self.manual = manual
        self.files = {}
        self.summary = ""
        self.level = "rename"
        self.problem = ""

    @property
    def running(self):
        return self.ended is None

    def progress(self):
        """(files done, files to do), leaving out the ones still being written."""
        states = [state for _, state, _ in self.files.values() if state != "settling"]
        return sum(state not in UNFINISHED for state in states), len(states)


class ActivityLog(QObject):
    """The looks of this session, newest first. `changed` is emitted whenever one starts, moves on, or ends."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.looks = []
        self.last = None

    @property
    def current(self):
        return self.looks[0] if self.looks and self.looks[0].running else None

    def start(self, manual=False):
        look = Look(manual)
        self.looks.insert(0, look)
        self.changed.emit()
        return look

    def report(self, look, detail):
        """A file has moved on, as TaskControl.describe(path=..., state=..., why=...) from the look's worker says."""
        path = Path(detail["path"])
        look.files[path_key(path)] = [path, detail["state"], detail.get("why", "")]
        self.changed.emit()

    def finish(self, look, result):
        look.ended = datetime.now()
        look.summary, look.problem = result.summary(), result.problem
        look.level = ("red" if result.failed else "orange" if result.left or result.problem else "ready" if result.applied
                      else "muted")
        self.last = look
        earlier = self.looks[1] if len(self.looks) > 1 else None
        if all(state == "settling" for _, state, _ in look.files.values()) and not look.problem:
            self.looks.remove(look)
        elif earlier is not None and look.problem and earlier.problem == look.problem and not earlier.files:
            # The same problem again, such as a share that is still not mounted, replaces the earlier one.
            self.looks.remove(earlier)
        del self.looks[KEEP:]
        self.changed.emit()

    def clear(self):
        """Forget the finished looks; the one running now stays, and so does the last look the status mentions."""
        self.looks = [look for look in self.looks if look.running]
        self.changed.emit()

    def fail(self, look, message):
        look.ended = datetime.now()
        look.summary, look.level = tr("Automation stopped: {v0}").format(v0=message), "red"
        for entry in look.files.values():
            if entry[1] in UNFINISHED:
                entry[1] = "stopped"
        self.last = look
        self.changed.emit()


def clock(moment):
    return moment.strftime("%H:%M")


def status(log, enabled, paused, owner, next_look):
    """What automation is doing, as (level, headline, details, words for the status bar). `next_look` is when the next
    look is due, or None if none is."""
    look = log.current
    last = (tr("Last look at {v0}: {v1}").format(v0=clock(log.last.ended), v1=log.last.summary) if log.last is not None
            else tr("No look yet since MediaFlo opened."))
    if look is not None:
        done, total = look.progress()
        if total:
            details = plural(total, "{v0} of {v1} file done", "{v0} of {v1} files done").format(v0=done, v1=total)
            short = tr("Automation: {v0} of {v1}").format(v0=done, v1=total)
        else:
            details, short = tr("Finding new files…"), tr("Automation: looking…")
        return "rename", tr("Looking through the watched folders"), details, short
    if not enabled:
        return "muted", tr("Automation is off"), tr("Turn it on in Settings → Automation."), tr("Automation off")
    if not owner:
        return "muted", tr("Automation is running in another MediaFlo window."), "", tr("Automation elsewhere")
    if paused:
        return "orange", tr("Automation is paused"), last, tr("Automation paused")
    if next_look is None:
        return "muted", tr("Automation is waiting"), last, tr("Automation on")
    return ("ready", tr("Next look at {v0}").format(v0=clock(next_look)), last,
            tr("Automation: next look {v0}").format(v0=clock(next_look)))


class ActivityDialog(QDialog):
    """The looks of this session and each file in them, updated as they go. Run now and Pause act as the same items in
    the tray's menu do."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle(tr("Automation activity"))
        self.resize(940, 540)
        layout, bar = dialog_shell(self, tr("Automation activity"),
                                   tr("What automation is doing now, file by file, and what its recent looks through the watched folders did. "
                                      "Looks that found nothing new are not listed. Kept until MediaFlo is closed."))
        self.banner = banner_label()
        layout.addWidget(self.banner)
        self.tree = QTreeWidget()
        self.tree.setObjectName("automationActivity")
        self.tree.setItemDelegate(QueueDelegate(self.tree))
        self.tree.setHeaderLabels([tr("File"), tr("Status"), tr("Details")])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, 340)
        self.tree.setColumnWidth(1, 160)
        self.tree.itemExpanded.connect(lambda item: self.collapsed.discard(item.data(0, Qt.ItemDataRole.UserRole)))
        self.tree.itemCollapsed.connect(lambda item: self.collapsed.add(item.data(0, Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.tree, 1)
        # The looks closed by hand, by id(); the newest and the running one open otherwise.
        self.collapsed = set()
        self.run_button = QPushButton(tr("Run now"))
        self.run_button.setToolTip(tr("Look through the watched folders now and apply what can be applied on its own."))
        self.run_button.clicked.connect(lambda: window.run_automation(manual=True))
        self.pause_button = QPushButton()
        self.pause_button.clicked.connect(lambda: window.pause_automation(not window.automation_paused))
        self.clear_button = QPushButton(tr("Clear"))
        self.clear_button.setToolTip(tr("Remove the finished looks from the list. Files and Undo are not changed."))
        self.clear_button.clicked.connect(window.automation_log.clear)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        bar.addWidget(self.run_button)
        bar.addWidget(self.pause_button)
        bar.addWidget(self.clear_button)
        bar.addStretch()
        bar.addWidget(buttons)
        # The window refreshes it as automation moves on.
        self.refresh()

    def refresh(self):
        level, headline, details, _ = self.window.automation_status()
        set_banner(self.banner, level, headline, details)
        enabled = self.window.automation_action.isEnabled()
        self.run_button.setEnabled(enabled and self.window.automation_log.current is None)
        self.pause_button.setEnabled(enabled)
        self.pause_button.setText(tr("Resume automation") if self.window.automation_paused else tr("Pause automation"))
        self.clear_button.setEnabled(any(not look.running for look in self.window.automation_log.looks))
        scroll = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(True)
        self.tree.clear()
        for number, look in enumerate(self.window.automation_log.looks):
            words = tr("Looking now…") if look.running else look.summary
            if look.manual:
                words = tr("{v0} (run by hand)").format(v0=words)
            heading = QTreeWidgetItem([f"{clock(look.started)}  ·  {words}", "", ""])
            heading.setData(0, Qt.ItemDataRole.UserRole, id(look))
            heading.setToolTip(0, words)
            font = heading.font(0)
            font.setBold(True)
            heading.setFont(0, font)
            for path, state, why in look.files.values():
                state_level, state_words = STATES.get(state, ("muted", state))
                row = QTreeWidgetItem([path.name, tr(state_words), why])
                row.setData(1, PILL_ROLE, (state_level, tr(state_words)))
                row.setToolTip(0, str(path))
                row.setToolTip(2, why)
                heading.addChild(row)
            self.tree.addTopLevelItem(heading)
            heading.setFirstColumnSpanned(True)
            heading.setExpanded((number == 0 or look.running) and id(look) not in self.collapsed)
        if not self.window.automation_log.looks:
            empty = QTreeWidgetItem([tr("Nothing yet. Each look that finds new files is listed here.")])
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.tree.addTopLevelItem(empty)
            empty.setFirstColumnSpanned(True)
        self.tree.blockSignals(False)
        self.tree.verticalScrollBar().setValue(scroll)

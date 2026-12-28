"""What automation is doing: the look through the watched folders running now, file by file, and what the recent looks
did, kept until MediaFlo is closed. The window shows it in a button in the status bar and in the Automation activity
window; a look that found nothing new is only mentioned as the last look, so a quiet day does not fill the list."""

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot
from PySide6.QtWidgets import QDialog, QMessageBox, QVBoxLayout

from .core import path_key
from .i18n import plural, tr
from .quick import QuickPanel, RowModel, dialog_parent, keep_open
from .ui_helpers import settings_link_html

# The colour and words for each state automation.run_pass reports, and "stopped" for a file a failed look left.
STATES = {"settling": ("muted", "Still being written"), "listed": ("muted", "In your list"), "set_aside": ("orange", "Set aside"),
          "queued": ("muted", "Waiting"), "matching": ("rename", "Matching"), "applying": ("rename", "Applying"),
          "applied": ("ready", "Applied"), "left": ("orange", "Left for you"), "failed": ("red", "Failed"),
          "would_apply": ("ready", "Would apply"), "would_leave": ("orange", "Would leave for you to check"),
          "would_skip": ("muted", "Would skip"), "stopped": ("muted", "Not finished")}
UNFINISHED = ("queued", "matching", "applying")
# Files a look leaves as they are this time without trying them.
PASSED_OVER = ("settling", "listed", "set_aside")
# What a look that only reports says about each file; nothing is remembered, so the next one says it again.
WOULD = ("would_apply", "would_leave", "would_skip")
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
        """(files done, files to do), leaving out the ones passed over this time."""
        states = [state for _, state, _ in self.files.values() if state not in PASSED_OVER + ("would_skip",)]
        return sum(state not in UNFINISHED for state in states), len(states)

    def passed_over(self):
        """What a look that only passed over files did, to tell it is the same as the one before; None if it did more."""
        if any(state not in PASSED_OVER + WOULD for _, state, _ in self.files.values()):
            return None
        return self.problem, sorted((key, state, why) for key, (_, state, why) in self.files.items())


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
        would = result.counts() if result.dry_run else {"apply": 0, "leave": 0}
        look.level = ("red" if result.failed else "orange" if result.left or result.problem or would["leave"]
                      else "ready" if result.applied or would["apply"] else "muted")
        self.last = look
        earlier = self.looks[1] if len(self.looks) > 1 else None
        if not look.files and not look.problem:
            self.looks.remove(look)
        elif earlier is not None and look.passed_over() is not None and look.passed_over() == earlier.passed_over():
            # The same again, such as a file still in the list or a share that is still not mounted, replaces the
            # earlier one, so the list shows what changed rather than every quarter of an hour.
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
    """Hosts the QML activity view and keeps actions on the existing automation controller."""

    changed = Signal()

    def __init__(self, window):
        super().__init__(dialog_parent(window))
        keep_open(self, window)
        self.window = window
        self.setWindowTitle(tr("Automation activity"))
        self.resize(940, 540)
        self.setMinimumSize(510, 390)
        self.expanded = {}
        self.override_paths = {}
        self._state = {}
        self.labels = {key: tr(text) for key, text in {
            "title": "Automation activity",
            "intro": "What automation is doing now, file by file, and what its recent looks through the watched folders did. "
                     "Looks that found nothing new are not listed. Kept until MediaFlo is closed.",
            "empty": "Nothing yet. Each look that finds new files is listed here.",
            "run": "Run now", "retry": "Look again", "clear": "Clear", "close": "Close", "override": "Try now",
            "runTip": "Look through the watched folders now and apply what can be applied on its own.",
            "retryTip": "Look now, trying the files earlier looks set aside as if they were new. Files in your list are still left to you.",
            "clearTip": "Remove the finished looks from the list. Files and Undo are not changed.",
            "overrideTip": "Skip the waiting period for this file once.",
        }.items()}
        self.model = RowModel(("heading", "key", "label", "expanded", "level", "status", "details", "path", "canOverride"), self)
        self.refresh()
        self.view = QuickPanel("AutomationActivity", "automation", {
            "activity": self, "activityRows": self.model, "words": self.labels,
        }, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    def refresh(self):
        level, headline, details, _ = self.window.automation_status()
        log = self.window.automation_log
        enabled = self.window.automation_action.isEnabled()
        idle = log.current is None and self.window.automation_worker is None
        state = {"level": level, "headline": headline, "details": details, "detailsLink": settings_link_html(details),
                 "canRun": enabled and idle,
                 "canPause": enabled, "pause": tr("Resume automation") if self.window.automation_paused else tr("Pause automation"),
                 "canClear": any(not look.running for look in log.looks)}
        self.expanded = {look: self.expanded[look] for look in log.looks if look in self.expanded}
        seen = set()
        self.override_paths.clear()
        rows = []
        for number, look in enumerate(log.looks):
            expanded = self.expanded.get(look, number == 0 or look.running)
            words = tr("Looking now…") if look.running else look.summary
            if look.manual:
                words = tr("{v0} (run by hand)").format(v0=words)
            rows.append(dict(heading=True, key=str(id(look)), label=f"{clock(look.started)}  ·  {words}",
                             expanded=expanded, level=look.level, status="", details="", path="", canOverride=False))
            for key, (path, file_state, why) in look.files.items():
                can_override = file_state == "settling" and key not in seen
                seen.add(key)
                if not expanded:
                    continue
                if can_override:
                    self.override_paths[str(path)] = path
                state_level, state_words = STATES.get(file_state, ("muted", file_state))
                rows.append(dict(heading=False, key="", label=path.name, expanded=False, level=state_level,
                                 status=tr(state_words), details=why, path=str(path), canOverride=can_override))
        if rows != self.model.rows:
            self.model.set_rows(rows)
        if state != self._state:
            self._state = state
            self.changed.emit()

    @Slot(str)
    def toggleLook(self, key):
        for number, look in enumerate(self.window.automation_log.looks):
            if str(id(look)) == key:
                self.expanded[look] = not self.expanded.get(look, number == 0 or look.running)
                self.refresh()
                break

    @Slot()
    def runNow(self):
        self.window.run_automation(manual=True)

    @Slot()
    def lookAgain(self):
        self.window.look_again()

    @Slot()
    def togglePause(self):
        self.window.pause_automation(not self.window.automation_paused)

    @Slot()
    def clearHistory(self):
        self.window.automation_log.clear()

    @Slot(str)
    def openLink(self, link):
        self.window.open_link(link)

    @Slot(str)
    def tryNow(self, name):
        self.refresh()
        path = self.override_paths.get(name)
        if path is None or not self._state["canRun"]:
            self.overrideUnavailable()
            return
        answer = QMessageBox.question(
            self, tr("Skip the waiting period?"),
            tr("Only continue if this file is finished copying or downloading:\n\n{v0}\n\n"
               "Automation will run a normal look, but skip the waiting period for this file once. "
               "It may rename, move, or edit the file.").format(v0=path),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.refresh()
            if self._state["canRun"] and name in self.override_paths:
                self.window.run_automation(manual=True, bypass_settle=path)
            else:
                self.overrideUnavailable()

    def overrideUnavailable(self):
        QMessageBox.information(self, tr("Automation"), tr("This file can no longer be tried now. Check its latest status."))

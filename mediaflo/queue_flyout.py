"""The QML card over the write queue's status-bar progress: the active job, its file and progress, and jobs waiting
their turn."""

from PySide6.QtCore import Property, QObject, QRect, QTimer, Signal, Slot

from .i18n import plural, tr
from .shell import ScenePart

WIDTH = 360
SHOWN_WAITING = 5


def duration_words(seconds):
    """A length of time as people say it: 45 s, 12 min, or 1 h 05 min."""
    seconds = int(max(seconds, 0))
    if seconds < 60:
        return tr("{v0} s").format(v0=seconds)
    if seconds < 3600:
        return tr("{v0} min").format(v0=seconds // 60)
    return tr("{v0} h {v1:02d} min").format(v0=seconds // 3600, v1=seconds % 3600 // 60)


def size_words(count):
    """A number of bytes as people read it: 850 MB or 4.5 GB."""
    for words, scale, digits in (("{v0} GB", 1e9, 1), ("{v0} MB", 1e6, 0), ("{v0} KB", 1e3, 0)):
        if count >= scale:
            return tr(words).format(v0=f"{count / scale:.{digits}f}")
    return tr("{v0} bytes").format(v0=int(count))


def transfer_words(detail):
    """How far a copy to another drive has got, from TaskControl.describe(): 1.2 GB of 4.5 GB · 85 MB/s · 40 s left."""
    words = tr("{v0} of {v1}").format(v0=size_words(detail["copied"]), v1=size_words(detail["size"]))
    speed = detail.get("speed")
    if speed:
        words += " · " + tr("{v0}/s").format(v0=size_words(speed))
        words += " · " + tr("{v0} left").format(v0=duration_words((detail["size"] - detail["copied"]) / speed))
    return words


class QueueFlyoutBridge(QObject):
    changed = Signal()
    shownChanged = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self._state = {}
        self._shown = False
        self._anchor = QRect()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    def set_state(self, **state):
        if state != self._state:
            self._state = state
            self.changed.emit()

    def get_shown(self):
        return self._shown

    shown = Property(bool, get_shown, notify=shownChanged)

    @Property(float, notify=shownChanged)
    def anchorRight(self):
        return float(self._anchor.x() + self._anchor.width())

    @Property(float, notify=shownChanged)
    def anchorTop(self):
        return float(self._anchor.y())

    def set_shown(self, shown, anchor=None):
        anchor = QRect(anchor) if anchor is not None else self._anchor
        if shown != self._shown or anchor != self._anchor:
            self._shown, self._anchor = shown, anchor
            self.shownChanged.emit()

    @Slot()
    def openMenu(self):
        self.window.jobs_flyout.hide()
        self.window.open_jobs_menu()

    @Slot(bool)
    def hover(self, inside):
        """The pointer moved onto or off the card."""
        self.window.jobs_flyout.card_hovered(inside)

    @Slot()
    def closed(self):
        """The card closed itself, such as when Escape was pressed."""
        self.set_shown(False)


class QueueFlyout(ScenePart):
    """Shown above the write queue in the status line while the pointer is over it (reported with `hover`), or over
    the card itself; updated with `show_queue`. Clicking the card opens the job options. Main.qml draws it as a
    popup; `anchor` is the queue chip's place in the window."""

    def __init__(self, shell, window):
        self.bridge = QueueFlyoutBridge(window)
        super().__init__(shell, "queueFlyout", "jobs-flyout", {"jobsFlyout": self.bridge})
        self.bridge.setParent(self)
        self.owner = window
        self.anchor = QRect()
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        # Long enough to move the pointer from the status bar up onto the card.
        self.hide_timer.setInterval(400)
        self.hide_timer.timeout.connect(self.hide)

    def hover(self, inside, anchor):
        """The pointer moved onto (`inside`) or off the queue, whose QRect in the window is `anchor`."""
        if inside:
            self.anchor = QRect(anchor)
            self.hide_timer.stop()
            self.popup()
        else:
            self.hide_timer.start()

    def card_hovered(self, inside):
        if inside:
            self.hide_timer.stop()
        else:
            self.hide_timer.start()

    def popup(self):
        if not self.owner.jobs.active:
            return
        self.show_queue(self.owner.jobs)
        self.bridge.set_shown(True, self.anchor)

    def hide(self):
        self.hide_timer.stop()
        self.bridge.set_shown(False)

    def isVisible(self):
        return self.bridge.get_shown()

    def show_queue(self, queue):
        """Fill the card from the queue; called again whenever the queue reports progress."""
        job = queue.current
        state = {
            "title": tr("Waiting to start"),
            "hasJob": job is not None,
            "fileVisible": False,
            "file": "",
            "fileTooltip": "",
            "fileCount": "",
            "fileState": "",
            "transferVisible": False,
            "transfer": "",
            "fileProgressVisible": False,
            "fileProgress": 0.0,
            "jobPercent": "",
            "jobName": tr("Whole job"),
            "jobBusy": False,
            "jobProgress": 0.0,
            "elapsed": "",
            "left": "",
            "stopping": False,
            "stoppingText": tr("Stopping after the current file."),
            "waitingTitle": tr("Up next").upper(),
            "optionsText": tr("Click for options"),
        }
        if job is not None:
            state["title"] = job.description
            detail = job.detail
            name = detail.get("file", "")
            state["fileVisible"] = bool(name)
            state["file"] = name
            state["fileTooltip"] = name
            state["fileCount"] = detail.get("uploading") or tr("File {v0} of {v1}").format(v0=detail.get("index", 0) + 1,
                                                                                          v1=detail.get("count", 1))
            percent = detail.get("percent")
            state["fileState"] = ("" if percent is None else tr("{v0}% uploaded").format(v0=percent) if detail.get("uploading")
                                  else tr("Checking the copy") if percent == 99 else tr("{v0}% copied").format(v0=percent))
            words = transfer_words(detail) if detail.get("size") else ""
            state["transferVisible"] = bool(name and words)
            state["transfer"] = words
            state["fileProgressVisible"] = bool(name) and percent is not None
            state["fileProgress"] = (percent or 0) / 100
            done, total = job.progress
            if total:
                state["jobPercent"] = f"{int(done * 100 / total)}%"
                state["jobProgress"] = done / total
            else:
                state["jobBusy"] = True
            elapsed, left = queue.remaining(job)
            state["elapsed"] = tr("Running for {v0}").format(v0=duration_words(elapsed))
            state["left"] = (tr("Working out time left…") if left is None else tr("Less than a minute left") if left < 60
                             else tr("About {v0} left").format(v0=duration_words(left)))
            state["stopping"] = job.worker.control.cancelled
        waiting = [queued.description for queued in queue.jobs if not queued.running]
        lines = waiting[:SHOWN_WAITING]
        if len(waiting) > SHOWN_WAITING:
            lines.append(plural(len(waiting) - SHOWN_WAITING, "and {v0} more job", "and {v0} more jobs").format(v0=len(waiting) - SHOWN_WAITING))
        state["waiting"] = "\n".join(lines)
        state["waitingVisible"] = bool(waiting)
        self.bridge.set_state(**state)

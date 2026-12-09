"""The card that opens over the write queue's progress in the status bar: the running job, the file it is on and how
far through it, the whole job's progress, the time taken and left, and the jobs waiting their turn. It follows the
theme through the app style sheet (QFrame#flyout and the flyout* names)."""

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QSizePolicy, QVBoxLayout, QWidget

from .i18n import plural, tr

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


def label(name="", text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        widget.setObjectName(name)
    return widget


def bar():
    widget = QProgressBar()
    widget.setObjectName("flyoutBar")
    widget.setTextVisible(False)
    widget.setFixedHeight(6)
    return widget


def split_row(left, right):
    """Two labels on one line, the second at the right edge."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(12)
    row.addWidget(left, 1)
    right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    row.addWidget(right)
    return row


def rule():
    line = QFrame()
    line.setObjectName("flyoutRule")
    line.setFixedHeight(1)
    return line


class QueueFlyout(QWidget):
    """Shown while the pointer is over any of the widgets given to `watch`, or over the card itself; updated with
    `show_queue`. Clicking the card or a watched widget opens the menu of `menu_button`."""

    def __init__(self, parent, menu_button):
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.anchors = []
        self.menu_button = menu_button
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("flyout")
        card.setFixedWidth(WIDTH)
        outer.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(6)
        self.title = label("flyoutTitle")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.file = label("flyoutFile")
        self.file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.file)
        self.file_count, self.file_state = label("hint"), label("hint")
        layout.addLayout(split_row(self.file_count, self.file_state))
        # A copy to another drive gets a line of its own, as its sizes, speed, and time left do not fit beside the file
        # count of a long queue, and a right-aligned label that is too narrow loses the start of its text.
        self.transfer = label("hint")
        layout.addWidget(self.transfer)
        self.file_bar = bar()
        layout.addWidget(self.file_bar)
        layout.addSpacing(4)
        self.job_name, self.job_percent = label("hint", tr("Whole job")), label("hint")
        layout.addLayout(split_row(self.job_name, self.job_percent))
        self.job_bar = bar()
        layout.addWidget(self.job_bar)
        layout.addSpacing(2)
        self.elapsed, self.left = label("hint"), label("hint")
        layout.addLayout(split_row(self.elapsed, self.left))
        self.stopping = label("flyoutWarning", tr("Stopping after the current file."))
        layout.addWidget(self.stopping)
        self.waiting_rule = rule()
        layout.addSpacing(4)
        layout.addWidget(self.waiting_rule)
        layout.addSpacing(2)
        self.waiting_title = label("flyoutHeading", tr("Up next").upper())
        layout.addWidget(self.waiting_title)
        self.waiting = label()
        self.waiting.setWordWrap(True)
        layout.addWidget(self.waiting)
        layout.addSpacing(4)
        layout.addWidget(rule())
        layout.addWidget(label("hint", tr("Click for options")))
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        # Long enough to move the pointer from the status bar up onto the card.
        self.hide_timer.setInterval(400)
        self.hide_timer.timeout.connect(self.hide)

    def watch(self, *widgets):
        for widget in widgets:
            widget.installEventFilter(self)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            self.anchors.append(widget)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Enter and watched.isVisible():
            self.hide_timer.stop()
            self.popup()
        elif event.type() == QEvent.Type.Leave:
            self.hide_timer.start()
        elif event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.hide()
            if watched is not self.menu_button:
                self.open_menu()
                return True
        return False

    def enterEvent(self, event):
        self.hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hide_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.hide()
            self.open_menu()
        super().mousePressEvent(event)

    def open_menu(self):
        if self.menu_button.isVisible():
            self.menu_button.showMenu()

    def popup(self):
        if not self.parent().jobs.active:
            return
        self.show_queue(self.parent().jobs)
        self.adjustSize()
        self.place()
        self.show()

    def place(self):
        """Open above the status bar, with its right edge at the queue button's, and keep it on the screen."""
        anchor = next((widget for widget in reversed(self.anchors) if widget.isVisible()), None)
        if anchor is None:
            return
        corner = anchor.mapToGlobal(QPoint(anchor.width(), 0))
        position = QPoint(corner.x() - self.width(), corner.y() - self.height() - 8)
        screen = (anchor.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        position.setX(max(screen.left() + 8, min(position.x(), screen.right() - self.width() - 8)))
        position.setY(max(screen.top() + 8, position.y()))
        self.move(position)

    def show_queue(self, queue):
        """Fill the card from the queue; called again whenever the queue reports progress."""
        job = queue.current
        if job is None:
            self.title.setText(tr("Waiting to start"))
            for widget in (self.file, self.file_count, self.file_state, self.transfer, self.file_bar, self.job_name, self.job_percent,
                           self.job_bar, self.elapsed, self.left, self.stopping):
                widget.hide()
        else:
            self.title.setText(job.description)
            detail = job.detail
            name = detail.get("file", "")
            self.file.setText(self.file.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, WIDTH - 32))
            self.file.setToolTip(name)
            self.file_count.setText(tr("File {v0} of {v1}").format(v0=detail.get("index", 0) + 1, v1=detail.get("count", 1)))
            percent = detail.get("percent")
            self.file_state.setText("" if percent is None else tr("Checking the copy") if percent == 99
                                    else tr("{v0}% copied").format(v0=percent))
            words = transfer_words(detail) if detail.get("size") else ""
            self.transfer.setText(self.transfer.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, WIDTH - 32))
            self.transfer.setToolTip(words)
            self.transfer.setVisible(bool(name and words))
            self.file_bar.setValue(percent or 0)
            for widget in (self.file, self.file_count, self.file_state):
                widget.setVisible(bool(name))
            self.file_bar.setVisible(bool(name) and percent is not None)
            done, total = job.progress
            if total:
                self.job_bar.setRange(0, total)
                self.job_bar.setValue(done)
                self.job_percent.setText(f"{int(done * 100 / total)}%")
            else:
                # Busy, with no way to tell how far.
                self.job_bar.setRange(0, 0)
                self.job_percent.setText("")
            for widget in (self.job_name, self.job_percent, self.job_bar, self.elapsed, self.left):
                widget.show()
            elapsed, left = queue.remaining(job)
            self.elapsed.setText(tr("Running for {v0}").format(v0=duration_words(elapsed)))
            self.left.setText(tr("Working out time left…") if left is None else tr("Less than a minute left") if left < 60
                              else tr("About {v0} left").format(v0=duration_words(left)))
            self.stopping.setVisible(job.worker.control.cancelled)
        waiting = [queued.description for queued in queue.jobs if not queued.running]
        lines = waiting[:SHOWN_WAITING]
        if len(waiting) > SHOWN_WAITING:
            lines.append(plural(len(waiting) - SHOWN_WAITING, "and {v0} more job", "and {v0} more jobs").format(v0=len(waiting) - SHOWN_WAITING))
        self.waiting.setText("\n".join(lines))
        for widget in (self.waiting_rule, self.waiting_title, self.waiting):
            widget.setVisible(bool(waiting))
        if self.isVisible():
            self.adjustSize()
            self.place()

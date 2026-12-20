"""Building blocks shared by Settings and the review tabs: pages with a title, and cards that group related controls
with their labels in one aligned column and each hint under the control it explains."""

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget


LABEL_WIDTH = 160


def banner_label():
    """A status banner like the Subtitles tab's: a tinted box with a bold headline and a line of detail."""
    label = QLabel()
    label.setObjectName("banner")
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.RichText)
    return label


def set_banner(label, level, headline, details=""):
    from .subtitle_cards import tint
    label.setProperty("bannerLevel", level)
    label.setProperty("bannerHeadline", headline)
    label.setProperty("bannerDetails", details)
    label.setText(f"<b>{html.escape(headline)}</b>" + (f"<br>{html.escape(details).replace(chr(10), '<br>')}" if details else ""))
    label.setStyleSheet(f"QLabel {{ background: {tint(level, 0.16)}; border-left: 4px solid {tint(level, 1)};"
                        f" border-radius: 6px; padding: 9px 12px; }}")


def hint(text):
    label = QLabel(text)
    label.setObjectName("hint")
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    return label


def row_of(*widgets, stretch=True):
    """Widgets side by side, left-aligned, as one control."""
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    for widget in widgets:
        layout.addWidget(widget)
    if stretch:
        layout.addStretch()
    return holder


class SwitchLabel(QLabel):
    """A switch's text, wrapped to the card's width; clicking it flips the switch like clicking the switch's own text."""

    def __init__(self, box):
        super().__init__(box.text())
        self.box = box
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.setToolTip(box.toolTip())
        self.setEnabled(box.isEnabled())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.box.isEnabled():
            self.box.click()
        super().mouseReleaseEvent(event)


def wrapping_switch(box):
    """A switch whose text wraps instead of widening the window. Check box text never wraps, so it moves to a label
    beside the switch; the switch keeps it as its accessible name."""
    text = box.text()
    box.setAccessibleName(box.accessibleName() or text)
    box.setText("")
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
    label = SwitchLabel(box)
    label.setText(text)
    layout.addWidget(label, 1)
    box.label = label
    return holder


class Card(QFrame):
    """A titled group of settings. Rows put a label on the left and a control on the right; a note goes under the
    control it belongs to."""

    def __init__(self, title="", description="", label_width=LABEL_WIDTH, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(18, 14, 18, 16)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnMinimumWidth(0, label_width if label_width else 0)
        self.grid.setColumnStretch(1, 1)
        self.next_row = 0
        if title:
            heading = QLabel(title)
            heading.setObjectName("cardTitle")
            self.grid.addWidget(heading, self.next_row, 0, 1, 2)
            self.next_row += 1
        if description:
            self.grid.addWidget(hint(description), self.next_row, 0, 1, 2)
            self.next_row += 1
        self.label_width = label_width

    def add_row(self, label, widget, note=""):
        """A labelled control. With an empty label the control lines up with the others; `label` can also be a widget,
        such as a logo. Returns the note label."""
        if isinstance(widget, QCheckBox) and widget.text():
            widget = wrapping_switch(widget)
        for box in [widget, *widget.findChildren(QComboBox)]:
            if isinstance(box, QComboBox):
                # A dropdown is otherwise as wide as its longest choice; the open list still shows every choice in full.
                box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                box.setMinimumContentsLength(12)
                box.view().setMinimumWidth(box.view().sizeHintForColumn(0) + 24)
        if isinstance(label, QWidget):
            self.grid.addWidget(label, self.next_row, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        elif label:
            name = QLabel(label)
            name.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            name.setWordWrap(True)
            name.setBuddy(widget)
            self.grid.addWidget(name, self.next_row, 0)
        self.grid.addWidget(widget, self.next_row, 1 if self.label_width else 0, 1, 1 if self.label_width else 2)
        self.next_row += 1
        return self.add_note(note) if note else None

    def add_note(self, text):
        note = hint(text)
        self.grid.addWidget(note, self.next_row, 1 if self.label_width else 0, 1, 1 if self.label_width else 2)
        self.next_row += 1
        return note

    def add_wide(self, widget):
        """A control that spans the whole card, such as a list or a preview."""
        if isinstance(widget, QCheckBox) and widget.text():
            widget = wrapping_switch(widget)
        self.grid.addWidget(widget, self.next_row, 0, 1, 2)
        self.next_row += 1


def dialog_shell(dialog, title, summary=""):
    """Lay out a window like Settings: a title and summary at the top, the content, and a bar along the bottom for
    its buttons. Returns (content layout, bar layout); `dialog.shell_summary` is the summary label."""
    outer = QVBoxLayout(dialog)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(22, 18, 22, 14)
    layout.setSpacing(12)
    heading = QLabel(title)
    heading.setObjectName("pageTitle")
    heading.setWordWrap(True)
    layout.addWidget(heading)
    dialog.shell_summary = hint(summary)
    # Placed before it is hidden or shown, so it never opens as a window of its own for a moment.
    layout.addWidget(dialog.shell_summary)
    dialog.shell_summary.setVisible(bool(summary))
    outer.addWidget(body, 1)
    bar = QFrame()
    bar.setObjectName("dialogBar")
    bar_layout = QHBoxLayout(bar)
    bar_layout.setContentsMargins(22, 10, 22, 12)
    bar_layout.setSpacing(8)
    outer.addWidget(bar)
    return layout, bar_layout


def page(title, summary, *cards):
    """A scrolling page with a title, a one-line summary, and its cards. Returns (scroll area, layout)."""
    body = QWidget()
    body.setObjectName("page")
    layout = QVBoxLayout(body)
    layout.setContentsMargins(26, 20, 26, 22)
    layout.setSpacing(14)
    if title:
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
    if summary:
        layout.addWidget(hint(summary))
    for card in cards:
        layout.addWidget(card)
    layout.addStretch()
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(body)
    return scroll, layout

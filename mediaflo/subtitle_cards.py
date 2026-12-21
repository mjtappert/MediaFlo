"""The Subtitles tab's list: one card per subtitle linked to a video, saying what will happen to it, why, and what
needs fixing, with its language and CC/SDH editable in place."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .core import CONCERN_ORDER, LANGUAGES, subtitle_link_concern
from .i18n import plural, tr


# One colour per state, readable as a tint on light and dark themes alike.
LEVEL_COLORS = {"red": (214, 69, 65), "orange": (226, 125, 30), "yellow": (214, 170, 20), "rename": (66, 133, 244),
                "ready": (46, 160, 67), "muted": (138, 143, 152)}


def tint(level, alpha):
    red, green, blue = LEVEL_COLORS[level]
    return f"rgba({red}, {green}, {blue}, {alpha})"


def content_level(entry):
    return max((level for level, _ in entry.issues), key=CONCERN_ORDER.get, default="")


def content_message(entry):
    return max(entry.issues, key=lambda issue: CONCERN_ORDER[issue[0]], default=("", ""))[1]


def card_state(entry):
    """(level, badge, outcome) for one subtitle: how it looks, its one-word state, and what Apply will do to it."""
    content = content_level(entry)
    if entry.blocking:
        return "red", tr("Needs attention"), tr("Not renamed until this is fixed")
    if entry.destination is None:
        return "muted", tr("Not renamed"), entry.message
    outcome = tr("Name is already right") if entry.destination == entry.path else "→ " + entry.destination.name
    level = max(subtitle_link_concern(entry), content, key=CONCERN_ORDER.get)
    if level == "red":
        return "red", tr("File problem"), outcome
    if level == "orange":
        return "orange", tr("Check"), outcome
    if level == "yellow":
        return "yellow", tr("Note"), outcome
    if entry.destination == entry.path:
        return "ready", tr("Ready"), outcome
    return "rename", tr("Will rename"), outcome


def summary_state(entries):
    """(level, headline, counts) for the banner above the cards."""
    total = len(entries)
    blocked = sum(entry.blocking for entry in entries)
    renamed = sum(entry.destination is not None and entry.destination != entry.path and not entry.blocking for entry in entries)
    ready = sum(entry.destination == entry.path and not entry.blocking for entry in entries)
    skipped = total - blocked - renamed - ready
    states = [card_state(entry)[0] for entry in entries]
    checks = sum(state in ("red", "orange", "yellow") for state in states) - blocked
    counts =" · ".join(text.format(v0=count) for count, text in (
        (renamed, tr("{v0} will be renamed")), (ready, tr("{v0} already named")),
        (skipped, tr("{v0} not renamed")), (blocked, tr("{v0} need attention"))) if count)
    if blocked:
        headline = plural(blocked, "{v0} subtitle needs attention. This video is not applied until it is fixed.",
                          "{v0} subtitles need attention. This video is not applied until they are fixed.").format(v0=blocked)
        return "red", headline, counts
    if checks:
        level = max((state for state in states if state in ("red", "orange", "yellow")), key=CONCERN_ORDER.get)
        issue = max((issue for entry in entries if card_state(entry)[0] in ("red", "orange", "yellow")
                     for issue in entry.issues), key=lambda value: CONCERN_ORDER[value[0]], default=("", ""))[1]
        headline = issue or plural(checks, "Ready to apply, but {v0} subtitle should be checked.",
                                   "Ready to apply, but {v0} subtitles should be checked.").format(v0=checks)
        return level, headline, counts
    if not renamed and not ready:
        return "muted", plural(total, "The linked subtitle will not be renamed.", "None of the {v0} linked subtitles will be renamed.").format(v0=total), counts
    return "ready", plural(total, "The linked subtitle is ready.", "All {v0} linked subtitles are ready.").format(v0=total), counts


def own_summary_state(entry):
    """(level, headline, details) for the banner above the card of a subtitle listed on its own."""
    if entry.blocking:
        return "red", tr("This subtitle is not applied until its language is set."), ""
    level = card_state(entry)[0]
    outcome = card_state(entry)[2]
    issue = content_message(entry)
    if issue:
        return level, issue, outcome
    if entry.destination == entry.path:
        return level, tr("This subtitle's name is already right."), ""
    return level, tr("This subtitle is renamed on its own, not with a video."), outcome


class SubtitleCard(QFrame):
    def __init__(self, entry, override, on_change, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.level, badge_text, outcome_text = card_state(entry)
        self.setObjectName("subtitleCard")
        self.setStyleSheet(f"QFrame#subtitleCard {{ background: palette(alternate-base); border: 1px solid rgba(127, 127, 127, 0.35);"
                           f" border-left: 4px solid {tint(self.level, 1)}; border-radius: 6px; }}"
                           f" QFrame#subtitleCard QLabel {{ background: transparent; border: 0; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 10)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.badge = QLabel("● " + badge_text)
        self.badge.setStyleSheet(f"QLabel {{ background: {tint(self.level, 0.22)}; border-radius: 9px; padding: 2px 9px; font-weight: 600; }}")
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.name = QLabel(entry.path.name)
        self.name.setStyleSheet("font-weight: 600;")
        self.name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name.setToolTip(str(entry.path))
        top.addWidget(self.name, 1)
        layout.addLayout(top)

        self.outcome = QLabel(outcome_text)
        self.outcome.setWordWrap(True)
        self.outcome.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if outcome_text.startswith("→"):
            self.outcome.setStyleSheet("font-weight: 600;")
        else:
            self.outcome.setObjectName("hint")
        layout.addWidget(self.outcome)

        self.notes = []
        self.note_levels = []
        if entry.blocking:
            fix = "" if entry.ambiguous else " " + tr("Choose its language below to fix it.")
            self.add_note("red", entry.message.rstrip(".") + "." + fix)
        if entry.episode_only and entry.destination is not None:
            self.add_note("orange", tr("Linked by episode number only. Check that it belongs to this video."))
        for level, message in entry.issues:
            self.add_note(level, message)
        if "language" in entry.guessed and not override.get("language"):
            self.add_note("yellow", tr("Its language, {v0}, was read from its text, not its name. Change it below if that is wrong.").format(v0=entry.language))
        guessed = [tr("CC/SDH") if name == "captions" else tr("Forced") for name in entry.guessed if name != "language"]
        if guessed and not override:
            self.add_note("yellow", tr("Marked {v0} from its text, not its name. Untick it if that is wrong.").format(v0=tr(" and ").join(guessed)))
        if entry.reason:
            self.add_note("", tr("Linked because: {v0}").format(v0=entry.reason))

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(QLabel(tr("Language")))
        self.language = QComboBox()
        self.language.setEditable(True)
        self.language.addItems([code for code, _ in LANGUAGES])
        self.language.setCurrentText(override.get("language", entry.language))
        self.language.setFixedWidth(96)
        self.language.lineEdit().setPlaceholderText(entry.detected_language or "—")
        self.language.setAccessibleName(tr("Language of {v0}").format(v0=entry.path.name))
        self.language.setToolTip(tr("A two- or three-letter language code, such as en or fr"))
        self.language.lineEdit().editingFinished.connect(lambda: on_change(entry, language=self.language.currentText()))
        self.language.activated.connect(lambda _index: on_change(entry, language=self.language.currentText()))
        controls.addWidget(self.language)
        self.captions = QCheckBox(tr("CC/SDH"))
        self.captions.setChecked(entry.captions)
        self.captions.setToolTip(tr("Closed captions or subtitles for the deaf and hard of hearing; adds .cc to the name"))
        self.captions.setAccessibleName(tr("Closed captions or SDH for {v0}").format(v0=entry.path.name))
        self.captions.toggled.connect(lambda checked: on_change(entry, captions=checked))
        controls.addWidget(self.captions)
        self.forced = QCheckBox(tr("Forced"))
        self.forced.setChecked(entry.forced)
        self.forced.setToolTip(tr("Only shown for foreign dialogue and signs; adds .forced to the name"))
        self.forced.setAccessibleName(tr("Forced subtitles for {v0}").format(v0=entry.path.name))
        self.forced.toggled.connect(lambda checked: on_change(entry, forced=checked))
        controls.addWidget(self.forced)
        controls.addStretch()
        self.manual = None
        if override:
            self.manual = QLabel(tr("Set by hand"))
            self.manual.setObjectName("hint")
            controls.addWidget(self.manual)
            reset = QPushButton(tr("Use the name"))
            reset.setToolTip(tr("Drop the choices made by hand and read them from the name again"))
            reset.clicked.connect(lambda: on_change(entry, language="", captions=entry.detected_captions, forced=entry.detected_forced))
            controls.addWidget(reset)
        layout.addSpacing(2)
        layout.addLayout(controls)

    def add_note(self, level, text):
        note = QLabel(("● " if level else "") + text)
        note.setWordWrap(True)
        note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if level:
            note.setStyleSheet(f"QLabel {{ background: {tint(level, 0.14)}; border-radius: 4px; padding: 3px 7px; }}")
        else:
            note.setObjectName("hint")
        self.notes.append(note)
        self.note_levels.append(level)
        self.layout().addWidget(note)

    def text(self):
        """Everything the card says, on one line."""
        parts = [self.badge.text(), self.name.text(), self.outcome.text(), *(note.text() for note in self.notes),
                 self.language.currentText(), tr("CC/SDH") if self.captions.isChecked() else "", tr("Forced") if self.forced.isChecked() else ""]
        return " | ".join([*parts, self.manual.text()] if self.manual else parts)


class SubtitleList(QWidget):
    """Cards for a video's subtitles, the ones that need something first."""

    def __init__(self, on_change, parent=None):
        super().__init__(parent)
        self.on_change = on_change
        self.cards = []
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(8)

    def set_entries(self, entries, overrides):
        for card in self.cards:
            card.hide()
            card.deleteLater()
        order = {"red": 0, "orange": 1, "yellow": 2, "muted": 3, "rename": 4, "ready": 5}
        entries = sorted(entries, key=lambda entry: order[card_state(entry)[0]])
        self.cards = [SubtitleCard(entry, overrides.get(str(entry.path), {}), self.on_change, self) for entry in entries]
        for card in self.cards:
            self.layout_.addWidget(card)

    def rowCount(self):
        return len(self.cards)

import csv
import html
import io
import itertools
import re
import sys
from pathlib import Path

from PySide6.QtCore import QDate, QEvent, QLocale, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
    QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter, QTableWidget, QTabWidget, QTableWidgetItem, QTextEdit, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .i18n import current_language, plural, tr
from . import __version__, appsettings, automation, autostart, keystore, library, tray
from .audio_tracks import AUDIO_LANGUAGES, plan_languages, plan_tracks, track_kind, track_kinds, track_text, valid_language
from .batch_rename import pattern_names, rename_plan, show_from_names
from .cards import Card, banner_label, dialog_shell, hint, page, row_of, set_banner, wrapping_switch
from .core import (CONFIDENCE_ORDER, DEFAULT_LABELS, change_summary, DEFAULT_TAG_DELIMITERS, DEFAULT_TEMPLATES, ID_SAMPLES, MEDIA_SAMPLES, Candidate, Item, SubtitleOptions, proposed_filename, label_error, match_confidence, parse_labels,
                   rank_artwork_options, safe_component, subtitle_language, template_error)
from .core import COUNTRIES, FOLDER_FIELDS, LANGUAGES, ORDER_KINDS, TEXTLESS, ORGANIZED_TV_FOLDERS, SOURCE_NAMES, order_key, order_kind_words, order_of_kind, FolderLayout, folder_template_error, output_path, save_location_problem
from .artwork import ART_KINDS, DEFAULT_NAMING, NAMING, kind_name, name_template_error, naming_title
from .frames import ffmpeg_executable, grab_frame, timestamp
from .inplace import fast_start as is_fast_start
from .history import UNDO_LIMITS, Retention, undo_steps
from .providers import make_client
from .mkv import tool as mkv_tool
from .properties import bitrate_text, compare_tracks, ffprobe_executable, media_property_sections, tool_version, track_labels
from .source_logos import SourceLogo, title_url
from .subtitle_cards import LEVEL_COLORS, tint
from .queue_table import DETAIL_ROLE, PILL_ROLE, QueueDelegate, ReorderableTable, bolt_pixmap
from .workers import Worker


def close_only(dialog):
    """Keep only the close button in the title bar, for windows with nothing to choose."""
    dialog.setWindowFlags(dialog.windowFlags() & ~Qt.WindowType.WindowMinimizeButtonHint & ~Qt.WindowType.WindowMaximizeButtonHint)


class MediaPropertiesDialog(QDialog):
    def __init__(self, path, data, parent=None):
        super().__init__(parent)
        close_only(self)
        self.setWindowTitle(tr("Media properties"))
        self.resize(640, 680)
        layout, bar = dialog_shell(self, tr("Media properties"), str(path))
        self.shell_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.shell_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        sections = QVBoxLayout(content)
        sections.setContentsMargins(0, 0, 6, 0)
        sections.setSpacing(10)
        for title, fields in media_property_sections(data):
            if title == "File":
                state = is_fast_start(path)
                if state is not None:
                    fields = [*fields, ("Fast start", tr("Yes: its index comes before the video, so it plays while it downloads or streams")
                                        if state else tr("No: its index is at the end, so it has to download completely before it plays"))]
            group = Card(tr(title), label_width=130)
            for name, value in fields:
                label = QLabel(str(value))
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                label.setWordWrap(True)
                group.add_row(tr(name), label)
            sections.addWidget(group)
        sections.addStretch()
        scroll.setWidget(content)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(buttons)


def color_of(level, alpha):
    """A status colour, such as red or ready, with an alpha from 0 to 255."""
    return QColor(*LEVEL_COLORS[level], alpha)


def kind_header(track):
    """A column heading for a kind of audio track: language, then codec and channels, then its title if it has one."""
    lines = [track["language"].upper() or tr("Unknown language"), " ".join(filter(None, (track["codec_text"], track["channels_text"])))]
    if track["title"]:
        lines.append(track["title"] if len(track["title"]) <= 24 else track["title"][:23] + "…")
    return "\n".join(lines)


class AudioTracksDialog(QDialog):
    """Choose which kinds of audio track the selected files keep and which kind plays by default, such as the AC3 5.1
    track of every episode in a season. Each file keeps its own tracks of the kept kinds; asks twice before anything
    is changed."""

    def __init__(self, files, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Remove audio tracks"))
        self.resize(940, 720)
        # `files` holds (name, tracks) for each readable selected file.
        self.files = files
        self.kinds = track_kinds([tracks for _, tracks in files])
        summary = files[0][0] if len(files) == 1 else plural(len(files), "{v0} selected file", "{v0} selected files").format(v0=len(files))
        layout, bar = dialog_shell(self, tr("Remove audio tracks"), summary)
        self.shell_summary.setTextFormat(Qt.TextFormat.PlainText)
        card = Card(tr("Audio tracks"), tr("Turn off the tracks to remove, and choose the one that plays by default."), label_width=0)
        self.keeps, self.defaults = [], QButtonGroup(self)
        favourite = max(range(len(self.kinds)), key=lambda number: self.kinds[number][3], default=0)
        for number, (_, example, count, _) in enumerate(self.kinds):
            keep = QCheckBox(tr("Keep"))
            keep.setChecked(True)
            keep.setAccessibleName(tr("Keep {v0}").format(v0=track_text(example, bitrate=len(files) == 1)))
            keep.toggled.connect(self.update_choices)
            default = QRadioButton(tr("Default"))
            default.setAccessibleName(tr("Make {v0} the default").format(v0=track_text(example, bitrate=len(files) == 1)))
            default.setChecked(number == favourite)
            self.defaults.addButton(default, number)
            text = track_text(example, bitrate=len(files) == 1)
            if len(files) > 1:
                text += " · " + tr("in {v0} of {v1} files").format(v0=count, v1=len(files))
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            card.add_wide(row_of(keep, default, label))
            self.keeps.append(keep)
        self.defaults.idToggled.connect(lambda *_args: self.update_choices())
        layout.addWidget(card)
        # Which file has which tracks, and what each will be left with; it follows the choices above.
        self.table = QTableWidget(len(files), len(self.kinds) + 2)
        self.table.setObjectName("trackTable")
        self.table.setShowGrid(False)
        self.table.setHorizontalHeaderLabels([tr("File"), *(kind_header(example) for _, example, *_ in self.kinds), tr("After")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        for row, (name, tracks) in enumerate(files):
            cell = QTableWidgetItem(name)
            cell.setToolTip(name)
            self.table.setItem(row, 0, cell)
            for column, (kind, *_) in enumerate(self.kinds, 1):
                matching = [track for track in tracks if track_kind(track) == kind]
                text = "—"
                if matching:
                    details = [bitrate_text(matching[0]["bitrate"]) if matching[0]["bitrate"] else "",
                               f"×{len(matching)}" if len(matching) > 1 else "",
                               tr("default") if any(track["default"] for track in matching) else ""]
                    text = "✓ " + " · ".join(filter(None, details))
                cell = QTableWidgetItem(text.strip())
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                cell.setData(Qt.ItemDataRole.UserRole, bool(matching))
                self.table.setItem(row, column, cell)
            self.table.setItem(row, len(self.kinds) + 1, QTableWidgetItem())
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, min(self.table.columnWidth(0) + 16, 300))
        layout.addWidget(self.table, 1)
        options = Card(tr("Options"), label_width=0)
        self.trash = QCheckBox(tr("Move the originals to the trash"))
        self.trash.setChecked(True)
        self.trash.setToolTip(tr("Keep the originals in the trash until you empty it. Turn this off to replace them for good."))
        options.add_wide(self.trash)
        options.add_wide(hint(tr("Nothing is re-encoded: video, subtitles, chapters, tags, and artwork are copied as is. "
                                 "Each new copy is checked before it replaces the original, so you need room for one copy at a time.")))
        layout.addWidget(options)
        self.summary = hint("")
        layout.addWidget(self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.remove_button = self.buttons.addButton(tr("Remove tracks…"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.confirm)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        bar.addStretch()
        bar.addWidget(self.buttons)
        self.update_choices()

    def kept_kinds(self):
        return {kind for (kind, *_), keep in zip(self.kinds, self.keeps) if keep.isChecked()}

    def default_kind(self):
        number = self.defaults.checkedId()
        return self.kinds[number][0] if number >= 0 else None

    def plans(self):
        """(name, kept stream indices, default index, why it is left alone) for each file."""
        kept, default = self.kept_kinds(), self.default_kind()
        return [(name, *plan_tracks(tracks, kept, default)) for name, tracks in self.files]

    def changing(self):
        return [plan for plan in self.plans() if not plan[3]]

    def update_choices(self):
        # Only a kept kind can be the default; when the default is removed, the first kept kind takes its place.
        for number, keep in enumerate(self.keeps):
            button = self.defaults.button(number)
            button.setEnabled(keep.isChecked())
            if button.isChecked() and not keep.isChecked():
                first = next((index for index, box in enumerate(self.keeps) if box.isChecked()), None)
                if first is not None:
                    self.defaults.button(first).setChecked(True)
        removed = sum(not keep.isChecked() for keep in self.keeps)
        changing, total = len(self.changing()), len(self.files)
        if not self.kept_kinds():
            self.summary.setText(tr("Keep at least one audio track."))
        elif not changing:
            self.summary.setText(tr("Turn off a track to remove it, or choose a different default."))
        else:
            text = plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing)
            if changing < total:
                text += " " + plural(total - changing, "{v0} is left alone: it already matches or would have no audio left.",
                                     "{v0} are left alone: they already match or would have no audio left.").format(v0=total - changing)
            self.summary.setText(text)
        self.remove_button.setText(tr("Remove tracks…") if removed else tr("Set default…"))
        self.remove_button.setEnabled(bool(changing))
        self.refresh_table()

    def refresh_table(self):
        """Tint the tracks that will be removed red and the new default green, and say what each file is left with."""
        kept, default = self.kept_kinds(), self.default_kind()
        clear, removed, chosen = QColor(0, 0, 0, 0), color_of("red", 50), color_of("ready", 50)
        for row, ((_, tracks), (_, keep, new_default, reason)) in enumerate(zip(self.files, self.plans())):
            for column, (kind, *_) in enumerate(self.kinds, 1):
                cell = self.table.item(row, column)
                present = cell.data(Qt.ItemDataRole.UserRole)
                cell.setBackground(clear if not present or reason else removed if kind not in kept else chosen if kind == default else clear)
            after = self.table.item(row, len(self.kinds) + 1)
            if reason:
                after.setText(tr("Left alone. {v0}").format(v0=reason))
                after.setForeground(color_of("muted", 255))
            else:
                after.setText(", ".join(track_text(track, bitrate=False) + (" (" + tr("default") + ")" if track["index"] == new_default else "")
                                        for track in tracks if track["index"] in keep))
                after.setData(Qt.ItemDataRole.ForegroundRole, None)
            after.setToolTip(after.text())

    def confirmation_text(self):
        removed = [track_text(example, bitrate=False) for (_, example, *_), keep in zip(self.kinds, self.keeps) if not keep.isChecked()]
        default = next(example for kind, example, *_ in self.kinds if kind == self.default_kind())
        lines = [tr("Remove:") + " " + "; ".join(removed)] if removed else []
        lines.append(tr("Default:") + " " + track_text(default, bitrate=False))
        return "\n".join(lines)

    def ask(self, title, text, details, button_text):
        box = QMessageBox(QMessageBox.Icon.Warning, title, text, QMessageBox.StandardButton.Cancel, self)
        box.setInformativeText(details)
        go = box.addButton(button_text, QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is go

    def confirm(self):
        """Ask twice, the second time spelling out that the removed tracks are gone for good."""
        count = len(self.changing())
        if not count or not self.ask(tr("Remove audio tracks"),
                                     plural(count, "Change the audio tracks of {v0} file?", "Change the audio tracks of {v0} files?").format(v0=count),
                                     self.confirmation_text(), tr("Continue…")):
            return
        if self.trash.isChecked():
            warning = tr("The new files keep only the tracks you chose. The originals go to the trash.")
        else:
            warning = tr("The new files have only the tracks you kept. The originals are replaced and cannot be recovered.")
        if not self.ask(tr("Are you really sure?"), tr("ARE YOU REALLY SURE?"), warning + "\n\n" + self.confirmation_text(),
                        plural(count, "Yes, change {v0} file", "Yes, change {v0} files").format(v0=count)):
            return
        self.accept()


def language_name(code):
    """English (eng) for a listed code, or the code itself."""
    name = dict(AUDIO_LANGUAGES).get(code)
    return f"{tr(name)} ({code})" if name else code


def language_chooser(current, accessible_name):
    """An editable list of track languages, with Unknown language first, showing `current`."""
    chooser = QComboBox()
    chooser.setEditable(True)
    chooser.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    chooser.setAccessibleName(accessible_name)
    chooser.addItem(tr("Unknown language"), "")
    for code, _ in sorted(AUDIO_LANGUAGES, key=lambda language: tr(language[1])):
        chooser.addItem(language_name(code), code)
    index = chooser.findData(current)
    if index < 0:
        chooser.addItem(current, current)
        index = chooser.count() - 1
    chooser.setCurrentIndex(index)
    chooser.setMinimumWidth(200)
    return chooser


def chosen_language(chooser):
    """The language code a chooser holds: a listed language, or a typed code. None when it is neither."""
    text = chooser.currentText().strip()
    index = chooser.findText(text)
    if index >= 0:
        return chooser.itemData(index)
    code = text.lower()
    return code if code and valid_language(code) else None


class AudioLanguagesDialog(QDialog):
    """Choose a new language for each kind of audio track in the selected files, such as making the AC3 5.1 track of
    every episode in a season German. The files are changed in place, without re-encoding or copying anything."""

    def __init__(self, files, parent=None, suggestions=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Audio languages"))
        self.resize(720, 480)
        # `files` holds (name, tracks) for each readable selected file.
        self.files = files
        self.kinds = track_kinds([tracks for _, tracks in files])
        summary = files[0][0] if len(files) == 1 else plural(len(files), "{v0} selected file", "{v0} selected files").format(v0=len(files))
        layout, bar = dialog_shell(self, tr("Audio languages"), summary)
        self.shell_summary.setTextFormat(Qt.TextFormat.PlainText)
        card = Card(tr("Audio tracks"), tr("Choose each track's language, or type a three-letter ISO 639-2 code such as eng."), label_width=0)
        self.choosers = []
        self.suggestion_buttons = []
        for kind, example, count, _ in self.kinds:
            text = track_text(example, bitrate=len(files) == 1)
            if len(files) > 1:
                text += " · " + tr("in {v0} of {v1} files").format(v0=count, v1=len(files))
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            chooser = language_chooser(example["language"], tr("Language of {v0}").format(v0=text))
            chooser.currentTextChanged.connect(lambda *_args: self.update_choices())
            widgets = [chooser, label]
            # A track of unknown language is offered the language its file's subtitles share, which is often right.
            suggested = (suggestions or {}).get(kind, "")
            if suggested and not example["language"]:
                use = QPushButton(tr("Use {v0} (from subtitles)").format(v0=language_name(suggested)))
                use.setToolTip(tr("The subtitles of these files are all in this language, so the audio may be too."))
                use.clicked.connect(lambda _checked=False, box=chooser, code=suggested: box.setCurrentIndex(box.findData(code)))
                self.suggestion_buttons.append(use)
                widgets.insert(1, use)
            card.add_wide(row_of(*widgets))
            self.choosers.append(chooser)
        layout.addWidget(card)
        layout.addWidget(hint(tr("Nothing is re-encoded or copied: only the language of each track is changed, in the file itself.")))
        layout.addStretch()
        self.summary = hint("")
        layout.addWidget(self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.change_button = self.buttons.addButton(tr("Change languages"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(self.buttons)
        self.update_choices()

    @staticmethod
    def chosen_code(chooser):
        return chosen_language(chooser)

    def choices(self):
        """{track kind: new language code} for the kinds whose chooser holds a valid language."""
        codes = [self.chosen_code(chooser) for chooser in self.choosers]
        return {kind: code for (kind, *_), code in zip(self.kinds, codes) if code is not None}

    def plans(self):
        """(name, {stream index: new language}, why it is left alone) for each file."""
        choices = self.choices()
        return [(name, *plan_languages(tracks, choices)) for name, tracks in self.files]

    def update_choices(self):
        invalid = [chooser for chooser in self.choosers if self.chosen_code(chooser) is None]
        changing = sum(not reason for *_, reason in self.plans())
        if invalid:
            self.summary.setText(tr("Type a three-letter language code, such as eng, or choose a language from the list."))
        elif not changing:
            self.summary.setText(tr("Choose a different language for a track to change it."))
        else:
            self.summary.setText(plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing))
        self.change_button.setEnabled(bool(changing) and not invalid)


class SubtitleTracksDialog(QDialog):
    """Set the language and the default, forced, and hearing impaired (SDH) flags of the subtitle tracks embedded in
    the selected files, in place. Only what is changed here is written, so tracks that differ from file to file keep
    what they have otherwise. An MP4 holds only a language and whether the track is on by default."""

    FLAGS = (("default", "Default"), ("forced", "Forced"), ("hearing_impaired", "SDH"))

    def __init__(self, files, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Subtitle tracks"))
        self.resize(780, 480)
        # `files` holds (name, subtitle tracks, whether it is an MKV) for each readable selected file.
        self.files = files
        self.kinds = {}
        for _, tracks, _ in files:
            for track in tracks:
                key = (track["codec"], track["language"], track["title"])
                self.kinds.setdefault(key, [track, 0])[1] += 1
        summary = files[0][0] if len(files) == 1 else plural(len(files), "{v0} selected file", "{v0} selected files").format(v0=len(files))
        layout, bar = dialog_shell(self, tr("Subtitle tracks"), summary)
        self.shell_summary.setTextFormat(Qt.TextFormat.PlainText)
        card = Card(tr("Embedded subtitles"), tr("Change a track's language or flags; what you leave as it is stays as it is in each file."), label_width=0)
        self.rows = []
        any_mp4 = any(not mkv for *_, mkv in files)
        for key, (example, count) in self.kinds.items():
            text = " · ".join(part for part in (example["language"].upper() or tr("Unknown language"), example["codec_text"],
                                                 f"“{example['title']}”" if example["title"] else "") if part)
            if len(files) > 1:
                text += " · " + tr("in {v0} of {v1} files").format(v0=count, v1=len(files))
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            chooser = language_chooser(example["language"], tr("Language of {v0}").format(v0=text))
            row = {"key": key, "chooser": chooser, "boxes": {}, "touched": set()}
            chooser.currentTextChanged.connect(lambda *_args, row=row: self.touch(row, "language"))
            widgets = [chooser]
            for field, words in self.FLAGS:
                box = QCheckBox(tr(words))
                box.setChecked(bool(example[field]))
                box.toggled.connect(lambda _checked, row=row, field=field: self.touch(row, field))
                if field != "default" and any_mp4:
                    box.setToolTip(tr("MP4 files cannot hold this flag; it is set in the MKV files only."))
                row["boxes"][field] = box
                widgets.append(box)
            widgets.append(label)
            card.add_wide(row_of(*widgets))
            self.rows.append(row)
        layout.addWidget(card)
        layout.addWidget(hint(tr("Nothing is re-encoded or copied: only the track details are changed, in the file itself. "
                                 "MP4 files keep a language and default only; forced and SDH need an MKV.")))
        layout.addStretch()
        self.summary = hint("")
        layout.addWidget(self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.change_button = self.buttons.addButton(tr("Change subtitle tracks"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(self.buttons)
        self.update_choices()

    def touch(self, row, field):
        row["touched"].add(field)
        self.update_choices()

    def chosen(self):
        """{track kind: {field: value}} for what was changed; None when a typed language is not a valid code."""
        chosen = {}
        for row in self.rows:
            values = {}
            for field in row["touched"]:
                if field == "language":
                    code = chosen_language(row["chooser"])
                    if code is None:
                        return None
                    values[field] = code
                else:
                    values[field] = row["boxes"][field].isChecked()
            if values:
                chosen[row["key"]] = values
        return chosen

    def plans(self):
        """(name, {stream index: {field: value}}, why it is left alone) for each file."""
        chosen = self.chosen() or {}
        plans = []
        for name, tracks, mkv in self.files:
            edits, dropped = {}, False
            for track in tracks:
                wanted = chosen.get((track["codec"], track["language"], track["title"]), {})
                edit = {field: value for field, value in wanted.items() if track[field] != value}
                if not mkv and set(edit) - {"language", "default"}:
                    dropped = True
                    edit = {field: value for field, value in edit.items() if field in ("language", "default")}
                if edit:
                    edits[track["index"]] = edit
            reason = "" if edits else tr("An MP4 cannot hold forced or SDH flags.") if dropped else tr("Its subtitle tracks already are this way.")
            plans.append((name, edits, reason))
        return plans

    def update_choices(self):
        if self.chosen() is None:
            self.summary.setText(tr("Type a three-letter language code, such as eng, or choose a language from the list."))
            self.change_button.setEnabled(False)
            return
        changing = sum(not reason for *_, reason in self.plans())
        self.summary.setText(plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing) if changing
                             else tr("Change a language or flag to change the files."))
        self.change_button.setEnabled(bool(changing))


class TrackNamesDialog(QDialog):
    """Rename or clear the names of audio and subtitle tracks in the selected MKV files, in place: release groups
    often leave names such as “Encoded by …” or “English-SDH-FULL” that players show in their track menus. Every
    track with the same name gets the same new name."""

    def __init__(self, files, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Track names"))
        self.resize(720, 520)
        # `files` holds (name, [track state with its "index"], whether it is an MKV) for each readable selected file.
        self.files = files
        counts = {}
        for _, tracks, mkv in files:
            for track in tracks:
                if track["name"] and mkv:
                    counts[track["name"]] = counts.get(track["name"], 0) + 1
        self.names = sorted(counts, key=str.casefold)
        summary = files[0][0] if len(files) == 1 else plural(len(files), "{v0} selected file", "{v0} selected files").format(v0=len(files))
        layout, bar = dialog_shell(self, tr("Track names"), summary)
        self.shell_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.table = QTableWidget(len(self.names), 3)
        self.table.setHorizontalHeaderLabels([tr("Track name"), tr("Tracks"), tr("New name")])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.editors = []
        for row, name in enumerate(self.names):
            cell = QTableWidgetItem(name)
            cell.setToolTip(name)
            self.table.setItem(row, 0, cell)
            self.table.setItem(row, 1, QTableWidgetItem(str(counts[name])))
            editor = QLineEdit(name)
            editor.setPlaceholderText(tr("No name"))
            editor.setAccessibleName(tr("New name for {v0}").format(v0=name))
            editor.textChanged.connect(lambda *_args: self.update_choices())
            self.table.setCellWidget(row, 2, editor)
            self.editors.append(editor)
        layout.addWidget(self.table, 1)
        clear = QPushButton(tr("Clear all names"))
        clear.setToolTip(tr("Remove every track name, so players show each track's language and format instead."))
        clear.clicked.connect(lambda: [editor.clear() for editor in self.editors])
        layout.addWidget(row_of(clear))
        if any(not mkv for *_, mkv in files):
            layout.addWidget(hint(tr("MP4 files are left alone: their track names cannot be changed without copying the file.")))
        layout.addWidget(hint(tr("Nothing is re-encoded or copied: only the names are changed, in the file itself.")))
        self.summary = hint("")
        layout.addWidget(self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.change_button = self.buttons.addButton(tr("Change names"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(self.buttons)
        self.update_choices()

    def renames(self):
        """{old name: new name} for the names that change."""
        return {name: editor.text().strip() for name, editor in zip(self.names, self.editors) if editor.text().strip() != name}

    def plans(self):
        """(name, {stream index: {"name": new name}}, why it is left alone) for each file."""
        renames = self.renames()
        plans = []
        for name, tracks, mkv in self.files:
            if not mkv:
                plans.append((name, {}, tr("Track names in MP4 files cannot be changed in place.")))
                continue
            edits = {track["index"]: {"name": renames[track["name"]]} for track in tracks if track["name"] in renames}
            plans.append((name, edits, "" if edits else tr("None of its tracks has these names.")))
        return plans

    def update_choices(self):
        if not self.names:
            self.summary.setText(tr("None of the tracks in these files has a name."))
            self.change_button.setEnabled(False)
            return
        changing = sum(not reason for *_, reason in self.plans())
        self.summary.setText(plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing) if changing
                             else tr("Type a new name, or clear one, to change the files."))
        self.change_button.setEnabled(bool(changing))


class HealthCheckDialog(QDialog):
    """What the health check found in the list, with a button for each kind of fix. The fix chosen is in `action`."""

    def __init__(self, rows, parent=None):
        super().__init__(parent)
        from .health import ISSUES
        self.setWindowTitle(tr("Health check"))
        self.resize(820, 520)
        self.action = None
        files = len({name for name, _, _ in rows})
        summary = plural(files, "Found something to fix in {v0} file.", "Found something to fix in {v0} files.").format(v0=files) if rows \
            else tr("Every file looks fine: fast start, with audio languages, one default audio track, and no duplicates.")
        layout, bar = dialog_shell(self, tr("Health check"), summary)
        self.table = QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels([tr("File"), tr("Problem"), tr("Details")])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for row, (name, kind, details) in enumerate(rows):
            for column, text in enumerate((name, tr(ISSUES[kind]), details)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                self.table.setItem(row, column, cell)
        self.table.resizeColumnToContents(1)
        self.table.setColumnWidth(0, 300)
        layout.addWidget(self.table, 1)
        self.fix_buttons = {}
        buttons = []
        for kind, words in (("faststart", "Make fast start ({v0})"), ("languages", "Audio languages… ({v0})"),
                            ("default", "Fix default audio ({v0})"), ("duplicate", "Select duplicates ({v0})")):
            count = len({name for name, found, _ in rows if found == kind})
            if not count:
                continue
            button = QPushButton(tr(words).format(v0=count))
            button.clicked.connect(lambda _checked=False, kind=kind: self.choose(kind))
            self.fix_buttons[kind] = button
            buttons.append(button)
        if buttons:
            layout.addWidget(hint(tr("Each fix acts on the files with that problem. Nothing is re-encoded; fixing the default audio "
                                     "track changes the file in place and can be undone.")))
            layout.addWidget(row_of(*buttons))
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(close)

    def choose(self, kind):
        self.action = kind
        self.accept()


class CommandPalette(QDialog):
    """Ctrl+K: type a few letters of a command and press Enter to run it. `actions` holds (name, shortcut, function)."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Commands"))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.resize(520, 380)
        self.actions = actions
        self.chosen = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Type a command…"))
        self.search.setAccessibleName(tr("Search commands"))
        self.search.textChanged.connect(self.fill)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.itemActivated.connect(self.run)
        layout.addWidget(self.list, 1)
        self.fill()

    def matching(self, text):
        """The actions whose names hold every word typed, in their order."""
        words = text.casefold().split()
        return [action for action in self.actions if all(word in action[0].casefold() for word in words)]

    def fill(self, *_args):
        self.list.clear()
        for name, shortcut, function in self.matching(self.search.text()):
            entry = QListWidgetItem(f"{name}\t{shortcut}" if shortcut else name)
            entry.setData(Qt.ItemDataRole.UserRole, function)
            self.list.addItem(entry)
        self.list.setCurrentRow(0)

    def eventFilter(self, watched, event):
        # Up and Down move through the list while typing, and Enter runs the command picked.
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                step = 1 if event.key() == Qt.Key.Key_Down else -1
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, self.list.currentRow() + step)))
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.list.currentItem() is not None:
                    self.run(self.list.currentItem())
                return True
        return super().eventFilter(watched, event)

    def run(self, entry):
        self.chosen = entry.data(Qt.ItemDataRole.UserRole)
        self.accept()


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


ID_FIELD_NAMES = {"plex_id": "Match ID for Plex", "jellyfin_id": "Match ID for Jellyfin", "match_id": "Match ID, source and number",
                  "tmdb_id": "TMDB ID", "tvdb_id": "TheTVDB ID", "tvmaze_id": "TVmaze ID"}
MEDIA_FIELD_NAMES = {"resolution": "Resolution", "quality": "Resolution, with 4K and 8K", "codec": "Video codec", "hdr": "Dynamic range",
                     "audio": "Audio codec", "channels": "Audio channels", "language": "Audio language", "languages": "All audio languages"}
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
        layout, bar = dialog_shell(self, tr("Grab a frame"), tr("Choose a moment in {v0}. The frame is taken at full resolution.").format(v0=Path(path).name))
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
        self.scope_choice.setToolTip(tr("Uses the same moment in each file. Shorter files use their last second."))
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
        bar.addStretch()
        bar.addWidget(self.buttons)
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
    """Browse artwork from the matched source (and TVmaze for TV) as a thumbnail grid; the selected image is downloaded at full resolution for the preview."""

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
        layout, bar = dialog_shell(self, tr("Choose artwork"), tr("Pick an image to preview it at full size."))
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
        bar.addStretch()
        bar.addWidget(self.buttons)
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


# The services and programs MediaFlo uses or links to, with their websites.
SERVICE_SITES = (("ThePosterDB", "https://theposterdb.com"), ("FFmpeg", "https://ffmpeg.org"), ("MKVToolNix", "https://mkvtoolnix.download"))


def source_credit_lines():
    """(source, the credit each metadata source asks for), with links. TMDB's notice is the one its API terms require
    word for word, and TheTVDB's is the one it suggests."""
    link = lambda url, text: f"<a href='{url}'>{html.escape(text)}</a>"
    return (("tmdb", tr("This application uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.")
             + " " + link("https://www.themoviedb.org", "themoviedb.org")),
            ("tvdb", tr("Metadata provided by TheTVDB. Please consider {v0} or {v1}.").format(
                v0=link("https://thetvdb.com", tr("adding missing information")), v1=link("https://thetvdb.com/subscribe", tr("subscribing")))
             + " " + tr("MediaFlo is not affiliated with or endorsed by TheTVDB.")),
            ("tvmaze", tr("TV information provided by {v0}, licensed under {v1}.").format(
                v0=link("https://www.tvmaze.com", "TVmaze"), v1=link("https://creativecommons.org/licenses/by-sa/4.0/", "CC BY-SA 4.0"))
             + " " + tr("MediaFlo is not affiliated with or endorsed by TVmaze.")))


def source_credits_card():
    """Each metadata source's logo, or TVmaze's name, beside the credit it asks for. The logos are kept smaller than
    MediaFlo's own, as TMDB's terms require."""
    card = Card(tr("Metadata sources"), tr("Titles, details, and artwork come from these services, depending on the sources you use."), label_width=90)
    for source, text in source_credit_lines():
        logo = SourceLogo(source, height=18)
        card.grid.addWidget(logo, card.next_row, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        credit = QLabel(text)
        credit.setObjectName("sourceCredit")
        credit.setWordWrap(True)
        credit.setTextFormat(Qt.TextFormat.RichText)
        credit.setOpenExternalLinks(True)
        card.grid.addWidget(credit, card.next_row, 1)
        card.next_row += 1
    note = hint(tr("These names and logos belong to their owners and are shown only to credit where the data comes from. "
                          "Showing them does not mean that any of these services endorses, certifies, or approves MediaFlo."))
    card.add_wide(note)
    return card


def app_logo(size=56):
    """MediaFlo's logo, for a window that also shows the metadata sources' smaller logos."""
    logo = QLabel()
    logo.setPixmap(QIcon(str(Path(__file__).with_name("assets") / "mediaflo.svg")).pixmap(size, size))
    logo.setAccessibleName(tr("MediaFlo logo"))
    logo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return logo


def attribution_html():
    """Credits for the other services and programs MediaFlo uses or links to, with a link to each website."""
    links = {name: f"<a href='{url}'>{url.split('//', 1)[1]}</a>" for name, url in SERVICE_SITES}
    lines = (tr("MediaFlo also uses or links to:"),
             tr("ThePosterDB ({v0}): MediaFlo only opens it in your browser. It is not affiliated with or endorsed by ThePosterDB, and posters you download there remain subject to their creators' terms.").format(v0=links["ThePosterDB"]),
             tr("Media properties and frame grabs use FFprobe and FFmpeg from the FFmpeg project ({v0}), distributed under the GNU LGPL version 3. See the bundled third-party notices for source and license details.").format(v0=links["FFmpeg"]),
             tr("MKV tags and cover art are written with mkvpropedit from MKVToolNix ({v0}) by Moritz Bunkus, free software under the GNU GPL. It is installed separately and is not included with MediaFlo.").format(v0=links["MKVToolNix"]),
             tr("Plex, Jellyfin, and Kodi®: MediaFlo saves artwork and .nfo files with the names these media servers read. It is not affiliated with, endorsed, or sponsored by Plex, Inc., the Jellyfin project, or the XBMC Foundation. Plex is a trademark of Plex, Inc. Kodi® is a registered trademark of the XBMC Foundation."))
    return "<p>" + lines[0] + "</p><ul style='margin-left: -20px'>" + "".join(f"<li>{line}</li>" for line in lines[1:]) + "</ul>"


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
        layout, bar = dialog_shell(self, tr("Welcome to MediaFlo"))
        # MediaFlo's logo beside the title, larger than the metadata sources' logos below.
        heading = layout.takeAt(0).widget()
        title = QWidget()
        title_layout = QHBoxLayout(title)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(12)
        title_layout.addWidget(app_logo(48))
        title_layout.addWidget(heading, 1)
        layout.insertWidget(0, title)
        before = Card(tr("Before you start"), label_width=0)
        disclaimer = QLabel(disclaimer_text())
        disclaimer.setWordWrap(True)
        before.add_wide(disclaimer)
        layout.addWidget(before)
        keys = Card(tr("Metadata keys"), tr("Movies need a TMDB or TheTVDB key. TVmaze searches TV without one. You can change this later in Settings → Metadata."), label_width=130)
        self.tmdb_key = QLineEdit(keystore.load_key(settings))
        self.tmdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tmdb_key.setPlaceholderText(tr("Enter your TMDB API key"))
        self.tmdb_key.setAccessibleName(tr("TMDB API key"))
        keys.add_row(SourceLogo("tmdb", height=18), self.tmdb_key)
        self.tvdb_key = QLineEdit(keystore.load_key(settings, "tvdb"))
        self.tvdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tvdb_key.setPlaceholderText(tr("Enter your TheTVDB API key"))
        self.tvdb_key.setAccessibleName(tr("TheTVDB API key"))
        keys.add_row(SourceLogo("tvdb", height=18), self.tvdb_key)
        layout.addWidget(keys)
        layout.addWidget(source_credits_card())
        buttons = QDialogButtonBox()
        start = buttons.addButton(tr("Get started"), QDialogButtonBox.ButtonRole.AcceptRole)
        start.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        bar.addStretch()
        bar.addWidget(buttons)
        layout.addStretch()
        # The wrapped text decides the height, so the window is made as tall as it needs at its width.
        self.layout().activate()
        self.resize(self.minimumWidth(), self.layout().totalHeightForWidth(self.minimumWidth()))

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
    def __init__(self, items, peers, options, include_subtitles, parent=None, settings=None):
        super().__init__(parent)
        self.settings = settings
        self.items = list(items)
        self.queue_order = list(items)
        self.peers = peers
        self.options = options
        self.plan = []
        self.setWindowTitle(tr("Batch rename files"))
        self.resize(820, 570)
        layout, bar = dialog_shell(self, tr("Rename selected files"), tr("Files are numbered in the order shown. Leave out the extension; each file keeps its own. Tags are not changed."))
        pattern_card = Card(tr("Pattern"), label_width=0)
        self.pattern = QLineEdit()
        series = next((item.query for item in self.items if item.kind == "tv" and item.query), "Firefly")
        self.pattern.setPlaceholderText(tr("Example: {v0} - S01E<Inc Nr:01>").format(v0=series))
        pattern_card.add_wide(self.pattern)
        # The pattern can start from the show's name, read from the files' names; the choice is remembered.
        self.show_from_names = QCheckBox(tr("Start with the show's name from the filenames"))
        self.show_from_names.setChecked(settings.value("batch_rename/show_from_names", True, type=bool) if settings is not None else True)
        self.show_from_names.setToolTip(tr("Read the show, season, and first episode from the files' names or folders, as in Firefly - S01E<Inc Nr:05>."))
        self.show_from_names.toggled.connect(self.show_from_names_toggled)
        self.suggested = ""
        pattern_card.add_wide(self.show_from_names)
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
        counter_row = QWidget()
        counter_row.setLayout(counters)
        counters.setContentsMargins(0, 0, 0, 0)
        pattern_card.add_wide(counter_row)
        pattern_card.add_wide(hint(tr("The counter holds its start and padding; Step sets how much it goes up per file.")))
        self.share_numbers = QCheckBox(tr("Give a title's subtitles in each language, and its thumbnail, one number"))
        self.share_numbers.setToolTip(tr("So Title201_eng.srt and Title201_fra.srt get the same number."))
        self.share_numbers.setChecked(True)
        self.share_numbers.toggled.connect(self.update_preview)
        pattern_card.add_wide(self.share_numbers)
        self.include_subtitles = include_subtitles
        subtitle_note = QLabel("Matching subtitles: " + ("renamed with each video, using your subtitle settings."
                                                         if include_subtitles else "left unchanged; turn subtitle renaming on in the main window."))
        subtitle_note.setObjectName("hint")
        subtitle_note.setWordWrap(True)
        pattern_card.add_wide(subtitle_note)
        layout.addWidget(pattern_card)
        self.order_controls = FileOrderControls()
        self.order_controls.sortRequested.connect(self.sort_files)
        self.order_controls.moveRequested.connect(self.move_selected)
        layout.addWidget(self.order_controls)
        self.preview = ReorderableTable(3)
        self.preview.setObjectName("reviewTable")
        self.preview.setToolTip(tr("Drag rows or use Move up/down to reorder. Counters follow the new order."))
        self.preview.rowMoveRequested.connect(self.move_row)
        self.preview.setHorizontalHeaderLabels([tr("Original"), tr("New name"), tr("Subtitles")])
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.preview, 1)
        self.message = hint("")
        bar.addWidget(self.message, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Rename files"))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        bar.addWidget(self.buttons)
        self.pattern.textChanged.connect(self.update_preview)
        self.step.valueChanged.connect(self.update_preview)
        if self.show_from_names.isChecked():
            self.suggested = self.suggested_pattern()
            self.pattern.setText(self.suggested)
        self.update_preview()

    def suggested_pattern(self):
        """A pattern from the show's name the files' names give, with the counter starting at their first episode, or ""."""
        found = show_from_names(self.items)
        if found is None:
            return ""
        name, season, first = found
        self.start.setValue(first)
        return f"{safe_component(name)} - S{season:02d}E<Inc Nr:{first:0{self.width.value()}d}>"

    def show_from_names_toggled(self, on):
        """Fill in the suggested pattern, or take it away again if it has not been changed."""
        if self.settings is not None:
            self.settings.setValue("batch_rename/show_from_names", on)
        if on and not self.pattern.text().strip():
            self.suggested = self.suggested_pattern()
            self.pattern.setText(self.suggested)
        elif not on and self.suggested and self.pattern.text() == self.suggested:
            self.pattern.clear()
            self.suggested = ""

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
                names = pattern_names(self.items, self.pattern.text(), self.step.value(), self.options, self.share_numbers.isChecked())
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
            names = pattern_names(self.items, self.pattern.text(), self.step.value(), self.options, self.share_numbers.isChecked())
            self.plan = rename_plan(self.items, self.pattern.text(), self.step.value(), self.include_subtitles, self.options, self.peers,
                                    self.share_numbers.isChecked())
        except (ValueError, OSError) as error:
            self.message.setText(str(error))
        else:
            subtitle_names = [", ".join(tr("{v0} → {v1}").format(v0=old.name, v1=new.name) for old, new in entry.subtitles) or "None" for entry in self.plan]
            self.message.setText(plural(len(self.plan), "Previewing {v0} selected file. Nothing is renamed yet.", "Previewing {v0} selected files. Nothing is renamed yet.").format(v0=len(self.plan)))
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
        if QMessageBox.question(self, tr("Rename files"), plural(len(self.plan), "Rename {v0} selected file and the subtitles shown? Tags are not changed.", "Rename {v0} selected files and the subtitles shown? Tags are not changed.").format(v0=len(self.plan)),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            super().accept()


# Every keyboard shortcut, by task, for the Keyboard shortcuts page in Settings.
KEYBOARD_SHORTCUTS = (
    ("Files", (("Ctrl+O", "Add videos and subtitles"), ("Ctrl+Shift+O", "Scan a folder"),
               ("Ctrl+A", "Select every file"), ("Delete", "Remove the selected files from the list"))),
    ("Matching", (("Ctrl+M", "Match the selected files"), ("Ctrl+Shift+M", "Match every unmatched file"))),
    ("Editing", (("Ctrl+E", "Edit fields in the selected files"), ("Ctrl+B", "Batch rename the selected files"))),
    ("Applying", (("Ctrl+Return", "Apply the selected files"),)),
    ("MediaFlo", (("Ctrl+,", "Open settings"),)),
)

TEMPLATE_FIELD_NAMES = (("Title", "{title}"), ("Year", "{year}"), ("Series", "{series}"), ("Season, two digits", "{season:02d}"),
                        ("Episode, two digits", "{episode:02d}"), ("Release tags", "{tags}"), ("Labels", "{labels}"))


class SettingsDialog(QDialog):
    def __init__(self, settings, appearance, options, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("MediaFlo settings"))
        self.resize(920, 700)
        self.setMinimumSize(720, 520)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = QFrame()
        side.setObjectName("settingsSide")
        side.setFixedWidth(200)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 18, 12, 12)
        heading = QLabel(tr("Settings"))
        heading.setObjectName("pageTitle")
        heading.setContentsMargins(8, 0, 0, 0)
        side_layout.addWidget(heading)
        side_layout.addSpacing(8)
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_layout.addWidget(self.nav, 1)
        outer.addWidget(side)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("settingsPages")
        self.tabs.tabBar().setVisible(False)
        self.tabs.setDocumentMode(True)
        right.addWidget(self.tabs, 1)
        outer.addLayout(right, 1)

        # Appearance
        theme = Card(tr("Theme"))
        self.appearance = QComboBox()
        for label, mode in (("Follow system", "system"), ("Light", "light"), ("Dark", "dark")):
            self.appearance.addItem(tr(label), mode)
        self.appearance.setCurrentIndex(self.appearance.findData(appearance))
        theme.add_row(tr("Theme"), self.appearance, tr("System follows your desktop theme. On Omarchy, MediaFlo also follows the active color palette."))
        self.interface_language = QComboBox()
        for label, value in ((tr("Follow the system"), "system"), ("English", "en"), ("Français", "fr")):
            self.interface_language.addItem(label, value)
        self.interface_language.setCurrentIndex(max(0, self.interface_language.findData(settings.value("appearance/language", "system", type=str))))
        theme.add_row(tr("Interface language"), self.interface_language, tr("Takes effect the next time MediaFlo opens."))
        appearance_page, _ = page(tr("Appearance"), tr("How MediaFlo looks."), theme)
        self.tabs.addTab(appearance_page, tr("Appearance"))

        # File list
        opening = Card(tr("When MediaFlo opens"))
        self.restore_queue = QCheckBox(tr("Restore the file list when MediaFlo starts"))
        self.restore_queue.setChecked(settings.value("session/restore_queue", True, type=bool))
        opening.add_row("", self.restore_queue, tr("Keeps files, matches, and edits between sessions. Moved or deleted files are dropped."))
        self.scan_folder = QLineEdit(settings.value("session/scan_folder", "", type=str))
        self.scan_folder.setPlaceholderText(tr("None (default)"))
        browse_scan = QPushButton(tr("Browse…"))
        browse_scan.clicked.connect(self.browse_scan_folder)
        scan_row = row_of(self.scan_folder, browse_scan, stretch=False)
        scan_row.layout().setStretch(0, 1)
        opening.add_row(tr("Scan on start"), scan_row, tr("Scanned with its subfolders each time MediaFlo opens; new videos are added to the list. Leave blank to skip."))
        finished = Card(tr("After applying"))
        self.remove_finished = QCheckBox(tr("Remove files from the list once they are applied without problems"))
        self.remove_finished.setChecked(settings.value("queue/remove_finished", True, type=bool))
        self.remove_finished.setToolTip(tr("Files with warnings or failures stay in the list. Undo adds files back."))
        finished.add_row("", self.remove_finished, tr("Files with warnings or failures stay in the list. Undo adds files back."))
        self.file_list_page, _ = page(tr("File list"), tr("What the list holds when MediaFlo opens, and after files are applied."), opening, finished)
        self.tabs.addTab(self.file_list_page, tr("File list"))

        # Save location
        location = Card(tr("Where files go"))
        self.output_directory = QLineEdit(settings.value("output/directory", "", type=str))
        self.output_directory.setPlaceholderText(tr("Original folder (default)"))
        browse_output = QPushButton(tr("Browse…"))
        browse_output.clicked.connect(self.browse_output_directory)
        folder_row = row_of(self.output_directory, browse_output, stretch=False)
        folder_row.layout().setStretch(0, 1)
        location.add_row(tr("Save location"), folder_row, tr("Leave blank to keep files where they are. Batch rename always stays in the original folder."))
        layout = appsettings.folder_layout(settings)
        folders = Card(tr("Folders in the save location"), tr("Each / starts a folder. Folders that do not exist yet are created."))
        self.movie_folders = QLineEdit(layout.movie)
        self.movie_folders.setPlaceholderText(tr("None: movies go straight into the save location"))
        folders.add_row(tr("Movies"), self.movie_folders)
        self.tv_folders = QLineEdit(layout.tv)
        self.tv_folders.setPlaceholderText(tr("None: episodes go straight into the save location"))
        self.tv_folders.setToolTip(tr("For show and season folders, use {v0}").format(v0=ORGANIZED_TV_FOLDERS))
        folders.add_row(tr("TV"), self.tv_folders, tr("Fields: {v0}. Empty brackets are left out, as in Show () for a show with no year.").format(
            v0=", ".join("{" + field + "}" for field in FOLDER_FIELDS)))
        self.collections = QPlainTextEdit("\n".join(layout.collections))
        self.collections.setAccessibleName(tr("Collections, one on each line"))
        self.collections.setPlaceholderText("Main\nKids\nAnime")
        self.collections.setFixedHeight(104)
        folders.add_row(tr("Collections"), self.collections, tr("One per line, filled in for {collection}; use / for a folder inside another. Choose one for selected files beside Move to under the list. A file already in a collection's folder stays in it; others go in the first."))
        layout_now = appsettings.folder_layout(settings)
        self.specials_folder = QComboBox()
        self.specials_folder.addItem(tr("A season folder, such as Season 00"), "season")
        self.specials_folder.addItem(tr("Specials"), "specials")
        self.specials_folder.setCurrentIndex(1 if layout_now.specials else 0)
        folders.add_row(tr("Specials go in"), self.specials_folder,
                        tr("Season 0 episodes, named S00E01. A file in a Specials folder is read as season 0."))
        self.existing_folders = QCheckBox(tr("Put shows and movies you already have in their existing folders"))
        self.existing_folders.setChecked(settings.value("output/existing_folders", True, type=bool))
        folders.add_row("", self.existing_folders, tr("A new episode of a show already in the save location goes in that show's folder and season folder, "
                                                      "and a movie that has a folder goes in it, wherever the templates would put them."))
        self.existing_collection = QCheckBox(tr("Choose the collection a show or movie you already have is in"))
        self.existing_collection.setChecked(settings.value("output/existing_collection", True, type=bool))
        folders.add_row("", self.existing_collection, tr("Into ▾ and the list show it once a file is matched. Choose another collection to move the file there instead."))
        self.library_worker = None
        reread = self.reread_button = QPushButton(tr("Read the library again"))
        reread.setToolTip(tr("Read the save location again now, to pick up shows and movies you added, moved, or renamed outside MediaFlo."))
        reread.clicked.connect(self.reread_library)
        self.library_status = hint(tr("MediaFlo remembers what is in the save location, adds the files it applies, and reads it again once a day."))
        library_row = QWidget()
        library_layout = QVBoxLayout(library_row)
        library_layout.setContentsMargins(0, 0, 0, 0)
        library_layout.setSpacing(6)
        library_layout.addWidget(row_of(reread))
        library_layout.addWidget(self.library_status)
        folders.add_row("", library_row)
        self.folder_example = QLabel()
        self.folder_example.setObjectName("example")
        self.folder_example.setWordWrap(True)
        self.folder_example.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        folders.add_row(tr("Example"), self.folder_example)
        for box in (self.movie_folders, self.tv_folders, self.collections, self.output_directory):
            box.textChanged.connect(self.update_folder_example)
        self.specials_folder.currentIndexChanged.connect(self.update_folder_example)
        writing = Card(tr("What is written"))
        self.write_in_place = QCheckBox(tr("Write tags without copying the video when possible"))
        self.write_in_place.setChecked(settings.value("output/write_in_place", True, type=bool))
        self.write_in_place.setToolTip(tr("Faster and needs no extra disk space. The changed part is backed up while writing; moving to another drive copies the file."))
        writing.add_row("", self.write_in_place, tr("Faster and needs no extra disk space. The changed part is backed up while writing."))
        self.keep_fast_start = QCheckBox(tr("Keep MP4s fast start"))
        self.keep_fast_start.setChecked(appsettings.keep_fast_start(settings))
        self.keep_fast_start.setToolTip(tr("Fast start MP4s have their index before the video, so they play while they download or stream."))
        writing.add_row("", self.keep_fast_start, tr("Fast start MP4s have their index first, so they play while they download or stream. "
                                                     "A file that is not fast start, or would stop being so, is written again in full; "
                                                     "otherwise tags are still written in place."))
        legend = QWidget()
        legend_rows = QGridLayout(legend)
        legend_rows.setContentsMargins(0, 0, 0, 0)
        legend_rows.setHorizontalSpacing(8)
        legend_rows.setVerticalSpacing(4)
        for row, (level, meaning) in enumerate((
                ("ready", tr("Fast start")),
                ("rename", tr("Becomes fast start when applied")),
                ("orange", tr("Will not be fast start, with this setting off")))):
            icon = QLabel()
            icon.setPixmap(bolt_pixmap(level, 20, self.devicePixelRatioF()))
            legend_rows.addWidget(icon, row, 0)
            legend_rows.addWidget(hint(meaning), row, 1)
        legend_rows.setColumnStretch(1, 1)
        writing.add_row(tr("In the file list"), legend, tr("Each MP4's new name shows one of these, once applied, for what the file is."))
        self.write_nfo = QCheckBox(tr("Write .nfo files for Kodi®, Plex, and Jellyfin"))
        self.write_nfo.setChecked(settings.value("output/write_nfo", False, type=bool))
        self.write_nfo.setToolTip(tr("Saves the title, plot, and ID in an XML file beside each video."))
        writing.add_row("", self.write_nfo, tr("A small XML file beside each video with its title, plot, and ID."))
        self.output_page, _ = page(tr("Save location"), tr("Where applied files go, and what is saved with them."), location, folders, writing)
        self.update_folder_example()
        self.tabs.addTab(self.output_page, tr("Save location"))

        # Automation
        chosen = automation.options(settings)
        auto = Card(tr("Automation"))
        self.automation_enabled = QCheckBox(tr("Apply new files in the watched folders on their own"))
        self.automation_enabled.setChecked(chosen.enabled)
        auto.add_row("", self.automation_enabled, tr("Off by default. While MediaFlo is open, it looks through the folders below at the interval you choose, "
                                                     "matches each new video, and applies the ones it is sure of to the save location. Each look that applies "
                                                     "files is one change in Undo. Files it is not sure of stay where they are."))
        self.automation_folders = QPlainTextEdit("\n".join(chosen.folders))
        self.automation_folders.setAccessibleName(tr("Folders to watch, one on each line"))
        # A generic example; ~ and %USERPROFILE% are filled in when the folders are read.
        self.automation_folders.setPlaceholderText("%USERPROFILE%\\Downloads" if sys.platform == "win32" else "~/Downloads")
        self.automation_folders.setFixedHeight(80)
        add_watched = QPushButton(tr("Add folder…"))
        add_watched.clicked.connect(self.add_watched_folder)
        auto.add_row(tr("Watch"), self.automation_folders, tr("One folder per line; subfolders are included."))
        auto.add_row("", row_of(add_watched))
        self.automation_interval = QSpinBox()
        self.automation_interval.setRange(1, 1440)
        self.automation_interval.setSuffix(tr(" min"))
        self.automation_interval.setValue(chosen.interval)
        auto.add_row(tr("Look every"), self.automation_interval)
        self.automation_settle = QSpinBox()
        self.automation_settle.setRange(0, 1440)
        self.automation_settle.setSuffix(tr(" min"))
        self.automation_settle.setValue(chosen.settle)
        auto.add_row(tr("Wait"), self.automation_settle, tr("A file changed more recently than this is left for the next look, so copies and downloads can finish."))
        background = Card(tr("In the background"))
        self.keep_in_tray = QCheckBox(tr("Keep MediaFlo running in the system tray when its window is closed"))
        self.keep_in_tray.setChecked(tray.keeps_running(settings))
        self.automation_login = QCheckBox(tr("Start MediaFlo when you log in"))
        self.automation_login.setChecked(autostart.enabled())
        if tray.available():
            tray_note = tr("Automation only works while MediaFlo is running, so turning it on turns this on too. Quit from its icon in the tray.")
            # Automation needs MediaFlo running, so turning it on keeps MediaFlo in the tray as well.
            self.automation_enabled.toggled.connect(lambda on: on and self.keep_in_tray.setChecked(True))
        else:
            tray_note = tr("This desktop shows no tray icons, so closing the window quits MediaFlo. On GNOME, the AppIndicator extension adds them.")
            self.keep_in_tray.setEnabled(False)
        background.add_row("", self.keep_in_tray, tray_note)
        background.add_row("", self.automation_login, tr("If MediaFlo keeps running in the tray, it starts as just its icon there; otherwise its window opens."))
        rules = Card(tr("What is applied on its own"))
        self.automation_movies = QCheckBox(tr("Movies"))
        self.automation_movies.setChecked(chosen.movies)
        self.automation_tv = QCheckBox(tr("TV episodes"))
        self.automation_tv.setChecked(chosen.tv)
        rules.add_row(tr("Kinds"), row_of(self.automation_movies, self.automation_tv))
        self.automation_similar = QCheckBox(tr("Also when the top match's title is only similar to the file's"))
        self.automation_similar.setChecked(chosen.similar_titles)
        rules.add_row(tr("Matches"), self.automation_similar, tr("Off, only a match with the same title is applied; others are left for you to check."))
        collections = appsettings.folder_layout(settings).collections
        self.automation_movie_collection = QComboBox()
        self.automation_tv_collection = QComboBox()
        for box, current in ((self.automation_movie_collection, chosen.movie_collection), (self.automation_tv_collection, chosen.tv_collection)):
            box.addItem(tr("The usual one"), "")
            for collection in collections:
                box.addItem(collection, collection)
            if current and box.findData(current) < 0:
                box.addItem(current, current)
            box.setCurrentIndex(max(0, box.findData(current)))
        rules.add_row(tr("Movies go in"), self.automation_movie_collection)
        rules.add_row(tr("TV goes in"), self.automation_tv_collection,
                      tr("A collection from Settings → Save location. The usual one is the first, or the one a file's folder is already in."))
        self.automation_movie_labels = QPlainTextEdit("\n".join(chosen.movie_labels))
        self.automation_tv_labels = QPlainTextEdit("\n".join(chosen.tv_labels))
        for box, name, sample, note in (
                (self.automation_movie_labels, tr("Movie labels"), "{quality}\n{plex_id}", ""),
                (self.automation_tv_labels, tr("TV labels"), "{quality}\n[{codec}]",
                 tr("Added to the name of each movie or episode applied on its own, as More ▾ → Labels does, one per line. "
                    "Use the labels from Settings → Filenames, such as {quality}, or write your own."))):
            box.setAccessibleName(tr("{v0}, one on each line").format(v0=name))
            box.setPlaceholderText(sample)
            box.setFixedHeight(64)
            insert = QPushButton(tr("Insert label ▾"))
            menu = QMenu(insert)
            menu.aboutToShow.connect(lambda menu=menu, box=box: self.fill_label_menu(menu, box))
            insert.setMenu(menu)
            rules.add_row(name, box)
            rules.add_row("", row_of(insert), note)
        self.automation_list_left = QCheckBox(tr("Add files it leaves alone to the file list"))
        self.automation_list_left.setChecked(chosen.list_left)
        rules.add_row("", self.automation_list_left, tr("Each one is added once. It is looked at again when it changes, or a day later."))
        where = Card(tr("Where files go"))
        where.add_wide(hint(tr("Files go to the save location, in the folders from Settings → Save location. If those are empty, "
                               "movies go in {v0} and TV in {v1}. Shows and movies you already have go in their existing folders and collections, as set there. Existing files are never replaced. Automation needs a save location.").format(
            v0=automation.DEFAULT_MOVIE_FOLDERS, v1=automation.DEFAULT_TV_FOLDERS)))
        self.automation_page, _ = page(tr("Automation"), tr("Apply new files in folders you choose without opening each one."), background, auto, rules, where)
        self.tabs.addTab(self.automation_page, tr("Automation"))

        # Filenames
        templates = Card(tr("Name templates"), tr("Fields in braces are filled in for each file. Leave a box empty to use the default."))
        self.movie_template = QLineEdit(settings.value("naming/movie_template", DEFAULT_TEMPLATES["movie"], type=str))
        self.tv_template = QLineEdit(settings.value("naming/tv_template", DEFAULT_TEMPLATES["tv"], type=str))
        self.movie_template.setPlaceholderText(DEFAULT_TEMPLATES["movie"])
        self.tv_template.setPlaceholderText(DEFAULT_TEMPLATES["tv"])
        templates.add_row(tr("Movies"), self.movie_template)
        templates.add_row(tr("TV episodes"), self.tv_template)
        self.template_example = QLabel()
        self.template_example.setObjectName("example")
        self.template_example.setWordWrap(True)
        self.template_example.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        templates.add_row(tr("Example"), self.template_example)
        field_menu = QMenu(self)
        for name, field in TEMPLATE_FIELD_NAMES:
            field_menu.addAction(tr(name) + "\t" + field, lambda field=field: self.insert_field(field))
        field_menu.addSeparator()
        for field, name in MEDIA_FIELD_NAMES.items():
            field_menu.addAction(tr(name) + "\t" + MEDIA_SAMPLES[field], lambda field=field: self.insert_field("{" + field + "}"))
        field_menu.addSeparator()
        for field, name in ID_FIELD_NAMES.items():
            field_menu.addAction(tr(name) + "\t" + ID_SAMPLES[field].strip(), lambda field=field: self.insert_field("{" + field + "}"))
        self.field_button = QPushButton(tr("Insert field ▾"))
        self.field_button.setToolTip(tr("Add a field to the template you were editing"))
        self.field_button.setMenu(field_menu)
        templates.add_row("", row_of(self.field_button), tr("{tags} and {labels} choose where release tags and labels go; without them, they follow the name."))
        self.template_target = self.movie_template
        for box in (self.movie_template, self.tv_template):
            box.installEventFilter(self)
            box.textChanged.connect(self.update_template_example)

        labels = Card(tr("Labels"), tr("Extra text for filenames. Turn them on for selected files with More ▾ → Labels."))
        self.labels = QPlainTextEdit(settings.value("filenames/labels", "\n".join(DEFAULT_LABELS), type=str))
        self.labels.setAccessibleName(tr("Labels, one on each line"))
        self.labels.setFixedHeight(104)
        labels.add_row(tr("Labels"), self.labels, tr("One per line. Labels starting with a letter or digit are joined with a dot (Dune (2021).4K); others are added as written."))
        detail_menu = QMenu(self)
        for field, name in MEDIA_FIELD_NAMES.items():
            detail_menu.addAction(tr(name) + "\t" + MEDIA_SAMPLES[field], lambda field=field: self.insert_detail(field))
        detail_menu.addSeparator()
        for field, name in ID_FIELD_NAMES.items():
            detail_menu.addAction(tr(name) + "\t" + ID_SAMPLES[field].strip(), lambda field=field: self.insert_detail(field))
        self.detail_button = QPushButton(tr("Insert detail ▾"))
        self.detail_button.setToolTip(tr("Insert a video detail, like resolution or audio language, into the label"))
        self.detail_button.setMenu(detail_menu)
        labels.add_row("", row_of(self.detail_button))
        self.detail_case = QComboBox()
        self.detail_case.setAccessibleName(tr("Case of details read from each video"))
        self.detail_case.addItem(tr("Details as usually written: H265, TrueHD, Opus"), False)
        self.detail_case.addItem(tr("Details in upper case: H265, TRUEHD, OPUS"), True)
        self.detail_case.setCurrentIndex(int(settings.value("filenames/upper_case_details", False, type=bool)))
        self.detail_case.currentIndexChanged.connect(self.update_template_example)
        labels.add_row(tr("Detail case"), self.detail_case)

        tags = Card(tr("Release tags"), tr("Tags such as 1080p, WEB-DL, or [H265] in the original name are always left out of searches."))
        self.keep_release_tags = QCheckBox(tr("Keep release tags such as 1080p, 4K, or pt1 in new filenames"))
        self.keep_release_tags.setChecked(settings.value("filenames/keep_tags", False, type=bool))
        tags.add_row("", self.keep_release_tags, tr("When off, new names follow your templates exactly."))
        self.tag_delimiters = QLineEdit(settings.value("filenames/tag_delimiters", DEFAULT_TAG_DELIMITERS, type=str))
        self.tag_delimiters.setMaximumWidth(240)
        tags.add_row(tr("Episode names end at"), self.tag_delimiters, tr("Separate with spaces. Hyphens need a space on each side and dots must sit between characters, so Spider-Man and Mr. Robot are safe. A resolution like 1080p always ends the name."))
        thumbnails = Card(tr("Episode thumbnails"), tr("JPG or PNG episode thumbnails listed on their own."))
        self.thumbnails = QComboBox()
        self.thumbnails.setAccessibleName(tr("How a thumbnail's new name ends"))
        self.thumbnails.addItem(tr("Keep -thumb when the image's name has it"), "keep")
        self.thumbnails.addItem(tr("Always end with -thumb, as Kodi names them"), "add")
        self.thumbnails.addItem(tr("Never add -thumb, as Plex names them"), "remove")
        self.thumbnails.setCurrentIndex(max(self.thumbnails.findData(settings.value("filenames/thumbnails", "keep", type=str)), 0))
        thumbnails.add_row(tr("-thumb"), self.thumbnails, tr("Applies to matched names and Batch rename."))
        self.filenames_page, _ = page(tr("Filenames"), tr("How new filenames are built after a file is matched."), templates, labels, tags, thumbnails)
        self.tabs.addTab(self.filenames_page, tr("Filenames"))
        self.update_template_example()

        # Subtitles
        renaming = Card(tr("Subtitle renaming"), tr("Subtitle files are renamed, not tagged. CC and SDH are normalized to .cc after the language code."))
        self.default_language = QLineEdit(options.default_language)
        self.default_language.setPlaceholderText(tr("None (require a language in each filename)"))
        self.default_language.setToolTip(tr("A code such as en or fr, for subtitles with no language in their name or text."))
        self.default_language.setMaximumWidth(320)
        renaming.add_row(tr("Default language"), self.default_language, tr("Used when neither a subtitle's name nor its text shows its language. Without it, that video is not applied. Each subtitle's card can also set it."))
        self.rename_standard = QCheckBox(tr("Rename regular subtitles"))
        self.rename_standard.setChecked(options.rename_standard)
        renaming.add_row("", self.rename_standard)
        self.rename_captions = QCheckBox(tr("Rename CC / SDH captions"))
        self.rename_captions.setChecked(options.rename_captions)
        renaming.add_row("", self.rename_captions)
        cleanup = Card(tr("Subtitle cleanup"), tr("More ▾ → Clean up subtitles fixes common problems in SRT files."))
        self.clean_on_apply = QCheckBox(tr("Clean up linked subtitles when applying"))
        self.clean_on_apply.setChecked(settings.value("subtitles/clean_on_apply", False, type=bool))
        cleanup.add_row("", self.clean_on_apply, tr("Uses the fixes last chosen in Fix common errors. Undo puts the subtitles back."))
        self.replacements = QPlainTextEdit(settings.value("subtitles/replacements", "", type=str))
        self.replacements.setAccessibleName(tr("Your replacements, one on each line"))
        self.replacements.setPlaceholderText("Kaylie -> Kaylee\nSerentiy -> Serenity")
        self.replacements.setFixedHeight(84)
        cleanup.add_row(tr("Replacements"), self.replacements, tr("One per line, as find -> replace. Used by the Your replacements fix; a word is only replaced as a whole word."))
        self.ignored_words = QPlainTextEdit(settings.value("subtitles/ignored_words", "", type=str))
        self.ignored_words.setAccessibleName(tr("Words spelling leaves alone, one on each line"))
        self.ignored_words.setPlaceholderText("Kaylee\nShiny")
        self.ignored_words.setFixedHeight(84)
        cleanup.add_row(tr("Leave alone"), self.ignored_words, tr("Words Fix spelling never changes, such as names. Right-click a spelling change in the preview to add one."))
        self.subtitle_page, _ = page(tr("Subtitles"), tr("How subtitles linked to each video are renamed with it."), renaming, cleanup)
        self.tabs.addTab(self.subtitle_page, tr("Subtitles"))

        # Artwork
        sidecars = Card(tr("Sidecar artwork"), tr("An existing image with the same name is replaced."))
        self.save_sidecar = QCheckBox(tr("Save artwork as an image file beside each video by default"))
        self.save_sidecar.setChecked(settings.value("artwork/save_sidecar", False, type=bool))
        sidecars.add_row("", self.save_sidecar, tr("Turns on Sidecar image on the Artwork tab when MediaFlo opens. You can still turn it off there."))
        self.warn_overwrite = QCheckBox(tr("Warn before overwriting existing artwork sidecars"))
        self.warn_overwrite.setChecked(settings.value("artwork/warn_overwrite", True, type=bool))
        sidecars.add_row("", self.warn_overwrite)
        # Artwork for media servers
        servers = Card(tr("For media servers"), tr("Images Plex, Jellyfin, and Kodi® read from beside your files, saved when files are applied."))
        chosen_posters = appsettings.poster_kinds(settings)
        self.poster_boxes = {"show": QCheckBox(tr("Save show posters")), "season": QCheckBox(tr("Save season posters"))}
        for key, box in self.poster_boxes.items():
            box.setChecked(key in chosen_posters)
            box.setToolTip(tr("Saved in the show folder when the TV folders name one or episodes are in Season folders. Existing posters are kept unless you pick one in the Artwork tab."))
        servers.add_row("", row_of(*self.poster_boxes.values()), tr("The show poster in the show folder, and each season's where the server chosen below looks for it. "
                                                                    "Existing posters are kept unless you pick one in the Artwork tab."))
        chosen_art = appsettings.art_kinds(settings)
        art_list = QWidget()
        art_rows = QVBoxLayout(art_list)
        art_rows.setContentsMargins(0, 0, 0, 0)
        art_rows.setSpacing(2)
        self.art_boxes = {}
        for kind in ART_KINDS:
            box = QCheckBox(tr("{v0}: {v1}.jpg, for {v2}").format(v0=kind.name, v1=kind.stem, v2=kind.servers) if kind.key != "logo"
                            else tr("{v0}: {v1}.png, for {v2}").format(v0=kind.name, v1=kind.stem, v2=kind.servers))
            box.setChecked(kind.key in chosen_art)
            box.setToolTip(kind.purpose)
            self.art_boxes[kind.key] = box
            art_rows.addWidget(box)
        self.art_naming = QComboBox()
        for standard in (*NAMING, "custom"):
            self.art_naming.addItem(naming_title(standard), standard)
        servers.add_row(tr("Name artwork for"), self.art_naming,
                        tr("The names each media server reads. They are also used by automation. Change a name below to use your own."))
        names_grid = QWidget()
        names_rows = QGridLayout(names_grid)
        names_rows.setContentsMargins(0, 0, 0, 0)
        names_rows.setHorizontalSpacing(8)
        names_rows.setVerticalSpacing(6)
        self.art_name_boxes = {}
        current_names = appsettings.art_names(settings)
        for row, key in enumerate(NAMING[DEFAULT_NAMING]):
            box = QLineEdit(current_names[key])
            box.setAccessibleName(tr("File name for {v0}").format(v0=kind_name(key)))
            names_rows.addWidget(QLabel(kind_name(key)), row, 0)
            names_rows.addWidget(box, row, 1)
            names_rows.addWidget(hint(".png" if key == "logo" else ".jpg"), row, 2)
            box.textEdited.connect(self.art_name_edited)
            self.art_name_boxes[key] = box
        names_rows.setColumnStretch(1, 1)
        servers.add_row(tr("File names"), names_grid,
                        tr("Without the extension. {season} or {season:02d} is the season number, and {season_folder} the episode's season folder; "
                           "a / puts the file in that folder, as in {season_folder}/poster. Movies sharing a folder get their file name in front."))
        self.art_naming.setCurrentIndex(self.art_naming.findData(appsettings.art_naming(settings)))
        self.art_naming.currentIndexChanged.connect(self.art_naming_chosen)
        servers.add_row(tr("Also save"), art_list, tr("Saved in the show folder, or the movie's folder, when files are applied, from the matched source. "
                                                      "A movie sharing its folder gets its file name in front, as in Dune (2021)-fanart.jpg. "
                                                      "Existing files are kept unless you pick one in the Artwork tab."))
        self.artwork_page, _ = page(tr("Artwork"), tr("How cover images are saved beside your videos, and the artwork media servers show."), sidecars, servers)
        self.tabs.addTab(self.artwork_page, tr("Artwork"))

        # Metadata
        sources = Card(tr("Metadata sources"), tr("All sources with a key are searched, plus TVmaze. The preferred one is listed first and wins ties."))
        sources.add_row(tr("Data from"), row_of(*(SourceLogo(source, height=16) for source in ("tmdb", "tvdb", "tvmaze"))),
                        tr("Not affiliated with, endorsed, certified, or otherwise approved by these services. See About for each one's credit."))
        self.metadata_source = QComboBox()
        for label, value in (("TMDB (movies and TV)", "tmdb"), ("TVmaze (TV only, no key needed)", "tvmaze"),
                             ("TheTVDB (movies and TV, needs a key)", "tvdb")):
            self.metadata_source.addItem(tr(label), value)
        self.metadata_source.setCurrentIndex(self.metadata_source.findData(settings.value("metadata/source", "tmdb", type=str)))
        sources.add_row(tr("Preferred source"), self.metadata_source)
        self.match_episodes = QComboBox()
        self.match_episodes.addItem(tr("Season and episode number"), "number")
        self.match_episodes.addItem(tr("Episode title (TMDB only)"), "title")
        self.match_episodes.setCurrentIndex(self.match_episodes.findData(settings.value("metadata/match_episodes", "number", type=str)))
        sources.add_row(tr("Match episodes by"), self.match_episodes, tr("TMDB can also find an episode from its title; the others match by season and episode number."))
        self.episode_order_kind = QComboBox()
        for value, name in ORDER_KINDS.items():
            self.episode_order_kind.addItem(tr(name), value)
        self.episode_order_kind.setCurrentIndex(max(self.episode_order_kind.findData(appsettings.episode_order_kind(settings)), 0))
        sources.add_row(tr("TV episode order"), self.episode_order_kind,
                        tr("For files numbered in a DVD or absolute order. Each show uses its own order of that kind; a show without one uses its usual order, and its files are marked to check. A show's own choice in the Match window or More ▾ → Episode order is kept for it."))
        languages = Card(tr("Languages"))
        self.metadata_language = QComboBox()
        for code, name in LANGUAGES:
            self.metadata_language.addItem(tr(name), code)
        self.metadata_language.setCurrentIndex(max(0, self.metadata_language.findData(settings.value("metadata/language", "en", type=str))))
        languages.add_row(tr("Titles and episode details"), self.metadata_language)
        self.metadata_country = QComboBox()
        for code, name in COUNTRIES:
            self.metadata_country.addItem(tr(name), code)
        self.metadata_country.setCurrentIndex(max(0, self.metadata_country.findData(settings.value("metadata/country", "US", type=str))))
        languages.add_row(tr("Country"), self.metadata_country, tr("Country affects TMDB only; TVmaze and TheTVDB do not offer languages or countries."))
        self.artwork_language = QComboBox()
        self.artwork_language.addItem(tr("Any language"), "")
        self.artwork_language.addItem(tr("Textless (no words)"), TEXTLESS)
        for code, name in LANGUAGES:
            self.artwork_language.addItem(tr(name), code)
        self.artwork_language.setCurrentIndex(max(0, self.artwork_language.findData(settings.value("artwork/language", "en", type=str))))
        languages.add_row(tr("Artwork"), self.artwork_language,
                          tr("Prefers this language, then images without text, then the rest; the largest wins within each. "
                             "Textless prefers images without words; Any language prefers ones with words, in any language. "
                             "Square art is cut from a poster without words when there is one, whatever this says."))
        keys = Card(tr("API keys"), tr("Keys are stored in the {v0}.").format(v0=keystore.storage_name()))
        self.tmdb_key = QLineEdit(keystore.load_key(settings))
        self.tmdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tmdb_key.setPlaceholderText(tr("Enter your TMDB API key"))
        self.tmdb_key.setAccessibleName(tr("TMDB API key"))
        keys.add_row(SourceLogo("tmdb", height=18), self.tmdb_key, tr("Use your API key, not the API Read Access Token."))
        self.tvdb_key = QLineEdit(keystore.load_key(settings, "tvdb"))
        self.tvdb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.tvdb_key.setPlaceholderText(tr("Enter your TheTVDB API key"))
        self.tvdb_key.setAccessibleName(tr("TheTVDB API key"))
        keys.add_row(SourceLogo("tvdb", height=18), self.tvdb_key, tr("Create a project key at thetvdb.com."))
        metadata_page, _ = page(tr("Metadata"), tr("Where titles, episode details, and artwork come from."), sources, languages, keys)
        self.tabs.addTab(metadata_page, tr("Metadata"))
        undo = Card(tr("Retention"), tr("Applied changes and renames can be undone until they are removed from this history."))
        self.undo_limit = QComboBox()
        self.undo_limit.setAccessibleName(tr("How Undo history is limited"))
        for label, kind in ((tr("For a number of days"), "days"), (tr("A number of changes"), "count"), (tr("Up to a storage size"), "size")):
            self.undo_limit.addItem(label, kind)
        self.undo_values = {kind: settings.value(f"undo/{kind}", default, type=int) for kind, default in UNDO_LIMITS.items()}
        self.undo_value = QSpinBox()
        self.undo_value.setAccessibleName(tr("Undo history limit"))
        kind = settings.value("undo/limit", "days", type=str)
        self.undo_limit.setCurrentIndex(max(self.undo_limit.findData(kind), 0))
        self.undo_limit.currentIndexChanged.connect(self.undo_limit_changed)
        self.undo_value.valueChanged.connect(lambda value: self.undo_values.__setitem__(self.undo_limit.currentData(), value))
        self.undo_limit_changed()
        history = getattr(parent, "history", None)
        used = ""
        if history is not None:
            try:
                changes, size = history.storage()
                used = " " + plural(changes, "It holds {v0} change now, using {v1}.", "It holds {v0} changes now, using {v1}.").format(
                    v0=changes, v1=QLocale(current_language()).formattedDataSize(size, 1, QLocale.DataSizeFormat.DataSizeTraditionalFormat))
            except (OSError, ValueError):
                used = ""
        undo.add_row(tr("Keep changes"), row_of(self.undo_limit, self.undo_value),
                     tr("The most recent change is always kept. Older ones are removed when the limit is reached.") + used)
        self.undo_page, _ = page(tr("Undo history"), tr("How long the changes you can undo are kept."), undo)
        self.tabs.addTab(self.undo_page, tr("Undo history"))

        # Keyboard shortcuts
        shortcut_cards = []
        for group, shortcuts in KEYBOARD_SHORTCUTS:
            card = Card(tr(group), label_width=130)
            for key, action in shortcuts:
                keycap = QLabel(QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText))
                keycap.setObjectName("keycap")
                keycap.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                card.grid.addWidget(keycap, card.next_row, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                card.grid.addWidget(QLabel(tr(action)), card.next_row, 1)
                card.next_row += 1
            shortcut_cards.append(card)
        self.shortcuts_page, _ = page(tr("Keyboard shortcuts"), tr("Shortcuts work anywhere in the main window; Ctrl+A and Delete work in the file list."), *shortcut_cards)
        self.tabs.addTab(self.shortcuts_page, tr("Keyboard shortcuts"))

        # About
        # MediaFlo's logo beside its name and the update options. It stays the most prominent logo on this page, as
        # TMDB's terms ask of its own.
        about = Card(label_width=0)
        self.check_updates_on_start = QCheckBox(tr("Check for updates when MediaFlo starts"))
        self.check_updates_on_start.setChecked(settings.value("updates/check_on_start", True, type=bool))
        check_now = QPushButton(tr("Check for updates now"))
        check_now.setToolTip(tr("Look for a newer MediaFlo release on GitHub."))
        check_now.clicked.connect(lambda: self.parent().start_update_check(manual=True) if hasattr(self.parent(), "start_update_check") else None)
        name = QLabel(tr("MediaFlo {v0}").format(v0=__version__))
        name.setObjectName("cardTitle")
        license_note = hint(tr("Free and open-source software under the {v0}.").format(
            v0=f"<a href='https://github.com/mjtappert/MediaFlo/blob/main/LICENSE'>{html.escape(tr('MIT License'))}</a>"))
        license_note.setTextFormat(Qt.TextFormat.RichText)
        license_note.setOpenExternalLinks(True)
        details = QVBoxLayout()
        details.setSpacing(8)
        details.addWidget(name)
        details.addWidget(license_note)
        details.addWidget(wrapping_switch(self.check_updates_on_start))
        details.addWidget(row_of(check_now))
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(16)
        header_layout.addWidget(app_logo(), 0, Qt.AlignmentFlag.AlignTop)
        header_layout.addLayout(details, 1)
        about.add_wide(header)
        notes = QTextEdit()
        notes.setReadOnly(True)
        notes.setMinimumHeight(180)
        notes.setMarkdown(release_notes())
        tools = self.tools_card()
        whats_new = Card(tr("What's new"), label_width=0)
        whats_new.add_wide(notes)
        credits = Card(tr("Credits and disclaimer"), label_width=0)
        attribution = QLabel(attribution_html())
        attribution.setObjectName("attribution")
        attribution.setWordWrap(True)
        attribution.setTextFormat(Qt.TextFormat.RichText)
        attribution.setOpenExternalLinks(True)
        attribution.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        credits.add_wide(attribution)
        disclaimer = QLabel(disclaimer_text())
        disclaimer.setObjectName("attribution")
        disclaimer.setWordWrap(True)
        disclaimer.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        credits.add_wide(disclaimer)
        about_page, _ = page(tr("About"), "", about, source_credits_card(), tools, whats_new, credits)
        self.tabs.addTab(about_page, tr("About"))

        # Each entry is as tall as its text plus the padding the theme gives it, so entries never overlap.
        row_height = self.nav.fontMetrics().height() + 22
        for index in range(self.tabs.count()):
            entry = QListWidgetItem(self.tabs.tabText(index))
            entry.setSizeHint(QSize(0, row_height))
            self.nav.addItem(entry)
        self.nav.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.nav.setCurrentRow)
        self.nav.setCurrentRow(0)

        bar = QFrame()
        bar.setObjectName("dialogBar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(26, 10, 26, 12)
        saving_note = hint(tr("Changes apply when you save."))
        saving_note.setWordWrap(False)
        bar_layout.addWidget(saving_note)
        bar_layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bar_layout.addWidget(buttons)
        right.addWidget(bar)

    @staticmethod
    def tools_card():
        """The programs MediaFlo runs, whether it can find each one, and what is missing without it."""
        card = Card(tr("Tools"), tr("Programs MediaFlo runs to read and write your videos."), label_width=110)
        vendor = Path(__file__).parent / "vendor"
        for name, location, flag, use, missing in (
                ("FFprobe", ffprobe_executable(), "-version", tr("Reads each video's tracks, resolution, codecs, and languages."),
                 tr("Media properties, track comparison, and video-detail labels won't work. Restore MediaFlo's files or install FFmpeg.")),
                ("FFmpeg", ffmpeg_executable(), "-version", tr("Takes frames from videos for Grab frame."),
                 tr("Grab frame is unavailable. Restore MediaFlo's files or install FFmpeg.")),
                ("MKVToolNix", mkv_tool("mkvpropedit"), "--version", tr("Writes tags and cover art into MKV files in place, without remuxing them."),
                 tr("MKV files are renamed and moved, but their tags and cover art are not written. Install MKVToolNix (the mkvtoolnix package on Linux, mkvtoolnix.download on Windows), then reopen MediaFlo."))):
            if location and Path(location).is_relative_to(vendor):
                level, state = "ready", tr("Included with MediaFlo")
            elif location:
                level, state = "ready", tr("Found at {v0}").format(v0=location)
            else:
                level, state = "red", tr("Not installed")
            version, build = tool_version(location, flag)
            details = ""
            if version:
                details = " · " + html.escape(tr("version {v0}").format(v0=version))
                if build.lstrip("nv") != version:
                    details += f" ({html.escape(build)})"
            status = QLabel(f"<span style='color: {tint(level, 1)}'>●</span> <b>{html.escape(state)}</b>{details}")
            status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            status.setWordWrap(True)
            card.add_row(name, status, use if location else use + " " + missing)
        return card

    def eventFilter(self, watched, event):
        # Insert field adds to whichever template box was used last.
        if event.type() == QEvent.Type.FocusIn and watched in (self.movie_template, self.tv_template):
            self.template_target = watched
        return super().eventFilter(watched, event)

    def insert_field(self, field):
        self.template_target.insert(field)
        self.template_target.setFocus()

    def folder_layout(self):
        return FolderLayout(self.movie_folders.text().strip(), self.tv_folders.text().strip(),
                            tuple(parse_labels(self.collections.toPlainText())), None, self.specials_folder.currentData() == "specials")

    def update_folder_example(self, *_args):
        """Show where a sample movie and episode would go, or why the folder templates cannot be used."""
        layout = self.folder_layout()
        problem = folder_template_error(layout.movie) or folder_template_error(layout.tv)
        root = Path(self.output_directory.text().strip() or tr("Save location"))
        movie = Item(path=Path("Dune.2021.mkv"), filename="Dune (2021).mkv", values={"title": "Dune", "date": "2021-10-22"})
        episode = Item(path=Path("Show.S01E02.mkv"), kind="tv", season=1, episode=2, filename="3 Body Problem - S01E02 - Red Coast.mkv",
                       values={"title": "Red Coast", "series": "3 Body Problem", "series_year": "2024"})
        try:
            text = "⚠ " + problem if problem else "\n".join(str(output_path(sample, root, layout)) for sample in (movie, episode))
        except ValueError as error:
            problem, text = True, "⚠ " + str(error)
        self.folder_example.setText(text)
        self.folder_example.setProperty("problem", bool(problem))
        self.folder_example.style().unpolish(self.folder_example)
        self.folder_example.style().polish(self.folder_example)

    def update_template_example(self, *_args):
        """Show what the templates make of a sample movie and episode, or why they cannot be used."""
        templates = {"movie": self.movie_template.text().strip() or DEFAULT_TEMPLATES["movie"],
                     "tv": self.tv_template.text().strip() or DEFAULT_TEMPLATES["tv"]}
        problem = template_error(templates["movie"], "movie") or template_error(templates["tv"], "tv")
        if problem:
            self.template_example.setText("⚠ " + problem)
            self.template_example.setProperty("problem", True)
        else:
            upper = bool(self.detail_case.currentData()) if hasattr(self, "detail_case") else False
            movie = Item(path=Path("Dune.2021.mkv"), kind="movie", values={"title": "Dune", "date": "2021-10-22"}, media=dict(MEDIA_SAMPLES),
                         matched=True, tmdb_id=438631, match_source="tmdb")
            episode = Item(path=Path("Show.S01E02.mkv"), kind="tv", season=1, episode=2, media=dict(MEDIA_SAMPLES),
                           matched=True, tmdb_id=108545, match_source="tmdb",
                           values={"title": "Red Coast", "series": "3 Body Problem", "series_year": "2024"})
            try:
                names = [proposed_filename(sample, False, templates, upper) for sample in (movie, episode)]
                self.template_example.setText("\n".join(names))
                self.template_example.setProperty("problem", False)
            except ValueError as error:
                self.template_example.setText("⚠ " + str(error))
                self.template_example.setProperty("problem", True)
        self.template_example.style().unpolish(self.template_example)
        self.template_example.style().polish(self.template_example)

    def insert_detail(self, field):
        self.labels.insertPlainText("{" + field + "}")
        self.labels.setFocus()

    def accept(self):
        directory = self.output_directory.text().strip()
        if directory and (not Path(directory).is_absolute() or not Path(directory).is_dir()):
            self.tabs.setCurrentWidget(self.output_page)
            self.output_directory.setFocus()
            QMessageBox.warning(self, tr("Invalid save location"), tr("Choose an existing folder by its full path."))
            return
        for box in (self.movie_folders, self.tv_folders):
            problem = folder_template_error(box.text().strip())
            if problem:
                self.tabs.setCurrentWidget(self.output_page)
                box.setFocus()
                QMessageBox.warning(self, tr("Invalid folder template"), problem)
                return
        folder = self.scan_folder.text().strip()
        if folder and (not Path(folder).is_absolute() or not Path(folder).is_dir()):
            self.tabs.setCurrentWidget(self.file_list_page)
            self.scan_folder.setFocus()
            QMessageBox.warning(self, tr("Invalid folder to scan"), tr("Choose an existing folder by its full path, or leave it blank."))
            return
        value = self.default_language.text().strip()
        if value and not subtitle_language(value):
            self.tabs.setCurrentWidget(self.subtitle_page)
            self.default_language.setFocus()
            QMessageBox.warning(self, tr("Invalid language"), tr("Enter a two- or three-letter language code, such as en or fr, or leave it blank."))
            return
        for box, kind in ((self.movie_template, "movie"), (self.tv_template, "tv")):
            template = box.text().strip() or DEFAULT_TEMPLATES[kind]
            problem = template_error(template, kind)
            if problem:
                self.tabs.setCurrentWidget(self.filenames_page)
                box.setFocus()
                QMessageBox.warning(self, tr("Invalid name template"), problem)
                return
        problem = next(filter(None, map(label_error, parse_labels(self.labels.toPlainText()))), "")
        if problem:
            self.tabs.setCurrentWidget(self.filenames_page)
            self.labels.setFocus()
            QMessageBox.warning(self, tr("Invalid label"), problem)
            return
        for key, box in self.art_name_boxes.items():
            problem = name_template_error(box.text())
            if problem:
                self.tabs.setCurrentWidget(self.artwork_page)
                box.setFocus()
                QMessageBox.warning(self, tr("Invalid artwork name"), f"{kind_name(key)}: {problem}")
                return
        for box in (self.automation_movie_labels, self.automation_tv_labels):
            problem = next(filter(None, map(label_error, parse_labels(box.toPlainText()))), "")
            if problem:
                self.tabs.setCurrentWidget(self.automation_page)
                box.setFocus()
                QMessageBox.warning(self, tr("Invalid label"), problem)
                return
        super().accept()

    def browse_output_directory(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Choose save location"), self.output_directory.text().strip())
        if directory:
            self.output_directory.setText(directory)

    def reread_library(self):
        """Read the save location's shows and movies again in the background, saying how far it has got; while it
        reads, the button stops it."""
        if self.library_worker is not None:
            self.library_worker.cancel()
            self.reread_button.setEnabled(False)
            return
        text = self.output_directory.text().strip()
        root = Path(text)
        if not text:
            self.library_status.setText(tr("Choose a save location first."))
            return
        problem = save_location_problem(root)
        if problem:
            self.library_status.setText(problem)
            return
        self.library_worker = Worker(lambda control: library.refresh(root, control), reports_progress=True)
        self.library_worker.signals.detail.connect(self.library_progress)
        self.library_worker.signals.finished.connect(self.library_read)
        self.library_worker.signals.failed.connect(lambda message: self.library_read(None, message))
        self.reread_button.setText(tr("Stop reading"))
        self.library_status.setText(tr("Reading the library…"))
        self.library_worker.start()

    def library_progress(self, detail):
        found = tr("{v0} and {v1} so far").format(v0=plural(detail["shows"], "{v0} show", "{v0} shows").format(v0=detail["shows"]),
                                                  v1=plural(detail["movies"], "{v0} movie", "{v0} movies").format(v0=detail["movies"]))
        self.library_status.setText(tr("Reading the library… {v0} folders, {v1}. Now in {v2}").format(
            v0=detail["folders"], v1=found, v2=detail["folder"] or "."))

    def library_read(self, index, problem=""):
        self.library_worker = None
        self.reread_button.setText(tr("Read the library again"))
        self.reread_button.setEnabled(True)
        if problem:
            self.library_status.setText(tr("The library could not be read: {v0}").format(v0=problem))
        elif index is None:
            self.library_status.setText(tr("Stopped. What MediaFlo knew about the library before is kept."))
        else:
            shows, movies = index.counts()
            self.library_status.setText(tr("Found {v0} and {v1} in the save location.").format(
                v0=plural(shows, "{v0} show", "{v0} shows").format(v0=shows), v1=plural(movies, "{v0} movie", "{v0} movies").format(v0=movies)))

    def done(self, result):
        # Closing Settings stops a library read still running.
        if getattr(self, "library_worker", None) is not None:
            self.library_worker.cancel()
        super().done(result)

    def add_watched_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Choose a folder to watch"), str(Path.home()))
        if directory:
            folders = [line.strip() for line in self.automation_folders.toPlainText().splitlines() if line.strip()]
            if directory not in folders:
                self.automation_folders.setPlainText("\n".join(folders + [directory]))

    def fill_label_menu(self, menu, box):
        """The labels from Settings → Filenames, to add to an automation label list."""
        menu.clear()
        labels = parse_labels(self.labels.toPlainText()) if hasattr(self, "labels") else []
        for label in labels:
            menu.addAction(label.replace("&", "&&"), lambda label=label: box.setPlainText(
                "\n".join(parse_labels(box.toPlainText() + "\n" + label))))
        if not labels:
            menu.addAction(tr("No labels yet: add them in Settings → Filenames")).setEnabled(False)

    def art_naming_chosen(self, *_args):
        """Fill in the chosen server's names; Custom keeps the names as they are."""
        standard = self.art_naming.currentData()
        if standard in NAMING:
            for key, box in self.art_name_boxes.items():
                box.setText(NAMING[standard][key])

    def art_name_edited(self, *_args):
        """A name typed in makes the names your own, unless they are a server's after all."""
        names = {key: box.text().strip() for key, box in self.art_name_boxes.items()}
        standard = next((standard for standard, given in NAMING.items() if given == names), "custom")
        self.art_naming.blockSignals(True)
        self.art_naming.setCurrentIndex(self.art_naming.findData(standard))
        self.art_naming.blockSignals(False)

    def art_names(self):
        return {key: box.text().strip() for key, box in self.art_name_boxes.items()}

    def poster_kinds(self):
        return tuple(key for key, box in self.poster_boxes.items() if box.isChecked())

    def art_kinds(self):
        return tuple(key for key, box in self.art_boxes.items() if box.isChecked())

    def automation_options(self):
        return automation.Options(
            enabled=self.automation_enabled.isChecked(),
            folders=tuple(line.strip() for line in self.automation_folders.toPlainText().splitlines() if line.strip()),
            interval=self.automation_interval.value(), settle=self.automation_settle.value(),
            similar_titles=self.automation_similar.isChecked(), movies=self.automation_movies.isChecked(), tv=self.automation_tv.isChecked(),
            movie_collection=self.automation_movie_collection.currentData() or "", tv_collection=self.automation_tv_collection.currentData() or "",
            list_left=self.automation_list_left.isChecked(),
            movie_labels=tuple(parse_labels(self.automation_movie_labels.toPlainText())),
            tv_labels=tuple(parse_labels(self.automation_tv_labels.toPlainText())))

    def browse_scan_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Choose folder to scan on start"), self.scan_folder.text().strip())
        if directory:
            self.scan_folder.setText(directory)

    def undo_limit_changed(self, *_args):
        """Show the limit for the chosen kind, with its own range and unit; each kind keeps its own value."""
        kind = self.undo_limit.currentData()
        ranges = {"days": (1, 3650, tr(" days")), "count": (1, 10000, tr(" changes")), "size": (10, 1024 * 1024, tr(" MB"))}
        low, high, suffix = ranges[kind]
        self.undo_value.blockSignals(True)
        self.undo_value.setRange(low, high)
        self.undo_value.setSuffix(suffix)
        self.undo_value.setValue(min(max(self.undo_values[kind], low), high))
        self.undo_value.blockSignals(False)

    def undo_retention(self):
        return Retention(self.undo_limit.currentData(), self.undo_value.value())

    def options(self):
        return SubtitleOptions(subtitle_language(self.default_language.text()),
                               self.rename_standard.isChecked(), self.rename_captions.isChecked(), self.thumbnails.currentData())


CONFIDENCE_LABELS = {"exact": "Exact title", "close": "Similar title", "weak": "Different title"}
CONFIDENCE_REASONS = {
    "exact": "The title matches the filename.",
    "close": "The title is similar to the filename. Check it before applying.",
    "weak": "The title differs from the filename. Check it before applying.",
}


CONFIDENCE_LEVELS = {"exact": "ready", "close": "orange", "weak": "red"}
CONFIDENCE_SHORT = {"exact": "Exact", "close": "Similar", "weak": "Different"}


def confidence_label(confidence):
    return tr(CONFIDENCE_LABELS[confidence])


def confidence_reason(confidence):
    return tr(CONFIDENCE_REASONS[confidence])


class MatchReviewDialog(QDialog):
    """Pick a match for each file from every available source; nothing is downloaded until the choices are accepted."""

    def __init__(self, rows, keys, parent=None, languages=("en", "en", "US"), remembered=None, kind="aired"):
        super().__init__(parent)
        self.setWindowTitle(tr("Choose matches"))
        self.languages = languages
        # Episode orders: the one kept for each show, the kind asked for across the window, each show's orders once
        # looked up, and the orders picked for single shows here.
        self.remembered = dict(remembered or {})
        self.kind = kind
        self.show_orders = {}
        self.order_requests = set()
        self.picked = {}
        self.resize(1040, 660)
        self.rows = [(item, list(candidates)) for item, candidates in rows]
        self.keys = dict(keys)
        self.choices = [candidates[0] if candidates else None for _, candidates in self.rows]
        self.pixmaps = {}
        self.requested = set()
        self.alive = True
        sources = ", ".join(SOURCE_NAMES[source] for source in self.keys)
        layout, bar = dialog_shell(self, plural(len(self.rows), "Choose matches for {v0} file", "Choose matches for {v0} files").format(v0=len(self.rows)),
                                   tr("Results from {v0}. Pick one for each file, or leave it as is. Nothing is written until you apply.").format(v0=sources))
        body = QHBoxLayout()
        body.setSpacing(14)
        left = QVBoxLayout()
        self.files_title = QLabel()
        self.files_title.setObjectName("cardTitle")
        left.addWidget(self.files_title)
        self.files = QListWidget()
        self.files.setObjectName("matchFiles")
        self.files.setItemDelegate(QueueDelegate(self.files))
        self.files.setMinimumWidth(280)
        left.addWidget(self.files, 1)
        body.addLayout(left, 4)
        middle = QVBoxLayout()
        self.results_title = QLabel()
        self.results_title.setObjectName("cardTitle")
        self.results_title.setTextFormat(Qt.TextFormat.PlainText)
        middle.addWidget(self.results_title)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Search another title for this file…"))
        self.search_edit.returnPressed.connect(self.search_title)
        self.search_button = QPushButton(tr("Search"))
        self.search_button.clicked.connect(self.search_title)
        search_row = row_of(self.search_edit, self.search_button, stretch=False)
        search_row.layout().setStretch(0, 1)
        middle.addWidget(search_row)
        self.candidates = QListWidget()
        self.candidates.setObjectName("matchCandidates")
        self.candidates.setItemDelegate(QueueDelegate(self.candidates))
        self.candidates.setIconSize(QSize(40, 60))
        middle.addWidget(self.candidates, 1)
        body.addLayout(middle, 6)
        detail = QVBoxLayout()
        detail.setContentsMargins(0, 0, 0, 0)
        detail.setSpacing(8)
        selected_title = QLabel(tr("Selected"))
        selected_title.setObjectName("cardTitle")
        detail.addWidget(selected_title)
        self.detail_reason = banner_label()
        detail.addWidget(self.detail_reason)
        card = Card(label_width=0)
        self.poster = QLabel(tr("No poster"))
        self.poster.setObjectName("artworkPreview")
        self.poster.setFixedSize(150, 225)
        self.poster.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.add_wide(self.poster)
        self.detail_title = QLabel()
        self.detail_title.setObjectName("cardTitle")
        self.detail_title.setWordWrap(True)
        card.add_wide(self.detail_title)
        self.detail_meta = hint("")
        card.add_wide(self.detail_meta)
        # The source's logo, linking to the result on its website, credits where the details come from.
        self.detail_source = SourceLogo(height=14)
        card.add_wide(row_of(hint(tr("Data from")), self.detail_source))
        # Which of the show's orders its files are numbered in; it starts from the kind chosen below.
        self.order_box = QComboBox()
        self.order_box.setAccessibleName(tr("Episode order"))
        self.order_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.order_box.setMinimumContentsLength(12)
        self.order_box.activated.connect(self.order_picked)
        # The label sits above the list, since this panel is narrow.
        self.order_row = QWidget()
        order_layout = QVBoxLayout(self.order_row)
        order_layout.setContentsMargins(0, 0, 0, 0)
        order_layout.setSpacing(4)
        order_layout.addWidget(hint(tr("Episode order")))
        order_layout.addWidget(self.order_box)
        card.add_wide(self.order_row)
        self.order_note = hint("")
        card.add_wide(self.order_note)
        self.overview = hint("")
        self.overview.setAlignment(Qt.AlignmentFlag.AlignTop)
        overview_scroll = QScrollArea()
        overview_scroll.setWidgetResizable(True)
        overview_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        overview_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        overview_scroll.setWidget(self.overview)
        overview_scroll.setMinimumHeight(110)
        overview_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        card.add_wide(overview_scroll)
        detail.addWidget(card)
        detail.addStretch()
        detail_holder = QWidget()
        detail_holder.setLayout(detail)
        detail_holder.setFixedWidth(300)
        body.addWidget(detail_holder)
        layout.addLayout(body, 1)
        top = QPushButton(tr("Use top suggestions"))
        top.setToolTip(tr("Choose the first suggestion for every file that has one."))
        top.clicked.connect(self.use_top_suggestions)
        leave = QPushButton(tr("Leave all unchanged"))
        leave.clicked.connect(self.leave_all_unchanged)
        bar.addWidget(top)
        bar.addWidget(leave)
        bar.addStretch()
        self.kind_box = QComboBox()
        self.kind_box.setAccessibleName(tr("TV episode order"))
        self.kind_box.setToolTip(tr("The order TV files in this window are numbered in. Each show uses its own order of this kind; pick a show's order under Selected to change just that show."))
        for value, name in ORDER_KINDS.items():
            self.kind_box.addItem(tr(name), value)
        self.kind_box.setCurrentIndex(max(self.kind_box.findData(kind), 0))
        self.kind_box.currentIndexChanged.connect(self.kind_changed)
        bar.addWidget(hint(tr("TV episode order")))
        bar.addWidget(self.kind_box)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        bar.addWidget(self.buttons)
        for row in range(len(self.rows)):
            self.files.addItem(QListWidgetItem())
            self.files.item(row).setSizeHint(QSize(0, 56))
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
        item, candidates = self.rows[row]
        choice = self.choices[row]
        entry = self.files.item(row)
        entry.setText(item.path.name)
        entry.setToolTip(self.file_label(row))
        if choice is not None:
            entry.setData(DETAIL_ROLE, tr("→ {v0} ({v1}) · {v2}").format(v0=choice.title, v1=choice.year or tr("year unknown"), v2=SOURCE_NAMES[choice.source]))
            entry.setData(PILL_ROLE, (CONFIDENCE_LEVELS[choice.confidence], tr(CONFIDENCE_SHORT[choice.confidence])))
        else:
            entry.setData(DETAIL_ROLE, tr("Left unchanged") if candidates else tr("No result · left unchanged"))
            entry.setData(PILL_ROLE, ("muted", tr("None")))
        matched = sum(choice is not None for choice in self.choices)
        self.files_title.setText(tr("Files · {v0} of {v1} will be matched").format(v0=matched, v1=len(self.rows)))

    def show_candidates(self, row):
        self.candidates.blockSignals(True)
        self.candidates.clear()
        if 0 <= row < len(self.rows):
            _, candidates = self.rows[row]
            self.results_title.setText(tr("Results for {v0}").format(v0=self.rows[row][0].path.name))
            leave = QListWidgetItem(tr("Leave unchanged"))
            leave.setData(Qt.ItemDataRole.UserRole, None)
            leave.setData(DETAIL_ROLE, tr("Keep this file's current name and tags"))
            leave.setSizeHint(QSize(0, 52))
            self.candidates.addItem(leave)
            for candidate in candidates:
                entry = QListWidgetItem(tr("{v0} · {v1}").format(v0=candidate.title, v1=candidate.year or tr("year unknown")))
                font = entry.font()
                font.setBold(True)
                entry.setFont(font)
                overview = " ".join((candidate.result.get("overview") or "").split())
                entry.setData(DETAIL_ROLE, f"{SOURCE_NAMES[candidate.source]} {candidate.result.get('id')}" + (f"\n{overview}" if overview else ""))
                entry.setData(PILL_ROLE, (CONFIDENCE_LEVELS[candidate.confidence], confidence_label(candidate.confidence)))
                entry.setToolTip(candidate.result.get("overview") or "No overview available.")
                poster = candidate.result.get("poster_path")
                key = (candidate.source, poster) if poster else None
                entry.setData(Qt.ItemDataRole.UserRole, key)
                entry.setSizeHint(QSize(0, 76))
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
            self.detail_source.set_source("")
            self.show_orders_for(-1)
            set_banner(self.detail_reason, "muted", tr("Left unchanged"), tr("Search for another title above.") if 0 <= row < len(self.rows) and not self.rows[row][1]
                       else tr("This file will be left unchanged."))
            self.overview.setText("")
            return
        self.detail_title.setText(choice.title)
        self.detail_meta.setText(tr("{v0} · {v1} {v2}").format(v0=choice.year or 'Year unknown', v1=SOURCE_NAMES[choice.source], v2=choice.result.get('id')))
        kind = "tv" if choice.inferred else self.rows[row][0].kind
        self.detail_source.set_source(choice.source, title_url(choice.source, kind, choice.result.get("id")))
        self.show_orders_for(row)
        set_banner(self.detail_reason, "ready" if choice.inferred else CONFIDENCE_LEVELS[choice.confidence],
                   confidence_label(choice.confidence), self.episode_note(choice))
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

    def showEvent(self, event):
        super().showEvent(event)
        self.show_orders_for(self.files.currentRow())

    def order_kind(self):
        """The kind of episode order chosen for the window, from ORDER_KINDS."""
        return self.kind

    def chosen_orders(self):
        """The episode orders picked for single shows, as (order, name) by order_key()."""
        return dict(self.picked)

    def order_for(self, key):
        """The order a show will use, as (order, name): one picked here, else the one kept for it, else its own order
        of the kind chosen, else its usual order. None while its orders are being looked up."""
        if key in self.picked:
            return self.picked[key]
        if key in self.remembered:
            return self.remembered[key]
        orders = self.show_orders.get(key)
        if orders is None:
            return None
        return order_of_kind(orders, self.kind) or ("", "")

    def show_orders_for(self, row):
        """List the episode orders of the show chosen for `row`, the one it will use selected."""
        choice = self.choices[row] if 0 <= row < len(self.rows) else None
        tv = choice is not None and (self.rows[row][0].kind == "tv" or bool(choice.inferred))
        self.order_row.setVisible(tv)
        self.order_note.setVisible(False)
        if not tv:
            return
        key = order_key(choice.source, choice.result.get("id"))
        box = self.order_box
        box.clear()
        orders = self.show_orders.get(key)
        if orders is None:
            box.addItem(tr("Looking for other orders…"), None)
            box.setEnabled(False)
            # Only looked up once the window is on screen; showEvent() asks again.
            if self.isVisible():
                self.request_orders(choice.source, choice.result.get("id"))
            return
        box.setEnabled(True)
        box.addItem(tr(ORDER_KINDS["aired"]), ("", ""))
        for order, name, _ in orders:
            box.addItem(name, (order, name))
        current = self.order_for(key)
        index = next((index for index in range(box.count()) if box.itemData(index) and box.itemData(index)[0] == current[0]), -1)
        if index < 0:
            box.addItem(current[1] or tr("Chosen order"), current)
            index = box.count() - 1
        box.setCurrentIndex(index)
        if key not in self.picked and key not in self.remembered and self.kind != "aired" and order_of_kind(orders, self.kind) is None:
            self.order_note.setText(tr("{v0} has no {v1} for this show, so its usual order will be used.").format(
                v0=SOURCE_NAMES.get(choice.source, choice.source), v1=order_kind_words(self.kind)))
            self.order_note.setVisible(True)

    def request_orders(self, source, identifier):
        key = order_key(source, identifier)
        if key in self.order_requests:
            return
        self.order_requests.add(key)
        worker = Worker(lambda: self.client(source).episode_orders(identifier), self.keys.get(source, ""))
        worker.signals.finished.connect(lambda orders, key=key: self.orders_loaded(key, orders))
        worker.signals.failed.connect(lambda _error, key=key: self.orders_loaded(key, []))
        worker.start()

    def orders_loaded(self, key, orders):
        if not self.alive:
            return
        self.show_orders[key] = orders
        self.show_orders_for(self.files.currentRow())

    def order_picked(self, index):
        """Use the order picked for the selected show, for every file of that show in this window."""
        data = self.order_box.itemData(index)
        choice = self.choices[self.files.currentRow()] if 0 <= self.files.currentRow() < len(self.rows) else None
        if data is None or choice is None:
            return
        self.picked[order_key(choice.source, choice.result.get("id"))] = tuple(data)
        self.show_orders_for(self.files.currentRow())

    def kind_changed(self, _index):
        self.kind = self.kind_box.currentData()
        self.show_orders_for(self.files.currentRow())

    def done(self, result):
        self.alive = False
        super().done(result)


class BatchEditDialog(QDialog):
    """Set the same value in several files at once. Fields left blank are not changed."""

    FIELDS = ("series", "season", "genre", "network", "album", "artist", "comment")

    def __init__(self, count, labels, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Edit fields"))
        self.setMinimumWidth(520)
        layout, bar = dialog_shell(self, tr("Edit fields"), plural(count, "Set fields for {v0} selected file. Blank fields are left as they are.",
                                                                    "Set fields for {v0} selected files. Blank fields are left as they are.").format(v0=count))
        form = Card(label_width=110)
        self.editors = {}
        for name in self.FIELDS:
            editor = QLineEdit()
            editor.setPlaceholderText(tr("Leave unchanged"))
            form.add_row(tr(labels[name]), editor)
            self.editors[name] = editor
        layout.addWidget(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = buttons.addButton(tr("Set fields"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(buttons)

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
    """What applying will do to each selected file, before anything is written. Each row of `rows` is (current name,
    steps, error, new path): `steps` holds core.apply_steps() for the file, and a file with an error is not applied.
    The list shows each file's new name and a short summary; the pane below lists the selected file's steps in full.
    `location` says where the files are saved."""

    def __init__(self, rows, location, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Review changes"))
        self.resize(1040, 760)
        # Files that will not be applied come first, so they are not missed.
        self.rows = sorted(rows, key=lambda row: not row[2])
        layout, bar = dialog_shell(self, tr("Review changes"), tr("Nothing is written until you apply."))
        blocked = sum(1 for row in self.rows if row[2])
        ready = len(self.rows) - blocked
        replacing = sum(1 for row in self.rows if not row[2] and any(kind == "replace" for kind, _, _ in row[1]))
        self.banner = banner_label()
        if replacing:
            set_banner(self.banner, "red", plural(replacing, "{v0} file will permanently delete a file already at its destination",
                                                  "{v0} files will permanently delete files already at their destination").format(v0=replacing)
                       + (" · " + plural(blocked, "{v0} cannot be applied", "{v0} cannot be applied").format(v0=blocked) if blocked else ""),
                       tr("The deleted files cannot be recovered, and Undo cannot bring them back.") + "\n" + location)
        elif blocked:
            set_banner(self.banner, "red", plural(blocked, "{v0} file cannot be applied", "{v0} files cannot be applied").format(v0=blocked)
                       + " · " + tr("{v0} ready").format(v0=ready), location)
        else:
            set_banner(self.banner, "ready", plural(ready, "{v0} file ready to apply", "{v0} files ready to apply").format(v0=ready), location)
        layout.addWidget(self.banner)
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(len(self.rows), 2)
        self.table.setObjectName("applyPreview")
        self.table.setItemDelegate(QueueDelegate(self.table))
        self.table.setShowGrid(False)
        self.table.setHorizontalHeaderLabels([tr("File"), tr("Changes")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(1, 330)
        for row, (name, steps, error, target) in enumerate(self.rows):
            new_name = target.name if target is not None else name
            cell = QTableWidgetItem(new_name)
            cell.setData(DETAIL_ROLE, "" if error else tr("was {v0}").format(v0=name) if new_name != name else tr("Name unchanged"))
            cell.setToolTip(str(target) if target is not None else name)
            if error:
                cell.setData(PILL_ROLE, ("red", tr("Not applied")))
            elif any(kind == "replace" for kind, _, _ in steps):
                cell.setData(PILL_ROLE, ("red", tr("Replaces a file")))
            elif steps and steps[0][0] == "none":
                cell.setData(PILL_ROLE, ("muted", tr("No changes")))
            else:
                cell.setData(PILL_ROLE, ("orange", tr("Check")) if any(kind == "warning" for kind, _, _ in steps) else ("rename", tr("Will apply")))
            self.table.setItem(row, 0, cell)
            summary = QTableWidgetItem(error if error else change_summary(steps))
            summary.setToolTip(summary.text())
            if error or any(kind == "replace" for kind, _, _ in steps):
                summary.setForeground(QColor(*LEVEL_COLORS["red"]))
            self.table.setItem(row, 1, summary)
        self.table.currentCellChanged.connect(lambda row, *_args: self.show_steps(row))
        splitter.addWidget(self.table)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 6, 0, 0)
        self.details_title = QLabel()
        self.details_title.setObjectName("sectionTitle")
        self.details_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(self.details_title)
        self.steps = QListWidget()
        self.steps.setObjectName("applySteps")
        self.steps.setWordWrap(True)
        details_layout.addWidget(self.steps, 1)
        splitter.addWidget(details)
        splitter.setSizes([360, 290])
        layout.addWidget(splitter, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        export = buttons.addButton(tr("Export…"), QDialogButtonBox.ButtonRole.ActionRole)
        export.clicked.connect(self.export)
        self.apply_button = buttons.addButton(plural(ready, "Apply {v0} file", "Apply {v0} files").format(v0=ready), QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setObjectName("primary")
        self.apply_button.setEnabled(ready > 0)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(buttons)
        if self.rows:
            self.table.selectRow(0)
            self.show_steps(0)

    def show_steps(self, row):
        """List everything applying does to the file in `row`, or why it cannot be applied."""
        self.steps.clear()
        if not 0 <= row < len(self.rows):
            self.details_title.clear()
            return
        name, steps, error, target = self.rows[row]
        self.details_title.setText(target.name if target is not None else name)
        if error:
            item = QListWidgetItem(tr("Will not be applied: {v0}").format(v0=error))
            item.setForeground(QColor(*LEVEL_COLORS["red"]))
            self.steps.addItem(item)
            return
        for kind, text, _ in steps:
            item = QListWidgetItem(("⚠ " if kind in ("warning", "replace", "server_art_replace") else "") + text)
            item.setToolTip(text)
            if kind in ("warning", "server_art_replace"):
                item.setForeground(QColor(*LEVEL_COLORS["orange"]))
            elif kind == "replace":
                item.setForeground(QColor(*LEVEL_COLORS["red"]))
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.steps.addItem(item)

    def export_text(self):
        """The preview as CSV, one line per change."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([tr("File"), tr("What will happen")])
        for name, steps, error, _ in self.rows:
            for change in ([tr("Will not be applied: {v0}").format(v0=error)] if error else [text for _, text, _ in steps]):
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


def result_level(text):
    """The colour of a result in the results window: red for failures, orange for warnings, green otherwise."""
    levels = {"Failed": "red", "Not matched": "red", "Not renamed": "muted", "Renamed with warning": "orange",
              "Done with warning": "orange", "Check match": "orange", "Artwork missing": "orange", "Kept previous match": "orange",
              "Not changed": "muted"}
    return next((level for name, level in levels.items() if text in (name, tr(name))), "ready")


class ResultsDialog(QDialog):
    """Per-file outcomes after matching, applying, or renaming."""

    def __init__(self, title, summary, rows, parent=None):
        super().__init__(parent)
        close_only(self)
        self.setWindowTitle(tr(title))
        self.resize(820, 460)
        layout, bar = dialog_shell(self, tr(title))
        levels = [result_level(values[1]) for values in rows]
        banner = banner_label()
        worst = "red" if "red" in levels else "orange" if "orange" in levels else "ready"
        set_banner(banner, worst, tr(summary))
        layout.addWidget(banner)
        table = QTableWidget(len(rows), 3)
        table.setObjectName("resultsTable")
        table.setItemDelegate(QueueDelegate(table))
        table.setShowGrid(False)
        table.setHorizontalHeaderLabels([tr("File"), tr("Result"), tr("Details")])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setStretchLastSection(True)
        for row, values in enumerate(rows):
            for column, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(tr(text))
                if column == 1:
                    cell.setData(PILL_ROLE, (levels[row], text))
                table.setItem(row, column, cell)
        table.resizeColumnsToContents()
        table.setColumnWidth(1, table.columnWidth(1) + 40)
        table.resizeRowsToContents()
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        bar.addStretch()
        bar.addWidget(buttons)


class UndoDialog(QDialog):
    """Recent changes, newest first under the day they were made. The details list each file the selected change
    touched and what undoing it does. Choosing one sets `selected_id`. `blocked` maps a change to the newer change
    that has to be undone before it."""

    def __init__(self, batches, parent=None, blocked=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Undo changes"))
        self.resize(1180, 700)
        self.batches = {batch["id"]: batch for batch in batches}
        self.blocked = blocked or {}
        self.selected_id = None
        layout, bar = dialog_shell(self, tr("Undo changes"), tr("Choose a change to see each file it touched and what undoing it puts back."))
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.changes = QTreeWidget()
        self.changes.setObjectName("undoTable")
        self.changes.setHeaderLabels([tr("Time"), tr("Change"), tr("Files")])
        self.changes.setRootIsDecorated(False)
        self.changes.setUniformRowHeights(True)
        self.changes.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        day_font = self.changes.font()
        day_font.setBold(True)
        day_band = QColor(self.palette().color(QPalette.ColorRole.Highlight))
        day_band.setAlphaF(0.14)
        for day, group in itertools.groupby(reversed(batches), key=lambda batch: batch["time"][:10]):
            # Each day is a band of its own above its changes, so the days are easy to tell apart.
            heading = QTreeWidgetItem([day_label(day), "", ""])
            heading.setFlags(Qt.ItemFlag.ItemIsEnabled)
            heading.setFont(0, day_font)
            heading.setSizeHint(0, QSize(0, 34))
            for column in range(3):
                heading.setBackground(column, day_band)
            self.changes.addTopLevelItem(heading)
            # Spanning only takes effect once the row is in the list.
            heading.setFirstColumnSpanned(True)
            for batch in group:
                count = len(batch["entries"])
                row = QTreeWidgetItem([batch["time"][11:16], batch["description"], plural(count, "{v0} file", "{v0} files").format(v0=count)])
                row.setData(0, Qt.ItemDataRole.UserRole, batch["id"])
                row.setToolTip(1, ", ".join(Path(entry["original"]).name for entry in batch["entries"]))
                heading.addChild(row)
            heading.setExpanded(True)
        for column in range(3):
            self.changes.resizeColumnToContents(column)
        self.changes.currentItemChanged.connect(self.show_details)
        self.changes.itemDoubleClicked.connect(lambda item, _column: self.choose() if item.data(0, Qt.ItemDataRole.UserRole) else None)
        splitter.addWidget(self.changes)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        self.banner = banner_label()
        details_layout.addWidget(self.banner)
        self.details = QTreeWidget()
        self.details.setObjectName("undoDetails")
        self.details.setHeaderLabels([tr("What undoing it does")])
        self.details.setWordWrap(True)
        details_layout.addWidget(self.details, 1)
        splitter.addWidget(details)
        splitter.setSizes([460, 720])
        layout.addWidget(splitter, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.undo_button = QPushButton(tr("Undo"))
        self.undo_button.setObjectName("primary")
        self.undo_button.clicked.connect(self.choose)
        buttons.addButton(self.undo_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        bar.addStretch()
        bar.addWidget(buttons)
        first = self.changes.topLevelItem(0).child(0) if self.changes.topLevelItemCount() else None
        if first is not None:
            self.changes.setCurrentItem(first)
        else:
            self.show_details(None)

    def current_id(self):
        item = self.changes.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def show_details(self, item, _previous=None):
        """List each file the chosen change touched, with what undoing it does, and say if it has to wait."""
        self.details.clear()
        batch = self.batches.get(item.data(0, Qt.ItemDataRole.UserRole)) if item is not None else None
        if batch is None:
            set_banner(self.banner, "muted", tr("Choose a change"), tr("The files it touched and what undoing it puts back are listed here."))
            self.undo_button.setEnabled(False)
            return
        blocker = self.blocked.get(batch["id"])
        problems = 0
        for entry in batch["entries"]:
            original, current = Path(entry["original"]), Path(entry.get("current") or entry["original"])
            label = current.name if current == original else tr("{v0} (was {v1})").format(v0=current.name, v1=original.name)
            node = QTreeWidgetItem([label])
            node.setToolTip(0, str(current))
            font = node.font(0)
            font.setBold(True)
            node.setFont(0, font)
            for text, problem in undo_steps(entry):
                step = QTreeWidgetItem([("⚠ " if problem else "") + text])
                step.setToolTip(0, text)
                if problem:
                    step.setForeground(0, QColor(*LEVEL_COLORS["orange"]))
                problems += problem
                node.addChild(step)
            self.details.addTopLevelItem(node)
            node.setExpanded(True)
        count = len(batch["entries"])
        when = batch["time"].replace("T", " ")
        if blocker is not None:
            set_banner(self.banner, "orange", tr("Undo a newer change first"),
                       tr("“{v0}” from {v1} changed some of the same files.").format(v0=blocker["description"], v1=blocker["time"].replace("T", " ")))
        elif problems:
            set_banner(self.banner, "orange", plural(problems, "{v0} step cannot be done as things are now", "{v0} steps cannot be done as things are now").format(v0=problems),
                       tr("The rest is still undone; MediaFlo lists what it could not do afterwards."))
        else:
            set_banner(self.banner, "ready", plural(count, "{v1} · {v0} file", "{v1} · {v0} files").format(v0=count, v1=batch["description"]), when)
        self.undo_button.setEnabled(blocker is None)

    def choose(self):
        batch_id = self.current_id()
        if batch_id and batch_id not in self.blocked:
            self.selected_id = batch_id
            self.accept()


def day_label(day):
    """Today, Yesterday, or the date written out in the interface language, for a YYYY-MM-DD day."""
    date = QDate.fromString(day, "yyyy-MM-dd")
    if not date.isValid():
        return day
    today = QDate.currentDate()
    if date == today:
        return tr("Today")
    if date == today.addDays(-1):
        return tr("Yesterday")
    return QLocale(current_language()).toString(date, QLocale.FormatType.LongFormat)


class TrackComparisonDialog(QDialog):
    """Audio and subtitle tracks for each file. Files that differ from the most common set are listed first."""

    def __init__(self, results, parent=None):
        super().__init__(parent)
        close_only(self)
        self.setWindowTitle(tr("Compare tracks"))
        self.resize(900, 500)
        self.results = results
        layout, bar = dialog_shell(self, tr("Compare tracks"))
        self.heading = banner_label()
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
        self.table.setShowGrid(False)
        self.table.setHorizontalHeaderLabels([tr("File"), tr("Audio"), tr("Subtitles"), tr("Differences")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        bar.addStretch()
        bar.addWidget(buttons)
        self.rebuild()

    def rebuild(self):
        merge, details = self.merge_files.isChecked(), self.details.isChecked()
        labels = {str(path): track_labels(info, merge, details) for path, info, _ in self.results if info is not None}
        common, differences = compare_tracks(labels)
        differing = {name for name in differences if any(any(pair) for pair in differences[name].values())}
        set_banner(self.heading, "orange" if differing else "ready",
                   tr("{v0} of {v1} readable files differ from the most common tracks.").format(v0=len(differing), v1=len(labels)),
                   tr("Most common audio: {v0}. Most common subtitles: {v1}.").format(v0=", ".join(sorted(common["audio"])) or tr("None"),
                                                                                    v1=", ".join(sorted(common["subtitle"])) or tr("None")))
        highlight = QColor("#c98a1b")
        highlight.setAlpha(55)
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
        for column in range(self.table.columnCount() - 1):
            self.table.setColumnWidth(column, self.table.columnWidth(column) + 24)



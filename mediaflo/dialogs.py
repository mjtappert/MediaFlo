import csv
from dataclasses import replace
import html
import io
import itertools
import os
import re
import sys
from pathlib import Path

import shiboken6

from PySide6.QtCore import QDate, QEvent, QLocale, QSettings, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QImage, QKeySequence, QPixmap, QShortcut, QTextDocument
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QInputDialog, QMessageBox, QVBoxLayout,
)

from .i18n import current_language, plural, tr
from . import __version__, appsettings, automation, autostart, keystore, library, mediaserver, metadata_cache, plugin_apps, plugin_index, remote, tray
from .audio_tracks import AUDIO_LANGUAGES, plan_languages, plan_tracks, track_kind, track_kinds, track_text, valid_language
from .batch_rename import (EXTENSION_MODES, CaseStep, InsertStep, RemoveStep, RenameSetup, ReplaceStep, SeparatorStep, TokenContext, delete_preset, load_last, load_presets,
                           plan_rows, problem_label, save_last, save_preset, show_from_names, step_from_dict, step_to_dict, steps_unused, token_menu, uses_video_details)
from .menus import Menu
from .window_sizes import WindowSizes, screen_standard_size
from .core import (CONFIDENCE_ORDER, match_flags, score_candidates, score_text, DEFAULT_LABELS, change_summary, DEFAULT_TAG_DELIMITERS, DEFAULT_TEMPLATES, ID_SAMPLES, MEDIA_SAMPLES, Candidate, Item, SubtitleOptions, proposed_filename, label_error, match_confidence, parse_labels,
                   rank_artwork_options, safe_component, sidecar_stem, subtitle_language, template_error)
from .core import filled_labels, media_values, normalized_name, uses_media
from .core import COUNTRIES, FOLDER_FIELDS, LANGUAGES, ORDER_KINDS, TEXTLESS, ORGANIZED_TV_FOLDERS, SOURCE_NAMES, order_key, order_kind_words, order_of_kind, FolderLayout, folder_template_error, output_path, save_location_problem
from .artwork import ART, DEFAULT_NAMING, NAMING, kind_name, name_template_error, naming_title
from .frames import ffmpeg_executable, grab_frame, timestamp
from .inplace import fast_start as is_fast_start
from .history import UNDO_LIMITS, Retention, undo_steps
from .providers import make_client
from .mkv import tool as mkv_tool
from .properties import read_media_details, bitrate_text, compare_tracks, ffprobe_executable, media_property_sections, size_text, tool_version, track_labels
from .source_logos import title_url
from .subtitle_cards import tint
from .quick import QuickDialog, QuickPanel, RowModel, dialog_parent, keep_open
from .plugins import UPDATE_FOLDER_KEY, load_plugins, order_plugins, plugins_isolated, repository, turned_off
from .settings_view import PageStack, Picture, SettingsBridge, SettingsCard, SettingsPage, Static
from .state_controls import ActionList, Button, Choice, Control, Label, LineEdit, Number, Switch, TextArea
from .workers import Worker
from . import pickers
from .core import collect, collect_sidecars, guess, sidecar_kind, unlinked_sidecars


AVAILABLE_PLUGINS_URL = "https://github.com/mjtappert/MediaFlo#available-plugins"


def close_only(dialog):
    """Keep only the close button in the title bar, for windows with nothing to choose."""
    dialog.setWindowFlags(dialog.windowFlags() & ~Qt.WindowType.WindowMinimizeButtonHint & ~Qt.WindowType.WindowMaximizeButtonHint)


class MediaPropertiesDialog(QuickDialog):
    """What FFprobe found in a file, one card per section. `sections` holds {title, fields: [{name, value}]}, translated;
    every value can be selected and copied."""

    def __init__(self, path, data, parent=None, units="binary"):
        super().__init__(tr("Media properties"), parent, size=(640, 680), minimum=(460, 360))
        close_only(self)
        state = is_fast_start(path)
        self.sections = []
        for title, fields in media_property_sections(data, units):
            if title == "File":
                if state is not None:
                    fields = [*fields, ("Fast start", tr("Yes: its index comes before the video, so it plays while it downloads or streams")
                                        if state else tr("No: its index is at the end, so it has to download completely before it plays"))]
            self.sections.append({"title": tr(title), "fields": [{"name": tr(name), "value": str(value)} for name, value in fields]})
        words = {"title": tr("Media properties"), "name": Path(path).name, "path": str(path), "close": tr("Close"),
                 "layout": tr("Fast start") if state else tr("Not fast start") if state is not None else "",
                 "layoutLevel": "ready" if state else "orange"}
        self.show_qml("MediaProperties", words, sections=self.sections)


class TrackChoice:
    """A yes/no choice made in a QML track dialog, read and set the way a check box is, with isChecked() and
    setChecked(). `changed` is called when it changes."""

    def __init__(self, checked, changed=None):
        self.checked, self.changed = bool(checked), changed

    def isChecked(self):
        return self.checked

    def setChecked(self, checked):
        if bool(checked) != self.checked:
            self.checked = bool(checked)
            if self.changed:
                self.changed()


def files_summary(files):
    """The name of the only file, or how many files are selected."""
    return files[0][0] if len(files) == 1 else plural(len(files), "{v0} selected file", "{v0} selected files").format(v0=len(files))


def kind_header(track):
    """A column heading for a kind of audio track: language, then codec and channels, then its title if it has one."""
    lines = [track["language"].upper() or tr("Unknown language"), " ".join(filter(None, (track["codec_text"], track["channels_text"])))]
    if track["title"]:
        lines.append(track["title"] if len(track["title"]) <= 24 else track["title"][:23] + "…")
    return "\n".join(lines)


class AudioTracksDialog(QuickDialog):
    """Choose which kinds of audio track the selected files keep and which kind plays by default, such as the AC3 5.1
    track of every episode in a season. Each file keeps its own tracks of the kept kinds; asks twice before anything
    is changed. `keeps` and `trash` are TrackChoices; `default` is the number of the kind that plays by default."""

    def __init__(self, files, parent=None):
        super().__init__(tr("Remove audio tracks"), parent, size=(940, 720), minimum=(720, 640))
        # `files` holds (name, tracks) for each readable selected file.
        self.files = files
        self.kinds = track_kinds([tracks for _, tracks in files])
        self.keeps = [TrackChoice(True, self.update_choices) for _ in self.kinds]
        self.default = max(range(len(self.kinds)), key=lambda number: self.kinds[number][3], default=0)
        self.trash = TrackChoice(True, lambda: self.set_state(trash=self.trash.isChecked()))
        self.kind_rows = RowModel(("text", "keep", "isDefault", "keepName", "defaultName"), self)
        rows = []
        for _, example, count, _ in self.kinds:
            name = track_text(example, bitrate=len(files) == 1)
            text = name + (" · " + tr("in {v0} of {v1} files").format(v0=count, v1=len(files)) if len(files) > 1 else "")
            rows.append(dict(text=text, keep=True, isDefault=False, keepName=tr("Keep {v0}").format(v0=name),
                             defaultName=tr("Make {v0} the default").format(v0=name)))
        self.kind_rows.set_rows(rows)
        # Which file has which tracks, and what each will be left with; it follows the choices above.
        self.headers = [tr("File"), *(kind_header(example) for _, example, *_ in self.kinds), tr("After")]
        self.table = RowModel(("file", "cells", "after", "leftAlone"), self)
        rows = []
        for name, tracks in files:
            cells = []
            for kind, *_ in self.kinds:
                matching = [track for track in tracks if track_kind(track) == kind]
                text = "—"
                if matching:
                    details = [bitrate_text(matching[0]["bitrate"]) if matching[0]["bitrate"] else "",
                               f"×{len(matching)}" if len(matching) > 1 else "",
                               tr("default") if any(track["default"] for track in matching) else ""]
                    text = "✓ " + " · ".join(filter(None, details))
                cells.append({"text": text.strip(), "present": bool(matching), "tint": ""})
            rows.append(dict(file=name, cells=cells, after="", leftAlone=False))
        self.table.set_rows(rows)
        self.words = {"title": tr("Remove audio tracks"), "summary": files_summary(files), "tracks": tr("Audio tracks"),
                      "tracksHint": tr("Turn off the tracks to remove, and choose the one that plays by default."),
                      "keep": tr("Keep"), "default": tr("Default"), "options": tr("Options"),
                      "trash": tr("Move the originals to the trash"),
                      "trashTip": tr("Keep the originals in the trash until you empty it. Turn this off to replace them for good."),
                      "copyHint": tr("Nothing is re-encoded: video, subtitles, chapters, tags, and artwork are copied as is. "
                                     "Each new copy is checked before it replaces the original, so you need room for one copy at a time."),
                      "cancel": tr("Cancel")}
        self.update_choices()
        self.show_qml("AudioTracks", self.words, kindRows=self.kind_rows, fileRows=self.table, headers=self.headers)

    @Slot(int, bool)
    def set_keep(self, number, checked):
        self.keeps[number].setChecked(checked)

    @Slot(int)
    def set_default(self, number):
        if self.keeps[number].isChecked() and number != self.default:
            self.default = number
            self.update_choices()

    @Slot(bool)
    def set_trash(self, checked):
        self.trash.setChecked(checked)

    def kept_kinds(self):
        return {kind for (kind, *_), keep in zip(self.kinds, self.keeps) if keep.isChecked()}

    def default_kind(self):
        return self.kinds[self.default][0] if 0 <= self.default < len(self.kinds) else None

    def plans(self):
        """(name, kept stream indices, default index, why it is left alone) for each file."""
        kept, default = self.kept_kinds(), self.default_kind()
        return [(name, *plan_tracks(tracks, kept, default)) for name, tracks in self.files]

    def changing(self):
        return [plan for plan in self.plans() if not plan[3]]

    def update_choices(self):
        # Only a kept kind can be the default; when the default is removed, the first kept kind takes its place.
        if self.default_kind() is not None and not self.keeps[self.default].isChecked():
            first = next((index for index, keep in enumerate(self.keeps) if keep.isChecked()), None)
            if first is not None:
                self.default = first
        for number, keep in enumerate(self.keeps):
            self.kind_rows.update(number, keep=keep.isChecked(), isDefault=number == self.default)
        removed = sum(not keep.isChecked() for keep in self.keeps)
        changing, total = len(self.changing()), len(self.files)
        if not self.kept_kinds():
            summary = tr("Keep at least one audio track.")
        elif not changing:
            summary = tr("Turn off a track to remove it, or choose a different default.")
        else:
            summary = plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing)
            if changing < total:
                summary += " " + plural(total - changing, "{v0} is left alone: it already matches or would have no audio left.",
                                        "{v0} are left alone: they already match or would have no audio left.").format(v0=total - changing)
        self.set_state(summary=summary, action=tr("Remove tracks") if removed else tr("Set default"),
                       actionIcon="trash" if removed else "check", canChange=bool(changing),
                       trash=self.trash.isChecked())
        self.refresh_table()

    def refresh_table(self):
        """Tint the tracks that will be removed red and the new default green, and say what each file is left with."""
        kept, default = self.kept_kinds(), self.default_kind()
        for row, ((_, tracks), (_, keep, new_default, reason)) in enumerate(zip(self.files, self.plans())):
            cells = [dict(cell, tint="" if not cell["present"] or reason else "red" if kind not in kept else "ready" if kind == default else "")
                     for (kind, *_), cell in zip(self.kinds, self.table.rows[row]["cells"])]
            if reason:
                after = tr("Left alone. {v0}").format(v0=reason)
            else:
                after = ", ".join(track_text(track, bitrate=False) + (" (" + tr("default") + ")" if track["index"] == new_default else "")
                                  for track in tracks if track["index"] in keep)
            self.table.update(row, cells=cells, after=after, leftAlone=bool(reason))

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

    @Slot()
    def confirm(self):
        """Ask twice, the second time spelling out that the removed tracks are gone for good."""
        count = len(self.changing())
        if not count or not self.ask(tr("Remove audio tracks"),
                                     plural(count, "Change the audio tracks of {v0} file?", "Change the audio tracks of {v0} files?").format(v0=count),
                                     self.confirmation_text(), tr("Continue")):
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


def language_options():
    """The languages a track can be given, for the QML language pickers: Unknown language first, then by name."""
    return [{"code": "", "label": tr("Unknown language")}] + \
        [{"code": code, "label": language_name(code)} for code, _ in sorted(AUDIO_LANGUAGES, key=lambda language: tr(language[1]))]


def language_label(code):
    """What a language picker shows for a track's language code."""
    return language_name(code) if code else tr("Unknown language")


def language_code(text, original=""):
    """The language code a picker's text stands for: a listed language, the track's own unlisted code, or a typed
    code. None when it is neither."""
    text = text.strip()
    code = next((option["code"] for option in language_options() if option["label"] == text), None)
    if code is not None:
        return code
    if original and text == original:
        return original
    code = text.lower()
    return code if code and valid_language(code) else None


class AudioLanguagesDialog(QuickDialog):
    """Choose a new language for each kind of audio track in the selected files, such as making the AC3 5.1 track of
    every episode in a season German. The files are changed in place, without re-encoding or copying anything.
    `languages` holds what each kind's picker shows: a language's name or a typed code."""

    def __init__(self, files, parent=None, suggestions=None):
        super().__init__(tr("Audio languages"), parent, size=(720, 480), minimum=(600, 400))
        # `files` holds (name, tracks) for each readable selected file.
        self.files = files
        self.kinds = track_kinds([tracks for _, tracks in files])
        self.originals = [example["language"] for _, example, *_ in self.kinds]
        self.languages = [language_label(code) for code in self.originals]
        self.suggestions = []
        self.rows = RowModel(("text", "language", "invalid", "suggestion", "accessibleName"), self)
        rows = []
        for kind, example, count, _ in self.kinds:
            text = track_text(example, bitrate=len(files) == 1)
            if len(files) > 1:
                text += " · " + tr("in {v0} of {v1} files").format(v0=count, v1=len(files))
            # A track of unknown language is offered the language its file's subtitles share, which is often right.
            suggested = (suggestions or {}).get(kind, "")
            suggested = suggested if suggested and not example["language"] else ""
            self.suggestions.append(suggested)
            rows.append(dict(text=text, language=language_label(example["language"]), invalid=False,
                             suggestion=tr("Use {v0} (from subtitles)").format(v0=language_name(suggested)) if suggested else "",
                             accessibleName=tr("Language of {v0}").format(v0=text)))
        self.rows.set_rows(rows)
        words = {"title": tr("Audio languages"), "summary": files_summary(files), "tracks": tr("Audio tracks"),
                 "tracksHint": tr("Choose each track's language, or type a three-letter ISO 639-2 code such as eng."),
                 "suggestionTip": tr("The subtitles of these files are all in this language, so the audio may be too."),
                 "hint": tr("Nothing is re-encoded or copied: only the language of each track is changed, in the file itself."),
                 "noMatch": tr("No language matches."), "showLanguages": tr("Show languages"),
                 "change": tr("Change languages"), "cancel": tr("Cancel")}
        self.update_choices()
        self.show_qml("AudioLanguages", words, trackRows=self.rows, languageOptions=language_options())

    @Slot(int, str)
    def set_language(self, number, text):
        """Show `text`, a language's name from the list or a typed code, as the language of kind `number`."""
        self.languages[number] = text
        self.update_choices()

    @Slot(int)
    def use_suggestion(self, number):
        self.set_language(number, language_label(self.suggestions[number]))

    def chosen_code(self, number):
        return language_code(self.languages[number], self.originals[number])

    def choices(self):
        """{track kind: new language code} for the kinds whose picker holds a valid language."""
        codes = [self.chosen_code(number) for number in range(len(self.kinds))]
        return {kind: code for (kind, *_), code in zip(self.kinds, codes) if code is not None}

    def plans(self):
        """(name, {stream index: new language}, why it is left alone) for each file."""
        choices = self.choices()
        return [(name, *plan_languages(tracks, choices)) for name, tracks in self.files]

    def update_choices(self):
        invalid = [number for number in range(len(self.kinds)) if self.chosen_code(number) is None]
        for number, text in enumerate(self.languages):
            if (self.rows.rows[number]["language"], self.rows.rows[number]["invalid"]) != (text, number in invalid):
                self.rows.update(number, language=text, invalid=number in invalid)
        changing = sum(not reason for *_, reason in self.plans())
        if invalid:
            summary = tr("Type a three-letter language code, such as eng, or choose a language from the list.")
        elif not changing:
            summary = tr("Choose a different language for a track to change it.")
        else:
            summary = plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing)
        self.set_state(summary=summary, canChange=bool(changing) and not invalid)

    @Slot()
    def change(self):
        if self.state.get("canChange"):
            self.accept()


class SubtitleTracksDialog(QuickDialog):
    """Set the language and the default, forced, and hearing impaired (SDH) flags of the subtitle tracks embedded in
    the selected files, in place. Only what is changed here is written, so tracks that differ from file to file keep
    what they have otherwise. An MP4 holds only a language and whether the track is on by default. Each of `rows`
    holds a kind of track's `language` text and its flag `boxes` (TrackChoices)."""

    FLAGS = (("default", "Default"), ("forced", "Forced"), ("hearing_impaired", "SDH"))

    def __init__(self, files, parent=None):
        super().__init__(tr("Subtitle tracks"), parent, size=(780, 480), minimum=(640, 400))
        # `files` holds (name, subtitle tracks, whether it is an MKV) for each readable selected file.
        self.files = files
        self.kinds = {}
        for _, tracks, _ in files:
            for track in tracks:
                key = (track["codec"], track["language"], track["title"])
                self.kinds.setdefault(key, [track, 0])[1] += 1
        self.rows = []
        self.model = RowModel(("text", "language", "invalid", "default", "forced", "hearing_impaired", "accessibleName"), self)
        rows = []
        for key, (example, count) in self.kinds.items():
            text = " · ".join(part for part in (example["language"].upper() or tr("Unknown language"), example["codec_text"],
                                                 f"“{example['title']}”" if example["title"] else "") if part)
            if len(files) > 1:
                text += " · " + tr("in {v0} of {v1} files").format(v0=count, v1=len(files))
            row = {"key": key, "original": example["language"], "language": language_label(example["language"]), "boxes": {}, "touched": set()}
            for field, _ in self.FLAGS:
                row["boxes"][field] = TrackChoice(example[field], lambda row=row, field=field: self.touch(row, field))
            self.rows.append(row)
            rows.append(dict(text=text, language=row["language"], invalid=False, accessibleName=tr("Language of {v0}").format(v0=text),
                             **{field: bool(example[field]) for field, _ in self.FLAGS}))
        self.model.set_rows(rows)
        mp4_tip = tr("MP4 files cannot hold this flag; it is set in the MKV files only.") if any(not mkv for *_, mkv in files) else ""
        flags = [{"field": field, "label": tr(label), "tip": mp4_tip if field != "default" else ""} for field, label in self.FLAGS]
        words = {"title": tr("Subtitle tracks"), "summary": files_summary(files), "tracks": tr("Embedded subtitles"),
                 "tracksHint": tr("Change a track's language or flags; what you leave as it is stays as it is in each file."),
                 "hint": tr("Nothing is re-encoded or copied: only the track details are changed, in the file itself. "
                            "MP4 files keep a language and default only; forced and SDH need an MKV."),
                 "noMatch": tr("No language matches."), "showLanguages": tr("Show languages"),
                 "change": tr("Change subtitle tracks"), "cancel": tr("Cancel")}
        self.update_choices()
        self.show_qml("SubtitleTracks", words, trackRows=self.model, flags=flags, languageOptions=language_options())

    @Slot(int, str)
    def set_language(self, number, text):
        """Show `text`, a language's name from the list or a typed code, as the language of kind `number`."""
        self.rows[number]["language"] = text
        self.touch(self.rows[number], "language")

    @Slot(int, str, bool)
    def set_flag(self, number, field, checked):
        self.rows[number]["boxes"][field].setChecked(checked)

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
                    code = language_code(row["language"], row["original"])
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
        for number, row in enumerate(self.rows):
            values = {"language": row["language"], "invalid": "language" in row["touched"] and language_code(row["language"], row["original"]) is None,
                      **{field: box.isChecked() for field, box in row["boxes"].items()}}
            if any(self.model.rows[number][key] != value for key, value in values.items()):
                self.model.update(number, **values)
        if self.chosen() is None:
            self.set_state(summary=tr("Type a three-letter language code, such as eng, or choose a language from the list."), canChange=False)
            return
        changing = sum(not reason for *_, reason in self.plans())
        self.set_state(summary=plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing) if changing
                       else tr("Change a language or flag to change the files."), canChange=bool(changing))

    @Slot()
    def change(self):
        if self.state.get("canChange"):
            self.accept()


class TrackNamesDialog(QuickDialog):
    """Rename or clear the names of audio and subtitle tracks in the selected MKV files, in place: release groups
    often leave names such as “Encoded by …” or “English-SDH-FULL” that players show in their track menus. Every
    track with the same name gets the same new name. `new_names` holds the new name typed for each of `names`."""

    def __init__(self, files, parent=None):
        super().__init__(tr("Track names"), parent, size=(720, 520), minimum=(560, 400))
        # `files` holds (name, [track state with its "index"], whether it is an MKV) for each readable selected file.
        self.files = files
        counts = {}
        for _, tracks, mkv in files:
            for track in tracks:
                if track["name"] and mkv:
                    counts[track["name"]] = counts.get(track["name"], 0) + 1
        self.names = sorted(counts, key=str.casefold)
        self.new_names = list(self.names)
        self.model = RowModel(("name", "count", "newName", "accessibleName"), self)
        self.model.set_rows([dict(name=name, count=str(counts[name]), newName=name, accessibleName=tr("New name for {v0}").format(v0=name))
                             for name in self.names])
        words = {"title": tr("Track names"), "summary": files_summary(files), "name": tr("Track name"), "tracks": tr("Tracks"),
                 "newName": tr("New name"), "noName": tr("No name"), "empty": tr("None of the tracks in these files has a name."),
                 "clear": tr("Clear all names"),
                 "clearTip": tr("Remove every track name, so players show each track's language and format instead."),
                 "mp4": tr("MP4 files are left alone: their track names cannot be changed without copying the file.")
                 if any(not mkv for *_, mkv in files) else "",
                 "hint": tr("Nothing is re-encoded or copied: only the names are changed, in the file itself."),
                 "change": tr("Change names"), "cancel": tr("Cancel")}
        self.update_choices()
        self.show_qml("TrackNames", words, nameRows=self.model)

    @Slot(int, str)
    def set_name(self, number, text):
        self.new_names[number] = text
        if self.model.rows[number]["newName"] != text:
            self.model.update(number, newName=text)
        self.update_choices()

    @Slot()
    def clear_names(self):
        for number in range(len(self.names)):
            self.set_name(number, "")

    def renames(self):
        """{old name: new name} for the names that change."""
        return {name: text.strip() for name, text in zip(self.names, self.new_names) if text.strip() != name}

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
            self.set_state(summary=tr("None of the tracks in these files has a name."), canChange=False)
            return
        changing = sum(not reason for *_, reason in self.plans())
        self.set_state(summary=plural(changing, "{v0} file will change.", "{v0} files will change.").format(v0=changing) if changing
                       else tr("Type a new name, or clear one, to change the files."), canChange=bool(changing))

    @Slot()
    def change(self):
        if self.state.get("canChange"):
            self.accept()


class TrackOrderDialog(QuickDialog):
    """Choose one MKV's track order. `tracks` contains (original position, display label) pairs."""

    def __init__(self, filename, tracks, parent=None):
        super().__init__(tr("Track order"), parent, size=(720, 520), minimum=(560, 400))
        self.tracks = [{"position": position, "label": label} for position, label in tracks]
        self.model = RowModel(("position", "label"), self)
        self.model.set_rows(self.tracks)
        words = {"title": tr("Track order"), "summary": tr("Move tracks up or down to set their playback order."),
                 "filename": filename, "up": tr("Move up"), "down": tr("Move down"),
                 "empty": tr("This file has fewer than two tracks."), "apply": tr("Change order"), "cancel": tr("Cancel")}
        self.update_state()
        self.show_qml("TrackOrder", words, orderRows=self.model)

    def track_order(self):
        return [row["position"] for row in self.tracks]

    @Slot(int, int)
    def move_track(self, index, direction):
        target = index + direction
        if not 0 <= index < len(self.tracks) or not 0 <= target < len(self.tracks):
            return
        row = self.tracks.pop(index)
        self.tracks.insert(target, row)
        self.model.set_rows(self.tracks)
        self.update_state()

    def update_state(self):
        changed = self.track_order() != list(range(len(self.tracks)))
        self.set_state(canChange=changed)

    @Slot()
    def change(self):
        if self.state.get("canChange"):
            self.accept()


class HealthCheckDialog(QuickDialog):
    """What the health check found in the list, with a button for each kind of fix. The fix chosen is in `action`."""

    FIXES = (("faststart", "Make fast start ({v0})"), ("languages", "Audio languages… ({v0})"),
             ("default", "Fix default audio ({v0})"), ("duplicate", "Select duplicates ({v0})"))

    def __init__(self, rows, parent=None):
        super().__init__(tr("Health check"), parent, size=(860, 540))
        from .health import ISSUES
        self.action = None
        files = len({name for name, _, _ in rows})
        summary = plural(files, "Found something to fix in {v0} file.", "Found something to fix in {v0} files.").format(v0=files) if rows \
            else tr("Every file looks fine: fast start, with audio languages, one default audio track, and no duplicates.")
        self.model = RowModel(("file", "problem", "details", "level"), self)
        self.model.set_rows([dict(file=name, problem=tr(ISSUES[kind]), details=details,
                                  level="yellow" if kind == "duplicate" else "orange") for name, kind, details in rows])
        self.fixes = []
        for kind, label in self.FIXES:
            count = len({name for name, found, _ in rows if found == kind})
            if count:
                self.fixes.append({"kind": kind, "label": tr(label).format(v0=count)})
        words = {"title": tr("Health check"), "summary": summary, "file": tr("File"), "problem": tr("Problem"),
                 "details": tr("Details"), "close": tr("Close"), "empty": tr("Nothing to fix."),
                 "hint": tr("Each fix acts on the files with that problem. Nothing is re-encoded; fixing the default audio "
                            "track changes the file in place and can be undone.")}
        self.show_qml("HealthCheck", words, healthRows=self.model, fixes=self.fixes)

    @Slot(str)
    def choose(self, kind):
        self.action = kind
        self.accept()


class LibraryCheckDialog(QuickDialog):
    """What the library check found in the save location, with a button to add those files to the list and one to move
    the files left without their video to the trash."""

    def __init__(self, root, rows, parent=None):
        super().__init__(tr("Check the library"), parent, size=(900, 560))
        from .library_check import ISSUES, addable, orphans
        self.action = None
        files, left = addable(rows), orphans(rows)
        summary = (plural(len(rows), "Found {v0} thing to look at in {v1}.", "Found {v0} things to look at in {v1}.").format(v0=len(rows), v1=root)
                   if rows else tr("Every show and movie in {v0} adds up: no episode twice, no gaps, no episode in another season's folder, "
                                   "one copy of each movie, and no subtitles, .nfo files, or images left without their video.").format(v0=root))

        def shown(path):
            try:
                return str(path.relative_to(root))
            except ValueError:
                return str(path)

        self.model = RowModel(("file", "problem", "details", "level"), self)
        self.model.set_rows([dict(file=shown(path), problem=tr(ISSUES[kind]), details=details,
                                  level="yellow" if kind in ("gap", "unnumbered", "orphan") else "orange") for path, kind, details in rows])
        self.fixes = [{"kind": "queue", "label": plural(len(files), "Add {v0} file to the list", "Add {v0} files to the list").format(v0=len(files))}] if files else []
        if left:
            self.fixes.append({"kind": "trash", "label": plural(len(left), "Move {v0} file left without its video to the trash",
                                                                "Move {v0} files left without their video to the trash").format(v0=len(left))})
        words = {"title": tr("Check the library"), "summary": summary, "file": tr("File"), "problem": tr("Problem"),
                 "details": tr("Details"), "close": tr("Close"), "empty": tr("Nothing to look at."),
                 "hint": tr("Only names and folders are read; nothing is changed until you choose. Add the files to the list to match them again, "
                            "then apply to rename or move them. Files left without their video can go to the trash. "
                            "Missing episodes are only those between ones you have.")}
        self.show_qml("HealthCheck", words, healthRows=self.model, fixes=self.fixes)

    @Slot(str)
    def choose(self, kind):
        self.action = kind
        self.accept()


class CommandPalette(QuickDialog):
    """Ctrl+K: type a few letters of a command and press Enter to run it. `actions` holds (name, shortcut, function).
    The function picked is in `chosen`."""

    def __init__(self, actions, parent=None):
        super().__init__(tr("Commands"), parent, size=(520, 380), minimum=(360, 240))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.actions = actions
        self.chosen = None
        self.shown = []
        self.model = RowModel(("name", "shortcut"), self)
        self.fill()
        words = {"placeholder": tr("Type a command…"), "search": tr("Search commands")}
        self.show_qml("CommandPalette", words, commands=self.model)

    def matching(self, text):
        """The actions whose names hold every word typed, in their order."""
        words = text.casefold().split()
        return [action for action in self.actions if all(word in action[0].casefold() for word in words)]

    @Slot(str)
    def fill(self, text=""):
        self.shown = self.matching(text)
        self.model.set_rows([{"name": name, "shortcut": shortcut or ""} for name, shortcut, _ in self.shown])

    @Slot(int)
    def run(self, row):
        if 0 <= row < len(self.shown):
            self.chosen = self.shown[row][2]
            self.accept()


ID_FIELD_NAMES = {"plex_id": "Match ID for Plex", "jellyfin_id": "Match ID for Jellyfin", "match_id": "Match ID, source and number",
                  "tmdb_id": "TMDB ID", "tvdb_id": "TheTVDB ID", "tvmaze_id": "TVmaze ID"}
MEDIA_FIELD_NAMES = {"resolution": "Resolution", "quality": "Resolution, with 4K and 8K", "codec": "Video codec", "hdr": "Dynamic range",
                     "audio": "Audio codec", "channels": "Audio channels", "language": "Audio language", "languages": "All audio languages"}
LANGUAGE_NAMES = {"en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian", "ja": "Japanese"}


class FrameGrabDialog(QuickDialog):
    """Pick a moment in a video and take that frame at full quality as artwork. The same moment can also be used for
    the selected files or for every file in the list; the window then returns the time and the caller takes the frames."""

    PREVIEW_WIDTH = 480

    def __init__(self, path, info, selected=1, total=1, parent=None):
        super().__init__(tr("Grab a frame"), parent, size=(600, 600), minimum=(540, 560))
        self.path, self.stream, self.duration = path, info["stream"], info["duration"]
        self.selection = None
        self.seconds = self.duration * 0.2
        self.requested = None
        self.alive = True
        self.workers = set()
        self.scopes = [{"value": "current", "label": tr("This file")}]
        if selected > 1:
            self.scopes.append({"value": "selected", "label": tr("Selected files ({v0})").format(v0=selected)})
        if total > 1:
            self.scopes.append({"value": "all", "label": tr("All files in the list ({v0})").format(v0=total)})
        self.maximum = max(int(self.duration) - 1, 0)
        self.position = min(int(self.seconds), self.maximum)
        words = {"title": tr("Grab a frame"), "summary": tr("Choose a moment in {v0}. The frame is taken at full resolution.").format(v0=Path(path).name),
                 "loading": tr("Loading preview…"), "back": tr("−5 s"), "forward": tr("+5 s"), "position": tr("Moment in the video"),
                 "scope": tr("Take this frame from"), "scopeTip": tr("Uses the same moment in each file. Shorter files use their last second."),
                 "use": tr("Use this frame"), "cancel": tr("Cancel")}
        self.set_state(maximum=self.maximum, scope="current", preview="", info="", canUse=True)
        self.show_qml("FrameGrab", words, scopes=self.scopes)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(200)
        self.debounce.timeout.connect(self.request_preview)
        self.position_changed(self.position)

    @Slot(int)
    def set_position(self, value):
        """Move to `value` seconds, kept within the video, as the slider and the ±5 s buttons do."""
        value = max(0, min(int(value), self.maximum))
        if value != self.position:
            self.position = value
            self.position_changed(value)

    @Slot(int)
    def step(self, seconds):
        self.set_position(self.position + seconds)

    @Slot(str)
    def choose_scope(self, value):
        self.set_state(scope=value)

    def position_changed(self, value):
        self.seconds = float(value)
        self.set_state(position=value, time=f"{timestamp(value)} / {timestamp(self.duration)}")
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
        image = QImage()
        if image.loadFromData(data):
            self.set_state(preview=self.view.images.put("frame", image), info="")

    @Slot(str)
    def failed(self, error):
        if self.alive:
            self.set_state(info=tr(error), canUse=True)

    def scope(self):
        return self.state["scope"]

    @Slot()
    def use_frame(self):
        if not self.state["canUse"]:
            return
        if self.scope() != "current":
            self.accept()
            return
        seconds = self.seconds
        self.set_state(canUse=False, info=tr("Taking the full-quality frame…"))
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


class ArtworkPicker(QuickDialog):
    """Browse artwork from the matched source (and TVmaze for TV) as a thumbnail grid; the selected image is downloaded at full resolution for the preview."""

    def __init__(self, options, client, parent=None):
        super().__init__(tr("Choose artwork"), parent, size=(940, 640), minimum=(720, 480))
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
        self.thumbnail_requests = set()
        codes = []
        for option in self.options:
            code = option.get("iso_639_1") or ""
            if code not in codes:
                codes.append(code)
        # The choices are numbered, as "All languages" and "No language" both show every image, as they always have.
        self.language_codes = ["", *codes]
        self.languages = [{"value": "0", "label": tr("All languages")}] + [
            {"value": str(number), "label": tr(LANGUAGE_NAMES.get(code, code or "No language"))} for number, code in enumerate(codes, 1)]
        self.tiles = RowModel(["path", "size", "language", "code", "thumb"], self)
        self.thumbs = {}
        self.words = {"title": tr("Choose artwork"), "summary": tr("Pick an image to preview it at full size."), "language": tr("Language"),
                      "count": tr("{v0} images · largest first").format(v0=len(self.options)), "use": tr("Use this image"), "cancel": tr("Cancel")}
        self.set_state(language="0", currentIndex=-1, previewSource="", previewText=tr("Select an image to preview it at full resolution"),
                       info="", canUse=False)
        self.show_qml("ArtworkPicker", self.words, scheme="artwork", tiles=self.tiles, languages=self.languages)
        self.view.setObjectName("artworkOptions")
        self.apply_filter()
        for option in self.options:
            self.request_thumbnail(option["file_path"])

    @Slot(str)
    def choose_language(self, value):
        self.set_state(language=value)
        self.apply_filter()

    def tile(self, option):
        code = option.get("iso_639_1") or ""
        size = tr("{v0} × {v1}").format(v0=option['width'], v1=option['height']) if option.get("width") and option.get("height") else tr(option.get("label", "Unknown size"))
        return {"path": option["file_path"], "size": size, "language": tr(LANGUAGE_NAMES.get(code, code or "No language")),
                "code": code, "thumb": self.thumbs.get(option["file_path"], "")}

    def apply_filter(self):
        """Show the images in the chosen language, keeping the selected one selected when it is still shown."""
        code = self.language_codes[int(self.state["language"])]
        self.tiles.set_rows([self.tile(option) for option in self.options if not code or (option.get("iso_639_1") or "") == code])
        paths = [row["path"] for row in self.tiles.rows]
        row = paths.index(self.current_path) if self.current_path in paths else 0 if paths else -1
        self.set_state(currentIndex=row)
        self.preview_row(row)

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
        self.thumbs[path] = self.view.images.put(f"thumb{len(self.thumbs)}", pixmap.toImage())
        for row, tile in enumerate(self.tiles.rows):
            if tile["path"] == path:
                self.tiles.update(row, thumb=self.thumbs[path])

    @Slot(int)
    def preview_row(self, row):
        if not 0 <= row < len(self.tiles.rows):
            return
        self.set_state(currentIndex=row)
        path = self.tiles.rows[row]["path"]
        if path == self.current_path and (self.worker is not None or self.selection is not None):
            return
        self.current_path = path
        self.selection = None
        self.set_state(canUse=False, info="")
        self.show_preview("", tr("Downloading the full-resolution image…"))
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
        image = QImage()
        if error or not data:
            self.show_preview("", tr("Preview unavailable"))
            self.set_state(info=tr(error))
            return
        if not image.loadFromData(data):
            self.show_preview("", tr("Could not decode image"))
            return
        self.selection = (data, image_type)
        self.selection_source = self.sources.get(path) or self.client.source
        self.show_preview(self.view.images.put("preview", image), "")
        code = next((option.get("iso_639_1") or "" for option in self.options if option["file_path"] == path), "")
        language = tr(LANGUAGE_NAMES.get(code, "no language"))
        self.set_state(info=tr("{v0} × {v1} pixels · {v2}. Images are embedded at this size.").format(v0=image.width(), v1=image.height(), v2=language),
                       canUse=True)

    def show_preview(self, source, text):
        self.set_state(previewSource=source, previewText=text)

    @Slot()
    def use_image(self):
        if self.selection is not None:
            self.accept()

    @Slot(int)
    def accept_double_click(self, row):
        if self.selection is not None and 0 <= row < len(self.tiles.rows) and self.tiles.rows[row]["path"] == self.current_path:
            self.accept()

    def done(self, result):
        self.alive = False
        super().done(result)


class PosterSetDialog(QuickDialog):
    """Map downloaded image files to a show's or movie's poster destinations before writing them."""

    def __init__(self, images, targets, resolve_target, apply_callback, parent=None):
        super().__init__(tr("Import poster set"), parent, size=(860, 680), minimum=(620, 480))
        self.images = list(images)
        self.target_options = [{"value": "skip", "label": tr("Don't import this image")}, *targets]
        self.resolve_target = resolve_target
        self.apply_callback = apply_callback
        self.rows = RowModel(("name", "thumb", "details", "target", "choices", "destination", "existing"), self)
        self.entries = []
        self.show_qml("PosterSetImport", {
            "title": tr("Import poster set"),
            "summary": tr("Choose a destination for each poster. Nothing is written until you apply this set."),
            "mapTip": tr("Season numbers in filenames are assigned automatically when they are unambiguous. "
                         "Other images start as “Don't import this image”."),
            "addSeason": tr("Add season"),
            "apply": tr("Apply now"),
            "applyTip": tr("Save the posters now, named for the files as they will be once applied."),
            "queue": tr("Save with video"),
            "queueTip": tr("Save the posters when this show's or movie's files are applied, so they are named for "
                           "the files' final names and labels."),
            "cancel": tr("Cancel"),
            "duplicate": tr("Each destination can have only one poster in this set."),
            "existing": tr("Existing poster files are shown below; applying will ask before replacing them."),
        }, posterRows=self.rows)
        for index, image in enumerate(self.images):
            full = QImage.fromData(image["data"])
            thumbnail = full.scaled(
                QSize(74, 108), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            thumb = self.view.images.put(f"poster-set-{index}", thumbnail)
            details = " · ".join(part for part in (
                tr("{v0} × {v1} px").format(v0=full.width(), v1=full.height()) if not full.isNull() else "",
                "PNG" if image["type"] == "png" else "JPEG", size_text(len(image["data"]))) if part)
            target = f"season:{image['season']}" if image["season"] is not None else "skip"
            if target not in {option["value"] for option in self.target_options}:
                target = "skip"
            row = {"name": image["name"], "thumb": thumb, "details": details, "target": target,
                   "choices": self.target_options, "destination": "", "existing": ""}
            self.entries.append({"image": image, "target": target, "place": None, "existing": []})
            self.rows.set_rows([*self.rows.rows, row])
            self._update_row(index, target)
        self._publish()

    def _update_row(self, index, target):
        place = self.resolve_target(target, self.images[index]) if target != "skip" else None
        self.entries[index]["target"] = target
        self.entries[index]["place"] = place
        existing = place["existing"] if place else []
        self.entries[index]["existing"] = existing
        destination = tr("Saves as {v0}").format(v0=place["destination"]) if place else tr("Not imported")
        existing_text = "\n".join(str(path) for path in existing)
        self.rows.update(index, target=target, destination=destination, existing=existing_text)
        self._publish()

    @Slot(int, str)
    def assign_row(self, index, target):
        if 0 <= index < len(self.entries) and target in {option["value"] for option in self.target_options}:
            self._update_row(index, target)

    @Slot()
    def add_season(self):
        number, accepted = QInputDialog.getInt(self, tr("Add season"), tr("Season number"), 1, 0, 999)
        if not accepted:
            return
        value = f"season:{number}"
        if value not in {option["value"] for option in self.target_options}:
            self.target_options.append({"value": value, "label": tr("Season {v0} poster").format(v0=number)})
            self.changed.emit()
            for index, entry in enumerate(self.entries):
                self.rows.update(index, choices=self.target_options)

    def _publish(self):
        chosen = [entry["target"] for entry in self.entries if entry["target"] != "skip"]
        duplicate = len(chosen) != len(set(chosen))
        count = len(chosen)
        self.set_state(
            canApply=count > 0 and not duplicate,
            assigned=tr("{v0} poster assigned").format(v0=count) if count == 1
            else tr("{v0} posters assigned").format(v0=count),
            duplicate=duplicate,
        )

    @Slot(bool)
    def apply_set(self, queue=False):
        if not self.state["canApply"]:
            return
        for index, entry in enumerate(self.entries):
            if entry["target"] != "skip":
                self._update_row(index, entry["target"])
        assigned = [entry for entry in self.entries if entry["target"] != "skip"]
        if any(entry["place"] is None for entry in assigned):
            QMessageBox.warning(self, tr("Could not apply poster set"), tr("MediaFlo could not tell which folder it goes in."))
            return
        existing = [path for entry in assigned for path in entry["existing"]]
        remove_alternates = False
        action = tr("Save with video") if queue else tr("Apply now")
        if existing:
            box = QMessageBox(QMessageBox.Icon.Warning, tr("Replace existing posters?"),
                              tr("The poster set will replace or add files at these destinations. "
                                 "Undo can restore files that are replaced or removed."),
                              QMessageBox.StandardButton.NoButton, self)
            alternate_files = [path for entry in assigned for path in entry["existing"]
                               if path.suffix.casefold() != Path(entry["place"]["destination"]).suffix.casefold()]
            checkbox = None
            if alternate_files:
                checkbox = QCheckBox(tr("Remove existing posters with a different file extension"))
                checkbox.setChecked(True)
                box.setCheckBox(checkbox)
            box.setDetailedText("\n".join(str(path) for path in existing))
            apply_button = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
            cancel_button = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(cancel_button)
            box.setEscapeButton(cancel_button)
            box.exec()
            if box.clickedButton() is not apply_button:
                return
            remove_alternates = bool(checkbox and checkbox.isChecked())
        assignments = [{"target": entry["target"], "folder": entry["place"]["folder"], "stem": entry["place"]["stem"],
                        "data": entry["image"]["data"], "type": entry["image"]["type"]} for entry in assigned]
        try:
            self.apply_callback(assignments, remove_alternates, queue)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Could not apply poster set"), str(error))
            return
        self.accept()


def release_notes():
    try:
        changelog = Path(__file__).with_name("CHANGELOG.md").read_text(encoding="utf-8")
        _, marker, notes = changelog.partition(f"## {__version__}\n")
        return notes.split("\n## ", 1)[0].strip() if marker else "Release notes unavailable."
    except OSError:
        return "Release notes unavailable."


# The services and programs MediaFlo uses or links to, with their websites.
SERVICE_SITES = (("ThePosterDB", "https://theposterdb.com"), ("FFmpeg", "https://ffmpeg.org"), ("MKVToolNix", "https://mkvtoolnix.download"))


def source_credit_lines(disabled=()):
    """(source, the credit each metadata source asks for), with links, leaving out the built-in sources `disabled`.
    TMDB's notice is the one its API terms require word for word, and TheTVDB's is the one it suggests."""
    return tuple(line for line in all_credit_lines() if line[0] not in disabled)


def all_credit_lines():
    link = lambda url, text: f"<a href='{url}'>{html.escape(text)}</a>"
    return (("tmdb", tr("This application uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.")
             + " " + link("https://www.themoviedb.org", "themoviedb.org")),
            ("tvdb", tr("Metadata provided by TheTVDB. Please consider {v0} or {v1}.").format(
                v0=link("https://thetvdb.com", tr("adding missing information")), v1=link("https://thetvdb.com/subscribe", tr("subscribing")))
             + " " + tr("MediaFlo is not affiliated with or endorsed by TheTVDB.")),
            ("tvmaze", tr("TV information provided by {v0}, licensed under {v1}.").format(
                v0=link("https://www.tvmaze.com", "TVmaze"), v1=link("https://creativecommons.org/licenses/by-sa/4.0/", "CC BY-SA 4.0"))
             + " " + tr("MediaFlo is not affiliated with or endorsed by TVmaze.")),
            *plugin_credit_lines())


def plugin_credit_lines():
    """(source, credit) for each metadata source a plugin supplies, in the plugin's words with a link to its site."""
    from . import plugin_metadata

    lines = []
    for found in plugin_metadata.sources():
        text = html.escape(found.attribution) + " " + html.escape(tr("Supplied by the {v0} plugin; see its Information button for the provider's terms.").format(v0=found.plugin.name))
        if found.site:
            text += " " + f"<a href='{html.escape(found.site, quote=True)}'>{html.escape(found.site.split('//', 1)[1].rstrip('/'))}</a>"
        lines.append((found.identifier, text))
    return tuple(lines)


def plugin_source_label(found):
    """How the preferred-source list names a plugin's source, such as "AniDB (plugin, TV only)"."""
    return tr("{v0} (plugin, {v1})").format(v0=found.name, v1=source_covers(found))


def source_covers(found):
    return {("movie",): tr("movies only"), ("tv",): tr("TV only")}.get(found.kinds, tr("movies and TV"))


def source_credits_card(disabled=()):
    """Each metadata source's logo beside the credit it asks for. The logos are kept smaller than MediaFlo's own, as
    TMDB's terms require."""
    card = SettingsCard(tr("Metadata sources"), tr("Titles, details, and artwork come from these services, depending on the sources you use."))
    for source, text in source_credit_lines(disabled):
        card.add_credit(Picture("logo", source, 18), text)
    card.add_text(Static(tr("These names and logos belong to their owners and are shown only to credit where the data comes from. "
                            "Showing them does not mean that any of these services endorses, certifies, or approves MediaFlo."), role="hint"))
    return card


def tools_card():
    """The programs MediaFlo runs, whether it can find each one, and what is missing without it."""
    card = SettingsCard(tr("Tools"), tr("Programs MediaFlo runs to read and write your videos."))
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
        status = f"<span style='color: {tint(level, 1)}'>●</span> <b>{html.escape(state)}</b>{details}"
        card.add_text(Static(status, rich=True), label=name, note=use if location else use + " " + missing)
    # What MediaFlo itself runs on, worth giving when reporting a problem.
    from . import runtime
    where = tr("Included with MediaFlo") if runtime.bundled() else tr("This computer's")
    dot = f"<span style='color: {tint('ready', 1)}'>●</span>"
    card.add_text(Static(f"{dot} <b>{html.escape(where)}</b> · {html.escape(tr('version {v0}').format(v0=runtime.python_version()))}", rich=True),
                  label="Python", note=tr("Runs MediaFlo and its plugins' Python parts."))
    qt, pyside = runtime.qt_versions()
    card.add_text(Static(f"{dot} <b>{html.escape(tr('version {v0}').format(v0=qt))}</b> (PySide6 {html.escape(pyside)})", rich=True),
                  label="Qt", note=tr("Draws MediaFlo's windows and plugins."))
    return card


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


def source_logo_files(source):
    """A metadata source's logo for QML: the file addresses of its versions for a light and a dark background (empty
    for a source without one), its website, name, and tooltip."""
    from .source_logos import logo_files, site
    light, dark = logo_files(source) or (None, None)
    name = SOURCE_NAMES[source]
    return {"light": light.as_uri() if light else "", "dark": dark.as_uri() if dark else "", "site": site(source),
            "name": name, "tip": tr("Open on {v0}").format(v0=name)}


def theme_choices():
    return [(tr(label), mode) for label, mode in (("Follow system", "system"), ("Light", "light"), ("Dark", "dark"))]


def button_label_choices():
    """The Button labels choices in Settings and the welcome window, in appsettings.BUTTON_LABELS order."""
    return [(tr("Icons and labels"), "labels"), (tr("Icons only"), "icons"), (tr("Adaptive"), "adaptive")]


def save_button_labels(settings, mode):
    """Keep how buttons show their labels and show it now, in MediaFlo and its plugins."""
    from .quick import Theme
    if mode in appsettings.BUTTON_LABELS:
        settings.setValue(appsettings.BUTTON_LABELS_SETTING, mode)
        Theme.shared().set_button_labels(mode)


REMOTE_APP_URL = "https://github.com/mjtappert/MediaFlo-Remote/releases/latest"


def plugin_showcase():
    """The plugins the setup shows, from the plugin index bundled with MediaFlo (plugin_index.py), with their logos in
    assets/plugins."""
    shown = []
    for entry in plugin_index.load_bundled():
        logo = plugin_index.logo_file(entry)
        if logo is not None:
            shown.append({"id": entry["id"], "name": entry["name"], "repository": entry["repository"],
                          "color": entry["color"], "text": plugin_index.localized(entry)[0], "logo": logo.as_uri()})
    return shown


class WelcomeDialog(QuickDialog):
    """The welcome and setup, in four steps: the disclaimer and appearance, metadata keys and what applying writes,
    MediaFlo Remote, and plugins and automation. `mode` is "welcome" (the first run, or from Settings) or "setup" (once
    after an upgrade, without the disclaimer). `keys` holds what is typed for each source; the theme and button labels
    take effect as they are picked, the rest when the window closes."""

    def __init__(self, settings, parent=None, mode="welcome"):
        super().__init__(tr("Welcome to MediaFlo"), parent, size=(620, 760), minimum=(580, 480))
        close_only(self)
        self.settings = settings
        self.keys = {"tmdb": keystore.load_key(settings), "tvdb": keystore.load_key(settings, "tvdb")}
        fields = [{"source": "tmdb", "text": self.keys["tmdb"], "placeholder": tr("Enter your TMDB API key"), "name": tr("TMDB API key"),
                   **source_logo_files("tmdb")},
                  {"source": "tvdb", "text": self.keys["tvdb"], "placeholder": tr("Enter your TheTVDB API key"), "name": tr("TheTVDB API key"),
                   **source_logo_files("tvdb")}]
        credits = [{"text": text, **source_logo_files(source)} for source, text in source_credit_lines()]
        appearance = {"theme": settings.value("appearance", "system", type=str), "buttonLabels": appsettings.button_labels(settings),
                      "themes": [{"label": label, "value": mode} for label, mode in theme_choices()],
                      "labels": [{"label": label, "value": mode} for label, mode in button_label_choices()],
                      "preview": [{"text": tr("Add files"), "icon": "add"}, {"text": tr("Scan folder"), "icon": "folder"},
                                  {"text": tr("Undo"), "icon": "undo"}, {"text": tr("Settings"), "icon": "settings"}]}
        # What applying writes, as Settings → Saving files offers it.
        self.write_mode = appsettings.write_mode(settings)
        modes = [{"label": tr("Embedded only: tags and artwork inside the video"), "value": "embed"},
                 {"label": tr("Embedded, and artwork images beside the video"), "value": "embed_images"},
                 {"label": tr("Embedded, artwork images, and an .nfo file beside the video"), "value": "embed_images_nfo"},
                 {"label": tr("Only artwork images and an .nfo file beside it: the video isn't changed"), "value": "images_nfo"}]
        if self.write_mode == "embed_nfo":
            modes.insert(1, {"label": tr("Embedded, and an .nfo file beside the video"), "value": "embed_nfo"})
        words = {"title": tr("Welcome to MediaFlo"), "logo": (Path(__file__).with_name("assets") / "mediaflo.svg").as_uri(),
                 "logoName": tr("MediaFlo logo"), "before": tr("Before you start"), "disclaimer": disclaimer_text(),
                 "stepOf": tr("Step %1 of %2"), "setUp": tr("Set up"), "next": tr("Next"), "back": tr("Back"),
                 "skip": tr("Skip setup"), "skipTip": tr("Close and keep what was chosen so far. Settings → General can open this again."),
                 "setupTitle": tr("A quick setup"),
                 "setupOnce": tr("This shows up once, to help with what's new."),
                 "setupOnceHint": tr("Many settings and features have been added to MediaFlo recently. These few steps go through the "
                                     "main ones; skip them if you're set. You can open them again from Settings → General."),
                 "setupCovers": tr("What setup covers"),
                 "setupCoversHint": tr("A few steps, each optional. Everything here can be changed later in Settings."),
                 "coversMetadata": tr("Metadata keys, and what applying saves: inside the video, beside it, or both."),
                 "coversRemote": tr("MediaFlo Remote, to see and control MediaFlo from your other computers and your phone."),
                 "coversMore": tr("Plugins, automation, and AutomationFlo."),
                 "appearance": tr("Appearance"),
                 "appearanceHint": tr("Choose how MediaFlo looks. You can change this later in Settings → General."),
                 "theme": tr("Theme"), "buttonLabels": tr("Button labels"),
                 "labelsHint": tr("Icons only names each button in its tooltip. Adaptive drops the labels as the window narrows. Plugins follow this too."),
                 "metadataTitle": tr("Metadata"),
                 "keys": tr("Metadata keys"),
                 "keysHint": tr("Movies need a TMDB or TheTVDB key. TVmaze searches TV without one. You can change this later in Settings → Matching & metadata."),
                 "writing": tr("What applying writes"),
                 "writingHint": tr("Where the titles, details, and artwork MediaFlo finds are saved. You can change this later in Settings → Saving files."),
                 "writingNote": tr("Tags and artwork inside the video travel with it to any player. Images and .nfo files beside it are "
                                   "what Plex, Jellyfin, and Kodi® read, and with them alone the video is never written to, except to make "
                                   "an MP4 fast start when Keep MP4s fast start is on. The Artwork tab can still leave out the images for "
                                   "some files."),
                 "sources": tr("Metadata sources"),
                 "sourcesHint": tr("Titles, details, and artwork come from these services, depending on the sources you use."),
                 "sourcesNote": tr("These names and logos belong to their owners and are shown only to credit where the data comes from. "
                                   "Showing them does not mean that any of these services endorses, certifies, or approves MediaFlo."),
                 "start": tr("Get started"),
                 "remote": tr("MediaFlo Remote"),
                 "remoteShare": tr("Share this MediaFlo"),
                 "remoteHint": tr("See and control this MediaFlo from your other computers and your phone or tablet: follow and run "
                                  "automation, match and apply files in the queue, and use plugins. It works while MediaFlo is "
                                  "running here, in its window or the tray, and only with this computer's pairing code."),
                 "remoteTailscale": tr("Over Tailscale, from anywhere"),
                 "remoteTailscaleHint": tr("Needs Tailscale on this computer and the other device, signed in to the same tailnet. "
                                           "Nothing is opened to the internet."),
                 "remoteLan": tr("On my local network"),
                 "remoteLanHint": tr("For devices on the same Wi-Fi or wired network, encrypted with this computer's own certificate."),
                 "remotePhone": tr("The phone app"),
                 "remotePhoneHint": tr("MediaFlo Remote for Android and iOS is free. Install it, then pair it by scanning this "
                                       "computer's QR code. Other computers use MediaFlo's own Remote window (Ctrl+Shift+R)."),
                 "remoteApp": tr("Get the phone app"), "remoteAppTip": REMOTE_APP_URL,
                 "remotePair": tr("Pair a phone…"),
                 "remotePairTip": tr("After this window, open Settings → Remote access with the QR code to scan in MediaFlo Remote."),
                 "remoteLater": tr("You can turn these on or off later in Settings → Remote access."),
                 "moreTitle": tr("Plugins and automation"),
                 "moreHint": tr("Three more things MediaFlo can do. Each button closes this window and opens what it names."),
                 "plugins": tr("Plugins"),
                 "pluginsHint": tr("Plugins add their own windows and tools to MediaFlo, and MediaFlo checks for their updates. "
                                   "Pick one to install it from GitHub."),
                 "pluginsOpen": tr("Open Settings → Plugins"),
                 "pluginsInstall": tr("Opens Settings → Plugins with %1 filled in, ready to install."),
                 "automation": tr("Automation"),
                 "automationHint": tr("Apply new files in folders you choose without opening each one: MediaFlo matches them, applies "
                                      "those it's sure of, and leaves the rest in the queue for you to check. It runs while MediaFlo "
                                      "is open or in the tray."),
                 "automationOpen": tr("Open Settings → Automation"),
                 "flowHint": tr("A map of how files move into, through, and out of MediaFlo: the folders it watches, the queue, "
                                "plugins, and where files end up. Open it any time with Ctrl+Shift+F."),
                 "flowOpen": tr("Open AutomationFlo")}
        shared = remote.options(settings)
        self.remote = {"tailscale": shared.enabled and shared.tailscale, "lan": shared.enabled and shared.lan}
        self.remote_port = shared.port
        # What lets other devices past this computer's firewall: Windows Firewall's prompt, or a ufw command on Linux.
        firewall = {"kind": "", "command": ""}
        if sys.platform == "win32":
            firewall["kind"] = "windows"
        elif sys.platform.startswith("linux"):
            firewall = {"kind": "linux", "command": remote.linux_firewall_command(shared.port, remote.lan_networks())}
        self.firewall = firewall
        self.firewall_command = firewall["command"]
        words.update({
            "firewall": tr("Firewall"),
            "firewallWindows": tr("Windows blocks other computers until MediaFlo is allowed. This asks for an administrator's "
                                  "permission and lets in only computers on your Tailscale network, and your local network "
                                  "when that is on, on MediaFlo's port."),
            "firewallAllow": tr("Allow through Windows Firewall"),
            "firewallLinux": tr("If this computer runs a firewall, such as ufw, it drops connections from your phone without saying "
                                "so. Run this in a terminal to let in your local network on MediaFlo's port."),
            "firewallCopy": tr("Copy"), "firewallCopyTip": tr("Copy the firewall command"), "firewallCopied": tr("Copied")})
        self.pair_after = False
        # A page of Settings, or "flow" for AutomationFlo, to open after this window, and a plugin's repository to
        # fill in on Settings → Plugins.
        self.open_page_after = ""
        self.repository_after = ""
        showcase = plugin_showcase()
        self.show_qml("Welcome", words, keyFields=fields, credits=credits, appearance=appearance, remoteChoice=dict(self.remote),
                      firewall=firewall, showcase=showcase, writeModes={"selected": self.write_mode, "options": modes}, mode=mode if mode in ("welcome", "setup") else "welcome")

    @Slot(str, str)
    def set_key(self, source, text):
        self.keys[source] = text

    @Slot(str, bool)
    def set_remote(self, way, on):
        """Turn sharing this MediaFlo over Tailscale or on the local network on or off, saved when the window closes."""
        if way in self.remote:
            self.remote[way] = bool(on)

    @Slot(str)
    def set_write_mode(self, mode):
        """Choose what applying writes, saved when the window closes."""
        if mode in appsettings.WRITE_MODE_PARTS:
            self.write_mode = mode

    @Slot()
    def pair_phone(self):
        """Close, then show the pairing QR code in Settings → Remote access, with sharing turned on."""
        if not any(self.remote.values()):
            self.remote["tailscale"] = True
        self.pair_after = True
        self.accept_dialog()

    @Slot()
    def allow_firewall(self):
        """Ask Windows to let other computers reach MediaFlo's port, on the local network too when that is chosen."""
        remote.allow_through_firewall(self.remote_port, self.remote["lan"], self.remote["tailscale"] or not self.remote["lan"])

    @Slot()
    def copy_firewall(self):
        QGuiApplication.clipboard().setText(self.firewall_command)

    @Slot(str)
    def install_after(self, repository):
        """Close, then open Settings → Plugins with `repository` filled in to install."""
        if any(entry["repository"] == repository for entry in plugin_showcase()):
            self.repository_after = repository
            self.open_page_after = "plugins"
            self.accept_dialog()

    @Slot(str)
    def open_after(self, page):
        """Close, then open `page` of Settings ("plugins", "automation") or AutomationFlo ("flow")."""
        if page in ("plugins", "automation", "flow"):
            self.open_page_after = page
            self.accept_dialog()

    @Slot(str)
    def set_theme(self, mode):
        from .theme import ThemeController
        ThemeController.shared(QApplication.instance(), self.settings).set_mode(mode)

    @Slot(str)
    def set_button_labels(self, mode):
        save_button_labels(self.settings, mode)

    def accept(self):
        """Save any keys that were entered, and the other choices. Empty fields leave a saved key alone."""
        for source in ("tmdb", "tvdb"):
            if self.keys[source].strip():
                keystore.save_key(self.settings, self.keys[source].strip(), source)
        if self.write_mode != appsettings.write_mode(self.settings):
            appsettings.set_write_mode(self.settings, self.write_mode)
        shared = remote.options(self.settings)
        on = any(self.remote.values())
        if on or shared.enabled:
            # Each way lets in only its own devices: over the local network alone, computers on the tailnet are refused.
            remote.save_options(self.settings, on, shared.port, shared.code or remote.ensure_code(self.settings), shared.plugins,
                                lan=self.remote["lan"], tailscale=self.remote["tailscale"])
        super().accept()


# Raised when the setup gains steps worth showing to everyone once more, after an upgrade.
SETUP_VERSION = 1


def welcome_mode(settings):
    """"welcome" on the first run, "setup" once after an upgrade to a MediaFlo with a newer setup, otherwise ""."""
    if not settings.value("legal/disclaimer_accepted", False, type=bool):
        return "welcome"
    if settings.value("setup/version", 0, type=int) < SETUP_VERSION:
        return "setup"
    return ""


def show_welcome(parent, settings, mode="welcome"):
    """Show the welcome and setup, then what was asked for at its end: pairing a phone, a page of Settings, or
    AutomationFlo."""
    dialog = WelcomeDialog(settings, parent, mode)
    dialog.exec()
    pair, page, repository = dialog.pair_after, dialog.open_page_after, dialog.repository_after
    dialog.deleteLater()
    settings.setValue("legal/disclaimer_accepted", True)
    settings.setValue("setup/key_notice_shown", True)
    settings.setValue("setup/version", SETUP_VERSION)
    # Sharing chosen here starts now, and Pair a phone… goes on to the QR code.
    if hasattr(parent, "update_remote_server"):
        parent.update_remote_server()
    if pair and hasattr(parent, "configure"):
        QTimer.singleShot(0, parent, lambda: parent.configure(page="remote", pairing=True))
    elif page == "flow" and hasattr(parent, "show_flow_window"):
        QTimer.singleShot(0, parent, parent.show_flow_window)
    elif page and hasattr(parent, "configure"):
        QTimer.singleShot(0, parent, lambda: parent.configure(page=page, repository=repository))


def show_welcome_once(parent, settings):
    """Show the welcome on the first run, or the setup once after an upgrade. Returns True if either was shown."""
    mode = welcome_mode(settings)
    if not mode:
        return False
    show_welcome(parent, settings, mode)
    return True


def natural_filename_key(name):
    return tuple((1, int(part)) if part.isdecimal() else (0, part.casefold()) for part in re.split(r"(\d+)", name))


DEFAULT_PATTERN = "<Original>"


class BatchRenameDialog(WindowSizes, QuickDialog):
    """Rename the selected files from one pattern with a counter, then a list of steps that change the name, in an order the
    user can sort and drag. The pattern, counter, steps, and options are plain attributes changed through the set_* slots;
    `plan` is what accepting renames."""

    SORTS = (("Original name: A–Z", "original_asc"), ("Original name: Z–A", "original_desc"), ("{v0}: A–Z", "new_asc"),
             ("{v0}: Z–A", "new_desc"), ("Original queue order", "queue"))
    # The step a menu adds, by kind.
    NEW_STEPS = {"replace": ReplaceStep, "remove": RemoveStep, "insert": InsertStep, "case": CaseStep, "separators": SeparatorStep}

    inserted = Signal(int)
    SIZE_KEY = "batch_rename/window_size"

    def __init__(self, items, peers, options, include_subtitles, parent=None, settings=None, app=False):
        # As its own app, RenameFlo, the window carries that name and its logo.
        super().__init__("RenameFlo" if app else tr("Batch rename files"), parent, size=(980, 840), minimum=(820, 700))
        self.app = app
        if app:
            self.setWindowIcon(QIcon(str(plugin_apps.renameflo().logo)))
        # Relative to the screen, as the subtitle cleanup window is, so the title bar stays below the desktop's bar on a short screen.
        self.standard_size, minimum = screen_standard_size(parent.screen() if parent is not None else None, 980, 780, 0.82, 0.8, (760, 520))
        self.setMinimumSize(minimum)
        self.settings = settings
        self.items = list(items)
        self.queue_order = list(items)
        # The files in MediaFlo's list, which the window may be given none of; the ones dropped on it are added to its own list only.
        self.queue_items = list(peers)
        self.dropped = {}
        self.dropping = False
        self.scanning = 0
        self.notice = ""
        self.opened_empty = not self.items
        self.options = options
        self.include_subtitles = include_subtitles
        self.plan = []
        self.preview = None
        self.pattern = DEFAULT_PATTERN
        self.start, self.digits, self.step = 1, 2, 1
        # Where the folders a pattern with / names start: each file's folder, or the save location in Settings.
        self.folders_from = "file"
        self.extension_mode, self.extension = "keep", ""
        self.save_location = settings.value("output/directory", "", type=str).strip() if settings is not None else ""
        self.share_numbers = True
        self.per_folder = False
        self.steps = []
        self.sort = "original_asc"
        self.excluded = set()
        self.current_row = -1
        self.message = ""
        self.suggested = ""
        self.upper = bool(settings.value("filenames/upper_case_details", False, type=bool)) if settings is not None else False
        self.context = TokenContext(self.upper)
        self.reading = set()
        # The labels to give every included file, from the labels in Settings, and the ones every file has to start with, so
        # a label taken off the menu is taken off the files' own labels too.
        self.labels = self.common_labels = tuple(label for label in self.label_presets() if self.items and all(label in item.labels for item in self.items))
        self.keep_labels = False
        self.library_root = ""
        self.menus = []
        # The pattern can start from the show's name, read from the files' names; the choice is remembered. When that
        # gives nothing, the setup used last time comes back.
        self.show_from_names = settings.value("batch_rename/show_from_names", True, type=bool) if settings is not None else True
        if self.show_from_names:
            self.suggested = self.suggested_pattern()
            self.pattern = self.suggested
        last = load_last(settings) if settings is not None and not self.suggested else None
        if last is not None:
            self.use_setup(last, with_labels=bool(last.labels or last.keep_labels))
        if self.opened_empty and not self.pattern.strip():
            self.pattern = DEFAULT_PATTERN
        self.opening_pattern = self.pattern
        self.model = RowModel(("number", "original", "cleaned", "folders", "target", "noName", "subtitles", "included", "muted", "pill", "pillTip", "pillLevel"), self)
        self.step_model = RowModel(("kind", "active", "find", "replace", "regex", "matchCase", "mode", "text", "count", "where", "position",
                                    "caseMode", "toSpaces", "collapse", "trim", "problem"), self)
        series = next((item.query for item in self.items if item.kind == "tv" and item.query), "Firefly")
        new_label = tr("New name")
        sorts = [{"label": tr(label).format(v0=new_label), "value": value} for label, value in self.SORTS]
        words = {"title": "RenameFlo" if app else (tr("Rename selected files") if self.items else tr("Rename files")), "pattern": tr("Pattern"), "counter": tr("Counter"), "options": tr("Options"),
                 "example": tr("Example: {v0} - S01E<Inc Nr:01>").format(v0=series),
                 "showFromNames": tr("Start with the show's name from the filenames"),
                 "showFromNamesTip": tr("Read the show, season, and first episode from the files' names or folders, as in Firefly - S01E<Inc Nr:05>."),
                 "start": tr("Start"), "digits": tr("Digits"), "step": tr("Step"),
                 "insertToken": tr("Insert token ▾"), "labelsMenu": tr("Labels ▾"), "chosenLabels": tr("Labels:"), "noLabels": tr("None chosen"),
                 "labelsTip": tr("Add labels, such as {quality} or [HDR], to every file renamed. They go where <Labels> is in the pattern, or after the name."),
                 "keepLabels": tr("Keep labels already in the name"),
                 "keepLabelsTip": tr("Keep the resolution, bracketed tags such as [HDR10], and pt1 or part 2 the old name has, after the new name, unless a chosen label says the same."),
                 "windowSize": tr("Window size"), "restartInFolders": tr("Restart in each folder"),
                 "restartTip": tr("Each folder's files are numbered from the start, as in a show folder with a folder for each season."),
                 "counterHint": tr("The counter holds its start and padding; Step sets how much it goes up per file."),
                 "shareNumbers": tr("Give a title's subtitles in each language, and its thumbnail, one number"),
                 "shareNumbersTip": tr("So Title201_eng.srt and Title201_fra.srt get the same number."),
                 "subtitleNote": tr("Matching subtitles: renamed with each video, using your subtitle settings.") if include_subtitles
                 else tr("Matching subtitles: left unchanged; turn subtitle renaming on in the main window."),
                 "steps": tr("Steps"), "addStep": tr("+ Add step ▾"), "presets": tr("Presets ▾"),
                 "noSteps": tr("No steps. A step changes each file's original name, before the pattern, in the order listed."),
                 "stepsHint": tr("Steps change the original name. Add <Original> to the pattern to use them."),
                 "summary": tr("Files are numbered in the order shown. Leave the extension out of the pattern: the Extension option keeps each file's own, changes it, or sets its case. Tags are not changed."),
                 "extension": tr("Extension"), "extensionKeep": tr("Keep"), "extensionChange": tr("Change to…"), "extensionLower": tr("Lowercase"),
                 "extensionUpper": tr("Uppercase"), "extensionField": tr("New extension, such as mkv"),
                 "extensionTip": tr("Change to applies to the videos being renamed only; subtitles and images keep theirs. Lowercase and Uppercase apply to them too. Only the name changes, not what is inside the file."),
                 "foldersFrom": tr("Folders"), "foldersFile": tr("Each file's folder"), "foldersSave": tr("The save location"),
                 "foldersTip": tr("A / in the pattern makes a folder, as in <Show>/Season <Season:00>/<Original>. Missing folders are made."),
                 "foldersNoSave": tr("Set a save location in Settings → Saving files to start folders from it."),
                 "cleanedTip": tr("The original name after the steps, which <Original> puts in the pattern"),
                 "stepDragTip": tr("Drag to change the order the steps are applied in."), "removeStep": tr("Remove this step"),
                 "stepOn": tr("Turn this step on or off"),
                 "replace": tr("Replace"), "remove": tr("Remove"), "insert": tr("Insert"), "changeCase": tr("Change case"), "separators": tr("Separators"),
                 "find": tr("Find"), "replaceWith": tr("Replace with"), "regex": tr("Regular expression"), "matchCase": tr("Match case"),
                 "characters": tr("Characters"), "charactersToRemove": tr("Characters to remove"), "firstCharacters": tr("First characters"),
                 "lastCharacters": tr("Last characters"), "brackets": tr("Text in brackets"), "releaseTags": tr("Release tags"),
                 "howMany": tr("How many"), "text": tr("Text"), "atStart": tr("At the start"), "atEnd": tr("At the end"),
                 "atPosition": tr("At position"), "position": tr("Position"),
                 "titleCase": tr("Title Case"), "lowerCase": tr("lower case"), "upperCase": tr("UPPER CASE"), "sentenceCase": tr("Sentence case"),
                 "toSpaces": tr("Dots and underscores to spaces"), "collapse": tr("Collapse repeated spaces"), "trim": tr("Trim spaces and dashes at the ends"),
                 "sort": tr("Sort:"), "sortFiles": tr("Sort files"), "moveUp": tr("Move up"), "moveDown": tr("Move down"),
                 "dragTip": tr("Drag rows or use Move up/down to reorder. Counters follow the new order."),
                 "include": tr("Rename this file"), "includeAll": tr("Rename every file"),
                 "original": tr("Original"), "new": new_label, "subtitles": tr("Subtitles"),
                 "rename": tr("Rename files"), "cancel": tr("Cancel"),
                 "emptyTitle": tr("Drop videos or folders here"), "emptyHint": tr("Videos, subtitles, and thumbnails, or whole folders of them."),
                 "dropTitle": tr("Drop to add to the list"), "addFiles": tr("Add files…"), "addFilesTip": tr("Add videos and subtitles"),
                 "addFolder": tr("Add folder…"), "addFolderTip": tr("Add the videos in a folder and its subfolders"),
                 "removeRow": tr("Remove from list"), "removeRowTip": tr("Take the selected file out of this window. It is not deleted.")}
        self.set_state(fullScreen=False, maximized=False, windowSize="standard", windowSizes=self.window_size_choices())
        self.update_preview()
        self.show_qml("BatchRename", words, renameRows=self.model, renameSteps=self.step_model, sortOptions=sorts)
        QShortcut(QKeySequence(Qt.Key.Key_F11), self, activated=self.toggle_full_screen)
        self.read_details()
        # The size chosen last time. The window opens Standard otherwise; Maximize and Full screen apply once it is shown.
        self.opening_size = settings.value(self.SIZE_KEY, "standard", type=str) if settings is not None else "standard"
        self.resize(self._preset_size(self.opening_size if self.opening_size in ("small", "large") else "standard"))
        self._sync_window_state()

    @property
    def peers(self):
        """The files a video's subtitles are told apart by: those in MediaFlo's list, and those dropped on this window."""
        known = {id(item) for item in self.queue_items}
        return self.queue_items + [item for item in self.dropped.values() if id(item) not in known]

    # -- the window --------------------------------------------------------------------------------------------------

    @Slot()
    def toggle_full_screen(self, *_args):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def showEvent(self, event):
        super().showEvent(event)
        size, self.opening_size = self.opening_size, "standard"
        if size in ("maximized", "fullScreen"):
            QTimer.singleShot(0, self, lambda: self.setWindowSize(size))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and hasattr(self, "model"):
            self._queue_window_state()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "model"):
            self._queue_window_state()

    def remember_size(self):
        """Keep the window's size for the next time: small, standard, large, maximized, or fullScreen. A size dragged by hand
        is not one of them, and the window opens Standard next time."""
        if self.settings is not None:
            name = self._window_size_name()
            self.settings.setValue(self.SIZE_KEY, name if name in self.WINDOW_SIZES else "standard")

    def done(self, result):
        self.remember_size()
        super().done(result)

    # -- the setup ---------------------------------------------------------------------------------------------------

    def current_setup(self):
        return RenameSetup(self.pattern, self.start, self.digits, self.step, self.share_numbers, self.per_folder, list(self.steps), self.sort,
                           tuple(self.labels), self.keep_labels, self.folders_from, self.extension_mode, self.extension)

    def use_setup(self, setup, with_labels=True):
        self.pattern, self.start, self.digits, self.step = setup.pattern, setup.start, setup.digits, setup.counter_step
        self.share_numbers, self.per_folder, self.steps, self.sort = setup.share, setup.per_folder, list(setup.steps), setup.sort
        self.folders_from = setup.folders_from
        self.extension_mode, self.extension = setup.extension_mode, setup.extension
        if with_labels:
            self.labels, self.keep_labels = tuple(setup.labels), setup.keep_labels

    # -- labels ------------------------------------------------------------------------------------------------------

    def label_presets(self):
        """The labels in Settings → Filenames, as MediaFlo's labels menu lists them."""
        default = "\n".join(DEFAULT_LABELS)
        return parse_labels(self.settings.value("filenames/labels", default, type=str) if self.settings is not None else default)

    def listed_labels(self):
        """The labels the menu lists: those in Settings, then any a file has or is chosen that Settings no longer has."""
        labels = self.label_presets()
        for label in [*self.labels, *(label for item in self.items for label in item.labels)]:
            if label not in labels:
                labels.append(label)
        return labels

    @Slot(bool)
    def set_keep_labels(self, on):
        self.keep_labels = on
        self.update_preview()

    def set_label(self, label, on):
        presets = self.listed_labels()
        labels = [existing for existing in self.labels if existing != label] + ([label] if on else [])
        self.labels = tuple(sorted(labels, key=presets.index))
        self.update_preview()

    def labels_menu(self):
        menu = Menu(self)
        samples = {**media_values(MEDIA_SAMPLES, self.upper), **ID_SAMPLES}
        labels = self.listed_labels()
        for label in labels:
            # A label read from the video shows what it looks like, in the shortcut column.
            example = "\t" + tr("e.g. {v0}").format(v0="".join(filled_labels([label], samples)).strip()) if uses_media(label) else ""
            action = menu.addAction(label.strip().replace("&", "&&") + example)
            action.setCheckable(True)
            action.setChecked(label in self.labels)
            action.triggered.connect(lambda checked, label=label: self.set_label(label, checked))
        if not labels:
            menu.addAction(tr("No labels. Add them in Settings → Filenames.")).setEnabled(False)
        return menu

    def entry_with_labels(self, entry):
        """`entry` with the labels its item has once renamed: those chosen, and the ones it has that were not on the menu
        to start with and are not taken off. None when they stay as they are."""
        chosen, taken_off = self.labels, set(self.common_labels) - set(self.labels)
        order = self.listed_labels()
        labels = [label for label in entry.item.labels if label not in taken_off and label not in chosen] + list(chosen)
        labels = tuple(sorted(dict.fromkeys(labels), key=lambda label: order.index(label) if label in order else len(order)))
        return replace(entry, labels=None if labels == tuple(entry.item.labels) else labels, labels_before=tuple(entry.item.labels))

    def suggested_pattern(self):
        """A pattern from the show's name the files' names give, with the counter starting at their first episode, or ""."""
        found = show_from_names(self.items)
        if found is None:
            return ""
        name, season, first = found
        self.start = first
        return f"{safe_component(name)} - S{season:02d}E<Inc Nr:{first:0{self.digits}d}>"

    def publish(self, **values):
        problems = self.preview.pattern_problems if self.preview is not None else []
        self.set_state(pattern=self.pattern, start=self.start, digits=self.digits, step=self.step, shareNumbers=self.share_numbers,
                       perFolder=self.per_folder, showFromNames=self.show_from_names, current=self.current_row, message=self.message,
                       ready=bool(self.plan), allIncluded=not self.excluded, patternProblem=problems[0] if problems else "", sort=self.sort,
                       steps=len(self.steps), keepLabels=self.keep_labels, foldersFrom=self.folders_from, extensionMode=self.extension_mode, extension=self.extension,
                       extensionProblem=self.preview.extension_problem if self.preview is not None else "", canSaveFolders=bool(self.save_location),
                       stepsUnused=steps_unused(self.current_setup()), dropping=self.dropping, empty=not self.items,
                       chosenLabels=", ".join(label.strip() for label in self.labels), **values)

    @Slot(str)
    def set_pattern(self, text):
        if text != self.pattern:
            self.pattern = text
            self.update_preview()

    @Slot(int)
    def set_start(self, value):
        self.start = value
        self.publish()

    @Slot(int)
    def set_digits(self, value):
        self.digits = value
        self.publish()

    @Slot(int)
    def set_step(self, value):
        self.step = value
        self.update_preview()

    @Slot(bool)
    def set_share_numbers(self, on):
        self.share_numbers = on
        self.update_preview()

    @Slot(str)
    def set_folders_from(self, where):
        if where in ("file", "save"):
            self.folders_from = where
            self.update_preview()

    @Slot(str)
    def set_extension_mode(self, mode):
        if mode in EXTENSION_MODES:
            self.extension_mode = mode
            self.update_preview()

    @Slot(str)
    def set_extension(self, text):
        self.extension = text
        self.update_preview()

    @Slot(bool)
    def set_per_folder(self, on):
        self.per_folder = on
        self.update_preview()

    @Slot(str)
    def set_sort(self, choice):
        self.sort = choice
        self.publish()

    @Slot(bool)
    def set_show_from_names(self, on):
        """Fill in the suggested pattern, or take it away again if it has not been changed."""
        self.show_from_names = on
        if self.settings is not None:
            self.settings.setValue("batch_rename/show_from_names", on)
        if on and self.pattern.strip() in ("", DEFAULT_PATTERN):
            self.suggested = self.suggested_pattern()
            self.set_pattern(self.suggested or DEFAULT_PATTERN)
        elif not on and self.suggested and self.pattern == self.suggested:
            self.suggested = ""
            self.set_pattern(DEFAULT_PATTERN)
        self.publish()

    def insert(self, text, start, end):
        """Put `text` in the pattern in place of characters start to end (the end of the pattern when start is -1)."""
        if start < 0:
            start = end = len(self.pattern)
        start, end = sorted((min(start, len(self.pattern)), min(max(end, 0), len(self.pattern))))
        self.pattern = self.pattern[:start] + text + self.pattern[end:]
        self.update_preview(cursor=start + len(text))
        self.inserted.emit(start + len(text))

    @Slot()
    @Slot(int, int)
    def insert_counter(self, start=-1, end=-1):
        self.insert(f"<Inc Nr:{str(self.start).zfill(self.digits)}>", start, end)

    @Slot(int, int)
    def insert_original(self, start=-1, end=-1):
        self.insert("<Original>", start, end)

    # -- steps -------------------------------------------------------------------------------------------------------

    @Slot(str)
    def add_step(self, kind):
        if kind in self.NEW_STEPS:
            self.steps.append(self.NEW_STEPS[kind]())
            self.update_preview()

    @Slot(int)
    def remove_step(self, index):
        if 0 <= index < len(self.steps):
            del self.steps[index]
            self.update_preview()

    @Slot(int, int)
    def move_step(self, source, target):
        """Move the step at `source` to before the step at `target` (the number of steps for the end)."""
        if not 0 <= source < len(self.steps) or not 0 <= target <= len(self.steps):
            return
        step = self.steps.pop(source)
        self.steps.insert(target - 1 if target > source else target, step)
        self.update_preview()

    @Slot(int, str, "QVariant")
    def set_step_field(self, index, name, value):
        """Change one field of a step; a value its step cannot take, such as a mode it does not have, is ignored."""
        if not 0 <= index < len(self.steps):
            return
        data = step_to_dict(self.steps[index])
        if name not in data or name == "kind":
            return
        data[name] = int(value) if isinstance(value, float) and value.is_integer() else value
        step = step_from_dict(data)
        if step is None or getattr(step, name) != data[name]:
            return
        self.steps[index] = step
        self.update_preview()

    # -- menus -------------------------------------------------------------------------------------------------------

    def step_menu(self):
        menu = Menu(self)
        for kind, label in (("replace", tr("Replace")), ("remove", tr("Remove")), ("insert", tr("Insert")), ("case", tr("Change case")),
                            ("separators", tr("Separators"))):
            menu.addAction(label, lambda kind=kind: self.add_step(kind))
        return menu

    def token_menu(self, start=-1, end=-1):
        menu = Menu(self)
        for group, tokens in token_menu():
            submenu = menu.addMenu(group)
            for label, text in tokens:
                submenu.addAction(label, lambda text=text: self.insert(text, start, end))
        counter = menu.addMenu(tr("Counter"))
        counter.addAction(tr("Insert counter"), lambda: self.insert_counter(start, end))
        original = menu.addMenu(tr("Original"))
        original.addAction(tr("Insert original name"), lambda: self.insert_original(start, end))
        return menu

    def presets_menu(self):
        menu = Menu(self)
        menu.addAction(tr("Save as…"), self.save_preset_as)
        names = list(load_presets(self.settings)) if self.settings is not None else []
        if names:
            menu.addSeparator()
            for name in names:
                menu.addAction(name, lambda name=name: self.load_preset(name))
            menu.addSeparator()
            delete = menu.addMenu(tr("Delete"))
            for name in names:
                delete.addAction(name, lambda name=name: self.delete_preset(name))
        return menu

    def pop_up(self, menu):
        # The menu lives while it is open and is dropped with the dialog.
        self.menus.append(menu)
        menu.popup()

    @Slot()
    def open_step_menu(self):
        self.pop_up(self.step_menu())

    @Slot(int, int)
    def open_token_menu(self, start=-1, end=-1):
        self.pop_up(self.token_menu(start, end))

    @Slot()
    def open_labels_menu(self):
        self.pop_up(self.labels_menu())

    @Slot()
    def open_presets_menu(self):
        self.pop_up(self.presets_menu())

    def save_preset_as(self):
        if self.settings is None:
            return
        name, ok = QInputDialog.getText(self, tr("Save preset"), tr("Name for this setup:"))
        name = " ".join(name.split())
        if not ok or not name:
            return
        if name in load_presets(self.settings) and QMessageBox.question(
                self, tr("Save preset"), tr("Replace the preset {v0}?").format(v0=name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        save_preset(self.settings, name, self.current_setup())
        self.message = tr("Saved the preset {v0}.").format(v0=name)
        self.publish()

    def load_preset(self, name):
        presets = load_presets(self.settings) if self.settings is not None else {}
        if name not in presets:
            return
        self.use_setup(presets[name])
        self.suggested = ""
        self.update_preview(cursor=len(self.pattern))
        self.sort_files(self.sort)

    def delete_preset(self, name):
        if self.settings is not None:
            delete_preset(self.settings, name)
            self.message = tr("Deleted the preset {v0}.").format(v0=name)
            self.publish()

    # -- rows --------------------------------------------------------------------------------------------------------

    @Slot(int)
    def select_row(self, row):
        self.current_row = row if 0 <= row < len(self.items) else -1
        self.publish()

    @Slot(int, bool)
    def set_included(self, row, on):
        if 0 <= row < len(self.items):
            (self.excluded.discard if on else self.excluded.add)(id(self.items[row]))
            self.update_preview()

    @Slot(bool)
    def set_all_included(self, on):
        self.excluded = set() if on else {id(item) for item in self.items}
        self.update_preview()

    @Slot(int)
    def remove_row(self, row=-1):
        """Take the file at `row` (the selected one without a row) out of this window. The file is left alone, and so is
        MediaFlo's list."""
        row = self.current_row if row < 0 else row
        if not 0 <= row < len(self.items):
            return
        item = self.items.pop(row)
        self.queue_order = [other for other in self.queue_order if other is not item]
        self.dropped.pop(id(item), None)
        self.excluded.discard(id(item))
        self.reading.discard(id(item))
        self.current_row = min(row, len(self.items) - 1)
        self.update_preview()

    # -- files dropped or chosen ---------------------------------------------------------------------------------------

    @Slot(bool)
    def set_dropping(self, on):
        """Files are being dragged over the list (or no longer are): its outline lights up."""
        if on != self.dropping:
            self.dropping = on
            self.publish()

    @Slot("QVariantList")
    def drop_urls(self, urls):
        self.set_dropping(False)
        paths = [url.toLocalFile() for url in urls if hasattr(url, "isLocalFile") and url.isLocalFile()]
        if paths:
            self.add_paths(paths)

    def input_directory(self):
        previous = self.settings.value("input/last_directory", "", type=str) if self.settings is not None else ""
        return previous if previous and Path(previous).is_dir() else str(Path.home())

    def remember_directory(self, path):
        if self.settings is not None:
            self.settings.setValue("input/last_directory", str(Path(path).absolute()))

    @Slot()
    def add_files(self):
        paths = pickers.files(tr("Add videos and subtitles"), self.input_directory(), tr("Videos, subtitles, and thumbnails (*.mp4 *.m4v *.mkv *.srt *.jpg *.jpeg *.png *.MP4 *.M4V *.MKV *.SRT *.JPG *.JPEG *.PNG)"))
        if paths:
            self.remember_directory(Path(paths[0]).parent)
            self.add_paths(paths)

    @Slot()
    def add_folder(self):
        path = pickers.folder(tr("Scan folder and subfolders"), self.input_directory())
        if path:
            self.remember_directory(path)
            self.add_paths([path])

    def add_paths(self, paths):
        """Add the videos in `paths` (files, and folders with their subfolders) to the list, and the subtitles and images
        no video here goes with, read in the background as MediaFlo's list reads them."""
        self.scanning += 1
        worker = Worker(lambda: (collect(paths), collect_sidecars(paths)))
        worker.signals.finished.connect(lambda found: self.paths_found(paths, *found))
        worker.signals.failed.connect(lambda _error: self.paths_found(paths, [], []))
        worker.start()

    def paths_found(self, paths, videos, sidecars):
        if not shiboken6.isValid(self):
            return
        self.scanning = max(0, self.scanning - 1)
        here = {os.path.normcase(os.path.abspath(item.path)) for item in self.items}
        known = {os.path.normcase(os.path.abspath(item.path)): item for item in self.queue_items}

        def listed(path):
            key = os.path.normcase(os.path.abspath(path))
            return None if key in here else known.get(key) or guess(path)

        new = [item for item in map(listed, videos) if item is not None]
        present = [item for item in self.items if not sidecar_kind(item.path)] + new
        taken = here | {os.path.normcase(os.path.abspath(item.path)) for item in new}
        unclaimed = [path for path in sidecars if os.path.normcase(os.path.abspath(path)) not in taken]
        new += [item for item in map(listed, unlinked_sidecars(unclaimed, present, chosen=paths)) if item is not None]
        # The same file named twice in one drop is listed once.
        new = list({id(item): item for item in new}.values())
        notice = ""
        if not new:
            notice = tr("Those files are already in the list.") if videos or sidecars else tr("No videos, subtitles, or episode thumbnails were found in what was dropped.")
        for item in new:
            self.items.append(item)
            self.queue_order.append(item)
            if all(item is not other for other in self.queue_items):
                self.dropped[id(item)] = item
        if new and self.show_from_names and self.pattern.strip() in ("", DEFAULT_PATTERN, self.suggested, *([self.opening_pattern] if self.opened_empty else [])):
            found = self.suggested_pattern()
            if found:
                self.suggested = self.pattern = found
        self.update_preview()
        if notice:
            self.message = notice
            self.publish()

    @Slot(int)
    def move_selected(self, direction):
        source = self.current_row
        if source < 0 or not 0 <= source + direction < len(self.items):
            return
        self.move_row(source, source - 1 if direction < 0 else source + 2)

    @Slot(int, int)
    def move_row(self, source, target):
        """Move the file at row `source` to before row `target` (len(items) for the end)."""
        if not 0 <= source < len(self.items) or not 0 <= target <= len(self.items):
            return
        item = self.items.pop(source)
        if target > source:
            target -= 1
        self.items.insert(target, item)
        self.current_row = target
        self.update_preview()

    @Slot(str)
    def sort_files(self, choice):
        if choice == "queue":
            self.items = list(self.queue_order)
        elif choice.startswith("original"):
            self.items.sort(key=lambda item: natural_filename_key(item.path.name), reverse=choice.endswith("desc"))
        else:
            if self.preview is None or self.preview.pattern_problems:
                self.message = tr("Enter a valid pattern before sorting by new name.")
                self.publish()
                return
            names_by_item = {id(row.item): row.name or row.item.path.name for row in self.preview.rows}
            self.items.sort(key=lambda item: natural_filename_key(names_by_item[id(item)]), reverse=choice.endswith("desc"))
        self.update_preview()

    # -- the preview -------------------------------------------------------------------------------------------------

    def read_details(self):
        """Read the details of the videos that a token of the pattern needs and have not been read yet, off the main thread;
        the preview shows … for them until each is read."""
        if not uses_video_details(self.pattern, self.labels):
            return
        for item in self.items:
            if item.media is None and id(item) not in self.reading and id(item) not in self.excluded:
                self.reading.add(id(item))
                worker = Worker(lambda path=item.path: read_media_details(path))
                worker.signals.finished.connect(lambda details, item=item: self.details_read(item, details))
                worker.signals.failed.connect(lambda _error, item=item: self.details_read(item, None))
                worker.start()

    def details_read(self, item, details):
        # A read can finish after the dialog has gone.
        if not shiboken6.isValid(self):
            return
        self.reading.discard(id(item))
        if item.media is None:
            item.media = details or {}
        self.update_preview()

    def step_row(self, index, step):
        row = dict.fromkeys(self.step_model.keys, "")
        row.update(kind=step.kind, active=step.enabled, problem=self.preview.step_problems.get(index, "") if self.preview else "",
                   regex=False, matchCase=False, count=1, position=1, toSpaces=False, collapse=False, trim=False)
        if isinstance(step, ReplaceStep):
            row.update(find=step.find, replace=step.replace, regex=step.regex, matchCase=step.match_case)
        elif isinstance(step, RemoveStep):
            row.update(mode=step.mode, text=step.text, count=step.count)
        elif isinstance(step, InsertStep):
            row.update(where=step.where, text=step.text, position=step.position)
        elif isinstance(step, CaseStep):
            row.update(caseMode=step.mode)
        else:
            row.update(toSpaces=step.to_spaces, collapse=step.collapse, trim=step.trim)
        return row

    def update_preview(self, **values):
        self.read_details()
        self.preview = plan_rows(self.items, self.current_setup(), self.options, self.include_subtitles, self.peers, self.excluded, self.context,
                                 self.save_location)
        self.plan = [self.entry_with_labels(entry) for entry in self.preview.entries] if self.preview.ready else []
        if self.current_row >= len(self.items):
            self.current_row = -1
        rows = []
        for number, row in enumerate(self.preview.rows):
            problem = next((found for found in row.problems if found.blocking), row.problems[0] if row.problems else None)
            missing = next((found.text for found in row.problems if found.kind == "missing"), "")
            # The original after the steps, shown under the original name when the steps changed it.
            cleaned = row.cleaned if row.included and row.cleaned != sidecar_stem(row.item.path) and not steps_unused(self.current_setup()) else ""
            rows.append(dict(number=str(number + 1), original=row.item.path.name, cleaned=cleaned, folders="/".join(row.folders) + "/" if row.folders else "",
                             target=missing or row.name, noName=bool(missing), included=row.included,
                             subtitles=", ".join(tr("{v0} → {v1}").format(v0=old.name, v1=new.name) for old, new in row.subtitles) or (tr("None") if row.changed or row.name else ""),
                             muted=not row.included or (not row.changed and not row.problems),
                             pill=problem_label(problem.kind) if problem else "", pillTip="\n".join(found.text for found in row.problems),
                             pillLevel=("bad" if problem.blocking else "warning") if problem else ""))
        blocked = sum(1 for row in self.preview.rows if row.included and row.blocking)
        left = sum(1 for row in self.preview.rows if not row.included or not row.changed and not row.blocking)
        if not self.items:
            self.message = tr("Drop the files you want to rename here, or add them with the buttons.")
        elif self.preview.pattern_problems:
            self.message = self.preview.pattern_problems[0]
        elif self.preview.extension_problem:
            self.message = self.preview.extension_problem
        elif blocked:
            self.message = plural(blocked, "{v0} file has a problem, shown in its row. Fix it, or leave the file out, to rename.",
                                  "{v0} files have a problem, shown in their rows. Fix them, or leave those files out, to rename.").format(v0=blocked)
        elif not self.plan:
            self.message = tr("Nothing to rename: no file would get a different name.") if any(row.included for row in self.preview.rows) \
                else tr("Include at least one file to rename.")
        else:
            self.message = plural(len(self.plan), "Previewing {v0} selected file. Nothing is renamed yet.", "Previewing {v0} selected files. Nothing is renamed yet.").format(v0=len(self.plan))
            made = {folder for entry in self.plan for folder in entry.folders}
            if made:
                self.message += " " + plural(len(made), "{v0} new folder will be made.", "{v0} new folders will be made.").format(v0=len(made))
            if left:
                self.message += " " + plural(left, "{v0} file is left as it is.", "{v0} files are left as they are.").format(v0=left)
        self.model.set_rows(rows)
        self.step_model.sync_rows([self.step_row(index, step) for index, step in enumerate(self.steps)])
        self.publish(**values)

    def accept(self):
        self.update_preview()
        if not self.plan:
            return
        question = plural(len(self.plan), "Rename {v0} selected file and the subtitles shown? Tags are not changed.", "Rename {v0} selected files and the subtitles shown? Tags are not changed.").format(v0=len(self.plan))
        if any(entry.item.path.parent != entry.target.parent for entry in self.plan):
            question = plural(len(self.plan), "Rename and move {v0} selected file and the subtitles shown into the folders in the preview? Tags are not changed.",
                              "Rename and move {v0} selected files and the subtitles shown into the folders in the preview? Tags are not changed.").format(v0=len(self.plan))
        if QMessageBox.question(self, tr("Rename files"), question,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            if self.settings is not None:
                save_last(self.settings, self.current_setup())
            # The library index learns of files moved into the save location (see Applying.renamed).
            self.library_root = str(self.preview.root) if self.preview.root is not None else ""
            super().accept()


# Every keyboard shortcut, by task, for the Keyboard shortcuts page in Settings.
KEYBOARD_SHORTCUTS = (
    ("Files", (("Ctrl+O", "Add videos and subtitles"), ("Ctrl+Shift+O", "Scan a folder"),
               ("Ctrl+A", "Select every file"), ("Delete", "Remove the selected files from the list"))),
    ("Matching", (("Ctrl+M", "Match the selected files"), ("Ctrl+Shift+M", "Match every unmatched file"))),
    ("Editing", (("Ctrl+E", "Edit fields in the selected files"), ("Ctrl+B", "Batch rename the selected files"))),
    ("Applying", (("Ctrl+Return", "Apply the selected files"),)),
    ("MediaFlo", (("Ctrl+,", "Open settings"), ("Ctrl+Shift+R", "Open MediaFlo Remote"), ("Ctrl+Shift+F", "Open AutomationFlo"))),
    ("MediaFlo Remote window", (("Ctrl+1, Ctrl+2, Ctrl+3", "Automation, File queue, and Plugins"),
                                ("F5 or Ctrl+R", "Ask the other computer again"),
                                ("Ctrl+A, Delete, Ctrl+M, Ctrl+B, Ctrl+Return", "Select, remove, review matches for, rename, and apply files there"))),
)

TEMPLATE_FIELD_NAMES = (("Title", "{title}"), ("Year", "{year}"), ("Series", "{series}"), ("Season, two digits", "{season:02d}"),
                        ("Episode, two digits", "{episode:02d}"), ("Release tags", "{tags}"), ("Labels", "{labels}"))


def installed_plugins(owner):
    """Every plugin installed in `owner`, a main window, those turned off in Settings → Plugins included."""
    return list(getattr(owner, "all_plugins", None) or getattr(owner, "plugins", None) or [])


class SettingsDialog(QDialog):
    """Settings, drawn in QML. Each setting is a plain state control (see state_controls) kept as an attribute, which
    callers read when Settings is saved; the pages and cards say how QML lays them out."""

    def __init__(self, settings, appearance, options, parent=None):
        super().__init__(dialog_parent(parent))
        # The main window Settings was opened from, which AutomationFlo draws (dialog_parent may pick another).
        self.main = parent
        self.settings = settings
        self.owner = parent
        keep_open(self, parent)
        self.setWindowTitle(tr("MediaFlo settings"))
        self.resize(920, 700)
        self.setMinimumSize(720, 520)
        self.tabs = PageStack(self)

        # General
        theme = SettingsCard(tr("Appearance"))
        self.appearance = Choice(theme_choices())
        self.appearance.setCurrentIndex(self.appearance.findData(appearance))
        theme.add_row(tr("Theme"), self.appearance, note=tr("Preview immediately. Save to keep the theme, or Cancel to restore it."))
        self.button_labels = Choice(button_label_choices())
        self.button_labels.setCurrentIndex(max(0, self.button_labels.findData(appsettings.button_labels(settings))))
        theme.add_row(tr("Button labels"), self.button_labels,
                      note=tr("Icons only names each button in its tooltip. Adaptive drops the labels as the window narrows. Plugins follow this too."))
        self.interface_language = Choice(((tr("Follow system"), "system"), ("English", "en"), ("Français", "fr"), ("Español", "es"), ("Deutsch", "de")))
        self.interface_language.setCurrentIndex(max(0, self.interface_language.findData(settings.value("appearance/language", "system", type=str))))
        theme.add_row(tr("Interface language"), self.interface_language, note=tr("Takes effect the next time MediaFlo opens."))
        self.size_units = Choice(((tr("GB / MB (decimal)"), "decimal"), (tr("GiB / MiB (binary)"), "binary")))
        self.size_units.setCurrentIndex(self.size_units.findData(appsettings.size_units(settings)))
        theme.add_row(tr("File sizes"), self.size_units, note=tr("Choose decimal or binary units for displayed file sizes."))
        background = SettingsCard(tr("In the background"))
        self.keep_in_tray = Switch(tr("Keep MediaFlo running in the system tray when its window is closed"), tray.keeps_running(settings))
        self.keep_in_tray_was = self.keep_in_tray.isChecked()
        self.automation_login = Switch(tr("Start MediaFlo when you log in"), autostart.enabled())
        if tray.available():
            tray_note = tr("Automation only works while MediaFlo is running, so turning it on turns this on too. Quit from its icon in the tray.")
        else:
            tray_note = tr("This desktop shows no tray icons, so closing the window quits MediaFlo. On GNOME, the AppIndicator extension adds them.")
            self.keep_in_tray.setEnabled(False)
        background.add_row("", self.keep_in_tray, note=tray_note)
        background.add_row("", self.automation_login, note=tr("If MediaFlo keeps running in the tray, it starts as just its icon there; otherwise its window opens."))
        self.notifications = Switch(tr("Show notifications"), appsettings.notifications(settings))
        background.add_row("", self.notifications, note=tr("What each look applied, plugins finishing or failing, and other news while "
                                                           "the window is closed. Plugins' notifications follow this too."))
        # The welcome and setup from the first run, opened again after Settings saves and closes.
        setup = SettingsCard(tr("Setup"))
        self.open_setup_after = False
        open_setup = Button(tr("Open setup…"), tr("Save Settings, close them, and open the welcome and setup."), icon="wand")
        open_setup.clicked.connect(self.open_setup)
        setup.add_row("", open_setup, note=tr("The welcome and setup from MediaFlo's first run: metadata keys, what applying writes, "
                                              "MediaFlo Remote, plugins, and automation."))
        # MediaFlo's own windows as apps of their own.
        tools = SettingsCard(tr("Tools"))
        self.renameflo_app = Switch(tr("Add RenameFlo as an app"), plugin_apps.supported() and plugin_apps.added(plugin_apps.renameflo()))
        self.renameflo_app_was = self.renameflo_app.isChecked()
        tool_note = tr("Opens RenameFlo, MediaFlo's batch renamer, on its own from your app launcher, with MediaFlo in the system tray. "
                       "Drop files on it to rename them.")
        if not plugin_apps.supported():
            tool_note += " " + tr("This is not available on this system.")
            self.renameflo_app.setEnabled(False)
        tools.add_row("", self.renameflo_app, note=tool_note)
        general_page = SettingsPage(tr("General"), tr("How MediaFlo looks, and whether it keeps running in the background."), theme, background, tools, setup)

        # File list
        opening = SettingsCard(tr("When MediaFlo opens"))
        self.restore_queue = Switch(tr("Restore the file list when MediaFlo starts"), settings.value("session/restore_queue", True, type=bool))
        opening.add_row("", self.restore_queue, note=tr("Keeps files, matches, and edits between sessions. Moved or deleted files are dropped."))
        self.scan_folder = LineEdit(settings.value("session/scan_folder", "", type=str), tr("None (default)"))
        browse_scan = Button(tr("Browse"), icon="folder")
        browse_scan.clicked.connect(self.browse_scan_folder)
        opening.add_row(tr("Scan on start"), self.scan_folder, browse_scan,
                        note=tr("Scanned with its subfolders each time MediaFlo opens; new videos are added to the list. Leave blank to skip."))
        finished = SettingsCard(tr("After applying"))
        self.remove_finished = Switch(tr("Remove files from the list once they are applied without problems"),
                                      settings.value("queue/remove_finished", True, type=bool),
                                      tr("Files with warnings or failures stay in the list. Undo adds files back."))
        finished.add_row("", self.remove_finished, note=tr("Files with warnings or failures stay in the list. Undo adds files back."))
        adding = SettingsCard(tr("When files are added"))
        self.fold_companions = Switch(tr("Put subtitles and images with the video they're named for"), appsettings.fold_companions(settings))
        adding.add_row("", self.fold_companions, note=tr("A subtitle or image listed on its own, such as one in a Subs folder, that has a video's name without its language and flags, or will once both are matched, leaves the list and is renamed with that video. Subtitles beside their video always go with it."))
        self.file_list_page = SettingsPage(tr("File queue"), tr("What the queue holds when MediaFlo opens, when files are added, and after they are applied."), opening, adding, finished)

        # How plugin buttons look and what plugins may do; the folder of local plugins is a way to install, below.
        plugins = SettingsCard(tr("How plugins look and work"))
        # Turns every plugin on or off, installed ones too, so it leads the page (see Installed plugins below).
        self.plugin_enabled = Switch(tr("Use plugins"), settings.value("plugins/enabled", False, type=bool))
        self.plugin_folder = LineEdit(settings.value("plugins/folder", "", type=str), tr("Folder containing plugin.json"))
        browse_plugin = Button(tr("Browse"), icon="folder")
        browse_plugin.clicked.connect(self.browse_plugin_folder)
        self.plugin_indicator = Choice(((tr("Pulsing ring"), "ring"), (tr("Pulsing underline"), "bar"), (tr("Dot"), "dot")))
        self.plugin_indicator.setCurrentIndex(max(0, self.plugin_indicator.findData(
            settings.value("plugins/activity_indicator", "ring", type=str))))
        plugins.add_row(tr("Busy indicator"), self.plugin_indicator,
                        note=tr("How the plugin button shows that a plugin is working."))
        # Follows the Button labels choice above until it is set here; with Icons only, plugin buttons are icons anyway.
        self.plugin_icons = Switch(tr("Show plugin buttons as icons only"),
                                   appsettings.plugin_icon_buttons(settings, self.button_labels.currentData()))
        self.plugin_icons_choice = (settings.value(appsettings.PLUGIN_ICONS_SETTING, False, type=bool)
                                    if settings.contains(appsettings.PLUGIN_ICONS_SETTING) else None)
        self.plugin_icons.clicked.connect(self.choose_plugin_icons)
        self.button_labels.currentIndexChanged.connect(lambda _: self.follow_plugin_icons())
        self.follow_plugin_icons()
        plugins.add_row("", self.plugin_icons,
                        note=tr("Fits three plugins at the top of the window before Plugins ▾, each named in its tooltip. "
                                "On by default with Adaptive button labels, and always with Icons only."))
        self.plugin_suggest = Switch(tr("Suggest plugins while none are installed"),
                                     settings.value("plugins/suggest", True, type=bool))
        plugins.add_row("", self.plugin_suggest,
                        note=tr("Shows an Add plugins button at the top of the window and a link under the empty file list."))
        self.plugins_isolated = Switch(tr("Keep plugins from sending files to each other"), plugins_isolated(settings))
        plugins.add_row("", self.plugins_isolated,
                        note=tr("While this is on, no plugin can hand files to another. A plugin that works with others "
                                "asks before this is turned off, and each plugin still needs its own setting turned on."))
        install = SettingsCard(tr("Install a plugin"),
                               tr("MediaFlo unpacks the plugin into its own plugins folder and turns plugins on. Installing a "
                                  "newer version of a plugin replaces the old one."))
        self.browse_plugins_button = Button(tr("Browse plugins"), tr("See the plugins available for MediaFlo on GitHub."),
                                            icon="search")
        self.browse_plugins_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(AVAILABLE_PLUGINS_URL)))
        install.add_row(tr("Find plugins"), self.browse_plugins_button,
                        note=tr("Opens the list of available plugins on GitHub. Enter one's repository below to install it."))
        # Folded once any plugin is installed, so Installed plugins and its updates stay near the top; opening or
        # folding it is remembered.
        folded_key = "settings/collapsed/available_plugins"
        self.plugin_index_card = SettingsCard(tr("Available plugins"),
                                              tr("A short list of plugins to get you started. Install one here, or add any other "
                                                 "below. Only install plugins you trust."),
                                              collapsible=True,
                                              collapsed=settings.value(folded_key, bool(installed_plugins(parent)), type=bool),
                                              on_collapse=lambda folded: settings.setValue(folded_key, folded))
        # The index MediaFlo ships; Settings → Plugins swaps in the newer one from GitHub once it has been read.
        self.plugin_index = plugin_index.load_bundled()
        self.plugin_index_buttons = []
        # Set by the main window: reads the index from GitHub in the background and tells `set_plugin_index`.
        self.index_fetcher = None
        self.index_fetched = False
        self.build_plugin_index()
        self.plugin_repository = LineEdit("", tr("owner/name or github.com link"))
        self.install_plugin_button = Button(tr("Install"), icon="import")
        self.install_plugin_button.clicked.connect(self.install_plugin)
        self.plugin_install_status = Label(tr("Only install plugins you trust."), role="hint")
        install.add_row(tr("From GitHub"), self.plugin_repository, self.install_plugin_button,
                        note=tr("Downloads the repository's latest release. Private repositories cannot be installed this way."))
        self.install_plugin_file_button = Button(
            tr("Install or update…"), tr("Choose a plugin .zip file to install a new plugin or replace its installed version."),
            icon="folder")
        self.install_plugin_file_button.clicked.connect(self.install_plugin_file)
        install.add_row(tr("From a .zip file"), self.install_plugin_file_button, static=(self.plugin_install_status,))
        install.add_row(tr("From a folder"), self.plugin_folder, browse_plugin,
                        note=tr("Choose a plugin directly, or a folder containing several plugin subfolders, such as one "
                                "you're writing. Plugins installed from GitHub or a .zip file load as well."))
        updates = SettingsCard(tr("Installed plugins"))
        self.plugins_card = updates
        # (plugin, field) for each plugin currently shown in the installed list.
        self.plugin_repositories = []
        # Plugin IDs in the order their buttons appear on the main window, saved with Settings.
        self.plugin_order = [plugin.identifier for plugin in installed_plugins(parent)]
        # {plugin ID: its switch}, on for each plugin not turned off; saved with Settings.
        self.plugin_switches = {}
        self.plugins_off_at_start = turned_off(settings)
        # Checking for updates comes first, so it isn't pushed below a long list of plugins.
        self.check_plugins_button = Button(tr("Check plugins now"), tr("Look for newer releases of your plugins on GitHub and in the updates folder."), icon="search")
        self.check_plugins_button.clicked.connect(self.check_plugins)
        self.plugin_check_status = Label(tr("Uses the saved repositories. Save first after changing them."), role="hint")
        updates.add_row(tr("Updates"), self.check_plugins_button, static=(self.plugin_check_status,))
        self.plugin_update_folder = LineEdit(settings.value(UPDATE_FOLDER_KEY, "", type=str), tr("Optional, such as Downloads"))
        browse_updates = Button(tr("Browse"), icon="folder")
        browse_updates.clicked.connect(self.browse_plugin_update_folder)
        updates.add_row(tr("Updates folder"), self.plugin_update_folder, browse_updates,
                        note=tr("Checking also looks here for release .zip files of plugins you have installed, such as "
                                "plugins from private repositories, and offers to install newer ones. Other .zip files "
                                "are left alone."))
        installed_root = getattr(parent, "installed_plugins_root", None)
        installed_root = installed_root().resolve() if installed_root else None
        for plugin in installed_plugins(parent):
            self._add_installed_plugin_row(plugin, installed_root)
        self.no_plugins_hint = Static(tr("Plugins you add appear here, each with the repository its updates come from."), role="hint")
        if not self.plugin_repositories:
            updates.add_text(self.no_plugins_hint)
        self.describe_installed_plugins()
        self.check_plugins_button.setEnabled(bool(self.plugin_repositories))
        # What people come back for, their plugins and updates, comes first; the list to install from, then the other
        # ways in, then how plugins look and behave.
        using = SettingsCard(tr("Plugins"))
        using.add_row("", self.plugin_enabled, note=tr("Off, no plugin loads, including those installed from GitHub or a .zip file. "
                                                       "Installing one turns this on. Only use plugins you trust: they run inside MediaFlo."))
        self.plugins_page = SettingsPage(tr("Plugins"), "", using, updates, self.plugin_index_card, install, plugins,
                                         # Check plugins now is already first in Installed plugins, at the top.
                                         actions=(self.install_plugin_file_button,))

        # Save location
        folders = SettingsCard(tr("Destination & folders"), tr("Each / starts a folder. Folders that do not exist yet are created."))
        self.output_directory = LineEdit(settings.value("output/directory", "", type=str), tr("Original folder (default)"))
        browse_output = Button(tr("Browse"), icon="folder")
        browse_output.clicked.connect(self.browse_output_directory)
        folders.add_row(tr("Save location"), self.output_directory, browse_output,
                        note=tr("Leave blank to keep files where they are. Batch rename always stays in the original folder."))
        providers = [plugin for plugin in getattr(parent, "plugins", []) if plugin.destination is not None]
        self.transcode_destination = Choice(
            [(tr("Local output folder"), "")] + [(plugin.name, plugin.identifier) for plugin in providers])
        selected_destination = settings.value("plugins/destination", "", type=str)
        self.transcode_destination.setCurrentIndex(max(0, self.transcode_destination.findData(selected_destination)))
        configure_destination = self.destination_configure_button = Button(tr("Configure"), icon="settings")
        configure_destination.setEnabled(bool(selected_destination))

        def configure_selected_destination():
            plugin = next((item for item in getattr(self.owner, "plugins", [])
                           if item.identifier == self.transcode_destination.currentData()), None)
            if plugin is not None and hasattr(parent, "open_plugin"):
                parent.open_plugin(plugin)

        self.transcode_destination.currentIndexChanged.connect(
            lambda _index: configure_destination.setEnabled(bool(self.transcode_destination.currentData())))
        configure_destination.clicked.connect(configure_selected_destination)
        folders.add_row(tr("Transcode destination"), self.transcode_destination, configure_destination,
                        note=tr("A destination plugin receives each verified encode and reports its transfer progress. "
                                "Failed transfers keep the local file for recovery."))
        uploaders = [plugin for plugin in getattr(parent, "plugins", []) if plugin.upload is not None]
        self.upload_plugin = Choice([(tr("This computer"), "")] + [(plugin.name, plugin.identifier) for plugin in uploaders])
        selected_upload = settings.value("plugins/upload", "", type=str)
        self.upload_plugin.setCurrentIndex(max(0, self.upload_plugin.findData(selected_upload)))
        configure_upload = self.upload_configure_button = Button(tr("Configure"), icon="settings")
        configure_upload.setEnabled(bool(self.upload_plugin.currentData()))

        def configure_selected_upload():
            plugin = next((item for item in getattr(self.owner, "plugins", [])
                           if item.identifier == self.upload_plugin.currentData()), None)
            if plugin is not None and hasattr(parent, "open_plugin"):
                parent.open_plugin(plugin)

        self.upload_plugin.currentIndexChanged.connect(
            lambda _index: configure_upload.setEnabled(bool(self.upload_plugin.currentData())))
        configure_upload.clicked.connect(configure_selected_upload)
        folders.add_row(tr("Send applied files to"), self.upload_plugin, configure_upload,
                        note=tr("With an upload plugin, Apply and Automation write files as usual, then the plugin copies them to "
                                "its server in the same folders and collections. The switch beside Apply chooses this too. Undo "
                                "changes only the files on this computer."))
        layout = appsettings.folder_layout(settings)
        self.movie_folders = LineEdit(layout.movie, tr("None: movies go straight into the save location"))
        folders.add_row(tr("Movies"), self.movie_folders)
        self.tv_folders = LineEdit(layout.tv, tr("None: episodes go straight into the save location"),
                                   tr("For show and season folders, use {v0}").format(v0=ORGANIZED_TV_FOLDERS))
        folders.add_row(tr("TV"), self.tv_folders, note=tr("Fields: {v0}. Empty brackets are left out, as in Show () for a show with no year.").format(
            v0=", ".join("{" + field + "}" for field in FOLDER_FIELDS)))
        self.collections = TextArea("\n".join(layout.collections), "Main\nKids\nAnime", height=80)
        self.collections.setAccessibleName(tr("Collections, one on each line"))
        folders.add_row(tr("Collections"), self.collections, note=tr("One per line, filled in for {collection}; use / for a folder inside another. Choose one for selected files beside Move to under the list. A file already in a collection's folder stays in it; others go in the first."))
        self.specials_folder = Choice(((tr("A season folder, such as Season 00"), "season"), (tr("Specials"), "specials")))
        self.specials_folder.setCurrentIndex(1 if layout.specials else 0)
        folders.add_row(tr("Specials go in"), self.specials_folder,
                        note=tr("Season 0 episodes, named S00E01. A file in a Specials folder is read as season 0."))
        self.existing_folders = Switch(tr("Put shows and movies you already have in their existing folders"),
                                       settings.value("output/existing_folders", True, type=bool))
        folders.add_row("", self.existing_folders, note=tr("A new episode of a show already in the save location goes in that show's folder and season folder, "
                                                           "and a movie that has a folder goes in it, wherever the templates would put them."))
        self.existing_collection = Switch(tr("Choose the collection a show or movie you already have is in"),
                                          settings.value("output/existing_collection", True, type=bool))
        folders.add_row("", self.existing_collection, note=tr("Into ▾ and the list show it once a file is matched. Choose another collection to move the file there instead."))
        self.library_worker = None
        self.reread_button = Button(tr("Read the library again"),
                                    tr("Read the save location again now, to pick up shows and movies you added, moved, or renamed outside MediaFlo."))
        self.reread_button.clicked.connect(self.reread_library)
        self.library_status = Label(tr("MediaFlo remembers what is in the save location, adds the files it applies, and reads it again once a day."), role="hint")
        folders.add_row("", self.reread_button, static=(self.library_status,))
        self.folder_example = Label(role="example")
        folders.add_text(self.folder_example, label=tr("Example"))
        for box in (self.movie_folders, self.tv_folders, self.collections, self.output_directory):
            box.textChanged.connect(self.update_folder_example)
        self.specials_folder.currentIndexChanged.connect(self.update_folder_example)
        writing = SettingsCard(tr("Writing & sidecars"))
        self.write_in_place = Switch(tr("Write tags without copying the video when possible"), settings.value("output/write_in_place", True, type=bool),
                                     tr("Faster and needs no extra disk space. The changed part is backed up while writing; moving to another drive copies the file."))
        writing.add_row("", self.write_in_place, note=tr("Faster and needs no extra disk space. The changed part is backed up while writing."))
        self.keep_fast_start = Switch(tr("Keep MP4s fast start"), appsettings.keep_fast_start(settings),
                                      tr("Fast start MP4s have their index before the video, so they play while they download or stream."))
        writing.add_row("", self.keep_fast_start, note=tr("Fast start MP4s have their index first, so they play while they download or stream. "
                                                          "A file that is not fast start, or would stop being so, is written again in full; "
                                                          "otherwise tags are still written in place."))
        self.trash_replaced = Switch(tr("Move replaced files to the trash"), appsettings.trash_replaced(settings),
                                     tr("When a file already at the destination is replaced, it goes to the trash instead of being deleted for good."))
        writing.add_row("", self.trash_replaced, note=tr("When a file already at the destination is replaced, it goes to the trash instead of "
                                                         "being deleted for good. Review changes can change this for one apply. On a network "
                                                         "share, the share's own recycle bin keeps it, if it has one."))
        writing.add_legend(tr("In the file list"), ((Picture("bolt", level, 20), meaning) for level, meaning in (
            ("ready", tr("Fast start")),
            ("rename", tr("Becomes fast start when applied")),
            ("orange", tr("Will not be fast start, with this setting off")))),
            note=tr("Each MP4's new name shows one of these, once applied, for what the file is."))
        # What applying writes: into the video, beside it, or both. A setup from before 1.19.6 with .nfo files but no
        # images keeps that as a choice of its own.
        mode = appsettings.write_mode(settings)
        modes = [(tr("Embedded only: tags and artwork inside the video"), "embed"),
                 (tr("Embedded, and artwork images beside the video"), "embed_images"),
                 (tr("Embedded, artwork images, and an .nfo file beside the video"), "embed_images_nfo"),
                 (tr("Only artwork images and an .nfo file beside it: the video isn't changed"), "images_nfo")]
        if mode == "embed_nfo":
            modes.insert(1, (tr("Embedded, and an .nfo file beside the video"), "embed_nfo"))
        self.write_mode = Choice(modes)
        self.write_mode.setCurrentIndex(max(0, self.write_mode.findData(mode)))
        writing.add_row(tr("What applying writes"), self.write_mode,
                        note=tr("Tags and artwork inside the video travel with it to any player. Images and .nfo files beside it are "
                                "what Plex, Jellyfin, and Kodi® read, and with them alone the video is never written to, except to make "
                                "an MP4 fast start when Keep MP4s fast start is on. The Artwork tab can still leave out the images for "
                                "some files."))
        self.strip_embedded = Switch(tr("Also remove tags and artwork already inside the video"), appsettings.strips_embedded(settings))
        self.strip_embedded.clicked.connect(self.choose_strip_embedded)
        self.write_mode.currentIndexChanged.connect(lambda _: self.follow_strip_embedded())
        self.follow_strip_embedded()
        writing.add_row("", self.strip_embedded,
                        note=tr("Only with \"Only artwork images and an .nfo file beside it\". Each video applied has the title, tags, and cover "
                                "art already inside it removed, whatever wrote them. Its picture, sound, subtitles, and chapters are not "
                                "touched. Undo puts the tags back."))
        server = SettingsCard(tr("Media server"))
        chosen_server = mediaserver.load_settings(settings)
        self.server_kind = Choice(((tr("None"), ""), ("Plex", "plex"), ("Jellyfin", "jellyfin"), ("Emby", "emby")))
        self.server_kind.setCurrentIndex(max(0, self.server_kind.findData(chosen_server["kind"])))
        server.add_row(tr("Refresh"), self.server_kind, note=tr("After applying, MediaFlo asks the server to look at the files it changed, "
                                                                 "so new names, tags, and artwork show without waiting for the server's own scan."))
        self.server_url = LineEdit(chosen_server["url"], "http://192.168.1.20:32400")
        server.add_row(tr("Address"), self.server_url, note=tr("Plex uses port 32400, and Jellyfin and Emby 8096, unless they were changed."))
        self.server_token = LineEdit(chosen_server["token"], tr("Token or API key"), password=True)
        server.add_row(tr("Token"), self.server_token, note=tr("For Plex, the X-Plex-Token in the address when you view a library item's XML. For Jellyfin and Emby, "
                                                              "an API key from Dashboard → API Keys. It is kept in the keyring."))
        self.server_remote = LineEdit(chosen_server["remote"], tr("Only if the server sees the save location elsewhere"))
        server.add_row(tr("Server path"), self.server_remote, note=tr("What the server calls the save location, when it runs on another computer "
                                                                      "or in a container, such as /data/media."))
        self.server_metadata = Switch(tr("Refresh their metadata and artwork after the scan"), chosen_server["metadata"])
        server.add_row("", self.server_metadata, note=tr("Once the server has scanned the files, it reloads their details and artwork, and their shows' and "
                                                         "seasons', so posters, backdrops, and details MediaFlo saved beside them show at once."))
        self.server_analyze = Switch(tr("Analyze them too (Plex only)"), chosen_server["analyze"])
        server.add_row("", self.server_analyze, note=tr("Plex reads their codecs, resolution, and audio again, as after removing "
                                                        "audio tracks or making an MP4 fast start. New files are analyzed by Plex anyway."))
        self.server_check = Button(tr("Test connection"), tr("Ask the server whether the address and token work."))
        self.server_check.clicked.connect(self.check_media_server)
        self.server_status = Label("", role="hint")
        server.add_row("", self.server_check, static=(self.server_status,))
        self.server_worker = None
        self.output_page = SettingsPage(tr("Saving files"), tr("Where applied files go, and what is saved with them."), folders, writing, server)
        self.update_folder_example()

        # Automation
        chosen = automation.options(settings)
        auto = SettingsCard(tr("Automation"))
        self.automation_enabled = Switch(tr("Apply new files in the watched folders on their own"), chosen.enabled)
        auto.add_row("", self.automation_enabled, note=tr("Off by default. While MediaFlo is open, it looks through the folders below at the interval you choose, "
                                                          "matches each new video, and applies the ones it is sure of to the save location. Each look that applies "
                                                          "files is one change in Undo. Files it is not sure of stay where they are."))
        # A generic example; ~ and %USERPROFILE% are filled in when the folders are read.
        self.automation_folders = TextArea("\n".join(chosen.folders), "%USERPROFILE%\\Downloads" if sys.platform == "win32" else "~/Downloads", height=80)
        self.automation_folders.setAccessibleName(tr("Folders to watch, one on each line"))
        add_watched = Button(tr("Add folder"), icon="add")
        add_watched.clicked.connect(self.add_watched_folder)
        auto.add_row(tr("Watch"), self.automation_folders, note=tr("One folder per line; subfolders are included."))
        auto.add_row("", add_watched)
        self.automation_interval = Number(chosen.interval, 1, 1440, tr(" min"))
        auto.add_row(tr("Look every"), self.automation_interval)
        self.automation_settle = Number(chosen.settle, 0, 1440, tr(" min"))
        auto.add_row(tr("Wait"), self.automation_settle, note=tr("A file changed more recently than this is left for the next look, so copies and downloads can finish."))
        self.automation_report_only = Switch(tr("Report only, don't apply"), chosen.report_only)
        auto.add_row("", self.automation_report_only,
                     note=tr("Looks run as usual but change nothing. Automation activity says what each file would have been, such as “Would apply”, and every file is looked at again next time."))
        self.automation_preview = Button(tr("Preview a pass"), tr("Look through the watched folders once and list what automation would do, without applying anything."))
        self.automation_preview.clicked.connect(self.preview_automation)
        self.automation_preview_status = Label("", role="hint")
        self.preview_worker = None
        auto.add_row("", self.automation_preview, static=(self.automation_preview_status,),
                     note=tr("Uses the choices on this page as they are now, even before you save them. Nothing is applied, moved, written, or set aside."))
        if tray.available():
            # Automation needs MediaFlo running, so turning it on keeps MediaFlo in the tray as well.
            self.automation_enabled.toggled.connect(lambda on: on and self.keep_in_tray.setChecked(True))
            auto.add_text(Static(tr("Turning automation on keeps MediaFlo running in the tray. The tray and log-in options are in Settings → General."), role="hint"))
        rules = SettingsCard(tr("What is applied on its own"))
        self.automation_movies = Switch(tr("Movies"), chosen.movies)
        self.automation_tv = Switch(tr("TV episodes"), chosen.tv)
        rules.add_row(tr("Kinds"), self.automation_movies, self.automation_tv)
        self.automation_min_score = Choice()
        for score, words in automation.MIN_SCORES:
            self.automation_min_score.addItem(tr(words), score)
        if self.automation_min_score.findData(chosen.min_score) < 0:
            self.automation_min_score.addItem(tr("{v0} and up").format(v0=chosen.min_score), chosen.min_score)
        self.automation_min_score.setCurrentIndex(self.automation_min_score.findData(chosen.min_score))
        rules.add_row(tr("Apply matches"), self.automation_min_score,
                      note=tr("Each match is scored from 0 to 100 by how alike the titles are, whether the years agree, whether another result has the same title, and whether other sources agree. Matches below the score chosen are left for you to check."))
        self.automation_floors = TextArea("\n".join(chosen.floors), "Dune = 90\nThe Office (2005) = 80", height=64)
        self.automation_floors.setAccessibleName(tr("Minimum scores for titles, one on each line"))
        rules.add_row(tr("Minimum for titles"), self.automation_floors,
                      note=tr("Give a show or movie a minimum score of its own, written as Title = 90, one per line. It replaces Apply matches for that title, "
                              "whether higher or lower. Add the year, as Dune (2021) = 90, to tell remakes apart."))
        collections = layout.collections
        self.automation_movie_collection = Choice()
        self.automation_tv_collection = Choice()
        for box, current in ((self.automation_movie_collection, chosen.movie_collection), (self.automation_tv_collection, chosen.tv_collection)):
            box.addItem(tr("The usual one"), "")
            for collection in collections:
                box.addItem(collection, collection)
            if current and box.findData(current) < 0:
                box.addItem(current, current)
            box.setCurrentIndex(max(0, box.findData(current)))
        rules.add_row(tr("Movies go in"), self.automation_movie_collection)
        rules.add_row(tr("TV goes in"), self.automation_tv_collection,
                      note=tr("A collection from Settings → Saving files. The usual one is the first, or the one a file's folder is already in."))
        self.automation_movie_labels = TextArea("\n".join(chosen.movie_labels), "{quality}\n{plex_id}", height=64)
        self.automation_tv_labels = TextArea("\n".join(chosen.tv_labels), "{quality}\n[{codec}]", height=64)
        for box, name, note in (
                (self.automation_movie_labels, tr("Movie labels"), ""),
                (self.automation_tv_labels, tr("TV labels"),
                 tr("Added to the name of each movie or episode applied on its own, as More ▾ → Labels does, one per line. "
                    "Use the labels from Settings → Filenames, such as {quality}, or write your own."))):
            box.setAccessibleName(tr("{v0}, one on each line").format(v0=name))
            insert = Button(tr("Insert label ▾"))
            menu = ActionList(self)
            menu.aboutToShow.connect(lambda menu=menu, box=box: self.fill_label_menu(menu, box))
            insert.setMenu(menu)
            rules.add_row(name, box)
            rules.add_row("", insert, note=note)
        self.automation_list_left = Switch(tr("Add files it leaves alone to the file list"), chosen.list_left)
        rules.add_row("", self.automation_list_left, note=tr("Each one is added once. It is looked at again when it changes, or a day later."))
        where = SettingsCard(tr("Where files go"), tr(
            "Files go to the save location, in the folders from Settings → Saving files. If those are empty, "
            "movies go in {v0} and TV in {v1}. Shows and movies you already have go in their existing folders and collections, as set there. Existing files are never replaced. Automation needs a save location.").format(
            v0=automation.DEFAULT_MOVIE_FOLDERS, v1=automation.DEFAULT_TV_FOLDERS))
        self.automation_page = SettingsPage(tr("Automation"), tr("Apply new files in folders you choose without opening each one."), auto, rules, where,
                                            actions=(self.automation_preview,))

        # Remote access
        shared = remote.options(settings)
        self.remote_code = shared.code or remote.new_code()
        sharing = SettingsCard(tr("Share this MediaFlo"), tr(
            "Let MediaFlo on your other computers, and MediaFlo Remote on your phone or tablet, see what this one is doing "
            "and control it: automation, the file list, and plugins. Turn on either way, or both. Only the devices each way allows "
            "can connect, and only with the pairing code. Sharing works while MediaFlo is running here, in its window or the tray."))
        # Either switch shares this MediaFlo; each lets in only the devices it names.
        self.remote_tailscale = Switch(tr("Over Tailscale, from anywhere"), shared.enabled and shared.tailscale)
        status = getattr(parent, "remote_status", lambda: "")() if shared.sharing else ""
        sharing.add_row("", self.remote_tailscale, note=tr(
            "Needs Tailscale on this computer and the other device, signed in to the same tailnet. Nothing is opened to the internet."))
        self.remote_lan = Switch(tr("On my local network"), shared.enabled and shared.lan)
        sharing.add_row("", self.remote_lan, note=tr(
            "For phones, tablets, and computers on the same Wi-Fi or wired network. Tailscale isn't needed. These "
            "connections are encrypted with this computer's own certificate, and the QR code and link carry its "
            "fingerprint, so MediaFlo Remote trusts only this computer."))
        if status:
            sharing.add_text(Static(status, role="hint"), label=tr("Now"))
        self.remote_lan.toggled.connect(lambda _on: self.refresh_remote_qr())
        self.remote_tailscale.toggled.connect(lambda _on: self.refresh_remote_qr())
        # Sharing starts or stops as soon as it is turned on or off, so a phone can pair before Settings is saved.
        self.remote_tailscale.toggled.connect(lambda _on: self.apply_remote_now())
        self.remote_lan.toggled.connect(lambda _on: self.apply_remote_now())
        if sys.platform.startswith("linux"):
            command = remote.linux_firewall_command(shared.port, remote.lan_networks())
            copy_command = Button(tr("Copy"), tr("Copy the firewall command"), icon="file")
            copy_command.clicked.connect(lambda: QGuiApplication.clipboard().setText(command))
            sharing.add_text(Static(command, role="example"), label=tr("Firewall"))
            sharing.add_row("", copy_command, note=tr(
                "If this computer runs a firewall, such as ufw, it drops connections from your phone without saying so. "
                "Run this in a terminal to let in your local network on MediaFlo's port. Run it again after changing the port."))
        self.remote_port = Number(shared.port, 1024, 65535)
        sharing.add_row(tr("Port"), self.remote_port, note=tr("Other computers use this port with this computer's Tailscale name or address, or its local network address."))
        if sys.platform == "win32":
            firewall = Button(tr("Allow through Windows Firewall"), icon="server")
            firewall.clicked.connect(lambda: remote.allow_through_firewall(self.remote_port.value(), self.remote_lan.isChecked(),
                                                                         self.remote_tailscale.isChecked()))
            sharing.add_row("", firewall, note=tr("Windows blocks other computers until MediaFlo is allowed. This asks for an "
                                                  "administrator's permission and lets in only computers on your Tailscale network, "
                                                  "and your local network when that is on, on this port. Choose it again after "
                                                  "changing the port or turning local network access on."))
        self.remote_code_label = Label(self.remote_code, role="example")
        copy_code = Button(tr("Copy"), tr("Copy the pairing code"), icon="file")
        copy_code.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.remote_code))
        new_code = Button(tr("New code"), tr("Make a new pairing code. Computers using the old one have to be given the new one."), icon="undo")
        new_code.clicked.connect(self.new_remote_code)
        sharing.add_text(self.remote_code_label, label=tr("Pairing code"))
        sharing.add_row("", copy_code, new_code,
                        note=tr("Enter it on the other computer in MediaFlo Remote. Anyone with it can control this MediaFlo, so keep it private."))
        self.remote_plugins = Switch(tr("Let them control plugins too"), shared.plugins)
        sharing.add_row("", self.remote_plugins, note=tr(
            "Plugins that support it share their queue, settings, and actions, such as adding files and starting work. "
            "Off, other computers only see what plugins are doing and can pause or stop it."))
        self.remote_pairing = SettingsCard(tr("Pair a phone or tablet"), tr(
            "MediaFlo Remote on a phone or tablet adds this computer by scanning its QR code, or from its pairing link. "
            "Both hold the pairing code, so show them only on your own devices."))
        self.remote_qr_button = Button(tr("Show QR code"), tr("Show the QR code to scan with MediaFlo Remote"), icon="camera")
        self.remote_qr_button.clicked.connect(self.toggle_remote_qr)
        copy_link = Button(tr("Copy link"), tr("Copy the pairing link, to send to your phone or tablet"), icon="file")
        copy_link.clicked.connect(self.copy_remote_link)
        self.remote_pairing.add_row("", self.remote_qr_button, copy_link, note=tr(
            "In MediaFlo Remote, choose Add computer, then Scan QR code or Paste link. Showing the code or copying the "
            "link puts these settings to use at once, without saving."))
        self.remote_port.valueChanged.connect(lambda _value: self.refresh_remote_qr())
        connecting = SettingsCard(tr("Connect to another MediaFlo"), tr(
            "MediaFlo Remote, from Flow ▾ in the main window or Ctrl+Shift+R, shows another computer's "
            "MediaFlo and lets you run its automation, match and apply files in its list, and use its plugins."))
        open_remote = Button(tr("Open MediaFlo Remote…"), icon="remote")
        open_remote.clicked.connect(lambda: getattr(parent, "show_remote_window", lambda: None)())
        connecting.add_row("", open_remote)
        copy_code_now = Button(tr("Copy pairing code"), tr("Copy the pairing code"), icon="file")
        copy_code_now.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.remote_code))
        self.remote_page = SettingsPage(tr("Remote access"), tr("See and control MediaFlo on your other computers."), sharing,
                                        self.remote_pairing, connecting,
                                        actions=((self.remote_qr_button, self.remote_pairing), copy_code_now))

        # Filenames
        templates = SettingsCard(tr("Name templates"), tr("Fields in braces are filled in for each file. Leave a box empty to use the default."))
        self.movie_template = LineEdit(settings.value("naming/movie_template", DEFAULT_TEMPLATES["movie"], type=str), DEFAULT_TEMPLATES["movie"])
        self.tv_template = LineEdit(settings.value("naming/tv_template", DEFAULT_TEMPLATES["tv"], type=str), DEFAULT_TEMPLATES["tv"])
        templates.add_row(tr("Movies"), self.movie_template)
        templates.add_row(tr("TV episodes"), self.tv_template)
        self.template_example = Label(role="example")
        templates.add_text(self.template_example, label=tr("Example"))
        field_menu = ActionList(self)
        for name, field in TEMPLATE_FIELD_NAMES:
            field_menu.addAction(tr(name) + "\t" + field, lambda field=field: self.insert_field(field))
        field_menu.addSeparator()
        for field, name in MEDIA_FIELD_NAMES.items():
            field_menu.addAction(tr(name) + "\t" + MEDIA_SAMPLES[field], lambda field=field: self.insert_field("{" + field + "}"))
        field_menu.addSeparator()
        for field, name in ID_FIELD_NAMES.items():
            field_menu.addAction(tr(name) + "\t" + ID_SAMPLES[field].strip(), lambda field=field: self.insert_field("{" + field + "}"))
        self.field_button = Button(tr("Insert field ▾"), tr("Add a field to the template you were editing"))
        self.field_button.setMenu(field_menu)
        templates.add_row("", self.field_button, note=tr("{tags} and {labels} choose where release tags and labels go; without them, they follow the name."))
        # Insert field adds to whichever template box was edited last.
        self.template_target = self.movie_template
        for box in (self.movie_template, self.tv_template):
            box.textChanged.connect(self.update_template_example)

        labels = SettingsCard(tr("Labels"), tr("Extra text for filenames. Turn them on for selected files with More ▾ → Labels."))
        self.labels = TextArea(settings.value("filenames/labels", "\n".join(DEFAULT_LABELS), type=str), height=104)
        self.labels.setAccessibleName(tr("Labels, one on each line"))
        labels.add_row(tr("Labels"), self.labels, note=tr("One per line. Labels starting with a letter or digit are joined with a dot (Dune (2021).4K); others are added as written."))
        detail_menu = ActionList(self)
        for field, name in MEDIA_FIELD_NAMES.items():
            detail_menu.addAction(tr(name) + "\t" + MEDIA_SAMPLES[field], lambda field=field: self.insert_detail(field))
        detail_menu.addSeparator()
        for field, name in ID_FIELD_NAMES.items():
            detail_menu.addAction(tr(name) + "\t" + ID_SAMPLES[field].strip(), lambda field=field: self.insert_detail(field))
        self.detail_button = Button(tr("Insert detail ▾"), tr("Insert a video detail, like resolution or audio language, into the label"))
        self.detail_button.setMenu(detail_menu)
        labels.add_row("", self.detail_button)
        self.detail_case = Choice(((tr("Details as usually written: H265, TrueHD, Opus"), False), (tr("Details in upper case: H265, TRUEHD, OPUS"), True)))
        self.detail_case.setAccessibleName(tr("Case of details read from each video"))
        self.detail_case.setCurrentIndex(int(settings.value("filenames/upper_case_details", False, type=bool)))
        self.detail_case.currentIndexChanged.connect(self.update_template_example)
        labels.add_row(tr("Detail case"), self.detail_case)

        tags = SettingsCard(tr("Release tags"), tr("Tags such as 1080p, WEB-DL, or [H265] in the original name are always left out of searches."))
        self.keep_release_tags = Switch(tr("Keep release tags such as 1080p, 4K, or pt1 in new filenames"), settings.value("filenames/keep_tags", False, type=bool))
        tags.add_row("", self.keep_release_tags, note=tr("When off, new names follow your templates exactly."))
        self.tag_delimiters = LineEdit(settings.value("filenames/tag_delimiters", DEFAULT_TAG_DELIMITERS, type=str))
        tags.add_row(tr("Episode names end at"), self.tag_delimiters, note=tr("Separate with spaces. Hyphens need a space on each side and dots must sit between characters, so Spider-Man and Mr. Robot are safe. A resolution like 1080p always ends the name."))
        self.filenames_page = SettingsPage(tr("Filenames"), tr("How new filenames are built after a file is matched."), templates, labels, tags)
        self.update_template_example()

        # Subtitles
        renaming = SettingsCard(tr("Subtitle renaming"), tr("Subtitle files are renamed, not tagged. CC and SDH are normalized to .cc after the language code."))
        self.default_language = LineEdit(options.default_language, tr("None (require a language in each filename)"),
                                         tr("A code such as en or fr, for subtitles with no language in their name or text."))
        renaming.add_row(tr("Default language"), self.default_language, note=tr("Used when neither a subtitle's name nor its text shows its language. Without it, that video is not applied. Each subtitle's card can also set it."))
        self.rename_standard = Switch(tr("Rename regular subtitles"), options.rename_standard)
        renaming.add_row("", self.rename_standard)
        self.rename_captions = Switch(tr("Rename CC / SDH captions"), options.rename_captions)
        renaming.add_row("", self.rename_captions)
        cleanup = SettingsCard(tr("Subtitle cleanup"), tr("More ▾ → Clean up subtitles fixes common problems in SRT files."))
        self.clean_on_apply = Switch(tr("Clean up linked subtitles when applying"), settings.value("subtitles/clean_on_apply", False, type=bool))
        cleanup.add_row("", self.clean_on_apply, note=tr("Uses the fixes last chosen in Fix common errors. Undo puts the subtitles back."))
        self.replacements = TextArea(settings.value("subtitles/replacements", "", type=str), "Kaylie -> Kaylee\nSerentiy -> Serenity", height=84)
        self.replacements.setAccessibleName(tr("Your replacements, one on each line"))
        cleanup.add_row(tr("Replacements"), self.replacements, note=tr("One per line, as find -> replace. Used by the Your replacements fix; a word is only replaced as a whole word."))
        self.ignored_words = TextArea(settings.value("subtitles/ignored_words", "", type=str), "Kaylee\nShiny", height=84)
        self.ignored_words.setAccessibleName(tr("Words spelling leaves alone, one on each line"))
        cleanup.add_row(tr("Leave alone"), self.ignored_words, note=tr("Words Fix spelling, Fix look-alike letters, and Restore missing accents never change, such as names. Right-click one of their changes in the preview to add a word."))
        self.subtitle_page = SettingsPage(tr("Subtitles"), tr("How subtitles linked to each video are renamed with it."), renaming, cleanup)

        # Artwork
        find_artwork = SettingsCard(tr("Find artwork"))
        self.artwork_language = Choice(((tr("Any language"), ""), (tr("Textless (no words)"), TEXTLESS), *((tr(name), code) for code, name in LANGUAGES)))
        self.artwork_language.setCurrentIndex(max(0, self.artwork_language.findData(settings.value("artwork/language", "en", type=str))))
        find_artwork.add_row(tr("Artwork language"), self.artwork_language,
                             note=tr("Prefers this language, then images without text, then the rest; the largest wins within each. "
                                     "Textless prefers images without words; Any language prefers ones with words, in any language. "
                                     "Square art is cut from a poster without words when there is one, whatever this says."))
        sidecars = SettingsCard(tr("Sidecar artwork"), tr("An existing image with the same name is replaced."))
        sidecars.add_text(Static(tr("Whether artwork is saved as an image beside each video is chosen in Settings → Saving files → What applying writes."), role="hint"))
        self.warn_overwrite = Switch(tr("Warn before overwriting existing artwork sidecars"), settings.value("artwork/warn_overwrite", True, type=bool))
        sidecars.add_row("", self.warn_overwrite)
        # Artwork for media servers
        servers = SettingsCard(tr("For media servers"), tr("Choose which images to save for Plex, Jellyfin, and Kodi® when applying files. "
                                                           "Existing images are kept unless you pick a replacement on the Artwork tab."))
        self.art_naming = Choice((naming_title(standard), standard) for standard in (*NAMING, "custom"))
        servers.add_row(tr("Name artwork for"), self.art_naming,
                        note=tr("Choose a naming preset or edit a name below. Automation uses the same names."))
        self.art_name_boxes = {}
        self.poster_boxes = {}
        self.art_boxes = {}
        chosen_posters = appsettings.poster_kinds(settings)
        chosen_art = appsettings.art_kinds(settings)
        current_names = appsettings.art_names(settings)
        names = []
        for key in NAMING[DEFAULT_NAMING]:
            name = kind_name(key)
            box = LineEdit(current_names[key])
            box.setAccessibleName(tr("File name for {v0}").format(v0=name))
            box.textEdited.connect(self.art_name_edited)
            self.art_name_boxes[key] = box
            if key in ART:
                kind = ART[key]
                save = Switch(tr("Save {v0} for media servers").format(v0=name), key in chosen_art,
                              tr("Supported by {v0}.").format(v0=kind.servers) + "\n" + kind.purpose)
                self.art_boxes[key] = save
            else:
                save = Switch(tr("Save show posters") if key == "show" else tr("Save season posters"), key in chosen_posters,
                              tr("For TV in a show folder. The naming preset determines where the season poster goes."))
                self.poster_boxes[key] = save
            names.append((name, box, ".png" if key == "logo" else ".jpg", save))
        servers.add_grid(tr("File names"), names,
                         note=tr("Omit the extension. Use {season} or {season:02d} for the season number and {season_folder}/ to save in the season folder. "
                                 "Movies sharing a folder get their video filename as a prefix."))
        self.art_naming.setCurrentIndex(self.art_naming.findData(appsettings.art_naming(settings)))
        self.art_naming.currentIndexChanged.connect(self.art_naming_chosen)
        thumbnails = SettingsCard(tr("Episode thumbnails"), tr("JPG or PNG episode thumbnails listed on their own."))
        self.thumbnails = Choice(((tr("Keep -thumb when the image's name has it"), "keep"),
                                  (tr("Always end with -thumb, as Kodi names them"), "add"),
                                  (tr("Never add -thumb, as Plex names them"), "remove")))
        self.thumbnails.setAccessibleName(tr("How a thumbnail's new name ends"))
        self.thumbnails.setCurrentIndex(max(self.thumbnails.findData(settings.value("filenames/thumbnails", "keep", type=str)), 0))
        thumbnails.add_row(tr("-thumb"), self.thumbnails, note=tr("Applies to matched names and Batch rename."))
        poster_sets = SettingsCard(tr("Poster sets"), tr("Posters you download yourself, such as a set or ZIP from ThePosterDB."))
        self.poster_sets = Switch(tr("Show Import poster set and Open ThePosterDB on the Artwork tab"), appsettings.poster_sets_shown(settings))
        poster_sets.add_row("", self.poster_sets, note=tr("They sit at the top of Artwork for media servers. A poster set already waiting to be saved is still shown."))
        self.artwork_page = SettingsPage(tr("Artwork"), tr("Which images MediaFlo picks, and how it names and saves them."),
                                         find_artwork, sidecars, servers, thumbnails, poster_sets)

        # Metadata
        from . import plugin_metadata

        plugin_metadata.sync(settings)
        plugin_sources = plugin_metadata.sources()
        sources = SettingsCard(tr("Providers & API keys"),
                               tr("All sources with a key are searched, plus TVmaze and sources from plugins. The preferred one is listed first and wins ties.")
                               + " " + tr("Keys are stored in the {v0}.").format(v0=keystore.storage_name()))
        disabled = appsettings.disabled_sources(settings)
        sources.add_flow(tr("Data from"), (Picture("logo", source, 16) for source in appsettings.enabled_sources(settings)),
                         note=tr("Not affiliated with, endorsed, certified, or otherwise approved by these services. See About for each one's credit."))
        self.plugin_sources = plugin_sources
        self.source_switches = {}
        for source, note in (("tmdb", tr("Movies and TV. Needs a key.")), ("tvdb", tr("Movies and TV. Needs a key.")),
                             ("tvmaze", tr("TV only. Also adds episode stills to shows from other sources."))):
            switch = Switch(tr("Use {v0}").format(v0=SOURCE_NAMES[source]), source not in disabled)
            switch.toggled.connect(lambda _checked: self.fill_metadata_sources())
            self.source_switches[source] = switch
            sources.add_row(SOURCE_NAMES[source], switch, label_picture=Picture("logo", source, 16),
                            note=note + " " + tr("When off, it is never searched and is left out of Match all and the Match window."))
        self.metadata_source = Choice()
        self.fill_metadata_sources(appsettings.metadata_source(settings))
        sources.add_row(tr("Preferred source"), self.metadata_source)
        self.open_plugin_after = None
        for found in plugin_sources:
            open_settings = Button(tr("Open settings"), tr("Save these settings and open {v0}'s window, where its provider's options, keys, and credits are.").format(
                v0=found.plugin.name), icon="settings")
            open_settings.clicked.connect(lambda plugin=found.plugin: self.open_plugin_settings(plugin))
            sources.add_row(found.name, open_settings, label_picture=Picture("logo", found.identifier, 16),
                            note=tr("From the {v0} plugin; covers {v1}. Its options and keys are kept in the plugin.").format(
                                v0=found.plugin.name, v1=source_covers(found)))
        self.tmdb_key = LineEdit(keystore.load_key(settings), tr("Enter your TMDB API key"), password=True)
        self.tmdb_key.setAccessibleName(tr("TMDB API key"))
        sources.add_row(tr("TMDB API key"), self.tmdb_key, note=tr("Use your API key, not the API Read Access Token."))
        self.tvdb_key = LineEdit(keystore.load_key(settings, "tvdb"), tr("Enter your TheTVDB API key"), password=True)
        self.tvdb_key.setAccessibleName(tr("TheTVDB API key"))
        sources.add_row(tr("TheTVDB API key"), self.tvdb_key, note=tr("Create a project key at thetvdb.com."))
        tv_matching = SettingsCard(tr("TV matching"))
        self.match_episodes = Choice(((tr("Season and episode number"), "number"), (tr("Episode title (TMDB only)"), "title")))
        self.match_episodes.setCurrentIndex(self.match_episodes.findData(settings.value("metadata/match_episodes", "number", type=str)))
        tv_matching.add_row(tr("Match episodes by"), self.match_episodes, note=tr("TMDB can also find an episode from its title; the others match by season and episode number."))
        self.episode_order_kind = Choice((tr(name), value) for value, name in ORDER_KINDS.items())
        self.episode_order_kind.setCurrentIndex(max(self.episode_order_kind.findData(appsettings.episode_order_kind(settings)), 0))
        tv_matching.add_row(tr("TV episode order"), self.episode_order_kind,
                            note=tr("For files numbered in a DVD or absolute order. Each show uses its own order of that kind; a show without one uses its usual order, and its files are marked to check. A show's own choice in the Match window or More ▾ → Episode order is kept for it."))
        languages = SettingsCard(tr("Language & region"))
        self.metadata_language = Choice((tr(name), code) for code, name in LANGUAGES)
        self.metadata_language.setCurrentIndex(max(0, self.metadata_language.findData(settings.value("metadata/language", "en", type=str))))
        languages.add_row(tr("Titles and episode details"), self.metadata_language)
        self.metadata_country = Choice((tr(name), code) for code, name in COUNTRIES)
        self.metadata_country.setCurrentIndex(max(0, self.metadata_country.findData(settings.value("metadata/country", "US", type=str))))
        languages.add_row(tr("Country"), self.metadata_country,
                          note=tr("Country affects TMDB search results and content ratings; TVmaze and TheTVDB do not offer languages or countries."))
        cache = SettingsCard(tr("Offline"))
        self.work_offline = Switch(tr("Work offline"), settings.value(metadata_cache.SETTING, False, type=bool),
                                   tr("Match with only what the sources answered before, without going online."))
        cache.add_row("", self.work_offline, note=tr("MediaFlo keeps every answer TMDB, TheTVDB, and TVmaze give, and uses it whenever "
                                                     "they can't be reached. Turn this on to not go online at all: only shows and movies "
                                                     "looked up before can be matched, and artwork not downloaded before is left out. "
                                                     "Answers older than 90 days are removed."))
        self.cache_status = Label(self.cache_text(), role="hint")
        self.clear_cache_button = Button(tr("Clear saved answers"), tr("Remove every saved answer from the metadata sources."))
        self.clear_cache_button.clicked.connect(self.clear_metadata_cache)
        cache.add_row("", self.clear_cache_button, static=(self.cache_status,))
        metadata_page = SettingsPage(tr("Matching & metadata"), tr("Where titles and details come from, and how MediaFlo matches your files."),
                                     sources, tv_matching, languages, cache)
        undo = SettingsCard(tr("Retention"), tr("Applied changes and renames can be undone until they are removed from this history."))
        self.undo_limit = Choice(((tr("For a number of days"), "days"), (tr("A number of changes"), "count"), (tr("Up to a storage size"), "size")))
        self.undo_limit.setAccessibleName(tr("How Undo history is limited"))
        self.undo_values = {kind: settings.value(f"undo/{kind}", default, type=int) for kind, default in UNDO_LIMITS.items()}
        self.undo_value = Number()
        self.undo_value.setAccessibleName(tr("Undo history limit"))
        self.undo_limit.setCurrentIndex(max(self.undo_limit.findData(settings.value("undo/limit", "days", type=str)), 0))
        self.undo_limit.currentIndexChanged.connect(self.undo_limit_changed)
        self.undo_value.valueChanged.connect(lambda value: self.undo_values.__setitem__(self.undo_limit.currentData(), value))
        self.undo_limit_changed()
        history = getattr(parent, "history", None)
        used = ""
        if history is not None:
            try:
                changes, size = history.storage()
                used = " " + plural(changes, "It holds {v0} change now, using {v1}.", "It holds {v0} changes now, using {v1}.").format(
                    v0=changes, v1=size_text(size, appsettings.size_units(settings)))
            except (OSError, ValueError):
                used = ""
        undo.add_row(tr("Keep changes"), self.undo_limit, self.undo_value,
                     note=tr("The most recent change is always kept. Older ones are removed when the limit is reached.") + used)
        self.undo_page = SettingsPage(tr("Undo history"), tr("How long the changes you can undo are kept."), undo)
        self.flow_card = SettingsCard(tr("How files move"), tr(
            "Where files come from, what your plugins do with them, and where MediaFlo puts them. Choose a tile to see its "
            "folders and where it is set up."))
        self.flow_card._add(kind="diagram", flow=self.flow_graph())
        self.flow_page = SettingsPage("AutomationFlo", tr("A map of how files move into, through, and out of MediaFlo."), self.flow_card)

        # Keyboard shortcuts
        shortcut_cards = []
        for group, shortcuts in KEYBOARD_SHORTCUTS:
            card = SettingsCard(tr(group))
            for key, action in shortcuts:
                card.add_pair(QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText), tr(action))
            shortcut_cards.append(card)
        self.shortcuts_page = SettingsPage(tr("Keyboard shortcuts"), tr("Shortcuts work anywhere in the main window; Ctrl+A and Delete work in the file list."), *shortcut_cards)

        # About
        # MediaFlo's logo beside its name and the update options. It stays the most prominent logo on this page, as
        # TMDB's terms ask of its own.
        about = SettingsCard()
        self.check_updates_on_start = Switch(tr("Check for updates when MediaFlo starts"), settings.value("updates/check_on_start", True, type=bool))
        check_now = Button(tr("Check for updates now"), tr("Look for newer MediaFlo and plugin releases on GitHub."))
        check_now.clicked.connect(lambda: self.owner.start_update_check(manual=True) if hasattr(self.owner, "start_update_check") else None)
        license_note = tr("Free and open-source software under the {v0}.").format(
            v0=f"<a href='https://github.com/mjtappert/MediaFlo/blob/main/LICENSE'>{html.escape(tr('MIT License'))}</a>")
        about.add_header(Picture("file", Path(__file__).with_name("assets") / "mediaflo.svg", 56, 56),
                         (Static(tr("MediaFlo {v0}").format(v0=__version__), role="cardTitle"), Static(license_note, rich=True, role="hint")),
                         (self.check_updates_on_start, check_now))
        notes = QTextDocument()
        notes.setMarkdown(release_notes())
        whats_new = SettingsCard(tr("What's new"))
        whats_new.add_text(Static(notes.toHtml(), rich=True, role="richText"))
        credits = SettingsCard(tr("Credits and disclaimer"))
        credits.add_text(Static(attribution_html(), rich=True, role="attribution"))
        credits.add_text(Static(disclaimer_text(), role="attribution"))
        about_page = SettingsPage(tr("About"), "", about, source_credits_card(appsettings.disabled_sources(settings)), tools_card(), whats_new, credits)
        # The keys `settings:<key>` links use; see SETTINGS_PAGES.
        self.pages = {"general": general_page, "file_list": self.file_list_page, "metadata": metadata_page,
                      "filenames": self.filenames_page, "output": self.output_page, "subtitles": self.subtitle_page,
                      "artwork": self.artwork_page, "automation": self.automation_page, "flow": self.flow_page, "remote": self.remote_page, "undo": self.undo_page,
                      "plugins": self.plugins_page, "shortcuts": self.shortcuts_page, "about": about_page}
        for group, members in (
                (tr("App"), (general_page, self.file_list_page, self.plugins_page)),
                (tr("Media workflow"), (metadata_page, self.filenames_page, self.output_page, self.subtitle_page, self.artwork_page)),
                (tr("Automation & history"), (self.automation_page, self.flow_page, self.remote_page, self.undo_page)),
                (tr("Help"), (self.shortcuts_page, about_page))):
            for member in members:
                member.group = group
                self.tabs.addWidget(member)

        # Each control is named for its attribute, so QML items and saved state say which setting they are.
        for name, value in vars(self).items():
            for key, control in (value.items() if isinstance(value, dict) else ((None, value),)):
                if isinstance(control, Control):
                    control.setParent(self)
                    control.setObjectName(f"{name}_{key}" if key else name)
        self.settings_bridge = SettingsBridge(self, self)
        self.tabs.currentChanged.connect(lambda _index: self.tabs.currentWidget() is self.plugins_page and self.load_plugin_index())
        self.settings_view = QuickPanel("Settings", "settings", {"settings": self.settings_bridge}, self)
        self.settings_view.setObjectName("settingsQml")
        self.settings_bridge.panel = self.settings_view
        self.settings_bridge.sync()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.settings_view)
        self.setFocusProxy(self.settings_view)

    def changeEvent(self, event):
        super().changeEvent(event)
        # TheTVDB's logo has a version for light and for dark backgrounds.
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.DevicePixelRatioChange) and hasattr(self, "settings_bridge"):
            self.settings_bridge.refresh_pictures()

    def insert_field(self, field):
        self.template_target.insert(field)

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
            text = "⚠ " + str(error)
        self.folder_example.setText(text)

    def update_template_example(self, *_args):
        """Show what the templates make of a sample movie and episode, or why they cannot be used."""
        templates = {"movie": self.movie_template.text().strip() or DEFAULT_TEMPLATES["movie"],
                     "tv": self.tv_template.text().strip() or DEFAULT_TEMPLATES["tv"]}
        problem = template_error(templates["movie"], "movie") or template_error(templates["tv"], "tv")
        if problem:
            self.template_example.setText("⚠ " + problem)
            return
        upper = bool(self.detail_case.currentData()) if hasattr(self, "detail_case") else False
        movie = Item(path=Path("Dune.2021.mkv"), kind="movie", values={"title": "Dune", "date": "2021-10-22"}, media=dict(MEDIA_SAMPLES),
                     matched=True, tmdb_id=438631, match_source="tmdb")
        episode = Item(path=Path("Show.S01E02.mkv"), kind="tv", season=1, episode=2, media=dict(MEDIA_SAMPLES),
                       matched=True, tmdb_id=108545, match_source="tmdb",
                       values={"title": "Red Coast", "series": "3 Body Problem", "series_year": "2024"})
        try:
            self.template_example.setText("\n".join(proposed_filename(sample, False, templates, upper) for sample in (movie, episode)))
        except ValueError as error:
            self.template_example.setText("⚠ " + str(error))

    def insert_detail(self, field):
        self.labels.insertPlainText("{" + field + "}")

    BUILT_IN_LABELS = (("TMDB (movies and TV)", "tmdb"), ("TVmaze (TV only, no key needed)", "tvmaze"),
                       ("TheTVDB (movies and TV, needs a key)", "tvdb"))

    def enabled_built_in(self):
        return [source for source, switch in self.source_switches.items() if switch.isChecked()]

    def disabled_built_in(self):
        return [source for source, switch in self.source_switches.items() if not switch.isChecked()]

    def fill_metadata_sources(self, chosen=None):
        """The preferred-source list: the built-in sources left on, then plugin sources, keeping the choice if it is
        still there."""
        chosen = chosen if chosen is not None else self.metadata_source.currentData()
        enabled = self.enabled_built_in()
        self.metadata_source.clear()
        for label, value in self.BUILT_IN_LABELS:
            if value in enabled:
                self.metadata_source.addItem(tr(label), value)
        for found in self.plugin_sources:
            self.metadata_source.addItem(plugin_source_label(found), found.identifier)
        self.metadata_source.setCurrentIndex(max(self.metadata_source.findData(chosen), 0))

    def open_setup(self):
        """Save Settings and close them, then have the main window open the welcome and setup."""
        self.open_setup_after = True
        self.accept()
        if self.result() != QDialog.DialogCode.Accepted:
            self.open_setup_after = False

    def open_plugin_settings(self, plugin):
        """Save Settings and close them, then have the main window open the plugin's own window."""
        self.open_plugin_after = plugin
        self.accept()
        if self.result() != QDialog.DialogCode.Accepted:
            self.open_plugin_after = None

    def deleteLater(self):
        # Settings.qml reads settings_bridge, which goes first otherwise.
        self.settings_view.release()
        super().deleteLater()

    def accept(self):
        if not self.enabled_built_in() and not self.plugin_sources:
            self.tabs.setCurrentWidget(self.pages["metadata"])
            QMessageBox.warning(self, tr("No metadata source"), tr("Turn on at least one metadata source, or install a plugin that supplies one."))
            return
        directory = self.output_directory.text().strip()
        if directory and (not Path(directory).is_absolute() or not Path(directory).is_dir()):
            self.tabs.setCurrentWidget(self.output_page)
            self.output_directory.setFocus()
            QMessageBox.warning(self, tr("Invalid save location"), tr("Choose an existing folder by its full path."))
            return
        if self.plugin_enabled.isChecked():
            folder = self.plugin_folder.text().strip()
            installed = getattr(self.owner, "installed_plugins_root", None)
            has_installed = installed is not None and installed().is_dir() and any(
                (child / "plugin.json").is_file() for child in installed().iterdir())
            try:
                if folder or not has_installed:
                    load_plugins(folder)
            except (OSError, ValueError, RuntimeError) as error:
                self.tabs.setCurrentWidget(self.plugins_page)
                QMessageBox.warning(self, tr("Could not load plugin"), str(error))
                return
        for plugin, field in self.plugin_repositories:
            try:
                field.setText(repository(field.text()))
            except ValueError as error:
                self.tabs.setCurrentWidget(self.plugins_page)
                QMessageBox.warning(self, tr("Invalid plugin repository"), f"{plugin.name}: {error}")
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
        problem = automation.floor_problem([line.strip() for line in self.automation_floors.toPlainText().splitlines() if line.strip()])
        if problem:
            self.tabs.setCurrentWidget(self.automation_page)
            self.automation_floors.setFocus()
            QMessageBox.warning(self, tr("Invalid minimum score"), problem)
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

    @staticmethod
    def cache_text():
        count, total = metadata_cache.size()
        return plural(count, "{v0} saved answer, {v1}", "{v0} saved answers, {v1}").format(v0=count, v1=size_text(total)) if count \
            else tr("No saved answers yet.")

    def clear_metadata_cache(self):
        metadata_cache.clear()
        self.cache_status.setText(self.cache_text())

    def media_server_config(self):
        """The media server as these settings have it, before they are saved."""
        return {"kind": self.server_kind.currentData() or "", "url": self.server_url.text().strip().rstrip("/"),
                "token": self.server_token.text().strip(), "local": self.output_directory.text().strip(),
                "remote": self.server_remote.text().strip(), "metadata": self.server_metadata.isChecked(),
                "analyze": self.server_analyze.isChecked()}

    def check_media_server(self):
        config = self.media_server_config()
        self.server_status.setText(tr("Asking the server…"))
        self.server_check.setEnabled(False)
        self.server_worker = Worker(lambda: mediaserver.check(config))

        def answered(result):
            self.server_worker = None
            self.server_check.setEnabled(True)
            self.server_status.setText(("✓ " if result[1] else "✗ ") + result[0])

        self.server_worker.signals.finished.connect(answered)
        self.server_worker.start()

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
        self.library_worker.signals.failed.connect(self.library_read_failed)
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

    @Slot(str)
    def library_read_failed(self, problem):
        self.library_read(None, problem)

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
            menu.addAction(tr("No labels yet: add them in Settings → Filenames"), lambda: self.show_page("filenames"))

    def show_page(self, key):
        """Go to a page by its `settings:<key>` key; an unknown key leaves the page as it is."""
        if key in self.pages:
            self.tabs.setCurrentWidget(self.pages[key])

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

    def flow_graph(self):
        """AutomationFlo's graph for the window Settings belongs to, with the words its compact view shows."""
        from . import flow
        from .flow_view import flow_words
        main = getattr(self, "main", None)
        if not hasattr(main, "automation_status"):
            return {}
        words = flow_words()
        return {**flow.build(main), "logo": words["logo"], "missing": words["missing"], "hint": words["hint"], "openFull": words["openFull"],
                "working": words["working"], "offWord": words["off"], "sendsTo": words["sendsTo"], "byHand": words["byHand"]}

    def refresh_flow(self):
        """Draw AutomationFlo again, as a plugin said something new about its flow."""
        for row in self.flow_card.rows:
            if row.get("kind") == "diagram":
                row["flow"] = self.flow_graph()
        if hasattr(self, "settings_bridge"):
            self.settings_bridge.sync()

    def new_remote_code(self):
        self.remote_code = remote.new_code()
        self.remote_code_label.setText(self.remote_code)
        # The QR code on show carries the new code, so it is put to use now too.
        if getattr(self, "remote_qr_shown", False):
            self.apply_remote_now()
        self.refresh_remote_qr()
        self.settings_bridge.sync()

    def remote_link(self):
        """The pairing link for this computer as Settings shows it now, or "" with no address to put in it: its
        Tailscale address, and with local network access on, its local address and certificate fingerprint."""
        addresses = remote.tailscale_addresses() if self.remote_tailscale.isChecked() else []
        lan = remote.lan_addresses() if self.remote_lan.isChecked() else []
        if not addresses and not lan:
            return ""
        print_ = remote.fingerprint(remote.certificate(self.settings)[0]) if lan else ""
        return remote.pairing_link(remote.computer_name(), addresses[0] if addresses else "", self.remote_port.value(), self.remote_code,
                                   lan[0] if lan else "", print_)

    def apply_remote_now(self):
        """Put the sharing settings on this page to use now, as Save would, so what the QR code or link says works."""
        apply = getattr(self.owner, "apply_remote_choices", None)
        if callable(apply):
            apply(self.remote_sharing(), self.remote_port.value(), self.remote_code, self.remote_plugins.isChecked(),
                  self.remote_lan.isChecked(), self.remote_tailscale.isChecked())

    def remote_sharing(self):
        """Whether Remote access shares this MediaFlo: over Tailscale, the local network, or both."""
        return self.remote_tailscale.isChecked() or self.remote_lan.isChecked()

    def copy_remote_link(self):
        self.apply_remote_now()
        link = self.remote_link()
        if link:
            QGuiApplication.clipboard().setText(link)
        else:
            self.toggle_remote_qr(show=True)

    def toggle_remote_qr(self, show=None):
        """Show the QR code and link under the pairing buttons, or hide them again."""
        shown = any(row.get("pairing") for row in self.remote_pairing.rows)
        self.remote_qr_shown = (not shown) if show is None else show
        if self.remote_qr_shown:
            self.apply_remote_now()
        self.refresh_remote_qr()

    def refresh_remote_qr(self):
        card = self.remote_pairing
        card.rows = [row for row in card.rows if not row.get("pairing")]
        if getattr(self, "remote_qr_shown", False):
            link = self.remote_link()
            if not self.remote_sharing():
                card._add(kind="static", static=(Static(tr("Turn on sharing over Tailscale or on your local network above, "
                                                          "then show the code again."), role="hint"),), pairing=True)
            elif not link:
                card._add(kind="static", static=(Static(tr("Tailscale isn't connected on this computer, so there is no address to "
                                                          "put in the code. Start Tailscale, or turn on local network access, then "
                                                          "show the code again."), role="hint"),),
                          pairing=True)
            elif remote.qr_matrix(link) is None:
                card._add(kind="static", static=(Static(link, role="example"),), pairing=True,
                          note=tr("This copy of MediaFlo can't draw QR codes. Copy the link and paste it in MediaFlo Remote instead."))
            else:
                card._add(kind="static", static=(Static(picture=Picture("qr", link, 220), role="qr"),), pairing=True)
                card._add(kind="static", static=(Static(link, role="example"),), pairing=True,
                          note=tr("Anyone with this code can control this MediaFlo. Hide it when your device has it."))
        self.remote_qr_button.setText(tr("Hide QR code") if getattr(self, "remote_qr_shown", False) else tr("Show QR code"))
        if hasattr(self, "settings_bridge"):
            self.settings_bridge.sync()

    def automation_options(self):
        return automation.Options(
            enabled=self.automation_enabled.isChecked(),
            folders=tuple(line.strip() for line in self.automation_folders.toPlainText().splitlines() if line.strip()),
            interval=self.automation_interval.value(), settle=self.automation_settle.value(),
            min_score=self.automation_min_score.currentData(), movies=self.automation_movies.isChecked(), tv=self.automation_tv.isChecked(),
            movie_collection=self.automation_movie_collection.currentData() or "", tv_collection=self.automation_tv_collection.currentData() or "",
            list_left=self.automation_list_left.isChecked(),
            movie_labels=tuple(parse_labels(self.automation_movie_labels.toPlainText())),
            tv_labels=tuple(parse_labels(self.automation_tv_labels.toPlainText())),
            report_only=self.automation_report_only.isChecked(),
            floors=tuple(line.strip() for line in self.automation_floors.toPlainText().splitlines() if line.strip()))

    def preview_automation(self):
        """Run one pass over the watched folders in the background without applying anything, and list the result."""
        if self.preview_worker is not None:
            return
        problem = automation.floor_problem(self.automation_options().floors)
        if problem:
            self.tabs.setCurrentWidget(self.automation_page)
            self.automation_floors.setFocus()
            QMessageBox.warning(self, tr("Invalid minimum score"), problem)
            return
        chosen = self.automation_options()
        # A settings object of its own, as QSettings is not shared between threads.
        settings = QSettings(self.settings.fileName(), self.settings.format())
        self.preview_worker = Worker(lambda: automation.run_pass(settings, chosen=chosen, dry_run=True))
        self.automation_preview.setEnabled(False)
        self.automation_preview_status.setText(tr("Looking through the watched folders…"))
        self.preview_worker.signals.finished.connect(self.preview_done)
        self.preview_worker.signals.failed.connect(self.preview_failed)
        self.preview_worker.start()

    def preview_done(self, result):
        self.preview_worker = None
        self.automation_preview.setEnabled(True)
        self.automation_preview_status.setText("")
        AutomationPreviewDialog(result, self).exec()

    def preview_failed(self, message):
        self.preview_worker = None
        self.automation_preview.setEnabled(True)
        self.automation_preview_status.setText(tr("The preview stopped: {v0}").format(v0=message))

    def browse_scan_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Choose folder to scan on start"), self.scan_folder.text().strip())
        if directory:
            self.scan_folder.setText(directory)

    def plugins_turned_off(self):
        """The IDs of the plugins whose switch is off, in the order they are listed."""
        return [identifier for identifier in self.plugin_order
                if identifier in self.plugin_switches and not self.plugin_switches[identifier].isChecked()]

    def plugin_repository_choices(self):
        """{plugin ID: owner/name} as typed for each plugin, checked when Settings is saved."""
        return {plugin.identifier: field.text().strip() for plugin, field in self.plugin_repositories}

    def _add_installed_plugin_row(self, plugin, installed_root, field=None):
        if field is None:
            field = LineEdit(plugin.updates, tr("owner/name or github.com link"))
        remove = Button(tr("Remove"), tr("Delete {v0} and its files.").format(v0=plugin.name), icon="trash")
        remove.clicked.connect(lambda plugin=plugin: self.remove_plugin(plugin))
        folder = plugin.entry.parent
        where = tr("Installed by MediaFlo.") if folder.parent == installed_root else str(folder)
        picture = Picture("file", str(plugin.logo), 72, 24) if plugin.logo else None
        # The arrows come last so they, Remove, and Add as app keep their places in every plugin's line.
        order_controls, app_controls = [], []
        # On or off without removing it: off, it has no button, takes no part in Automation, metadata, or uploads,
        # and AutomationFlo and MediaFlo Remote leave it out, until it is turned back on.
        switch = self.plugin_switches.get(plugin.identifier)
        if switch is None:
            on = plugin.identifier not in self.plugins_off_at_start
            switch = Switch(tr("On") if on else tr("Off"), on,
                            tr("Turn {v0} on or off without removing it. Off, it has no button and does nothing until "
                               "you turn it back on.").format(v0=plugin.name))
            switch.setAccessibleName(tr("{v0} on").format(v0=plugin.name))
            switch.toggled.connect(lambda checked, switch=switch: switch.setText(tr("On") if checked else tr("Off")))
            self.plugin_switches[plugin.identifier] = switch
        if len(self.plugin_order) > 1:
            position = self.plugin_order.index(plugin.identifier) if plugin.identifier in self.plugin_order else -1
            up = Button("", tr("Move {v0} up, so its button comes earlier on the main window").format(v0=plugin.name),
                        icon="up")
            down = Button("", tr("Move {v0} down, so its button comes later on the main window").format(v0=plugin.name),
                          icon="down")
            up.setEnabled(position > 0)
            down.setEnabled(0 <= position < len(self.plugin_order) - 1)
            up.clicked.connect(lambda identifier=plugin.identifier: self.move_plugin(identifier, -1))
            down.clicked.connect(lambda identifier=plugin.identifier: self.move_plugin(identifier, 1))
            order_controls = [up, down]
        badge, tip = {"alpha": (tr("ALPHA"), tr("{v0} is an early alpha: expect missing pieces and rough edges.")),
                      "beta": (tr("BETA"), tr("{v0} is in beta, early in its development: keep copies of anything "
                                              "important until you trust it.")),
                      "rc": (tr("RC"), tr("{v0} is a release candidate: nearly done, and being checked before it's called stable."))}.get(plugin.stage, ("", ""))
        if plugin.app and plugin_apps.supported() and callable(getattr(self.owner, "set_plugin_app", None)):
            app = Button("", "", icon="apps")
            self._label_app_button(app, plugin)
            app.clicked.connect(lambda plugin=plugin, app=app: self.toggle_plugin_app(plugin, app))
            app_controls = [app]
        self.plugins_card.add_row(plugin.name, field, note=where, heading=True, label_picture=picture,
                                  label_icon=plugin.icon, label_badge=badge, badge_tip=tip.format(v0=plugin.name),
                                  label_detail=plugin.version, actions=(*app_controls, remove, *order_controls), lead=(switch,))
        self.plugins_card.rows[-1]["plugin"] = plugin.identifier
        self.plugin_repositories.append((plugin, field))
        return self.plugins_card.rows[-1]

    @staticmethod
    def _label_app_button(button, plugin):
        if plugin_apps.added(plugin):
            button.setText(tr("Remove app"))
            button.setToolTip(tr("Take {v0} out of your app launcher.").format(v0=plugin.name))
        else:
            button.setText(tr("Add as app"))
            button.setToolTip(tr("Add {v0} to your app launcher, to open it on its own without the MediaFlo window. "
                                 "MediaFlo then waits in the system tray.").format(v0=plugin.name))

    def toggle_plugin_app(self, plugin, button):
        """Add the plugin to the app launcher, or take it out, at once rather than when Settings is saved."""
        problem = self.owner.set_plugin_app(plugin, not plugin_apps.added(plugin))
        if problem:
            QMessageBox.warning(dialog_parent(self), tr("Add as app"), problem)
        self._label_app_button(button, plugin)

    def describe_installed_plugins(self):
        text = tr("Each plugin's GitHub repository, which MediaFlo checks for a newer release when it checks for its own updates.")
        if len(self.plugin_order) > 1:
            text += " " + tr("The arrows set the order of the plugin buttons at the top right of the main window. "
                             "From three plugins, the first keeps its button and the rest share Plugins ▾; "
                             "with plugin buttons as icons, the first three keep theirs from four plugins.")
        self.plugins_card.description = text

    def move_plugin(self, identifier, step):
        """Move a plugin's button `step` places earlier (-1) or later (1) on the main window, once Settings is saved."""
        index = self.plugin_order.index(identifier)
        other = index + step
        if 0 <= other < len(self.plugin_order):
            self.plugin_order[index], self.plugin_order[other] = self.plugin_order[other], self.plugin_order[index]
            self.refresh_installed_plugins()

    def refresh_installed_plugins(self):
        """Rebuild the plugin rows from the owner's just-reloaded plugin list, preserving typed repositories."""
        selected_destination = self.transcode_destination.currentData()
        if not selected_destination:
            selected_destination = self.settings.value("plugins/destination", "", type=str)
        self.transcode_destination.clear()
        self.transcode_destination.addItem(tr("Local output folder"), "")
        for plugin in getattr(self.owner, "plugins", []) or []:
            if plugin.destination is not None:
                self.transcode_destination.addItem(plugin.name, plugin.identifier)
        destination_index = self.transcode_destination.findData(selected_destination)
        self.transcode_destination.setCurrentIndex(max(0, destination_index))
        self.destination_configure_button.setEnabled(bool(self.transcode_destination.currentData()))
        selected_upload = self.upload_plugin.currentData() or self.settings.value("plugins/upload", "", type=str)
        self.upload_plugin.clear()
        self.upload_plugin.addItem(tr("This computer"), "")
        for plugin in getattr(self.owner, "plugins", []) or []:
            if plugin.upload is not None:
                self.upload_plugin.addItem(plugin.name, plugin.identifier)
        self.upload_plugin.setCurrentIndex(max(0, self.upload_plugin.findData(selected_upload)))
        self.upload_configure_button.setEnabled(bool(self.upload_plugin.currentData()))
        fields = {plugin.identifier: field for plugin, field in self.plugin_repositories}
        rows = [row for row in self.plugins_card.rows
                if "plugin" not in row and not any(item is self.no_plugins_hint for item in row["static"])]
        self.plugins_card.rows = rows
        self.plugin_repositories = []
        installed_root = getattr(self.owner, "installed_plugins_root", None)
        installed_root = installed_root().resolve() if installed_root else None
        plugins = order_plugins(installed_plugins(self.owner), self.plugin_order)
        self.plugin_order = [plugin.identifier for plugin in plugins]
        plugin_rows = [self._add_installed_plugin_row(plugin, installed_root, fields.get(plugin.identifier))
                       for plugin in plugins]
        self.plugins_card.rows = [row for row in self.plugins_card.rows if row not in plugin_rows]
        check_index = next((index for index, row in enumerate(self.plugins_card.rows)
                            if self.check_plugins_button in row["controls"]), len(self.plugins_card.rows))
        self.plugins_card.rows[check_index + 1:check_index + 1] = plugin_rows
        if not self.plugin_repositories:
            self.plugins_card.rows.insert(check_index + 1, {"label": "", "note": "", "controls": (),
                                              "static": (self.no_plugins_hint,), "kind": "static",
                                              "label_picture": None})
        self.check_plugins_button.setEnabled(bool(self.plugin_repositories))
        self.describe_installed_plugins()
        self.settings_bridge.sync()

    def build_plugin_index(self):
        """Draw the plugin index as rows: a logo, the name and category, what it does, and an Install button, or a note
        that it needs a newer MediaFlo. Plugins already installed are left out; they are in Installed plugins."""
        card = self.plugin_index_card
        card.rows = []
        self.plugin_index_buttons = []
        installed = {plugin.identifier for plugin in installed_plugins(self.owner)}
        for entry in self.plugin_index:
            if entry["id"] in installed:
                continue
            summary, description = plugin_index.localized(entry)
            old = plugin_index.needs_newer(entry)
            button = Button(tr("Install"), description, icon="import")
            button.setEnabled(not old)
            button.setAccessibleName(tr("Install {v0}").format(v0=entry["name"]))
            button.clicked.connect(lambda entry=entry: self.install_plugin(entry["repository"]))
            self.plugin_index_buttons.append(button)
            badge, tip = ("", "")
            if old:
                badge = tr("Needs MediaFlo {v0}").format(v0=entry["mediaflo"])
                tip = tr("{v0} needs MediaFlo {v1} or later. You have {v2}.").format(v0=entry["name"], v1=entry["mediaflo"], v2=__version__)
            logo = plugin_index.logo_file(entry)
            card.add_row(entry["name"], button, note=summary, heading=True,
                         label_picture=Picture("file", str(logo), 24, 24) if logo else None, label_icon="apps",
                         label_badge=badge, badge_tip=tip, label_detail=plugin_index.category_name(entry["category"]))
        if not card.rows:
            card.add_text(Static(tr("Every plugin listed here is installed. Browse plugins below finds more.") if self.plugin_index
                                 else tr("The plugin list isn't available. Use Browse plugins below."), role="hint"))
        bridge = getattr(self, "settings_bridge", None)
        if bridge is not None:
            bridge.sync()

    def load_plugin_index(self):
        """Once, when Plugins is first shown, ask the main window to read the newer index from GitHub."""
        if self.index_fetched or self.index_fetcher is None:
            return
        self.index_fetched = True
        self.index_fetcher(self.set_plugin_index)

    def set_plugin_index(self, entries):
        """Show the index read from GitHub in place of the bundled one."""
        if entries:
            self.plugin_index = entries
            self.build_plugin_index()

    def install_plugin(self, name=None):
        try:
            name = repository(name if isinstance(name, str) else self.plugin_repository.text())
        except ValueError as error:
            self.plugin_install_status.setText(str(error))
            return
        if not name:
            self.plugin_install_status.setText(tr("Enter the plugin's GitHub repository first."))
            return
        if not hasattr(self.owner, "install_plugin_release"):
            return
        self.set_plugin_installing(True)
        self.plugin_install_status.setText(tr("Downloading and installing {v0}…").format(v0=name))
        self.owner.install_plugin_release(name, lambda plugin, problem: self.plugin_installed(name, plugin, problem))

    def install_plugin_file(self):
        archive, _ = QFileDialog.getOpenFileName(self, tr("Choose plugin .zip file"), str(Path.home() / "Downloads"),
                                                 tr("Plugin .zip files (*.zip)"))
        if not archive or not hasattr(self.owner, "install_plugin_file"):
            return
        self.set_plugin_installing(True)
        name = Path(archive).name
        self.plugin_install_status.setText(tr("Installing {v0}…").format(v0=name))
        self.owner.install_plugin_file(archive, lambda plugin, problem: self.plugin_installed(name, plugin, problem))

    def set_plugin_installing(self, busy):
        self.install_plugin_button.setEnabled(not busy)
        self.install_plugin_file_button.setEnabled(not busy)
        if busy:
            for button in self.plugin_index_buttons:
                button.setEnabled(False)
        else:
            self.build_plugin_index()

    def plugin_installed(self, name, plugin, problem):
        self.set_plugin_installing(False)
        if problem:
            self.plugin_install_status.setText(tr("Could not install {v0}: {v1}").format(v0=name, v1=problem))
            return
        self.plugin_enabled.setChecked(True)
        if "/" in name:
            self.plugin_repository.clear()
        self.refresh_installed_plugins()
        self.build_plugin_index()
        message = tr("Installed {v0} {v1}. Open it from the top bar.").format(v0=plugin.name, v1=plugin.version)
        loaded = next((item for item in getattr(self.owner, "plugins", []) if item.identifier == plugin.identifier), None)
        if loaded is not None and loaded.entry.parent != plugin.entry.parent:
            # A plugin with the same ID in the chosen plugin folder comes first.
            message = tr("Installed {v0} {v1}, but the copy in your plugin folder ({v2}) is used instead. Clear the plugin "
                         "folder above to use the installed one.").format(v0=plugin.name, v1=plugin.version, v2=loaded.entry.parent)
        elif hasattr(self.owner, "plugin_reload_note"):
            note = self.owner.plugin_reload_note(plugin)
            if note:
                message += " " + note
        self.plugin_install_status.setText(message)

    def remove_plugin(self, plugin):
        """Ask, then delete the plugin's folder and forget it. Its saved settings and presets go too only when asked."""
        if not hasattr(self.owner, "remove_plugin"):
            return
        folder = plugin.entry.parent
        box = QMessageBox(QMessageBox.Icon.Warning, tr("Remove {v0}?").format(v0=plugin.name),
                          tr("Delete {v0} and everything in its folder? This cannot be undone.").format(v0=plugin.name),
                          QMessageBox.StandardButton.NoButton, self)
        details = str(folder)
        if (folder / ".git").exists():
            details += "\n\n" + tr("This folder is a Git repository. Work that is not pushed elsewhere will be lost.")
        box.setInformativeText(details)
        forget = QCheckBox(tr("Also delete its saved settings and presets"))
        box.setCheckBox(forget)
        delete = box.addButton(tr("Delete plugin"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not delete:
            return
        try:
            self.owner.remove_plugin(plugin, forget_settings=forget.isChecked())
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Could not remove plugin"), str(error))
            return
        self.refresh_installed_plugins()
        self.plugin_folder.setText(self.owner.settings.value("plugins/folder", "", type=str))
        if not self.plugin_repositories and not self.plugin_folder.text().strip():
            self.plugin_enabled.setChecked(False)
        self.plugin_check_status.setText(tr("Removed {v0}.").format(v0=plugin.name))
        self.settings_bridge.sync()

    def check_plugins(self):
        if not hasattr(self.owner, "check_plugin_updates_now"):
            return
        self.check_plugins_button.setEnabled(False)
        self.plugin_check_status.setText(tr("Checking…"))
        self.owner.check_plugin_updates_now(self.plugins_checked, self.plugin_update_folder.text())

    def plugins_checked(self, found, unreadable, problem=""):
        self.check_plugins_button.setEnabled(True)
        if problem:
            text = tr("Could not check plugins: {v0}").format(v0=problem)
        elif found:
            text = "\n".join(tr("{v0} {v1} is available. You have {v2}.").format(v0=item["name"], v1=item["version"], v2=item["current"])
                             for item in found)
        else:
            text = tr("Your plugins are up to date.")
            toast = getattr(self.owner, "toast", None)
            if callable(toast):
                toast(text)
        unreadable = [name for name in unreadable if name not in {item["name"] for item in found}]
        if unreadable:
            text += "\n" + tr("Couldn't check GitHub for {v0}. A private repository can't be checked; put its release "
                              ".zip file in the updates folder instead.").format(v0=", ".join(unreadable))
        self.plugin_check_status.setText(text)
        if found:
            self.owner.offer_plugin_updates(found, self.plugin_updated)

    def plugin_updated(self, plugin, problem):
        if problem:
            self.plugin_check_status.setText(tr("The plugin could not be updated: {v0}").format(v0=problem))
            return
        self.refresh_installed_plugins()
        message = tr("{v0} {v1} is installed.").format(v0=plugin.name, v1=plugin.version)
        note = self.owner.plugin_reload_note(plugin) if hasattr(self.owner, "plugin_reload_note") else ""
        self.plugin_check_status.setText(f"{message} {note}" if note else message)

    def browse_plugin_update_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Choose plugin updates folder"),
                                                     self.plugin_update_folder.text().strip() or str(Path.home() / "Downloads"))
        if directory:
            self.plugin_update_folder.setText(directory)

    def choose_plugin_icons(self, checked):
        self.plugin_icons_choice = checked

    def follow_strip_embedded(self):
        """Removing what is inside the videos goes only with "images_nfo"; with another choice it is off and cannot be turned on."""
        only = self.write_mode.currentData() == "images_nfo"
        self.strip_embedded.setEnabled(only)
        if not only:
            self.strip_embedded.setChecked(False)

    def choose_strip_embedded(self, checked):
        """Turning it on asks twice, because it deletes tags from every video applied from now on. Turning it off asks nothing."""
        if checked and not (confirm_strip_embedded(self) and confirm_strip_embedded_again(self)):
            self.strip_embedded.setChecked(False)

    def follow_plugin_icons(self):
        """The plugin icon switch shows what the Button labels choice gives until it is set: icons with Adaptive, and
        always with Icons only."""
        mode = self.button_labels.currentData()
        self.plugin_icons.setEnabled(mode != "icons")
        self.plugin_icons.setChecked(mode == "icons" or (self.plugin_icons_choice if self.plugin_icons_choice is not None
                                                         else mode == "adaptive"))

    def browse_plugin_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Choose plugin folder"), self.plugin_folder.text().strip())
        if directory:
            self.plugin_folder.setText(directory)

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


def candidate_level(candidate):
    """The colour a result is shown in: by its score, green from 75, orange from 60, and red below; by how alike the
    titles are for a result that was not scored."""
    if not candidate.reasons:
        return CONFIDENCE_LEVELS[candidate.confidence]
    return "ready" if candidate.score >= 75 else "orange" if candidate.score >= 60 else "red"


def with_score(words, candidate):
    """Words about a result followed by its score, as Exact · 92, or alone for a result that was not scored."""
    return tr("{v0} · {v1}").format(v0=words, v1=candidate.score) if candidate.reasons else words


def confirm_strip_embedded(parent=None):
    """The first warning before the video's own tags are removed when applying. Cancel is the default."""
    box = QMessageBox(QMessageBox.Icon.Warning, tr("Remove tags inside your videos?"),
                      tr("From now on, every video you apply, including those applied by automation, has the title, tags, and cover art "
                         "inside it deleted, whoever wrote them."), QMessageBox.StandardButton.NoButton, parent)
    box.setInformativeText(tr("Players and media servers that read the tags inside a video will no longer see them. The video's picture, "
                              "sound, subtitles, and chapters are not touched. Only Undo puts the tags back."))
    go = box.addButton(tr("Continue"), QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is go


def confirm_strip_embedded_again(parent=None):
    """The second, stronger warning: the button stays off until the person says they understand. Cancel is the default."""
    box = QMessageBox(QMessageBox.Icon.Warning, tr("Are you sure?"),
                      tr("ARE YOU SURE? The tags inside your videos will be deleted."), QMessageBox.StandardButton.NoButton, parent)
    box.setInformativeText(tr("Videos applied from now on lose the tags and cover art inside them, and only Undo brings them back."))
    understand = QCheckBox(tr("I understand the tags inside my videos will be deleted"))
    box.setCheckBox(understand)
    go = box.addButton(tr("Remove tags"), QMessageBox.ButtonRole.DestructiveRole)
    cancel = box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
    go.setEnabled(False)
    understand.toggled.connect(go.setEnabled)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is go and understand.isChecked()


class MatchReviewDialog(QuickDialog):
    """Pick a match for each file from every available source; nothing is downloaded until the choices are accepted.
    The files, results, and the chosen result's details are drawn by MatchReview.qml; `current_row` is the file shown."""

    def __init__(self, rows, keys, parent=None, languages=("en", "en", "US"), remembered=None, kind="aired"):
        super().__init__(tr("Choose matches"), parent, size=(1040, 660), minimum=(980, 560))
        self.languages = languages
        # Episode orders: the one kept for each show, the kind asked for across the window, each show's orders once
        # looked up, and the orders picked for single shows here.
        self.remembered = dict(remembered or {})
        self.kind = kind
        self.show_orders = {}
        self.order_requests = set()
        self.picked = {}
        self.rows = [(item, list(candidates)) for item, candidates in rows]
        self.keys = dict(keys)
        self.choices = [candidates[0] if candidates else None for _, candidates in self.rows]
        self.pixmaps = {}
        self.requested = set()
        self.alive = True
        self.current_row = -1
        # The selected show's episode orders as listed under Selected, as (label, (order, name)); None while looking.
        self.order_options = []
        # Each result's poster address once it has downloaded, by (source, poster path).
        self.poster_urls = {}
        self.result_keys = []
        sources = ", ".join(SOURCE_NAMES[source] for source in self.keys)
        self.file_rows = RowModel(["name", "detail", "level", "pill", "tip"], self)
        self.file_rows.set_rows([{"name": item.path.name, "detail": "", "level": "muted", "pill": "", "tip": ""} for item, _ in self.rows])
        self.results = RowModel(["title", "detail", "overview", "level", "pill", "flags", "poster", "leave"], self)
        for row in range(len(self.rows)):
            self.update_file_row(row)
        self.set_state(kind=kind if kind in ORDER_KINDS else "aired", searching=False)
        self.update_summary()
        self.show_candidates(-1)
        if self.rows:
            self.select_file(0)
        words = {"title": plural(len(self.rows), "Choose matches for {v0} file", "Choose matches for {v0} files").format(v0=len(self.rows)),
                 "summary": tr("Results from {v0}. Pick one for each file, or leave it as is. Nothing is written until you apply.").format(v0=sources),
                 "searchPlaceholder": tr("Search another title for this file…"), "search": tr("Search"), "selected": tr("Selected"),
                 "dataFrom": tr("Data from"), "episodeOrder": tr("Episode order"), "top": tr("Use top suggestions"),
                 "topTip": tr("Choose the first suggestion for every file that has one."), "sameShowTip": tr("Choose this show for the other files of it in this window, from the same name or folder. Each keeps its own season and episode."), "leaveAll": tr("Leave all unchanged"),
                 "kind": tr("TV episode order"), "cancel": tr("Cancel"),
                 "kindTip": tr("The order TV files in this window are numbered in. Each show uses its own order of this kind; pick a show's order under Selected to change just that show.")}
        kinds = [{"value": value, "label": tr(name)} for value, name in ORDER_KINDS.items()]
        self.show_qml("MatchReview", words, scheme="posters", fileRows=self.file_rows, results=self.results, kinds=kinds)

    @Slot(int)
    def select_file(self, row):
        """Show the results for file `row`, as clicking it does."""
        if not 0 <= row < len(self.rows):
            return
        self.current_row = row
        self.set_state(currentRow=row)
        self.show_candidates(row)
        self.update_same_show()

    def client(self, source):
        return make_client(source, self.keys.get(source, ""), *self.languages)

    def file_label(self, row):
        item, candidates = self.rows[row]
        choice = self.choices[row]
        if choice is not None:
            outcome = tr("{v0} ({v1}) · {v2}").format(v0=choice.title, v1=choice.year or 'year unknown', v2=SOURCE_NAMES[choice.source])
        else:
            outcome = tr("Leave unchanged") if candidates else tr("No match found")
        return tr("{v0}\n→ {v1}").format(v0=item.path.name, v1=outcome)

    def update_file_row(self, row):
        _, candidates = self.rows[row]
        choice = self.choices[row]
        if choice is not None:
            detail = tr("→ {v0} ({v1}) · {v2}").format(v0=choice.title, v1=choice.year or tr("year unknown"), v2=SOURCE_NAMES[choice.source])
            level, pill = candidate_level(choice), with_score(tr(CONFIDENCE_SHORT[choice.confidence]), choice)
        else:
            detail, level, pill = tr("Left unchanged") if candidates else tr("No result · left unchanged"), "muted", tr("None")
        self.file_rows.update(row, detail=detail, level=level, pill=pill, tip=self.file_label(row))
        matched = sum(choice is not None for choice in self.choices)
        self.set_state(filesTitle=tr("Files · {v0} of {v1} will be matched").format(v0=matched, v1=len(self.rows)))

    def show_candidates(self, row):
        rows, self.result_keys = [], []
        current = -1
        title = ""
        if 0 <= row < len(self.rows):
            _, candidates = self.rows[row]
            title = tr("Results for {v0}").format(v0=self.rows[row][0].path.name)
            rows.append({"title": tr("Leave unchanged"), "detail": tr("Keep this file's current name and tags"), "overview": "",
                         "level": "muted", "pill": "", "flags": [], "poster": "", "leave": True})
            self.result_keys.append(None)
            for candidate in candidates:
                poster = candidate.result.get("poster_path")
                key = (candidate.source, poster) if poster else None
                rows.append({"title": tr("{v0} · {v1}").format(v0=candidate.title, v1=candidate.year or tr("year unknown")),
                             "detail": f"{SOURCE_NAMES[candidate.source]} {candidate.result.get('id')}",
                             "overview": " ".join((candidate.result.get("overview") or "").split()),
                             "level": candidate_level(candidate), "pill": with_score(confidence_label(candidate.confidence), candidate),
                             "flags": [{"label": label, "level": level} for _key, label, level in match_flags(candidate.reasons)][:2],
                             "poster": self.poster_urls.get(key, ""), "leave": False})
                self.result_keys.append(key)
                if key and key not in self.poster_urls:
                    self.request_thumbnail(*key)
            choice = self.choices[row]
            current = 0 if choice is None else candidates.index(choice) + 1
        self.results.set_rows(rows)
        # Set twice so the list follows even when the index is the same as the previous file's.
        self.set_state(resultsTitle=title, currentResult=-1)
        self.set_state(currentResult=current)
        self.show_detail(row)

    def pick_candidate(self, index):
        """Choose result `index` for the current file, as clicking it does; 0 leaves the file unchanged."""
        self.choose(index)

    @staticmethod
    def episode_note(candidate):
        if candidate.inferred:
            _, _, season, episode = candidate.inferred
            note = tr("Episode S{v0:02d}E{v1:02d} was found from the title.").format(v0=season, v1=episode)
        else:
            note = confidence_reason(candidate.confidence)
        return note + "\n" + score_text(candidate.reasons, " · ") if candidate.reasons else note

    @Slot(int)
    def choose(self, index):
        row = self.current_row
        if not 0 <= row < len(self.rows) or not 0 <= index <= len(self.rows[row][1]):
            return
        candidates = self.rows[row][1]
        self.choices[row] = candidates[index - 1] if index > 0 else None
        self.set_state(currentResult=index)
        self.update_file_row(row)
        self.show_detail(row)
        self.update_summary()

    def show_detail(self, row):
        from PySide6.QtCore import QUrl
        from .source_logos import logo_files

        choice = self.choices[row] if 0 <= row < len(self.rows) else None
        if choice is None:
            known = 0 <= row < len(self.rows)
            self.set_state(poster="", posterText=tr("No poster"), detailTitle=tr("Leave unchanged") if known and self.rows[row][1] else tr("No match found") if known else "",
                           detailMeta="", sourceName="", sourceUrl="", sourceTip="", logoLight="", logoDark="", overview="",
                           bannerLevel="muted", bannerHeadline=tr("Left unchanged") if known else "",
                           bannerDetails=tr("Search for another title above.") if known and not self.rows[row][1] else tr("This file will be left unchanged."))
            self.show_orders_for(-1)
            return
        kind = "tv" if choice.inferred else self.rows[row][0].kind
        url = title_url(choice.source, kind, choice.result.get("id"))
        name = SOURCE_NAMES[choice.source]
        files = logo_files(choice.source)
        logos = [QUrl.fromLocalFile(str(logo)).toString() for logo in files] if files else ["", ""]
        poster = choice.result.get("poster_path")
        key = (choice.source, poster) if poster else None
        self.set_state(detailTitle=choice.title, detailMeta=tr("{v0} · {v1} {v2}").format(v0=choice.year or tr("Year unknown"), v1=SOURCE_NAMES[choice.source], v2=choice.result.get('id')),
                       sourceName=name, sourceUrl=url, sourceTip=tr("Open on {v0}").format(v0=name) + (f"\n{url}" if url else ""),
                       logoLight=logos[0], logoDark=logos[1], bannerLevel=candidate_level(choice) if choice.reasons or not choice.inferred else "ready",
                       bannerHeadline=tr("{v0} · score {v1} of 100").format(v0=confidence_label(choice.confidence), v1=choice.score)
                       if choice.reasons else confidence_label(choice.confidence), bannerDetails=self.episode_note(choice),
                       overview=choice.result.get("overview") or tr("No overview available."), poster=self.poster_urls.get(key, ""),
                       posterText=tr("Loading poster…") if key else tr("No poster"))
        self.show_orders_for(row)
        if key and key not in self.poster_urls:
            self.request_thumbnail(*key)

    def same_show_rows(self, row):
        """The other TV files in the window from the same show as file `row`: the same name searched for, or the same
        folder, and not yet given this file's show."""
        if not 0 <= row < len(self.rows):
            return []
        item, choice = self.rows[row][0], self.choices[row]
        if choice is None or choice.inferred or item.kind != "tv":
            return []
        wanted = normalized_name(item.query)
        same = []
        for other, (peer, _) in enumerate(self.rows):
            if other == row or peer.kind != "tv":
                continue
            mine = self.choices[other]
            if mine is not None and (mine.source, mine.result.get("id")) == (choice.source, choice.result.get("id")):
                continue
            if (wanted and normalized_name(peer.query) == wanted) or peer.path.parent == item.path.parent:
                same.append(other)
        return same

    def update_same_show(self):
        count = len(self.same_show_rows(self.current_row))
        self.set_state(sameShowCount=count, sameShowText=plural(count, "Use for {v0} more file of this show",
                                                                 "Use for {v0} more files of this show").format(v0=count) if count else "")

    @Slot()
    def use_for_same_show(self):
        """Give the other files of the selected file's show the show chosen for it, as when the right one had to be
        searched for by hand. Each keeps its own season and episode."""
        row = self.current_row
        choice = self.choices[row] if 0 <= row < len(self.rows) else None
        for other in self.same_show_rows(row):
            peer, candidates = self.rows[other]
            known = next((candidate for candidate in candidates if (candidate.source, candidate.result.get("id"))
                          == (choice.source, choice.result.get("id")) and not candidate.inferred), None)
            if known is None:
                known = choice
                self.rows[other] = (peer, [choice, *candidates])
            self.choices[other] = known
            self.update_file_row(other)
        self.update_summary()

    def update_summary(self):
        count = sum(choice is not None for choice in self.choices)
        self.set_state(okText=plural(count, "Match {v0} file", "Match {v0} files").format(v0=count) if count else tr("Match files"), okEnabled=count > 0)
        self.update_same_show()

    def set_all(self, choices):
        self.choices = choices
        for row in range(len(self.rows)):
            self.update_file_row(row)
        self.show_candidates(self.current_row)
        self.update_summary()

    @Slot()
    def use_top_suggestions(self):
        self.set_all([candidates[0] if candidates else None for _, candidates in self.rows])

    @Slot()
    def leave_all_unchanged(self):
        self.set_all([None for _ in self.rows])

    @Slot(str)
    def search_title(self, query):
        row = self.current_row
        query = query.strip()
        if not 0 <= row < len(self.rows) or not query:
            return
        self.set_state(searching=True, bannerLevel="muted", bannerDetails="",
                       bannerHeadline=tr("Searching {v0} for “{v1}”…").format(v0=', '.join((SOURCE_NAMES[source] for source in self.keys)), v1=query))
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
        return row, score_candidates(self.rows[row][0], [candidate for _, candidate in found], query), "; ".join(errors)

    @Slot(object)
    def search_finished(self, result):
        row, candidates, error = result
        if not self.alive or not 0 <= row < len(self.rows):
            return
        self.set_state(searching=False)
        if error and not candidates:
            self.set_state(bannerLevel="red", bannerHeadline=tr("Search failed: {v0}").format(v0=error), bannerDetails="")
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
        self.poster_urls[key] = self.view.images.put(f"poster{len(self.poster_urls)}", pixmap.toImage())
        for index, result_key in enumerate(self.result_keys):
            if result_key == key:
                self.results.update(index, poster=self.poster_urls[key])
        row = self.current_row
        choice = self.choices[row] if 0 <= row < len(self.rows) else None
        if choice is not None and (choice.source, choice.result.get("poster_path")) == key:
            self.show_detail(row)

    def selected(self):
        return [(item, choice) for (item, _), choice in zip(self.rows, self.choices) if choice is not None]

    def showEvent(self, event):
        super().showEvent(event)
        self.show_orders_for(self.current_row)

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
        if not tv:
            self.order_options = []
            self.set_state(orderVisible=False, orderNote="")
            return
        key = order_key(choice.source, choice.result.get("id"))
        orders = self.show_orders.get(key)
        if orders is None:
            self.show_order_options([(tr("Looking for other orders…"), None)], 0, enabled=False)
            # Only looked up once the window is on screen; showEvent() asks again.
            if self.isVisible():
                self.request_orders(choice.source, choice.result.get("id"))
            return
        options = [(tr(ORDER_KINDS["aired"]), ("", ""))] + [(name, (order, name)) for order, name, _ in orders]
        current = self.order_for(key)
        index = next((index for index, (_, data) in enumerate(options) if data[0] == current[0]), -1)
        if index < 0:
            options.append((current[1] or tr("Chosen order"), current))
            index = len(options) - 1
        note = ""
        if key not in self.picked and key not in self.remembered and self.kind != "aired" and order_of_kind(orders, self.kind) is None:
            note = tr("{v0} has no {v1} for this show, so its usual order will be used.").format(
                v0=SOURCE_NAMES.get(choice.source, choice.source), v1=order_kind_words(self.kind))
        self.show_order_options(options, index, note=note)

    def show_order_options(self, options, index, enabled=True, note=""):
        self.order_options = options
        self.set_state(orderVisible=True, orderEnabled=enabled, orderNote=note, orderSelected=str(index), orderLabel=options[index][0],
                       orderOptions=[{"value": str(number), "label": label} for number, (label, _) in enumerate(options)])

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
        self.show_orders_for(self.current_row)

    @Slot(int)
    def order_picked(self, index):
        """Use order `index` of those listed for the selected show, for every file of that show in this window."""
        data = self.order_options[index][1] if 0 <= index < len(self.order_options) else None
        choice = self.choices[self.current_row] if 0 <= self.current_row < len(self.rows) else None
        if data is None or choice is None:
            return
        self.picked[order_key(choice.source, choice.result.get("id"))] = tuple(data)
        self.show_orders_for(self.current_row)

    @Slot(str)
    def set_kind(self, kind):
        """Number the TV files in this window in `kind` of order, from ORDER_KINDS."""
        self.kind = kind
        self.set_state(kind=kind)
        self.show_orders_for(self.current_row)

    def done(self, result):
        self.alive = False
        super().done(result)


class BatchEditDialog(QuickDialog):
    """Set the same value in several files at once. Fields left blank are not changed. `texts` holds what is typed
    in each field, set through set_value()."""

    FIELDS = ("series", "season", "genre", "network", "album", "artist", "comment")
    focusRequested = Signal(str)

    def __init__(self, count, labels, parent=None):
        super().__init__(tr("Edit fields"), parent, size=(560, 510), minimum=(520, 500))
        self.texts = {name: "" for name in self.FIELDS}
        fields = [{"name": name, "label": tr(labels[name])} for name in self.FIELDS]
        words = {"title": tr("Edit fields"), "placeholder": tr("Leave unchanged"), "apply": tr("Set fields"), "cancel": tr("Cancel"),
                 "summary": plural(count, "Set fields for {v0} selected file. Blank fields are left as they are.",
                                   "Set fields for {v0} selected files. Blank fields are left as they are.").format(v0=count)}
        self.show_qml("BatchEdit", words, editFields=fields)

    @Slot(str, str)
    def set_value(self, name, text):
        self.texts[name] = text

    def values(self):
        return {name: text.strip() for name, text in self.texts.items() if text.strip()}

    def accept(self):
        season = self.values().get("season")
        if season is not None and not season.isdecimal():
            QMessageBox.warning(self, tr("Edit fields"), tr("Season must be a whole number."))
            self.focusRequested.emit("season")
            return
        super().accept()


class RenumberEpisodesDialog(QuickDialog):
    """Number the selected files' embedded episode tags in list order. Each row of `rows` is (file name, season,
    current episode tag). Only the Episode and Episode ID tags change: the match and the filename stay as they are.
    `start` and `step` are set through set_start() and set_step(); `model` holds the File, Now, and New preview."""

    def __init__(self, rows, parent=None):
        super().__init__(tr("Renumber episodes"), parent, size=(620, 520), minimum=(520, 440))
        self.rows = rows
        self.start, self.step = 1, 1
        self.model = RowModel(("file", "now", "new"), self)
        self.model.set_rows([dict(file=name, now=self.episode_id(season, current) if current is not None else "—", new="")
                             for name, season, current in rows])
        self.update_preview()
        words = {"title": tr("Renumber episodes"), "startAt": tr("Start at"), "countBy": tr("Count by"), "file": tr("File"),
                 "now": tr("Now"), "new": tr("New"), "renumber": tr("Renumber"), "cancel": tr("Cancel"),
                 "summary": plural(len(rows), "Number the episode tag in {v0} selected file, in list order. The match and filename are not changed.",
                                   "Number the episode tags in {v0} selected files, in list order. The match and filenames are not changed.").format(v0=len(rows))}
        self.show_qml("RenumberEpisodes", words, renumberRows=self.model)

    @staticmethod
    def episode_id(season, episode):
        return f"S{season:02d}E{episode:02d}"

    def numbers(self):
        """The new episode number for each row, in order."""
        return [self.start + index * self.step for index in range(len(self.rows))]

    @Slot(int)
    def set_start(self, value):
        self.start = value
        self.update_preview()

    @Slot(int)
    def set_step(self, value):
        self.step = value
        self.update_preview()

    def update_preview(self):
        for row, ((_, season, _), number) in enumerate(zip(self.rows, self.numbers())):
            self.model.update(row, new=self.episode_id(season, number))
        self.set_state(start=self.start, step=self.step)


class ApplyPreviewDialog(QuickDialog):
    """What applying will do to each selected file, before anything is written. Each row of `rows` is (current name,
    steps, error, new path): `steps` holds core.apply_steps() for the file, and a file with an error is not applied.
    The list shows each file's new name and a short summary; the pane below lists the selected file's steps in full.
    `location` says where the files are saved. The banner is in `banner` as (level, headline, details), and the
    confirm button's label and whether it can be pressed in `apply_label` and `can_apply`."""

    def __init__(self, rows, location, parent=None, trash=None, rebuild=None):
        super().__init__(tr("Review changes"), parent, size=(1040, 760), minimum=(720, 540))
        # Whether replaced files go to the trash, for this apply only. `rebuild(trash)` gives the rows again with the
        # replacing steps worded for that choice. None hides the switch.
        self.trash, self.rebuild, self.location = trash, rebuild, location
        self.model = RowModel(("name", "detail", "tip", "pill", "level", "summary", "alert"), self)
        self.steps = RowModel(("text", "tip", "level", "bold"), self)
        self.details_title = ""
        self.load_rows(rows)
        words = {"title": tr("Review changes"), "summary": tr("Nothing is written until you apply."), "file": tr("File"),
                 "changes": tr("Changes"), "cancel": tr("Cancel"), "export": tr("Export"), "apply": self.apply_label,
                 "bannerLevel": self.banner[0], "bannerHeadline": self.banner[1], "bannerDetails": self.banner[2], "canApply": self.can_apply,
                 "trash": tr("Move replaced files to the trash"),
                 "trashTip": tr("For this apply only. Settings → Saving files chooses what happens by default."),
                 "showTrash": trash is not None and self.replacing > 0}
        self.set_state(trash=bool(trash), bannerLevel=self.banner[0], bannerHeadline=self.banner[1], bannerDetails=self.banner[2])
        self.show_steps(0)
        self.show_qml("ApplyPreview", words, files=self.model, steps=self.steps)

    def load_rows(self, rows):
        """Fill the file list, the banner, and the confirm button from `rows`."""
        # Files that will not be applied come first, so they are not missed.
        self.rows = sorted(rows, key=lambda row: not row[2])
        location = self.location
        blocked = sum(1 for row in self.rows if row[2])
        ready = len(self.rows) - blocked
        replacing = sum(1 for row in self.rows if not row[2] and any(kind == "replace" for kind, _, _ in row[1]))
        self.replacing = replacing
        not_applied = " · " + plural(blocked, "{v0} cannot be applied", "{v0} cannot be applied").format(v0=blocked) if blocked else ""
        if replacing and self.trash:
            self.banner = ("orange", plural(replacing, "{v0} file will move a file already at its destination to the trash",
                                            "{v0} files will move files already at their destination to the trash").format(v0=replacing)
                           + not_applied, tr("You can restore them from the trash. Undo does not bring them back.") + "\n" + location)
        elif replacing:
            self.banner = ("red", plural(replacing, "{v0} file will permanently delete a file already at its destination",
                                         "{v0} files will permanently delete files already at their destination").format(v0=replacing)
                           + not_applied, tr("The deleted files cannot be recovered, and Undo cannot bring them back.") + "\n" + location)
        elif blocked:
            self.banner = ("red", plural(blocked, "{v0} file cannot be applied", "{v0} files cannot be applied").format(v0=blocked)
                           + " · " + tr("{v0} ready").format(v0=ready), location)
        else:
            self.banner = ("ready", plural(ready, "{v0} file ready to apply", "{v0} files ready to apply").format(v0=ready), location)
        self.apply_label = plural(ready, "Apply {v0} file", "Apply {v0} files").format(v0=ready)
        self.can_apply = ready > 0
        files = []
        for name, steps, error, target in self.rows:
            new_name = target.name if target is not None else name
            replaces = any(kind == "replace" for kind, _, _ in steps)
            if error:
                level, pill = "red", tr("Not applied")
            elif replaces:
                level, pill = "red", tr("Replaces a file")
            elif steps and steps[0][0] == "none":
                level, pill = "muted", tr("No changes")
            else:
                level, pill = ("orange", tr("Check")) if any(kind == "warning" for kind, _, _ in steps) else ("rename", tr("Will apply"))
            files.append(dict(name=new_name, detail="" if error else tr("was {v0}").format(v0=name) if new_name != name else tr("Name unchanged"),
                              tip=str(target) if target is not None else name, pill=pill, level=level,
                              summary=error if error else change_summary(steps), alert=bool(error or replaces)))
        self.model.set_rows(files)

    @Slot(bool)
    def set_trash(self, checked):
        """Choose whether replaced files go to the trash, for this apply only."""
        if self.trash is None or checked == self.trash:
            return
        self.trash = checked
        if self.rebuild is not None:
            current = self._state.get("current", 0)
            self.load_rows(self.rebuild(checked))
            self.show_steps(current if current is not None and current >= 0 else 0)
        self.set_state(trash=checked, bannerLevel=self.banner[0], bannerHeadline=self.banner[1], bannerDetails=self.banner[2])

    @Slot(int)
    def show_steps(self, row):
        """List everything applying does to the file in `row`, or why it cannot be applied."""
        if not 0 <= row < len(self.rows):
            self.details_title = ""
            self.steps.set_rows([])
            self.set_state(current=-1, detailsTitle="")
            return
        name, steps, error, target = self.rows[row]
        self.details_title = target.name if target is not None else name
        if error:
            text = tr("Will not be applied: {v0}").format(v0=error)
            lines = [dict(text=text, tip=text, level="red", bold=False)]
        else:
            lines = [dict(text=("⚠ " if kind in ("warning", "replace", "server_art_replace", "strip", "strip_skipped") else "") + text, tip=text,
                          level="orange" if kind in ("warning", "server_art_replace", "strip", "strip_skipped") else "red" if kind == "replace" else "",
                          bold=kind == "replace") for kind, text, _ in steps]
        self.steps.set_rows(lines)
        self.set_state(current=row, detailsTitle=self.details_title)

    @Slot()
    def apply(self):
        if self.can_apply:
            self.accept()

    def export_text(self):
        """The preview as CSV, one line per change."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([tr("File"), tr("What will happen")])
        for name, steps, error, _ in self.rows:
            for change in ([tr("Will not be applied: {v0}").format(v0=error)] if error else [text for _, text, _ in steps]):
                writer.writerow([name, change])
        return output.getvalue()

    @Slot()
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


class ResultsDialog(QuickDialog):
    """Per-file outcomes after matching, applying, or renaming."""

    def __init__(self, title, summary, rows, parent=None):
        super().__init__(tr(title), parent, size=(860, 480))
        close_only(self)
        levels = [result_level(values[1]) for values in rows]
        worst = "red" if "red" in levels else "orange" if "orange" in levels else "ready"
        self.model = RowModel(("file", "result", "details", "level"), self)
        self.model.set_rows([dict(file=values[0], result=tr(values[1]), details=values[2] if len(values) > 2 else "", level=level)
                             for values, level in zip(rows, levels)])
        words = {"title": tr(title), "summary": tr(summary), "level": worst, "file": tr("File"), "result": tr("Result"),
                 "details": tr("Details"), "close": tr("Close")}
        self.show_qml("Results", words, resultRows=self.model)


class AutomationPreviewDialog(QuickDialog):
    """What a pass over the watched folders would do, file by file, from a dry run (automation.run_pass with
    dry_run); the report can be copied or saved as text."""

    def __init__(self, result, parent=None):
        super().__init__(tr("Automation preview"), parent, size=(980, 520))
        close_only(self)
        self.result = result
        levels = {"apply": "ready", "leave": "orange", "skip": "muted"}
        self.model = RowModel(("file", "match", "score", "result", "details", "level"), self)
        self.model.set_rows([dict(file=entry.path.name, match=entry.match, score="" if entry.score is None else str(entry.score),
                                  result=automation.outcome_words(entry.outcome), details=entry.why, level=levels[entry.outcome])
                             for entry in result.preview])
        counts = result.counts()
        words = {"title": tr("Automation preview"), "summary": result.summary(),
                 "level": "red" if result.problem else "orange" if counts["leave"] else "ready" if counts["apply"] else "muted",
                 "file": tr("File"), "match": tr("Match"), "score": tr("Score"), "result": tr("Outcome"), "details": tr("Why"),
                 "copy": tr("Copy"), "save": tr("Save…"), "close": tr("Close"),
                 "copyTip": tr("Copy the report as text."), "saveTip": tr("Save the report as a text file.")}
        self.show_qml("AutomationPreview", words, resultRows=self.model)

    @Slot()
    def copy_report(self):
        QGuiApplication.clipboard().setText(self.result.report_text())

    @Slot()
    def save_report(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the report"), "MediaFlo automation preview.txt", tr("Text files (*.txt)"))
        if not path:
            return
        try:
            Path(path).write_text(self.result.report_text(), encoding="utf-8")
        except OSError as error:
            QMessageBox.warning(self, tr("Save"), tr("The report could not be saved: {v0}").format(v0=error))


class UndoDialog(QuickDialog):
    """Recent changes, newest first under the day they were made. The details list each file the selected change
    touched and what undoing it does. Choosing one sets `selected_id`. `blocked` maps a change to the newer change
    that has to be undone before it. `changes` holds one row per day heading (kind "day") and per change (kind
    "change"); only changes can be selected."""

    def __init__(self, batches, parent=None, blocked=None):
        super().__init__(tr("Undo changes"), parent, size=(1180, 700), minimum=(820, 480))
        self.history = list(batches)
        self.batches = {batch["id"]: batch for batch in batches}
        self.blocked = blocked or {}
        self.selected_id = None
        self.current = -1
        self.query = ""
        self.banner = ("muted", "", "")
        self.can_undo = False
        self.changes = RowModel(("kind", "time", "description", "files", "id", "tip"), self)
        self.changes.set_rows(self.change_rows())
        self.details = RowModel(("text", "tip", "header", "level"), self)
        words = {"title": tr("Undo changes"), "summary": tr("Choose a change to see each file it touched and what undoing it puts back."),
                 "time": tr("Time"), "change": tr("Change"), "files": tr("Files"), "details": tr("What undoing it does"),
                 "search": tr("Search changes and file names"), "noMatches": tr("No changes match your search."),
                 "clearSearch": tr("Clear search"), "undo": tr("Undo"), "cancel": tr("Cancel")}
        self.select(self.first_change())
        self.show_qml("UndoChanges", words, changes=self.changes, details=self.details)

    def change_rows(self):
        """A heading per day and a row per change, newest first, keeping only the changes that match the search: every
        word of it must appear in the change's description, time, day, or the old or new name of a file it touched."""
        words = self.query.casefold().split()
        rows = []
        for day, group in itertools.groupby(reversed(self.history), key=lambda batch: batch["time"][:10]):
            label = day_label(day)
            matches = []
            for batch in group:
                names = [Path(entry[key]).name for entry in batch["entries"] for key in ("original", "current") if entry.get(key)]
                text = " ".join([batch["description"], batch["time"][11:16], day, label, *names]).casefold()
                if all(word in text for word in words):
                    count = len(batch["entries"])
                    matches.append(dict(kind="change", time=batch["time"][11:16], description=batch["description"],
                                        files=plural(count, "{v0} file", "{v0} files").format(v0=count), id=batch["id"],
                                        tip=", ".join(Path(entry["original"]).name for entry in batch["entries"])))
            if matches:
                rows.append(dict(kind="day", time=label, description="", files="", id="", tip=""))
                rows.extend(matches)
        return rows

    def first_change(self):
        return next((row for row, values in enumerate(self.changes.rows) if values["kind"] == "change"), -1)

    @Slot(str)
    def search(self, text):
        """Show only the changes that match `text`, keeping the chosen change selected while it still matches."""
        if text == self.query:
            return
        chosen = self.current_id()
        self.query = text
        self.changes.set_rows(self.change_rows())
        row = next((row for row, values in enumerate(self.changes.rows) if chosen and values["id"] == chosen), None)
        self.select(self.first_change() if row is None else row)

    def current_id(self):
        return self.changes.rows[self.current]["id"] if 0 <= self.current < len(self.changes.rows) else None

    @Slot(int)
    def select(self, row):
        """Select the change in `row`; day headings cannot be selected."""
        if 0 <= row < len(self.changes.rows) and self.changes.rows[row]["kind"] != "change":
            return
        self.current = row if 0 <= row < len(self.changes.rows) else -1
        self.show_details()

    @Slot(int)
    def step(self, direction):
        """Move the selection to the next change up (-1) or down (1), skipping the day headings."""
        rows = self.changes.rows
        row = self.current + direction
        while 0 <= row < len(rows) and rows[row]["kind"] != "change":
            row += direction
        if 0 <= row < len(rows):
            self.select(row)

    def show_details(self):
        """List each file the chosen change touched, with what undoing it does, and say if it has to wait."""
        batch = self.batches.get(self.current_id())
        if batch is None:
            self.details.set_rows([])
            if self.query.strip() and not self.changes.rows:
                self.banner = ("muted", tr("No changes match your search."), tr("Try other words, or clear the search."))
            else:
                self.banner = ("muted", tr("Choose a change"), tr("The files it touched and what undoing it puts back are listed here."))
            self.can_undo = False
        else:
            blocker = self.blocked.get(batch["id"])
            problems = 0
            lines = []
            for entry in batch["entries"]:
                original, current = Path(entry["original"]), Path(entry.get("current") or entry["original"])
                label = current.name if current == original else tr("{v0} (was {v1})").format(v0=current.name, v1=original.name)
                lines.append(dict(text=label, tip=str(current), header=True, level=""))
                for text, problem in undo_steps(entry):
                    lines.append(dict(text=("⚠ " if problem else "") + text, tip=text, header=False, level="orange" if problem else ""))
                    problems += problem
            self.details.set_rows(lines)
            count = len(batch["entries"])
            when = batch["time"].replace("T", " ")
            if blocker is not None:
                self.banner = ("orange", tr("Undo a newer change first"),
                               tr("“{v0}” from {v1} changed some of the same files.").format(v0=blocker["description"], v1=blocker["time"].replace("T", " ")))
            elif problems:
                self.banner = ("orange", plural(problems, "{v0} step cannot be done as things are now", "{v0} steps cannot be done as things are now").format(v0=problems),
                               tr("The rest is still undone; MediaFlo lists what it could not do afterwards."))
            else:
                self.banner = ("ready", plural(count, "{v1} · {v0} file", "{v1} · {v0} files").format(v0=count, v1=batch["description"]), when)
            self.can_undo = blocker is None
        self.set_state(current=self.current, bannerLevel=self.banner[0], bannerHeadline=self.banner[1], bannerDetails=self.banner[2],
                       canUndo=self.can_undo)

    @Slot()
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


class TrackComparisonDialog(QuickDialog):
    """Audio and subtitle tracks for each file. Files that differ from the most common set are listed first. The rows
    are in `model`; `flagAudio`, `flagSubtitles`, and `flagDifferences` mark the cells that differ."""

    def __init__(self, results, parent=None):
        super().__init__(tr("Compare tracks"), parent, size=(900, 500), minimum=(620, 360))
        close_only(self)
        self.results = results
        self.merge_files = False
        self.details = False
        self.model = RowModel(("file", "path", "audio", "subtitles", "differences", "flagAudio", "flagSubtitles", "flagDifferences"), self)
        self.rebuild()
        words = {"title": tr("Compare tracks"), "file": tr("File"), "audio": tr("Audio"), "subtitles": tr("Subtitles"),
                 "differences": tr("Differences"), "close": tr("Close"),
                 "merge": tr("Treat subtitle files like embedded tracks"),
                 "mergeTip": tr("Count a linked subtitle file the same as an embedded subtitle track in that language."),
                 "details": tr("Compare codecs and channels"),
                 "detailsTip": tr("Compare audio by codec and channel count as well as language, for example en AAC 2ch.")}
        self.show_qml("TrackComparison", words, trackRows=self.model)

    @Slot(bool)
    def set_merge_files(self, checked):
        self.merge_files = checked
        self.rebuild()

    @Slot(bool)
    def set_details(self, checked):
        self.details = checked
        self.rebuild()

    def rebuild(self):
        merge, details = self.merge_files, self.details
        labels = {str(path): track_labels(info, merge, details) for path, info, _ in self.results if info is not None}
        common, differences = compare_tracks(labels)
        differing = {name for name in differences if any(any(pair) for pair in differences[name].values())}
        self.set_state(merge=merge, details=details, level="orange" if differing else "ready",
                       headline=tr("{v0} of {v1} readable files differ from the most common tracks.").format(v0=len(differing), v1=len(labels)),
                       common=tr("Most common audio: {v0}. Most common subtitles: {v1}.").format(v0=", ".join(sorted(common["audio"])) or tr("None"),
                                                                                                v1=", ".join(sorted(common["subtitle"])) or tr("None")))
        rows = []
        for path, info, error in sorted(self.results, key=lambda result: (result[1] is None, str(result[0]) not in differing)):
            name = str(path)
            if info is None:
                rows.append(dict(file=path.name, path=name, audio="—", subtitles="—", differences=tr("Could not read: {v0}").format(v0=error),
                                 flagAudio=False, flagSubtitles=False, flagDifferences=False))
                continue
            parts = []
            for kind, label in (("audio", tr("audio")), ("subtitle", tr("subtitles"))):
                missing, extra = differences[name][kind]
                if missing:
                    parts.append(tr("Missing {v0}: {v1}").format(v0=label, v1=", ".join(missing)))
                if extra:
                    parts.append(tr("Extra {v0}: {v1}").format(v0=label, v1=", ".join(extra)))
            audio, subtitle = any(differences[name]["audio"]), any(differences[name]["subtitle"])
            rows.append(dict(file=path.name, path=name, audio=", ".join(labels[name]["audio"]) or tr("None"),
                             subtitles=", ".join(labels[name]["subtitle"]) or tr("None"), differences="; ".join(parts) or tr("Matches"),
                             flagAudio=audio, flagSubtitles=subtitle, flagDifferences=audio or subtitle))
        self.model.set_rows(rows)



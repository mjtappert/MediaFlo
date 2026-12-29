"""The window that previews subtitle cleanup: which fixes to run, and every change they make, each of which can be left
out. Nothing is written here; MainWindow writes the files once Apply is chosen. Both windows are drawn in QML
(SubtitleCleanup.qml and Correction.qml); the logic stays here."""

import difflib
import json
import re
from pathlib import Path

from PySide6.QtCore import QModelIndex, QPoint, QRect, QSize, Qt, QUrl, Slot
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog

from .i18n import plural, tr
from .menus import Menu
from .quick import QuickDialog, RowModel
from .window_sizes import WindowSizes, screen_standard_size
from .subtitle_check import decode
from .subtitle_cleanup import FIXES, FRAME_RATES, clean, find_pattern, fix_name, parse
from .workers import Worker

# Lines of a subtitle as the preview shows them, on one line.
LINE_BREAK = " / "
# Words, runs of spaces, line breaks, and single other characters: what the before and after texts are compared by.
TOKENS = re.compile(r"\n|[^\S\n]+|\w+|[^\w\s]", re.UNICODE)


class CorrectionDialog(QuickDialog):
    """The text a subtitle should have, typed by hand, with what it said before for reference."""

    def __init__(self, cue, original, current, parent=None, pictures=None):
        pictures = list(pictures or [])
        super().__init__(tr("Correct subtitle #{v0}").format(v0=cue), parent,
                         size=(720, 560) if pictures else (620, 400), minimum=(440, 320))
        self.text = current
        words = {"title": tr("Correct subtitle #{v0}").format(v0=cue), "before": tr("As it was"),
                 "picture": tr("Picture it was read from"), **picture_words(),
                 "original": original or tr("(empty)"), "current": current,
                 "after": tr("What it should say, one line of the subtitle on each line"),
                 "accessible": tr("What the subtitle should say"), "save": tr("Save"), "cancel": tr("Cancel"),
                 "saveTip": tr("Save (Ctrl+Enter)")}
        self.set_state(pictures=pictures, pictureMode="source")
        self.show_qml("Correction", words)

    @Slot(str)
    def set_picture_mode(self, mode):
        self.set_state(pictureMode="read" if mode == "read" else "source")

    @Slot(str)
    def set_text(self, text):
        self.text = text

    def ask(self):
        """The text typed, without empty lines at its ends, or None when the window is closed without saving."""
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        return "\n".join(line.rstrip() for line in self.text.strip("\n").split("\n"))


def picture_words():
    return {"onScreen": tr("On screen"), "asRead": tr("As read"),
            "onScreenTip": tr("The picture as the video shows it."),
            "asReadTip": tr("The picture as it was prepared for reading: the letters dark on white."),
            "pictureOf": tr("Picture {v0} of {v1}"), "previousPicture": tr("Previous picture"),
            "nextPicture": tr("Next picture")}


def load_pictures(index):
    """The pictures subtitles were read from, from a plugin's pictures.json: [(number, start in ms, [{"source", "read"}
    as file URLs])]. Only pictures inside the index's own folder are used. [] when it can't be read."""
    try:
        index = Path(index)
        folder = index.parent.resolve()
        listed = json.loads(index.read_text(encoding="utf-8"))
        found = []
        for cue in listed.get("cues", []) if isinstance(listed, dict) else []:
            pictures = []
            for picture in cue.get("pictures") or []:
                files = {}
                for kind in ("source", "read"):
                    name = picture.get(kind) if isinstance(picture, dict) else None
                    path = (folder / str(name)).resolve() if name else None
                    if path and path.is_relative_to(folder) and path.is_file():
                        files[kind] = QUrl.fromLocalFile(str(path)).toString()
                if files:
                    pictures.append({"source": files.get("source", files.get("read")),
                                     "read": files.get("read", files.get("source"))})
            if pictures:
                found.append((int(cue.get("number", 0)), round(float(cue.get("start", -1)) * 1000), pictures))
        return found
    except (OSError, ValueError, TypeError, AttributeError):
        return []


def srt_ms(stamp):
    hours, minutes, rest = stamp.replace(".", ",").split(":")
    seconds, _, milliseconds = rest.partition(",")
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int((milliseconds or "0").ljust(3, "0")[:3])


def match_pictures(data, listed):
    """{cue number: pictures} for the subtitles in SRT `data`: each cue gets the pictures listed for the cue that
    started at the same moment, or, failing that, for the cue with its number."""
    by_start = {start: pictures for _number, start, pictures in listed}
    by_number = {number: pictures for number, _start, pictures in listed}
    matched = {}
    try:
        cues = parse(decode(data)[0])
    except (ValueError, UnicodeError):
        return {}
    for cue in cues:
        try:
            start = srt_ms(cue.start)
        except ValueError:
            start = None
        pictures = by_start.get(start) or next((by_start[near] for near in (start - 1, start + 1)
                                                 if start is not None and near in by_start), None) \
            or by_number.get(cue.number)
        if pictures:
            matched[cue.number] = pictures
    return matched


def corrected_words(before, after):
    """The words in `before` that a spelling, look-alike letters, or accents change replaced, in the order they appear."""
    words = r"[^\W\d_]+(?:['’][^\W\d_]+)?"
    kept = set(re.findall(words, after))
    return [word for word in dict.fromkeys(re.findall(words, before)) if word not in kept]


def one_line(text):
    return LINE_BREAK.join(part for part in text.split("\n")) or tr("(empty)")


def compared(before, after):
    """`before` and `after` as [[text, changed], ...] parts, so the preview can mark what a change took out and put in."""
    old, new = TOKENS.findall(before), TOKENS.findall(after)
    left, right = [], []

    def add(parts, text, changed):
        if not text:
            return
        if parts and parts[-1][1] == changed:
            parts[-1][0] += text
        else:
            parts.append([text, changed])

    for operation, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        add(left, "".join(old[a:b]), operation != "equal")
        add(right, "".join(new[c:d]), operation != "equal")
    return left or [[tr("(empty)"), False]], right or [[tr("(empty)"), False]]


class ChangeModel(RowModel):
    """The rows the change list shows; rows come and go as files are folded, without losing the scroll position."""

    def insert(self, row, rows):
        if rows:
            self.beginInsertRows(QModelIndex(), row, row + len(rows) - 1)
            self.rows[row:row] = [dict(item) for item in rows]
            self.endInsertRows()

    def remove(self, row, count):
        if count:
            self.beginRemoveRows(QModelIndex(), row, row + count - 1)
            del self.rows[row:row + count]
            self.endRemoveRows()


class SubtitleCleanupDialog(WindowSizes, QuickDialog):
    """Preview cleaning `files`, [(path, language)], with `fixes`, keys of subtitle_cleanup.FIXES. `options` holds the
    words spelling leaves alone and the user's replacements, from Settings; `ignore` is called with a word chosen to be
    left alone from now on.

    `entries` holds every row of the change list: a "file" row followed by a row for each of its subtitles in order, or
    an "error" row for a file that could not be read. A subtitle something changes has one "change" row, its text as
    read and as it ends up, with a chip in `chips` for each change, which can be left out on its own; the others have
    a "line" row. Changes to the whole file, such as its encoding, have a change row each. `check` is 0 when none of a
    row's changes are ticked, 1 some, 2 all. Line rows are listed only with Show every
    line, or when they match the search; the search looks through every subtitle, changed or not."""

    KEYS = ("entry", "kind", "name", "label", "where", "fix", "before", "after", "beforeParts", "afterParts", "check",
            "checked", "editable", "edit", "words", "collapsed", "tip", "found", "chips")

    def __init__(self, files, fixes, parent=None, options=None, ignore=None, pictures=None):
        super().__init__(tr("Clean up subtitles"), parent)
        # A maximize button too, where the desktop shows one.
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.fit_to_screen(parent)
        self.options = {"ignored_words": set(), "replacements": [], **(options or {})}
        self.ignore = ignore
        self.files = list(files)
        # The pictures a plugin read subtitles from, {path: listed by load_pictures()}, and, once read, each cue's.
        self.picture_lists = {Path(path).resolve(): load_pictures(index) for path, index in (pictures or {}).items()}
        self.picture_lists = {path: listed for path, listed in self.picture_lists.items() if listed}
        self.cue_pictures = {}
        self.results = {}
        self.ticked = {key for key in FIXES if key in fixes}
        # How much Shift timing moves the times, in seconds, and the frame rates it converts between (None keeps them).
        self.shift = 0.0
        self.rate_from = self.rate_to = None
        # Text typed for subtitles, {path: {cue: text}}, and the changes left out, {(path, cue, fix)}; both are kept
        # when the fixes are changed and the changes worked out again.
        self.edits = {}
        self.unticked = set()
        # The subtitle corrected last, (path, cue), whose Your edit change is shown once the changes are worked out.
        self.corrected = None
        self.entries = []
        self.collapsed = set()
        # What the list is searched for, as a pattern, or None; and the entry kept in the list whatever the search.
        self.search = ""
        self.pattern = None
        self.match_case = self.whole_word = self.show_all = False
        # Kinds of change left out of the list, such as line breaks, while the rest are checked. They are still made.
        self.hidden_fixes = set()
        self.pinned = -1
        # Replacements typed in the window, [(find, replace, match_case, whole_word)], run after the fixes.
        self.find_replace = []
        self.visible = []
        self.current_entry = -1
        self.alive = True
        self.generation = 0
        self.model = ChangeModel(self.KEYS, self)
        fix_list = [{"key": key, "name": tr(name), "description": tr(description)} for key, (name, description, _, _) in FIXES.items()]
        rates = [{"value": "", "label": tr("Keep")}] + [{"value": f"{rate:g}", "label": f"{rate:g} fps"} for rate in FRAME_RATES]
        words = {
            "title": tr("Clean up subtitles"),
            "summary": plural(len(self.files), "{v0} subtitle file. Nothing is changed until you apply, and Undo puts it back.",
                              "{v0} subtitle files. Nothing is changed until you apply, and Undo puts them back.").format(v0=len(self.files)),
            "fixes": tr("Fixes"), "timing": tr("Timing"), "timingHint": tr("Used by Shift timing."),
            "shiftBy": tr("Shift by"), "shiftName": tr("Shift every subtitle by this many seconds"), "seconds": tr(" s").strip(),
            "shiftHint": tr("Positive is later, negative earlier."), "from": tr("From"), "to": tr("To"),
            "fromName": tr("Frame rate the subtitles were made for"), "toName": tr("Frame rate of the video"),
            "ratesHint": tr("For subtitles made for a release with another frame rate."),
            "change": tr("Change"), "before": tr("Before"), "after": tr("After"),
            "hint": tr("Click a change's tag to leave just that change out, or untick the subtitle to leave all of them out. Double-click a subtitle to correct it yourself. Right-click a spelling or look-alike letters change to always leave a word alone."),
            "leaveOut": tr("Leave this change out"), "keepChange": tr("Make this change"),
            "correct": tr("Correct"), "correctTip": tr("Double-click to correct this subtitle yourself."),
            "correctMenu": tr("Correct this subtitle…"), "leaveAlone": tr("Always leave “{v0}” alone"),
            "cancel": tr("Cancel"), "windowSize": tr("Window size"),
            "fold": tr("Hide this file's changes"), "unfold": tr("Show this file's changes"),
            "checking": tr("Checking the subtitles…"), "nothing": tr("Nothing to change with these fixes."),
            "find": tr("Find in every subtitle"), "replaceWith": tr("Replace with"), "replaceAll": tr("Replace all"),
            "replaceTip": tr("Replace what you searched for in every subtitle. Each subtitle it changes is listed as a change you can untick."),
            "matchCase": tr("Match case"), "wholeWords": tr("Whole words"), "showAll": tr("Show every line"),
            "showAllTip": tr("List every subtitle, not only the ones something changes, so any line can be corrected by double-clicking it."),
            "allChanges": tr("All changes"), "noChanges": tr("No changes"), "someKinds": tr("{v0} of {v1} kinds"), "kindsName": tr("Changes listed: {v0}"),
            "kindsTip": tr("Choose which kinds of change are listed. Hidden changes are still made; untick a fix to leave it out."),
            "showEveryKind": tr("Show every kind"), "hideEveryKind": tr("Hide every kind"),
            "replacing": tr("Replacing:"), "removeReplacement": tr("Stop this replacement"),
            "noMatches": tr("No subtitle has that text."), "clearSearch": tr("Clear the search"),
            "picturesTitle": tr("Picture"), **picture_words(),
            "pictureHint": tr("Select a subtitle to see the picture it was read from."),
            "noPicture": tr("No picture was kept for this subtitle."),
            "hidePictures": tr("Hide pictures"), "showPictures": tr("Show pictures"),
        }
        self.set_state(chosen=sorted(self.ticked), shift=0.0, rateFrom="", rateTo="", status="", busy=True,
                       applyText=tr("Apply"), canApply=False, current=-1, fullScreen=False, maximized=False, windowSize="large",
                       windowSizes=self.window_size_choices(), search="", matches="",
                       matchCase=False, wholeWords=False, showAll=False, replacements=[], kinds=[],
                       hasPictures=bool(self.picture_lists), pictures=[], pictureCue="", pictureState="hint",
                       pictureMode="source", showPictures=True)
        self.show_qml("SubtitleCleanup", words, changeRows=self.model, fixList=fix_list, rates=rates)
        QShortcut(QKeySequence(Qt.Key.Key_F11), self, activated=self.toggle_full_screen)
        self.analyse()

    def fit_to_screen(self, parent):
        """Open Large, most of the screen the window opens on. Standard is a moderate size, not overwhelming on a very
        large screen."""
        screen = (parent.screen() if parent is not None else None) or QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else QRect(0, 0, 1600, 1000)
        self.standard_size, minimum = screen_standard_size(screen, 1400, 880, 0.75, 0.75, (900, 540))
        self.setMinimumSize(minimum)
        for size in (self.standard_size, None):
            # Placed on its screen first, so Large is a share of that screen.
            size = size or self._preset_size("large")
            rect = QRect(0, 0, size.width(), size.height())
            rect.moveCenter(available.center())
            self.setGeometry(rect)

    @Slot()
    def toggle_full_screen(self, *_args):
        """Fill the screen with the window, or put it back."""
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and hasattr(self, "model"):
            self._queue_window_state()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "model"):
            self._queue_window_state()

    @Slot()
    def close_dialog(self):
        # Esc leaves full screen first, rather than closing the window.
        if self.isFullScreen():
            self.showNormal()
        else:
            self.reject()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.showNormal()
            return
        super().keyPressEvent(event)

    def chosen_fixes(self):
        return set(self.ticked)

    def chosen_options(self):
        rates = (self.rate_from, self.rate_to)
        return {**self.options, "shift_ms": round(self.shift * 1000), "frame_rates": rates if all(rates) else None,
                "find_replace": list(self.find_replace)}

    @Slot(str, bool)
    def set_fix(self, key, ticked):
        if (key in self.ticked) == ticked:
            return
        (self.ticked.add if ticked else self.ticked.discard)(key)
        self.set_state(chosen=sorted(self.ticked))
        self.analyse()

    @Slot(float)
    def set_shift(self, seconds):
        seconds = round(max(-3600.0, min(3600.0, seconds)), 3)
        if seconds != self.shift:
            self.shift = seconds
            self.set_state(shift=seconds)
            self.timing_changed()

    @Slot(str, str)
    def set_rate(self, which, value):
        rate = float(value) if value else None
        if getattr(self, which) != rate:
            setattr(self, which, rate)
            self.set_state(**{"rateFrom" if which == "rate_from" else "rateTo": value})
            self.timing_changed()

    @Slot(str)
    def set_search(self, text):
        """List only the subtitles with `text`, changed or not; an empty search lists the changes again."""
        if text != self.search:
            self.search = text
            self.set_state(search=text)
            self.searched()

    @Slot(bool)
    def set_match_case(self, on):
        self.match_case = on
        self.set_state(matchCase=on)
        self.searched()

    @Slot(bool)
    def set_whole_word(self, on):
        self.whole_word = on
        self.set_state(wholeWords=on)
        self.searched()

    @Slot(bool)
    def set_show_all(self, on):
        self.show_all = on
        self.set_state(showAll=on)
        self.show_entries()

    @Slot(str, bool)
    def set_kind_shown(self, fix, on):
        """List or leave out the changes of one kind, or of every kind when `fix` is empty."""
        fixes = {kind["fix"] for kind in self._state.get("kinds", [])} if not fix else {fix}
        self.hidden_fixes = self.hidden_fixes - fixes if on else self.hidden_fixes | fixes
        self.show_kinds()
        self.show_entries()

    def show_kinds(self):
        """The kinds of change found, each with how many subtitles it changes, in the order of the fixes."""
        counts = {}
        for entry in self.entries:
            if entry["kind"] == "change":
                for fix in {chip["fix"] for chip in entry["chips"]}:
                    counts[fix] = counts.get(fix, 0) + 1
        order = list(FIXES)
        kinds = sorted(counts, key=lambda fix: (order.index(fix) if fix in order else len(order), fix))
        self.set_state(kinds=[dict(fix=fix, name=tr(fix_name(fix)), count=counts[fix], shown=fix not in self.hidden_fixes)
                              for fix in kinds])

    def searched(self):
        self.pattern = find_pattern(self.search, self.match_case, self.whole_word) if self.search else None
        self.show_entries()

    @Slot(str, str)
    def replace_all(self, find, replacement):
        """Replace `find` in every subtitle, as the search finds it; the changes are worked out again."""
        if not find:
            return
        self.find_replace.append((find, replacement, self.match_case, self.whole_word))
        self.replacements_changed()

    @Slot(int)
    def remove_replacement(self, index):
        if 0 <= index < len(self.find_replace):
            del self.find_replace[index]
            self.replacements_changed()

    def replacements_changed(self):
        self.set_state(replacements=[f"“{find}” → “{replacement}”" for find, replacement, _, _ in self.find_replace])
        self.analyse()

    def timing_changed(self, *_args):
        """Changing the timing turns Shift timing on, or shows its new result."""
        if "timing" not in self.ticked:
            self.set_fix("timing", True)
        else:
            self.analyse()

    def menu_actions(self, index):
        """[(text, function)] for a change's menu: correct its subtitle by hand, and, for a spelling change, leave each
        corrected word alone from now on."""
        entry = self.entries[index] if 0 <= index < len(self.entries) else None
        if entry is None or entry["kind"] not in ("change", "line"):
            return []
        actions = [(tr("Correct this subtitle…"), lambda: self.correct(index))] if entry["editable"] else []
        return actions + [(tr("Always leave “{v0}” alone").format(v0=word), lambda word=word: self.ignore_word(word)) for word in entry.get("words", [])]

    @Slot(int, float, float)
    def show_menu(self, index, x, y):
        actions = self.menu_actions(index)
        if not actions:
            return
        # One menu, refilled each time: what is chosen runs after the menu closes, so it must outlive closing.
        if getattr(self, "change_menu", None) is None:
            self.change_menu = Menu(self)
        self.change_menu.clear()
        for text, function in actions:
            self.change_menu.addAction(text, function)
        self.change_menu.popup(QPoint(round(x), round(y)))

    @Slot(str)
    def ignore_word(self, word):
        self.options["ignored_words"] = {*self.options["ignored_words"], word.lower()}
        if self.ignore is not None:
            self.ignore(word)
        self.analyse()

    def analyse(self, *_args, path=None):
        """Work out the changes the ticked fixes make, in the background; a newer request replaces an older one. Each
        file is cleaned twice: with every change, to list them, and without those left out, for the text it ends up
        with. With `path`, only that file is worked out again, and the list stays as it is meanwhile."""
        if path is not None and (self.state.get("busy") or path not in self.results):
            path = None
        self.generation += 1
        generation, fixes, options = self.generation, self.chosen_fixes(), self.chosen_options()
        files = [(name, language) for name, language in self.files if path is None or name == path]
        edits = {name: dict(cues) for name, cues in self.edits.items()}
        skips = {}
        for name, cue, fix in self.unticked:
            skips.setdefault(name, set()).add((cue, fix))
        previous = dict(self.results) if path is not None else {}
        if path is None:
            self.entries = []
            self.show_entries()
            self.set_state(status=tr("Checking the subtitles…"), busy=True, canApply=False, current=-1)

        def work():
            results = {}
            for name, language in files:
                try:
                    data = Path(name).read_bytes()
                    every = clean(data, fixes, language, options=options, edits=edits.get(name))
                    skip = frozenset(skips.get(name, ()))
                    applied = clean(data, fixes, language, skip, options, edits.get(name)) if skip else every
                    results[name] = (data, language, every, applied, "")
                except Exception as error:
                    results[name] = (None, language, None, None, str(error))
            return results

        worker = Worker(work)
        worker.signals.finished.connect(lambda results, generation=generation, fixes=fixes, options=options, whole=path is None:
                                        self.analysed(generation, fixes, options, {**previous, **results}, whole))
        worker.start()

    def analysed(self, generation, fixes, options, results, whole=True):
        if not self.alive or generation != self.generation:
            return
        self.results, self.analysed_fixes, self.analysed_options = results, fixes, options
        self.cue_pictures = {}
        for path, _language in self.files:
            listed = self.picture_lists.get(Path(path).resolve())
            if listed and results.get(path, (None,))[0] is not None:
                self.cue_pictures[path] = match_pictures(results[path][0], listed)
        entries, shown = [], -1
        for path, language in self.files:
            data, _, every, applied, error = results.get(path, (None, language, None, None, ""))
            if error or every is None:
                entries.append(dict(kind="error", path=None, name=Path(path).name, label=Path(path).name, tip=str(path),
                                    before=tr("Could not be read: {v0}").format(v0=error), after=""))
                continue
            file_row = len(entries)
            label = (plural(len(every.changes), "{v0} change", "{v0} changes").format(v0=len(every.changes))
                     if every.changes else tr("No changes"))
            entries.append(dict(kind="file", path=path, name=Path(path).name, tip=str(path), label=label))
            by_cue = {}
            for change in every.changes:
                by_cue.setdefault(change.cue, []).append(change)
            for change in by_cue.pop(0, []):
                entries.append(self.change_entry(path, file_row, 0, [change], change.before, change.after))
            final = {cue.number: "\n".join(cue.lines) for cue in applied.cues}
            for number in sorted({*by_cue, *every.originals}):
                original = every.originals.get(number, "")
                if number not in by_cue:
                    entries.append(dict(kind="line", path=path, file=file_row, cue=number, where=tr("#{v0}").format(v0=number),
                                        before=one_line(original), after=one_line(original), beforeText=original,
                                        afterText=original, checked=False, editable=True, edit=False, words=[], chips=[]))
                    continue
                if self.corrected == (path, number):
                    shown = len(entries)
                entries.append(self.change_entry(path, file_row, number, by_cue[number], original, final.get(number)))
        self.entries = entries
        for index, entry in enumerate(entries):
            if entry["kind"] == "file":
                entry["check"] = self.file_check(index)
        if shown >= 0:
            # The correction just saved is shown at once, even in a file that was folded.
            self.collapsed.discard(entries[shown]["path"])
            self.corrected = None
        if whole or shown >= 0:
            self.pinned = shown
        self.show_kinds()
        self.show_entries()
        if whole or shown >= 0:
            self.current_entry = shown
            self.set_state(busy=False, current=self.visible.index(shown) if shown in self.visible else -1)
        self.update_buttons()

    def change_entry(self, path, file_row, cue, changes, before, after):
        """The row for what `changes` do to one subtitle, `before` as read and `after` as it ends up (None once
        removed); or, for the whole file, for one change."""
        where = tr("File") if cue == 0 else tr("#{v0}").format(v0=cue)
        chips = [dict(fix=change.fix, name=tr(fix_name(change.fix)), edit=change.fix == "edit",
                      checked=(path, cue, change.fix) not in self.unticked) for change in changes]
        shown_after = tr("(removed)") if after is None else after
        # A subtitle only its times change for shows its times.
        times = [change for change in changes if change.fix in ("overlaps", "durations", "gaps")]
        if cue and times and after == before:
            before, shown_after = times[0].before, times[-1].after
        before_parts, after_parts = compared(before, shown_after)
        spelling = next((change for change in changes if change.fix in ("spelling", "ocr_letters", "accents")), None)
        entry = dict(kind="change", path=path, file=file_row, cue=cue, fix=changes[-1].fix, where=where,
                     name=", ".join(chip["name"] for chip in chips), before=one_line(before), after=one_line(shown_after),
                     beforeText=before, afterText=after if after is not None else "", beforeParts=before_parts,
                     afterParts=after_parts, chips=chips, editable=any(self.editable(change) for change in changes),
                     words=corrected_words(spelling.before, spelling.after) if spelling else [])
        entry["label"] = f"{where} · {entry['name']}"
        return self.ticks_changed(entry)

    @staticmethod
    def ticks_changed(entry):
        ticked = [chip["checked"] for chip in entry["chips"]]
        entry.update(check=2 if all(ticked) else 1 if any(ticked) else 0, checked=any(ticked),
                     edit=any(chip["edit"] and chip["checked"] for chip in entry["chips"]))
        return entry

    def row_for(self, index):
        entry = self.entries[index]
        values = {key: entry.get(key, "") for key in self.KEYS}
        values.update(entry=index, check=entry.get("check", 0), checked=bool(entry.get("checked")),
                      editable=bool(entry.get("editable")), edit=bool(entry.get("edit")), words=list(entry.get("words", [])),
                      beforeParts=entry.get("beforeParts", []), afterParts=entry.get("afterParts", []),
                      collapsed=entry.get("path") in self.collapsed, found=self.found(entry),
                      chips=[dict(chip) for chip in entry.get("chips", [])])
        return values

    def found(self, entry):
        """A line row's text in parts [[text, found], ...], marking what the search found."""
        if entry["kind"] != "line":
            return []
        text, parts, at = entry["afterText"], [], 0
        if self.pattern is not None:
            for match in self.pattern.finditer(text):
                if match.end() > match.start():
                    parts += [[text[at:match.start()], False], [match.group(), True]]
                    at = match.end()
        parts.append([text[at:], False])
        return [part for part in parts if part[0]] or [[tr("(empty)"), False]]

    def listed(self, index):
        """Whether a subtitle's row is in the list, whether or not its file is folded."""
        entry = self.entries[index]
        if index == self.pinned:
            return True
        if entry["kind"] == "line" and not (self.show_all or self.pattern is not None):
            return False
        if (entry["kind"] == "change" and not self.show_all and self.pattern is None and self.hidden_fixes
                and not any(chip["fix"] not in self.hidden_fixes for chip in entry["chips"])):
            return False
        return self.pattern is None or bool(self.pattern.search(entry["beforeText"]) or self.pattern.search(entry["afterText"]))

    def show_entries(self):
        """Fill the change list: each file with a subtitle listed, and its listed subtitles unless it is folded."""
        visible, matches = [], set()
        for index, entry in enumerate(self.entries):
            if entry["kind"] == "error":
                if self.pattern is None:
                    visible.append(index)
            elif entry["kind"] == "file":
                children = [number for number in range(index + 1, len(self.entries))
                            if self.entries[number].get("file") == index and self.entries[number]["kind"] != "file"]
                listed = [number for number in children if self.listed(number)]
                if self.pattern is not None:
                    matches.update((self.entries[number]["path"], self.entries[number]["cue"]) for number in listed)
                if listed:
                    visible.append(index)
                    if entry["path"] not in self.collapsed:
                        visible.extend(listed)
        signature = [(self.entries[index]["kind"], self.entries[index].get("path"), self.entries[index].get("cue")) for index in visible]
        self.visible = visible
        self.rows = {index: row for row, index in enumerate(self.visible)}
        if signature and signature == getattr(self, "signature", None):
            # The same rows with new text, as after a change is left out: updated where they are, keeping the scroll.
            for row, index in enumerate(visible):
                self.model.rows[row]["entry"] = index
                self.model.update(row, **self.row_for(index))
        else:
            self.model.set_rows([self.row_for(index) for index in self.visible])
        self.signature = signature
        self.set_state(matches=plural(len(matches), "{v0} subtitle", "{v0} subtitles").format(v0=len(matches)) if self.pattern is not None else "")

    @Slot(int)
    def toggle_file(self, index):
        """Fold or unfold a file's changes."""
        entry = self.entries[index]
        if entry["kind"] != "file":
            return
        row = self.rows[index]
        children = [number for number, item in enumerate(self.entries)
                    if item["kind"] in ("change", "line") and item.get("file") == index and self.listed(number)]
        if entry["path"] in self.collapsed:
            self.collapsed.discard(entry["path"])
            self.model.insert(row + 1, [self.row_for(number) for number in children])
        else:
            self.collapsed.add(entry["path"])
            self.model.remove(row + 1, len(children))
        self.visible = self.visible[:row + 1] + ([] if entry["path"] in self.collapsed else children) + [
            number for number in self.visible[row + 1:] if number not in children]
        self.rows = {number: row for row, number in enumerate(self.visible)}
        self.model.update(row, collapsed=entry["path"] in self.collapsed)
        self.set_state(current=row)

    def file_check(self, index):
        ticked = [chip["checked"] for item in self.entries if item["kind"] == "change" and item.get("file") == index
                  for chip in item["chips"]]
        return 0 if not ticked else 2 if all(ticked) else 1 if any(ticked) else 0

    def refresh(self, index, **values):
        self.entries[index].update(values)
        if index in self.rows:
            self.model.update(self.rows[index], **values)

    def tick(self, index, fixes, checked):
        """Tick or untick the changes `fixes` (all when None) of a change row, without working the text out again."""
        entry = self.entries[index]
        for chip in entry["chips"]:
            if fixes is None or chip["fix"] in fixes:
                chip["checked"] = checked
                (self.unticked.discard if checked else self.unticked.add)((entry["path"], entry["cue"], chip["fix"]))
        self.ticks_changed(entry)
        self.refresh(index, chips=[dict(chip) for chip in entry["chips"]], check=entry["check"], checked=entry["checked"],
                     edit=entry["edit"])

    def reanalyse(self, path, file_row):
        self.refresh(file_row, check=self.file_check(file_row))
        self.update_buttons()
        # What the subtitles end up saying depends on which changes are left in.
        self.analyse(path=path)

    @Slot(int, bool)
    def set_checked(self, index, checked):
        """Tick or untick every change of a subtitle, or of a file; a change left out stays left out when the changes
        are worked out again."""
        entry = self.entries[index]
        if entry["kind"] == "file":
            for number, item in enumerate(self.entries):
                if item["kind"] == "change" and item.get("file") == index:
                    self.tick(number, None, checked)
            self.reanalyse(entry["path"], index)
        elif entry["kind"] == "change":
            self.tick(index, None, checked)
            self.reanalyse(entry["path"], entry["file"])

    @Slot(int, str, bool)
    def set_change(self, index, fix, checked):
        """Tick or untick one change of a subtitle."""
        entry = self.entries[index]
        if entry["kind"] == "change":
            self.tick(index, {fix}, checked)
            self.reanalyse(entry["path"], entry["file"])

    @staticmethod
    def editable(change):
        """Whether a change's text can be typed over: changes to a subtitle's text, not to its times or the file."""
        return change.cue != 0 and (change.fix == "edit" or FIXES.get(change.fix, (None, None, None, None))[3] is not None)

    def pictures_for(self, entry):
        return self.cue_pictures.get(entry["path"], {}).get(entry.get("cue")) if entry.get("path") else None

    @Slot(int)
    def show_pictures_of(self, index):
        """Show the pictures the subtitle in entry `index` was read from, when a plugin kept them."""
        if not self.picture_lists:
            return
        entry = self.entries[index] if 0 <= index < len(self.entries) else None
        if entry is None or entry["kind"] not in ("change", "line") or not entry.get("cue"):
            self.set_state(pictures=[], pictureCue="", pictureState="hint")
            return
        pictures = self.pictures_for(entry) or []
        self.set_state(pictures=pictures, pictureCue=f"{Path(entry['path']).name} · {entry['where']}",
                       pictureState="shown" if pictures else "none")

    @Slot(str)
    def set_picture_mode(self, mode):
        self.set_state(pictureMode="read" if mode == "read" else "source")

    @Slot(bool)
    def set_show_pictures(self, shown):
        self.set_state(showPictures=bool(shown))

    @Slot(int)
    def correct(self, index):
        """Ask for the text a change's subtitle should have, in a window of its own, and use it."""
        entry = self.entries[index] if 0 <= index < len(self.entries) else None
        if entry is None or not entry.get("editable"):
            return
        path, cue = entry["path"], entry["cue"]
        # The subtitle as it was read, and as all the fixes leave it.
        rows = [item for item in self.entries if item["kind"] in ("change", "line") and item["path"] == path and item["cue"] == cue]
        original, current = rows[0]["beforeText"], rows[-1]["afterText"]
        text = CorrectionDialog(cue, original, current, self, self.pictures_for(entry)).ask()
        if text is None or text == current:
            return
        self.edits.setdefault(path, {})[cue] = text
        self.unticked.discard((path, cue, "edit"))
        self.corrected = (path, cue)
        self.analyse()

    def update_buttons(self, *_args):
        files = changes = 0
        for index, entry in enumerate(self.entries):
            if entry["kind"] == "file":
                ticked = sum(chip["checked"] for item in self.entries if item["kind"] == "change" and item.get("file") == index
                             for chip in item["chips"])
                files += bool(ticked)
                changes += ticked
        if not self.results:
            return
        if not any(entry["kind"] in ("change", "error") for entry in self.entries):
            status = tr("Nothing to change with these fixes.")
        else:
            status = (plural(changes, "{v0} change", "{v0} changes").format(v0=changes) + " · "
                      + plural(files, "{v0} file", "{v0} files").format(v0=files))
        self.set_state(status=status, applyText=plural(files, "Apply to {v0} file", "Apply to {v0} files").format(v0=files),
                       canApply=files > 0)

    @Slot()
    def apply(self):
        if self.state.get("canApply"):
            self.accept()

    def change_entries(self):
        """The change rows, in the order listed."""
        return [entry for entry in self.entries if entry["kind"] == "change"]

    def chosen(self):
        """[(path, bytes as read, language, fixes, (cue, fix) pairs left out, options, edits)] for the files with ticked
        changes."""
        chosen = []
        for index, entry in enumerate(self.entries):
            if entry["kind"] != "file":
                continue
            rows = [item for item in self.entries if item["kind"] == "change" and item.get("file") == index]
            if not any(row["checked"] for row in rows):
                continue
            path = entry["path"]
            skip = frozenset((row["cue"], chip["fix"]) for row in rows for chip in row["chips"] if not chip["checked"])
            data, language = self.results[path][:2]
            chosen.append((path, data, language, frozenset(self.analysed_fixes), skip, self.analysed_options, dict(self.edits.get(path, {}))))
        return chosen

    def done(self, result):
        self.alive = False
        super().done(result)

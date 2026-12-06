"""The window that previews subtitle cleanup: which fixes to run, and every change they make, each of which can be left
out. Nothing is written here; MainWindow writes the files once Apply is chosen."""

import html
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel, QMenu,
                               QPlainTextEdit, QPushButton,
                               QScrollArea, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .cards import Card, dialog_shell, hint
from .i18n import plural, tr
from .subtitle_cleanup import FIXES, FRAME_RATES, clean, fix_name

# Lines of a subtitle as the preview shows them, on one line.
LINE_BREAK = " / "
# Marks a change whose subtitle can be corrected by hand.
EDITABLE = Qt.ItemDataRole.UserRole + 1


class CorrectionDialog(QDialog):
    """The text a subtitle should have, typed by hand, with what it said before for reference."""

    def __init__(self, cue, original, current, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Correct subtitle #{v0}").format(v0=cue))
        self.resize(620, 360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(8)
        layout.addWidget(hint(tr("As it was")))
        before = QLabel(original or tr("(empty)"))
        before.setTextFormat(Qt.TextFormat.PlainText)
        before.setWordWrap(True)
        before.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(before)
        layout.addWidget(hint(tr("What it should say, one line of the subtitle on each line")))
        self.text = QPlainTextEdit(current)
        self.text.setAccessibleName(tr("What the subtitle should say"))
        layout.addWidget(self.text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        # Ready to correct a word or two, rather than replace the lot by mistake.
        self.text.setFocus()
        self.text.moveCursor(QTextCursor.MoveOperation.End)

    def ask(self):
        """The text typed, without empty lines at its ends, or None when the window is closed without saving."""
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        return "\n".join(line.rstrip() for line in self.text.toPlainText().strip("\n").split("\n"))
from .workers import Worker


def corrected_words(before, after):
    """The words in `before` that a spelling change replaced, in the order they appear."""
    words = r"[^\W\d_]+(?:['’][^\W\d_]+)?"
    kept = set(re.findall(words, after))
    return [word for word in dict.fromkeys(re.findall(words, before)) if word not in kept]


def one_line(text):
    return LINE_BREAK.join(part for part in text.split("\n")) or tr("(empty)")


class SubtitleCleanupDialog(QDialog):
    """Preview cleaning `files`, [(path, language)], with `fixes`, keys of subtitle_cleanup.FIXES. `options` holds the
    words spelling leaves alone and the user's replacements, from Settings; `ignore` is called with a word chosen to be
    left alone from now on."""

    def __init__(self, files, fixes, parent=None, options=None, ignore=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Clean up subtitles"))
        # A maximize button too, where the desktop shows one.
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.fit_to_screen(parent)
        self.options = {"ignored_words": set(), "replacements": [], **(options or {})}
        self.ignore = ignore
        self.files = list(files)
        self.results = {}
        # Text typed for subtitles, {path: {cue: text}}, and the changes left out, {(path, cue, fix)}; both are kept
        # when the fixes are changed and the changes worked out again.
        self.edits = {}
        self.unticked = set()
        # The subtitle corrected last, (path, cue), whose Your edit change is shown once the changes are worked out.
        self.corrected = None
        self.alive = True
        self.generation = 0
        layout, bar = dialog_shell(self, tr("Clean up subtitles"), plural(
            len(self.files), "{v0} subtitle file. Nothing is changed until you apply, and Undo puts it back.",
            "{v0} subtitle files. Nothing is changed until you apply, and Undo puts them back.").format(v0=len(self.files)))
        body = QHBoxLayout()
        body.setSpacing(14)
        fixes_card = Card(tr("Fixes"), tr("Point at a fix to see what it does."), label_width=0)
        self.boxes = {}
        for key, (name, description, _, _) in FIXES.items():
            box = QCheckBox(tr(name))
            # Descriptions name tags such as <font>, which must show as written rather than be read as formatting.
            box.setToolTip(html.escape(tr(description)))
            box.setAccessibleDescription(tr(description))
            box.setChecked(key in fixes)
            box.toggled.connect(self.analyse)
            fixes_card.add_wide(box)
            self.boxes[key] = box
        # How much Shift timing moves the times, and the frame rates it converts between.
        timing = Card(tr("Timing"), tr("Used by Shift timing."), label_width=70)
        self.shift = QDoubleSpinBox()
        self.shift.setRange(-3600, 3600)
        self.shift.setDecimals(3)
        self.shift.setSingleStep(0.1)
        self.shift.setSuffix(tr(" s"))
        self.shift.setAccessibleName(tr("Shift every subtitle by this many seconds"))
        timing.add_row(tr("Shift by"), self.shift, tr("Positive is later, negative earlier."))
        self.rate_from, self.rate_to = QComboBox(), QComboBox()
        for box, name in ((self.rate_from, tr("Frame rate the subtitles were made for")), (self.rate_to, tr("Frame rate of the video"))):
            box.addItem(tr("Keep"), None)
            for rate in FRAME_RATES:
                box.addItem(f"{rate:g} fps", rate)
            box.setAccessibleName(name)
            box.setToolTip(name)
        # The same height as the frame-rate lists below it.
        self.shift.setMinimumHeight(self.rate_from.sizeHint().height())
        timing.add_row(tr("From"), self.rate_from)
        timing.add_row(tr("To"), self.rate_to, tr("For subtitles made for a release with another frame rate."))
        for control in (self.shift.valueChanged, self.rate_from.currentIndexChanged, self.rate_to.currentIndexChanged):
            control.connect(self.timing_changed)
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        # Room on the right for the scroll bar, so it never covers the cards' edges.
        holder_layout.setContentsMargins(0, 0, 14, 0)
        holder_layout.addWidget(fixes_card)
        holder_layout.addWidget(timing)
        holder_layout.addStretch()
        # The fixes scroll when the window is shorter than their list, so the window always fits on the screen.
        fixes_scroll = QScrollArea()
        fixes_scroll.setWidget(holder)
        fixes_scroll.setWidgetResizable(True)
        fixes_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        fixes_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        fixes_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        fixes_scroll.setFixedWidth(350)
        body.addWidget(fixes_scroll)
        right = QVBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("cardTitle")
        right.addWidget(self.status)
        self.changes = QTreeWidget()
        self.changes.setObjectName("cleanupChanges")
        self.changes.setColumnCount(3)
        self.changes.setHeaderLabels([tr("Change"), tr("Before"), tr("After")])
        self.changes.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.changes.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.changes.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.changes.setUniformRowHeights(True)
        self.changes.setStyleSheet("QTreeWidget#cleanupChanges::item { padding: 3px 0; }")
        self.changes.itemChanged.connect(self.change_edited)
        self.changes.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.changes.itemDoubleClicked.connect(self.edit_after)
        self.changes.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.changes.customContextMenuRequested.connect(self.show_change_menu)
        right.addWidget(self.changes, 1)
        right.addWidget(hint(tr("Untick a change to leave it out. Double-click a change to correct its subtitle yourself. Right-click a spelling change to always leave a word alone.")))
        body.addLayout(right, 1)
        layout.addLayout(body, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = self.buttons.addButton(tr("Apply"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setObjectName("primary")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        # The changes are easier to read with the whole screen; F11 does the same.
        self.full_screen = QPushButton(tr("Full screen"))
        self.full_screen.setCheckable(True)
        self.full_screen.setToolTip(tr("Fill the screen with this window (F11). Esc puts it back."))
        self.full_screen.clicked.connect(self.toggle_full_screen)
        QShortcut(QKeySequence(Qt.Key.Key_F11), self, activated=self.toggle_full_screen)
        bar.addWidget(self.full_screen)
        bar.addStretch()
        bar.addWidget(self.buttons)
        self.analyse()

    def fit_to_screen(self, parent):
        """Open large, most of the screen the window opens on, but not overwhelming on a very large one."""
        screen = (parent.screen() if parent is not None else None) or QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        width, height = 1400, 900
        if available is not None:
            width, height = min(1800, int(available.width() * 0.9)), min(1100, int(available.height() * 0.9))
        self.setMinimumSize(min(640, width), min(420, height))
        self.resize(width, height)
        if available is not None:
            self.move(available.center() - self.rect().center())

    def toggle_full_screen(self, *_args):
        """Fill the screen with the window, or put it back."""
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and hasattr(self, "full_screen"):
            full = self.isFullScreen()
            self.full_screen.setText(tr("Exit full screen") if full else tr("Full screen"))
            self.full_screen.setChecked(full)

    def keyPressEvent(self, event):
        # Esc leaves full screen first, rather than closing the window.
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.showNormal()
            return
        super().keyPressEvent(event)

    def chosen_fixes(self):
        return {key for key, box in self.boxes.items() if box.isChecked()}

    def chosen_options(self):
        rates = (self.rate_from.currentData(), self.rate_to.currentData())
        return {**self.options, "shift_ms": round(self.shift.value() * 1000), "frame_rates": rates if all(rates) else None}

    def timing_changed(self, *_args):
        """Changing the timing turns Shift timing on, or shows its new result."""
        if not self.boxes["timing"].isChecked():
            self.boxes["timing"].setChecked(True)
        else:
            self.analyse()

    def show_change_menu(self, position):
        """Offer to correct a change's subtitle by hand, and, for a spelling change, to leave each corrected word alone
        from now on."""
        row = self.changes.itemAt(position)
        data = row.data(0, Qt.ItemDataRole.UserRole) if row is not None else None
        if not isinstance(data, tuple):
            return
        menu = QMenu(self)
        if row.data(1, EDITABLE):
            menu.addAction(tr("Correct this subtitle…"), lambda: self.correct(row))
        if data[1] == "spelling":
            for word in corrected_words(row.data(1, Qt.ItemDataRole.UserRole), row.data(2, Qt.ItemDataRole.UserRole)):
                menu.addAction(tr("Always leave “{v0}” alone").format(v0=word), lambda word=word: self.ignore_word(word))
        if not menu.isEmpty():
            menu.exec(self.changes.viewport().mapToGlobal(position))

    def ignore_word(self, word):
        self.options["ignored_words"] = {*self.options["ignored_words"], word.lower()}
        if self.ignore is not None:
            self.ignore(word)
        self.analyse()

    def analyse(self, *_args):
        """Work out the changes the ticked fixes make, in the background; a newer request replaces an older one."""
        self.generation += 1
        generation, fixes, files, options = self.generation, self.chosen_fixes(), list(self.files), self.chosen_options()
        edits = {path: dict(cues) for path, cues in self.edits.items()}
        self.status.setText(tr("Checking the subtitles…"))
        self.apply_button.setEnabled(False)
        self.changes.clear()

        def work():
            results = {}
            for path, language in files:
                try:
                    data = Path(path).read_bytes()
                    results[path] = (data, language, clean(data, fixes, language, options=options, edits=edits.get(path)), "")
                except Exception as error:
                    results[path] = (None, language, None, str(error))
            return results

        worker = Worker(work)
        worker.signals.finished.connect(lambda results, generation=generation, fixes=fixes, options=options: self.analysed(generation, fixes, options, results))
        worker.start()

    def analysed(self, generation, fixes, options, results):
        if not self.alive or generation != self.generation:
            return
        self.results, self.analysed_fixes, self.analysed_options = results, fixes, options
        self.changes.blockSignals(True)
        self.changes.clear()
        shown = None
        for path, language in self.files:
            data, _, cleaned, error = results.get(path, (None, language, None, ""))
            if error or cleaned is None:
                node = QTreeWidgetItem([Path(path).name, tr("Could not be read: {v0}").format(v0=error), ""])
                self.changes.addTopLevelItem(node)
                continue
            if not cleaned.changes:
                continue
            node = QTreeWidgetItem([Path(path).name, plural(len(cleaned.changes), "{v0} change", "{v0} changes").format(v0=len(cleaned.changes)), ""])
            node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            node.setCheckState(0, Qt.CheckState.Checked)
            node.setData(0, Qt.ItemDataRole.UserRole, path)
            node.setToolTip(0, str(path))
            font = node.font(0)
            font.setBold(True)
            node.setFont(0, font)
            for change in cleaned.changes:
                where = tr("File") if change.cue == 0 else tr("#{v0}").format(v0=change.cue)
                child = QTreeWidgetItem([f"{where} · {tr(fix_name(change.fix))}", one_line(change.before), one_line(change.after)])
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                ticked = (path, change.cue, change.fix) not in self.unticked
                child.setCheckState(0, Qt.CheckState.Checked if ticked else Qt.CheckState.Unchecked)
                child.setData(0, Qt.ItemDataRole.UserRole, (change.cue, change.fix))
                # The text before and after the change, with its line breaks, for correcting it by hand.
                child.setData(1, Qt.ItemDataRole.UserRole, change.before)
                child.setData(2, Qt.ItemDataRole.UserRole, change.after)
                if self.editable(change):
                    child.setData(1, EDITABLE, True)
                    child.setToolTip(0, tr("Double-click to correct this subtitle yourself."))
                if change.fix == "edit":
                    # Text typed by hand stands out from what the fixes did.
                    for column in range(3):
                        font = child.font(column)
                        font.setBold(True)
                        child.setFont(column, font)
                    if self.corrected == (path, change.cue):
                        shown = child
                child.setToolTip(1, html.escape(change.before))
                child.setToolTip(2, html.escape(change.after))
                node.addChild(child)
            self.changes.addTopLevelItem(node)
            node.setExpanded(True)
        self.changes.blockSignals(False)
        if shown is not None:
            # The correction just saved, so it is seen at once.
            self.changes.setCurrentItem(shown)
            self.changes.scrollToItem(shown)
            self.corrected = None
        self.update_buttons()

    @staticmethod
    def editable(change):
        """Whether a change's text can be typed over: changes to a subtitle's text, not to its times or the file."""
        return change.cue != 0 and (change.fix == "edit" or FIXES.get(change.fix, (None, None, None, None))[3] is not None)

    def edit_after(self, row, _column=0):
        if row is not None and row.data(1, EDITABLE):
            self.correct(row)

    def correct(self, row):
        """Ask for the text a change's subtitle should have, in a window of its own, and use it."""
        node = row.parent()
        path, (cue, _) = node.data(0, Qt.ItemDataRole.UserRole), row.data(0, Qt.ItemDataRole.UserRole)
        # The subtitle as it was read, and as all the fixes leave it.
        rows = [node.child(index) for index in range(node.childCount()) if node.child(index).data(0, Qt.ItemDataRole.UserRole)[0] == cue]
        original, current = rows[0].data(1, Qt.ItemDataRole.UserRole), rows[-1].data(2, Qt.ItemDataRole.UserRole)
        text = CorrectionDialog(cue, original, current, self).ask()
        if text is None or text == current:
            return
        self.edits.setdefault(path, {})[cue] = text
        self.unticked.discard((path, cue, "edit"))
        self.corrected = (path, cue)
        self.analyse()

    def change_edited(self, row, column):
        """Keep a change ticked or unticked when the analysis is done again."""
        data = row.data(0, Qt.ItemDataRole.UserRole)
        node = row.parent()
        if isinstance(data, tuple) and node is not None and column == 0:
            path = node.data(0, Qt.ItemDataRole.UserRole)
            (self.unticked.discard if row.checkState(0) == Qt.CheckState.Checked else self.unticked.add)((path, *data))
        self.update_buttons()

    def update_buttons(self, *_args):
        files = changes = 0
        for index in range(self.changes.topLevelItemCount()):
            node = self.changes.topLevelItem(index)
            ticked = sum(1 for row in range(node.childCount()) if node.child(row).checkState(0) == Qt.CheckState.Checked)
            files += bool(ticked)
            changes += ticked
        if not self.results:
            return
        if not self.changes.topLevelItemCount():
            self.status.setText(tr("Nothing to change with these fixes."))
        else:
            self.status.setText(plural(changes, "{v0} change", "{v0} changes").format(v0=changes) + " · "
                                + plural(files, "{v0} file", "{v0} files").format(v0=files))
        self.apply_button.setText(plural(files, "Apply to {v0} file", "Apply to {v0} files").format(v0=files))
        self.apply_button.setEnabled(files > 0)

    def chosen(self):
        """[(path, bytes as read, language, fixes, (cue, fix) pairs left out, options, edits)] for the files with ticked
        changes."""
        chosen = []
        for index in range(self.changes.topLevelItemCount()):
            node = self.changes.topLevelItem(index)
            path = node.data(0, Qt.ItemDataRole.UserRole)
            if path is None:
                continue
            rows = [node.child(row) for row in range(node.childCount())]
            if not any(row.checkState(0) == Qt.CheckState.Checked for row in rows):
                continue
            skip = frozenset(tuple(row.data(0, Qt.ItemDataRole.UserRole)) for row in rows if row.checkState(0) != Qt.CheckState.Checked)
            data, language, _, _ = self.results[path]
            chosen.append((path, data, language, frozenset(self.analysed_fixes), skip, self.analysed_options, dict(self.edits.get(path, {}))))
        return chosen

    def done(self, result):
        self.alive = False
        super().done(result)

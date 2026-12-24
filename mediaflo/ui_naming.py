"""How proposed filenames are made: templates, labels, and the details read from each video. Part of MainWindow."""

from PySide6.QtWidgets import QInputDialog, QMessageBox

from .i18n import plural, tr
from . import appsettings
from .core import (DEFAULT_LABELS, ID_SAMPLES, MEDIA_FIELDS, MEDIA_SAMPLES, filled_labels,
                   label_error, media_values, parse_labels, proposed_filename, sidecar_kind, uses_media)
from .properties import read_media_details


class Naming:
    def naming(self):
        """How names are proposed: whether release tags are kept, the name templates, whether details read from
        the video are in upper case, and the subtitle settings that end a subtitle's name with its language."""
        return appsettings.naming(self.settings)

    def name_templates(self):
        return appsettings.name_templates(self.settings)

    def label_presets(self):
        return parse_labels(self.settings.value("filenames/labels", "\n".join(DEFAULT_LABELS), type=str))

    def fill_labels_menu(self, menu):
        """List the labels, each checked when every selected file has it. A label removed from Settings stays listed
        for the files that still have it, so it can be taken off."""
        menu.clear()
        items = self.target_items()
        labels = self.label_presets()
        samples = {**media_values(MEDIA_SAMPLES, self.naming()[2]), **ID_SAMPLES}
        for item in items:
            labels += [label for label in item.labels if label not in labels]
        for label in labels:
            # A label read from the video shows what it looks like, in the shortcut column.
            example = "\t" + tr("e.g. {v0}").format(v0="".join(filled_labels([label], samples)).strip()) if uses_media(label) else ""
            action = menu.addAction(label.strip().replace("&", "&&") + example)
            action.setCheckable(True)
            action.setChecked(bool(items) and all(label in item.labels for item in items))
            action.setEnabled(bool(items) and not self.busy)
            action.triggered.connect(lambda checked, label=label: self.set_label(label, checked))
        if labels:
            menu.addSeparator()
        menu.addAction(tr("New label…"), self.new_label)
        menu.addAction(tr("Edit labels…"), lambda: self.configure(page="filenames"))

    def set_label(self, label, on):
        """Add a label to the selected files, or take it off, and update the proposed names that were not edited by hand."""
        if self.busy:
            return
        self.save_current()
        items = self.target_items()
        if not items:
            return
        presets = self.label_presets()
        renamed = 0
        for item in items:
            old = self.proposal(item)
            labels = [existing for existing in item.labels if existing != label] + ([label] if on else [])
            item.labels = tuple(sorted(labels, key=lambda name: presets.index(name) if name in presets else len(presets)))
            if item.matched and old is not None and item.filename == old:
                item.filename = self.proposal(item)
                renamed += 1
        self.refresh()
        self.load_current()
        if on:
            message = plural(len(items), "Added {v1} to {v0} file.", "Added {v1} to {v0} files.")
        else:
            message = plural(len(items), "Removed {v1} from {v0} file.", "Removed {v1} from {v0} files.")
        message = message.format(v0=len(items), v1=label.strip())
        waiting = len(items) - renamed
        if waiting:
            message += " " + plural(waiting, "{v0} file without a match, or named by hand, keeps its name.",
                                    "{v0} files without a match, or named by hand, keep their names.").format(v0=waiting)
        self.read_details_for_names(items, message)

    def new_label(self):
        """Ask for a label, keep it in the list for next time, and add it to the selected files."""
        text, accepted = QInputDialog.getText(None, tr("New label"), tr("Label to add to filenames, such as 4K, [Remux], or [{codec}]:"))
        labels = parse_labels(text) if accepted else []
        if not labels:
            return
        problem = label_error(labels[0])
        if problem:
            QMessageBox.warning(None, tr("Invalid label"), problem)
            return
        presets = self.label_presets()
        if labels[0] not in presets:
            self.settings.setValue("filenames/labels", "\n".join([*presets, labels[0]]))
        self.set_label(labels[0], True)

    def reread_details(self):
        if self.busy:
            return
        items = [item for item in self.target_items() if not sidecar_kind(item.path) and item.media == {}]
        if not items:
            self.toast(tr("No selected videos have unreadable details to re-read."), "info")
            return
        self.read_details_for_names(items, plural(len(items), "Re-read the details of {v0} video.", "Re-read the details of {v0} videos.").format(v0=len(items)), force=True)

    def read_details_for_names(self, items, message="", force=False):
        """Read the resolution, codec, and other details that a template or label asks for, for the matched files not
        read yet, or read before a detail was added. With `force`, also re-read files whose details are empty.
        Proposed names that were not edited by hand are then updated, and `message` is shown."""
        templates = list(self.name_templates().values())
        pending = [item for item in items if not self.jobs.locked(item) and (
            force and item.media == {} or
            item.matched and any(map(uses_media, [*templates, *item.labels]))
            and (item.media is None or item.media and any(name not in item.media for name in MEDIA_FIELDS)))]
        if not pending or self.busy:
            if message:
                self.toast(message)
            return

        def read_all(control):
            results = []
            for index, item in enumerate(pending):
                if control.cancelled:
                    break
                control.report(index, len(pending))
                results.append(read_media_details(item.path))
            control.report(len(pending), len(pending))
            return results

        def details_read(results):
            unread = 0
            for item, details in zip(pending, results):
                old = self.proposal(item)
                item.media = details or {}
                unread += details is None
                new = self.proposal(item)
                if new is not None and item.filename == old:
                    item.filename = new
            self.refresh()
            self.load_current()
            note = plural(unread, "The video details of {v0} file could not be read, so its name leaves them out.",
                          "The video details of {v0} files could not be read, so their names leave them out.").format(v0=unread) if unread else ""
            if message or note:
                self.toast(" ".join(filter(None, (message, note))), "warning" if unread else "good")

        self.run_worker(read_all, details_read, message=tr("Reading video details…"), progress=True)

    def proposal(self, item, naming=None):
        """The filename the templates give a file, or None when it has no title or year to name it by."""
        try:
            return proposed_filename(item, *(naming or self.naming()))
        except ValueError:
            return None

    def update_proposed_filenames(self, previous):
        """Apply changed naming settings to matched files whose filename was not edited by hand."""
        for item in self.items:
            if self.jobs.locked(item):
                continue
            old, new = self.proposal(item, previous), self.proposal(item)
            if item.matched and old is not None and new is not None and item.filename == old:
                item.filename = new

"""Writing the selected files: the review before applying, batch rename, posters, undo, and what happens after. Part of MainWindow."""

import os
import time
from dataclasses import replace
from pathlib import Path
from PySide6.QtWidgets import QDialog, QMessageBox

from .i18n import plural, tr
from . import appsettings, library
from .batch_rename import rename_entry
from .subtitle_cleanup import clean_applied
from .core import apply_item, apply_steps, artwork_sidecar_path, guess, item_collection, path_key, plan_apply, sidecar_kind
from .dialogs import BatchRenameDialog, ResultsDialog, UndoDialog, ApplyPreviewDialog
from .history import blocked_by
from .providers import make_client
from .posters import best_poster, existing_posters, poster_jobs, write_poster


def transfer_reporter(control, **where):
    """A progress callback for a copy to another drive, which tells the write queue how much of the file is copied, and
    how fast, a few times a second. `where` says which file it is, as for TaskControl.describe()."""
    started, shown = time.monotonic(), [0.0]

    def report(copied, size):
        now = time.monotonic()
        if 0 < copied < size and now - shown[0] < 0.25:
            return
        shown[0] = now
        elapsed = now - started
        # The first moments say little about the speed, so none is shown until a second has gone by.
        speed = copied / elapsed if elapsed >= 1 and copied else None
        control.describe(**where, percent=int(copied * 100 / size) if size else 100, copied=copied, size=size, speed=speed)

    return report


class Applying:
    def refresh_move_option(self):
        """Show the option to move files to the save location only when one is set."""
        destination = self.settings.value("output/directory", "", type=str)
        self.move_files.setVisible(bool(destination))
        if destination:
            self.move_files.setText(tr("Move to {v0}").format(v0=Path(destination).name or destination))
            organize = tr(", into the folders set in Settings") if appsettings.folder_layout(self.settings) else ""
            self.move_files.setToolTip(tr("Move applied files to {v0}{v1}. Uncheck to tag and rename files in their current folders.").format(
                v0=destination, v1=organize))

    def refresh_collection_option(self):
        """Show Collection ▾ only when files can be moved to the save location and collections are set."""
        destination = self.settings.value("output/directory", "", type=str)
        self.collection_button.setVisible(bool(destination and appsettings.folder_layout(self.settings).collections))
        self.update_collection_button()

    def update_collection_button(self):
        """Name the collection the selected files go into, or say they go into more than one."""
        if self.collection_button.isHidden():
            return
        layout = appsettings.folder_layout(self.settings)
        chosen = {item_collection(item, layout) for item in self.target_items()}
        name = next(iter(chosen)) if len(chosen) == 1 else ""
        self.collection_button.setText(tr("Into {v0} ▾").format(v0=name.replace("&", "&&")) if name else
                                       tr("Into several collections ▾") if chosen else tr("Collection ▾"))

    def fill_collection_menu(self, menu):
        """List the collections, the one every selected file is going into checked. A collection removed from Settings
        stays listed for the files still put in it."""
        menu.clear()
        layout = appsettings.folder_layout(self.settings)
        items = [item for item in self.target_items() if not self.jobs.locked(item)]
        chosen = {item_collection(item, layout) for item in items}
        collections = [*layout.collections, *sorted(name for name in chosen if name and name not in layout.collections)]
        for collection in collections:
            action = menu.addAction(collection.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(chosen == {collection})
            action.setEnabled(bool(items) and not self.busy)
            action.triggered.connect(lambda _checked, collection=collection: self.set_collection(collection))
        if collections:
            menu.addSeparator()
        menu.addAction(tr("Edit collections…"), lambda: self.configure(page="output"))

    def set_collection(self, collection):
        """Put the selected files in a collection, so Apply moves them into its folder."""
        if self.busy:
            return
        self.save_current()
        items = [item for item in self.target_items() if not self.jobs.locked(item)]
        for item in items:
            item.collection = collection
        self.refresh()
        self.load_current()
        self.update_collection_button()
        self.statusBar().showMessage(plural(len(items), "Put {v0} file in {v1}.", "Put {v0} files in {v1}.").format(v0=len(items), v1=collection), 8000)

    def output_location(self):
        """(save location, folder layout) for Apply. Both are off when files are to stay in their current folders."""
        destination = self.settings.value("output/directory", "", type=str)
        if not destination or not self.move_files.isChecked():
            return "", None
        return destination, appsettings.folder_layout(self.settings) or None

    def write_show_posters(self, applied, layout, keys, languages, choices):
        """Write show and season posters for applied episodes. Runs in the apply worker. Returns {id(item): warnings}."""
        warnings, clients = {}, {}
        for folder, stem, (source, series_id), season, item in poster_jobs(applied, layout):
            choice = choices.get((source, series_id, season))
            try:
                if choice:
                    data, image_type = choice[0], choice[1]
                elif existing_posters(folder, stem) or source not in keys:
                    continue
                else:
                    if source not in clients:
                        clients[source] = make_client(source, keys[source], *languages)
                    data, image_type = best_poster(clients[source], series_id, season)
                    if not data:
                        continue
                created, replaced = write_poster(folder, stem, data, image_type, bool(choice))
                item.undo_log.setdefault("created", []).extend(created)
                item.undo_log.setdefault("replaced", []).extend(replaced)
            except Exception as error:
                warnings.setdefault(id(item), []).append(tr("The {v0} poster could not be saved: {v1}").format(v0=stem, v1=error))
        return warnings

    def batch_rename(self):
        self.save_current()
        selected = self.target_items()
        if not selected:
            QMessageBox.information(self, tr("Nothing selected"), tr("Select the files you want to rename."))
            return
        dialog = BatchRenameDialog(selected, self.items, self.subtitle_options(), self.subtitles.isChecked(), self, self.settings)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        plan = list(dialog.plan)

        def rename_all(control):
            done = []
            for index, entry in enumerate(plan):
                if control.cancelled:
                    break
                control.report(index, len(plan))
                control.describe(file=entry.item.path.name, index=index, count=len(plan))
                old_path = entry.item.path
                old_guess = guess(old_path)
                try:
                    done.append((entry, old_path, old_guess, rename_entry(entry), None))
                except OSError as error:
                    done.append((entry, old_path, old_guess, [], str(error)))
                    break
            control.report(len(plan), len(plan))
            return done

        self.run_job(plural(len(plan), "Rename {v0} file", "Rename {v0} files").format(v0=len(plan)), [entry.item for entry in plan],
                     rename_all, lambda done, cancelled: self.renamed(plan, done, cancelled))

    def renamed(self, plan, done, cancelled):
        rows = []
        rename_logs = []
        completed = 0
        for entry, old_path, old_guess, warnings, error in done:
            item = entry.item
            if error is not None:
                rows.append((old_path.name, tr("Failed"), error))
                rows.extend((later.item.path.name, tr("Not renamed"), tr("Stopped after an earlier failure")) for later in plan[len(done):])
                break
            completed += 1
            moves = [(str(old_path), str(entry.target))] + [(str(old), str(new)) for old, new in entry.subtitles]
            rename_logs.append({"original": str(old_path), "current": str(entry.target), "renames": moves, "created": [],
                                "tags": None, "had_artwork": False, "artwork": None})
            rows.append((old_path.name, tr("Renamed with warning") if warnings else tr("Renamed"), "\n".join(warnings) or entry.target.name))
            baseline = list(self.item_baselines[id(item)])
            if baseline[4] == old_path.name:
                baseline[4] = item.path.name
            if item.filename == old_path.name:
                item.filename = item.path.name
            self.reread_search(item, old_guess, baseline)
            self.item_baselines[id(item)] = tuple(baseline)
        if cancelled and len(done) < len(plan) and not any(error for *_, error in done):
            rows.extend((later.item.path.name, tr("Not renamed"), tr("Cancelled before this file was renamed.")) for later in plan[len(done):])
        self.finish_job([entry.item for entry in plan])
        if rename_logs:
            self.history.record(plural(len(rename_logs), "Renamed {v0} file", "Renamed {v0} files").format(v0=len(rename_logs)), rename_logs)
        summary = tr("Renamed {v0} of {v1} files.").format(v0=completed, v1=len(plan))
        if any(outcome != tr("Renamed") for _, outcome, _ in rows):
            self.show_results("Batch rename results", summary, rows)
        else:
            self.statusBar().showMessage(summary, 8000)

    @staticmethod
    def reread_search(item, old_guess, baseline):
        """Read a renamed file's search from its new name, unless the search was typed rather than read from a name:
        it is read again when it is what the old name gives, or what the file had when it was added (an earlier
        version of MediaFlo may have read the same name differently). A match made from such a search no longer fits
        the new name, so the file is searched again; its details and proposed name are kept until then."""
        search = (item.query, item.kind, item.season, item.episode)
        old_search = (old_guess.query, old_guess.kind, old_guess.season, old_guess.episode)
        new_guess = guess(item.path)
        new_search = (new_guess.query, new_guess.kind, new_guess.season, new_guess.episode)
        if search not in (old_search, tuple(baseline[:4])) or new_search == search:
            return
        if tuple(baseline[:4]) == search:
            baseline[:4] = new_search
        item.query, item.kind, item.season, item.episode = new_search
        if item.matched:
            item.matched = False
            item.status = "Search again after renaming"

    def apply_checked(self):
        if self.busy:
            return
        self.save_current()
        selected = self.target_items()
        if not selected:
            QMessageBox.information(self, tr("Nothing selected"), tr("Select the files you want to apply."))
            return
        destination, layout = self.output_location()
        sidecar = self.sidecar.isChecked()
        replacing = self.confirm_apply(selected, sidecar, destination, layout)
        if replacing is None:
            return
        if sidecar and self.settings.value("artwork/warn_overwrite", True, type=bool):
            seen = set()
            overwritten = []
            for item in selected:
                try:
                    path = artwork_sidecar_path(item, destination, layout)
                except ValueError:
                    continue
                if path is None:
                    continue
                key = os.path.normcase(os.path.abspath(path))
                if path.is_file() and not path.is_symlink() or key in seen:
                    if str(path) not in overwritten:
                        overwritten.append(str(path))
                seen.add(key)
            if overwritten and QMessageBox.question(
                    self, tr("Overwrite artwork?"), "These artwork sidecars may be overwritten:\n\n" + "\n".join(overwritten) + "\n\nContinue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        subtitles = self.subtitles.isChecked()
        subtitle_options = self.subtitle_options()
        write_nfo_files = self.settings.value("output/write_nfo", False, type=bool)
        backup_folder = self.recovery_root() if self.settings.value("output/write_in_place", True, type=bool) else None
        write_posters = self.settings.value("output/write_posters", False, type=bool)
        keys, languages, choices = self.source_keys(), self.language_settings(), dict(self.poster_choices)
        peers = [replace(item, values=item.values.copy()) for item in self.items]

        # With clean up on apply, each file's subtitles, as they are now, are cleaned once it is applied.
        cleaning = appsettings.clean_on_apply(self.settings) and subtitles
        cleanup = (appsettings.cleanup_fixes(self.settings), appsettings.cleanup_options(self.settings))
        subtitle_paths = {id(item): [item.path] if sidecar_kind(item.path) == "subtitle" else
                          [entry.path for entry in self.subtitle_cache.get(id(item), []) if entry.destination is not None]
                          for item in selected} if cleaning else {}

        def apply_all(control):
            outcomes = []
            for index, item in enumerate(selected):
                if control.cancelled:
                    break
                control.report(index, len(selected))
                control.describe(file=item.path.name, index=index, count=len(selected))
                try:
                    where = {"file": item.path.name, "index": index, "count": len(selected)}
                    warnings = apply_item(item, sidecar, subtitles, subtitle_options, peers, destination, layout, write_nfo_files,
                                          backup_folder, replacing.get(id(item), ()), transfer_reporter(control, **where))
                    if cleaning:
                        warnings += clean_applied(item.undo_log, subtitle_paths.get(id(item), []), *cleanup)
                    outcomes.append((item, None, warnings))
                except Exception as error:
                    item.status = "Failed: " + str(error)
                    outcomes.append((item, str(error), []))
            if write_posters and not control.cancelled:
                applied = [item for item, error, _ in outcomes if error is None and not sidecar_kind(item.path)]
                poster_warnings = self.write_show_posters(applied, layout, keys, languages, choices)
                outcomes = [(item, error, warnings + poster_warnings.get(id(item), [])) for item, error, warnings in outcomes]
            control.report(len(selected), len(selected))
            return outcomes

        self.run_job(plural(len(selected), "Apply {v0} file", "Apply {v0} files").format(v0=len(selected)), selected, apply_all,
                     lambda outcomes, cancelled: self.applied(selected, outcomes, cancelled))

    def confirm_apply(self, selected, sidecar, destination, layout):
        """Show what applying will do to each selected file, and ask again before deleting files already at the
        destination. Returns None if the user does not go ahead, or else {id(item): the existing files it may replace}."""
        peers = [replace(item, values=item.values.copy()) for item in self.items]
        nfo = self.settings.value("output/write_nfo", False, type=bool)
        rows = []
        # Nothing changes until Apply is chosen, so the files' folders are listed once for all of them.
        listings = {}
        replacing, claimed = {}, set()
        for item in selected:
            try:
                plan = plan_apply(item, sidecar, self.subtitles.isChecked(), self.subtitle_options(), peers, destination, layout, listings,
                                  replace=True)
                # Two selected files going to one place would otherwise have the second replace the first.
                keys = {path_key(path) for path in [plan.target, *(new for _, new in plan.subtitle_moves)]}
                if keys & claimed:
                    raise FileExistsError(tr("Another selected file goes to the same place: {v0}").format(v0=plan.target.name))
                claimed |= keys
                rows.append((item.path.name, apply_steps(item, plan, nfo), "", plan.target))
                if plan.replaces:
                    replacing[id(item)] = tuple(plan.replaces)
            except (OSError, ValueError) as error:
                rows.append((item.path.name, [], str(error), None))
        location = tr("Save location: {v0}").format(v0=destination) if destination else tr("Save location: original folders")
        for kind, template in ((tr("Movies"), layout.movie if layout else ""), (tr("TV"), layout.tv if layout else "")):
            if template.strip():
                location += "\n" + tr("{v0} go into {v1}").format(v0=kind, v1=template.strip())
        if ApplyPreviewDialog(rows, location, self).exec() != QDialog.DialogCode.Accepted:
            return None
        return replacing if not replacing or self.confirm_replacing(replacing) else None

    def confirm_replacing(self, replacing):
        """Ask once more before files already at the destination are deleted, since nothing can bring them back."""
        paths = [str(path) for paths in replacing.values() for path in paths]
        shown = paths[:12] + ([tr("…and {v0} more").format(v0=len(paths) - 12)] if len(paths) > 12 else [])
        box = QMessageBox(QMessageBox.Icon.Warning, tr("Permanently replace existing files?"), plural(
            len(paths), "{v0} file already at the destination will be permanently deleted and replaced.",
            "{v0} files already at the destination will be permanently deleted and replaced.").format(v0=len(paths)), parent=self)
        box.setInformativeText(tr("This cannot be undone. The deleted files do not go to the trash, and Undo cannot bring them back."))
        if len(paths) > 12:
            box.setDetailedText("\n".join(paths))
        box.setText(box.text() + "\n\n" + "\n".join(shown))
        replace_button = box.addButton(tr("Delete and replace permanently"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is replace_button

    def undo_changes(self):
        if self.busy:
            return
        if self.jobs.active:
            QMessageBox.information(self, tr("Undo"), tr("Undo is available once the write queue is empty."))
            return
        batches = self.history.batches()
        if not batches:
            QMessageBox.information(self, tr("Undo"), tr("There is nothing to undo."))
            return
        dialog = UndoDialog(batches, self, blocked_by(batches))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        batch = next(batch for batch in batches if batch["id"] == dialog.selected_id)
        blockers = self.history.blockers(batch["id"])
        if blockers:
            QMessageBox.warning(self, tr("Undo changes"), tr("“{v0}” from {v1} changed some of the same files. Undo the newer changes first.").format(
                v0=blockers[-1]["description"], v1=blockers[-1]["time"].replace("T", " ")))
            return
        if QMessageBox.question(self, tr("Undo changes"), tr("Undo “{v0}” from {v1}? Names and tags are put back as they were.").format(
                v0=batch["description"], v1=batch["time"].replace("T", " ")),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        originals = [entry["original"] for entry in batch["entries"]]
        description, problems = self.history.undo(batch["id"])
        self.add_paths(originals)
        if problems:
            QMessageBox.warning(self, tr("Undo finished with problems"), "\n".join(problems))
        else:
            self.statusBar().showMessage(tr("Undid “{v0}”.").format(v0=description), 8000)

    def applied(self, selected, outcomes, cancelled=False):
        logs = [item.undo_log for item in selected if item.status in {"Done", "Done with warning"} and item.undo_log]
        if logs:
            self.history.record(plural(len(logs), "Applied {v0} file", "Applied {v0} files").format(v0=len(logs)), logs)
            # The files just moved into the save location join the library index without reading it again.
            destination, _layout = self.output_location()
            library.record_applied(destination, [item.path for item in selected if item.status in {"Done", "Done with warning"}])
        for item in selected:
            if item.status in {"Done", "Done with warning"}:
                self.item_baselines[id(item)] = self.item_state(item)
        removed = self.remove_finished(selected) if self.settings.value("queue/remove_finished", True, type=bool) else 0
        self.finish_job(selected)
        if removed and self.current is None and self.items:
            self.table.selectRow(0)
            self.current = self.items[0]
            self.load_current()
        done = sum(1 for _, error, _ in outcomes if error is None)
        rows = []
        for item, error, warnings in outcomes:
            if error is not None:
                rows.append((item.path.name, tr("Failed"), error))
            elif warnings:
                rows.append((item.path.name, tr("Done with warning"), "\n".join(warnings)))
        if cancelled:
            rows.extend((item.path.name, tr("Not applied"), tr("Cancelled before this file was processed."))
                        for item in selected[len(outcomes):])
        summary = tr("Completed {v0} of {v1} files.").format(v0=done, v1=len(selected))
        if cancelled:
            summary = "Cancelled. " + summary
        if removed:
            summary += " " + plural(removed, "{v0} finished file was removed from the list.", "{v0} finished files were removed from the list.").format(v0=removed)
        if rows:
            self.show_results("Apply results", summary, rows)
        else:
            self.statusBar().showMessage(summary, 8000)

    def remove_finished(self, items):
        """Take files that were applied without problems out of the list. Returns how many were removed."""
        finished = {id(item) for item in items if item.status == "Done"}
        if not finished:
            return 0
        if self.current is not None and id(self.current) in finished:
            self.current = None
        self.items = [item for item in self.items if id(item) not in finished]
        self.queue_order = [item for item in self.queue_order if id(item) not in finished]
        for key in finished:
            self.item_baselines.pop(key, None)
        return len(finished)

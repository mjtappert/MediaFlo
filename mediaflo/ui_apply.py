"""Writing the selected files: the review before applying, batch rename, posters, undo, and what happens after. Part of MainWindow."""

import os
import shutil
import time
from dataclasses import replace
from pathlib import Path
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QMessageBox

from .i18n import plural, tr
from . import appsettings, library
from .batch_rename import rename_entry
from .subtitle_cleanup import clean_applied
from .core import apply_item, apply_steps, artwork_sidecar_path, guess, item_collection, path_key, plan_apply, sidecar_kind
from .dialogs import BatchRenameDialog, HealthCheckDialog, ResultsDialog, UndoDialog, ApplyPreviewDialog
from .health import default_fix, duplicates, file_issues
from .audio_tracks import audio_tracks
from .properties import probe_media
from .history import blocked_by
from .providers import make_client
from .artwork import planned_artwork, write_server_artwork
from .poster_sets import poster_set_key, write_queued_poster_sets
from .inplace import DoesNotFit, NoRoom, fast_start, make_fast_start
from .queue_flyout import size_words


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


def queued_poster_name(target):
    """"show poster", "movie poster", or "Season N poster" for a poster set's target."""
    if target.startswith("season:"):
        season = target.partition(":")[2]
        return tr("specials poster") if season == "0" else tr("Season {v0} poster").format(v0=season)
    return tr("show poster") if target == "show" else tr("movie poster")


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
        self.sync_footer()

    def refresh_collection_option(self):
        """Show Collection ▾ only when files can be moved to the save location and collections are set."""
        destination = self.settings.value("output/directory", "", type=str)
        self.collection_button.setVisible(bool(destination and appsettings.folder_layout(self.settings).collections))
        self.update_collection_button()
        self.sync_footer()

    def update_collection_button(self):
        """Name the collection the selected files go into, or say they go into more than one."""
        if self.collection_button.isHidden():
            return
        layout = appsettings.folder_layout(self.settings)
        chosen = {item_collection(item, layout) for item in self.target_items()}
        name = next(iter(chosen)) if len(chosen) == 1 else ""
        self.collection_button.setText(tr("Into {v0} ▾").format(v0=name.replace("&", "&&")) if name else
                                       tr("Into several collections ▾") if chosen else tr("Collection ▾"))
        self.sync_footer()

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

    def make_fast_start(self):
        """Write the selected MP4s that are not fast start again with their index first, matched or not, in the write
        queue. Nothing else about them changes, so there is nothing for Undo to put back."""
        selected = [item for item in self.target_items() if not self.jobs.locked(item) and fast_start(item.path) is False]
        if not selected:
            QMessageBox.information(self, tr("Make fast start"), tr("The selected files are fast start already, or are not MP4s."))
            return
        # Each file is written to a copy beside it, so its folder needs room for the largest one.
        largest = {}
        for item in selected:
            largest[item.path.parent] = max(largest.get(item.path.parent, 0), item.path.stat().st_size)
        for folder, size in largest.items():
            free = shutil.disk_usage(folder).free
            if free < size * 1.01:
                QMessageBox.warning(self, tr("Make fast start"), tr("There is not enough free space in {v0}: each file is written to a copy beside it "
                                                                    "first, which needs {v1}, and {v2} is free.").format(v0=folder, v1=size_words(size), v2=size_words(free)))
                return

        def run(control):
            outcomes = []
            for index, item in enumerate(selected):
                if control.cancelled:
                    break
                control.report(index, len(selected))
                where = {"file": item.path.name, "index": index, "count": len(selected)}
                control.describe(**where)
                try:
                    make_fast_start(item.path, transfer_reporter(control, **where))
                    outcomes.append((item, None))
                except NoRoom as error:
                    outcomes.append((item, tr("Not enough free space: it needs {v0}, and {v1} is free.").format(v0=size_words(error.args[0]), v1=size_words(error.args[1]))))
                except DoesNotFit:
                    outcomes.append((item, tr("Its layout cannot be changed, as for a fragmented MP4.")))
                except Exception as error:
                    outcomes.append((item, str(error)))
            control.report(len(selected), len(selected))
            return outcomes

        def finished(outcomes, cancelled):
            self.finish_job(selected)
            done = sum(1 for _, error in outcomes if error is None)
            failed = [f"{item.path.name}: {error}" for item, error in outcomes if error is not None]
            self.statusBar().showMessage(plural(done, "Made {v0} file fast start.", "Made {v0} files fast start.").format(v0=done), 8000)
            if failed:
                QMessageBox.warning(self, tr("Make fast start"), "\n".join([tr("These files were left as they were:"), *failed[:20]]))

        self.run_job(plural(len(selected), "Make {v0} file fast start", "Make {v0} files fast start").format(v0=len(selected)), selected, run, finished)

    def health_check(self):
        """Look over every video in the list for what can be fixed without re-encoding, and offer to fix it."""
        if self.busy:
            return
        self.save_current()
        videos = [item for item in self.items if not sidecar_kind(item.path) and not self.jobs.locked(item)]
        if not videos:
            QMessageBox.information(self, tr("Health check"), tr("Add videos to the list to check them."))
            return

        def read_all(control):
            results = []
            for index, item in enumerate(videos):
                if control.cancelled:
                    break
                control.report(index, len(videos))
                try:
                    data = probe_media(item.path)
                    duration = round(float((data.get("format") or {}).get("duration") or 0))
                    results.append((item, data, file_issues(data, fast_start(item.path)), item.path.stat().st_size, duration))
                except (RuntimeError, OSError, ValueError):
                    results.append((item, None, [], 0, 0))
            return results

        self.run_worker(read_all, self.show_health, message=tr("Checking files…"), progress=True)

    def show_health(self, results):
        if not results or self.last_cancelled:
            return
        rows, found = [], {}
        for item, _, issues, _, _ in results:
            for kind, details in issues:
                rows.append((item.path.name, kind, details))
                found.setdefault(kind, []).append(item)
        groups = duplicates([(size, duration, item.filename if item.matched else "") for item, _, _, size, duration in results])
        for group in groups:
            members = [results[position][0] for position in group]
            for item in members:
                others = ", ".join(other.path.name for other in members if other is not item)
                rows.append((item.path.name, "duplicate", tr("Same length and size or proposed name as {v0}").format(v0=others)))
                if item not in found.setdefault("duplicate", []):
                    found["duplicate"].append(item)
        dialog = HealthCheckDialog(rows, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.action is None:
            return
        items = found.get(dialog.action, [])
        # Every file with the problem is shown and selected, so the fix acts on all of them.
        self.queue_filter_text.clear()
        self.show_filter("all")
        self.select_items(items)
        if dialog.action == "faststart":
            self.make_fast_start()
        elif dialog.action == "languages":
            self.change_audio_languages()
        elif dialog.action == "default":
            data = {id(item): data for item, data, *_ in results}
            work = [(item, default_fix(audio_tracks(data[id(item)]))) for item in items if data.get(id(item))]
            self.run_track_edits([(item, edits) for item, edits in work if edits], [], "Fix default audio",
                                 ("Fix the default audio track of {v0} file", "Fix the default audio track of {v0} files"),
                                 ("Fixed the default audio track of {v0} file.", "Fixed the default audio track of {v0} files."))
        else:
            self.statusBar().showMessage(plural(len(items), "Selected {v0} file that looks like a duplicate.",
                                                "Selected {v0} files that look like duplicates.").format(v0=len(items)), 8000)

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
        fast_start = appsettings.keep_fast_start(self.settings)
        write_posters = appsettings.poster_kinds(self.settings)
        art_kinds, art_names = appsettings.art_kinds(self.settings), appsettings.art_names(self.settings)
        keys, languages, choices = self.source_keys(), self.language_settings(), dict(self.poster_choices)
        queued_posters, written_posters = dict(self.queued_poster_sets), []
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
                                          backup_folder, replacing.get(id(item), ()), transfer_reporter(control, **where), fast_start)
                    if cleaning:
                        warnings += clean_applied(item.undo_log, subtitle_paths.get(id(item), []), *cleanup)
                    outcomes.append((item, None, warnings))
                except Exception as error:
                    item.status = "Failed: " + str(error)
                    outcomes.append((item, str(error), []))
            applied = [item for item, error, _ in outcomes if error is None and not sidecar_kind(item.path)]
            if queued_posters:
                written, poster_warnings = write_queued_poster_sets(applied, layout, queued_posters)
                written_posters.extend(written)
                outcomes = [(item, error, warnings + poster_warnings.get(id(item), [])) for item, error, warnings in outcomes]
            if (write_posters or art_kinds) and not control.cancelled:
                art_warnings = write_server_artwork(applied, layout, keys, languages, choices, write_posters, art_kinds, art_names)
                outcomes = [(item, error, warnings + art_warnings.get(id(item), [])) for item, error, warnings in outcomes]
            control.report(len(selected), len(selected))
            return outcomes

        self.run_job(plural(len(selected), "Apply {v0} file", "Apply {v0} files").format(v0=len(selected)), selected, apply_all,
                     lambda outcomes, cancelled: self.applied(selected, outcomes, cancelled, written_posters))

    def confirm_apply(self, selected, sidecar, destination, layout):
        """Show what applying will do to each selected file, and ask again before deleting files already at the
        destination. Returns None if the user does not go ahead, or else {id(item): the existing files it may replace}."""
        peers = [replace(item, values=item.values.copy()) for item in self.items]
        nfo = self.settings.value("output/write_nfo", False, type=bool)
        posters_on, art_kinds = appsettings.poster_kinds(self.settings), appsettings.art_kinds(self.settings)
        rows = []
        # Nothing changes until Apply is chosen, so the files' folders are listed once for all of them.
        listings = {}
        replacing, claimed = {}, set()
        for item in selected:
            try:
                plan = plan_apply(item, sidecar, self.subtitles.isChecked(), self.subtitle_options(), peers, destination, layout, listings,
                                  replace=True, fast_start=appsettings.keep_fast_start(self.settings))
                # Two selected files going to one place would otherwise have the second replace the first.
                keys = {path_key(path) for path in [plan.target, *(new for _, new in plan.subtitle_moves)]}
                if keys & claimed:
                    raise FileExistsError(tr("Another selected file goes to the same place: {v0}").format(v0=plan.target.name))
                claimed |= keys
                steps = apply_steps(item, plan, nfo)
                planned = planned_artwork(replace(item, path=plan.target), layout, posters_on, art_kinds, self.poster_choices, self.art_unavailable,
                                          appsettings.art_names(self.settings))
                steps += [("server_art_replace", tr("Replace the existing {v0} with the image you chose").format(v0=filename), 0) if replacing
                          else ("server_art", tr("Save {v0} for media servers").format(v0=filename), 0) for _, filename, replacing in planned]
                queued = self.queued_poster_sets.get(poster_set_key(item))
                if queued and not sidecar_kind(item.path):
                    for target, data, _type in queued["images"]:
                        size = QImage.fromData(data).size()
                        steps.append(("server_art", tr("Save the {v0} from ThePosterDB ({v1} × {v2} px)").format(
                            v0=queued_poster_name(target), v1=size.width(), v2=size.height()), 0))
                rows.append((item.path.name, steps, "", plan.target))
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

    def applied(self, selected, outcomes, cancelled=False, written_posters=()):
        for key in written_posters:
            self.queued_poster_sets.pop(key, None)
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

"""Writing the selected files: the review before applying, batch rename, posters, undo, and what happens after. Part of MainWindow."""

import os
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
import shiboken6
from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QMessageBox

from .i18n import plural, tr
from . import appsettings, tray, library, mediaserver, plugin_events
from .batch_rename import order_plan, rename_entry, rename_plan, rename_together
from .subtitle_cleanup import clean_applied
from .fileops import error_text
from .core import apply_item, apply_steps, artwork_sidecar_path, guess, item_collection, name_ending, path_key, plan_apply, safe_component, save_location_problem, sidecar_kind
from .dialogs import BatchRenameDialog, HealthCheckDialog, LibraryCheckDialog, UndoDialog, ApplyPreviewDialog
from .health import default_fix, duplicates, file_issues
from .audio_tracks import audio_tracks
from .properties import probe_media
from .history import blocked_by
from .artwork import planned_artwork, write_server_artwork
from .poster_sets import poster_set_key, write_queued_poster_sets
from .inplace import DoesNotFit, NoRoom, fast_start, make_fast_start
from .queue_flyout import size_words
from .quick import dialog_parent
from . import plugin_upload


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


def upload_reporter(control, name):
    """The report() an upload plugin calls, shown in the write queue as what it is sending and how fast."""
    def report(status, fraction=None, speed=""):
        text = tr("{v0}: {v1}").format(v0=name, v1=status) + (f" · {speed}" if speed else "")
        control.describe(uploading=text, percent=None if fraction is None else int(fraction * 100), uploader=name)

    return report


def queued_poster_name(target):
    """"show poster", "movie poster", or "Season N poster" for a poster set's target."""
    if target.startswith("season:"):
        season = target.partition(":")[2]
        return tr("specials poster") if season == "0" else tr("Season {v0} poster").format(v0=season)
    return tr("show poster") if target == "show" else tr("movie poster")


class Applying:
    def upload_plugins(self):
        return [plugin for plugin in getattr(self, "plugins", []) or [] if plugin.upload is not None]

    def upload_target(self):
        """(plugin, {"kind", "label", "ready"}) for the upload plugin chosen as where applied files go, or (None, None)
        when they stay on this computer."""
        plugin = plugin_upload.selected_plugin(self.settings, getattr(self, "plugins", []))
        if plugin is None:
            return None, None
        try:
            options = plugin_upload.selected_options(self.settings, plugin)
        except (OSError, ValueError, RuntimeError) as error:
            return plugin, {"kind": tr("Remote"), "label": str(error), "ready": False}
        return plugin, plugin_upload.describe(plugin, options)

    def uploading(self):
        """Whether Apply now sends the files to an upload plugin's server."""
        return self.move_files.isChecked() and self.upload_target()[0] is not None

    def refresh_move_option(self):
        """Show the option to move files to the save location, or to upload them, when either is possible. With an
        upload plugin installed, the target beside the switch says which, and a server is shown unmistakably."""
        destination = self.settings.value("output/directory", "", type=str)
        plugin, target = self.upload_target()
        choosing = bool(self.upload_plugins())
        self.move_files.setVisible(bool(destination) or choosing)
        organize = tr(", into the folders set in Settings") if appsettings.folder_layout(self.settings) else ""
        if plugin is not None:
            self.move_files.setText(tr("Upload to"))
            written = (tr("in {v0}").format(v0=destination) if destination
                       else tr("in a temporary folder, removed once uploaded"))
            self.move_files.setToolTip(tr(
                "Apply writes the selected files {v0}{v1}, then {v2} uploads them over {v3} to {v4}. Uncheck to tag and rename "
                "files in their current folders. Undo changes only the files on this computer.").format(
                v0=written, v1=organize, v2=plugin.name, v3=target["kind"], v4=target["label"]))
            self.move_target = {"visible": True, "remote": True, "kind": target["kind"], "text": target["label"],
                                "ready": target["ready"], "plugin": plugin.name,
                                "tip": tr("Files go to a server over {v0} through {v1}, not to a folder on this computer. "
                                          "Click to choose where applied files go.").format(v0=target["kind"], v1=plugin.name)}
        else:
            name = Path(destination).name or destination if destination else ""
            if choosing:
                self.move_files.setText(tr("Move to"))
            elif destination:
                self.move_files.setText(tr("Move to {v0}").format(v0=name))
            self.move_files.setToolTip(tr("Move applied files to {v0}{v1}. Uncheck to tag and rename files in their current folders.").format(
                v0=destination, v1=organize) if destination else tr("Choose where applied files go."))
            self.move_target = {"visible": choosing, "remote": False, "kind": tr("Local"), "ready": bool(destination), "plugin": "",
                                "text": name or tr("No save location set"),
                                "tip": tr("Files go to {v0} on this computer. Click to choose where applied files go.").format(v0=destination)
                                if destination else tr("No save location is set. Click to choose where applied files go.")}
        self.sync_footer()
        # Plugin buttons show menu entries that depend on the upload target.
        shell = getattr(self, "shell", None)
        if shell is not None:
            shell.bridge.schedule()

    def fill_target_menu(self, menu):
        """Where applied files go: the save location on this computer, or each upload plugin's server."""
        menu.clear()
        destination = self.settings.value("output/directory", "", type=str)
        chosen = self.settings.value(plugin_upload.SETTING, "", type=str)
        chosen_target = self.settings.value(plugin_upload.TARGET_SETTING, "", type=str)
        plugins = self.upload_plugins()
        local = menu.addAction(tr("This computer: {v0}").format(v0=destination) if destination else tr("This computer: no save location set"))
        local.setProperty("menuIcon", "folder")
        local.setCheckable(True)
        local.setChecked(not any(plugin.identifier == chosen for plugin in plugins))
        local.setEnabled(bool(destination) and not self.busy)
        local.triggered.connect(lambda _checked: self.set_upload_target(""))
        for plugin in plugins:
            try:
                options = plugin_upload.target_options(plugin, plugin_upload.plugin_options(self.settings, plugin))
            except (OSError, ValueError, RuntimeError) as error:
                menu.addAction(f"{plugin.name}: {error}".replace("&", "&&")).setEnabled(False)
                continue
            for identifier, values in options.items():
                target = plugin_upload.describe(plugin, values)
                action = menu.addAction(tr("{v0} server: {v1}").format(v0=target["kind"], v1=target["label"]).replace("&", "&&")
                                        + "\t" + plugin.name)
                action.setProperty("menuIcon", "server")
                action.setCheckable(True)
                action.setChecked(plugin.identifier == chosen and identifier == chosen_target)
                action.setEnabled(not self.busy)
                action.triggered.connect(lambda _checked, plugin=plugin, identifier=identifier:
                                         self.set_upload_target(plugin.identifier, identifier))
        menu.addSeparator()
        for plugin in plugins:
            menu.addAction(tr("Set up {v0}").format(v0=plugin.name), lambda plugin=plugin: self.open_plugin(plugin)) \
                .setProperty("menuIcon", "settings")
        menu.addAction(tr("Change the save location"), lambda: self.configure(page="output")).setProperty("menuIcon", "edit")

    def refresh_targets(self):
        """Show again where applied files go, after the plugins or their settings change."""
        self.refresh_move_option()
        self.refresh_collection_option()
        selected = self.settings.value(plugin_upload.SETTING, "", type=str)
        for dialog in getattr(self, "plugin_dialogs", {}).values():
            if hasattr(dialog, "set_upload_selected"):
                dialog.set_upload_selected(selected)

    def set_upload_target(self, identifier, target=""):
        if self.busy:
            return
        self.settings.setValue(plugin_upload.SETTING, identifier)
        self.settings.setValue(plugin_upload.TARGET_SETTING, target)
        if identifier and not self.move_files.isChecked():
            self.move_files.setChecked(True)
        self.refresh_targets()
        self.refresh()
        plugin, target = self.upload_target()
        if plugin is not None:
            self.statusBar().showMessage(tr("Applied files will be uploaded over {v0} to {v1}.").format(v0=target["kind"], v1=target["label"]), 8000)
            if not target["ready"]:
                self.open_plugin(plugin)
        else:
            self.statusBar().showMessage(tr("Applied files will be moved to {v0}.").format(
                v0=self.settings.value("output/directory", "", type=str)), 8000)

    def refresh_collection_option(self):
        """Show Collection ▾ only when files can be moved to the save location and collections are set."""
        destination = self.settings.value("output/directory", "", type=str) or self.upload_target()[0] is not None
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
        self.toast(plural(len(items), "Put {v0} file in {v1}.", "Put {v0} files in {v1}.").format(v0=len(items), v1=collection))

    def output_location(self):
        """(save location, folder layout) for Apply. Both are off when files are to stay in their current folders."""
        destination = self.settings.value("output/directory", "", type=str)
        if not self.move_files.isChecked():
            return "", None
        if not destination and self.upload_target()[0] is not None:
            staging = plugin_upload.staging_folder()
            staging.mkdir(parents=True, exist_ok=True)
            destination = str(staging)
        if not destination:
            return "", None
        return destination, appsettings.folder_layout(self.settings) or None

    def make_fast_start(self):
        """Write the selected MP4s that are not fast start again with their index first, matched or not, in the write
        queue. Nothing else about them changes, so there is nothing for Undo to put back."""
        selected = [item for item in self.target_items() if not self.jobs.locked(item) and fast_start(item.path) is False]
        if not selected:
            QMessageBox.information(None, tr("Make fast start"), tr("The selected files are fast start already, or are not MP4s."))
            return
        # Each file is written to a copy beside it, so its folder needs room for the largest one.
        largest = {}
        for item in selected:
            largest[item.path.parent] = max(largest.get(item.path.parent, 0), item.path.stat().st_size)
        for folder, size in largest.items():
            free = shutil.disk_usage(folder).free
            if free < size * 1.01:
                QMessageBox.warning(None, tr("Make fast start"), tr("There is not enough free space in {v0}: each file is written to a copy beside it "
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
            self.toast(plural(done, "Made {v0} file fast start.", "Made {v0} files fast start.").format(v0=done))
            if failed:
                QMessageBox.warning(None, tr("Make fast start"), "\n".join([tr("These files were left as they were:"), *failed[:20]]))

        self.run_job(plural(len(selected), "Make {v0} file fast start", "Make {v0} files fast start").format(v0=len(selected)), selected, run, finished)

    def health_check(self):
        """Look over every video in the list for what can be fixed without re-encoding, and offer to fix it."""
        if self.busy:
            return
        self.save_current()
        videos = [item for item in self.items if not sidecar_kind(item.path) and not self.jobs.locked(item)]
        if not videos:
            QMessageBox.information(None, tr("Health check"), tr("Add videos to the list to check them."))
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

    def check_library(self):
        """Look over the shows and movies already in the save location for what doesn't add up, and offer to add
        those files to the list to match again."""
        if self.busy:
            return
        root = self.settings.value("output/directory", "", type=str).strip()
        problem = save_location_problem(Path(root)) if root else tr("Choose a save location in Settings → Saving files first.")
        if problem:
            QMessageBox.information(None, tr("Check the library"), problem)
            return
        from . import library_check
        self.run_worker(lambda control: library_check.check(Path(root), control),
                        lambda rows: self.show_library_check(Path(root), rows), message=tr("Checking the library…"), progress=True)

    def show_library_check(self, root, rows):
        if self.last_cancelled:
            return
        from . import library_check
        dialog = LibraryCheckDialog(root, rows, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.action == "queue":
            files = library_check.addable(rows)
            if files:
                self.add_paths(files)
        elif dialog.action == "trash":
            self.trash_orphans(library_check.orphans(rows))

    def trash_orphans(self, paths):
        """Move the files the library check found without their video to the trash, after asking, with a record in
        Undo."""
        from . import library_check
        from .audio_tracks import trash_file
        if not paths:
            return
        shown = [str(path) for path in paths[:12]] + ([tr("…and {v0} more").format(v0=len(paths) - 12)] if len(paths) > 12 else [])
        box = QMessageBox(QMessageBox.Icon.Question, tr("Move to the trash?"), plural(
            len(paths), "{v0} file has no video left to go with. Move it to the trash?",
            "{v0} files have no video left to go with. Move them to the trash?").format(v0=len(paths)) + "\n\n" + "\n".join(shown),
            parent=dialog_parent(self))
        box.setInformativeText(tr("They go to the trash. Undo puts back the ones it can find there; you can restore the rest from the trash yourself."))
        move = box.addButton(tr("Move to the trash"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is not move:
            return
        logs, problems = library_check.trash_orphans(paths, trash_file)
        if logs:
            self.history.record(plural(len(logs), "Moved {v0} file left without its video to the trash",
                                       "Moved {v0} files left without their video to the trash").format(v0=len(logs)), logs)
        moved = len(paths) - len(problems)
        outcome = plural(moved, "Moved {v0} file to the trash.", "Moved {v0} files to the trash.").format(v0=moved)
        if logs and len(logs) == moved:
            outcome += " " + plural(moved, "Undo puts it back.", "Undo puts them back.")
        elif moved:
            outcome += " " + (tr("Undo puts back {v0} of them; restore the rest from the trash.").format(v0=len(logs)) if logs
                              else tr("Undo cannot put them back; restore them from the trash."))
        if problems:
            from .dialogs import ResultsDialog
            ResultsDialog("Move to the trash", outcome, [(name, tr("Not moved"), reason) for name, reason in problems], self).exec()
        elif moved:
            self.toast(outcome)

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
        # With nothing selected the window opens empty and takes files dropped on it or chosen in it.
        selected = self.target_items()
        dialog = BatchRenameDialog(selected, self.items, self.subtitle_options(), self.subtitles.isChecked(), self, self.settings)
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            plan, library_root = list(dialog.plan), dialog.library_root
        finally:
            # Each window holds its own QML engine; one left behind would stay in memory until MediaFlo quits.
            dialog.deleteLater()
        if accepted:
            self.rename_files(plan, library_root=library_root)

    def launch_renameflo(self):
        """Open RenameFlo, the batch rename window, as an app of its own: empty, taking dropped files, with MediaFlo kept in
        the system tray. A window already open is brought forward."""
        from . import plugin_apps

        existing = getattr(self, "renameflo_dialog", None)
        if existing is not None and shiboken6.isValid(existing) and existing.isVisible():
            existing.showNormal()
            existing.raise_()
            existing.activateWindow()
            return True
        self.save_current()
        self.keep_running_for(plugin_apps.renameflo())
        dialog = BatchRenameDialog([], self.items, self.subtitle_options(), self.subtitles.isChecked(), self, self.settings, app=True)
        self.renameflo_dialog = dialog
        dialog.finished.connect(lambda result, dialog=dialog: self.renameflo_closed(dialog, result))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        if sys.platform == "win32":
            from . import windows_identity

            tool = plugin_apps.renameflo()
            try:
                icon = plugin_apps.save_icon(tool, ".ico")
                windows_identity.set_window(dialog.winId(), windows_identity.app_id(tool), tool.name,
                                            subprocess.list2cmdline(plugin_apps.app_command(tool)), str(icon) if icon else "")
            except OSError:
                pass
        return True

    def renameflo_closed(self, dialog, result):
        plan, library_root = list(dialog.plan), dialog.library_root
        if getattr(self, "renameflo_dialog", None) is dialog:
            self.renameflo_dialog = None
        dialog.deleteLater()
        if result == QDialog.DialogCode.Accepted and plan:
            self.rename_files(plan, library_root=library_root)
        # Closing the last window quits MediaFlo unless it is kept running in the tray.
        if not self.isVisible() and (self.tray is None or not tray.keeps_running(self.settings)):
            QTimer.singleShot(0, self, self.quit_from_tray)

    def rename_in_list(self, row, text):
        """A name double-clicked in the file list was changed to `text`. A file not matched yet is renamed now, with
        its subtitles when they are renamed with videos, and its search is read again from the new name; a matched
        file gets `text` as the name it will have when applied. The file's ending, such as .mkv, is kept."""
        if not 0 <= row < len(self.items):
            return
        item = self.items[row]
        if self.jobs.locked(item):
            self.toast(tr("{v0} is being written. Rename it once that is done.").format(v0=item.path.name), "warning")
            return
        self.save_current()
        options = self.subtitle_options()
        ending = name_ending(item, options)
        text = text.strip()
        stem = text[:-len(ending)] if ending and text.casefold().endswith(ending.casefold()) else text
        if not stem.strip():
            return
        if item.matched:
            name = stem + ending
            if name == item.filename:
                return
            if stem != safe_component(stem):
                self.toast(tr("A filename can't have unsupported characters, or start or end with a space or dot."), "bad", 10_000)
                return
            item.filename = name
            if item is self.current:
                self.filename.setText(name)
            self.refresh()
            if item is self.current:
                self.refresh_subtitles()
            return
        if text == item.path.name or stem + ending == item.path.name:
            return
        try:
            plan = rename_plan([item], stem, 1, self.subtitles.isChecked(), options, self.items)
        except (OSError, ValueError) as error:
            self.toast(str(error), "bad", 10_000)
            return
        self.rename_files(plan)

    def rename_files(self, plan, quiet=False, library_root=""):
        """Rename the files in `plan` (batch_rename.RenameEntry) in the write queue, recorded for Undo. A `quiet`
        rename, asked for from another computer, keeps its results for that computer instead of showing them here."""
        plan = order_plan(plan)

        def rename_all(control):
            done = []
            index = 0
            while index < len(plan):
                if control.cancelled:
                    break
                entry = plan[index]
                # Files whose new names are each other's old ones are renamed all at once, or not at all.
                members = [entry]
                while entry.group and index + len(members) < len(plan) and plan[index + len(members)].group == entry.group:
                    members.append(plan[index + len(members)])
                control.report(index, len(plan))
                control.describe(file=entry.item.path.name, index=index, count=len(plan))
                before = [(member, member.item.path, guess(member.item.path)) for member in members]
                try:
                    if entry.group:
                        rename_together(members)
                        done.extend((member, old_path, old_guess, [], None) for member, old_path, old_guess in before)
                    else:
                        done.append((entry, before[0][1], before[0][2], rename_entry(entry), None))
                except OSError as error:
                    done.append((entry, before[0][1], before[0][2], [], str(error)))
                    break
                index += len(members)
            control.report(len(plan), len(plan))
            return done

        self.run_job(plural(len(plan), "Rename {v0} file", "Rename {v0} files").format(v0=len(plan)), [entry.item for entry in plan],
                     rename_all, lambda done, cancelled: self.renamed(plan, done, cancelled, quiet, library_root))

    def renamed(self, plan, done, cancelled, quiet=False, library_root=""):
        rows = []
        rename_logs = []
        grouped = {}
        completed = 0
        # Files added to the batch rename window by dropping them are not in the list; the list is left as it is for them.
        queued = {id(item) for item in self.items}
        for entry, old_path, old_guess, warnings, error in done:
            item = entry.item
            in_queue = id(item) in queued
            if error is not None:
                rows.append((old_path.name, tr("Failed"), error))
                rows.extend((later.item.path.name, tr("Not renamed"), tr("Stopped after an earlier failure")) for later in plan[len(done):])
                break
            completed += 1
            moves = ([(str(old_path), str(entry.target))] if old_path != entry.target else []) + [(str(old), str(new)) for old, new in entry.subtitles]
            # Labels chosen in the batch rename stay on the file, so applying it later keeps them; Undo puts the old ones back.
            before_labels = {}
            if entry.labels is not None and in_queue:
                proposed = self.proposal(item)
                item.labels = tuple(entry.labels)
                before_labels = {str(old_path): list(entry.labels_before)}
                # A matched file's proposed name follows its labels, as when they are chosen in the labels menu, unless it was typed.
                if item.matched and proposed is not None and item.filename == proposed and self.proposal(item) is not None:
                    item.filename = self.proposal(item)
            if entry.group and entry.group in grouped:
                # Files renamed together are undone together, as one record.
                grouped[entry.group]["renames"].extend(moves)
                grouped[entry.group].setdefault("created_folders", []).extend(str(path) for path in entry.made)
                grouped[entry.group].setdefault("labels", {}).update(before_labels)
                if in_queue:
                    grouped[entry.group].pop("outside_queue", None)
            else:
                rename_logs.append({"original": str(old_path), "current": str(entry.target), "renames": moves, "created": [],
                                    "tags": None, "had_artwork": False, "artwork": None, **({"together": True} if entry.group else {}),
                                    **({"labels": before_labels} if before_labels else {}),
                                    **({} if in_queue else {"outside_queue": True}),
                                    **({"created_folders": [str(path) for path in entry.made]} if entry.made else {})})
                if entry.group:
                    grouped[entry.group] = rename_logs[-1]
            rows.append((old_path.name, tr("Renamed with warning") if warnings else tr("Renamed"), "\n".join(warnings) or entry.target.name))
            if not in_queue:
                continue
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
        if library_root and completed:
            # Files moved into the save location join the library index without reading it again, as applying does.
            library.record_applied(library_root, [entry.target for entry, _, _, _, error in done if error is None
                                                  and Path(library_root) in entry.target.parents])
        if rename_logs:
            self.history.record(plural(len(rename_logs), "Renamed {v0} file", "Renamed {v0} files").format(v0=len(rename_logs)), rename_logs)
        summary = tr("Renamed {v0} of {v1} files.").format(v0=completed, v1=len(plan))
        if quiet:
            self.remote_work.renamed = {"summary": summary, "ok": completed == len(plan),
                                   "rows": [{"name": name, "outcome": outcome, "detail": detail} for name, outcome, detail in rows]}
            self.toast(summary, "good" if completed == len(plan) else "warning")
        elif any(outcome != tr("Renamed") for _, outcome, _ in rows):
            self.show_results("Batch rename results", summary, rows)
        else:
            self.toast(summary)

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
            QMessageBox.information(None, tr("Nothing selected"), tr("Select the files you want to apply."))
            return
        plugin, target = self.upload_target()
        if self.uploading() and not target["ready"]:
            QMessageBox.information(None, tr("Set up {v0}").format(v0=plugin.name), tr(
                "{v0} is chosen to upload applied files, but it is not set up yet. Set it up, or choose This computer beside "
                "the Upload to switch.").format(v0=plugin.name))
            self.open_plugin(plugin)
            return
        destination, layout = self.output_location()
        sidecar = self.sidecar.isChecked()
        confirmed = self.confirm_apply(selected, sidecar, destination, layout)
        if confirmed is None:
            return
        replacing, trash_replaced = confirmed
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
                    None, tr("Overwrite artwork?"), "These artwork sidecars may be overwritten:\n\n" + "\n".join(overwritten) + "\n\nContinue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        self.start_apply(selected, replacing, trash_replaced)

    def start_apply(self, selected, replacing, trash_replaced, quiet=False):
        """Queue writing `selected`, once the person has agreed to it, or another computer asked for files that
        replace nothing. `replacing` is {id(item): the existing files it may replace}. A `quiet` apply, asked for from
        another computer, tells how it went in a note rather than a window."""
        destination, layout = self.output_location()
        sidecar = self.sidecar.isChecked()
        subtitles = self.subtitles.isChecked()
        subtitle_options = self.subtitle_options()
        write_nfo_files = appsettings.writes_nfo(self.settings)
        embed = appsettings.embeds(self.settings)
        strip = appsettings.strips_embedded(self.settings)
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

        uploader, upload_problem = self.prepare_upload()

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
                                          backup_folder, replacing.get(id(item), ()), transfer_reporter(control, **where), fast_start,
                                          trash_replaced, embed, strip)
                    if cleaning:
                        warnings += clean_applied(item.undo_log, subtitle_paths.get(id(item), []), *cleanup)
                    outcomes.append((item, None, warnings))
                except Exception as error:
                    item.status = "Failed: " + error_text(error)
                    outcomes.append((item, error_text(error), []))
            applied = [item for item, error, _ in outcomes if error is None and not sidecar_kind(item.path)]
            if queued_posters:
                written, poster_warnings = write_queued_poster_sets(applied, layout, queued_posters)
                written_posters.extend(written)
                outcomes = [(item, error, warnings + poster_warnings.get(id(item), [])) for item, error, warnings in outcomes]
            if (write_posters or art_kinds) and not control.cancelled:
                art_warnings = write_server_artwork(applied, layout, keys, languages, choices, write_posters, art_kinds, art_names)
                outcomes = [(item, error, warnings + art_warnings.get(id(item), [])) for item, error, warnings in outcomes]
            if upload_problem:
                outcomes = [(item, error, warnings + ([upload_problem] if error is None else [])) for item, error, warnings in outcomes]
            elif uploader is not None and not control.cancelled:
                plugin, module, options, prompts = uploader
                done = [(index, item) for index, (item, error, _) in enumerate(outcomes) if error is None and item.undo_log]
                host = plugin_upload.UploadHost(plugin, upload_reporter(control, plugin.name), control.cancel_event, prompts,
                                                background=True)
                staged = not self.settings.value("output/directory", "", type=str)
                found = plugin_upload.upload_applied(plugin, module, options, [item.undo_log for _, item in done], destination, host,
                                                     always_remove=staged)
                for (index, item), warnings in zip(done, found):
                    if warnings:
                        outcomes[index] = (item, None, outcomes[index][2] + warnings)
                        item.status = "Done with warning"
            control.report(len(selected), len(selected))
            return outcomes

        self.run_job(plural(len(selected), "Apply {v0} file", "Apply {v0} files").format(v0=len(selected)), selected, apply_all,
                     lambda outcomes, cancelled: self.applied(selected, outcomes, cancelled, written_posters, quiet))

    def prepare_upload(self):
        """(plugin, module, options, prompts) for the plugin chosen to upload applied files, or None, and the problem
        that stops it from loading, if any."""
        if not self.settings.value(plugin_upload.SETTING, "", type=str) or not self.move_files.isChecked():
            return None, ""
        plugin = plugin_upload.selected_plugin(self.settings, getattr(self, "plugins", []))
        if plugin is None:
            return None, tr("Not uploaded: the upload plugin chosen in Settings → Saving files is not available.")
        try:
            options = plugin_upload.selected_options(self.settings, plugin)
            module = plugin_upload.load_upload(plugin)
        except (OSError, ValueError, RuntimeError) as error:
            return None, tr("Not uploaded: {v0}").format(v0=error)
        self.upload_prompts = plugin_upload.Prompts(dialog_parent(self))
        return (plugin, module, options, self.upload_prompts), ""

    def planned_steps(self, item, plan, layout, nfo, posters_on, art_kinds):
        """What applying `plan` does to one file, as Review changes lists it: core.apply_steps(), then the images
        saved for media servers beside it."""
        steps = apply_steps(item, plan, nfo)
        planned = planned_artwork(replace(item, path=plan.target), layout, posters_on, art_kinds, self.poster_choices,
                                  self.art_unavailable, appsettings.art_names(self.settings))
        steps += [("server_art_replace", tr("Replace the existing {v0} with the image you chose").format(v0=filename), 0)
                  if replaced else ("server_art", tr("Save {v0} for media servers").format(v0=filename), 0)
                  for _, filename, replaced in planned]
        queued = self.queued_poster_sets.get(poster_set_key(item))
        if queued and not sidecar_kind(item.path):
            for target, data, _type in queued["images"]:
                size = QImage.fromData(data).size()
                steps.append(("server_art", tr("Save the {v0} from ThePosterDB ({v1} × {v2} px)").format(
                    v0=queued_poster_name(target), v1=size.width(), v2=size.height()), 0))
        return steps

    def confirm_apply(self, selected, sidecar, destination, layout):
        """Show what applying will do to each selected file, and ask again before replacing files already at the
        destination. Returns None if the user does not go ahead, or else ({id(item): the existing files it may replace},
        whether those go to the trash). Settings → Saving files chooses the trash; Review changes can change it for this
        apply only."""
        peers = [replace(item, values=item.values.copy()) for item in self.items]
        nfo = appsettings.writes_nfo(self.settings)
        posters_on, art_kinds = appsettings.poster_kinds(self.settings), appsettings.art_kinds(self.settings)
        # Nothing changes until Apply is chosen, so the files' folders are listed once for all of them.
        listings = {}
        replacing = {}

        def plan_rows(trash):
            rows, claimed = [], set()
            replacing.clear()
            for item in selected:
                try:
                    plan = plan_apply(item, sidecar, self.subtitles.isChecked(), self.subtitle_options(), peers, destination, layout,
                                      listings, replace=True, fast_start=appsettings.keep_fast_start(self.settings),
                                      embed=appsettings.embeds(self.settings),
                                      strip=appsettings.strips_embedded(self.settings))
                    plan.trash = trash
                    # Two selected files going to one place would otherwise have the second replace the first.
                    keys = {path_key(path) for path in [plan.target, *(new for _, new in plan.subtitle_moves)]}
                    if keys & claimed:
                        raise FileExistsError(tr("Another selected file goes to the same place: {v0}").format(v0=plan.target.name))
                    claimed |= keys
                    steps = self.planned_steps(item, plan, layout, nfo, posters_on, art_kinds)
                    rows.append((item.path.name, steps, "", plan.target))
                    if plan.replaces:
                        replacing[id(item)] = tuple(plan.replaces)
                except (OSError, ValueError) as error:
                    rows.append((item.path.name, [], str(error), None))
            return rows

        trash = appsettings.trash_replaced(self.settings)
        rows = plan_rows(trash)
        location = tr("Save location: {v0}").format(v0=destination) if destination else tr("Save location: original folders")
        plugin, target = self.upload_target()
        if destination and plugin is not None:
            location = tr("⇪ Upload to {v0} server: {v1} (through {v2})").format(v0=target["kind"], v1=target["label"], v2=plugin.name)
            location += "\n" + (tr("Written first to {v0}").format(v0=destination) if self.settings.value("output/directory", "", type=str)
                                 else tr("Written first to a temporary folder, removed once uploaded"))
        for kind, template in ((tr("Movies"), layout.movie if layout else ""), (tr("TV"), layout.tv if layout else "")):
            if template.strip():
                location += "\n" + tr("{v0} go into {v1}").format(v0=kind, v1=template.strip())
        server = mediaserver.load_settings(self.settings)
        if server["kind"]:
            location += "\n" + (tr("Then {v0} at {v1} is asked to scan, refresh, and analyze these files")
                                 if server["metadata"] and server["analyze"] and server["kind"] == "plex"
                                 else tr("Then {v0} at {v1} is asked to scan and refresh these files") if server["metadata"]
                                 else tr("Then {v0} at {v1} is asked to scan and analyze these files")
                                 if server["analyze"] and server["kind"] == "plex"
                                 else tr("Then {v0} at {v1} is asked to refresh these files")).format(
                v0=mediaserver.KINDS[server["kind"]], v1=server["url"] or tr("no address"))
        dialog = ApplyPreviewDialog(rows, location, self, trash=trash, rebuild=plan_rows)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        trash = dialog.trash
        if replacing and not self.confirm_replacing(replacing, trash):
            return None
        return replacing, trash

    def confirm_replacing(self, replacing, trash=False):
        """Ask once more before files already at the destination are replaced: deleted for good, unless `trash` sends
        them to the trash."""
        paths = [str(path) for paths in replacing.values() for path in paths]
        shown = paths[:12] + ([tr("…and {v0} more").format(v0=len(paths) - 12)] if len(paths) > 12 else [])
        if trash:
            box = QMessageBox(QMessageBox.Icon.Question, tr("Replace existing files?"), plural(
                len(paths), "{v0} file already at the destination will be moved to the trash and replaced.",
                "{v0} files already at the destination will be moved to the trash and replaced.").format(v0=len(paths)), parent=dialog_parent(self))
            box.setInformativeText(tr("You can restore them from the trash. Undo does not bring them back."))
            label = tr("Move to trash and replace")
        else:
            box = QMessageBox(QMessageBox.Icon.Warning, tr("Permanently replace existing files?"), plural(
                len(paths), "{v0} file already at the destination will be permanently deleted and replaced.",
                "{v0} files already at the destination will be permanently deleted and replaced.").format(v0=len(paths)), parent=dialog_parent(self))
            box.setInformativeText(tr("This cannot be undone. The deleted files do not go to the trash, and Undo cannot bring them back."))
            label = tr("Delete and replace permanently")
        if len(paths) > 12:
            box.setDetailedText("\n".join(paths))
        box.setText(box.text() + "\n\n" + "\n".join(shown))
        replace_button = box.addButton(label, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is replace_button

    def undo_changes(self):
        if self.busy:
            return
        if self.jobs.active:
            QMessageBox.information(None, tr("Undo"), tr("Undo is available once the write queue is empty."))
            return
        batches = self.history.batches()
        if not batches:
            QMessageBox.information(None, tr("Undo"), tr("There is nothing to undo."))
            return
        dialog = UndoDialog(batches, self, blocked_by(batches))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        batch = next(batch for batch in batches if batch["id"] == dialog.selected_id)
        blockers = self.history.blockers(batch["id"])
        if blockers:
            QMessageBox.warning(None, tr("Undo changes"), tr("“{v0}” from {v1} changed some of the same files. Undo the newer changes first.").format(
                v0=blockers[-1]["description"], v1=blockers[-1]["time"].replace("T", " ")))
            return
        uploaded = sorted({entry["uploaded"] for entry in batch["entries"] if entry.get("uploaded")})
        question = tr("Undo “{v0}” from {v1}? Names and tags are put back as they were.").format(
            v0=batch["description"], v1=batch["time"].replace("T", " "))
        if uploaded:
            question += "\n\n" + tr("Copies uploaded to {v0} stay there. Undo changes only the files on this computer.").format(v0=", ".join(uploaded))
        if QMessageBox.question(None, tr("Undo changes"), question,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        # A file renamed from the batch rename window without being in the list is put back without joining it.
        originals = [entry["original"] for entry in batch["entries"] if not entry.get("outside_queue")]
        # Files read again after the undo get back the labels they had before a batch rename gave them others.
        for entry in batch["entries"]:
            for path, labels in (entry.get("labels") or {}).items():
                self.restored_labels[str(Path(path).absolute())] = tuple(labels)
        description, problems = self.history.undo(batch["id"])
        if originals:
            self.add_paths(originals)
        if problems:
            QMessageBox.warning(None, tr("Undo finished with problems"), "\n".join(problems))
        else:
            self.toast(tr("Undid “{v0}”.").format(v0=description))

    def applied(self, selected, outcomes, cancelled=False, written_posters=(), quiet=False):
        for key in written_posters:
            self.queued_poster_sets.pop(key, None)
        # Files whose local copies were removed after they were uploaded have nothing left here to undo or list.
        uploaded_away = {id(item) for item in selected if (item.undo_log or {}).get("local_removed")}
        logs = [item.undo_log for item in selected if item.status in {"Done", "Done with warning"} and item.undo_log
                and id(item) not in uploaded_away]
        if logs:
            self.history.record(plural(len(logs), "Applied {v0} file", "Applied {v0} files").format(v0=len(logs)), logs)
            # The files just moved into the save location join the library index without reading it again.
            destination, _layout = self.output_location()
            library.record_applied(destination, [item.path for item in selected if item.status in {"Done", "Done with warning"}
                                                 and id(item) not in uploaded_away])
            self.refresh_media_server([item.path for item in selected if item.status in {"Done", "Done with warning"}
                                       and id(item) not in uploaded_away])
            self.broadcast_plugin_event("filesApplied", plugin_events.files_event(
                [plugin_events.safe_file_details(item, item.undo_log.get("original"), item.path) for item in selected
                 if item.status in {"Done", "Done with warning"} and item.undo_log], "window"))
        for item in selected:
            if item.status in {"Done", "Done with warning"}:
                self.item_baselines[id(item)] = self.item_state(item)
        removed = self.remove_finished(selected, uploaded_away) if self.settings.value("queue/remove_finished", True, type=bool) \
            else self.remove_finished([], uploaded_away)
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
        if rows and not quiet:
            self.show_results("Apply results", summary, rows)
        else:
            self.toast(summary, "warning" if cancelled or rows else "good")

    def refresh_media_server(self, paths):
        """Ask the media server chosen in Settings → Saving files to look at the files just applied, in the background;
        the status bar says how it went."""
        config = mediaserver.load_settings(self.settings)
        if not config["kind"] or not paths or not self.settings.value("mediaserver/refresh", True, type=bool):
            return
        from .workers import Worker
        paths = [str(path) for path in paths]
        worker = Worker(lambda: mediaserver.refresh(config, paths))
        worker.signals.finished.connect(lambda outcome: outcome[0] and self.toast(outcome[0], "good" if outcome[1] else "warning", 10_000))
        worker.start(self.pool)
        self.media_server_worker = worker

    def remove_finished(self, items, gone=()):
        """Take files that were applied without problems out of the list, and those in `gone`, whose local copies no
        longer exist. Returns how many were removed."""
        finished = {id(item) for item in items if item.status == "Done"} | set(gone)
        if not finished:
            return 0
        if self.current is not None and id(self.current) in finished:
            self.current = None
        self.items = [item for item in self.items if id(item) not in finished]
        self.queue_order = [item for item in self.queue_order if id(item) not in finished]
        for key in finished:
            self.item_baselines.pop(key, None)
        return len(finished)

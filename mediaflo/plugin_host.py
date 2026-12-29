"""The plugin host API: what a plugin's QML window can call on MediaFlo as `transcoder`, and what it is told.

TranscoderDialog, in transcode.py, is the window every plugin opens in; it takes these from PluginHostApi, beside its
own transcoding. Grouped here so the contract plugins build on is in one place: their secrets and preferred metadata
source, Remote control (setRemote), files from other plugins and folders, actions and queries run by their Python
adapters, messages, the app launcher, and update offers. See docs/plugins.md for what each does.
"""

import concurrent.futures
import json
import os
import sys
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QSettings, QTimer, QUrl, Slot
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuick import QQuickItem
from PySide6.QtWidgets import QApplication

from . import appsettings, automation, keystore, pickers, plugin_apps, plugin_badges, plugin_events, plugin_idle, plugin_upload, plugin_watch, remote
from .i18n import tr
from .plugins import plugins_isolated
from .quick import QML_DIR
from .taskbar_progress import BUSY as TASKBAR_BUSY, TaskbarProgress
from .workers import Worker

MESSAGE_LEVELS = ("info", "good", "warning", "bad")

SIDECAR_SUFFIXES = frozenset((".srt", ".ass", ".ssa", ".vtt"))


def sidecar_name(stem, path):
    """`path`'s subtitle name moved to `stem`, keeping its language and flags: Movie.en.cc.srt is Film.en.cc.srt."""
    from .core import split_subtitle_name

    tags = split_subtitle_name(path.name)[1]
    return f"{stem}{'.' + tags if tags else ''}{path.suffix.lower()}"


def plain_details(details):
    """`details` as plain JSON values, {} when there are none, or None when they aren't plain or are too big."""
    if not details:
        return {}
    try:
        text = json.dumps(details)
    except (TypeError, ValueError):
        return None
    return json.loads(text) if isinstance(details, dict) and len(text) <= 65536 else None


@lru_cache(maxsize=1)
def owns_source(plugin, identifier):
    """Whether the metadata source `identifier` is one `plugin` offers: its own ID, or "<plugin>.<key>"."""
    return plugin.metadata is not None and (identifier == plugin.identifier or identifier.startswith(plugin.identifier + "."))


def metadata_state(plugin, settings):
    """What a plugin window is told about its metadata sources: whether one of them is MediaFlo's preferred source,
    which one, and each source it offers as {"id", "key", "name"}."""
    from . import plugin_metadata

    preferred = appsettings.metadata_source(settings)
    offered = [{"id": found.identifier, "key": found.key, "name": found.name} for found in plugin_metadata.plugin_sources(plugin.identifier)]
    owned = owns_source(plugin, preferred)
    return {"preferredSource": owned, "preferredSourceKey": preferred.partition(".")[2] if owned else "", "metadataSources": offered}


class PluginHostApi:
    """The `transcoder` methods a plugin window calls, for TranscoderDialog. They use its state, settings, and plugin."""

    def set_destination_name(self, name):
        self.set_state(destinationName=name)

    @Slot("QVariantMap", result=bool)
    def saveDestinationOptions(self, options):
        if self.state["busy"]:
            return False
        self.settings.setValue(self.destination_options_key, dict(options))
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.set_state(status=tr("Could not save destination settings."), statusLevel="error")
            return False
        self.set_state(destinationOptions=dict(options), status=tr("Destination settings saved."), statusLevel="ready")
        return True

    def set_upload_selected(self, identifier):
        self.set_state(uploadSelected=self.plugin.upload is not None and identifier == self.plugin.identifier,
                       uploadTarget=self.settings.value(plugin_upload.TARGET_SETTING, "", type=str))

    @Slot(bool, result=bool)
    def setPreferredSource(self, preferred):
        """Make this plugin's metadata source MediaFlo's preferred one, searched first and winning ties, or, with
        `preferred` false, hand that back to TMDB. A plugin with several SOURCES keeps whichever of its own is
        preferred, or offers its first. The user can change it again in Settings → Matching & metadata."""
        from . import plugin_metadata

        if not preferred:
            return self.preferSource("")
        plugin_metadata.sync(self.settings)
        current = self.settings.value("metadata/source", "tmdb", type=str)
        offered = plugin_metadata.plugin_sources(self.plugin.identifier)
        if any(found.identifier == current for found in offered):
            return True
        return self.prefer(offered[0]) if offered else self.cannot_supply()

    @Slot(str, result=bool)
    def preferSource(self, key):
        """Make the source under `key` in this plugin's SOURCES MediaFlo's preferred one, or with "" hand the
        preference back to TMDB if one of this plugin's sources has it."""
        from . import plugin_metadata

        if self.plugin.metadata is None:
            return False
        current = self.settings.value("metadata/source", "tmdb", type=str)
        if key == "":
            if owns_source(self.plugin, current):
                self.settings.setValue("metadata/source", "tmdb")
        else:
            plugin_metadata.sync(self.settings)
            found = next((found for found in plugin_metadata.plugin_sources(self.plugin.identifier) if found.key == key), None)
            return self.prefer(found) if found is not None else self.cannot_supply()
        self.set_state(**metadata_state(self.plugin, self.settings))
        return True

    def prefer(self, found):
        self.settings.setValue("metadata/source", found.identifier)
        self.set_state(**metadata_state(self.plugin, self.settings))
        return True

    def cannot_supply(self):
        self.set_state(status=tr("{v0} cannot supply metadata until it loads without errors.").format(v0=self.plugin.name), statusLevel="error")
        return False

    @Slot("QVariantMap", result=bool)
    def setFlow(self, flow):
        """Say what the plugin does and where its files come from and go, for AutomationFlo, replacing its manifest's
        "flow": {does, how, inputs, outputs} (see flow.py and docs/plugins.md). MediaFlo keeps it for while the window is
        closed. False when it isn't a flow."""
        from . import flow as automation_flow
        saved = automation_flow.save_plugin_flow(self.settings, self.plugin.identifier, dict(flow or {}))
        if saved:
            self.settings.sync()
            changed = getattr(self.owner, "flow_changed", None)
            if callable(changed):
                changed()
        return saved

    @Slot(str, str, result=bool)
    def saveSecret(self, name, value):
        """Keep a password or passphrase in the system keyring, or forget it when `value` is empty."""
        try:
            saved = keystore.save_secret(self.plugin.identifier, name, value)
        except ValueError as error:
            self.set_state(status=str(error), statusLevel="error")
            return False
        if not saved:
            self.set_state(status=tr("No system keyring is available, so the secret was not saved."), statusLevel="error")
        return saved

    @Slot(str, result=bool)
    def hasSecret(self, name):
        try:
            return bool(keystore.load_secret(self.plugin.identifier, name))
        except ValueError:
            return False

    @Slot(str)
    @Slot(str, float)
    def setActivity(self, text, progress=-1.0):
        """What the plugin is doing in the background, such as "Uploading 3 files · 42 MB/s", or "" when it is done,
        and how far along it is, from 0 to 1, or -1 when not known. While set, MediaFlo's status line and the taskbar
        show it, and quitting MediaFlo asks before it stops the work."""
        text = text.strip()[:200] if isinstance(text, str) else ""
        fraction = plugin_upload.progress_fraction(progress) if text else None
        self.set_state(pluginActivity=text, activityProgress=-1 if fraction is None else fraction)

    @Slot("QVariantMap")
    def setRemote(self, description):
        """What the plugin lets the user see and do from MediaFlo on their other computers, through Remote access:
        {summary, items, settings, actions}, as docs/plugins.md describes. Call it again whenever any of it changes."""
        self.remote_panel = remote.clean_panel(description, self.remote_image_token)

    MAX_REMOTE_IMAGES = 4000

    def remote_image_folder(self):
        """The folder of this plugin's own files, where its remote images must be (as host.data_folder gives its
        Python), not created here."""
        return appsettings.state_root() / "plugin-data" / self.plugin.identifier

    def remote_image_token(self, path):
        """The token other computers use for the image at `path`, remembered for this plugin only, or "" when the
        file is not a JPEG or PNG inside the plugin's data folder."""
        found = remote.image_file(path, self.remote_image_folder())
        if found is None:
            return ""
        token = remote.image_token(found)
        if token:
            images = self.remote_images
            images.pop(token, None)
            images[token] = str(found)
            while len(images) > self.MAX_REMOTE_IMAGES:
                del images[next(iter(images))]
        return token

    def remote_image(self, token):
        """The bytes of the image `token` stands for, or None when it is unknown or the file is gone, changed into
        something else, or no longer inside the plugin's data folder."""
        self.last_active = plugin_idle.clock()
        path = self.remote_images.get(token) if isinstance(token, str) else None
        found = remote.image_file(path, self.remote_image_folder()) if path else None
        if found is None or remote.image_token(found) != token:
            return None
        try:
            return found.read_bytes()
        except OSError:
            return None

    @Slot(int, bool, str)
    def remoteDone(self, serial, ok, message):
        """The plugin's answer to remoteRequest `serial`: whether it was done, and what to tell the other computer."""
        if serial == self.state["remoteRequest"]["serial"]:
            self.remote_reply = {"serial": serial, "ok": bool(ok), "message": message.strip()[:500] if isinstance(message, str) else ""}

    def remote_request(self, request):
        """Pass a request from another computer to the plugin, after checking it against what the plugin offers:
        {"setting": key, "value": value} or {"action": key, "paths": [...], "items": [...]}. Returns (ok, message)."""
        name = self.plugin.name
        self.last_active = plugin_idle.clock()
        panel = self.remote_panel
        if panel is None:
            return False, tr("This version of {v0} cannot be controlled from another computer. Update {v0}.").format(v0=name)
        serial = self.state["remoteRequest"]["serial"] + 1
        if "browse" in request:
            setting = next((setting for setting in panel["settings"] if setting["key"] == request["browse"]), None)
            if setting is None or setting["type"] != "folder" or not setting.get("browse") or not setting["enabled"]:
                return False, tr("{v0} cannot list folders now.").format(v0=name)
            path = request.get("path")
            if not isinstance(path, str) or len(path) > 2000:
                return False, tr("Choose a folder by its full path.")
            payload = {"serial": serial, "kind": "browse", "key": setting["key"], "value": path, "paths": [], "items": []}
            done = ""
        elif "details" in request:
            opened = request["details"]
            item = next((item for item in panel["items"] if item["id"] == opened), None) if isinstance(opened, str) else None
            if item is None or not item["opens"]:
                return False, tr("{v0} has nothing more to show about that.").format(v0=name)
            payload = {"serial": serial, "kind": "details", "key": "", "value": item["id"], "paths": [], "items": [item["id"]]}
            done = ""
        elif "setting" in request:
            setting = next((setting for setting in panel["settings"] if setting["key"] == request["setting"]), None)
            if setting is None or not setting["enabled"]:
                return False, tr("{v0} cannot change that now.").format(v0=name)
            value = remote.setting_value(setting, request.get("value"))
            if value is None:
                return False, tr("{v0} cannot be set to that.").format(v0=setting["label"])
            payload = {"serial": serial, "kind": "setting", "key": setting["key"], "value": value, "paths": [], "items": []}
            done = tr("Changed {v0}.").format(v0=setting["label"])
        else:
            details = panel.get("details")
            action = next((action for action in panel["actions"] if action["key"] == request.get("action")), None)
            shown = next((action for action in details["actions"] if action["key"] == request.get("action")), None) if details else None
            if action is None and shown is not None:
                action = {**shown, "pick": "", "extensions": [], "items": False}
            if action is None or not action["enabled"]:
                return False, tr("{v0} cannot do that now.").format(v0=name)
            paths = []
            if action["pick"]:
                given = request.get("paths")
                paths = [str(Path(path)) for path in given if isinstance(path, str) and path] if isinstance(given, list) else []
                wanted = Path.is_dir if action["pick"] == "folder" else Path.exists
                missing = [path for path in paths if not Path(path).is_absolute() or not wanted(Path(path))]
                if not paths or missing:
                    return False, tr("Choose what {v0} should use on this computer.").format(v0=action["label"]) if not paths \
                        else tr("{v0} is not on this computer.").format(v0=missing[0])
            items = []
            if shown is not None:
                known = {details["id"]} | {row["id"] for section in details["sections"] for row in section["rows"]}
                given = request.get("items")
                items = [item for item in given if item in known] if isinstance(given, list) else []
                if action["items"]:
                    known = {item["id"] for item in panel["items"]}
                    items += [item for item in given if item in known and item not in items] if isinstance(given, list) else []
            if action["items"]:
                known = {item["id"] for item in panel["items"]}
                given = request.get("items")
                items = [item for item in given if item in known] if isinstance(given, list) else []
                if not items:
                    return False, tr("Choose the files for {v0} first.").format(v0=action["label"])
            payload = {"serial": serial, "kind": "action", "key": action["key"], "value": None, "paths": paths, "items": items}
            done = tr("Sent “{v0}” to {v1}.").format(v0=action["label"], v1=name)
        self.remote_reply = None
        # Nobody may be at this computer: MediaFlo's own questions, such as Clear queue's, are taken as answered, since
        # the other computer asked with the action's `confirm`.
        self.remote_handling = True
        try:
            self.set_state(remoteRequest=payload)
        finally:
            self.remote_handling = False
        reply = self.remote_reply
        if reply is not None and reply["serial"] == serial:
            return reply["ok"], reply["message"] or (done if reply["ok"] else tr("{v0} could not do that.").format(v0=name))
        return True, done

    def activity_fraction(self):
        """How far along the plugin's own work is, from 0 to 1; taskbar_progress.BUSY when it is working but cannot
        say; None when it is idle. Its encodes first, then what it reported with setActivity, then its background
        transfers."""
        state = self.state
        if state.get("busy"):
            progress, total = state.get("progress", -1), state.get("batchTotal", 0)
            if progress < 0 and not state.get("paused"):
                return TASKBAR_BUSY
            value = max(0, progress) / 100
            return (state.get("batchIndex", 1) - 1 + value) / total if total else value
        if state.get("pluginActivity"):
            fraction = state.get("activityProgress", -1)
            return fraction if fraction >= 0 else TASKBAR_BUSY
        if self.plugin.identifier in plugin_upload.background_activity():
            return plugin_upload.background_progress().get(self.plugin.identifier, TASKBAR_BUSY)
        return None

    @Slot(str, str, result=str)
    def chooseFile(self, title, start):
        """A file the user picks, such as an SSH key, or "" when they cancel. `start` is a folder or file to begin in;
        "~" means the home folder."""
        start = os.path.expanduser(start or "~")
        return pickers.file(title.strip()[:100] or tr("Choose a file"), start) or ""

    @Slot(bool, result=str)
    def defaultFolder(self, ask):
        """MediaFlo's default folder, the one Settings scans on start, such as for files a plugin downloads. When none
        is set, or it is gone, and `ask` is true, the user picks one, which then becomes that folder. "" when there is
        none."""
        folder = self.settings.value("session/scan_folder", "", type=str).strip()
        if folder and Path(folder).is_dir():
            return folder
        if not ask:
            return ""
        chosen = pickers.folder(tr("Choose MediaFlo's default folder"), str(Path.home()))
        if not chosen:
            return ""
        self.settings.setValue("session/scan_folder", chosen)
        self.settings.sync()
        self.set_state(status=tr("{v0} is now MediaFlo's default folder, scanned each time MediaFlo opens. Change it in "
                                 "Settings → File queue.").format(v0=chosen), statusLevel="ready")
        return chosen

    @Slot(result=str)
    def automationFolder(self):
        """The first folder Automation watches and applies files from, or "" when Automation is off or watches none.
        Files a plugin puts there are applied, and uploaded, without anyone adding them."""
        chosen = automation.options(self.settings)
        if not chosen.enabled:
            return ""
        return next((folder for folder in chosen.folders if Path(folder).is_dir()), "")

    @Slot(str, str, result=str)
    def chooseFolder(self, title, start):
        """Pick a folder, starting in `start` when it exists; "" when cancelled."""
        return pickers.folder(title or tr("Choose a folder"), start if start and Path(start).is_dir() else self._input_start()) or ""

    @Slot("QVariantMap", result=str)
    def setInputWatch(self, options):
        """Save the plugin's watch folder: {enabled, folder, minMinutes}. With each Automation look, videos that
        have finished arriving there are added to the queue and reported in state.watchedInputs. Returns "" when
        saved, else why not; a folder Automation watches, or the save location, cannot be watched."""
        current = plugin_watch.load(self.settings, self.plugin.identifier)
        watch = {**current, **{key: options[key] for key in ("enabled", "folder", "minMinutes") if key in options}}
        try:
            watch["minMinutes"] = max(0, int(watch["minMinutes"]))
        except (TypeError, ValueError):
            return tr("The least length must be a number of minutes.")
        watch["enabled"] = watch["enabled"] is True
        watch["folder"] = str(watch["folder"] or "")
        if watch["enabled"] or watch["folder"]:
            problem = plugin_watch.folder_problem(watch["folder"], automation.options(self.settings),
                                                  self.settings.value("output/directory", "", type=str).strip())
            if problem:
                return problem
        self.settings.setValue(plugin_watch.setting_key(self.plugin.identifier), watch)
        self.settings.sync()
        self.set_state(inputWatch=watch)
        return ""

    def _taskbar(self):
        """The window's own taskbar progress: its own button on Windows, and its own app launcher entry on Linux once
        it is added as an app. Elsewhere MediaFlo's progress shows the plugin's work."""
        if sys.platform == "win32":
            return TaskbarProgress(self)
        if self.plugin.app and plugin_apps.supported() and plugin_apps.added(self.plugin):
            return TaskbarProgress(self, desktop=plugin_apps.entry_path(self.plugin).stem)
        return None

    def _app_state(self):
        return {"supported": self.plugin.app and plugin_apps.supported(),
                "added": self.plugin.app and plugin_apps.supported() and plugin_apps.added(self.plugin)}

    def refresh_app(self):
        self.set_state(app=self._app_state())
        if sys.platform != "win32":
            if self.taskbar is not None:
                self.taskbar.update(None)
                self.changed.disconnect(self.update_taskbar)
            self.taskbar = self._taskbar()
            if self.taskbar is not None:
                self.changed.connect(self.update_taskbar)
                self.update_taskbar(force=True)

    @Slot(bool, result=str)
    def setAppLauncher(self, on):
        """Add the plugin to the app launcher, so it opens on its own with MediaFlo in the system tray, or remove it.
        Needs "app": true in plugin.json. Returns "" when done, else why not; state.app says whether it is added."""
        if not self.plugin.app:
            return tr("{v0} cannot be opened as an app.").format(v0=self.plugin.name)
        change = getattr(self.owner, "set_plugin_app", None)
        if callable(change):
            problem = change(self.plugin, bool(on))
        else:
            try:
                plugin_apps.set_added(self.plugin, bool(on))
                problem = ""
            except OSError as error:
                problem = str(error)
        self.refresh_app()
        return problem

    @Slot("QVariantList", result=int)
    def badgeFiles(self, paths):
        """Show the plugin's badge beside these files in MediaFlo's file list, for files the plugin made itself. Files
        the plugin's encodes finish get the badge without this. Needs a badge in plugin.json; returns how many files
        were marked."""
        if not self.plugin.badge:
            return 0
        try:
            return plugin_badges.mark([path for path in paths if isinstance(path, str)], self.plugin.identifier)
        except OSError:
            return 0

    def receive_watched(self, paths, minimum_seconds=0):
        """Scan videos from the plugin's watch folder into the queue, keeping those at least `minimum_seconds` long.
        False when the window is busy with something other than encoding, so they are offered again later."""
        if not paths or self.scan is not None or (self.state["busy"] and not self.state["encoding"]):
            return False
        self.watch_scan = max(0, minimum_seconds)
        self._scan([str(path) for path in paths])
        if self.scan is None:
            self.watch_scan = None
        return self.scan is not None

    @Slot("QVariantList", result=bool)
    def addFiles(self, paths):
        """Add files or folders on this computer to MediaFlo's file list, as dropping them on the main window does.
        False when none exist or MediaFlo is busy."""
        found = [str(path) for path in paths if isinstance(path, str) and os.path.isabs(path) and os.path.exists(path)]
        add = getattr(self.owner, "add_paths", None)
        if not found or not callable(add) or getattr(self.owner, "busy", False):
            return False
        add(found)
        return True

    @Slot(result="QVariantList")
    def receivers(self):
        """The other enabled plugins that take files sent to them, as [{id, name}], for a "Send to" choice."""
        listed = getattr(self.owner, "plugin_receivers", None)
        return listed(self.plugin) if callable(listed) else []

    @Slot(str, "QVariantList", result=bool)
    @Slot(str, "QVariantList", "QVariantMap", result=bool)
    def sendFiles(self, identifier, items, details=None):
        """Send files or folders on this computer, given as file URLs or absolute paths, to the plugin `identifier`,
        which must list "receives" in its manifest. Its window opens hidden if it is closed. `details` is a small map
        of plain values the receiver gets with them, such as which video they belong to. False when the plugin doesn't
        take files, nothing given is on this computer, or `details` is not plain values of at most 64 KB. With no
        files at all, the details alone are sent, such as to say the work it was sent failed."""
        paths = self.localPaths(items)
        details = plain_details(details)
        if not paths and (items or not details):
            return False
        send = getattr(self.owner, "send_plugin_files", None)
        return details is not None and callable(send) and send(self.plugin, identifier, paths, details)

    def publish_event(self, name, details):
        """Tell every plugin window except this one `name`, such as that this plugin finished work. Never raises."""
        publish = getattr(self.owner, "broadcast_plugin_event", None)
        if callable(publish):
            try:
                publish(name, details, exclude=self)
            except Exception:
                pass

    def deliver_event(self, name, details):
        """Emit hostEvent to this window's QML on the next turn of the event loop, if its manifest asks for `name`. A
        handler that fails is the plugin's problem: MediaFlo carries on."""
        if not plugin_events.wants(self.plugin, name):
            return

        def emit():
            try:
                self.hostEvent.emit(name, details)
            except Exception:
                pass

        QTimer.singleShot(0, self, emit)

    @Slot("QVariantMap", result="QVariantMap")
    @Slot(result="QVariantMap")
    def queryLibrary(self, options=None):
        """MediaFlo's index of the shows and movies in the save location, without reading the library: {"ready",
        "saveLocation", "total", "offset", "titles": [{"kind", "title", "year", "folder", "collection"}]}. `options`
        may hold "offset", "limit" (at most 500), and "kind" ("movie" or "show"). When MediaFlo has no index yet it
        starts reading in the background and "ready" is false: ask again later. Adapters use host.library_titles()."""
        options = options or {}
        try:
            return plugin_upload.library_titles(options.get("offset", 0), options.get("limit", 500), options.get("kind", ""))
        except Exception:
            return {"ready": False, "saveLocation": "", "total": 0, "offset": 0, "titles": []}

    @Slot(str, result=bool)
    def hasPlugin(self, identifier):
        """Whether the other plugin `identifier` is installed and on, such as to offer handing work to it."""
        installed = getattr(self.owner, "has_plugin", None)
        return identifier != self.plugin.identifier and callable(installed) and bool(installed(identifier))

    @Slot(str, result=bool)
    def openPlugin(self, identifier):
        """Open the window of the other enabled plugin `identifier`, as its button in MediaFlo's header does, such as
        to show what it made for this one. False when it isn't installed and on."""
        opener = getattr(self.owner, "open_plugin_id", None)
        return identifier != self.plugin.identifier and callable(opener) and bool(opener(identifier))

    @Slot(str, "QVariantList", result=bool)
    def addSidecars(self, source, items):
        """Put subtitle files (SRT, ASS, SSA, or WebVTT) beside the encode of `source`, a video in this window's queue,
        as files of their own, never inside it. Each is named after the encode with its own language and flags, so
        Movie.en.forced.srt beside Film.mp4 becomes Film.en.forced.srt. They are copied once the encode is published,
        or at once when it already is; sending a name again replaces the copy MediaFlo made, but never a file it didn't.
        False when no subtitle file given is on this computer or `source` is neither queued nor encoded here."""
        files = [Path(path) for path in self.localPaths(items)
                 if Path(path).suffix.lower() in SIDECAR_SUFFIXES and Path(path).is_file()]
        if not files or not isinstance(source, str) or not source:
            return False
        target = self.encoded_outputs.get(source)
        if target is not None:
            self._place_sidecars(target, files)
            return True
        if not any(row["path"] == source for row in self.state["inputs"]):
            return False
        waiting = self.waiting_sidecars.setdefault(source, {})
        for path in files:
            waiting[sidecar_name("", path)] = path
        return True

    def _place_sidecars(self, target, files):
        placed, problems = [], []
        for path in files:
            destination = target.with_name(sidecar_name(target.stem, path))
            key = os.path.normcase(str(destination))
            if destination.exists() and key not in self.placed_sidecars:
                problems.append(tr("{v0} is already there.").format(v0=destination.name))
                continue
            partial = None
            try:
                with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".mediaflo-", suffix=".part",
                                                 delete=False) as temporary:
                    partial = temporary.name
                    temporary.write(path.read_bytes())
                os.replace(partial, destination)
            except OSError as error:
                if partial is not None:
                    Path(partial).unlink(missing_ok=True)
                problems.append(tr("{v0}: {v1}").format(v0=destination.name, v1=error))
                continue
            self.placed_sidecars.add(key)
            placed.append(str(destination))
        if placed and self.plugin.badge:
            try:
                plugin_badges.mark(placed, self.plugin.identifier)
            except OSError:
                pass
        if problems:
            self.set_state(status="\n".join([tr("Some subtitles were not put beside {v0}:").format(v0=target.name)]
                                            + problems), statusLevel="warning")
        return placed

    @Slot(result=bool)
    def askToConnectPlugins(self):
        """Ask the user, in MediaFlo's own words, to let plugins send each other files. True when they are allowed,
        already or now; the plugin cannot allow it itself."""
        if not plugins_isolated(self.settings):
            return True
        ask = getattr(self.owner, "ask_connect_plugins", None)
        return bool(ask(self.plugin)) if callable(ask) else False

    @Slot(bool, result=bool)
    def setAcceptsFiles(self, accept):
        """Let other plugins send this one files, or stop them: the user's choice, which MediaFlo keeps and checks on
        every send. Only a plugin with "receives" in its manifest can accept. Returns the saved choice."""
        accept = bool(accept) and self.plugin.receives
        self.settings.setValue(f"plugins/{self.plugin.identifier}/accepts_files", accept)
        self.settings.sync()
        self.set_state(acceptsFiles=accept)
        return accept

    def receive_files(self, sender, paths, details=None):
        """Tell the plugin another plugin sent it `paths`, with the sender's `details`; it decides what to do."""
        previous = self.state["receivedFiles"]
        self.set_state(receivedFiles={"serial": previous["serial"] + 1, "from": sender.identifier,
                                      "fromName": sender.name, "paths": list(paths), "details": dict(details or {})})

    @Slot("QVariantList", result="QVariantList")
    def localPaths(self, items):
        """The files and folders on this computer among `items`, which are file URLs, such as a DropArea's
        drop.urls, or absolute paths. Others, such as web links and missing files, are left out."""
        found = []
        for item in items or []:
            if isinstance(item, QUrl):
                path = item.toLocalFile() if item.isLocalFile() else ""
            elif isinstance(item, str):
                url = QUrl(item)
                path = url.toLocalFile() if url.isLocalFile() else item
            else:
                path = ""
            if path and os.path.isabs(path) and os.path.exists(path) and path not in found:
                found.append(path)
        return found

    @Slot("QVariantList", result=bool)
    def queueFiles(self, items):
        """Add files or folders, given as file URLs or absolute paths, to this window's queue as the Add buttons do,
        for example when they are dropped on it. False when none exist or the window is busy with something other
        than encoding."""
        paths = self.localPaths(items)
        if not paths or self.scan is not None or (self.state["busy"] and not self.state["encoding"]):
            return False
        self._scan(paths)
        return self.scan is not None

    def _input_start(self):
        """Where pickers for videos open: MediaFlo's default folder, else the main window's last folder."""
        start = getattr(self.owner, "input_directory", None)
        return self.defaultFolder(False) or (start() if callable(start) else str(Path.home()))

    @Slot(str, "QVariantMap", result=bool)
    def runUploadAction(self, name, options):
        """Run the upload adapter's or worker's action(name, options, host), such as testing a connection, on a worker
        thread. Its result appears in state.uploadAction."""
        if plugin_upload.action_path(self.plugin) is None or self.upload_worker is not None:
            return False
        try:
            module = plugin_upload.load_actions(self.plugin)
            if not callable(getattr(module, "action", None)):
                raise ValueError(tr("{v0} has no actions.").format(v0=self.plugin.name))
        except ValueError as error:
            self.set_state(uploadAction={"name": name, "running": False, "ok": False, "text": str(error), "progress": -1})
            return False
        self.upload_prompts = plugin_upload.Prompts(self)
        cancelled = threading.Event()

        def report(status, fraction, _speed):
            self.upload_worker.signals.detail.emit({"status": status, "progress": -1 if fraction is None else fraction})

        host = plugin_upload.UploadHost(self.plugin, report, cancelled, self.upload_prompts, background=True)
        options = dict(options)

        def run():
            result = module.action(name, options, host)
            return "" if result is None else str(result)

        worker = self.upload_worker = Worker(run)
        worker.control.cancel_event = cancelled
        worker.signals.detail.connect(lambda detail: self.set_state(uploadAction={
            "name": name, "running": True, "ok": True, "text": detail.get("status", ""), "progress": detail.get("progress", -1)}))
        worker.signals.finished.connect(lambda text: self._upload_action_done(name, True, text))
        worker.signals.failed.connect(lambda text: self._upload_action_done(name, False, text))
        self.set_state(uploadAction={"name": name, "running": True, "ok": True, "text": "", "progress": -1})
        worker.start()
        return True

    @Slot(str, "QVariantMap", result=bool)
    def runAction(self, name, options):
        """runUploadAction() under the name a worker plugin, which uploads nothing, would look for."""
        return self.runUploadAction(name, options)

    @Slot(str, "QVariantMap", result=str)
    def queryUpload(self, name, options):
        """The answer of the upload adapter's or worker's query(name, options, host), run at once on this thread, for
        what must be quick, such as the state of transfers the plugin runs in the background or pausing one. "" when it
        has no query() or it fails."""
        if plugin_upload.action_path(self.plugin) is None:
            return ""
        try:
            query = getattr(plugin_upload.cached_upload(self.plugin), "query", None)
            if not callable(query):
                return ""
            # Away from the window, so a plugin that is slow to answer, such as listing a large folder, never freezes
            # MediaFlo; one that takes longer than QUERY_TIMEOUT is answered with "" and left to finish on its own.
            asked = plugin_upload.QUERIES.submit(query, name, dict(options), plugin_upload.UploadHost(self.plugin, background=True))
            result = asked.result(timeout=plugin_upload.QUERY_TIMEOUT)
        except concurrent.futures.TimeoutError:
            self.set_state(status=tr("{v0} did not answer in time.").format(v0=self.plugin.name), statusLevel="error")
            return ""
        except Exception as error:
            self.set_state(status=tr("{v0}: {v1}").format(v0=self.plugin.name, v1=error), statusLevel="error")
            return ""
        return "" if result is None else str(result)

    @Slot(str, "QVariantMap", result=str)
    def queryAction(self, name, options):
        return self.queryUpload(name, options)

    @Slot("QVariantList", "QVariantList", result=bool)
    @Slot("QVariantList", "QVariantList", "QVariantMap", result=bool)
    def fixSubtitles(self, paths, fixes, pictures=None):
        """Open MediaFlo's Clean up subtitles window on the SRT files in `paths`, with the fixes named in `fixes` (keys
        such as "ocr" and "spelling") ticked, or the user's usual ones when none are. `pictures` maps an SRT file to a
        pictures.json listing the pictures its subtitles were read from, shown beside each subtitle. The changes kept
        are written with Undo, as from the main window. False when there is nothing to open, MediaFlo is busy, or it
        was cancelled."""
        from .subtitle_cleanup import FIXES, name_language

        owner = self.owner
        files = [Path(str(path)) for path in paths or []]
        files = [(path, name_language(path)) for path in files if path.suffix.lower() == ".srt" and path.is_file()]
        if not files or not hasattr(owner, "clean_up_subtitles"):
            return False
        chosen = {str(key) for key in fixes or [] if str(key) in FIXES} or set(appsettings.cleanup_fixes(self.settings))
        pictures = {str(path): str(index) for path, index in (pictures or {}).items() if index}
        return bool(owner.clean_up_subtitles(chosen, files=files, pictures=pictures))

    @Slot(str, "QVariantMap", result=str)
    def queryMetadata(self, name, options):
        """The answer of the metadata adapter's query(name, options, host), run at once on this thread, for what must
        be quick, such as how full its cache is or clearing it. The host is the one its sources get. "" when it has no
        query() or it fails."""
        if self.plugin.metadata is None:
            return ""
        from . import plugin_metadata

        try:
            module = plugin_metadata.cached_metadata(self.plugin)
            query = getattr(module, "query", None)
            if not callable(query):
                return ""
            offered = plugin_metadata.plugin_sources(self.plugin.identifier) or plugin_metadata.describe_all(
                self.plugin, module, self.state.get("pluginSettings") or {})
            if not offered:
                return ""
            result = query(name, dict(options), plugin_metadata.MetadataHost(offered[0]))
        except Exception as error:
            self.set_state(status=tr("{v0}: {v1}").format(v0=self.plugin.name, v1=error), statusLevel="error")
            return ""
        return "" if result is None else str(result)

    def show_settings(self, key=""):
        """Turn the plugin's window to its settings, as AutomationFlo's Open does: a top-level `showSettings` property
        is set when the plugin has one, and configureRequested says which setting, or "settings" for none in
        particular, so a plugin can show a page of its own or the setting itself."""
        root = getattr(getattr(self, "view", None), "root", None)
        if root is not None and isinstance(root.property("showSettings"), bool):
            root.setProperty("showSettings", True)
        self.configureRequested.emit(key or "settings")

    def request_menu(self, identifier):
        """Tell the plugin's QML which of its header button menu entries opened it; serial changes on each request."""
        self.set_state(menuRequest={"id": identifier, "serial": self.state["menuRequest"]["serial"] + 1})

    @Slot()
    def cancelUploadAction(self):
        if self.upload_worker is not None:
            self.upload_worker.cancel()

    @Slot()
    def cancelAction(self):
        self.cancelUploadAction()

    def _upload_action_done(self, name, ok, text):
        self.upload_worker = None
        self.publish_event("pluginFinished", {"id": self.plugin.identifier, "name": self.plugin.name, "kind": "action",
                                              "action": name, "ok": bool(ok), "result": str(text)[:300]})
        self.set_state(uploadAction={"name": name, "running": False, "ok": ok, "text": text, "progress": -1})

    @Slot("QVariantMap", result=bool)
    def savePluginSettings(self, options):
        self.settings.setValue(self.plugin_settings_key, dict(options))
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.set_state(status=tr("Could not save plugin settings."), statusLevel="error")
            return False
        self.set_state(pluginSettings=dict(options))
        self.pluginSettingsSaved.emit()
        return True

    @Slot(str, str, result=bool)
    @Slot(str, str, bool, result=bool)
    def notify(self, title, message, sound=False):
        title, message = title.strip(), message.strip()
        if not 1 <= len(title) <= 100 or not 1 <= len(message) <= 500:
            self.set_state(status=tr("Plugin notifications need a title and message within the supported lengths."),
                           statusLevel="warning")
            return False
        notifier = getattr(self.owner, "notify_plugin", None)
        if callable(notifier):
            return bool(notifier(title, message, sound))
        if sound:
            QApplication.beep()
        self.set_state(status=f"{title}: {message}", statusLevel="ready")
        return True

    @Slot(str)
    @Slot(str, str)
    @Slot(str, str, int)
    def showMessage(self, text, level="info", milliseconds=4000):
        """Show a short note over the plugin's window, or in MediaFlo's status line while the window is hidden."""
        text = " ".join(str(text).split())[:300]
        level = level if level in MESSAGE_LEVELS else "info"
        serial = self.state["message"]["serial"] + 1
        self.set_state(message={"text": text, "level": level, "serial": serial,
                                "milliseconds": max(1500, min(int(milliseconds), 20_000))})
        if text and not self.isVisible():
            status_bar = getattr(self.owner, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(f"{self.plugin.name}: {text}", max(1500, min(int(milliseconds), 20_000)))

    @Slot()
    def offerPluginUpdate(self):
        """Offer the update the About popup shows, with the same choices as MediaFlo's own update check."""
        update = self.state.get("pluginUpdate") or {}
        offer = getattr(self.owner, "offer_plugin_updates", None)
        if update.get("version") and callable(offer):
            offer([update])

    def _add_message_toast(self, view):
        root = view.root
        if not isinstance(root, QQuickItem):
            return
        component = QQmlComponent(view.engine(), QUrl.fromLocalFile(str(QML_DIR / "plugin" / "MessageToast.qml")))
        toast = component.create(view.rootContext())
        if toast is None:
            return
        toast.setParent(root)
        toast.setParentItem(root)
        self.message_toast = toast

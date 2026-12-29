"""What this MediaFlo tells and lets another one do over remote access (see remote.py). Part of MainWindow.

Everything here runs on the main thread when a request arrives. Actions never open a window or ask a question on this
computer, as nobody may be at it: what would need asking, such as replacing a file already at the destination, is
refused with a message saying to do it here instead."""

import logging
import re
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QTimer

from . import __version__, appsettings, automation, remote, remote_files
from .automation_activity import STATES, clock
from .core import SOURCE_NAMES, artwork_sidecar_path, safe_component, fetch_candidate, path_key, plan_apply, sidecar_kind
from .artwork import rank_artwork_options
from .frames import ffmpeg_executable, grab_frame, video_info
from .posters import poster_options
from .workers import Worker
from .batch_rename import pattern_names, rename_plan, show_from_names
from .matching import gather_candidates, make_clients
from .providers import make_client
from .i18n import plural, tr
from .icons import ICONS
from .ui_helpers import display_status

logger = logging.getLogger(__name__)

# How often to look again for a Tailscale address when there was none, as Tailscale may connect after MediaFlo opens.
RETRY = 30_000
# The most files the remote state lists, so a long queue does not make each device's look every few seconds slow;
# the state says how many there are in all.
MAX_REMOTE_ITEMS = 500
PLUGIN_KEYS = ("key", "title", "detail", "busy", "value", "paused", "status", "file", "fileCount", "filePercent", "fileProgress",
               "elapsed", "left", "fps")


class RemoteWork:
    """What other computers asked this MediaFlo for that is under way or kept for them to see, by file: searches and
    their results, artwork options, Grab frame's previews and the frames being taken, the matches being reviewed, the
    last batch rename, and the posters looked up for each title. Files are known by their path, and what was kept for
    files that have left the list is forgotten (see forget_gone), so a file added later never shows another's."""

    def __init__(self):
        self.searches = {}
        self.artwork = {}
        self.frames = {}
        self.taking = set()
        self.frame_errors = {}
        self.posters = {}
        self.review = None
        self.renamed = None

    @staticmethod
    def key(item):
        return str(item.path)

    def forget_gone(self, items):
        """Forget what was kept for files no longer in `items`."""
        listed = {self.key(item) for item in items}
        for found in (self.searches, self.artwork, self.frames, self.frame_errors):
            for key in [key for key in found if key not in listed]:
                del found[key]
        self.taking &= listed


class RemoteControl:
    @property
    def remote_work(self):
        """This window's RemoteWork, made the first time it is needed."""
        work = self.__dict__.get("_remote_work")
        if work is None:
            work = self.__dict__["_remote_work"] = RemoteWork()
        return work

    def setup_remote(self, start=True):
        self.remote_server = None
        self.remote_problem = ""
        self.remote_window = None
        self.remote_retry = QTimer(self)
        self.remote_retry.setSingleShot(True)
        self.remote_retry.timeout.connect(self.update_remote_server)
        if start:
            self.update_remote_server()

    def update_remote_server(self):
        """Share this MediaFlo, or stop, as Settings → Remote access says. Only the MediaFlo that runs in the
        background shares, never one opened by tests. A problem sharing is shown in Settings, never stops MediaFlo."""
        try:
            self._update_remote_server()
            self.refresh_remote_button()
        except Exception as error:  # noqa: BLE001  Sharing is optional; MediaFlo must still open.
            logging.getLogger(__name__).exception("Could not share this MediaFlo")
            if self.remote_server is not None:
                self.remote_server.close()
            self.remote_problem = tr("Sharing could not start: {v0}").format(v0=error)

    def _update_remote_server(self):
        self.remote_retry.stop()
        if self.remote_server is None and not self.settings.value(remote.ENABLED, False, type=bool):
            # Not shared and never was: no need to read the pairing code from the keyring, which is slow to start.
            self.remote_problem = ""
            return
        chosen = remote.options(self.settings)
        if not self.automate or not chosen.sharing or not remote.clean_code(chosen.code):
            if self.remote_server is not None:
                self.remote_server.close()
            self.remote_problem = ""
            return
        if self.remote_server is None:
            self.remote_server = remote.Server(self, self)
        self.remote_server.code = chosen.code
        self.remote_server.tailscale = chosen.tailscale
        if chosen.lan:
            # The local network is answered over HTTPS, on every address, so a new network needs nothing more.
            self.remote_server.use_certificate(*remote.certificate(self.settings))
            self.remote_server.lan = True
            if self.remote_server.listening and self.remote_server.address() in ("0.0.0.0", "::") and self.remote_server.port() == chosen.port:
                return
            self.remote_server.close()
            if self.remote_server.listen("", chosen.port):
                self.remote_problem = ""
            else:
                self.remote_problem = tr("Port {v0} could not be used: {v1}").format(v0=chosen.port, v1=self.remote_server.error())
                self.remote_retry.start(RETRY)
            return
        self.remote_server.lan = False
        addresses = remote.tailscale_addresses()
        if self.remote_server.listening and self.remote_server.address() in addresses and self.remote_server.port() == chosen.port:
            return
        self.remote_server.close()
        if not addresses:
            self.remote_problem = tr("Waiting for Tailscale. Other computers can connect once it is running here.")
            self.remote_retry.start(RETRY)
            return
        if self.remote_server.listen(addresses[0], chosen.port):
            self.remote_problem = ""
        else:
            self.remote_problem = tr("Port {v0} could not be used: {v1}").format(v0=chosen.port, v1=self.remote_server.error())
            self.remote_retry.start(RETRY)

    def remote_status(self):
        """What Settings → Remote access says about sharing this MediaFlo now."""
        server = self.remote_server
        if server is not None and server.listening:
            if server.lan:
                addresses = [*(remote.tailscale_addresses() if server.tailscale else []), *remote.lan_addresses()]
                return tr("Shared at {v0} ({v1}), port {v2}.").format(v0=remote.computer_name(), v1=", ".join(addresses) or tr("no network yet"),
                                                                       v2=server.port())
            return tr("Shared at {v0} ({v1}), port {v2}.").format(v0=remote.computer_name(), v1=server.address(), v2=server.port())
        return self.remote_problem

    def remote_button_state(self):
        """The header's MediaFlo Remote button: its tooltip, and whether this MediaFlo is shared now."""
        server = getattr(self, "remote_server", None)
        shared = server is not None and server.listening
        tip = self.shell_words["remoteTip"] + " (Ctrl+Shift+R)"
        if shared:
            tip += "\n" + self.remote_status()
        return {"shared": shared, "tip": tip}

    def refresh_remote_button(self):
        shell = getattr(self, "shell", None)
        if shell is not None:
            shell.bridge.schedule()

    def stop_remote(self):
        self.remote_retry.stop()
        if self.remote_server is not None:
            self.remote_server.close()
        self.remote_window_closed()

    def show_remote_window(self):
        from .remote_view import RemoteWindow

        if self.remote_window is None:
            self.remote_window = RemoteWindow(self)
            self.remote_window.finished.connect(self.remote_window_closed)
        self.remote_window.show()
        self.remote_window.raise_()
        self.remote_window.activateWindow()

    def remote_window_closed(self, _result=0):
        if self.remote_window is not None:
            if self.remote_window.client is not None:
                self.remote_window.client.close()
                self.remote_window.client = None
            self.remote_window.deleteLater()
            self.remote_window = None

    # What is shared.

    def remote_state(self, view=None):
        # Another computer wants the file list: read the saved one if it was left for later.
        self.ensure_queue_restored()
        # Asked every few seconds by each device, so what was kept for files that have left the list goes here.
        self.remote_work.forget_gone(self.items)
        level, headline, details, words = self.automation_status()
        log = self.automation_log
        enabled = automation.options(self.settings).enabled
        idle = log.current is None and self.automation_worker is None
        free = not self.busy and not self.jobs.active
        looks, seen = [], set()
        for look in log.looks:
            files = []
            for key, (path, state, why) in look.files.items():
                state_level, state_words = STATES.get(state, ("muted", state))
                files.append({"path": str(path), "name": path.name, "level": state_level, "status": tr(state_words), "why": why,
                              "canTryNow": state == "settling" and key not in seen})
                seen.add(key)
            summary = tr("Looking now…") if look.running else look.summary
            if look.manual:
                summary = tr("{v0} (run by hand)").format(v0=summary)
            looks.append({"key": str(id(look)), "time": clock(look.started), "summary": summary, "level": look.level,
                          "running": look.running, "files": files})
        items = []
        # A device may ask for some of the list: files whose name has a word in it, those that need a look, are
        # matched, or are not, and more than the first few hundred (MediaFlo 1.19.0).
        view = view if isinstance(view, dict) else {}
        search = str(view.get("search", "")).casefold().strip()[:200]
        wanted = view.get("filter", "") if view.get("filter") in ("review", "matched", "unmatched") else ""
        try:
            limit = max(1, min(MAX_REMOTE_ITEMS * 10, int(view.get("limit", MAX_REMOTE_ITEMS))))
        except (TypeError, ValueError):
            limit = MAX_REMOTE_ITEMS
        matching = 0
        for item in self.items:
            if search and search not in item.path.name.casefold() and search not in (item.filename or "").casefold():
                continue
            if wanted == "matched" and not item.matched or wanted == "unmatched" and item.matched:
                continue
            group, item_level, state = self.status_state(item, self.subtitle_cache.get(id(item), []))
            # Needing a look: a match to check or search again, or a problem to fix.
            if wanted == "review" and item_level not in ("orange", "red", "yellow"):
                continue
            matching += 1
            if len(items) >= limit:
                continue
            items.append({"id": str(item.path), "name": item.path.name, "newName": item.filename or item.path.name,
                          "level": item_level, "state": state, "status": display_status(item.status), "group": group,
                          "matched": item.matched, "score": item.match_score if item.matched else 0, "locked": self.jobs.locked(item),
                          "source": SOURCE_NAMES.get(item.match_source, "") if item.matched else ""})
        plugins = []
        for row in self.plugin_activity():
            shared = {key: row.get(key) for key in PLUGIN_KEYS}
            dialog = self.remote_plugin_dialog(row["key"])
            encoding = dialog is not None and bool(dialog.state.get("encoding")) and not dialog.state.get("stopping")
            shared.update(canPause=encoding and bool(dialog.state.get("canPause")) and not dialog.state.get("paused"),
                          canResume=encoding and bool(dialog.state.get("paused")), canStop=encoding)
            plugins.append(shared)
        from .quick import Theme
        return {"api": remote.API, "name": remote.computer_name(), "version": __version__, "platform": sys.platform,
                # Light or dark, for a phone set to follow this computer's theme (MediaFlo 1.19.0), and the colors its
                # others are mixed from, such as an Omarchy theme's (1.19.1).
                "theme": "dark" if Theme.shared().dark else "light",
                "palette": {key: Theme.shared().shown[shown].name() for key, shown in
                            (("background", "window"), ("foreground", "text"), ("accent", "accent"))},
                "busy": self.busy, "writing": self.jobs.active, "message": self.statusBar().currentMessage(),
                "automation": {"level": level, "headline": headline, "details": details, "words": words, "enabled": enabled,
                               "paused": self.automation_paused, "canRun": enabled and idle and free,
                               "canPause": enabled and (self.automation_owned or not self.automate)},
                "looks": looks, "items": items, "itemTotal": len(self.items), "itemMatches": matching, "plugins": plugins, "panels": self.remote_panels(),
                "pluginImages": True,
                "renamed": self.remote_work.renamed,
                "places": remote.places(automation.options(self.settings).folders)}

    def remote_panels(self):
        """Each plugin that is on, with what it lets other computers see and do once its window has been opened here."""
        panels = []
        if not remote.options(self.settings).plugins:
            return panels
        for plugin in self.plugins:
            folder = plugin.entry.parent
            dialog = self.plugin_dialogs.get(folder)
            panel = dialog.remote_panel if dialog is not None else None
            # A plugin's own symbol is registered only here, as plugin-<id>; send its drawing for computers without it.
            symbol = ICONS.get(plugin.icon, "").replace("COLOR", "currentColor") if plugin.icon.startswith("plugin-") else ""
            panels.append({"id": plugin.identifier, "name": plugin.name, "icon": plugin.icon, "symbol": symbol,
                           "color": plugin.color, "open": dialog is not None,
                           "remote": panel is not None, "activity": [str(folder), plugin.identifier],
                           **(panel or {"summary": "", "layout": "list", "items": [], "settings": [], "actions": [], "details": None})})
        return panels

    def remote_plugin_dialog(self, key):
        for folder, dialog in self.plugin_dialogs.items():
            if str(folder) == key:
                return dialog
        return None

    # What can be done.

    def remote_action(self, request):
        """Do what another MediaFlo asked: {"ok": whether it was done or started, "message": what to tell them}."""
        actions = {"run_automation": self.remote_run_automation, "look_again": self.remote_look_again,
                   "pause_automation": self.remote_pause_automation, "clear_activity": self.remote_clear_activity,
                   "try_now": self.remote_try_now, "match": self.remote_match, "apply": self.remote_apply,
                   "remove": self.remote_remove, "pause_plugin": self.remote_plugin, "resume_plugin": self.remote_plugin,
                   "stop_plugin": self.remote_plugin, "start_plugin": self.remote_start_plugin,
                   "plugin_action": self.remote_plugin_request, "plugin_setting": self.remote_plugin_request,
                   "plugin_browse": self.remote_plugin_request, "plugin_image": self.remote_plugin_image,
                   "plugin_details": self.remote_plugin_details,
                   "browse": self.remote_browse, "file_details": self.remote_file_details,
                   "file_search": self.remote_file_search, "file_choose": self.remote_file_choose,
                   "file_rename": self.remote_file_rename, "file_subtitle": self.remote_file_subtitle,
                   "file_artwork": self.remote_file_artwork, "file_artwork_options": self.remote_file_artwork_options,
                   "files_search": self.remote_files_search, "files_review": self.remote_files_review,
                   "files_choose": self.remote_files_choose, "batch_rename_preview": self.remote_batch_rename_preview,
                   "batch_rename": self.remote_batch_rename, "file_frame": self.remote_file_frame,
                   "file_frame_use": self.remote_file_frame_use, "server_art": self.remote_server_art, "flow": self.remote_flow}
        action = actions.get(request["action"])
        self.ensure_queue_restored()
        if action is None:
            return refused(tr("This MediaFlo does not know how to do that. Update MediaFlo on both computers."))
        return action(request)

    def remote_automation_problem(self):
        if not automation.options(self.settings).enabled:
            return tr("Automation is off on {v0}.").format(v0=remote.computer_name())
        if self.automate and not self.automation_owned:
            return tr("Automation is running in another MediaFlo window on {v0}.").format(v0=remote.computer_name())
        if self.automation_worker is not None or self.automation_log.current is not None:
            return tr("Automation is already looking.")
        if self.busy or self.jobs.active:
            return tr("Wait until MediaFlo has finished writing files, then try again.")
        return ""

    def remote_run_automation(self, _request):
        if problem := self.remote_automation_problem():
            return refused(problem)
        self.run_automation(manual=True, quiet=True)
        return done(tr("Automation is looking through the watched folders."))

    def remote_look_again(self, _request):
        if problem := self.remote_automation_problem():
            return refused(problem)
        try:
            automation.forget_set_aside()
        except OSError as error:
            return refused(tr("The files set aside could not be forgotten: {v0}").format(v0=error))
        self.run_automation(manual=True, quiet=True)
        return done(tr("Automation is looking again, trying the files it set aside."))

    def remote_pause_automation(self, request):
        if not automation.options(self.settings).enabled:
            return refused(tr("Automation is off on {v0}.").format(v0=remote.computer_name()))
        paused = bool(request.get("paused", True))
        self.pause_automation(paused)
        return done(tr("Automation is paused.") if paused else tr("Automation is running again."))

    def remote_clear_activity(self, _request):
        self.automation_log.clear()
        return done("")

    def remote_try_now(self, request):
        if problem := self.remote_automation_problem():
            return refused(problem)
        wanted = path_key(Path(str(request.get("path", ""))))
        seen = set()
        for look in self.automation_log.looks:
            for key, (path, state, _why) in look.files.items():
                if key == wanted and key not in seen and state == "settling":
                    self.run_automation(manual=True, bypass_settle=path, quiet=True)
                    return done(tr("Automation is trying {v0} now.").format(v0=path.name))
                seen.add(key)
        return refused(tr("This file can no longer be tried now. Check its latest status."))

    def remote_items(self, request):
        """The files a request names that are still in the list and not being written, and how many it named."""
        wanted = {str(path) for path in request.get("items", []) if isinstance(path, str)}
        return [item for item in self.items if str(item.path) in wanted and not self.jobs.locked(item)], len(wanted)

    def remote_match(self, request):
        if self.busy:
            return refused(tr("MediaFlo is busy. Try again once it has finished."))
        items, _named = self.remote_items(request)
        if not items:
            return refused(tr("None of those files can be matched now."))
        if not self.source_keys():
            return refused(tr("Add a metadata API key in Settings → Matching & metadata on {v0} first.").format(v0=remote.computer_name()))
        self.save_current()
        self.match_all(items=items, quiet=True)
        return done(plural(len(items), "Matching {v0} file…", "Matching {v0} files…").format(v0=len(items)))

    def remote_apply(self, request):
        """Apply the files a request names, as Apply does. Files that would replace one already at their destination,
        or artwork already there, are only applied with `"replace": true`: without it nothing is applied, and the
        answer's "confirm" lists them, for the other computer to ask about first, as Apply asks here."""
        if self.busy:
            return refused(tr("MediaFlo is busy. Try again once it has finished."))
        items, _named = self.remote_items(request)
        if not items:
            return refused(tr("None of those files can be applied now."))
        plugin, target = self.upload_target()
        if self.uploading() and not target["ready"]:
            return refused(tr("{v0} is chosen to upload applied files, but it is not set up yet.").format(v0=plugin.name))
        self.save_current()
        allowed = request.get("replace") is True
        destination, layout = self.output_location()
        sidecar = self.sidecar.isChecked()
        peers = [replace(item, values=item.values.copy()) for item in self.items]
        listings, claimed, ready, left, replacing, asking = {}, set(), [], [], {}, []
        warn_artwork = sidecar and self.settings.value("artwork/warn_overwrite", True, type=bool)
        for item in items:
            try:
                plan = plan_apply(item, sidecar, self.subtitles.isChecked(), self.subtitle_options(), peers, destination, layout,
                                  listings, replace=True, fast_start=appsettings.keep_fast_start(self.settings),
                                  embed=appsettings.embeds(self.settings),
                                  strip=appsettings.strips_embedded(self.settings))
            except (OSError, ValueError) as error:
                left.append(f"{item.path.name}: {error}")
                continue
            keys = {path_key(path) for path in [plan.target, *(new for _, new in plan.subtitle_moves)]}
            if keys & claimed:
                left.append(tr("Another selected file goes to the same place: {v0}").format(v0=plan.target.name))
                continue
            if plan.replaces:
                replacing[id(item)] = tuple(plan.replaces)
                asking.append(tr("{v0} replaces {v1}").format(v0=item.path.name, v1=", ".join(Path(path).name for path in plan.replaces)))
            if warn_artwork:
                try:
                    artwork = artwork_sidecar_path(item, destination, layout)
                except ValueError:
                    artwork = None
                if artwork is not None and artwork.is_file():
                    asking.append(tr("{v0} overwrites the artwork {v1}").format(v0=item.path.name, v1=artwork.name))
            claimed |= keys
            ready.append(item)
        if asking and not allowed:
            trash = appsettings.trash_replaced(self.settings)
            question = plural(len(ready), "Apply {v0} file on {v1}? It replaces what is already there:",
                              "Apply {v0} files on {v1}? Some of them replace what is already there:").format(v0=len(ready), v1=remote.computer_name())
            answer = refused(question + "\n" + "\n".join(asking))
            answer["confirm"] = {"title": tr("Replace files?"), "files": asking, "count": len(ready),
                                 "trash": trash, "left": left,
                                 "note": tr("Replaced files go to the trash there.") if trash else tr("Replaced files are deleted there.")}
            return answer
        if not ready:
            return refused(tr("Nothing was applied:") + "\n" + "\n".join(left))
        self.start_apply(ready, replacing if allowed else {}, appsettings.trash_replaced(self.settings), quiet=True)
        message = plural(len(ready), "Applying {v0} file.", "Applying {v0} files.").format(v0=len(ready))
        if left:
            message += "\n" + tr("Left for you to apply on {v0}:").format(v0=remote.computer_name()) + "\n" + "\n".join(left)
        return done(message)

    def remote_remove(self, request):
        if self.busy:
            return refused(tr("MediaFlo is busy. Try again once it has finished."))
        items, named = self.remote_items(request)
        if not items:
            return refused(tr("None of those files can be removed now."))
        self.save_current()
        removing = {id(item) for item in items}
        if self.current is not None and id(self.current) in removing:
            self.current = None
        self.items = [item for item in self.items if id(item) not in removing]
        self.queue_order = [item for item in self.queue_order if id(item) not in removing]
        for key in removing:
            self.item_baselines.pop(key, None)
        self.refresh()
        self.load_current()
        message = plural(len(items), "Removed {v0} file from the list.", "Removed {v0} files from the list.").format(v0=len(items))
        if named > len(items):
            message += " " + tr("Files being written stay in the list.")
        return done(message)

    def remote_plugin(self, request):
        dialog = self.remote_plugin_dialog(str(request.get("plugin", "")))
        if dialog is None or not dialog.state.get("encoding"):
            return refused(tr("That plugin is not working on anything now."))
        action = request["action"]
        if action == "pause_plugin":
            dialog.pauseEncoding()
        elif action == "resume_plugin":
            dialog.resumeEncoding()
        else:
            dialog.stopEncoding()
        return done(dialog.state.get("status", ""))

    def remote_plugin_entry(self, request):
        identifier = str(request.get("plugin", ""))
        return next((plugin for plugin in self.plugins if plugin.identifier == identifier), None)

    def remote_plugins_off(self):
        if remote.options(self.settings).plugins:
            return None
        return refused(tr("Controlling plugins from other computers is turned off in Settings → Remote access on {v0}.")
                       .format(v0=remote.computer_name()))

    def remote_start_plugin(self, request):
        """Open a plugin's window here, hidden, so it can be controlled from the other computer."""
        if off := self.remote_plugins_off():
            return off
        plugin = self.remote_plugin_entry(request)
        if plugin is None:
            return refused(tr("That plugin is not installed and on here."))
        try:
            dialog = self.plugin_window(plugin.entry.parent)
        except (OSError, ValueError, RuntimeError) as error:
            return refused(tr("{v0} could not start: {v1}").format(v0=plugin.name, v1=error))
        if dialog.remote_panel is None:
            return refused(tr("This version of {v0} cannot be controlled from another computer. Update {v0}.").format(v0=plugin.name))
        return done(tr("{v0} is ready.").format(v0=plugin.name))

    def remote_plugin_request(self, request):
        if off := self.remote_plugins_off():
            return off
        plugin = self.remote_plugin_entry(request)
        dialog = self.plugin_dialogs.get(plugin.entry.parent) if plugin is not None else None
        if dialog is None:
            return refused(tr("That plugin is not open here."))
        if request["action"] == "plugin_setting":
            asked = {"setting": str(request.get("key", "")), "value": request.get("value")}
        elif request["action"] == "plugin_browse":
            asked = {"browse": str(request.get("key", "")), "path": request.get("path")}
        else:
            asked = {"action": str(request.get("key", "")), "paths": request.get("paths"), "items": request.get("items")}
        ok, message = dialog.remote_request(asked)
        return done(message) if ok else refused(message)

    def remote_plugin_image(self, request):
        """A picture a plugin's panel described, as a data URI, by the token the panel gave it. A refusal also carries
        its message as "error"."""
        answer = self.remote_plugin_picture(request)
        return answer if answer["ok"] else {**answer, "error": answer["message"]}

    def remote_plugin_picture(self, request):
        if off := self.remote_plugins_off():
            return off
        plugin = self.remote_plugin_entry(request)
        dialog = self.plugin_dialogs.get(plugin.entry.parent) if plugin is not None else None
        if dialog is None:
            return refused(tr("That plugin is not open here."))
        data = dialog.remote_image(request.get("image"))
        image = remote_files.thumbnail(data, 1280 if request.get("size") == "large" else remote_files.THUMBNAIL) if data else ""
        if not image:
            return refused(tr("That picture is not there any more."))
        return {"ok": True, "message": "", "image": image}

    def remote_plugin_details(self, request):
        """Ask a plugin for the page of one of its items: {"ok", "message", "details"}."""
        if off := self.remote_plugins_off():
            return off
        plugin = self.remote_plugin_entry(request)
        dialog = self.plugin_dialogs.get(plugin.entry.parent) if plugin is not None else None
        if dialog is None:
            return refused(tr("That plugin is not open here."))
        item = request.get("item")
        ok, message = dialog.remote_request({"details": item})
        details = (dialog.remote_panel or {}).get("details")
        return {"ok": ok, "message": message, "details": details if ok and details and details["id"] == item else None}

    def remote_browse(self, request):
        if off := self.remote_plugins_off():
            return off
        path = request.get("path")
        extensions = request.get("extensions")
        try:
            listing = remote.browse(path if isinstance(path, str) and path else str(Path.home()),
                                    [extension for extension in extensions if isinstance(extension, str)] if isinstance(extensions, list) else ())
        except OSError as error:
            return refused(error.strerror or str(error))
        return {"ok": True, "message": "", "listing": listing}


# One file, before applying: what it is matched to and what applying changes, and changing them as the inspector does.

    def remote_file(self, request):
        """The listed file a request names, or None."""
        wanted = request.get("item")
        return next((item for item in self.items if str(item.path) == wanted), None) if isinstance(wanted, str) else None

    def remote_file_search_state(self, item):
        search = self.remote_work.searches.get(RemoteWork.key(item))
        if search is None:
            return None
        return {"running": search["running"], "error": search["error"], "query": search["query"],
                "results": [{"index": index, "title": candidate.title, "year": candidate.year, "source": SOURCE_NAMES.get(candidate.source, ""),
                             "score": candidate.score, "confidence": candidate.confidence,
                             "overview": (candidate.result.get("overview") or "")[:300],
                             "episode": f"S{candidate.inferred[2]:02d}E{candidate.inferred[3]:02d}" if candidate.inferred else "",
                             "reasons": [str(reason) for reason in candidate.reasons][:4],
                             "poster": remote_files.thumbnail_url({"file_path": candidate.result.get("poster_path") or "",
                                                                   "source": candidate.source})}
                            for index, candidate in enumerate(search["candidates"])]}

    def remote_file_details(self, request):
        item = self.remote_file(request)
        if item is None:
            return refused(tr("That file is no longer in the list."))
        self.save_current()
        details = remote_files.details(self, item, self.remote_file_search_state(item))
        details["artworkOptions"] = self.remote_artwork_state(item)
        details["poster"], details["posterLoading"] = self.remote_poster(item)
        # A device that already has this artwork, by its key, is not sent it again on every look.
        artwork = details["artwork"]
        if artwork.get("imageKey") and request.get("artworkKey") == artwork["imageKey"]:
            artwork["image"], artwork["imageSame"] = "", True
        details["summaries"] = remote_files.summaries(details)
        details["frame"] = {"available": self.remote_can_grab(item), "running": RemoteWork.key(item) in self.remote_work.taking,
                            "error": self.remote_work.frame_errors.get(RemoteWork.key(item), "")}
        return {"ok": True, "message": "", "details": details}

    def remote_artwork_state(self, item):
        found = self.remote_work.artwork.get(RemoteWork.key(item))
        if found is None:
            return {"running": False, "error": "", "options": []}
        return {"running": found["running"], "error": found["error"],
                "options": [{"index": index, "thumbnail": remote_files.thumbnail_url(option), "width": option.get("width") or 0,
                             "height": option.get("height") or 0, "language": option.get("iso_639_1") or "",
                             "source": SOURCE_NAMES.get(option.get("source", ""), "")}
                            for index, option in enumerate(found["options"])]}

    def remote_file_artwork_options(self, request):
        """Load the other artwork the match's source has for `item`, as Choose artwork does; the options come with the
        file's details once they are in, each with a small picture another computer can show."""
        item = self.remote_file(request)
        if problem := self.remote_file_editable(item):
            return refused(problem)
        loader = self.artwork_loader(item)
        if isinstance(loader, str):
            return refused(loader)
        source, key, signature, load_options = loader
        found = {"running": True, "error": "", "options": [], "source": source, "key": key, "signature": signature}
        self.remote_work.artwork[RemoteWork.key(item)] = found

        def load():
            try:
                return rank_artwork_options(load_options() or [], preferred_language=make_client(source, key, *self.language_settings()).artwork_language), ""
            except Exception as error:  # noqa: BLE001  Told to the other computer; nobody may be here to read a dialog.
                message = make_client(source, key, *self.language_settings()).redact(error)
                logger.warning("Artwork options for another computer failed: %s", message)
                return [], message

        def loaded(result):
            options, error = result
            options = [option for option in options if option.get("file_path")]
            found.update(running=False, options=options, error=error or ("" if options else tr("No alternative artwork is available for this title.")))
            self.remote_changed(item)

        self.run_worker(load, loaded, key, tr("Loading artwork options…"))
        return done("")

    # The poster of a matched file's show or movie, and Grab frame.

    def remote_poster(self, item):
        """(the poster's public address, whether it is still being looked up) for a matched file's show or movie, as
        the phone shows at the top of the file. Each title's poster is looked up once, away from the window."""
        if not item.matched or item.tmdb_id is None or sidecar_kind(item.path):
            return "", False
        source = item.match_source or self.metadata_source()
        key = (source, item.kind, item.tmdb_id)
        posters = self.remote_work.posters
        if key in posters:
            return posters[key] or "", posters[key] is None
        posters[key] = None
        keys, languages = self.source_keys(), self.language_settings()

        def look():
            try:
                client = make_clients(keys, languages)[source]
                if item.kind == "tv":
                    options = poster_options(client, item.tmdb_id)
                else:
                    options = [{**option, "source": source} for option in client.artwork_options("movie", item.tmdb_id)]
                ranked = rank_artwork_options(options, preferred_language=client.artwork_language) if options else []
                return next((url for url in (remote_files.thumbnail_url(option) for option in ranked) if url), "")
            except Exception as error:  # noqa: BLE001  A missing poster only leaves the tile plain.
                logger.debug("No poster for %s %s: %s", source, item.tmdb_id, type(error).__name__)
                return ""

        def found(url):
            posters[key] = url
            self.remote_changed(item)

        worker = Worker(look)
        worker.signals.finished.connect(found)
        worker.signals.failed.connect(lambda _error: found(""))
        worker.start()
        return "", True

    def remote_can_grab(self, item):
        return item is not None and not item.lock_artwork and not sidecar_kind(item.path) and bool(ffmpeg_executable())

    def remote_file_frame(self, request):
        """Grab frame's preview for `item` at `seconds`, or how the one asked for is coming along, as the Grab a frame
        window does: {"duration", "seconds", "preview" (a small JPEG), "running", "error"}. Previews are taken away
        from the window, the latest asked for last."""
        item = self.remote_file(request)
        if item is None:
            return refused(tr("That file is no longer in the list."))
        if not self.remote_can_grab(item):
            return refused(tr("Grab frame is unavailable for this file."))
        frames = self.remote_work.frames
        frame = frames.get(RemoteWork.key(item))
        if frame is None or frame["path"] != item.path:
            frame = {"path": item.path, "info": None, "duration": 0.0, "seconds": 0.0, "asked": None, "shown": None,
                     "preview": "", "running": False, "error": ""}
            frames[RemoteWork.key(item)] = frame
        seconds = request.get("seconds")
        if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds >= 0:
            frame["asked"] = float(seconds)
        self.remote_frame_next(item, frame)
        return {"ok": True, "message": "", "frame": {key: frame[key] for key in ("duration", "seconds", "preview", "running", "error")}}

    def remote_frame_next(self, item, frame):
        """Start reading the video, or the preview asked for, unless one is under way."""
        if frame["running"]:
            return
        path = item.path
        if frame["info"] is None:
            def read():
                return video_info(path)

            def read_done(info):
                frame.update(info=info, duration=info["duration"], running=False, error="")
                if frame["asked"] is None:
                    frame["asked"] = info["duration"] * 0.2
                self.remote_frame_next(item, frame)
        elif frame["asked"] is not None and frame["asked"] != frame["shown"]:
            seconds = min(frame["asked"], max(frame["duration"] - 1, 0))
            frame["asked"] = seconds
            stream = frame["info"]["stream"]

            def read():
                return seconds, grab_frame(path, seconds, stream, 480)[0]

            def read_done(result):
                taken, data = result
                frame.update(seconds=taken, shown=taken, preview=remote_files.thumbnail(data, 480), running=False, error="")
                self.remote_frame_next(item, frame)
        else:
            return

        def failed(error):
            frame.update(running=False, error=tr(error), shown=frame["asked"])

        frame["running"] = True
        worker = Worker(read)
        worker.signals.finished.connect(read_done)
        worker.signals.failed.connect(failed)
        worker.start()

    def remote_file_frame_use(self, request):
        """Take the frame at `seconds` at full quality and use it as `item`'s artwork, as Use this frame does."""
        item = self.remote_file(request)
        if problem := self.remote_file_editable(item):
            return refused(problem)
        if not self.remote_can_grab(item):
            return refused(tr("Grab frame is unavailable for this file."))
        seconds = request.get("seconds")
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
            return refused(tr("Choose a moment in the video first."))
        taking = self.remote_work.taking
        if RemoteWork.key(item) in taking:
            return refused(tr("A frame is already being taken from this file."))
        taking.add(RemoteWork.key(item))
        errors = self.remote_work.frame_errors
        errors.pop(RemoteWork.key(item), None)
        path, seconds = item.path, float(seconds)

        def take():
            info = video_info(path)
            moment = min(seconds, max(info["duration"] - 1, 0))
            return moment, grab_frame(path, moment, info["stream"])

        def taken(result):
            taking.discard(RemoteWork.key(item))
            moment, picture = result
            if item in self.items and not item.lock_artwork:
                self.use_frame(item, picture, moment)
            self.remote_changed(item)

        def failed(error):
            taking.discard(RemoteWork.key(item))
            errors[RemoteWork.key(item)] = tr("The frame could not be taken: {v0}").format(v0=tr(error))
            self.remote_changed(item)

        worker = Worker(take)
        worker.signals.finished.connect(taken)
        worker.signals.failed.connect(failed)
        worker.start()
        self.remote_changed(item)
        return done(tr("Taking the frame from {v0}…").format(v0=item.path.name))

    def remote_server_art(self, request):
        """Save or stop saving one kind of media server artwork, such as show posters or backgrounds, when files are
        applied, as the Save switch on the Artwork tab does. These are Settings → Artwork's choices, for every file."""
        from .artwork import ART

        key, on = request.get("kind"), request.get("on")
        if key not in ("show", "season", *ART) or not isinstance(on, bool):
            return refused(tr("Choose a kind of artwork to save or not."))
        self.art_switched(key, on)
        name = {"show": tr("Show posters"), "season": tr("Season posters")}.get(key) or ART[key].name
        return done((tr("{v0} are saved when files are applied.") if on else tr("{v0} are no longer saved when files are applied.")).format(v0=name))

    def remote_flow(self, _request):
        """AutomationFlo for another computer or phone: the same graph this window draws (flow.py), without the links
        that only work here, such as opening a folder."""
        from . import flow
        graph = flow.build(self, simple=False)
        for node in graph["nodes"]:
            node["actions"] = [action for action in node["actions"] if action["kind"] != "folder"]
        return {"ok": True, "message": "", "flow": graph}

    def remote_file_editable(self, item):
        """Why `item` cannot be changed from another computer now, or ""."""
        if item is None:
            return tr("That file is no longer in the list.")
        if self.jobs.locked(item):
            return tr("{v0} is being written. Try again once it is done.").format(v0=item.path.name)
        if self.busy:
            return tr("MediaFlo is busy. Try again once it has finished.")
        return ""

    def remote_changed(self, item):
        """Show a change made from another computer here too."""
        self.refresh()
        if item is self.current:
            self.load_current()

    def remote_file_search(self, request):
        """Search the sources for `item` again, with the search, kind, season, and episode given, as Find matches does;
        the results come with the file's details once they are in."""
        item = self.remote_file(request)
        if problem := self.remote_file_editable(item):
            return refused(problem)
        if sidecar_kind(item.path):
            return refused(tr("Subtitles and images take their name from their video. Match the video instead."))
        if not self.source_keys():
            return refused(tr("Add a metadata API key in Settings → Matching & metadata on {v0} first.").format(v0=remote.computer_name()))
        self.save_current()
        # The search is made with what was asked for, and the file keeps its match until a result is chosen.
        asked = {"query": item.query, "kind": item.kind, "season": item.season, "episode": item.episode}
        query = request.get("query")
        if isinstance(query, str) and query.strip():
            asked["query"] = query.strip()[:300]
        if request.get("kind") in ("movie", "tv"):
            asked["kind"] = request["kind"]
        for name in ("season", "episode"):
            value = request.get(name)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 9999:
                asked[name] = value
        probe = replace(item, **asked)
        searches = self.remote_work.searches
        search = {"running": True, "error": "", "query": asked["query"], "asked": asked, "candidates": []}
        searches[RemoteWork.key(item)] = search
        keys, languages, by_title = self.source_keys(), self.language_settings(), self.match_episodes_by_title()

        def search_one():
            try:
                _, candidates, error = gather_candidates(make_clients(keys, languages), probe, by_title)
                return candidates, error
            except Exception as error:  # noqa: BLE001  Told to the other computer; nobody may be here to read a dialog.
                logger.warning("A search for another computer failed: %s", error)
                return [], str(error)

        def found(result):
            candidates, error = result
            search.update(running=False, candidates=list(candidates or []),
                          error=error or ("" if candidates else tr("No matches found")))
            self.remote_changed(item)

        self.remote_changed(item)
        self.run_worker(search_one, found, message=tr("Searching…"))
        return done(tr("Searching for {v0}…").format(v0=asked["query"] or item.path.name))

    def remote_file_choose(self, request):
        """Use one of the results of the last search for `item`, fetching its metadata and artwork as choosing it in
        Review matches does."""
        item = self.remote_file(request)
        if problem := self.remote_file_editable(item):
            return refused(problem)
        search = self.remote_work.searches.get(RemoteWork.key(item))
        index = request.get("result")
        if search is None or search["running"] or not isinstance(index, int) or isinstance(index, bool) \
                or not 0 <= index < len(search["candidates"]):
            return refused(tr("Search again, then choose a result."))
        candidate = search["candidates"][index]
        keys, languages = self.source_keys(), self.language_settings()
        # Choosing a result is when the search it came from becomes the file's, as typing it in the Match tab would.
        for name, value in search.get("asked", {}).items():
            setattr(item, name, value)
        orders, kind = appsettings.episode_orders(self.settings), appsettings.episode_order_kind(self.settings)
        if candidate.source not in keys:
            return refused(tr("Add your {v0} API key in Settings → Matching & metadata on {v1} first.").format(
                v0=SOURCE_NAMES.get(candidate.source, ""), v1=remote.computer_name()))
        self.save_current()

        def fetch():
            client = make_clients(keys, languages)[candidate.source]
            try:
                return [(item, candidate, fetch_candidate(client, item, candidate, appsettings.tvmaze_stills(self.settings, languages),
                                                          orders, kind))]
            except Exception as error:  # noqa: BLE001  Told to the other computer; nobody may be here to read a dialog.
                logger.warning("Matching a file for another computer failed: %s", client.redact(error))
                return [(item, candidate, client.redact(error))]

        def fetched(outcomes):
            search["candidates"] = []
            self.batch_matched(outcomes, quiet=True)
            self.remote_changed(item)

        self.run_worker(fetch, fetched, message=tr("Fetching metadata and artwork…"))
        return done(tr("Matching {v0} to {v1}…").format(v0=item.path.name, v1=candidate.title))

    # Several files at once, as Match selected and its review window do.

    def remote_files_search(self, request):
        """Search the sources for the files a request names, in one task here; files_review says what was found."""
        if self.busy:
            return refused(tr("MediaFlo is busy. Try again once it has finished."))
        items, _named = self.remote_items(request)
        items = [item for item in items if not sidecar_kind(item.path)]
        if not items:
            return refused(tr("None of those files can be matched now."))
        if not self.source_keys():
            return refused(tr("Add a metadata API key in Settings → Matching & metadata on {v0} first.").format(v0=remote.computer_name()))
        self.save_current()
        keys, languages, by_title = self.source_keys(), self.language_settings(), self.match_episodes_by_title()
        searches = self.remote_work.searches
        for item in items:
            searches[RemoteWork.key(item)] = {"running": True, "error": "", "query": item.query, "candidates": []}
        review = {"running": True, "done": 0, "items": items}
        self.remote_work.review = review

        def search_all(control):
            clients = make_clients(keys, languages)
            rows = []
            for index, item in enumerate(items):
                if control.cancelled:
                    break
                control.report(index, len(items))
                review["done"] = index
                try:
                    _, candidates, error = gather_candidates(clients, item, by_title)
                except Exception as error:  # noqa: BLE001  Told to the other computer; nobody may be here to read a dialog.
                    logger.warning("A search for another computer failed: %s", error)
                    candidates, error = [], str(error)
                rows.append((item, candidates, error))
            control.report(len(items), len(items))
            return rows

        def found(rows):
            for item, candidates, error in rows:
                searches[RemoteWork.key(item)].update(running=False, candidates=list(candidates or []),
                                          error=error or ("" if candidates else tr("No matches found")))
            for item in items:
                if searches[RemoteWork.key(item)]["running"]:
                    searches[RemoteWork.key(item)].update(running=False, error=tr("Cancelled"))
            review.update(running=False, done=len(items))
            self.refresh()

        self.run_worker(search_all, found, message=tr("Searching…"), progress=True)
        return done(plural(len(items), "Searching for {v0} file…", "Searching for {v0} files…").format(v0=len(items)))

    def remote_files_review(self, _request):
        """What the last files_search found for each file, for choosing a result for each before matching them."""
        review = self.remote_work.review
        if review is None:
            return {"ok": True, "message": "", "review": {"running": False, "done": 0, "total": 0, "items": []}}
        listed = {id(item) for item in self.items}
        rows = []
        for item in review["items"]:
            if id(item) not in listed:
                continue
            search = self.remote_file_search_state(item) or {"running": False, "error": "", "query": item.query, "results": []}
            rows.append({"id": str(item.path), "name": item.path.name, "newName": item.filename or item.path.name,
                         "kind": item.kind, "season": item.season, "episode": item.episode, "query": item.query,
                         "matched": item.matched, "score": item.match_score if item.matched else 0,
                         "source": SOURCE_NAMES.get(item.match_source, "") if item.matched else "",
                         "running": search["running"], "error": search["error"], "results": search["results"][:8]})
        return {"ok": True, "message": "", "review": {"running": review["running"], "done": review["done"],
                                                       "total": len(review["items"]), "items": rows}}

    def remote_files_choose(self, request):
        """Use the result chosen for each file from the last search, fetching their metadata and artwork in one task,
        as Review matches does."""
        if self.busy:
            return refused(tr("MediaFlo is busy. Try again once it has finished."))
        searches = self.remote_work.searches
        chosen, keys = [], self.source_keys()
        given = request.get("choices")
        for choice in given if isinstance(given, list) else []:
            if not isinstance(choice, dict):
                continue
            item = self.remote_file(choice)
            search = searches.get(RemoteWork.key(item)) if item is not None else None
            index = choice.get("result")
            if item is None or self.jobs.locked(item) or search is None or search["running"] or not isinstance(index, int) \
                    or isinstance(index, bool) or not 0 <= index < len(search["candidates"]):
                continue
            chosen.append((item, search["candidates"][index]))
        if not chosen:
            return refused(tr("Search again, then choose a result."))
        languages = self.language_settings()
        orders, kind = appsettings.episode_orders(self.settings), appsettings.episode_order_kind(self.settings)
        self.save_current()

        def fetch_all(control):
            clients = make_clients(keys, languages)
            tvmaze = appsettings.tvmaze_stills(self.settings, languages)
            outcomes = []
            for index, (item, candidate) in enumerate(chosen):
                if control.cancelled:
                    break
                control.report(index, len(chosen))
                client = clients.get(candidate.source)
                if client is None:
                    outcomes.append((item, candidate, tr("Add your {v0} API key in Settings → Matching & metadata on {v1} first.").format(
                        v0=SOURCE_NAMES.get(candidate.source, ""), v1=remote.computer_name())))
                    continue
                try:
                    outcomes.append((item, candidate, fetch_candidate(client, item, candidate, tvmaze, orders, kind)))
                except Exception as error:  # noqa: BLE001  Told to the other computer; nobody may be here to read a dialog.
                    logger.warning("Matching a file for another computer failed: %s", client.redact(error))
                    outcomes.append((item, candidate, client.redact(error)))
            control.report(len(chosen), len(chosen))
            return outcomes

        def fetched(outcomes):
            for item, _candidate, _outcome in outcomes:
                searches.get(RemoteWork.key(item), {})["candidates"] = []
            self.batch_matched(outcomes, quiet=True)
            self.refresh()

        self.run_worker(fetch_all, fetched, message=tr("Fetching metadata and artwork…"), progress=True)
        return done(plural(len(chosen), "Matching {v0} file…", "Matching {v0} files…").format(v0=len(chosen)))

    # Batch rename, as More ▾ → Batch rename… does: the files a request names, in the order it names them.

    def remote_rename_request(self, request):
        """(items in the order asked, pattern, step, share numbers) for a batch rename, or a refusal."""
        given = request.get("items")
        wanted = [path for path in given if isinstance(path, str)] if isinstance(given, list) else []
        by_path = {str(item.path): item for item in self.items}
        items = [by_path[path] for path in dict.fromkeys(wanted) if path in by_path]
        if not items:
            return refused(tr("Select the files you want to rename."))
        locked = [item.path.name for item in items if self.jobs.locked(item)]
        if locked:
            return refused(tr("{v0} is being written. Try again once it is done.").format(v0=locked[0]))
        pattern = request.get("pattern")
        step = request.get("step", 1)
        if not isinstance(pattern, str) or len(pattern) > 500:
            return refused(tr("Enter a filename pattern."))
        if not isinstance(step, int) or isinstance(step, bool) or not 1 <= step <= 1000:
            return refused(tr("The counter step must be at least 1."))
        return items, pattern, step, request.get("share", True) is not False

    def remote_batch_rename_preview(self, request):
        """What the pattern would name each file, and its subtitles, before anything is renamed; with no pattern, the one
        Batch rename would start with, from the show's name the files give."""
        asked = self.remote_rename_request(request)
        if isinstance(asked, dict):
            return asked
        items, pattern, step, share = asked
        self.save_current()
        options, include = self.subtitle_options(), self.subtitles.isChecked()
        suggestion = {"pattern": "", "start": 1}
        found = show_from_names(items)
        if found is not None:
            name, season, first = found
            suggestion = {"pattern": f"{safe_component(name)} - S{season:02d}E<Inc Nr:{first:02d}>", "start": first}
        rows = [{"id": str(item.path), "original": item.path.name, "target": "", "subtitles": []} for item in items]
        try:
            names = pattern_names(items, pattern, step, options, share)
            plan = rename_plan(items, pattern, step, include, options, self.items, share)
        except (ValueError, OSError) as error:
            return {"ok": True, "message": "", "preview": {"ready": False, "problem": str(error), "rows": rows, "suggestion": suggestion,
                                                           "subtitles": include}}
        for row, name, entry in zip(rows, names, plan):
            row.update(target=name, subtitles=[{"from": old.name, "to": new.name} for old, new in entry.subtitles])
        return {"ok": True, "message": "", "preview": {"ready": True, "problem": "", "rows": rows, "suggestion": suggestion,
                                                       "subtitles": include}}

    def remote_batch_rename(self, request):
        """Rename the files with the pattern, in the write queue and recorded for Undo here, as Batch rename does; what
        happened comes with file_list state as `renamed`."""
        if self.busy:
            return refused(tr("MediaFlo is busy. Try again once it has finished."))
        asked = self.remote_rename_request(request)
        if isinstance(asked, dict):
            return asked
        items, pattern, step, share = asked
        self.save_current()
        try:
            plan = rename_plan(items, pattern, step, self.subtitles.isChecked(), self.subtitle_options(), self.items, share)
        except (ValueError, OSError) as error:
            return refused(str(error))
        self.remote_work.renamed = None
        self.rename_files(plan, quiet=True)
        return done(plural(len(plan), "Renaming {v0} file…", "Renaming {v0} files…").format(v0=len(plan)))

    def remote_file_rename(self, request):
        """Change the name `item` gets when it is applied, as typing in the inspector's filename does."""
        item = self.remote_file(request)
        if problem := self.remote_file_editable(item):
            return refused(problem)
        name = request.get("filename")
        name = name.strip() if isinstance(name, str) else ""
        if not name or len(name) > 255 or any(char in name for char in '/\\\0') or name in (".", ".."):
            return refused(tr("Give the file a name without slashes."))
        self.save_current()
        item.filename = name
        self.remote_changed(item)
        return done(tr("{v0} will be named {v1}.").format(v0=item.path.name, v1=name))

    def remote_file_subtitle(self, request):
        """Change a linked subtitle's language, CC/SDH, or forced flag, as its card in the Subtitles tab does."""
        item = self.remote_file(request)
        if problem := self.remote_file_editable(item):
            return refused(problem)
        entry = next((entry for entry in remote_files.subtitles(self, item) if str(entry.path) == request.get("subtitle")), None)
        if entry is None:
            return refused(tr("That subtitle is no longer linked to {v0}.").format(v0=item.path.name))
        changes = {}
        language = request.get("language")
        if isinstance(language, str):
            language = language.strip().lower()
            if language and not re.fullmatch(r"[a-z]{2,3}", language):
                return refused(tr("Write the language as a two- or three-letter code, such as en or fre."))
            changes["language"] = language
        for name in ("captions", "forced"):
            if isinstance(request.get(name), bool):
                changes[name] = request[name]
        if not changes:
            return refused(tr("Choose what to change about the subtitle."))
        self.save_current()
        self.set_subtitle_override(item, entry, changes)
        self.refresh()
        if item is self.current:
            self.refresh_subtitles()
            self.load_current()
        return done(tr("Changed {v0}.").format(v0=entry.path.name))

    def remote_file_artwork(self, request):
        """Choose what artwork applying embeds: the match's, the file's own, none, or one of the options loaded with
        file_artwork_options, which is downloaded at full size as Choose artwork does."""
        item = self.remote_file(request)
        if problem := self.remote_file_editable(item):
            return refused(problem)
        if "option" in request:
            return self.remote_file_artwork_option(item, request.get("option"))
        choice = request.get("choice")
        if choice not in ("auto", "keep", "remove", "custom"):
            return refused(tr("Choose the match's artwork, the file's own, or none."))
        if choice == "auto" and not item.tmdb_artwork:
            return refused(tr("The match has no artwork for {v0}.").format(v0=item.path.name))
        if choice == "custom" and not item.custom_artwork:
            return refused(tr("Choose an image from the artwork options first."))
        if choice == "keep" and not item.existing_artwork:
            return refused(tr("{v0} has no artwork of its own.").format(v0=item.path.name))
        self.save_current()
        item.artwork_choice = choice
        item.lock_artwork = False
        self.remote_changed(item)
        return done("")

    def remote_file_artwork_option(self, item, index):
        found = self.remote_work.artwork.get(RemoteWork.key(item))
        if found is None or found["running"] or not isinstance(index, int) or isinstance(index, bool) \
                or not 0 <= index < len(found["options"]):
            return refused(tr("Load the artwork options again, then choose one."))
        if found["signature"] != (item.kind, item.tmdb_id, item.season, item.episode):
            return refused(tr("The match changed. Load the artwork options again."))
        option = found["options"][index]
        source, key, languages = found["source"], found["key"], self.language_settings()

        def download():
            client = make_client("tvmaze") if option.get("source") == "tvmaze" else make_client(source, key, *languages)
            try:
                data, image_type = client.artwork(option["file_path"])
                return data, image_type, client.source, ""
            except Exception as error:  # noqa: BLE001  Told to the other computer; nobody may be here to read a dialog.
                logger.warning("Artwork for another computer could not be downloaded: %s", client.redact(error))
                return None, "", client.source, client.redact(error)

        def downloaded(result):
            data, image_type, from_source, error = result
            if error or not data:
                found["error"] = error or tr("The image could not be downloaded.")
                self.remote_changed(item)
                return
            item.custom_artwork, item.custom_artwork_type = data, image_type
            item.custom_artwork_source = SOURCE_NAMES.get(from_source, "")
            item.artwork_choice = "custom"
            item.lock_artwork = False
            self.remote_changed(item)
            if item is self.current:
                self.update_artwork_preview()

        self.save_current()
        self.run_worker(download, downloaded, key, tr("Downloading the full-resolution image…"))
        return done(tr("Using the image you chose for {v0}.").format(v0=item.path.name))


def done(message):
    return {"ok": True, "message": message}


def refused(message):
    return {"ok": False, "message": message}

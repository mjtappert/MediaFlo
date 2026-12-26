"""What this MediaFlo tells and lets another one do over remote access (see remote.py). Part of MainWindow.

Everything here runs on the main thread when a request arrives. Actions never open a window or ask a question on this
computer, as nobody may be at it: what would need asking, such as replacing a file already at the destination, is
refused with a message saying to do it here instead."""

import logging
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QTimer

from . import __version__, appsettings, automation, remote
from .automation_activity import STATES, clock
from .core import artwork_sidecar_path, path_key, plan_apply
from .i18n import plural, tr
from .icons import ICONS
from .ui_helpers import display_status

# How often to look again for a Tailscale address when there was none, as Tailscale may connect after MediaFlo opens.
RETRY = 30_000
PLUGIN_KEYS = ("key", "title", "detail", "busy", "value", "paused", "status", "file", "fileCount", "filePercent", "fileProgress",
               "elapsed", "left", "fps")


class RemoteControl:
    def setup_remote(self):
        self.remote_server = None
        self.remote_problem = ""
        self.remote_window = None
        self.remote_retry = QTimer(self)
        self.remote_retry.setSingleShot(True)
        self.remote_retry.timeout.connect(self.update_remote_server)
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
        chosen = remote.options(self.settings)
        if not self.automate or not chosen.enabled or not remote.clean_code(chosen.code):
            if self.remote_server is not None:
                self.remote_server.close()
            self.remote_problem = ""
            return
        if self.remote_server is None:
            self.remote_server = remote.Server(self, self)
        self.remote_server.code = chosen.code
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

    def remote_state(self):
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
        for item in self.items:
            group, item_level, state = self.status_state(item, self.subtitle_cache.get(id(item), []))
            items.append({"id": str(item.path), "name": item.path.name, "newName": item.filename or item.path.name,
                          "level": item_level, "state": state, "status": display_status(item.status), "group": group,
                          "matched": item.matched, "score": item.match_score if item.matched else 0, "locked": self.jobs.locked(item)})
        plugins = []
        for row in self.plugin_activity():
            shared = {key: row.get(key) for key in PLUGIN_KEYS}
            dialog = self.remote_plugin_dialog(row["key"])
            encoding = dialog is not None and bool(dialog.state.get("encoding")) and not dialog.state.get("stopping")
            shared.update(canPause=encoding and bool(dialog.state.get("canPause")) and not dialog.state.get("paused"),
                          canResume=encoding and bool(dialog.state.get("paused")), canStop=encoding)
            plugins.append(shared)
        return {"api": remote.API, "name": remote.computer_name(), "version": __version__, "platform": sys.platform,
                "busy": self.busy, "writing": self.jobs.active, "message": self.statusBar().currentMessage(),
                "automation": {"level": level, "headline": headline, "details": details, "words": words, "enabled": enabled,
                               "paused": self.automation_paused, "canRun": enabled and idle and free,
                               "canPause": enabled and (self.automation_owned or not self.automate)},
                "looks": looks, "items": items, "plugins": plugins, "panels": self.remote_panels(),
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
                           **(panel or {"summary": "", "items": [], "settings": [], "actions": []})})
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
                   "plugin_browse": self.remote_plugin_request,
                   "browse": self.remote_browse}
        action = actions.get(request["action"])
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
        if self.busy:
            return refused(tr("MediaFlo is busy. Try again once it has finished."))
        items, _named = self.remote_items(request)
        if not items:
            return refused(tr("None of those files can be applied now."))
        plugin, target = self.upload_target()
        if self.uploading() and not target["ready"]:
            return refused(tr("{v0} is chosen to upload applied files, but it is not set up yet.").format(v0=plugin.name))
        self.save_current()
        destination, layout = self.output_location()
        sidecar = self.sidecar.isChecked()
        peers = [replace(item, values=item.values.copy()) for item in self.items]
        listings, claimed, ready, left = {}, set(), [], []
        warn_artwork = sidecar and self.settings.value("artwork/warn_overwrite", True, type=bool)
        for item in items:
            try:
                plan = plan_apply(item, sidecar, self.subtitles.isChecked(), self.subtitle_options(), peers, destination, layout,
                                  listings, replace=True, fast_start=appsettings.keep_fast_start(self.settings))
            except (OSError, ValueError) as error:
                left.append(f"{item.path.name}: {error}")
                continue
            keys = {path_key(path) for path in [plan.target, *(new for _, new in plan.subtitle_moves)]}
            if plan.replaces:
                left.append(tr("{v0}: would replace a file already at the destination").format(v0=item.path.name))
                continue
            if keys & claimed:
                left.append(tr("Another selected file goes to the same place: {v0}").format(v0=plan.target.name))
                continue
            if warn_artwork:
                try:
                    artwork = artwork_sidecar_path(item, destination, layout)
                except ValueError:
                    artwork = None
                if artwork is not None and artwork.is_file():
                    left.append(tr("{v0}: would replace artwork already there").format(v0=item.path.name))
                    continue
            claimed |= keys
            ready.append(item)
        if not ready:
            return refused(tr("Nothing was applied. Apply these on {v0} to choose what happens:").format(v0=remote.computer_name())
                           + "\n" + "\n".join(left))
        self.start_apply(ready, {}, appsettings.trash_replaced(self.settings), quiet=True)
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


def done(message):
    return {"ok": True, "message": message}


def refused(message):
    return {"ok": False, "message": message}

"""MediaFlo Remote: a window showing MediaFlo on another of your computers, and controlling it (see remote.py).

It keeps the computers you connect to, asks the chosen one what it is doing every few seconds while the window is
open, and sends what you choose to do there. RemoteSession.qml draws it."""

import base64
import json
import time
from pathlib import Path

from PySide6.QtCore import Property, QRect, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIcon, QImage
from PySide6.QtWidgets import QDialog, QMessageBox, QVBoxLayout

from . import remote, remote_files
from .i18n import plural, tr
from .icons import ICONS
from .plugins import COLOR
from .properties import size_text
from .dialogs import natural_filename_key
from .quick import QuickPanel, RowModel, dialog_parent, keep_open
from .window_sizes import WindowSizes

POLL = 3000
# MediaFlo's tile with the signal arcs of its remote icon, the same as the MediaFlo Remote phone app's icon.
LOGO = Path(__file__).with_name("assets") / "mediaflo-remote.svg"


class RemoteWindow(WindowSizes, QDialog):
    changed = Signal()
    imagesChanged = Signal()
    # Pictures asked for at once, and how many of the small ones are kept (the rest are asked for again when shown).
    IMAGES_AT_ONCE = 4
    IMAGES_KEPT = 300
    # Buttons and menus shown for a plugin's actions besides its main ones; the rest go in a More menu.
    ACTION_BUTTONS = 3

    def deleteLater(self):
        QuickPanel.release_all(self)
        super().deleteLater()

    def __init__(self, window):
        super().__init__(dialog_parent(window))
        keep_open(self, window)
        self.window = window
        self.applying = []
        self.settings = window.settings
        self.setWindowTitle(tr("MediaFlo Remote"))
        self.setWindowIcon(QIcon(str(LOGO)))
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        available = self.screen().availableGeometry()
        self.standard_size = QSize(min(1080, int(available.width() * 0.8)), min(760, int(available.height() * 0.85)))
        self.setMinimumSize(min(640, self.standard_size.width()), min(480, self.standard_size.height()))
        rect = QRect(0, 0, self.standard_size.width(), self.standard_size.height())
        rect.moveCenter(available.center())
        self.setGeometry(rect)
        self.view = None
        self.window_state = {"windowSize": "standard", "windowSizes": self.window_size_choices(), "fullScreen": False,
                             "maximized": False}
        self.sessions = remote.load_sessions(self.settings)
        self.current = 0 if self.sessions else -1
        self.client = None
        self.remote = None
        self.problem = ""
        self.note, self.note_level = "", "muted"
        # When the computer shown last answered, and when Test connection asked it, by time.monotonic().
        self.last_seen = None
        self.testing = None
        # The file list's search and filter ("", "review", "matched", or "unmatched").
        self.file_search, self.file_filter = "", ""
        self.editing = not self.sessions
        self.draft = None
        self.adding = not self.sessions
        self.chosen = set()
        self.expanded = {}
        # The plugin shown on the Plugins page, the files chosen in its list, and the other computer's folders being
        # browsed for one of its actions.
        self.panel_id = ""
        self.panel_chosen = set()
        self.picker = None
        # The file open on the File list page, with what the other computer said about it, and the matches being reviewed.
        self.file = None
        # Grab frame for the file open: {"duration", "seconds", "preview", "running", "error"} as the other computer says.
        self.frame = None
        self.review = None
        self.renaming = None
        # The page of the plugin item open, {"plugin", "id", "data", "problem"}; pictures plugins described, by what
        # they were asked for ("<plugin>|<token>|<size>") to the address QML shows them at, "" for none that came.
        self.details = None
        self.picture_urls = {}
        self.picture_queue, self.picture_active, self.picture_count = [], 0, 0
        self._state = {}
        self.words = {key: tr(text) for key, text in {
            "title": "MediaFlo Remote", "windowSize": "Window size",
            "addTitle": "Add a computer", "editTitle": "Change this computer",
            "addHint": "On the other computer, turn on Settings → Remote access and copy its pairing code. Both computers need Tailscale running.",
            "add": "Add computer", "edit": "Edit…", "delete": "Remove…", "refresh": "Refresh", "computerMenu": "This computer",
            "refreshTip": "Ask it again what it is doing now.", "testConnection": "Test connection",
            "connecting": "Connecting…", "notConnected": "Not connected", "tryAgain": "Try again",
            "name": "Name", "namePlaceholder": "Living room PC", "address": "Tailscale or local address",
            "addressPlaceholder": "windows-vm, 100.101.102.103, or 192.168.1.20", "port": "Port", "code": "Pairing code",
            "codePlaceholder": "From Settings → Remote access on that computer", "save": "Save and connect", "cancel": "Cancel",
            "automation": "Automation", "files": "File queue", "plugins": "Plugins",
            "run": "Run now", "retry": "Look again", "clear": "Clear", "tryNow": "Try now",
            "runTip": "Look through the watched folders there now and apply what can be applied on its own.",
            "retryTip": "Look now, trying the files earlier looks set aside as if they were new.",
            "clearTip": "Remove the finished looks from the list there. Files and Undo are not changed.",
            "tryNowTip": "Skip the waiting period for this file once. Only if it has finished copying or downloading.",
            "noLooksTitle": "No looks yet", "noLooks": "Each look that finds new files is listed here.",
            "noFilesTitle": "The file queue there is empty",
            "noFiles": "Files added to MediaFlo on that computer are listed here, to match and apply from this one.",
            "noPanelsTitle": "No plugins to control",
            "selectAll": "Select all", "match": "Match", "apply": "Apply", "remove": "Remove from list",
            "matchTip": "Match the selected files there with the top result, as Match all does.",
            "applyTip": "Apply the selected files there. When one would replace a file already there, you are asked first.",
            "removeTip": "Take the selected files out of the list there. The files on disk are not changed.",
            "pause": "Pause", "resume": "Resume", "stop": "Stop", "writing": "Writing", "score": "Score",
            "startPlugin": "Start it there",
            "startPluginTip": "Open the plugin on that computer, out of sight, so it can be used from here.",
            "notOpen": "Not running there", "noRemote": "Cannot be controlled from here",
            "noRemoteDetails": "This version of the plugin does not offer remote control. Update it on that computer.",
            "pluginSettings": "Settings", "pluginFiles": "Queue", "noPluginFiles": "Nothing is queued.",
            "noPluginFilesHint": "Add files with the buttons above, or on that computer.",
            "noPanels": "No plugins are on there, or controlling them from other computers is turned off in its Settings → Remote access.",
            "moreActions": "More", "moreActionsTip": "More of what this plugin can do there",
            "pickFiles": "Choose files there", "pickFolder": "Choose a folder there", "up": "Up",
            "useFolder": "Use this folder", "useChosen": "Use chosen", "emptyFolder": "Nothing to choose here",
            "moreFiles": "Only the first 2000 are listed.", "loading": "Loading…", "browse": "Browse…",
            "back": "Back to the list", "sideBySide": "Side by side", "close": "Close", "searchFiles": "Search the file queue", "filterAll": "All",
            "filterReview": "Needs a look", "filterMatched": "Matched", "filterUnmatched": "Not matched", "matchSection": "Match", "searchAgain": "Search again", "search": "Search",
            "searchTip": "Search the sources again, with this search", "searchFor": "Search for", "movie": "Movie",
            "tv": "TV episode", "season": "Season", "episode": "Episode", "results": "Results", "use": "Use",
            "changesSection": "What applying changes", "nameSection": "New name", "saveName": "Save name",
            "metadataSection": "Metadata", "artworkSection": "Artwork", "otherArtwork": "Choose other artwork",
            "artworkMatch": "The match's", "artworkOwn": "The file's own", "artworkNone": "None",
            "artworkChosen": "The one you chose", "subtitlesSection": "Subtitles",
            "noSubtitles": "No subtitles are linked to this file.", "language": "Language", "captions": "CC/SDH",
            "forced": "Forced", "applyThis": "Apply this file", "willWrite": "Will be written",
            "unchanged": "Already in the file", "kept": "Kept as it is", "openFile": "Open the file's details",
            "matchMenu": "Match", "reviewMatches": "Review matches…",
            "reviewMatchesTip": "Search the selected files there, and choose the match for each before using them",
            "matchTop": "Match top results", "matchTopTip": "Match the selected files there with the top result, as Match all does",
            "reviewTitle": "Review matches", "reviewHint": "Choose the match for each file. Nothing is written until you apply.",
            "skip": "Leave as it is", "useThese": "Use these", "searching": "Searching…",
            "needsNewer": "File details need MediaFlo 1.18.0 or later on that computer.",
            "batchRename": "Batch rename…", "batchRenameTip": "Rename the selected files there from one pattern with a counter",
            "renameTitle": "Rename selected files", "pattern": "Pattern",
            "renameSummary": "Files are numbered in the order shown. Leave out the extension; each file keeps its own. Tags are not changed.",
            "start": "Start", "digits": "Digits", "step": "Step", "insertCounter": "Insert counter",
            "insertOriginal": "Insert original name",
            "shareNumbers": "Give a title's subtitles in each language, and its thumbnail, one number",
            "sortFiles": "Sort files", "moveUp": "Move up", "moveDown": "Move down", "original": "Original", "new": "New name",
            "renameFiles": "Rename files",
            "browseTip": "Choose the folder from the ones the plugin can see there",
            "showAllFields": "Show every field", "showChanges": "Show only what changes", "replaces": "Replaces",
            "grabFrame": "Grab frame…", "grabFrameTip": "Take a frame from the video there as the artwork",
            "frameTitle": "Grab a frame", "frameSummary": "Choose a moment in the video. The frame is taken there at full resolution.",
            "frameLoading": "Loading preview…", "frameBack": "−5 s", "frameForward": "+5 s", "useFrame": "Use this frame",
            "takingFrame": "Taking the full-quality frame…", "position": "Moment in the video", "noPoster": "No poster",
            "detailsBack": "Back", "noDetails": "There is nothing more to show about this.",
            "serverArtSection": "Media server artwork",
            "serverArtHint": "Saved beside the files when they are applied, for media servers such as Plex. These are the choices in Settings → Artwork there, for every file.",
        }.items()}
        self.words["logo"] = LOGO.as_uri()
        self.look_rows = RowModel(("heading", "key", "label", "expanded", "level", "status", "details", "path", "canTryNow"), self)
        self.item_rows = RowModel(("itemId", "name", "newName", "level", "state", "status", "score", "locked", "chosen"), self)
        self.plugin_rows = RowModel(("key", "title", "detail", "busy", "value", "paused", "canPause", "canResume", "canStop"), self)
        self.panel_rows = RowModel(("itemId", "title", "detail", "status", "level", "progress", "chosen", "image", "badge",
                                    "percent", "opens"), self)
        self.picker_rows = RowModel(("path", "name", "folder", "size", "chosen"), self)
        self.timer = QTimer(self)
        self.timer.setInterval(POLL)
        self.timer.timeout.connect(self.fetch)
        self.refresh()
        self.view = QuickPanel("RemoteSession", "remote", {
            "remote": self, "lookRows": self.look_rows, "itemRows": self.item_rows, "pluginRows": self.plugin_rows,
            "panelRows": self.panel_rows, "pickerRows": self.picker_rows, "words": self.words, "dialog": self,
        }, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.connect_current()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    def set_state(self, **values):
        """The window size, kept for WindowSizeButton (window_sizes.WindowSizes)."""
        self.window_state.update(values)
        self.refresh()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange:
            self._queue_window_state()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._queue_window_state()

    def showEvent(self, event):
        super().showEvent(event)
        if self.client is not None:
            self.fetch()
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def session(self):
        return self.sessions[self.current] if 0 <= self.current < len(self.sessions) else None

    def connect_current(self):
        """Talk to the chosen computer, forgetting what the last one said."""
        if self.client is not None:
            self.client.close()
            self.client = None
        self.remote, self.problem, self.note, self.draft = None, "", "", None
        self.chosen.clear()
        self.expanded.clear()
        self.panel_id, self.picker = "", None
        self.file, self.review, self.renaming = None, None, None
        self.details = None
        self.forget_pictures()
        self.panel_chosen.clear()
        session = self.session()
        if session is not None and not self.editing:
            self.client = remote.Client(session, self)
            self.client.stateReceived.connect(self.received)
            self.client.stateUnchanged.connect(self.unchanged)
            self.client.failed.connect(self.unreachable)
            self.client.actionFinished.connect(self.action_finished)
            self.client.browsed.connect(self.browsed)
            self.client.answered.connect(self.answered)
            self.client.pinned.connect(self.pinned)
            self.fetch()
            if self.isVisible():
                self.timer.start()
        else:
            self.timer.stop()
        self.refresh()

    def pinned(self, print_):
        """Keep a local network computer's certificate, now that it has shown it knows the pairing code."""
        session = self.session()
        if session is not None:
            session["fingerprint"] = print_
            remote.save_sessions(self.settings, self.sessions)

    def fetch(self):
        if self.client is not None:
            self.client.fetch_state()

    def unchanged(self):
        """The state is what was last shown (a 304): nothing is drawn again, but the computer has answered."""
        self.last_seen = time.monotonic()
        noted = self.testing is not None
        self.note_answer()
        self.follow_open()
        if noted or self.problem:
            self.problem = ""
            self.refresh()

    def received(self, answer):
        self.remote, self.problem = answer, ""
        self.last_seen = time.monotonic()
        self.note_answer()
        ids = {item["id"] for item in answer.get("items", [])}
        self.chosen &= ids
        panel = self.panel()
        self.panel_chosen &= {item["id"] for item in panel["items"]} if panel else set()
        self.follow_open()
        self.refresh()

    def note_answer(self):
        """Say how fast the computer answered, when it was asked to be tested, and keep when it last did."""
        now = time.time()
        session = self.session()
        # Kept with the computer, at most once a minute, for the tip on its button.
        if session is not None and now - float(session.get("lastSeen", 0) or 0) >= 60:
            session["lastSeen"] = now
            remote.save_sessions(self.settings, self.sessions)
        if self.testing is not None:
            took = round((self.last_seen - self.testing) * 1000)
            self.testing = None
            kind = connection_kind(True, "", self.client)
            self.note, self.note_level = (tr("Answered on the local network in {v0} ms.") if kind == tr("Local network")
                                          else tr("Answered over Tailscale in {v0} ms.") if kind == tr("Tailscale")
                                          else tr("Answered in {v0} ms.")).format(v0=took), "ready"

    def follow_open(self):
        """Ask again about the file open and the matches being reviewed, as the list is asked again."""
        if self.client is None:
            return
        if self.file is not None:
            known = ((self.file.get("details") or {}).get("artwork") or {}).get("imageKey", "")
            self.client.ask("file_details", item=self.file["id"], **({"artworkKey": known} if known else {}))
        if self.review is not None:
            self.client.ask("files_review")

    def unreachable(self, problem):
        self.remote, self.problem = None, problem
        if self.testing is not None:
            self.testing = None
            self.note, self.note_level = problem, "orange"
        self.refresh()

    def action_finished(self, ok, message):
        self.note, self.note_level = message, "ready" if ok else "orange"
        self.fetch()
        self.follow_open()
        # What an action there changed shows on the page of the item open.
        self.ask_details()
        self.refresh()

    def refresh(self):
        # What a plugin listed for the folder being browsed comes first, so the picker shows it in this same refresh.
        self.follow_plugin_listing()
        session = self.session()
        shown = self.remote or {}
        automation = shown.get("automation", {})
        connected = self.remote is not None
        if connected:
            title = tr("{v0} · MediaFlo {v1}").format(v0=shown.get("name", ""), v1=shown.get("version", ""))
        elif session is not None and not self.editing:
            title = session["name"]
        else:
            title = ""
        where = f"{session['address']}:{session['port']}" if session is not None else ""
        form = (self.draft or session if session is not None and not self.adding
                else self.draft or {"name": "", "address": "", "port": remote.DEFAULT_PORT, "code": ""})
        items = [item for item in shown.get("items", []) if self.wanted(item)]
        asking = bool(self.file_search or self.file_filter)
        # The other computer's count is for this search once its answer is (nothing was left out here); until then, or
        # from MediaFlo before 1.19.0, what is shown is all that is known.
        answered = len(items) == len(shown.get("items", []))
        matches = shown.get("itemMatches", len(items)) if asking and answered else len(items)
        state = {
            "sessions": [entry["name"] for entry in self.sessions], "current": self.current, "editing": self.editing,
            "adding": self.adding, "form": dict(form), "connected": connected, "title": title, "problem": self.problem,
            "note": self.note, "noteLevel": self.note_level, "message": shown.get("message", ""), "where": where,
            "connectionLevel": "ready" if connected else "red" if self.problem else "orange",
            "connectionKind": connection_kind(connected, self.problem, self.client),
            "connectionKindLevel": "ready" if connected and self.client is not None and self.client.secure
            else "accent" if connected else "orange" if self.problem else "muted",
            "sessionSeen": [last_seen_text(entry.get("lastSeen")) for entry in self.sessions],
            "connecting": session is not None and not connected and not self.problem and not self.editing,
            "automation": {"level": automation.get("level", "muted"), "headline": automation.get("headline", ""),
                           "details": automation.get("details", ""), "canRun": bool(automation.get("canRun")),
                           "canPause": bool(automation.get("canPause")), "paused": bool(automation.get("paused")),
                           "pause": tr("Resume automation") if automation.get("paused") else tr("Pause automation")},
            "canClear": any(not look.get("running") for look in shown.get("looks", [])),
            "fileCount": (tr("Showing {v0} of {v1}").format(v0=len(items), v1=max(matches, len(items))) if asking
                          else plural(len(items), "{v0} file", "{v0} files").format(v0=len(items)) if shown.get("itemTotal", len(items)) <= len(items)
                          else tr("The first {v0} of {v1} files").format(v0=len(items), v1=shown["itemTotal"])), "itemCount": len(items),
            "fileSearch": self.file_search, "fileFilter": self.file_filter, "fileTotal": shown.get("itemTotal", len(items)),
            "chosenText": tr("{v0} selected").format(v0=len(self.chosen)),
            "chosenCount": len(self.chosen), "allChosen": bool(items) and all(item["id"] in self.chosen or item["locked"] for item in items),
            "busy": bool(shown.get("busy")),
            "splitView": self.settings.value("remote/split_view", True, type=bool),
        }
        self.refresh_looks(shown.get("looks", []))
        item_rows = [{"itemId": item["id"], "name": item["name"], "newName": item["newName"], "level": item["level"],
                      "state": item["state"], "status": item["status"], "locked": item["locked"],
                      "score": " · ".join(part for part in (item.get("source", ""), f"{self.words['score']} {item['score']}")
                                          if part) if item.get("matched") and item.get("score") else "",
                      "chosen": item["id"] in self.chosen} for item in items]
        if item_rows != self.item_rows.rows:
            self.item_rows.sync_rows(item_rows)
        panels = shown.get("panels", [])
        panel = self.panel()
        activity = {row["key"]: row for row in shown.get("plugins", [])}
        state["panels"] = [{"id": entry["id"], "name": entry["name"], **self.panel_glyph(entry), "busy": any(key in activity for key in entry.get("activity", [])),
                            "summary": entry.get("summary", "") or next((activity[key]["detail"] for key in entry.get("activity", []) if key in activity), "")}
                           for entry in panels]
        state["panel"] = self.panel_state(panel)
        state["details"] = self.details_state(panel)
        state["picker"] = self.picker_state()
        state["file"] = self.file_state()
        state["review"] = self.review_state()
        state["rename"] = self.rename_state()
        shown_activity = [activity[key] for key in panel.get("activity", []) if key in activity] if panel else [] if panels else shown.get("plugins", [])
        plugin_rows = [{"key": row["key"], "title": row["title"], "detail": row["detail"], "busy": bool(row["busy"]),
                        "value": float(row["value"] or 0), "paused": bool(row["paused"]), "canPause": bool(row.get("canPause")),
                        "canResume": bool(row.get("canResume")), "canStop": bool(row.get("canStop"))} for row in shown_activity]
        if plugin_rows != self.plugin_rows.rows:
            self.plugin_rows.sync_rows(plugin_rows)
        panel_rows = [{"itemId": item["id"], "title": item["title"], "detail": item["detail"], "status": item["status"],
                       "level": item["level"], "progress": float(item["progress"]), "chosen": item["id"] in self.panel_chosen,
                       "image": item.get("image", ""), "badge": item.get("badge", ""), "percent": int(item.get("percent", -1)),
                       "opens": bool(item.get("opens"))}
                      for item in (panel or {}).get("items", [])]
        if panel_rows != self.panel_rows.rows:
            self.panel_rows.sync_rows(panel_rows)
        listing = (self.picker or {}).get("listing") or {}
        chosen = (self.picker or {}).get("chosen", set())
        picker_rows = [{"path": entry["path"], "name": entry["name"], "folder": True, "size": "", "chosen": entry["path"] in chosen}
                       for entry in listing.get("folders", [])]
        picker_rows += [{"path": entry["path"], "name": entry["name"], "folder": False, "size": size_text(int(entry.get("size") or 0)),
                         "chosen": entry["path"] in chosen} for entry in listing.get("files", [])
                        if self.picker["action"]["pick"] != "folder"]
        if picker_rows != self.picker_rows.rows:
            # A new folder starts at its top; choosing in the same one keeps the list where it is.
            folder = listing.get("path", "")
            if folder != getattr(self, "picker_folder", None):
                self.picker_folder = folder
                self.picker_rows.set_rows(picker_rows)
            else:
                self.picker_rows.sync_rows(picker_rows)
        state.update(self.window_state)
        if state != self._state:
            self._state = state
            self.changed.emit()

    def refresh_looks(self, looks):
        rows = []
        for number, look in enumerate(looks):
            expanded = self.expanded.get(look["key"], number == 0 or look["running"])
            rows.append(dict(heading=True, key=look["key"], label=f"{look['time']}  ·  {look['summary']}", expanded=expanded,
                             level=look["level"], status="", details="", path="", canTryNow=False))
            if expanded:
                rows.extend(dict(heading=False, key="", label=entry["name"], expanded=False, level=entry["level"],
                                 status=entry["status"], details=entry["why"], path=entry["path"], canTryNow=entry["canTryNow"])
                            for entry in look["files"])
        if rows != self.look_rows.rows:
            self.look_rows.sync_rows(rows)

    # Computers.

    @Slot(int)
    def chooseSession(self, index):
        if 0 <= index < len(self.sessions) and index != self.current:
            self.current, self.editing, self.adding = index, False, False
            self.connect_current()

    @Slot()
    def addSession(self):
        self.editing, self.adding = True, True
        self.connect_current()

    @Slot()
    def editSession(self):
        if self.session() is not None:
            self.editing, self.adding = True, False
            self.connect_current()

    @Slot()
    def cancelEdit(self):
        if self.sessions:
            self.editing = self.adding = False
            self.connect_current()

    @Slot(str, str, str, str)
    def saveSession(self, name, address, port, code):
        address = address.strip()
        if address.startswith("http://") or address.startswith("https://"):
            address = address.split("://", 1)[1].rstrip("/")
        try:
            number = int(port.strip() or remote.DEFAULT_PORT)
        except ValueError:
            number = 0
        problem = (tr("Enter the other computer's Tailscale name or address.") if not address
                   else tr("The port is a number from 1 to 65535.") if not 1 <= number <= 65535
                   else tr("Enter the pairing code from Settings → Remote access on that computer.") if not remote.clean_code(code) else "")
        if problem:
            # What was typed stays in the boxes to be put right.
            self.draft = {"name": name, "address": address, "port": port, "code": code}
            self.note, self.note_level = problem, "orange"
            self.refresh()
            return
        session = {"name": name.strip() or address, "address": address, "port": number, "code": code.strip()}
        before = self.session()
        # The certificate stays trusted while the computer is the same one, at the same address with the same code.
        if not self.adding and before is not None and before.get("fingerprint") and \
                (before["address"], before["port"], remote.clean_code(before["code"])) == (address, number, remote.clean_code(code)):
            session["fingerprint"] = before["fingerprint"]
        if self.adding or self.session() is None:
            self.sessions.append(session)
            self.current = len(self.sessions) - 1
        else:
            self.sessions[self.current] = session
        remote.save_sessions(self.settings, self.sessions)
        self.editing = self.adding = False
        self.connect_current()

    @Slot()
    def deleteSession(self):
        session = self.session()
        if session is None or QMessageBox.question(
                self, tr("Remove computer"), tr("Stop connecting to {v0}? Its MediaFlo is not changed.").format(v0=session["name"]),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        del self.sessions[self.current]
        remote.save_sessions(self.settings, self.sessions)
        self.current = min(self.current, len(self.sessions) - 1)
        self.editing = self.adding = not self.sessions
        self.connect_current()

    @Slot()
    def refreshNow(self):
        self.fetch()

    @Slot(str, str)
    def setFileView(self, search, filter_):
        """Show the files with `search` in their name, and only those needing a look, matched, or not."""
        self.file_search = search.strip()[:200]
        self.file_filter = filter_ if filter_ in ("review", "matched", "unmatched") else ""
        if self.client is not None:
            self.client.view = {"search": self.file_search, "filter": self.file_filter}
            self.fetch()
        self.refresh()

    def wanted(self, item):
        """Whether a file is one the search and filter ask for; MediaFlo 1.19.0 does this itself, earlier ones do not."""
        search = self.file_search.casefold()
        if search and search not in item["name"].casefold() and search not in item["newName"].casefold():
            return False
        return {"matched": item.get("matched"), "unmatched": not item.get("matched"),
                "review": item["level"] in ("orange", "red", "yellow")}.get(self.file_filter, True)

    @Slot(bool)
    def setSplitView(self, on):
        """Show a file beside the list in a wide window, or over it."""
        self.settings.setValue("remote/split_view", bool(on))
        self.refresh()

    @Slot(result=str)
    def fileCards(self):
        """Which of a file page's cards are open, as JSON: {"match": true, ...}, the match and changes at first."""
        return self.settings.value("remote/file_cards", '{"match": true, "changes": true}', type=str)

    @Slot(str)
    def saveFileCards(self, cards):
        try:
            chosen = json.loads(cards)
        except ValueError:
            return
        if isinstance(chosen, dict):
            self.settings.setValue("remote/file_cards", json.dumps({str(key)[:32]: bool(value) for key, value in list(chosen.items())[:20]}))

    @Slot()
    def testConnection(self):
        """Ask the computer now, and say how it answered and how quickly, or why it did not."""
        if self.client is not None:
            self.note = ""
            self.testing = time.monotonic()
            self.fetch()
            self.refresh()

    # Automation.

    def send(self, action, **values):
        if self.client is not None and self.remote is not None:
            self.note = ""
            self.client.send(action, **values)

    @Slot()
    def runNow(self):
        self.send("run_automation")

    @Slot()
    def lookAgain(self):
        self.send("look_again")

    @Slot()
    def togglePause(self):
        self.send("pause_automation", paused=not (self.remote or {}).get("automation", {}).get("paused", False))

    @Slot()
    def clearActivity(self):
        self.send("clear_activity")

    @Slot(str)
    def toggleLook(self, key):
        for number, look in enumerate((self.remote or {}).get("looks", [])):
            if look["key"] == key:
                self.expanded[key] = not self.expanded.get(key, number == 0 or look["running"])
                self.refresh()
                return

    @Slot(str)
    def tryNow(self, path):
        if QMessageBox.question(
                self, tr("Skip the waiting period?"),
                tr("Only continue if this file is finished copying or downloading:\n\n{v0}\n\n"
                   "Automation will run a normal look, but skip the waiting period for this file once. "
                   "It may rename, move, or edit the file.").format(v0=path),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            self.send("try_now", path=path)

    # The file list.

    @Slot(str)
    def toggleItem(self, identifier):
        self.chosen ^= {identifier}
        self.refresh()

    @Slot(bool)
    def chooseAll(self, chosen):
        # Every file shown, with the search and filter, not those it leaves out.
        items = [item for item in (self.remote or {}).get("items", []) if self.wanted(item)]
        self.chosen = {item["id"] for item in items if not item["locked"]} if chosen else set()
        self.refresh()

    def chosen_items(self):
        return [item["id"] for item in (self.remote or {}).get("items", []) if item["id"] in self.chosen and not item["locked"]]

    @Slot()
    def matchChosen(self):
        if chosen := self.chosen_items():
            self.send("match", items=chosen)

    @Slot()
    def applyChosen(self):
        chosen = self.chosen_items()
        name = (self.remote or {}).get("name", "")
        if chosen and QMessageBox.question(
                self, tr("Apply on {v0}?").format(v0=name),
                plural(len(chosen), "Apply {v0} file on {v1}? It is renamed, tagged, and moved as set up there. Undo is there too.",
                       "Apply {v0} files on {v1}? They are renamed, tagged, and moved as set up there. Undo is there too.").format(v0=len(chosen), v1=name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.apply(chosen)
            self.chosen.clear()
            self.refresh()

    def apply(self, items, replace=False):
        """Apply `items` there. When some would replace files already there, it asks here first, as Apply does."""
        if self.client is not None and self.remote is not None:
            self.note = ""
            self.applying = list(items)
            self.client.ask("apply", items=self.applying, **({"replace": True} if replace else {}))

    def apply_answered(self, ok, message, answer):
        confirm = answer.get("confirm")
        if not ok and isinstance(confirm, dict) and getattr(self, "applying", None):
            files = [str(text) for text in confirm.get("files", []) if isinstance(text, str)][:20]
            question = message.split("\n", 1)[0]
            details = "\n".join(files) + ("\n\n" + str(confirm.get("note", "")) if confirm.get("note") else "")
            box = QMessageBox(QMessageBox.Icon.Question, str(confirm.get("title") or tr("Replace files?")), question,
                              QMessageBox.StandardButton.Cancel, self)
            box.setInformativeText(details)
            replace = box.addButton(tr("Replace"), QMessageBox.ButtonRole.DestructiveRole)
            box.setDefaultButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is replace:
                self.apply(self.applying, replace=True)
                return
            self.applying = []
            self.note, self.note_level = tr("Nothing was applied."), "orange"
        else:
            self.applying = []
            self.note, self.note_level = message, "ready" if ok else "orange"
        self.fetch()
        self.follow_open()
        self.refresh()

    @Slot()
    def removeChosen(self):
        chosen = self.chosen_items()
        name = (self.remote or {}).get("name", "")
        if chosen and QMessageBox.question(
                self, tr("Remove files"),
                plural(len(chosen), "Remove {v0} file from the list on {v1} and discard its unapplied changes? The file on disk is not changed.",
                       "Remove {v0} files from the list on {v1} and discard their unapplied changes? The files on disk are not changed.").format(v0=len(chosen), v1=name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.send("remove", items=chosen)
            self.chosen.clear()
            self.refresh()

    # Plugins.

    @Slot(str)
    def pausePlugin(self, key):
        self.send("pause_plugin", plugin=key)

    @Slot(str)
    def resumePlugin(self, key):
        self.send("resume_plugin", plugin=key)

    @Slot(str)
    def stopPlugin(self, key):
        if QMessageBox.question(self, tr("Stop?"), tr("Stop what this plugin is doing there? Finished files are kept."),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.send("stop_plugin", plugin=key)

    # What plugins there let you see and do.

    def panel(self):
        """The plugin shown on the Plugins page: the one chosen, else the first."""
        panels = (self.remote or {}).get("panels", [])
        return next((entry for entry in panels if entry["id"] == self.panel_id), panels[0] if panels else None)

    def action_bar(self, actions):
        """A plugin's actions as the remote window shows them: its main actions as buttons, actions whose labels start
        with the same word (Rip selected titles, Rip all titles) as one menu named for that word, and past
        ACTION_BUTTONS other buttons and menus, the rest in a More menu. Each entry is {menu, label, actions, enabled}."""
        def lead(action):
            words = action["label"].split()
            return words[0].casefold() if len(words) > 1 and not action["primary"] else ""
        leads = {}
        for action in actions:
            if lead(action):
                leads[lead(action)] = leads.get(lead(action), 0) + 1
        entries, menus = [], {}
        for action in actions:
            word = lead(action)
            if leads.get(word, 0) > 1:
                if word in menus:
                    menus[word]["actions"].append(action)
                    continue
                menus[word] = {"menu": True, "label": action["label"].split()[0], "actions": [action]}
                entries.append(menus[word])
            else:
                entries.append({"menu": False, "label": action["label"], "actions": [action]})
        shown, rest, others = [], [], 0
        for entry in entries:
            if not entry["menu"] and entry["actions"][0]["primary"]:
                shown.append(entry)
            elif others < self.ACTION_BUTTONS:
                shown.append(entry)
                others += 1
            else:
                rest.extend(entry["actions"])
        if rest:
            shown.append({"menu": True, "label": self.words["moreActions"], "actions": rest, "more": True})
        for entry in shown:
            entry["enabled"] = any(action["enabled"] and not action["needsItems"] for action in entry["actions"])
            entry.setdefault("more", False)
        return shown

    def panel_glyph(self, panel):
        """A plugin's icon and brand color from the other computer, left out unless they are ones MediaFlo can draw.
        Older MediaFlo sends neither, so the same plugin installed here fills them in."""
        icon, color = panel.get("icon"), panel.get("color")
        icon = icon if isinstance(icon, str) and icon in ICONS else ""
        color = color if isinstance(color, str) and COLOR.fullmatch(color) else ""
        if not (icon and color):
            here = next((plugin for plugin in getattr(self.window, "plugins", None) or []
                         if plugin.identifier == panel.get("id")), None)
            if here is not None:
                icon, color = icon or here.icon, color or here.color
        return {"icon": icon, "color": color}

    def panel_state(self, panel):
        if panel is None:
            return {"id": "", "name": "", "icon": "", "color": "", "open": False, "remote": False, "summary": "", "settings": [], "actions": [],
                    "actionBar": [], "actionNotes": [], "itemCount": 0, "chosenCount": 0, "allChosen": False, "itemActions": False, "countText": "",
                    "busyNote": "", "posters": False, "canOpen": False}
        items = panel.get("items", [])
        actions = [{**action, "needsItems": action["items"] and not self.panel_chosen} for action in panel.get("actions", [])]
        bar = self.action_bar(actions)
        # Why a button cannot be used now; a menu's items say so in their tooltips.
        notes = [f"{entry['label']} — {entry['actions'][0]['note']}" for entry in bar
                 if not entry["menu"] and not entry["enabled"] and entry["actions"][0]["note"]]
        return {"id": panel["id"], "name": panel["name"], **self.panel_glyph(panel), "open": bool(panel.get("open")), "remote": bool(panel.get("remote")),
                "summary": panel.get("summary", ""), "settings": panel.get("settings", []),
                "actions": actions, "actionBar": bar, "actionNotes": notes,
                "itemCount": len(items), "chosenCount": len(self.panel_chosen),
                "countText": (tr("{v0} selected").format(v0=len(self.panel_chosen))
                              if self.panel_chosen else plural(len(items), "{v0} file", "{v0} files").format(v0=len(items))),
                "allChosen": bool(items) and all(item["id"] in self.panel_chosen for item in items),
                "itemActions": any(action["items"] for action in panel.get("actions", [])),
                # Poster tiles instead of rows, from MediaFlo 1.19.7 there; the rows stay for anything else.
                "posters": panel.get("layout") == "posters", "canOpen": bool((self.remote or {}).get("pluginImages")),
                # Working now, with some actions waiting until it is done: said once, above them.
                "busyNote": tr("{v0} is busy. Some of its actions wait until it is done.").format(v0=panel["name"])
                if self.panel_busy(panel) and any(not action.get("enabled", True) for action in actions) else ""}

    def panel_busy(self, panel):
        """Whether the plugin behind `panel` is at work there, as its activity in the shown state says."""
        keys = set(panel.get("activity") or [])
        return any(row.get("key") in keys for row in (self.remote or {}).get("plugins", []))

    def picker_state(self):
        picker = self.picker
        if picker is None:
            return {"open": False, "title": "", "folder": False, "path": "", "parent": "", "problem": "", "loading": False,
                    "more": False, "chosenCount": 0, "chosenText": "", "places": []}
        listing = picker.get("listing") or {}
        return {"open": True, "title": self.words["pickFolder"] if picker["action"]["pick"] == "folder" else self.words["pickFiles"],
                "action": picker["action"]["label"], "folder": picker["action"]["pick"] == "folder",
                "path": listing.get("path", picker["path"]), "parent": listing.get("parent", ""), "problem": picker["problem"],
                "loading": picker["loading"], "more": bool(listing.get("more")), "chosenCount": len(picker["chosen"]),
                "chosenText": tr("{v0} selected").format(v0=len(picker["chosen"])),
                "places": [] if picker.get("setting") else (self.remote or {}).get("places", [])}

    def send_plugin(self, action, values):
        panel = self.panel()
        if panel is not None:
            self.send(action, plugin=panel["id"], **values)

    @Slot(str)
    def choosePanel(self, identifier):
        if identifier != self.panel_id:
            self.panel_id = identifier
            self.panel_chosen.clear()
            self.picker = None
            self.details = None
            self.refresh()

    # Posters: pictures a plugin described, asked for as its tiles are shown, and the page of an item.

    def forget_pictures(self):
        self.picture_urls.clear()
        self.picture_queue.clear()
        self.picture_count = 0
        if self.view is not None:
            self.view.images.images.clear()
        self.imagesChanged.emit()

    @Property("QVariantMap", notify=imagesChanged)
    def pictures(self):
        """Where QML shows each picture asked for: by token, and "L<token>" for the large one."""
        shown = (self.panel() or {}).get("id")
        return {self.picture_key_name(key): url for key, url in self.picture_urls.items() if url and key.split("|")[0] == shown}

    @staticmethod
    def picture_key_name(key):
        _plugin, token, size = key.split("|")
        return ("L" if size == "large" else "") + token

    @Slot(str, bool)
    def wantPicture(self, token, large):
        """Ask for the picture under `token` unless it is here or on its way, as the plugin panel shown has it."""
        shown = (self.panel() or {}).get("id")
        if not token or self.client is None or not shown or "|" in token or "|" in shown:
            return
        key = f"{shown}|{token}|{'large' if large else 'small'}"
        if key in self.picture_urls:
            return
        self.picture_urls[key] = ""
        self.picture_queue.append(key)
        self.next_pictures()

    def next_pictures(self):
        while self.picture_queue and self.picture_active < self.IMAGES_AT_ONCE and self.client is not None:
            # The ones asked for last are the tiles shown now.
            key = self.picture_queue.pop()
            plugin, token, size = key.split("|")
            self.picture_active += 1
            self.client.ask_then("plugin_image", lambda ok, _message, answer, key=key, client=self.client: self.picture_came(client, key, ok, answer),
                                 plugin=plugin, image=token, size=size)

    def picture_came(self, client, key, ok, answer):
        if client is not self.client:
            return
        self.picture_active = max(0, self.picture_active - 1)
        data = str(answer.get("image", "")) if ok else ""
        image = QImage()
        if data.startswith("data:image/") and "," in data:
            try:
                image = QImage.fromData(base64.b64decode(data.split(",", 1)[1]))
            except ValueError:
                pass
        if not image.isNull() and self.view is not None:
            self.picture_count += 1
            self.picture_urls[key] = self.view.images.put(f"picture{self.picture_count}", image)
            self.keep_pictures()
        self.imagesChanged.emit()
        self.next_pictures()

    def keep_pictures(self):
        """Forget the oldest small pictures once there are many, so a long list does not fill memory."""
        small = [key for key, url in self.picture_urls.items() if url and key.endswith("|small")]
        for key in small[:max(0, len(small) - self.IMAGES_KEPT)]:
            url = self.picture_urls.pop(key)
            self.view.images.images.pop(url.split("/", 4)[-1], None)

    @Slot(str)
    def tileClicked(self, identifier):
        """A poster tile: the item's page when it has one, else choosing it for the actions that take items."""
        panel = self.panel()
        item = next((item for item in (panel or {}).get("items", []) if item["id"] == identifier), None)
        if item is None:
            return
        if item.get("opens") and (self.remote or {}).get("pluginImages"):
            self.openDetails(identifier)
        elif any(action["items"] for action in panel.get("actions", [])):
            self.togglePanelItem(identifier)

    @Slot(str)
    def openDetails(self, identifier):
        panel = self.panel()
        if panel is None or self.client is None:
            return
        self.details = {"plugin": panel["id"], "id": identifier, "data": None, "problem": ""}
        self.refresh()
        self.ask_details()

    def ask_details(self):
        details = self.details
        if details is None or self.client is None:
            return
        self.client.ask_then("plugin_details", lambda ok, message, answer, details=details: self.details_came(details, ok, message, answer),
                             plugin=details["plugin"], item=details["id"])

    def details_came(self, details, ok, message, answer):
        if details is not self.details:
            return
        page = answer.get("details")
        if isinstance(page, dict) and page.get("id") == details["id"]:
            details.update(data=page, problem="")
        elif details["data"] is None:
            details["problem"] = message or self.words["noDetails"]
        self.refresh()

    @Slot()
    def closeDetails(self):
        self.details = None
        self.refresh()

    def details_state(self, panel):
        details = self.details
        if details is None or panel is None or details["plugin"] != panel["id"]:
            return {"open": False, "loading": False, "problem": "", "title": "", "subtitle": "", "text": "", "image": "",
                    "backdrop": "", "badges": [], "sections": [], "actions": [], "id": ""}
        page = details["data"] or {}
        actions = [{**action, "enabled": action["enabled"]} for action in page.get("actions", [])]
        return {"open": True, "loading": details["data"] is None and not details["problem"], "problem": details["problem"],
                "id": details["id"], "title": page.get("title", ""), "subtitle": page.get("subtitle", ""), "text": page.get("text", ""),
                "image": page.get("image", ""), "backdrop": page.get("backdrop", ""), "badges": page.get("badges", []),
                "sections": page.get("sections", []), "actions": actions}

    @Slot(str)
    def runDetailsAction(self, key):
        panel, details = self.panel(), self.details
        action = next((action for action in ((details or {}).get("data") or {}).get("actions", []) if action["key"] == key), None)
        if panel is None or action is None or not action["enabled"]:
            return
        if action["confirm"] and QMessageBox.question(
                self, action["label"], action["confirm"], QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.send_plugin("plugin_action", {"key": key, "paths": [], "items": [details["id"]]})

    @Slot()
    def startPlugin(self):
        self.send_plugin("start_plugin", {})

    @Slot(str, "QVariant")
    def changeSetting(self, key, value):
        self.send_plugin("plugin_setting", {"key": key, "value": value})

    @Slot(str)
    def togglePanelItem(self, identifier):
        self.panel_chosen ^= {identifier}
        self.refresh()

    @Slot(bool)
    def choosePanelAll(self, chosen):
        panel = self.panel()
        self.panel_chosen = {item["id"] for item in panel["items"]} if chosen and panel else set()
        self.refresh()

    @Slot(str)
    def runPluginAction(self, key):
        panel = self.panel()
        action = next((action for action in (panel or {}).get("actions", []) if action["key"] == key), None)
        if action is None:
            return
        if action["pick"]:
            places = (self.remote or {}).get("places", [])
            self.picker = {"action": action, "path": places[0]["path"] if places else "", "listing": None, "chosen": set(),
                           "problem": "", "loading": False}
            self.browseTo(self.picker["path"])
            return
        self.finish_action(action, [])

    def finish_action(self, action, paths):
        if action["confirm"] and QMessageBox.question(
                self, action["label"], action["confirm"], QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        items = [item["id"] for item in (self.panel() or {}).get("items", []) if item["id"] in self.panel_chosen] if action["items"] else []
        self.send_plugin("plugin_action", {"key": action["key"], "paths": paths, "items": items})
        if action["items"]:
            self.panel_chosen.clear()
            self.refresh()

    # Browsing the other computer's folders for an action.

    # Browsing a plugin's folders, such as on Courier's server, for a folder setting it lets other computers browse:
    # the plugin is asked to list a folder, and what it found comes back with its panel on the next refresh.

    def plugin_setting(self, key):
        return next((setting for setting in (self.panel() or {}).get("settings", []) if setting["key"] == key), None)

    @Slot(str)
    def browseSetting(self, key):
        setting = self.plugin_setting(key)
        if setting is None or setting["type"] != "folder" or not setting.get("browse"):
            return
        self.picker = {"action": {"label": setting["label"], "pick": "folder", "extensions": []}, "setting": key,
                       "path": setting["value"], "listing": None, "chosen": set(), "problem": "", "loading": True}
        self.send_plugin("plugin_browse", {"key": key, "path": setting["value"]})
        self.refresh()

    def follow_plugin_listing(self):
        """Show what the plugin listed for the folder being browsed, and ask again soon while it is still listing."""
        picker = self.picker
        if picker is None or not picker.get("setting"):
            return
        setting = self.plugin_setting(picker["setting"])
        listing = (setting or {}).get("listing")
        if setting is None:
            self.picker = None
            return
        if listing is None:
            return
        shown = {"path": listing["path"], "parent": listing["parent"], "folders": listing["folders"], "files": [],
                 "more": listing["more"]}
        if shown != picker.get("listing"):
            picker.update(chosen=set())
        picker.update(listing=shown, path=listing["path"] or picker["path"], loading=listing["loading"], problem=listing["problem"])
        if listing["loading"] and self.client is not None:
            QTimer.singleShot(700, self.fetch)

    @Slot(str)
    def browseTo(self, path):
        if self.picker is not None and self.picker.get("setting"):
            self.picker.update(loading=True, problem="")
            self.send_plugin("plugin_browse", {"key": self.picker["setting"], "path": path})
            self.refresh()
            return
        if self.picker is None or self.client is None:
            return
        self.picker.update(loading=True, problem="")
        self.client.browse(path, self.picker["action"]["extensions"])
        self.refresh()

    def browsed(self, ok, message, listing):
        if self.picker is None:
            return
        if ok:
            self.picker.update(listing=listing, path=listing.get("path", ""), chosen=set(), loading=False, problem="")
        else:
            self.picker.update(loading=False, problem=message)
        self.refresh()

    @Slot(str)
    def togglePick(self, path):
        if self.picker is not None:
            self.picker["chosen"] ^= {path}
            self.refresh()

    @Slot()
    def usePicked(self):
        """Run the action with the files or folders chosen, or, choosing a folder, with the folder open when none is."""
        picker = self.picker
        if picker is None:
            return
        listing = picker.get("listing") or {}
        shown = [entry["path"] for entry in listing.get("folders", []) + listing.get("files", [])]
        paths = [path for path in shown if path in picker["chosen"]]
        if not paths and picker["action"]["pick"] == "folder" and listing.get("path"):
            paths = [listing["path"]]
        if not paths:
            return
        self.picker = None
        self.refresh()
        if picker.get("setting"):
            self.changeSetting(picker["setting"], paths[0])
            return
        self.finish_action(picker["action"], paths)

    @Slot()
    def closePicker(self):
        self.picker = None
        self.refresh()


    # One file on the File list page, as MediaFlo Remote on a phone shows it (see remote_files.py there).

    def answered(self, action, ok, message, answer):
        if action == "apply":
            self.apply_answered(ok, message, answer)
            return
        if action == "file_frame":
            self.frame_answered(ok, message, answer)
            return
        if action == "file_details" and self.file is not None:
            details = answer.get("details")
            if isinstance(details, dict) and details.get("id") == self.file["id"]:
                # Artwork already shown is not sent again; keep it.
                shown = (self.file.get("details") or {}).get("artwork") or {}
                artwork = details.get("artwork") or {}
                if artwork.get("imageSame") and shown.get("imageKey") == artwork.get("imageKey"):
                    artwork["image"] = shown.get("image", "")
                self.file.update(details=details, problem="")
                busy = (details.get("search") or {}).get("running") or (details.get("artworkOptions") or {}).get("running") \
                    or (details.get("frame") or {}).get("running") or details.get("posterLoading")
                if busy:
                    QTimer.singleShot(1000, self, self.follow_open)
            elif self.file.get("details") is None:
                self.file["problem"] = message or self.words["needsNewer"]
        elif action == "batch_rename_preview" and self.renaming is not None:
            preview = answer.get("preview")
            if isinstance(preview, dict) and answer.get("serial") is None:
                renaming = self.renaming
                renaming["preview"] = preview
                # It starts from the show's name the files give, as Batch rename does here.
                suggestion = preview.get("suggestion") or {}
                if not renaming["suggested"] and not renaming["pattern"] and suggestion.get("pattern"):
                    renaming.update(suggested=True, pattern=suggestion["pattern"], start=int(suggestion.get("start") or 1))
                    self.preview_rename()
                renaming["suggested"] = True
        elif action == "files_review" and self.review is not None:
            review = answer.get("review")
            if isinstance(review, dict):
                self.review["data"] = review
                for row in review.get("items", []):
                    # The best result is chosen for each file until another is.
                    self.review["chosen"].setdefault(row["id"], 0 if row.get("results") else -1)
                if review.get("running"):
                    QTimer.singleShot(1000, self, self.follow_open)
        self.refresh()

    def file_state(self):
        file = self.file
        if file is None:
            return {"open": False, "loading": False, "problem": "", "details": {}, "summaries": {}, "frame": {"open": False}}
        details = file.get("details") or {}
        return {"open": True, "loading": file.get("details") is None and not file.get("problem"), "problem": file.get("problem", ""),
                "details": details, "summaries": self.file_summaries(details),
                "frame": {"open": self.frame is not None, **(self.frame or {})}}

    @staticmethod
    def file_summaries(details):
        """What each card on the file page says while folded, as that computer words it; worked out here for a
        MediaFlo from before 1.18.3, which does not send them."""
        return details.get("summaries") or remote_files.summaries(details)

    @Slot(str, bool)
    def fileServerArt(self, kind, on):
        """Save or stop saving one kind of media server artwork there, as the Artwork tab's Save switch does."""
        self.send_file("server_art", kind=kind, on=on)
        QTimer.singleShot(300, self, self.follow_open)

    # Grab frame, as on the phone: the previews and the frame are taken on the other computer.

    @Slot()
    def openFrame(self):
        if self.file is not None and self.client is not None:
            self.frame = {"duration": 0.0, "seconds": 0.0, "preview": "", "running": True, "error": ""}
            self.client.ask("file_frame", item=self.file["id"])
            self.refresh()

    @Slot(float)
    def frameSeek(self, seconds):
        if self.frame is not None and self.file is not None and self.client is not None:
            self.frame.update(running=True)
            self.client.ask("file_frame", item=self.file["id"], seconds=max(0.0, float(seconds)))
            self.refresh()

    @Slot(float)
    def useFrame(self, seconds):
        if self.frame is not None and self.file is not None:
            self.send_file("file_frame_use", seconds=max(0.0, float(seconds)))
            self.frame = None
            self.refresh()
            QTimer.singleShot(800, self, self.follow_open)

    @Slot()
    def closeFrame(self):
        self.frame = None
        self.refresh()

    def frame_answered(self, ok, message, answer):
        if self.frame is None:
            return
        found = answer.get("frame")
        if not isinstance(found, dict):
            self.frame.update(running=False, error=message or self.words["needsNewer"])
        else:
            self.frame.update({key: found.get(key, self.frame.get(key)) for key in ("duration", "seconds", "preview", "running", "error")})
            # Asked again until the preview asked for is in.
            if found.get("running") and self.file is not None and self.client is not None:
                QTimer.singleShot(400, self, lambda: self.frame is not None and self.client is not None and self.file is not None
                                  and self.client.ask("file_frame", item=self.file["id"]))
        self.refresh()

    def review_state(self):
        review = self.review
        if review is None:
            return {"open": False, "running": False, "done": 0, "total": 0, "items": [], "count": 0}
        data = review.get("data") or {"running": True, "done": 0, "total": len(review["items"]), "items": []}
        items = []
        for row in data.get("items", []):
            chosen = review["chosen"].get(row["id"], -1)
            options = [{"value": "-1", "label": self.words["skip"]}] + [
                {"value": str(result["index"]), "label": " · ".join(str(part) for part in (
                    result["title"], result.get("year"), result.get("episode"), result.get("source"),
                    f"{self.words['score']} {result['score']}" if result.get("score") else "") if part)}
                for result in row.get("results", [])]
            items.append({**row, "chosen": str(chosen), "options": options})
        return {"open": True, "running": bool(data.get("running")), "done": data.get("done", 0), "total": data.get("total", 0),
                "items": items, "count": sum(1 for value in review["chosen"].values() if value >= 0)}

    def send_file(self, action, **values):
        if self.file is not None:
            self.send(action, item=self.file["id"], **values)

    @Slot(str)
    def openFile(self, identifier):
        self.file = {"id": identifier, "details": None, "problem": ""}
        self.refresh()
        self.follow_open()

    @Slot()
    def closeFile(self):
        self.file = None
        self.frame = None
        self.refresh()

    @Slot(str, str, int, int)
    def fileSearch(self, query, kind, season, episode):
        values = {"query": query, "kind": kind}
        if kind == "tv":
            values.update(season=season, episode=episode)
        self.send_file("file_search", **values)

    @Slot(int)
    def fileChoose(self, index):
        self.send_file("file_choose", result=index)

    @Slot(str)
    def fileRename(self, name):
        self.send_file("file_rename", filename=name)

    @Slot(str, str)
    def fileSubtitleLanguage(self, path, language):
        self.send_file("file_subtitle", subtitle=path, language=language)

    @Slot(str, str, bool)
    def fileSubtitleFlag(self, path, name, on):
        if name in ("captions", "forced"):
            self.send_file("file_subtitle", subtitle=path, **{name: on})

    @Slot(str)
    def fileArtwork(self, choice):
        self.send_file("file_artwork", choice=choice)

    @Slot()
    def fileArtworkOptions(self):
        self.send_file("file_artwork_options")

    @Slot(int)
    def fileArtworkOption(self, index):
        self.send_file("file_artwork", option=index)

    @Slot()
    def applyFile(self):
        file, name = self.file, (self.remote or {}).get("name", "")
        if file is None or QMessageBox.question(
                self, tr("Apply on {v0}?").format(v0=name),
                plural(1, "Apply {v0} file on {v1}? It is renamed, tagged, and moved as set up there. Undo is there too.",
                       "Apply {v0} files on {v1}? They are renamed, tagged, and moved as set up there. Undo is there too.").format(v0=1, v1=name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.apply([file["id"]])

    # Reviewing matches for several files before using them, as Match selected does.

    @Slot()
    def reviewMatches(self):
        chosen = self.chosen_items()
        if not chosen or self.client is None:
            return
        self.review = {"items": chosen, "data": None, "chosen": {}}
        self.send("files_search", items=chosen)
        self.refresh()

    @Slot(str, str)
    def chooseReview(self, identifier, value):
        if self.review is not None:
            try:
                self.review["chosen"][identifier] = int(value)
            except ValueError:
                return
            self.refresh()

    @Slot()
    def useReview(self):
        review = self.review
        if review is None:
            return
        choices = [{"item": identifier, "result": index} for identifier, index in review["chosen"].items() if index >= 0]
        self.review = None
        self.chosen.clear()
        if choices:
            self.send("files_choose", choices=choices)
        self.refresh()

    @Slot()
    def closeReview(self):
        self.review = None
        self.refresh()

    # Batch rename, as More ▾ → Batch rename… does on the other computer.

    SORTS = (("Original name: A–Z", "original_asc"), ("Original name: Z–A", "original_desc"), ("New name: A–Z", "new_asc"),
             ("New name: Z–A", "new_desc"), ("Original queue order", "queue"))

    def rename_state(self):
        renaming = self.renaming
        if renaming is None:
            return {"open": False, "rows": [], "pattern": "", "ready": False, "problem": "", "sorts": [], "current": -1,
                    "start": 1, "digits": 2, "step": 1, "share": True, "subtitles": False}
        preview = renaming.get("preview") or {}
        by_id = {row["id"]: row for row in preview.get("rows", [])}
        names = {item["id"]: item["name"] for item in (self.remote or {}).get("items", [])}
        rows = []
        for number, identifier in enumerate(renaming["items"], 1):
            row = by_id.get(identifier, {})
            subtitles = ", ".join(f"{entry['from']} → {entry['to']}" for entry in row.get("subtitles", []))
            rows.append({"id": identifier, "number": str(number), "original": row.get("original") or names.get(identifier, identifier),
                         "target": row.get("target", ""), "subtitles": subtitles})
        return {"open": True, "rows": rows, "pattern": renaming["pattern"], "ready": bool(preview.get("ready")),
                "problem": preview.get("problem", ""), "current": renaming["current"], "start": renaming["start"],
                "digits": renaming["digits"], "step": renaming["step"], "share": renaming["share"],
                "subtitles": bool(preview.get("subtitles")),
                "sorts": [{"label": tr(label), "value": value} for label, value in self.SORTS]}

    def preview_rename(self):
        renaming = self.renaming
        if renaming is not None and self.client is not None:
            self.client.ask("batch_rename_preview", items=renaming["items"], pattern=renaming["pattern"], step=renaming["step"],
                            share=renaming["share"])

    @Slot()
    def batchRename(self):
        chosen = self.chosen_items()
        if not chosen:
            return
        self.renaming = {"items": chosen, "queue": list(chosen), "pattern": "", "start": 1, "digits": 2, "step": 1, "share": True,
                         "preview": None, "current": -1, "suggested": False}
        self.preview_rename()
        self.refresh()

    @Slot(str)
    def setRenamePattern(self, text):
        if self.renaming is not None and text != self.renaming["pattern"]:
            self.renaming["pattern"] = text
            self.preview_rename()
            self.refresh()

    @Slot(str, int)
    def setRenameNumber(self, name, value):
        if self.renaming is not None and name in ("start", "digits", "step") and value >= (1 if name == "step" else 0):
            self.renaming[name] = value
            if name == "step":
                self.preview_rename()
            self.refresh()

    @Slot(bool)
    def setRenameShare(self, on):
        if self.renaming is not None:
            self.renaming["share"] = on
            self.preview_rename()
            self.refresh()

    def insert_rename(self, text, start, end):
        renaming = self.renaming
        if renaming is None:
            return
        pattern = renaming["pattern"]
        if start < 0:
            start = end = len(pattern)
        start, end = sorted((min(start, len(pattern)), min(max(end, 0), len(pattern))))
        self.setRenamePattern(pattern[:start] + text + pattern[end:])

    @Slot(int, int)
    def insertRenameCounter(self, start, end):
        if self.renaming is not None:
            self.insert_rename(f"<Inc Nr:{str(self.renaming['start']).zfill(self.renaming['digits'])}>", start, end)

    @Slot(int, int)
    def insertRenameOriginal(self, start, end):
        self.insert_rename("<Original>", start, end)

    @Slot(int)
    def selectRename(self, row):
        if self.renaming is not None:
            self.renaming["current"] = row if 0 <= row < len(self.renaming["items"]) else -1
            self.refresh()

    @Slot(int)
    def moveRename(self, direction):
        renaming = self.renaming
        if renaming is None:
            return
        row, items = renaming["current"], renaming["items"]
        if row < 0 or not 0 <= row + direction < len(items):
            return
        items.insert(row + direction, items.pop(row))
        renaming["current"] = row + direction
        self.preview_rename()
        self.refresh()

    @Slot(str)
    def sortRename(self, choice):
        renaming = self.renaming
        if renaming is None:
            return
        if choice == "queue":
            renaming["items"] = list(renaming["queue"])
        else:
            rows = {row["id"]: row for row in self.rename_state()["rows"]}
            column = "original" if choice.startswith("original") else "target"
            if column == "target" and not self.rename_state()["ready"]:
                self.note, self.note_level = tr("Enter a valid pattern before sorting by new name."), "orange"
                self.refresh()
                return
            renaming["items"].sort(key=lambda identifier: natural_filename_key(rows[identifier][column]), reverse=choice.endswith("desc"))
        self.preview_rename()
        self.refresh()

    @Slot()
    def renameFiles(self):
        renaming, name = self.renaming, (self.remote or {}).get("name", "")
        if renaming is None or not self.rename_state()["ready"]:
            return
        count = len(renaming["items"])
        if QMessageBox.question(
                self, tr("Rename files"),
                plural(count, "Rename {v0} selected file on {v1}, and the subtitles shown? Tags are not changed. Undo is there too.",
                       "Rename {v0} selected files on {v1}, and the subtitles shown? Tags are not changed. Undo is there too.").format(v0=count, v1=name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.send("batch_rename", items=renaming["items"], pattern=renaming["pattern"], step=renaming["step"], share=renaming["share"])
        self.renaming = None
        self.chosen.clear()
        self.refresh()

    @Slot()
    def closeRename(self):
        self.renaming = None
        self.refresh()


def ago(seconds):
    """How long ago, in a few words: just now, 40 s ago, 5 min ago, 3 h ago, or 2 d ago."""
    seconds = max(0, int(seconds))
    if seconds < 10:
        return tr("just now")
    if seconds < 60:
        return tr("{v0} s ago").format(v0=seconds)
    if seconds < 3600:
        return tr("{v0} min ago").format(v0=seconds // 60)
    if seconds < 86400:
        return tr("{v0} h ago").format(v0=seconds // 3600)
    return tr("{v0} d ago").format(v0=seconds // 86400)


def last_seen_text(when):
    """When a computer last answered, for the tip on its button."""
    try:
        when = float(when)
    except (TypeError, ValueError):
        return tr("Not seen yet")
    return tr("Last seen {v0}").format(v0=ago(time.time() - when)) if when > 0 else tr("Not seen yet")


def connection_kind(connected, problem, client):
    """How this computer reaches the one shown: on the local network, over Tailscale, connecting, or not answering."""
    if connected and client is not None:
        if str(client.session.get("address", "")).strip("[]").lower() in ("127.0.0.1", "::1", "localhost"):
            return tr("This computer")
        return tr("Local network") if client.secure else tr("Tailscale")
    return tr("Not answering") if problem else tr("Connecting")

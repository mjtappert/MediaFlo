"""AutomationFlo: how files move into, through, and out of MediaFlo on this computer, drawn as a schematic.

The graph is made of tiles in five lanes, left to right: where files come from, the plugins that prepare them, MediaFlo
itself, what sends them on, and where they end up; and the arrows between them, each saying what it carries, whether
it happens on its own or by hand, and whether something about it needs a look.

MediaFlo knows most of it itself: Automation's watch folders, the save location and its Movies and TV folders, media
server artwork, the upload plugin, metadata plugins, plugins' own watch folders, and which plugins take files from
others. Plugins say the rest, what they do and where their own files come from and go, in their manifest's "flow":

    "flow": {
      "does": "Rips discs to MKV files", "how": "MakeMKV",
      "inputs":  [{"id": "disc", "kind": "drive", "label": "Blu-ray drive", "configure": "drive"}],
      "outputs": [{"id": "rips", "kind": "folder", "label": "Rips", "path": {"setting": "outputFolder", "default": "~/Rips"},
                   "auto": true, "configure": "outputFolder"},
                  {"id": "send", "kind": "plugin", "to": {"setting": "sendTo"}, "label": "sends rips",
                   "on": {"setting": "sendTo"}}]
    }

Any text, and "on", may be given as {"setting": key, "default": value}, read from the plugin's saved settings, so the
flow stays right while the plugin's window is closed; with "is": value added, it is whether that setting is the value,
as in "on": {"setting": "saveTo", "default": "folder", "is": "beside"}. A folder that is one of Automation's watch
folders is drawn as an arrow to Watch folders rather than a tile of its own. transcoder.setFlow() replaces it at run time; MediaFlo keeps the
last one it was given. See docs/plugins.md, AutomationFlo.
"""

import json
import os
from pathlib import Path

from . import appsettings, automation, plugin_upload, plugin_watch
from .i18n import plural, tr
from .plugins import accepts_files, plugins_isolated

INPUT_KINDS = ("folder", "drive", "plugin", "manual", "queue", "server")
OUTPUT_KINDS = ("folder", "beside", "plugin", "queue", "server", "metadata")
LANES = ("sources", "plugins", "mediaflo", "deliver", "library")
MAX_ROUTES = 12
MAX_FLOW = 16384


def setting_key(identifier):
    return f"plugins/{identifier}/flow"


def _text(value, limit=80):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _value(value, limit=300):
    """A route's value as given: plain text or true/false, or {"setting": key, "default": value} to read later."""
    if isinstance(value, (str, bool)):
        return value if isinstance(value, bool) else value.strip()[:limit]
    if isinstance(value, dict) and isinstance(value.get("setting"), str) and value["setting"].strip():
        default = value.get("default", "")
        cleaned = {"setting": value["setting"].strip()[:64],
                   "default": default if isinstance(default, bool) else _text(default, limit) if isinstance(default, str) else ""}
        if isinstance(value.get("is"), (str, bool)):
            cleaned["is"] = value["is"] if isinstance(value["is"], bool) else _text(value["is"], limit)
        return cleaned
    return ""


def clean_flow(flow):
    """A plugin's flow with only what MediaFlo draws, or {} when it gives none or it isn't a map of plain values."""
    if not isinstance(flow, dict):
        return {}
    try:
        if len(json.dumps(flow)) > MAX_FLOW:
            return {}
    except (TypeError, ValueError):
        return {}
    cleaned = {"does": _text(flow.get("does"), 120), "how": _text(flow.get("how"), 60), "inputs": [], "outputs": []}
    for side, kinds in (("inputs", INPUT_KINDS), ("outputs", OUTPUT_KINDS)):
        routes = flow.get(side)
        for number, route in enumerate(routes[:MAX_ROUTES] if isinstance(routes, list) else []):
            if not isinstance(route, dict) or route.get("kind") not in kinds:
                continue
            cleaned[side].append({
                "id": _text(route.get("id"), 32) or f"{side}{number}", "kind": route["kind"],
                "label": _value(route.get("label", ""), 60), "path": _value(route.get("path", "")),
                "from": _value(route.get("from", "")), "to": _value(route.get("to", "")),
                "note": _value(route.get("note", ""), 120), "on": _value(route.get("on", True)),
                "auto": route.get("auto") is True, "configure": _text(route.get("configure"), 64)})
    return cleaned


def resolve(value, saved):
    """A route's value with a setting it names read from the plugin's saved settings; with "is", whether that setting
    is the value given."""
    if isinstance(value, dict):
        found = saved.get(value["setting"]) if isinstance(saved, dict) else None
        if found in (None, ""):
            found = value.get("default", "")
        if "is" in value:
            return found == value["is"] if isinstance(value["is"], bool) else str(found) == value["is"]
        return found if isinstance(found, bool) else str(found) if isinstance(found, (str, int, float)) else ""
    return value


def plugin_flow(settings, plugin):
    """The flow a plugin last gave with setFlow(), or else its manifest's, with its settings read in."""
    try:
        given = json.loads(settings.value(setting_key(plugin.identifier), "", type=str) or "{}")
    except ValueError:
        given = {}
    flow = clean_flow(given) if given else clean_flow(json.loads(plugin.flow) if plugin.flow else {})
    saved = settings.value(f"plugins/{plugin.identifier}/settings", {})
    saved = saved if isinstance(saved, dict) else {}
    from .plugin_i18n import translate
    for key in ("does", "how"):
        if flow.get(key):
            flow[key] = translate(plugin, flow[key])
    for side in ("inputs", "outputs"):
        for route in flow.get(side, []):
            for key in ("label", "path", "from", "to", "note", "on"):
                route[key] = resolve(route[key], saved)
            for key in ("label", "note"):
                if isinstance(route[key], str):
                    route[key] = translate(plugin, route[key])
            route["on"] = route["on"] not in (False, "", "false", "False", "0")
    return flow


def save_plugin_flow(settings, identifier, flow):
    """Keep what a plugin's window said about its flow, for while it is closed. False when it isn't a flow."""
    cleaned = clean_flow(flow)
    if not cleaned:
        return False
    settings.setValue(setting_key(identifier), json.dumps(flow))
    return True


def short_path(path):
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home + os.sep) or path == home else path


def top_folder(destination, template):
    """The folder a template's files go in at the top of the save location, such as /media/Movies for Movies/{title}."""
    first = template.strip().strip("/").split("/")[0] if template.strip() else ""
    return str(Path(destination) / first) if first and "{" not in first else destination


class Graph:
    def __init__(self):
        self.nodes, self.edges = [], []

    def node(self, identifier, lane, title, **values):
        found = next((node for node in self.nodes if node["id"] == identifier), None)
        if found is None:
            found = {"id": identifier, "lane": lane, "title": title, "kind": "folder", "icon": "folder", "detail": "", "note": "",
                     "card": "", "folders": [], "actions": [], "problem": "", "busy": False, "off": False, **values}
            self.nodes.append(found)
        return found

    def edge(self, source, target, label="", **values):
        if any(edge["from"] == source and edge["to"] == target and edge["label"] == label for edge in self.edges):
            return
        self.edges.append({"from": source, "to": target, "label": label, "manual": False, "kind": "files", "problem": "",
                           "off": False, "moving": False, **values})


def folder_entry(path, note=""):
    expanded = os.path.expanduser(path) if path else ""
    return {"path": expanded, "shown": short_path(expanded), "note": note, "exists": bool(expanded) and os.path.isdir(expanded)}


SIMPLIFY_KEY = "flow/simplify"
HELP_KEY = "flow/help_seen"


def simplify(graph):
    """Leave out what isn't happening: tiles and arrows that are turned off, and tiles left with no arrows but MediaFlo."""
    graph.edges = [edge for edge in graph.edges if not edge["off"]]
    linked = {edge["from"] for edge in graph.edges} | {edge["to"] for edge in graph.edges} | {"mediaflo"}
    hidden = [node for node in graph.nodes if node["off"] or node["id"] not in linked]
    graph.nodes = [node for node in graph.nodes if node not in hidden]
    graph.edges = [edge for edge in graph.edges if edge["from"] in {node["id"] for node in graph.nodes}
                   and edge["to"] in {node["id"] for node in graph.nodes}]
    return len(hidden)


def build(window, simple=None):
    """The AutomationFlo graph for `window`, a MediaFlo main window: {"lanes", "nodes", "edges", "summary", "empty",
    "simplified", "hidden"}. `simple` leaves out what is turned off (see simplify()); None follows the saved choice."""
    settings = window.settings
    graph = Graph()
    plugins = list(getattr(window, "plugins", []))
    by_id = {plugin.identifier: plugin for plugin in plugins}
    busy = busy_plugins(window)
    try:
        work = plugin_work(window)
    except Exception:  # noqa: BLE001  The schematic still draws without it.
        work = {}
    busy |= set(work)
    isolated = plugins_isolated(settings)

    # Files coming in.
    chosen = automation.options(settings)
    watching = chosen.enabled and bool(chosen.folders)
    watch = graph.node("watch", 0, tr("Watch folders"), icon="folder", off=not watching,
                       actions=[{"kind": "settings", "page": "automation", "label": tr("Show in Settings")}])
    watch["folders"] = [folder_entry(folder, "") for folder in chosen.folders]
    count = len(chosen.folders)
    watch["detail"] = (plural(count, "{v0} folder", "{v0} folders").format(v0=count) + " · " +
                       tr("waits {v0} min").format(v0=chosen.settle)) if count else tr("None chosen")
    watch["note"] = ", ".join(entry["shown"] for entry in watch["folders"]) if count else tr("Choose them in Settings → Automation")
    watch["card"] = (tr("Automation looks through these every {v0} minutes and adds videos once nothing in them has changed for {v1} minutes.")
                     .format(v0=chosen.interval, v1=chosen.settle) if chosen.enabled else tr("Automation is off, so these are not looked through."))
    missing = [entry["shown"] for entry in watch["folders"] if not entry["exists"]]
    if missing:
        watch["problem"] = tr("Missing: {v0}").format(v0=", ".join(missing))
    graph.edge("watch", "mediaflo", tr("new videos"), off=not watching)
    graph.node("hand", 0, tr("Added by hand"), icon="add", detail=tr("Add files · Scan folder"), note=tr("Dropped on the window, too"),
                      card=tr("Files you add, scan for, or drop on MediaFlo's window join the queue to match and apply."))
    graph.edge("hand", "mediaflo", tr("by hand"), manual=True)

    # MediaFlo itself.
    level, headline, _details, _words = window.automation_status()
    items = len(getattr(window, "items", []))
    graph.node("mediaflo", 2, "MediaFlo", kind="mediaflo", icon="", detail=plural(items, "{v0} file in the queue", "{v0} files in the queue").format(v0=items),
               note=headline, level=level, busy=bool(getattr(window, "busy", False)),
               card=tr("Files are matched, renamed, tagged, and moved here when they are applied, by hand or by Automation."),
               actions=[{"kind": "settings", "page": "output", "label": tr("Show in Settings")}])

    # Where applied files go.
    upload, target = window.upload_target() if hasattr(window, "upload_target") else (None, None)
    destination = settings.value("output/directory", "", type=str).strip()
    moving = window.move_files.isChecked() if hasattr(window, "move_files") else bool(destination)
    layout = appsettings.folder_layout(settings) if destination and moving else None
    temporary = upload is not None and not destination
    if moving and (destination or upload is not None):
        kept = tr("A temporary folder, emptied once uploaded") if temporary else ""
        for key, title, icon, template in (("movies", tr("Movies"), "folder", layout.movie if layout else ""),
                                           ("tv", tr("TV Shows"), "tv", layout.tv if layout else "")):
            path = top_folder(destination, template) if destination else ""
            collections = layout.collections if layout else ()
            graph.node(key, 4, title, icon=icon, detail=short_path(path) if path else tr("Temporary"),
                              note=kept or (tr("Collections: {v0}").format(v0=", ".join(collections)) if collections else template or ""),
                              card=tr("Applied files go here, in the folders the {v0} template names.").format(v0=title),
                              folders=[folder_entry(path, template)] if path else [],
                              actions=[{"kind": "settings", "page": "output", "label": tr("Show in Settings")}], off=temporary)
            graph.edge("mediaflo", key, tr("applied files"), off=temporary)
    else:
        graph.node("beside", 4, tr("Their own folders"), icon="folder", detail=tr("Renamed where they are"),
                   note=tr("Moving files is off"), card=tr("Applied files are renamed and tagged in the folders they are already in."),
                   actions=[{"kind": "settings", "page": "output", "label": tr("Show in Settings")}])
        graph.edge("mediaflo", "beside", tr("applied files"))
    posters, kinds = appsettings.poster_kinds(settings), appsettings.art_kinds(settings)
    if posters or kinds:
        names = [*(tr("show posters") if key == "show" else tr("season posters") for key in posters), *kinds]
        graph.node("artwork", 3, tr("Media server artwork"), icon="image", detail=", ".join(names)[:60],
                   note=tr("Saved beside the files"), card=tr("Saved beside applied files, named for your media server."),
                   actions=[{"kind": "settings", "page": "artwork", "label": tr("Show in Settings")}])
        graph.edge("mediaflo", "artwork", tr("saves"))

    # Plugins.
    for plugin in plugins:
        flow = plugin_flow(settings, plugin)
        identifier = f"plugin:{plugin.identifier}"
        uploads = upload is not None and plugin.identifier == upload.identifier
        lane = 3 if uploads or (plugin.upload is not None and not flow.get("inputs")) else 1
        doing = work.get(plugin.identifier, {})
        node = graph.node(identifier, lane, plugin.name, kind="plugin", icon=plugin.icon, color=plugin.color, plugin=plugin.identifier,
                          detail=flow.get("how") or "", note=doing.get("status") or flow.get("does") or "", busy=plugin.identifier in busy,
                          progress=doing.get("progress", -1),
                          card=flow.get("does") or "",
                          actions=[{"kind": "plugin", "plugin": plugin.identifier, "configure": "", "label": tr("Open {v0}").format(v0=plugin.name)}])
        if plugin.metadata is not None:
            node["detail"] = node["detail"] or tr("Metadata source")
            graph.edge(identifier, "mediaflo", tr("titles and artwork"), kind="metadata")
        if uploads:
            node["detail"] = node["detail"] or tr("Uploads applied files")
            ready = bool((target or {}).get("ready"))
            graph.edge("mediaflo", identifier, tr("upload"), moving=plugin.identifier in busy,
                       problem="" if ready else tr("{v0} is not set up").format(v0=plugin.name))
            if not ready:
                node["problem"] = tr("Not set up yet")
            if target and not flow.get("outputs"):
                server = graph.node(f"{identifier}:server", 4, (target or {}).get("label") or tr("Server"), icon="server",
                                    detail=(target or {}).get("kind", ""), note=tr("Through {v0}").format(v0=plugin.name))
                graph.edge(identifier, server["id"], (target or {}).get("kind", ""))
        # Its own watch folder.
        watched = plugin_watch.load(settings, plugin.identifier)
        if watched.get("enabled") and watched.get("folder"):
            folder = graph.node(f"{identifier}:watch", 0, tr("{v0} watch folder").format(v0=plugin.name), icon="folder",
                                detail=short_path(watched["folder"]), note=tr("Looked through with Automation"),
                                folders=[folder_entry(watched["folder"])],
                                actions=[{"kind": "plugin", "plugin": plugin.identifier, "configure": "watch", "label": tr("Open {v0}").format(v0=plugin.name)}])
            graph.edge(folder["id"], identifier, tr("new files"))
        # What it says it takes and makes. Routes it has turned off aren't drawn, which as plugins add up would
        # crowd the schematic with what isn't happening; its card names them instead.
        unused = []
        for side, incoming in (("inputs", True), ("outputs", False)):
            for route in flow.get(side, []):
                if route["on"]:
                    add_route(graph, plugin, identifier, route, incoming, by_id, isolated, settings, busy)
                else:
                    unused.append(route_name(route, by_id))
        unused = [name for name in unused if name]
        if unused:
            off = tr("Turned off in {v0}: {v1}").format(v0=plugin.name, v1=", ".join(unused))
            node["card"] = f"{node['card']}\n\n{off}" if node["card"] else off
        # The folders it reads from and saves to, on its own card too, so they can be opened from there.
        node["folders"] = plugin_folders(flow, watched)
        if plugin.receives and not accepts_files(settings, plugin):
            node["note"] = node["note"] or tr("Not taking files from other plugins")
    # Artwork is saved beside the applied files, so it goes wherever they do, an upload included.
    if any(node["id"] == "artwork" for node in graph.nodes):
        uploader = f"plugin:{upload.identifier}" if upload is not None else ""
        for edge in list(graph.edges):
            if edge["from"] == "mediaflo" and (edge["to"] in ("movies", "tv", "beside") or edge["to"] == uploader):
                # Quieter than the files' own arrows, and no label: the tile says it is saved beside the files.
                graph.edge("artwork", edge["to"], "", off=edge["off"], secondary=True)
    # Next to nothing set up: no watch folders and no plugins, so the schematic is only MediaFlo and its folders.
    empty = not chosen.folders and not plugins
    simple = settings.value(SIMPLIFY_KEY, False, type=bool) if simple is None else simple
    hidden = simplify(graph) if simple else 0
    route_gaps(graph)
    problems = sum(1 for node in graph.nodes if node["problem"]) + sum(1 for edge in graph.edges if edge["problem"])
    return {"lanes": [tr("Comes from"), tr("Plugins"), "MediaFlo", tr("Sends on"), tr("Ends up in")],
            "nodes": graph.nodes, "edges": graph.edges, "problems": problems, "empty": empty, "simplified": bool(simple),
            "hidden": hidden, "hiddenText": plural(hidden, "{v0} tile turned off, not shown", "{v0} tiles turned off, not shown").format(v0=hidden)
            if hidden else "",
            "summary": plural(problems, "{v0} thing needs a look", "{v0} things need a look").format(v0=problems) if problems
            else tr("Everything is set up")}


def add_route(graph, plugin, identifier, route, incoming, by_id, isolated, settings, busy):
    """Draw one of a plugin's own routes: a folder, drive, or server tile and its arrow, or an arrow to or from another
    plugin, marked when that plugin won't take the files."""
    label = route["label"] if isinstance(route["label"], str) else ""
    configure = [{"kind": "plugin", "plugin": plugin.identifier, "configure": route["configure"],
                  "label": tr("Open {v0}").format(v0=plugin.name)}] if route["configure"] else []
    off = not route["on"]
    kind = route["kind"]
    manual = not route["auto"] and kind in ("folder", "drive", "manual", "queue")
    if kind == "queue":
        if incoming:
            graph.edge("hand", identifier, label or tr("files you add"), manual=True, off=off)
        else:
            graph.edge(identifier, "mediaflo", label or tr("into the queue"), off=off, manual=not route["auto"], moving=plugin.identifier in busy)
        return
    if kind == "manual":
        graph.edge("hand", identifier, label or tr("files you add"), manual=True, off=off)
        return
    if kind == "metadata":
        graph.edge(identifier, "mediaflo", label or tr("titles and artwork"), kind="metadata", off=off)
        return
    if kind == "plugin":
        other = str(route["from"] if incoming else route["to"]).strip()
        if not other or other not in by_id:
            return
        receiver = plugin if incoming else by_id[other]
        problem = ""
        if not accepts_files(settings, receiver):
            problem = tr("{v0} isn't taking files").format(v0=receiver.name)
        elif isolated:
            problem = tr("Plugins can't send each other files")
        source, target = (f"plugin:{other}", identifier) if incoming else (identifier, f"plugin:{other}")
        graph.edge(source, target, label or (tr("sends files") if not incoming else tr("takes files")), off=off, problem=problem,
                   moving=not off and not problem and plugin.identifier in busy and not incoming)
        return
    path = str(route["path"] or "")
    # Files saved where Automation looks go on to MediaFlo from there.
    if kind == "folder" and path and not incoming and watched_folder(path, settings):
        graph.edge(identifier, "watch", label or tr("saves"), off=off, manual=manual, moving=plugin.identifier in busy)
        return
    titles = {"folder": label or short_path(path) or tr("Folder"), "drive": label or tr("Disc drive"), "server": label or tr("Server"),
              "beside": label or tr("Beside each video")}
    icons = {"folder": "folder", "drive": "disc", "server": "server", "beside": "file"}
    lane = 0 if incoming else 4
    node = graph.node(f"{identifier}:{route['id']}", lane, titles.get(kind, label), icon=icons.get(kind, "folder"),
                      detail=short_path(path) if kind in ("folder", "server") else path, note=str(route["note"] or ""),
                      folders=[folder_entry(path)] if kind == "folder" and path else [], actions=configure, off=off)
    if kind == "folder" and path and not os.path.isdir(os.path.expanduser(path)):
        node["note"] = node["note"] or tr("Made when first used")
    if incoming:
        graph.edge(node["id"], identifier, label if kind != "folder" else tr("files"), manual=manual, off=off)
    else:
        graph.edge(identifier, node["id"], {"beside": tr("beside the video"), "server": tr("sends")}.get(kind, tr("saves")), off=off,
                   manual=manual, moving=plugin.identifier in busy)


def route_name(route, by_id):
    """What a route is called on its plugin's card: its label, or what it goes to or comes from."""
    label = route["label"] if isinstance(route["label"], str) else ""
    if route["kind"] == "plugin":
        other = by_id.get(str(route["to"] or route["from"] or "").strip())
        return label or (other.name if other is not None else "")
    path = str(route["path"] or "")
    return label or (short_path(path) if path else "")


def plugin_folders(flow, watched):
    """A plugin's folders for its card: its watch folder, and each folder its flow takes files from or saves them to,
    with what it is for, such as "Rips"."""
    found, seen = [], set()
    if watched.get("enabled") and watched.get("folder"):
        found.append(folder_entry(watched["folder"], tr("Watch folder")))
    for side in ("inputs", "outputs"):
        for route in flow.get(side, []):
            path = str(route["path"] or "") if route["kind"] == "folder" and route["on"] else ""
            if path:
                found.append(folder_entry(path, route["label"] if isinstance(route["label"], str) else ""))
    unique = []
    for entry in found:
        if entry["path"] not in seen:
            seen.add(entry["path"])
            unique.append(entry)
    return unique


def watched_folder(path, settings):
    """Whether `path` is one of Automation's watch folders."""
    try:
        wanted = Path(os.path.expanduser(path)).resolve()
        return any(Path(os.path.expanduser(folder)).resolve() == wanted for folder in automation.options(settings).folders)
    except (OSError, ValueError):
        return False


def plugin_work(window):
    """{plugin ID: {"progress", "status"}} for each plugin working now, as the footer shows it: progress from 0 to 1,
    or -1 when the plugin can't say, and what it is doing."""
    found = {}
    rows = window.plugin_activity() if callable(getattr(window, "plugin_activity", None)) else []
    by_folder = {str(folder): dialog.plugin.identifier for folder, dialog in getattr(window, "plugin_dialogs", {}).items()}
    for row in rows:
        identifier = by_folder.get(str(row.get("key", "")), str(row.get("key", "")))
        found[identifier] = {"progress": -1 if row.get("busy") else round(float(row.get("value") or 0), 3),
                             "status": str(row.get("detail") or "")[:120]}
    return found


def busy_plugins(window):
    """The plugins working now: those with a background activity, and those whose window is encoding or busy."""
    found = set(plugin_upload.background_activity())
    for dialog in getattr(window, "plugin_dialogs", {}).values():
        state = getattr(dialog, "state", {})
        if state.get("busy") or state.get("pluginActivity"):
            found.add(dialog.plugin.identifier)
    return found


def order_lanes(graph):
    """Put each lane's tiles in an order that keeps arrows short: plugins that hand files to each other one under the
    next, senders first, after those that don't; then the other lanes' tiles level with what they connect to."""
    lane_of = {node["id"]: node["lane"] for node in graph.nodes}
    plugins = [node["id"] for node in graph.nodes if node["lane"] == 1]
    # Arrows that only go along with others, such as artwork beside the applied files, don't move tiles.
    main = [edge for edge in graph.edges if not edge.get("secondary")]
    inside = [(edge["from"], edge["to"]) for edge in graph.edges
              if lane_of.get(edge["from"]) == 1 and lane_of.get(edge["to"]) == 1 and edge["from"] != edge["to"]]
    # How far down a chain of plugins each one is; a loop stops counting after as many steps as there are plugins.
    rank = dict.fromkeys(plugins, 0)
    for _ in plugins:
        changed = False
        for source, target in inside:
            if rank[target] < rank[source] + 1 <= len(plugins):
                rank[target] = rank[source] + 1
                changed = True
        if not changed:
            break
    chained = {node for pair in inside for node in pair}
    order = {node_id: (node_id in chained, rank[node_id], index) for index, node_id in enumerate(plugins)}
    position = {}

    def place(lane, key):
        members = sorted((node for node in graph.nodes if node["lane"] == lane), key=key)
        for index, node in enumerate(members):
            position[node["id"]] = (index + 0.5) / len(members)
        return members

    def level(lane):
        """Sort a lane by where the tiles it connects to sit, keeping its own order where nothing is placed yet."""
        others = {}
        for edge in main:
            for mine, theirs in ((edge["from"], edge["to"]), (edge["to"], edge["from"])):
                if lane_of.get(mine) == lane and theirs in position and lane_of.get(theirs) != lane:
                    others.setdefault(mine, []).append(position[theirs])
        start = [node["id"] for node in graph.nodes if node["lane"] == lane]
        reach = {}
        for edge in main:
            for mine, theirs in ((edge["from"], edge["to"]), (edge["to"], edge["from"])):
                if lane_of.get(mine) == lane and theirs in position and lane_of.get(theirs) != lane:
                    reach.setdefault(mine, []).append(abs(lane_of[theirs] - lane))

        def key(node):
            at = (sum(others[node["id"]]) / len(others[node["id"]]) if node["id"] in others
                  else (start.index(node["id"]) + 0.5) / len(start))
            # Level with each other: the one fed from farther away goes toward the edge its arrow already runs
            # round the nearer lanes' tiles on, so the two arrows don't cross.
            far = sum(reach.get(node["id"], [0])) / len(reach.get(node["id"], [0]))
            return (round(at, 6), far if at >= 0.5 else -far, start.index(node["id"]))

        return place(lane, key)

    lanes = {2: place(2, lambda node: 0), 1: place(1, lambda node: order[node["id"]])}
    for lane in (3, 0, 4):
        lanes[lane] = level(lane)
    graph.nodes = [node for lane in sorted(lanes) for node in lanes[lane]] + [node for node in graph.nodes if node["lane"] not in lanes]


def route_gaps(graph):
    """For each arrow that skips a lane, the gap between that lane's tiles it runs through, nearest the line from its
    start to its end, so no arrow passes behind a tile."""
    order_lanes(graph)
    lanes = {}
    for node in graph.nodes:
        lanes.setdefault(node["lane"], []).append(node["id"])
    position = {node_id: (index + 0.5) / len(members) for members in lanes.values() for index, node_id in enumerate(members)}
    lane_of = {node["id"]: node["lane"] for node in graph.nodes}
    graph.edges = [edge for edge in graph.edges if edge["from"] in lane_of and edge["to"] in lane_of]
    for edge in graph.edges:
        start, end = lane_of[edge["from"]], lane_of[edge["to"]]
        # Only lanes with tiles in them are gone around; an empty one is crossed straight.
        crossed = [lane for lane in range(start + 1, end) if lanes.get(lane)]
        if crossed:
            skipped = len(lanes[crossed[0]])
            wanted = (position[edge["from"]] + position[edge["to"]]) / 2
            edge["via"] = min(skipped, max(0, round(wanted * skipped)))
            edge["viaLane"] = crossed[0]
            edge["viaEnd"] = crossed[-1]
    # Arrows through the same gap run side by side, a little apart, rather than on top of each other.
    shared = {}
    for edge in graph.edges:
        if "via" in edge:
            shared.setdefault((edge["viaLane"], edge["via"]), []).append(edge)
    for edges in shared.values():
        edges.sort(key=lambda edge: position[edge["to"]] + position[edge["from"]])
        for index, edge in enumerate(edges):
            edge["viaShift"] = round((index - (len(edges) - 1) / 2) * 26)
    # Arrows into and out of a tile spread along its side rather than meeting at one point.
    for side, key in (("from", "fromOffset"), ("to", "toOffset")):
        groups = {}
        for edge in graph.edges:
            if lane_of[edge["from"]] != lane_of[edge["to"]]:
                groups.setdefault(edge[side], []).append(edge)
        for node_id, edges in groups.items():
            other = "to" if side == "from" else "from"
            edges.sort(key=lambda edge: (lane_of[edge[other]], position[edge[other]]))
            spread = 100 if node_id == "mediaflo" else 40
            for index, edge in enumerate(edges):
                edge[key] = 0 if len(edges) == 1 else round(-spread / 2 + spread * index / (len(edges) - 1))
    for node in graph.nodes:
        node["laneIndex"] = lanes[node["lane"]].index(node["id"])
        node["laneCount"] = len(lanes[node["lane"]])

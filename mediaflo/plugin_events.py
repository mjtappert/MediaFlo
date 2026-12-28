"""Events MediaFlo tells plugin windows about, so a plugin can react without polling.

A plugin window connects to `transcoder.hostEvent(name, details)` (see docs/plugins.md). The details are built here as
plain JSON values, small enough to hand to QML, and a window only gets the events its manifest's "events" lists, or all
of them when it lists none.
"""

import json

from .core import sidecar_kind

EVENT_NAMES = ("filesAdded", "filesApplied", "automationPass", "pluginFinished")
# Most files named in one event; "count" always says how many there were.
MAX_FILES = 200


def plain(value):
    """`value` as plain JSON values, which is what QML gets."""
    return json.loads(json.dumps(value, default=str))


def file_details(item, old=None, new=None):
    """What an event says about one file MediaFlo handled: its old and new path, its kind ("movie", "tv", or
    "subtitle"/"image" for one of its own), title and year or show, season and episode, and the match's ID if known."""
    values = item.values or {}
    side = sidecar_kind(item.path)
    kind = side or item.kind
    found = {"path": str(new if new is not None else item.path), "oldPath": str(old if old is not None else item.path), "kind": kind}
    if kind == "tv":
        found.update(show=values.get("series", "") or "", season=int(values.get("season") or item.season or 0),
                     episode=int(values.get("episode") or item.episode or 0), title=values.get("title", "") or "")
        found["year"] = str(values.get("series_year", "") or "")
    elif kind == "movie":
        found.update(title=values.get("title", "") or "", year=str(values.get("year", "") or ""))
    if item.matched and item.tmdb_id not in (None, ""):
        found.update(source=item.match_source or "tmdb", id=str(item.tmdb_id))
    return found


def safe_file_details(item, old=None, new=None):
    try:
        return file_details(item, old, new)
    except Exception:
        return {"path": str(new if new is not None else item.path), "oldPath": str(old if old is not None else item.path),
                "kind": getattr(item, "kind", "")}


def files_event(files, via):
    """The details of "filesApplied": `files`, as file_details gives them (up to MAX_FILES), how many there were, and
    `via`, "window" or "automation"."""
    return {"count": len(files), "via": via, "files": files[:MAX_FILES]}


def pass_details(result, manual=False, ok=True, error=""):
    """The details of "automationPass", from an automation.PassResult."""
    # A dry run (Report only, or a preview) applied nothing; `applied` is then 0 and `files` empty.
    return {"ok": ok, "manual": bool(manual), "dryRun": bool(getattr(result, "dry_run", False)), "error": error or result.problem,
            "applied": len(result.applied), "left": len(result.left), "failed": len(result.failed),
            "waiting": result.waiting, "setAside": result.set_aside, "listed": result.listed,
            "summary": result.summary(), "files": list(result.files[:MAX_FILES])}


def wants(plugin, name):
    """Whether `plugin`'s manifest asks for the event `name`: all of them when it lists none."""
    return not plugin.events or name in plugin.events

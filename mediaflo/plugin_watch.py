"""Folders a window plugin watches for new videos, looked through with each Automation look.

A plugin turns its watch on with transcoder.setInputWatch. Each file or folder directly in the watch folder, such as
one disc's backup, is handed to the plugin once nothing in it has changed for Automation's wait time, and again only
if it changes later.
"""

import json
import os
import time
from pathlib import Path

from . import appsettings
from .core import path_key, save_location_problem
from .i18n import tr

def setting_key(identifier):
    return f"plugins/{identifier}/input_watch"


def load(settings, identifier):
    """{enabled, folder, minMinutes} as the plugin saved it, with missing or broken values filled in."""
    saved = settings.value(setting_key(identifier), {})
    if not isinstance(saved, dict):
        saved = {}
    try:
        minutes = max(0, int(saved.get("minMinutes", 0)))
    except (TypeError, ValueError):
        minutes = 0
    folder = saved.get("folder", "")
    return {"enabled": saved.get("enabled") in (True, "true"), "folder": folder if isinstance(folder, str) else "",
            "minMinutes": minutes}


def folder_problem(folder, chosen, save_directory):
    """Why `folder` cannot be watched for a plugin, or "". Automation applies what it finds in its own watched folders
    and the save location holds finished files, so a plugin's watch folder must stay apart from both."""
    if not folder or not os.path.isabs(folder):
        return tr("Choose a folder to watch.")
    path = Path(folder)
    if not path.is_dir():
        return tr("{v0} is not a folder on this computer.").format(v0=folder)
    path = path.resolve()
    others = [(Path(known), tr("Automation already watches {v0}, so its files would be applied before they are "
                                "encoded. Choose a folder Automation does not watch.")) for known in chosen.folders]
    if save_directory and not save_location_problem(save_directory):
        others.append((Path(save_directory), tr("{v0} is MediaFlo's save location. Choose a folder outside it.")))
    for other, problem in others:
        other = other.resolve()
        if path == other or other in path.parents or path in other.parents:
            return problem.format(v0=other)
    return ""


def stamp(entry):
    """[files, total size, newest change in ns] for a file, or for everything in a folder."""
    if entry.is_file():
        status = entry.stat()
        return [1, status.st_size, status.st_mtime_ns]
    count = size = newest = 0
    for root, _folders, files in os.walk(entry):
        for name in files:
            try:
                status = os.stat(os.path.join(root, name))
            except OSError:
                continue
            count += 1
            size += status.st_size
            newest = max(newest, status.st_mtime_ns)
    return [count, size, newest]


class Memory:
    """What each plugin's watch has already handed over, by path and stamp, so it is handed over once."""

    def __init__(self, path=None):
        self.path = path or appsettings.state_root() / "plugin-watch.json"
        try:
            self.handled = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.handled, dict):
                raise ValueError
        except (OSError, ValueError):
            self.handled = {}

    def seen(self, identifier, entry, current):
        return self.handled.get(identifier, {}).get(path_key(entry)) == current

    def remember(self, identifier, entry, current):
        self.handled.setdefault(identifier, {})[path_key(entry)] = current

    def save(self):
        self.handled = {identifier: {key: value for key, value in entries.items() if Path(key).exists()}
                        for identifier, entries in self.handled.items()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.handled, indent=1), encoding="utf-8")


def ready(identifier, folder, settle_minutes, memory, now=None, suffixes=None):
    """[(entry, stamp)] directly in `folder` that hold videos, have not changed for `settle_minutes`, and have not been
    handed over as they are now."""
    now = time.time() if now is None else now
    wait = settle_minutes * 60
    found = []
    try:
        entries = sorted(Path(folder).iterdir())
    except OSError:
        return []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            current = stamp(entry)
        except OSError:
            continue
        if not current[0] or memory.seen(identifier, entry, current):
            continue
        # A time further ahead than the wait is a clock that is off, as on some network drives, not a file being written.
        if -wait < current[2] / 1e9 - now <= wait:
            continue
        if suffixes is not None and not has_video(entry, suffixes):
            memory.remember(identifier, entry, current)
            continue
        found.append((entry, current))
    return found


def has_video(entry, suffixes):
    if entry.is_file():
        return entry.suffix.lower() in suffixes
    return any(Path(name).suffix.lower() in suffixes for _root, _folders, files in os.walk(entry) for name in files)

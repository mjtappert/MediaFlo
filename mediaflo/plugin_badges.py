"""Which plugin made a file, so the file list can show that plugin's badge beside it.

A plugin names its badge with the "badge" field of plugin.json. MediaFlo records each file the plugin's encoder
finishes, and files the plugin marks with transcoder.badgeFiles, and moves the record along when Apply renames or
moves the file.
"""

import json
import os
from pathlib import Path

# Records beyond this many are dropped, oldest first.
LIMIT = 5000


def store_file():
    from . import appsettings  # appsettings imports core, which records renames here.

    return appsettings.state_root() / "plugin-badges.json"


def key(path):
    return os.path.normcase(os.path.abspath(str(path)))


def load(file=None):
    """{path key: plugin ID} for the files recorded."""
    try:
        saved = json.loads((file or store_file()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    return {path: plugin for path, plugin in saved.items() if isinstance(path, str) and isinstance(plugin, str)}


def save(records, file=None):
    file = file or store_file()
    records = {path: plugin for path, plugin in records.items() if os.path.exists(path)}
    records = dict(list(records.items())[-LIMIT:])
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(file.name + ".tmp")
    temp.write_text(json.dumps(records), encoding="utf-8")
    os.replace(temp, file)


def mark(paths, identifier, file=None):
    """Record the existing files among `paths` as made by the plugin `identifier`; returns how many were recorded."""
    files = [Path(path) for path in paths if isinstance(path, str) and os.path.isabs(path) and Path(path).is_file()]
    if not files:
        return 0
    records = load(file)
    for path in files:
        records.pop(key(path), None)
        records[key(path)] = identifier
    save(records, file)
    return len(files)


def moved(old, new, file=None):
    """Carry a file's record from `old` to `new` after it was renamed or moved. Never raises: a lost badge must not
    fail an apply."""
    try:
        records = load(file)
        plugin = records.pop(key(old), None)
        if plugin is None or key(old) == key(new):
            return
        records[key(new)] = plugin
        save(records, file)
    except OSError:
        pass

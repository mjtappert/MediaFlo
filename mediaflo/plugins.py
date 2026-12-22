"""Load a trusted local plugin only when its launcher is opened."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .i18n import tr


@dataclass(frozen=True)
class Plugin:
    name: str
    entry: Path
    identifier: str = ""
    version: str = ""


def load_plugin(folder):
    if not folder:
        raise ValueError(tr("Choose a plugin folder first."))
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError(tr("Choose an existing plugin folder."))
    manifest_path = (root / "plugin.json").resolve(strict=True)
    if manifest_path.parent != root:
        raise ValueError(tr("The plugin manifest must be inside the plugin folder."))
    with manifest_path.open(encoding="utf-8") as file:
        manifest = json.load(file)
    if (not isinstance(manifest, dict) or type(manifest.get("api")) is not int or manifest["api"] != 1
            or not isinstance(manifest.get("id"), str) or not re.fullmatch(r"[a-z][a-z0-9-]*", manifest["id"])
            or not isinstance(manifest.get("name"), str) or not 1 <= len(manifest["name"].strip()) <= 24
            or not isinstance(manifest.get("entry"), str)):
        raise ValueError(tr("The plugin manifest is invalid or uses an unsupported API version."))
    entry = (root / manifest["entry"]).resolve(strict=True)
    if entry.parent != root or entry.suffix != ".qml" or not entry.is_file():
        raise ValueError(tr("The plugin must have a QML entry file inside its folder."))
    version = manifest.get("version", "")
    if not isinstance(version, str) or len(version.strip()) > 32:
        raise ValueError(tr("The plugin version must be text of at most 32 characters."))
    return Plugin(manifest["name"].strip(), entry, manifest["id"], version.strip())


def load_plugins(folder):
    """Accept an individual plugin or a folder of immediate plugin subfolders."""
    if not folder:
        raise ValueError(tr("Choose a plugin folder first."))
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError(tr("Choose an existing plugin folder."))
    if (root / "plugin.json").exists():
        return [load_plugin(root)]
    plugins = {}
    for child in sorted(root.iterdir()):
        if child.is_symlink() or not child.is_dir() or not (child / "plugin.json").is_file():
            continue
        plugin = load_plugin(child)
        if plugin.identifier in plugins:
            raise ValueError(tr("Duplicate plugin ID: {v0}").format(v0=plugin.identifier))
        plugins[plugin.identifier] = plugin
    if not plugins:
        raise ValueError(tr("No plugin manifests were found in this folder."))
    return sorted(plugins.values(), key=lambda plugin: (plugin.name.casefold(), plugin.identifier))

"""Load a trusted local plugin only when its launcher is opened."""

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .i18n import tr
from .icons import DRAWINGS


@dataclass(frozen=True)
class Plugin:
    name: str
    entry: Path
    identifier: str = ""
    version: str = ""
    icon: str = ""
    # The public GitHub repository, as owner/name, whose latest release MediaFlo offers as an update.
    updates: str = ""
    logo: Path | None = None
    destination: Path | None = None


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
    icon = manifest.get("icon", "")
    if not isinstance(icon, str) or (icon and icon not in DRAWINGS):
        raise ValueError(tr("The plugin icon must be a supported MediaFlo icon name."))
    updates = manifest.get("updates", "")
    if not isinstance(updates, str) or (updates and not REPOSITORY.fullmatch(updates.strip())):
        raise ValueError(tr("The plugin updates field must be a GitHub repository written as owner/name."))
    logo = manifest.get("logo", "")
    if not isinstance(logo, str):
        raise ValueError(tr("The plugin logo must name an image file inside the plugin folder."))
    logo_path = None
    if logo:
        try:
            logo_path = (root / logo).resolve(strict=True)
        except OSError as error:
            raise ValueError(tr("The plugin logo must name an image file inside the plugin folder.")) from error
        if (root not in logo_path.parents or not logo_path.is_file()
                or logo_path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".svg")):
            raise ValueError(tr("The plugin logo must name an image file inside the plugin folder."))
    destination = manifest.get("destination", "")
    if not isinstance(destination, str):
        raise ValueError(tr("The plugin destination must name a Python file inside the plugin folder."))
    destination_path = None
    if destination:
        try:
            destination_path = (root / destination).resolve(strict=True)
        except OSError as error:
            raise ValueError(tr("The plugin destination must name a Python file inside the plugin folder.")) from error
        if (root not in destination_path.parents or not destination_path.is_file()
                or destination_path.suffix.lower() != ".py"):
            raise ValueError(tr("The plugin destination must name a Python file inside the plugin folder."))
    return Plugin(manifest["name"].strip(), entry, manifest["id"], version.strip(), icon, updates.strip(), logo_path,
                  destination_path)


REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")


def repository(text):
    """owner/name from what someone types or pastes: owner/name itself, or a github.com link to the repository or any
    page in it. Blank stays blank; anything else raises ValueError."""
    text = (text or "").strip()
    if not text:
        return ""
    match = re.fullmatch(r"(?:(?:https?://)?(?:www\.)?github\.com/)?([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?(?:[/?#].*)?", text)
    if not match or match.group(2) in (".", ".."):
        raise ValueError(tr("Enter a GitHub repository as owner/name or as its github.com link."))
    return f"{match.group(1)}/{match.group(2)}"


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


def update_key(identifier):
    """The setting holding the GitHub repository a plugin updates from, when Settings → Plugins changes or sets it."""
    return f"plugins/updates/{identifier}"


def configured_plugins(settings, installed):
    """The plugins MediaFlo offers: those in the folder chosen in Settings, then those installed from GitHub into
    `installed`, MediaFlo's own folder, whose IDs the chosen folder does not already use. Each plugin updates from
    the repository saved for it in Settings, or else the one its manifest names."""
    if not settings.value("plugins/enabled", False, type=bool):
        return []
    folder = settings.value("plugins/folder", "", type=str).strip()
    plugins = load_plugins(folder) if folder else []
    used = {plugin.identifier for plugin in plugins}
    if Path(installed).is_dir() and any((child / "plugin.json").is_file() for child in Path(installed).iterdir()):
        plugins += [plugin for plugin in load_plugins(installed) if plugin.identifier not in used]
    return [replace(plugin, updates=settings.value(update_key(plugin.identifier), plugin.updates, type=str))
            if settings.contains(update_key(plugin.identifier)) else plugin for plugin in plugins]

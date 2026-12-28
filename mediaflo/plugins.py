"""Load a trusted local plugin only when its launcher is opened."""

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

from . import __version__
from .i18n import tr
from .icons import DRAWINGS, ICONS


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
    # A Python adapter that uploads the files Apply and Automation write, such as to a server.
    upload: Path | None = None
    # Whether the plugin works in the background, so MediaFlo should stay running in the system tray.
    tray: bool = False
    # The plugin's brand color as #rrggbb, washed softly over its header button; "" for the standard button.
    color: str = ""
    # Extra entries for the plugin's header button menu, as (id, text, icon, when) tuples. "when" is "" for always or
    # "uploadReady" for while the plugin is the chosen, ready upload target.
    menu: tuple = ()
    # "alpha", "beta", or "rc" before the plugin is stable, shown as a badge beside its name; "" when stable.
    stage: str = ""
    # A Python adapter that supplies titles, details, and artwork as a metadata source beside the built-in ones.
    metadata: Path | None = None
    # Short text, such as the plugin's name, shown beside the files the plugin made in the file list; "" for none.
    badge: str = ""
    # Whether the plugin can be added to the app launcher and opened on its own, with MediaFlo in the system tray.
    app: bool = False
    # The oldest MediaFlo version the plugin works with, such as "1.14.5"; "" for any.
    requires: str = ""
    # A Python adapter whose action() and query() do the plugin's own work, such as reading files, on a worker thread,
    # without making it a destination or a source.
    worker: Path | None = None
    # Whether other plugins may send the plugin files, such as finished rips to an encoder, with sendFiles.
    receives: bool = False
    # What the plugin does and where its files come from and go, for AutomationFlo, as JSON (see flow.py); "" for none.
    flow: str = ""
    # The size the plugin's window first opens at, before the user picks one: "small", "standard", or "large".
    window: str = "standard"
    # The host events the plugin wants (see plugin_events.py); empty for all of them.
    events: tuple = ()


ISOLATE_KEY = "plugins/isolated"


def plugins_isolated(settings):
    """Whether plugins are kept from sending each other files: on until the user turns it off, in Settings or when a
    plugin asks."""
    return settings.value(ISOLATE_KEY, True, type=bool)


def accepts_files(settings, plugin):
    """Whether the user lets other plugins send `plugin` files: it must take them, and they must have said yes in it."""
    return plugin.receives and settings.value(f"plugins/{plugin.identifier}/accepts_files", False, type=bool)


# The built-in metadata sources' IDs, which a plugin that supplies metadata cannot use.
BUILT_IN_SOURCES = ("tmdb", "tvdb", "tvmaze")


# The plugin API this MediaFlo speaks: a manifest's "api". Features added within it are told apart by the manifest's
# "mediaflo" field, the oldest MediaFlo a plugin works with, and in the window by transcoder.state.mediafloVersion.
PLUGIN_API = 1


class NeedsNewerMediaFlo(ValueError):
    """The plugin's manifest asks for a newer MediaFlo than this one."""


def adapter_path(root, manifest, field, message):
    """The Python file a manifest field names inside the plugin folder, or None when the field is blank."""
    name = manifest.get(field, "")
    if not isinstance(name, str):
        raise ValueError(message)
    if not name:
        return None
    try:
        path = (root / name).resolve(strict=True)
    except OSError as error:
        raise ValueError(message) from error
    if root not in path.parents or not path.is_file() or path.suffix.lower() != ".py":
        raise ValueError(message)
    return path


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
    if isinstance(manifest, dict) and type(manifest.get("api")) is int and manifest["api"] > PLUGIN_API:
        name = manifest.get("name") if isinstance(manifest.get("name"), str) else manifest.get("id", "")
        raise NeedsNewerMediaFlo(tr("{v0} uses plugin API {v1}, which this MediaFlo does not have yet. Update MediaFlo, then install "
                                    "the plugin again.").format(v0=str(name).strip() or tr("This plugin"), v1=manifest["api"]))
    if (not isinstance(manifest, dict) or type(manifest.get("api")) is not int or manifest["api"] != PLUGIN_API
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
    requires = manifest.get("mediaflo", "")
    if not isinstance(requires, str) or (requires and not VERSION.fullmatch(requires.strip())):
        raise ValueError(tr("The plugin mediaflo field must be the oldest MediaFlo version it works with, such as 1.14.5."))
    requires = requires.strip()
    if requires and version_numbers(requires) > version_numbers(__version__):
        raise NeedsNewerMediaFlo(tr("{v0} {v1} needs MediaFlo {v2} or later. Update MediaFlo, then install the plugin again.").format(
            v0=manifest["name"].strip(), v1=version.strip(), v2=requires).replace("  ", " "))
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
    symbol = manifest.get("symbol", "")
    if symbol:
        icon = load_symbol(root, manifest["id"], symbol)
    destination_path = adapter_path(root, manifest, "destination",
                                    tr("The plugin destination must name a Python file inside the plugin folder."))
    upload_path = adapter_path(root, manifest, "upload", tr("The plugin upload adapter must name a Python file inside the plugin folder."))
    metadata_path = adapter_path(root, manifest, "metadata",
                                 tr("The plugin metadata adapter must name a Python file inside the plugin folder."))
    worker_path = adapter_path(root, manifest, "worker", tr("The plugin worker must name a Python file inside the plugin folder."))
    if worker_path is not None and upload_path is not None:
        raise ValueError(tr("A plugin can name an upload adapter or a worker, not both."))
    if metadata_path is not None and manifest["id"] in BUILT_IN_SOURCES:
        raise ValueError(tr("A plugin that supplies metadata cannot use the ID of a built-in source: tmdb, tvdb, or tvmaze."))
    tray = manifest.get("tray", False)
    if not isinstance(tray, bool):
        raise ValueError(tr("The plugin tray field must be true or false."))
    color = manifest.get("color", "")
    if not isinstance(color, str) or (color and not COLOR.fullmatch(color.strip())):
        raise ValueError(tr("The plugin color must be written as #rrggbb."))
    stage = manifest.get("stage", "")
    if stage not in STAGES:
        raise ValueError(tr("The plugin stage must be alpha, beta, or rc, or left out once the plugin is stable."))
    badge = manifest.get("badge", "")
    if not isinstance(badge, str) or len(badge.strip()) > 12:
        raise ValueError(tr("The plugin badge must be text of at most 12 characters."))
    app = manifest.get("app", False)
    if not isinstance(app, bool) or (app and not tray):
        raise ValueError(tr("The plugin app field must be true or false, and an app plugin must also set tray to true."))
    receives = manifest.get("receives", False)
    if not isinstance(receives, bool):
        raise ValueError(tr("The plugin receives field must be true or false."))
    window = manifest.get("window", "standard")
    if window not in ("small", "standard", "large"):
        raise ValueError(tr("The plugin window field must be small, standard, or large."))
    from .plugin_events import EVENT_NAMES
    events = manifest.get("events", [])
    if not isinstance(events, list) or any(name not in EVENT_NAMES for name in events):
        raise ValueError(tr("The plugin events field must list event names MediaFlo knows. See the plugin guide."))
    from .flow import clean_flow
    flow = manifest.get("flow")
    if flow is not None and not clean_flow(flow):
        raise ValueError(tr("The plugin flow must be a map with what it does and its inputs and outputs. See AutomationFlo in the plugin guide."))
    return Plugin(manifest["name"].strip(), entry, manifest["id"], version.strip(), icon, updates.strip(), logo_path,
                  destination_path, upload_path, tray, color.strip().lower(), menu_entries(manifest.get("menu", [])),
                  stage, metadata_path, badge.strip(), app, requires, worker_path, receives,
                  json.dumps(flow) if flow is not None else "", window, tuple(dict.fromkeys(events)))


MENU_CONDITIONS = ("", "uploadReady")
# Release candidate ("rc", MediaFlo 1.19.7): nearly done, being checked before it's called stable.
STAGES = ("", "alpha", "beta", "rc")


def menu_entries(entries):
    """The manifest's `menu`: up to four {"id", "text", "icon", "when"} entries for the plugin's header button."""
    message = tr("The plugin menu must list up to four entries, each with an id, text, and optionally an icon and when.")
    if not isinstance(entries, list) or len(entries) > 4:
        raise ValueError(message)
    found = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(message)
        identifier, text = entry.get("id"), entry.get("text")
        icon, when = entry.get("icon", ""), entry.get("when", "")
        if (not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", identifier)
                or not isinstance(text, str) or not 1 <= len(text.strip()) <= 40
                or not isinstance(icon, str) or (icon and icon not in DRAWINGS)
                or when not in MENU_CONDITIONS or any(identifier == other[0] for other in found)):
            raise ValueError(message)
        found.append((identifier, text.strip(), icon, when))
    return tuple(found)


def load_symbol(root, identifier, name):
    """Register the plugin's own line icon, an SVG drawn in currentColor, as `plugin-<id>` among MediaFlo's icons, so
    its button, menus, and tray entry draw it in the theme's text color like the built-in icons. Returns its name."""
    message = tr("The plugin symbol must name an SVG file inside the plugin folder that draws in currentColor.")
    if not isinstance(name, str):
        raise ValueError(message)
    try:
        path = (root / name).resolve(strict=True)
        text = path.read_text(encoding="utf-8") if root in path.parents and path.is_file() and path.suffix.lower() == ".svg" \
            and path.stat().st_size <= 16_384 else ""
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(message) from error
    if "<svg" not in text or "currentColor" not in text:
        raise ValueError(message)
    icon = f"plugin-{identifier}"
    ICONS[icon] = text.strip().replace("currentColor", "COLOR")
    return icon


COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
VERSION = re.compile(r"\d+(\.\d+){0,2}")


def version_numbers(text):
    """A version such as 1.14.5 as (1, 14, 5), for comparing versions."""
    numbers = [int(number) for number in re.findall(r"\d+", text)[:3]]
    return tuple(numbers + [0] * (3 - len(numbers)))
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
        try:
            plugin = load_plugin(child)
        except NeedsNewerMediaFlo:
            # Left for a later MediaFlo, such as after going back a version, without hiding the other plugins.
            continue
        if plugin.identifier in plugins:
            raise ValueError(tr("Duplicate plugin ID: {v0}").format(v0=plugin.identifier))
        plugins[plugin.identifier] = plugin
    if not plugins:
        raise ValueError(tr("No plugin manifests were found in this folder."))
    return sorted(plugins.values(), key=lambda plugin: (plugin.name.casefold(), plugin.identifier))


# Plugin IDs, separated by commas, in the order their buttons appear.
ORDER_KEY = "plugins/order"
# A folder, such as Downloads, where release .zip files of installed plugins are found as updates.
UPDATE_FOLDER_KEY = "plugins/update_folder"
# Plugin IDs, separated by commas, turned off in Settings → Plugins: installed, but left out until turned back on.
OFF_KEY = "plugins/off"


def turned_off(settings):
    """The IDs of the plugins turned off in Settings → Plugins."""
    return {identifier for identifier in settings.value(OFF_KEY, "", type=str).split(",") if identifier}


def tray_key(identifier):
    """The plugin version MediaFlo last turned on the tray for, so it does so once per install or update and turning it
    off in between is respected."""
    return f"plugins/{identifier}/tray_enabled"


def update_key(identifier):
    """The setting holding the GitHub repository a plugin updates from, when Settings → Plugins changes or sets it."""
    return f"plugins/updates/{identifier}"


def configured_plugins(settings, installed, include_off=False):
    """The plugins MediaFlo offers: those in the folder chosen in Settings, then those installed from GitHub into
    `installed`, MediaFlo's own folder, whose IDs the chosen folder does not already use, leaving out those turned off
    unless `include_off`, as Settings → Plugins lists them. Each plugin updates from the repository saved for it in
    Settings, or else the one its manifest names."""
    if not settings.value("plugins/enabled", False, type=bool):
        return []
    folder = settings.value("plugins/folder", "", type=str).strip()
    plugins = load_plugins(folder) if folder else []
    used = {plugin.identifier for plugin in plugins}
    if Path(installed).is_dir() and any((child / "plugin.json").is_file() for child in Path(installed).iterdir()):
        plugins += [plugin for plugin in load_plugins(installed) if plugin.identifier not in used]
    plugins = [replace(plugin, updates=settings.value(update_key(plugin.identifier), plugin.updates, type=str))
               if settings.contains(update_key(plugin.identifier)) else plugin for plugin in plugins]
    if not include_off:
        off = turned_off(settings)
        plugins = [plugin for plugin in plugins if plugin.identifier not in off]
    return order_plugins(plugins, saved_order(settings))


def saved_order(settings):
    """The plugin IDs in the order chosen in Settings → Plugins."""
    return [identifier for identifier in settings.value(ORDER_KEY, "", type=str).split(",") if identifier]


def order_plugins(plugins, order):
    """`plugins` with those named in `order` first, in that order, then the rest as they were."""
    rank = {identifier: index for index, identifier in enumerate(order)}
    return sorted(plugins, key=lambda plugin: rank.get(plugin.identifier, len(rank)))

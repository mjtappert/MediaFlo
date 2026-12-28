"""Plugins, and MediaFlo's own tools, in the app launcher. A plugin whose plugin.json sets "app" can be added as an app of its own: a menu entry on
Linux, or a Start menu shortcut on Windows, named and drawn like the plugin. It starts MediaFlo with --plugin, which
opens only the plugin's window and keeps MediaFlo in the system tray, or hands the request to the MediaFlo already
running. RenameFlo, the batch renamer, can be added the same way, as a Tool, which starts MediaFlo with --tool."""

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QImage, QPainter

from . import autostart

MARKER = "X-MediaFlo-Managed=true"


class Tool:
    """One of MediaFlo's own windows as an app: it looks like a plugin to this module, with a name, an identifier, and a
    logo, and starts MediaFlo with --tool."""

    flag = "--tool"
    kind = "tool"
    app = True

    def __init__(self, identifier, name, logo):
        self.identifier = identifier
        self.name = name
        self.logo = Path(logo)


def renameflo():
    return Tool("renameflo", "RenameFlo", Path(__file__).parent / "assets" / "renameflo.svg")


def tools():
    return [renameflo()]


def kind(app):
    return getattr(app, "kind", "plugin")


def supported(system=None):
    system = system or sys.platform
    return system.startswith("linux") or system == "win32"


def command(identifier, flag="--plugin"):
    """The program and arguments that open the plugin (or, with --tool, the tool) as an app."""
    return [*autostart.command()[:-1], flag, identifier]


def app_command(app):
    return command(app.identifier, getattr(app, "flag", "--plugin"))


def applications_folder():
    base = os.environ.get("XDG_DATA_HOME", "")
    base = Path(base) if base and Path(base).is_absolute() else Path.home() / ".local" / "share"
    return base / "applications"


def start_menu_folder():
    return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def icon_folder():
    from . import appsettings

    return appsettings.state_root() / "app-icons"


def entry_path(plugin, system=None):
    if (system or sys.platform) == "win32":
        return start_menu_folder() / f"{safe_name(plugin.name)}.lnk"
    return applications_folder() / f"mediaflo-{kind(plugin)}-{plugin.identifier}.desktop"


def safe_name(name):
    return "".join(character for character in name if character not in '<>:"/\\|?*').strip() or "MediaFlo app"


def save_icon(plugin, suffix):
    """The plugin's logo drawn at 256 pixels into MediaFlo's app data, as a PNG for Linux or an ICO for Windows, so the
    entry keeps its icon whatever happens to the plugin's folder. None when the plugin has no logo."""
    if plugin.logo is None:
        return None
    image = QImage(256, 256, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QIcon(str(plugin.logo)).paint(painter, 0, 0, 256, 256)
    painter.end()
    if image.isNull():
        return None
    path = icon_folder() / f"{plugin.identifier}{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path if image.save(str(path)) else None


def desktop_entry(plugin, icon=None):
    folder = autostart.project_folder()
    return ("[Desktop Entry]\nType=Application\n"
            f"Name={plugin.name}\nComment={plugin.name} in MediaFlo\n"
            f"Exec={' '.join(autostart.desktop_argument(part) for part in app_command(plugin))}\n"
            + (f"Path={folder}\n" if folder else "")
            + f"Icon={icon or 'mediaflo'}\nTerminal=false\nCategories=AudioVideo;Video;\n"
            f"X-MediaFlo-{kind(plugin).title()}={plugin.identifier}\n{MARKER}\n")


def added(plugin, system=None):
    return entry_path(plugin, system).is_file()


def set_added(plugin, on, system=None):
    """Add or remove the plugin's app entry. Raises OSError if it cannot be written, or if an entry MediaFlo did not
    write is in the way."""
    system = system or sys.platform
    if not supported(system):
        raise OSError("Adding plugins to the app launcher is not available on this system.")
    path = entry_path(plugin, system)
    if system == "win32":
        if on:
            from . import windows_identity

            parts = app_command(plugin)
            folder = autostart.project_folder()
            wanted = (str(parts[0]), subprocess.list2cmdline(parts[1:]), str(folder or ""),
                      str(save_icon(plugin, ".ico") or parts[0]), windows_identity.app_id(plugin))
            if path.is_file():
                try:
                    if windows_identity.read_shortcut(path) == wanted:
                        return
                except OSError:
                    pass
            path.parent.mkdir(parents=True, exist_ok=True)
            windows_identity.write_shortcut(path, *wanted)
            if not path.is_file():
                raise OSError(f"Could not create {path}")
        else:
            path.unlink(missing_ok=True)
        return
    if path.exists() and MARKER not in path.read_text(encoding="utf-8", errors="replace").splitlines():
        raise FileExistsError(f"Not changing an app entry MediaFlo did not write: {path}")
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(desktop_entry(plugin, save_icon(plugin, ".png")), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def refresh(plugins, system=None):
    """Rewrite the entries of the plugins already added, so a moved MediaFlo or an updated plugin's name and logo carry
    over. Problems are left for the next time."""
    for plugin in [*plugins, *tools()]:
        if plugin.app and supported(system):
            try:
                if added(plugin, system):
                    set_added(plugin, True, system)
            except OSError:
                pass


"""What the builds leave out of the Qt that PySide6 brings, the same way on Windows, macOS, and Linux.

PyInstaller collects every plugin of each type a Qt module may load, and every translation of each Qt module. MediaFlo
and the plugins that run inside it use a small part: QML on the desktop (xcb, Wayland, Windows, macOS, and offscreen
for tests and the smoke test), PNG, JPEG, GIF, WebP, ICO, and SVG pictures, HTTPS, and Qt's own text in MediaFlo's four
languages. The rest is left out here:

- translations for languages MediaFlo has no catalog for (MediaFlo loads qtbase_<language> only);
- plugins for boards without a desktop (EGLFS, linuxfb, VNC, evdev input), QML debugging and profiling, the GTK 3
  platform theme (which also brought in GTK and the libraries it needs, about 60 MB; the XDG desktop portal theme
  stays), and picture formats nothing here reads (ICNS, TGA, TIFF, WBMP);
- the software OpenGL renderer on Windows (opengl32sw.dll, about 20 MB): MediaFlo's QML runs on Direct3D 11, which
  Windows can do in software too;
- Qt Quick Controls' designer files and PySide6's typing stubs.

`install()` wraps PyInstaller's plugin collection, which has to run before it follows each plugin's libraries, so the
libraries only an excluded plugin needs go too. `prune(entries)` filters the lists of data files and libraries that
come out. A build's spec calls both; see the build scripts.
"""

import re
from pathlib import Path

LANGUAGES = ("en", "fr", "es", "de")
# Plugin folders under Qt's plugins folder, and the plugin files (by name, without lib prefix or extension) never wanted.
UNUSED_PLUGIN_FOLDERS = {"qmltooling", "egldeviceintegrations", "generic", "sqldrivers", "designer"}
UNUSED_PLUGINS = {
    "platforms": {"qeglfs", "qlinuxfb", "qminimalegl", "qminimal", "qvkkhrdisplay", "qvnc", "qdirect2d"},
    "platformthemes": {"qgtk3"},
    "imageformats": {"qicns", "qtga", "qtiff", "qwbmp"},
}
_TRANSLATION = re.compile(r"_([a-z]{2,3}(?:_[A-Z]{2})?)\.qm$")
_UNUSED_FILES = {"opengl32sw.dll"}


def _plugin_name(path):
    """('platforms', 'qxcb') for .../plugins/platforms/libqxcb.so, qwindows.dll, or libqcocoa.dylib."""
    path = Path(path)
    name = path.name.split(".")[0]
    name = name[3:] if name.startswith("lib") else name
    # Debug builds on Windows are qwindowsd.dll beside qwindows.dll; the release one is wanted.
    return path.parent.name, name


def unused(path):
    """Whether a file under Qt's folders is one the builds leave out. `path` is a source or destination path."""
    path = Path(path)
    parts = path.parts
    if path.name.lower() in _UNUSED_FILES:
        return True
    if "plugins" in parts:
        folder, name = _plugin_name(path)
        return folder in UNUSED_PLUGIN_FOLDERS or name in UNUSED_PLUGINS.get(folder, ())
    found = _TRANSLATION.search(path.name)
    if found and "translations" in parts:
        return found.group(1).split("_")[0] not in LANGUAGES
    if path.suffix == ".pyi" and "PySide6" in parts:
        return True
    if "designer" in parts and "QtQuick" in parts and "Controls" in parts:
        return True
    return False


def prune(entries):
    """`entries`, the (destination, source, kind) tuples of an Analysis's binaries or datas, without the unused files."""
    return [entry for entry in entries if not (unused(entry[0]) or unused(entry[1]))]


def install():
    """Make PyInstaller's Qt hooks skip the unused plugins; called in the spec, before Analysis runs the hooks."""
    from PyInstaller.utils.hooks.qt import pyside6_library_info

    if getattr(pyside6_library_info, "_mediaflo_pruned", False):
        return
    collect = pyside6_library_info.collect_plugins

    def collect_plugins(plugin_type):
        return [entry for entry in collect(plugin_type) if not any(unused(part) for part in entry[:2])]

    pyside6_library_info.collect_plugins = collect_plugins
    pyside6_library_info._mediaflo_pruned = True

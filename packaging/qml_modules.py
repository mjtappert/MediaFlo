"""The Qt QML modules MediaFlo's panels need, so the builds bundle those and not every module PySide6 ships.

PyInstaller collects every QML module it finds, and with them the Qt libraries they load, among them Qt WebEngine's
Chromium, Qt Quick 3D, and every Controls style; MediaFlo uses none of those. Starting from the modules MediaFlo's QML
files import, this follows what each module's qmldir file and QML files import or depend on. Imports marked optional
are left out: QtQuick.Controls lists every style that way, and MediaFlo picks its own.
"""

import re
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "mediaflo" / "assets" / "qml"
_QML_IMPORT = re.compile(r"^\s*import\s+([A-Za-z_][\w.]*)", re.MULTILINE)
_QMLDIR_LINK = re.compile(r"^\s*(?:default\s+)?(?:import|depends)\s+([A-Za-z_][\w.]*)", re.MULTILINE)


def imports_in(folder):
    """The modules the QML files directly in `folder` import, and those its qmldir imports or depends on."""
    names = set()
    for path in folder.glob("*.qml"):
        names.update(_QML_IMPORT.findall(path.read_text(encoding="utf-8", errors="replace")))
    qmldir = folder / "qmldir"
    if qmldir.is_file():
        names.update(_QMLDIR_LINK.findall(qmldir.read_text(encoding="utf-8", errors="replace")))
    return names


def needed_modules(qml_root, assets=ASSETS):
    """The qmldir files under `qml_root`, Qt's QML folder, for the modules MediaFlo's QML in `assets` needs."""
    qml_root = Path(qml_root)
    pending = set()
    for folder in {path.parent for path in Path(assets).rglob("*.qml")} | {path.parent for path in Path(assets).rglob("qmldir")}:
        pending |= imports_in(folder)
    found = {}
    while pending:
        name = pending.pop()
        if name in found:
            continue
        qmldir = qml_root.joinpath(*name.split(".")) / "qmldir"
        found[name] = qmldir if qmldir.is_file() else None
        if found[name] is not None:
            pending |= imports_in(qmldir.parent) - found.keys()
    return sorted(path for path in found.values() if path is not None)

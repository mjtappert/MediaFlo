# MediaFlo's replacement for PyInstaller's PySide6.QtQml hook: it collects only the QML modules MediaFlo's panels use
# (see qml_modules.py), and so only the Qt libraries those load, rather than every QML module PySide6 ships.
import sys
from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies, pyside6_library_info

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qml_modules import needed_modules  # noqa: E402

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)

info = pyside6_library_info
qml_root = Path(info.location["QmlImportsPath"]).resolve()
qml_dest = Path(info.qt_rel_dir) / "qml"


def destination(path):
    return str(qml_dest / (path if path.is_dir() else path.parent).relative_to(qml_root))


for qmldir in needed_modules(qml_root):
    plugin_binaries, plugin_datas = info._process_qml_plugin(qmldir)
    binaries += [(str(path), destination(path)) for path in plugin_binaries]
    datas += [(str(path), destination(path)) for path in plugin_datas]

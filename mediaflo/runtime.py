"""What MediaFlo runs on: its Python and Qt, for Settings → About and mediaflo-cli --version."""

import platform
import sys


def bundled():
    """Whether this is a packaged MediaFlo (Windows, macOS, or Linux build) that brings its own Python."""
    return bool(getattr(sys, "frozen", False))


def python_version():
    return platform.python_version()


def qt_versions():
    """(Qt, PySide6) versions."""
    import PySide6
    from PySide6.QtCore import qVersion
    return qVersion(), PySide6.__version__


def summary():
    """One line, in English for bug reports: Python 3.15.3 (included with MediaFlo) · Qt 6.12.1 · PySide6 6.12.1."""
    qt, pyside = qt_versions()
    where = "included with MediaFlo" if bundled() else "from this computer"
    return f"Python {python_version()} ({where}) · Qt {qt} · PySide6 {pyside}"

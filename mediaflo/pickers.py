"""File and folder pickers for the main window, which is a QML window rather than a widget: each picker is told which
window it belongs to, so it opens over MediaFlo and stays above it, as one given a parent widget would."""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

# A window that stands on its own, such as a plugin's window on Windows, where one owned by another gets no taskbar
# button: it is given no window to stay over.
STANDALONE = "mediafloStandalone"


def owner_window():
    """The window a dialog opened now belongs to: the one with focus, or else MediaFlo's main window."""
    window = QGuiApplication.focusWindow()
    if window is not None and window.isVisible():
        return window
    shown = [window for window in QGuiApplication.topLevelWindows()
             if window.isVisible() and window.objectName() == "mainWindow"]
    return shown[0] if shown else None


def _run(dialog):
    dialog.create()
    handle = dialog.windowHandle()
    owner = owner_window()
    if handle is not None and owner is not None and owner is not handle:
        handle.setTransientParent(owner)
    return dialog.exec() == QDialog.DialogCode.Accepted


def files(title, directory="", filters=""):
    """Paths of the existing files chosen, or [] when the picker is cancelled."""
    dialog = QFileDialog(None, title, directory, filters)
    dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
    return dialog.selectedFiles() if _run(dialog) else []


def file(title, directory="", filters=""):
    """The path of the existing file chosen, or "" when the picker is cancelled."""
    dialog = QFileDialog(None, title, directory, filters)
    dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    chosen = dialog.selectedFiles() if _run(dialog) else []
    return chosen[0] if chosen else ""


def save_file(title, path="", filters="", suffix=""):
    """The path chosen to save to, or "" when the picker is cancelled. The picker asks before replacing a file."""
    dialog = QFileDialog(None, title, path, filters)
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dialog.setFileMode(QFileDialog.FileMode.AnyFile)
    if suffix:
        dialog.setDefaultSuffix(suffix)
    chosen = dialog.selectedFiles() if _run(dialog) else []
    return chosen[0] if chosen else ""


def folder(title, directory=""):
    """The folder chosen, or "" when the picker is cancelled."""
    dialog = QFileDialog(None, title, directory)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
    chosen = dialog.selectedFiles() if _run(dialog) else []
    return chosen[0] if chosen else ""


class _DialogOwner(QObject):
    """Gives every dialog with no parent widget the window it was opened from as its transient parent, as it shows."""

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.Show and isinstance(watched, (QDialog, QMessageBox)) and watched.parentWidget() is None
                and not watched.property(STANDALONE)):
            handle = watched.windowHandle()
            owner = owner_window()
            # PySide's transientParent() getter can make the dialog own the main window's Python wrapper.
            if handle is not None and owner is not None and owner is not handle and handle.property("transientParent") is None:
                handle.setTransientParent(owner)
        return False


def _dialog_owner(app):
    return app.findChild(_DialogOwner, "mediaflo-dialog-owner") if app is not None else None


def watch_dialog(widget):
    """Called as each widget is first polished, before it shows: a dialog or message box is watched so it is given its
    owner window as it shows. Only those widgets' own events reach Python, not every event in MediaFlo."""
    owner = _dialog_owner(QApplication.instance())
    if owner is not None and isinstance(widget, (QDialog, QMessageBox)):
        widget.installEventFilter(owner)


def keep_dialogs_over_window():
    """Keep dialogs, message boxes, and pickers over the window they were opened from; called once.

    MediaFlo's style (theme.MenuStyle) hands each dialog to watch_dialog as it is polished. A filter on the whole
    application would see every event, every animation frame's timers included, and each one costs a trip into Python,
    which kept an idle MediaFlo at several percent of a core; it is only used with another style."""
    app = QApplication.instance()
    if _dialog_owner(app) is None:
        owner = _DialogOwner(app)
        owner.setObjectName("mediaflo-dialog-owner")
        # app.style() hands back Qt's base class, not MenuStyle, so the theme says whether its style is in use.
        from .theme import ThemeController
        if app.findChild(ThemeController, "mediaflo-theme") is None:
            app.installEventFilter(owner)

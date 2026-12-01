import sys

from PySide6.QtCore import QLibraryInfo, QSettings, QTranslator
from PySide6.QtWidgets import QApplication

from . import __version__
from .dialogs import show_welcome_once
from .i18n import configure as configure_language, current_language
from .ui import MainWindow


def use_own_taskbar_icon():
    """On Windows, give MediaFlo its own taskbar identity; otherwise it is grouped under pythonw.exe and shows Python's icon."""
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MediaFlo.MediaFlo")
        except (AttributeError, OSError):
            pass


def main():
    use_own_taskbar_icon()
    app = QApplication(sys.argv)
    app.setApplicationName("MediaFlo")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("MediaFlo")
    configure_language(QSettings().value("appearance/language", "system", type=str))
    qt_translator = QTranslator()
    if current_language() == "fr" and qt_translator.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt_translator)
    window = MainWindow(check_updates=True, restore_queue=True)
    app.setWindowIcon(window.windowIcon())
    window.show()
    window.recover_interrupted_writes()
    if show_welcome_once(window, QSettings()):
        window.refresh_key_banner()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

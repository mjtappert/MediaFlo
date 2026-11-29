import sys

from PySide6.QtCore import QLibraryInfo, QSettings, QTranslator
from PySide6.QtWidgets import QApplication

from . import __version__
from .dialogs import show_disclaimer_once, show_key_notice_once
from .i18n import configure as configure_language, current_language
from .ui import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("MediaFlo")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("MediaFlo")
    configure_language(QSettings().value("appearance/language", "system", type=str))
    qt_translator = QTranslator()
    if current_language() == "fr" and qt_translator.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt_translator)
    window = MainWindow(check_updates=True)
    app.setWindowIcon(window.windowIcon())
    window.show()
    show_disclaimer_once(window, QSettings())
    show_key_notice_once(window, QSettings(), window.configure)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

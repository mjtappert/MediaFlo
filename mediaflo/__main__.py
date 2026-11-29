import sys

from PySide6.QtWidgets import QApplication

from . import __version__
from .ui import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("MediaFlo")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("MediaFlo")
    window = MainWindow(check_updates=True)
    app.setWindowIcon(window.windowIcon())
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

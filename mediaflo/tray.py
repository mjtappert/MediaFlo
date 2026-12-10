"""MediaFlo's icon in the system tray, so it keeps running, and automation keeps working, with the window closed.
The icon is shown when Settings → Automation → Keep MediaFlo running in the system tray is on; closing the window then
hides it, and Quit in the icon's menu ends MediaFlo."""

from PySide6.QtCore import QObject
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .i18n import tr


SETTING = "tray/keep_running"


def keeps_running(settings):
    """Whether closing the window leaves MediaFlo running in the tray. Off unless chosen; turning automation on in
    Settings chooses it too."""
    return settings.value(SETTING, settings.value("automation/tray", False, type=bool), type=bool)


def available():
    """Whether the desktop shows tray icons. GNOME, for one, needs an extension such as AppIndicator for them."""
    return QSystemTrayIcon.isSystemTrayAvailable()


# The one-color icon the packages install beside MediaFlo's own. Trays that recolor symbolic icons, such as the
# Omarchy bar's, draw it in their own text color, as they do the other apps' icons; they know it by its name.
SYMBOLIC = "mediaflo-symbolic"


def icon(window):
    """The symbolic icon when the icon theme has it, and MediaFlo's own icon otherwise, as on Windows, a Mac, or from
    an AppImage."""
    return QIcon.fromTheme(SYMBOLIC, window.windowIcon())


class Tray(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.icon = QSystemTrayIcon(icon(window), self)
        self.icon.setToolTip(tr("MediaFlo"))
        self.menu = QMenu()
        self.menu.addAction(tr("Open MediaFlo"), self.show_window)
        self.run_action = self.menu.addAction(tr("Run automation now"), lambda: window.run_automation(manual=True))
        self.menu.addAction(tr("Automation activity…"), window.show_automation_activity)
        self.pause_action = self.menu.addAction(tr("Pause automation"))
        self.pause_action.setCheckable(True)
        self.pause_action.toggled.connect(window.pause_automation)
        self.menu.addSeparator()
        self.menu.addAction(tr("Quit MediaFlo"), window.quit_from_tray)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.activated)
        # Said once per session, the first time closing the window leaves MediaFlo running.
        self.told = False

    def automation_changed(self, enabled):
        self.run_action.setEnabled(enabled)
        self.pause_action.setEnabled(enabled)

    def show(self):
        self.icon.show()

    def hide(self):
        self.icon.hide()

    def activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def show_window(self):
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def notify(self, text):
        if self.icon.isVisible() and QSystemTrayIcon.supportsMessages():
            self.icon.showMessage(tr("MediaFlo"), text, self.window.windowIcon(), 10_000)

    def hidden_to_tray(self):
        if not self.told:
            self.told = True
            self.notify(tr("MediaFlo is still running. Open it or quit from its icon in the tray."))

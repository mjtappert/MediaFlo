"""MediaFlo's icon in the system tray, so it keeps running, and automation keeps working, with the window closed.
The icon is shown when Settings → General → Keep MediaFlo running in the system tray is on; closing the window then
hides it, and Quit in the icon's menu ends MediaFlo."""

import sys

import shiboken6

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPalette
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import icons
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


def menu_icon_color(menu, platform=None):
    """The color to draw the menu's icons in. On Linux the desktop draws a tray menu in the system's colors, which can
    be dark while MediaFlo is set to light, or the other way round; elsewhere Qt draws it in MediaFlo's own."""
    if (platform or sys.platform).startswith("linux"):
        scheme = QGuiApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return QColor("#f0f2f5")
        if scheme == Qt.ColorScheme.Light:
            return QColor("#202631")
        from .theme import ThemeController
        controller = QGuiApplication.instance().findChild(ThemeController, "mediaflo-theme")
        if controller is not None:
            return controller.system_palette.color(QPalette.ColorRole.WindowText)
    return menu.palette().color(QPalette.ColorRole.WindowText)


class Tray(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.icon = QSystemTrayIcon(icon(window), self)
        self.icon.setToolTip(tr("MediaFlo"))
        self.menu = QMenu()
        open_action = self.menu.addAction(tr("Open MediaFlo"), self.show_window)
        self.run_action = self.menu.addAction(tr("Run automation now"), lambda: window.run_automation(manual=True))
        activity_action = self.menu.addAction(tr("Automation activity…"), window.show_automation_activity)
        self.pause_action = self.menu.addAction(tr("Pause automation"))
        self.pause_action.setCheckable(True)
        self.pause_action.toggled.connect(window.pause_automation)
        rename_action = self.menu.addAction("RenameFlo…", window.launch_renameflo)
        self.plugins_separator = self.menu.addSeparator()
        self.quit_separator = self.menu.addSeparator()
        quit_action = self.menu.addAction(tr("Quit MediaFlo"), window.quit_from_tray)
        # Each action with the shared icon drawn beside it.
        self.icon_names = {open_action: "expand", self.run_action: "wand", activity_action: "history",
                           self.pause_action: "pause", rename_action: "rename", quit_action: "power"}
        self.plugin_actions = []
        self.plugins_changed(getattr(window, "plugins", []))
        # Icons are redrawn when the system or MediaFlo switches between light and dark, and as the menu opens.
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.recolor)
        QGuiApplication.instance().paletteChanged.connect(self.recolor)
        self.menu.aboutToShow.connect(self.recolor)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.activated)
        # Said once per session, the first time closing the window leaves MediaFlo running.
        self.told = False

    def automation_changed(self, enabled):
        self.run_action.setEnabled(enabled)
        self.pause_action.setEnabled(enabled)

    def plugins_changed(self, plugins):
        """List each configured plugin above Quit, so it opens straight from the tray, even with the window closed."""
        for action in self.plugin_actions:
            self.icon_names.pop(action, None)
            self.menu.removeAction(action)
            action.deleteLater()
        self.plugin_actions = []
        for plugin in plugins:
            action = self.menu.addAction(tr("Open {v0}").format(v0=plugin.name))
            action.triggered.connect(lambda _checked=False, plugin=plugin: self.window.open_plugin(plugin))
            if plugin.icon:
                self.icon_names[action] = plugin.icon
            self.menu.insertAction(self.quit_separator, action)
            self.plugin_actions.append(action)
        self.plugins_separator.setVisible(bool(plugins))
        self.recolor()

    def recolor(self, *_):
        # The theme signals are app-wide, so they can still arrive after the window and this menu are gone.
        if not shiboken6.isValid(self.menu):
            return
        color = menu_icon_color(self.menu)
        # Dimmed for actions that are off, such as Run automation now while automation is.
        disabled = QColor(color)
        disabled.setAlphaF(0.4)
        for action, name in self.icon_names.items():
            action.setIcon(icons.icon(name, color, disabled))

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

    def notify(self, text, title=None):
        from . import appsettings
        if not appsettings.notifications(self.window.settings):
            return
        if self.icon.isVisible() and QSystemTrayIcon.supportsMessages():
            self.icon.showMessage(title or tr("MediaFlo"), text, self.window.windowIcon(), 10_000)

    def hidden_to_tray(self):
        if not self.told:
            self.told = True
            self.notify(tr("MediaFlo is still running. Open it or quit from its icon in the tray."))

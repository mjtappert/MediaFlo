"""The window sizes plugin windows and MediaFlo's large windows share: Small, Standard, Large, Maximize, and Full
screen, chosen from the window size button at the top right."""

from PySide6.QtCore import QRect, QSize, QTimer, Slot

from . import hyprland
from .i18n import tr


class WindowSizes:
    """Mixed into a QuickDialog that sets `standard_size`. Keeps state.windowSize, state.fullScreen, and
    state.maximized up to date once the dialog's resizeEvent and changeEvent call _queue_window_state, and gives QML
    the choices in state.windowSizes."""

    # Sizes a plugin can ask for with setWindowSize, besides "maximized" and "fullScreen". "large" is a share of the
    # screen; "standard" is the size the plugin's QML asks for.
    WINDOW_SIZES = ("small", "standard", "large", "maximized", "fullScreen")

    def _fitted(self, size):
        available = self.screen().availableGeometry().size()
        minimum = self.minimumSize()
        return QSize(max(minimum.width(), min(size.width(), available.width())),
                     max(minimum.height(), min(size.height(), available.height())))

    def _preset_size(self, name):
        available = self.screen().availableGeometry().size()
        if name == "small":
            return self._fitted(QSize(round(self.standard_size.width() * 0.8), round(self.standard_size.height() * 0.8)))
        if name == "large":
            return self._fitted(QSize(max(self.standard_size.width(), round(available.width() * 0.85)),
                                      max(self.standard_size.height(), round(available.height() * 0.85))))
        return self._fitted(self.standard_size)

    @Slot(str)
    def setWindowSize(self, name):
        """Resize the window to one of WINDOW_SIZES, centred on its screen for the fixed sizes."""
        if name not in self.WINDOW_SIZES:
            return
        window = hyprland.client(self.windowTitle())
        if window is not None:
            self._size_on_hyprland(name, window)
            return
        if name == "fullScreen":
            self.showFullScreen()
            return
        if name == "maximized":
            self.showMaximized()
            return
        if self.isFullScreen() or self.isMaximized():
            self.showNormal()
        size = self._preset_size(name)
        rect = QRect(0, 0, size.width(), size.height())
        rect.moveCenter(self.screen().availableGeometry().center())
        self.setGeometry(rect)
        self._sync_window_state()

    def _size_on_hyprland(self, name, window):
        if name == "fullScreen":
            self.showFullScreen()
        elif name == "maximized":
            hyprland.maximize(window)
        else:
            size = self._preset_size(name)
            hyprland.resize(window, size.width(), size.height())
        self._queue_window_state()

    def _window_size_name(self):
        window = hyprland.client(self.windowTitle())
        if window is not None:
            # Qt reports every Hyprland window as maximized, so ask Hyprland.
            fullscreen = hyprland.state(window)
            if fullscreen != hyprland.NORMAL:
                return "fullScreen" if fullscreen == hyprland.FULL_SCREEN else "maximized"
        elif self.isFullScreen():
            return "fullScreen"
        elif self.isMaximized():
            return "maximized"
        for name in ("small", "standard", "large"):
            if self.size() == self._preset_size(name):
                return name
        return "custom"

    def _sync_window_state(self):
        if getattr(self, "view", None) is not None:
            name = self._window_size_name()
            self.set_state(fullScreen=name == "fullScreen", maximized=name == "maximized", windowSize=name)

    def _queue_window_state(self):
        """Sync the window state now, or shortly on Hyprland: asking it takes a hyprctl call, and it applies sizes
        after the dispatch returns."""
        if not hyprland.available():
            self._sync_window_state()
            return
        timer = getattr(self, "_window_state_timer", None)
        if timer is None:
            timer = self._window_state_timer = QTimer(self, singleShot=True, interval=150)
            timer.timeout.connect(self._sync_window_state)
        timer.start()

    @staticmethod
    def window_size_choices():
        return [{"value": "small", "label": tr("Small")}, {"value": "standard", "label": tr("Standard")},
                {"value": "large", "label": tr("Large")}, {"value": "maximized", "label": tr("Maximize")},
                {"value": "fullScreen", "label": tr("Full screen"), "shortcut": "F11"}]

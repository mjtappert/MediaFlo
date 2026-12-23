"""Mirror active work to the native taskbar or Dock when the desktop supports it."""

import logging
import sys

from PySide6.QtGui import QGuiApplication

logger = logging.getLogger(__name__)
BUSY = -1.0
_UNSENT = object()


class TaskbarProgress:
    """Progress on a window's taskbar button (Windows), on the app's Dock tile (macOS), or on a launcher entry (Linux):
    MediaFlo's own, or with `desktop`, the named .desktop entry, such as a plugin added as an app."""

    def __init__(self, window, desktop=None):
        self.window = window
        self.desktop = desktop
        self.last = _UNSENT
        self.backend = None

    def update(self, fraction, *, force=False):
        if sys.platform == "win32" and not self.window.isVisible():
            self.last = _UNSENT
            return
        if not force and fraction == self.last:
            return
        if fraction is None and self.last is _UNSENT and self.backend is None:
            return
        if self.backend is None:
            try:
                if sys.platform == "win32":
                    self.backend = WindowsProgress(self.window)
                elif sys.platform == "darwin":
                    self.backend = DockProgress()
                elif sys.platform.startswith(("linux", "freebsd", "openbsd", "netbsd")):
                    self.backend = LauncherProgress(self.desktop)
            except ImportError as error:
                logger.debug("Taskbar progress is unavailable: %s", error)
        if self.backend is not None:
            self.backend.update(fraction)
        self.last = fraction


class LauncherProgress:
    def __init__(self, desktop=None):
        from PySide6.QtDBus import QDBusConnection

        self.bus = QDBusConnection.sessionBus()
        self.desktop = desktop

    def update(self, fraction):
        from PySide6.QtDBus import QDBusMessage

        desktop = self.desktop or QGuiApplication.desktopFileName()
        if not desktop or not self.bus.isConnected():
            return
        message = QDBusMessage.createSignal("/MediaFlo", "com.canonical.Unity.LauncherEntry", "Update")
        desktop = desktop if desktop.endswith(".desktop") else f"{desktop}.desktop"
        message.setArguments([f"application://{desktop}", {
            "progress-visible": fraction is not None, "progress": max(0.0, fraction or 0.0),
        }])
        if not self.bus.send(message):
            logger.debug("Could not send taskbar progress to the desktop session bus")


class WindowsProgress:
    def __init__(self, window):
        import ctypes

        self.window = window
        self.button_created = ctypes.windll.user32.RegisterWindowMessageW("TaskbarButtonCreated")
        # The taskbar is a COM object; this thread may not have started COM yet. Already started is fine too.
        ctypes.windll.ole32.CoInitializeEx(None, 2)
        self.reported = set()

    def is_button_created(self, message):
        import ctypes
        from ctypes.wintypes import MSG

        return ctypes.cast(int(message), ctypes.POINTER(MSG)).contents.message == self.button_created

    def update(self, fraction):
        import ctypes
        from ctypes.wintypes import DWORD, HWND
        from uuid import UUID

        # ITaskbarList3 inherits HrInit and appends SetProgressValue and SetProgressState.
        guid = ctypes.c_ubyte * 16
        clsid = guid.from_buffer_copy(UUID("56fdf344-fd6d-11d0-958a-006097c9a090").bytes_le)
        iid = guid.from_buffer_copy(UUID("ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf").bytes_le)
        taskbar = ctypes.c_void_p()
        result = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(taskbar),
        )
        if result < 0:
            self.report("Could not open Windows taskbar progress: HRESULT %#x", result)
            return
        vtable = ctypes.cast(taskbar, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        def call(index, restype, types=(), args=()):
            return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *types)(vtable[index])(taskbar, *args)

        try:
            hwnd = HWND(int(self.window.winId()))
            state = 0 if fraction is None else 1 if fraction == BUSY else 2
            result = call(3, ctypes.c_long)
            if result >= 0:
                result = call(10, ctypes.c_long, (HWND, DWORD), (hwnd, state))
            if result >= 0 and state == 2:
                result = call(9, ctypes.c_long, (HWND, ctypes.c_uint64, ctypes.c_uint64),
                              (hwnd, round(fraction * 1000), 1000))
            if result < 0:
                self.report("Could not update Windows taskbar progress: HRESULT %#x", result)
        finally:
            call(2, DWORD)


    def report(self, message, result):
        # Once for each failure, so a taskbar that is not there yet does not fill the log.
        if result not in self.reported:
            self.reported.add(result)
            logger.warning(message, result & 0xFFFFFFFF)


class DockProgress:
    def __init__(self):
        import AppKit

        self.appkit = AppKit
        self.application = AppKit.NSApplication.sharedApplication()
        self.tile = self.application.dockTile()
        self.view = self.bar = self.previous = None

    def update(self, fraction):
        if fraction is None:
            if self.view is not None:
                self.bar.stopAnimation_(None)
                self.tile.setContentView_(self.previous)
                self.tile.display()
                self.view = self.bar = self.previous = None
            return

        kit = self.appkit
        if self.view is None:
            self.previous = self.tile.contentView()
            width, height = self.tile.size()
            frame = kit.NSMakeRect(0, 0, width, height)
            self.view = kit.NSImageView.alloc().initWithFrame_(frame)
            self.view.setImage_(self.application.applicationIconImage())
            self.view.setImageScaling_(kit.NSImageScaleProportionallyUpOrDown)
            self.bar = kit.NSProgressIndicator.alloc().initWithFrame_(kit.NSMakeRect(8, 8, width - 16, 12))
            self.bar.setStyle_(kit.NSProgressIndicatorStyleBar)
            self.bar.setMaxValue_(1.0)
            self.view.addSubview_(self.bar)
            self.tile.setContentView_(self.view)
        self.bar.setIndeterminate_(fraction == BUSY)
        if fraction == BUSY:
            self.bar.startAnimation_(None)
        else:
            self.bar.stopAnimation_(None)
            self.bar.setDoubleValue_(fraction)
        self.tile.display()

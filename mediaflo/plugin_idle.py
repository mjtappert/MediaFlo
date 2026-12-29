"""Unloading plugin windows nobody needs.

A plugin's window keeps its own QML engine alive while it is hidden: about 12 MB each. Windows are opened hidden when
another plugin sends files, a watched folder has new videos, or another computer starts the plugin from Remote
access, and when the user hides one that still has a queue. Once such a window has been hidden and idle for
IDLE_SECONDS, MediaFlo closes it and makes it again the next time anything opens it (the header, the launcher, the
tray, another plugin, a watch folder, a remote start_plugin), so nothing but memory is lost.

What counts as in use, and so is never unloaded (keep_reason says which):
  - the window is shown, minimized, or has a dialog of its own open;
  - it is busy, has files in its queue, reports work_in_progress (an encode, a scan, a transfer, host.setActivity),
    or its plugin has background activity (plugin_upload.background_activity), or its update is waiting to be applied;
  - its QML handles host events (a hostEvent connection): events are only delivered to a window that is loaded, so
    a plugin that listens to them is kept;
  - it published a remote panel (host.setRemote), Remote access shares plugins, and another computer talked to this
    MediaFlo in the last REMOTE_SECONDS: a phone with that panel open would otherwise find the plugin gone under
    it. When no computer has connected for that long the plugin is unloaded like any other, and a remote
    start_plugin opens it again.
Plugins whose manifest says "tray" or "app" are not special: tray keeps MediaFlo's process alive, not a window, and a
window the user closes is destroyed today as well. Metadata sources and upload adapters run from the plugin's Python
and never needed the window.

MEDIAFLO_KEEP_PLUGINS=1 turns unloading off, for debugging.
"""

import os
import time

from PySide6.QtCore import QMetaMethod, QProcess
from PySide6.QtWidgets import QWidget

from . import plugin_upload, remote

IDLE_SECONDS = 600
REMOTE_SECONDS = 600
CHECK_MS = 30_000

# Reasons a window is in use now, as against merely not having been idle for long enough.
ACTIVE = ("visible", "dialog open", "working", "background activity", "reload pending")


def clock():
    return time.monotonic()


def disabled():
    return os.environ.get("MEDIAFLO_KEEP_PLUGINS", "").strip().lower() not in ("", "0", "false", "no")


def listens_to_events(dialog):
    """Whether the plugin's QML has a handler on the window's hostEvent signal. When Qt cannot say, assume it does."""
    try:
        return bool(dialog.isSignalConnected(QMetaMethod.fromSignal(dialog.hostEvent)))
    except (AttributeError, TypeError, RuntimeError):
        return True


def keep_reason(window, dialog, now=None):
    """Why `dialog` (a plugin window of `window`) must stay loaded, or "" when it may be unloaded."""
    now = clock() if now is None else now
    if disabled():
        return "keep plugins"
    if dialog.isVisible():
        return "visible"
    if any(child.isWindow() and child.isVisible() for child in dialog.findChildren(QWidget)):
        return "dialog open"
    state = dialog.state
    if (state.get("busy") or state.get("inputs") or dialog.work_in_progress()
            or dialog.process.state() != QProcess.ProcessState.NotRunning):
        return "working"
    if dialog.plugin.identifier in plugin_upload.background_activity():
        return "background activity"
    if dialog.plugin.entry.parent in getattr(window, "pending_plugin_reloads", ()):
        return "reload pending"
    if listens_to_events(dialog):
        return "host events"
    seen = getattr(window, "remote_client_at", None)
    if (dialog.remote_panel is not None and seen is not None and now - seen < REMOTE_SECONDS
            and window.settings.value(remote.PLUGINS, True, type=bool)):
        return "remote client"
    if now - dialog.last_active < IDLE_SECONDS:
        return "not idle long enough"
    return ""

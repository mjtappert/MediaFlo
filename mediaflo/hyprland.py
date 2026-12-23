"""Sizing MediaFlo's windows on Hyprland.

Hyprland tiles windows and ignores the geometry an app asks for, Omarchy suppresses every app's maximize request, and
Qt reports every Hyprland window as maximized. So on Hyprland window sizes are dispatched to the compositor instead.
Dispatches use the Lua syntax of Hyprland 0.55 and later, falling back to the older dispatchers.
"""

import json
import os
import shutil
import subprocess

# Hyprland's fullscreen states for a window, as hyprctl reports them.
NORMAL, MAXIMIZED, FULL_SCREEN = 0, 1, 2
MODES = {MAXIMIZED: "maximized", FULL_SCREEN: "fullscreen"}


def available():
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")) and shutil.which("hyprctl") is not None


def _run(*args):
    try:
        result = subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 and not result.stdout.lower().startswith("error") else None


def client(title, pid=None):
    """This process's Hyprland window with the given title, or None outside Hyprland or when it is not mapped."""
    if not available():
        return None
    try:
        clients = json.loads(_run("-j", "clients") or "")
    except ValueError:
        return None
    pid = os.getpid() if pid is None else pid
    for found in clients if isinstance(clients, list) else []:
        if found.get("pid") == pid and found.get("title") == title and found.get("mapped", True):
            return found
    return None


def _dispatch(lua, *legacy):
    return _run("dispatch", lua) is not None or (bool(legacy) and _run("dispatch", *legacy) is not None)


def _target(window):
    return f"address:{window['address']}"


def _fullscreen(window, mode, action):
    target = _target(window)
    legacy = ("fullscreenstate", f"{mode if action == 'set' else NORMAL} -1") if window.get("focusHistoryID") == 0 else ()
    return _dispatch(f'hl.dsp.window.fullscreen({{ window = "{target}", mode = "{MODES[mode]}", action = "{action}" }})',
                     *legacy)


def state(window):
    return window.get("fullscreen", NORMAL) if window else NORMAL


def maximize(window):
    return state(window) == MAXIMIZED or _fullscreen(window, MAXIMIZED, "set")


def resize(window, width, height):
    """Float the window at width x height, centred on its monitor."""
    target = _target(window)
    if state(window) != NORMAL:
        _fullscreen(window, state(window), "unset")
    if not window.get("floating"):
        _dispatch(f'hl.dsp.window.float({{ window = "{target}", action = "on" }})', "setfloating", target)
    return (_dispatch(f'hl.dsp.window.resize({{ window = "{target}", x = {width}, y = {height} }})',
                      "resizewindowpixel", f"exact {width} {height},{target}")
            and _dispatch(f'hl.dsp.window.center({{ window = "{target}" }})', "centerwindow"))

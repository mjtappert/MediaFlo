"""Start MediaFlo in the tray when you log in: an autostart entry on Linux, the Run key in the Windows registry, or a
launch agent on a Mac. Each starts MediaFlo with --tray, so it opens with its window hidden. Only entries MediaFlo
wrote are changed or removed."""

import os
import plistlib
import shutil
import sys
from pathlib import Path

from . import system_package

NAME = "MediaFlo"
MARKER = "X-MediaFlo-Managed=true"
MAC_LABEL = "io.github.mjtappert.mediaflo"
WINDOWS_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command():
    """The program and arguments that start this copy of MediaFlo in the tray: the AppImage it runs from, the packaged
    program, the mediaflo command a system package installed, or Python with the MediaFlo folder, without a console
    window on Windows."""
    if system_package():
        # The command, not Python's own folder for MediaFlo, which moves when Python is upgraded.
        return [shutil.which("mediaflo") or "/usr/bin/mediaflo", "--tray"]
    if os.environ.get("APPIMAGE"):
        return [os.environ["APPIMAGE"], "--tray"]
    if getattr(sys, "frozen", False):
        return [sys.executable, "--tray"]
    python = Path(sys.executable)
    if sys.platform == "win32" and python.with_name("pythonw.exe").is_file():
        python = python.with_name("pythonw.exe")
    return [str(python), "-m", "mediaflo", "--tray"]


def project_folder():
    """The folder to start in when MediaFlo runs from its folder, so `-m mediaflo` finds it."""
    if getattr(sys, "frozen", False) or os.environ.get("APPIMAGE") or system_package():
        return None
    return Path(__file__).resolve().parents[1]


def linux_entry_path():
    base = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(base) if base and Path(base).is_absolute() else Path.home() / ".config"
    return base / "autostart" / "MediaFlo.desktop"


def mac_agent_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{MAC_LABEL}.plist"


def desktop_argument(value):
    """One argument of an Exec line, quoted as the desktop entry specification asks."""
    value = str(value).replace("%", "%%")
    for character in ("\\", '"', "$", "`"):
        value = value.replace(character, "\\" + character)
    return f'"{value}"'


def linux_entry():
    folder = project_folder()
    return ("[Desktop Entry]\nType=Application\nName=MediaFlo\nComment=Apply new files in the watched folders\n"
            f"Exec={' '.join(desktop_argument(part) for part in command())}\n"
            + (f"Path={folder}\n" if folder else "")
            + "Icon=mediaflo\nTerminal=false\nX-GNOME-Autostart-enabled=true\n" + MARKER + "\n")


def windows_command():
    return " ".join(f'"{part}"' if " " in part or not part else part for part in command())


def enabled(system=None):
    system = system or sys.platform
    if system.startswith("linux"):
        return linux_entry_path().is_file()
    if system == "darwin":
        return mac_agent_path().is_file()
    if system == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_KEY) as key:
                winreg.QueryValueEx(key, NAME)
            return True
        except OSError:
            return False
    return False


def set_enabled(on, system=None):
    """Add or remove the entry that starts MediaFlo at login. Raises OSError if it cannot be written, or if an entry
    MediaFlo did not write is in the way."""
    system = system or sys.platform
    if system.startswith("linux"):
        path = linux_entry_path()
        if path.exists() and MARKER not in path.read_text(encoding="utf-8", errors="replace").splitlines():
            raise FileExistsError(f"Not changing an autostart entry MediaFlo did not write: {path}")
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(linux_entry(), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)
    elif system == "darwin":
        path = mac_agent_path()
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            agent = {"Label": MAC_LABEL, "ProgramArguments": command(), "RunAtLoad": True, "ProcessType": "Interactive"}
            if project_folder():
                agent["WorkingDirectory"] = str(project_folder())
            path.write_bytes(plistlib.dumps(agent))
        else:
            path.unlink(missing_ok=True)
    elif system == "win32":
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, windows_command())
            else:
                try:
                    winreg.DeleteValue(key, NAME)
                except FileNotFoundError:
                    pass

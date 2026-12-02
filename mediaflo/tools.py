"""Finding the programs MediaFlo runs: the FFprobe and FFmpeg that come with it, or ones installed on the system."""

import os
import platform
import shutil
import sys
from pathlib import Path

# The bundled FFmpeg for each system and processor MediaFlo is built for.
BUNDLED = {("linux", "x86_64"): "linux-x86_64", ("linux", "amd64"): "linux-x86_64", ("windows", "amd64"): "windows-x86_64",
           ("windows", "x86_64"): "windows-x86_64", ("darwin", "arm64"): "macos-arm64"}
# Where Homebrew and MacPorts put programs. An app opened from the Finder does not get the shell's PATH, so these are
# looked in as well.
MAC_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")


def find_installed(name):
    """A program on the PATH or, on a Mac, in Homebrew's or MacPorts' folder; None when it is not installed."""
    found = shutil.which(name)
    if found:
        return found
    if sys.platform == "darwin":
        for folder in MAC_FOLDERS:
            candidate = Path(folder) / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def bundled_or_installed(name):
    """FFprobe or FFmpeg: the copy that comes with MediaFlo for this system, or else an installed one."""
    system, machine = platform.system().lower(), platform.machine().lower()
    folder = BUNDLED.get((system, machine))
    if folder:
        bundled = Path(__file__).parent / "vendor" / "ffprobe" / folder / "bin" / (name + (".exe" if system == "windows" else ""))
        if bundled.is_file():
            return str(bundled)
    return find_installed(name)

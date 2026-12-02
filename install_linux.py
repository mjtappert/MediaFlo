#!/usr/bin/env python3
"""Set up MediaFlo and install its per-user Linux desktop launcher."""

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


PROJECT = Path(__file__).resolve().parent
MARKER = "X-MediaFlo-Managed=true"


def desktop_string(value):
    value = str(value)
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("Paths containing control characters are not supported.")
    return value.replace("\\", "\\\\")


def desktop_exec_argument(value):
    value = str(value).replace("%", "%%")
    for character in ('\\', '"', '$', '`'):
        value = value.replace(character, '\\' + character)
    return '"' + desktop_string(value) + '"'


def desktop_entry(project):
    template = (project / "MediaFlo.desktop.in").read_text(encoding="utf-8")
    values = {
        "@EXEC@": desktop_exec_argument(project / ".venv/bin/python"),
        "@PATH@": desktop_string(project),
        "@ICON@": desktop_string(project / "mediaflo/assets/mediaflo.svg"),
    }
    return re.sub(r"@(?:EXEC|PATH|ICON)@", lambda match: values[match.group()], template)


def launcher_path():
    data_home = os.environ.get("XDG_DATA_HOME", "")
    base = Path(data_home) if data_home and Path(data_home).is_absolute() else Path.home() / ".local/share"
    return base / "applications/MediaFlo.desktop"


def command_path():
    """Where the mediaflo-cli command goes: ~/.local/bin, which most distributions put on PATH."""
    return Path.home() / ".local/bin/mediaflo-cli"


def command_script(project):
    return f"#!/bin/sh\n# {MARKER}\nexec {shlex.quote(str(project / '.venv/bin/python'))} -m mediaflo.cli \"$@\"\n"


def install(project, launcher, command=None):
    """Set up the environment and write the desktop launcher, and with `command`, the mediaflo-cli command too.
    Files MediaFlo did not write are never replaced."""
    entry = desktop_entry(project)
    if launcher.exists() and MARKER not in launcher.read_text(encoding="utf-8").splitlines():
        raise FileExistsError(f"Not replacing an existing unmanaged launcher: {launcher}")
    if command is not None and command.exists() and f"# {MARKER}" not in command.read_text(encoding="utf-8", errors="replace").splitlines():
        raise FileExistsError(f"Not replacing an existing unmanaged command: {command}")
    environment = project / ".venv"
    python = environment / "bin/python"
    if environment.exists() and not python.is_file():
        raise RuntimeError(f"{environment} already exists but has no usable bin/python; move or remove it and retry.")
    if not environment.exists():
        subprocess.run([sys.executable, "-m", "venv", str(environment)], check=True)
    subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(project / "requirements.txt")], check=True)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(entry, encoding="utf-8")
    if command is not None:
        command.parent.mkdir(parents=True, exist_ok=True)
        command.write_text(command_script(project), encoding="utf-8")
        command.chmod(0o755)


def main():
    if not sys.platform.startswith("linux"):
        print("This installer is for Linux only.", file=sys.stderr)
        return 1
    if sys.version_info < (3, 10):
        print("MediaFlo requires Python 3.10 or newer.", file=sys.stderr)
        return 1
    try:
        install(PROJECT, launcher_path(), command_path())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"MediaFlo setup failed: {error}", file=sys.stderr)
        return 1
    print("MediaFlo is installed for your user. Open it from your applications menu, or run mediaflo-cli in a terminal.")
    print("Keep this folder in place; if you move it, recreate .venv and run the installer again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

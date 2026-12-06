"""Starting other programs without a console window on Windows.

A windowed program that starts a console program, such as the cmd /c ver Python's platform module can run to find
the Windows version, makes Windows open a console window for it for a moment. MediaFlo starts its own tools without
one, but libraries such as keyring start programs of their own, so every program is started without one.
"""

import subprocess
import sys

# What was started, for the smoke test to report.
started = []


def hide_consoles():
    """Start every program without a console window from now on, unless the caller chose how to start it."""
    if sys.platform != "win32" or getattr(subprocess.Popen, "hides_consoles", False):
        return
    original = subprocess.Popen.__init__

    def __init__(self, args, *rest, **options):
        if not rest and not options.get("creationflags"):
            options["creationflags"] = subprocess.CREATE_NO_WINDOW
        started.append(args if isinstance(args, str) else " ".join(map(str, args)))
        original(self, args, *rest, **options)

    subprocess.Popen.__init__ = __init__
    subprocess.Popen.hides_consoles = True

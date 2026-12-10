"""MediaFlo: review and tag your video collection."""

from pathlib import Path

__version__ = "1.10.6"


def system_package():
    """The package manager that installed this copy and updates it, such as "pacman", from the PACKAGED file its
    package adds beside this one; "" when MediaFlo was not installed by one."""
    try:
        return (Path(__file__).parent / "PACKAGED").read_text(encoding="utf-8").strip()
    except OSError:
        return ""

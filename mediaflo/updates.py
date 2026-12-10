"""Check GitHub for a newer MediaFlo release and download its app package."""

import os
import sys
import re
from pathlib import Path

import requests

from . import __version__, system_package


REPO = "mjtappert/MediaFlo"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGE = f"https://github.com/{REPO}/releases/latest"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": f"MediaFlo/{__version__}"}


def version_tuple(text):
    numbers = [int(number) for number in re.findall(r"\d+", text or "")[:3]]
    return tuple(numbers + [0] * (3 - len(numbers)))


def is_newer(latest, current=__version__):
    return version_tuple(latest) > version_tuple(current)


def fetch_latest(session=None, timeout=10):
    session = session or requests.Session()
    response = session.get(LATEST_API, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    tag = data.get("tag_name") or ""
    version = tag.lstrip("vV")
    # Prefer the app package attached to the release; older releases only have GitHub's source archive.
    assets = {asset.get("name"): asset.get("browser_download_url") for asset in data.get("assets") or []
              if asset.get("browser_download_url")}
    return {"version": version, "tag": tag, "page": data.get("html_url") or RELEASE_PAGE,
            "notes": data.get("body") or "",
            "zip_url": assets.get(f"MediaFlo-{version}.zip") or data.get("zipball_url") or f"https://api.github.com/repos/{REPO}/zipball/{tag}",
            # The Windows installer, Mac disk image, or Linux AppImage, .deb, or .rpm, which installed copies update with;
            # older releases have none.
            "installer_url": assets.get(installer_name(version), "")}


def linux_package():
    """"deb" or "rpm": the kind of package an installed Linux copy came in, which the packages note in a file named
    `package` beside the program."""
    try:
        kind = (Path(sys.executable).parent / "package").read_text(encoding="utf-8").strip()
    except OSError:
        kind = ""
    return kind if kind in ("deb", "rpm") else "deb"


def installer_name(version, system=None, appimage=None, package=None):
    """The release file an installed copy updates with: the Windows installer, the Mac disk image, or on Linux the
    AppImage when MediaFlo runs from one, which sets APPIMAGE, and otherwise a package of the kind it came in: a
    .deb, an .rpm, or a pacman package."""
    system = system or sys.platform
    if system == "darwin":
        return f"MediaFlo-{version}-macOS.dmg"
    if system.startswith("linux"):
        appimage = os.environ.get("APPIMAGE") if appimage is None else appimage
        if appimage:
            return f"MediaFlo-{version}-x86_64.AppImage"
        if (package or system_package()) == "pacman":
            return f"mediaflo-{version}-1-any.pkg.tar.zst"
        return f"MediaFlo-{version}-x86_64.rpm" if (package or linux_package()) == "rpm" else f"MediaFlo-{version}-amd64.deb"
    return f"MediaFlo-{version}-Setup.exe"


def download(zip_url, folder, version, session=None, name=None):
    """Save a release file in `folder`, named `name` or MediaFlo-<version>.zip. A partial file is removed on failure."""
    session = session or requests.Session()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (name or f"MediaFlo-{version}.zip")
    try:
        with session.get(zip_url, headers=HEADERS, timeout=60, stream=True) as response:
            response.raise_for_status()
            with open(target, "wb") as output:
                for chunk in response.iter_content(65536):
                    output.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target

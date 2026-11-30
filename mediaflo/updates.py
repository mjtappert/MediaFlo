"""Check GitHub for a newer MediaFlo release and download its app package."""

import re
from pathlib import Path

import requests

from . import __version__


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
    package = next((asset.get("browser_download_url") for asset in data.get("assets") or []
                    if asset.get("name") == f"MediaFlo-{version}.zip" and asset.get("browser_download_url")), None)
    return {"version": version, "tag": tag, "page": data.get("html_url") or RELEASE_PAGE,
            "notes": data.get("body") or "",
            "zip_url": package or data.get("zipball_url") or f"https://api.github.com/repos/{REPO}/zipball/{tag}"}


def download(zip_url, folder, version, session=None):
    session = session or requests.Session()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"MediaFlo-{version}.zip"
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

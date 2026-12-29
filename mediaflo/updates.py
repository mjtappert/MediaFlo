"""Check GitHub for a newer MediaFlo release and download its app package."""

import hashlib
import os
import shutil
import stat
import sys
import re
import json
import tempfile
import time
import zipfile
from pathlib import Path

from . import lazy

# Imported when first used: see lazy.py.
requests = lazy.module("requests")

from . import __version__, system_package


REPO = "mjtappert/MediaFlo"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGE = f"https://github.com/{REPO}/releases/latest"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": f"MediaFlo/{__version__}"}


def asset_sha256(asset):
    """The SHA-256 GitHub recorded for a release file when it was uploaded, as lowercase hex, or "" for releases from
    before GitHub kept them. Downloads are checked against it, so a changed or damaged file is never installed."""
    digest = str((asset or {}).get("digest") or "")
    kind, _, value = digest.partition(":")
    return value.lower() if kind.lower() == "sha256" and re.fullmatch(r"[0-9a-fA-F]{64}", value) else ""


def save_checked(response, target, sha256="", limit=None, too_large=""):
    """Write a streamed download to `target`, checking its size against `limit` and its SHA-256 against `sha256` when
    one is known. A file that does not match is removed and refused."""
    from .i18n import tr

    hasher, size = hashlib.sha256(), 0
    with open(target, "wb") as output:
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if limit is not None and size > limit:
                raise ValueError(too_large)
            hasher.update(chunk)
            output.write(chunk)
    if sha256 and hasher.hexdigest() != sha256:
        Path(target).unlink(missing_ok=True)
        raise ValueError(tr("The download did not match the SHA-256 the release lists for it, so it was not used. Try again, "
                            "or download it from the release page."))
    return hasher.hexdigest()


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
    digests = {asset.get("name"): asset_sha256(asset) for asset in data.get("assets") or []}
    return {"version": version, "tag": tag, "page": data.get("html_url") or RELEASE_PAGE,
            "notes": data.get("body") or "",
            "zip_url": assets.get(f"MediaFlo-{version}.zip") or data.get("zipball_url") or f"https://api.github.com/repos/{REPO}/zipball/{tag}",
            # The Windows installer, Mac disk image, or Linux AppImage, .deb, or .rpm, which installed copies update with;
            # older releases have none.
            "installer_url": assets.get(installer_name(version), ""),
            "zip_sha256": digests.get(f"MediaFlo-{version}.zip", ""), "installer_sha256": digests.get(installer_name(version), "")}


def fetch_plugin_updates(plugins, session=None, timeout=10, unreadable=None):
    """Plugins whose `updates` repository has a newer latest release than their manifest version. A repository that
    cannot be read, such as a private one, which GitHub answers with 404 without signing in, is skipped, and its
    plugin's name added to `unreadable` when given."""
    session = session or requests.Session()
    found = []
    for plugin in plugins:
        if not plugin.updates or not plugin.version:
            continue
        try:
            response = session.get(f"https://api.github.com/repos/{plugin.updates}/releases/latest", headers=HEADERS, timeout=timeout)
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError):
            if unreadable is not None:
                unreadable.append(plugin.name)
            continue
        version = (data.get("tag_name") or "").lstrip("vV")
        if version and is_newer(version, plugin.version):
            found.append({"id": plugin.identifier, "name": plugin.name, "current": plugin.version, "version": version,
                          "page": data.get("html_url") or f"https://github.com/{plugin.updates}/releases/latest",
                          "repository": plugin.updates, "folder": str(plugin.entry.parent)})
    return found


# A plugin release larger than this is refused rather than downloaded and unpacked.
PLUGIN_LIMIT = 100 * 1024 * 1024


def install_plugin(repository, installed, session=None, timeout=60):
    """Download the latest release of the plugin in GitHub `repository` (owner/name) and unpack it into its own
    folder in `installed`, named by its plugin ID, replacing an earlier copy. The release's .zip file is used, or
    else GitHub's source archive. The archive must hold one plugin.json, at its top or in one folder, which must load
    as a plugin before anything is replaced. Returns the installed plugin."""
    from .i18n import tr
    from .plugins import load_plugin

    session = session or requests.Session()
    response = session.get(f"https://api.github.com/repos/{repository}/releases/latest", headers=HEADERS, timeout=timeout)
    if response.status_code == 404:
        raise ValueError(tr("{v0} has no public release. MediaFlo can only install plugins from public GitHub "
                            "repositories with a release.").format(v0=repository))
    response.raise_for_status()
    data = response.json()
    archives = [asset for asset in data.get("assets") or []
                if (asset.get("name") or "").lower().endswith(".zip") and asset.get("browser_download_url")]
    # A release's own .zip file is checked against the SHA-256 GitHub lists for it; GitHub's source archive has none.
    url = archives[0]["browser_download_url"] if archives else data.get("zipball_url")
    sha256 = asset_sha256(archives[0]) if archives else ""
    if not url:
        raise ValueError(tr("The latest release of {v0} has no files to install.").format(v0=repository))
    installed = Path(installed)
    installed.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=installed, prefix=".download-") as work:
        archive = Path(work) / "plugin.zip"
        with session.get(url, headers=HEADERS, timeout=timeout, stream=True) as download_response:
            download_response.raise_for_status()
            save_checked(download_response, archive, sha256, PLUGIN_LIMIT, tr("The plugin is too large."))
        return install_plugin_archive(archive, installed)


def archive_manifest(archive):
    """The manifest of the plugin .zip file `archive`, from its one plugin.json at its top or in one folder, or None
    when it has none or can't be read."""
    try:
        with zipfile.ZipFile(archive) as bundle:
            manifests = [name for name in bundle.namelist()
                         if name.rstrip("/").split("/")[-1] == "plugin.json" and name.count("/") <= 1]
            if len(manifests) != 1:
                return None
            manifest = json.loads(bundle.read(manifests[0]).decode("utf-8"))
    except (OSError, ValueError, zipfile.BadZipFile, KeyError):
        return None
    return manifest if isinstance(manifest, dict) else None


# A .zip file changed more recently than this may still be downloading, so it waits for the next check.
SETTLE_SECONDS = 5


def folder_plugin_updates(plugins, folder, now=None):
    """Updates found as downloaded release .zip files directly in `folder` for the installed `plugins`, newest first:
    a file counts when its plugin ID is installed and its version is newer. Files for plugins that aren't installed
    are left alone, so a folder such as Downloads never installs anything new."""
    now = time.time() if now is None else now
    installed = {plugin.identifier: plugin for plugin in plugins if plugin.version}
    best = {}
    try:
        archives = [path for path in Path(folder).expanduser().iterdir()
                    if path.suffix.lower() == ".zip" and path.is_file()]
    except OSError:
        return []
    for path in archives:
        try:
            if now - path.stat().st_mtime < SETTLE_SECONDS:
                continue
        except OSError:
            continue
        manifest = archive_manifest(path) or {}
        plugin = installed.get(manifest.get("id"))
        version = str(manifest.get("version") or "")
        if plugin is None or not version or not is_newer(version, plugin.version):
            continue
        if plugin.identifier not in best or is_newer(version, best[plugin.identifier]["version"]):
            best[plugin.identifier] = {"id": plugin.identifier, "name": plugin.name, "current": plugin.version,
                                       "version": version, "archive": str(path), "page": "",
                                       "repository": plugin.updates, "folder": str(plugin.entry.parent)}
    return list(best.values())


def merge_plugin_updates(*lists):
    """One update per plugin from `lists`, keeping the newest version; on a tie, the first list's."""
    merged = {}
    for found in lists:
        for item in found:
            kept = merged.get(item["id"])
            if kept is None or is_newer(item["version"], kept["version"]):
                merged[item["id"]] = item
    return list(merged.values())


def install_plugin_archive(archive, installed):
    """Unpack the plugin .zip file `archive`, downloaded from a release or chosen in Settings, into its own folder in
    `installed`, named by its plugin ID, replacing an earlier copy. The archive must hold one plugin.json, at its top
    or in one folder, which must load as a plugin before anything is replaced. Returns the installed plugin."""
    from .i18n import tr
    from .plugins import load_plugin

    archive, installed = Path(archive), Path(installed)
    if archive.stat().st_size > PLUGIN_LIMIT:
        raise ValueError(tr("The plugin is too large."))
    installed.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=installed, prefix=".unpack-") as work:
        work = Path(work)
        unpacked = work / "plugin"
        try:
            with zipfile.ZipFile(archive) as bundle:
                members = [member for member in bundle.infolist() if not member.is_dir()]
                manifests = [member.filename for member in members
                             if member.filename.rstrip("/").split("/")[-1] == "plugin.json" and member.filename.count("/") <= 1]
                if len(manifests) != 1:
                    raise ValueError(tr("The plugin .zip file must contain exactly one plugin.json, at its top or in one folder."))
                prefix = manifests[0][:-len("plugin.json")]
                total = 0
                for member in members:
                    if not member.filename.startswith(prefix):
                        continue
                    relative = Path(member.filename[len(prefix):])
                    # Nothing may land outside the plugin's folder, and links are not unpacked.
                    if relative.is_absolute() or ".." in relative.parts or stat.S_ISLNK(member.external_attr >> 16):
                        raise ValueError(tr("The plugin archive contains unsafe paths."))
                    total += member.file_size
                    if total > PLUGIN_LIMIT:
                        raise ValueError(tr("The plugin is too large."))
                    target = unpacked / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(member) as source, open(target, "wb") as output:
                        shutil.copyfileobj(source, output)
        except zipfile.BadZipFile as error:
            raise ValueError(tr("The plugin is not a valid .zip file.")) from error
        plugin = load_plugin(unpacked)
        destination = installed / plugin.identifier
        if destination.exists():
            old = work / "previous"
            destination.rename(old)
        unpacked.rename(destination)
    return load_plugin(destination)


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


def download(zip_url, folder, version, session=None, name=None, sha256=""):
    """Save a release file in `folder`, named `name` or MediaFlo-<version>.zip, checked against `sha256` when the
    release lists one. A partial or mismatched file is removed."""
    session = session or requests.Session()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (name or f"MediaFlo-{version}.zip")
    try:
        with session.get(zip_url, headers=HEADERS, timeout=60, stream=True) as response:
            response.raise_for_status()
            save_checked(response, target, sha256)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target

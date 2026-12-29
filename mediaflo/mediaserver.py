"""Tell Plex, Jellyfin, or Emby to look again at the folders MediaFlo just applied files to, so the new names, tags, and
artwork show without waiting for the server's own scan.

Settings → Saving files keeps the server's kind, its address, and its token: Plex's X-Plex-Token, or a Jellyfin API
key made in its Dashboard → API Keys, as is Emby's. The token is kept in the keyring like the metadata keys.

Plex scans one library section's folder at a time: MediaFlo lists the sections, finds the one whose folder holds each
applied file, and asks it to scan just that file's folder. Jellyfin is told which files changed, and looks at them.
Paths are compared as the server sees them; when the server runs on another computer, or in a container, and sees the
library under another path, "Server path" says what the save location is called there.
"""

import logging
import posixpath
import xml.etree.ElementTree as ElementTree
from pathlib import PurePath

import time

from . import lazy

# Imported when first used: see lazy.py.
requests = lazy.module("requests")

from . import keystore
from .i18n import tr

KINDS = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby"}
TOKEN_ACCOUNT, TOKEN_SETTING = "mediaserver-token", "mediaserver/token"
TIMEOUT = 15
# How long MediaFlo waits for the server to finish its scan before it refreshes or analyzes the items, and how often it
# asks.
SCAN_WAIT = 300
SCAN_POLL = 3


def load_settings(settings):
    """{"kind", "url", "token", "local", "remote"}: the server chosen in Settings, with "" for kind when none is.
    `local` and `remote` are the save location as this computer and the server name it, when they differ."""
    kind = settings.value("mediaserver/kind", "", type=str)
    return {"kind": kind if kind in KINDS else "", "url": settings.value("mediaserver/url", "", type=str).strip().rstrip("/"),
            "token": keystore.load_private(settings, TOKEN_ACCOUNT, TOKEN_SETTING) if kind in KINDS else "",
            "local": settings.value("output/directory", "", type=str).strip(),
            "remote": settings.value("mediaserver/remote_path", "", type=str).strip(),
            "metadata": settings.value("mediaserver/refresh_metadata", False, type=bool),
            "analyze": settings.value("mediaserver/analyze", False, type=bool)}


def save_settings(settings, kind, url, token, remote="", metadata=False, analyze=False):
    settings.setValue("mediaserver/kind", kind if kind in KINDS else "")
    settings.setValue("mediaserver/refresh_metadata", bool(metadata))
    settings.setValue("mediaserver/analyze", bool(analyze))
    settings.setValue("mediaserver/url", url.strip().rstrip("/"))
    settings.setValue("mediaserver/remote_path", remote.strip())
    keystore.save_private(settings, TOKEN_ACCOUNT, TOKEN_SETTING, token.strip())


def server_path(path, local="", remote=""):
    """`path` as the server names it: with `local` at its start changed to `remote`, in the server's slashes."""
    text = str(path)
    if local and remote:
        base = str(PurePath(local))
        if text == base or text.startswith(base.rstrip("/\\") + ("\\" if "\\" in base else "/")):
            rest = text[len(base):].replace("\\", "/").lstrip("/")
            joined = remote.rstrip("/\\") + ("/" + rest if rest else "")
            return joined.replace("/", "\\") if "\\" in remote else joined
    return text


def local_path(path, local="", remote=""):
    """A path as the server names it, as this computer names it: server_path() the other way round."""
    text = str(path)
    if local and remote:
        base = remote.rstrip("/\\")
        flat, flat_base = text.replace("\\", "/"), base.replace("\\", "/")
        if flat == flat_base or flat.startswith(flat_base + "/"):
            rest = flat[len(flat_base):].lstrip("/")
            return str(PurePath(local) / rest) if rest else local
    return text


def parent(path):
    """The folder `path` is in, in the server's own slashes."""
    folder = posixpath.dirname(path.replace("\\", "/"))
    return folder.replace("/", "\\") if "\\" in path else folder


def _inside(path, folder):
    """Whether `path` is `folder` or in it, comparing as the server's paths, with either kind of slash."""
    path, folder = path.replace("\\", "/").rstrip("/"), folder.replace("\\", "/").rstrip("/")
    return path == folder or path.startswith(folder + "/")


class Plex:
    def __init__(self, url, token, session=None):
        self.url, self.token = url, token
        self.session = session or requests.Session()

    def request(self, endpoint, method="GET", **params):
        response = self.session.request(method, self.url + endpoint, params={**params, "X-Plex-Token": self.token},
                                        headers={"Accept": "application/xml"}, timeout=TIMEOUT)
        response.raise_for_status()
        return response

    def sections(self):
        """[(section key, title, [folders])] for the server's libraries."""
        root = ElementTree.fromstring(self.request("/library/sections").content)
        return [(directory.get("key"), directory.get("title") or "", [location.get("path") or "" for location in directory.iter("Location")])
                for directory in root.iter("Directory")]

    def check(self):
        sections = self.sections()
        return tr("Plex answered with {v0} libraries.").format(v0=len(sections))

    def libraries(self):
        """[{"name", "kind", "paths"}] for the server's libraries; kind is "movies", "shows", or "other"."""
        kinds = {"movie": "movies", "show": "shows"}
        root = ElementTree.fromstring(self.request("/library/sections").content)
        return [{"name": directory.get("title") or "", "kind": kinds.get(directory.get("type"), "other"),
                 "paths": [location.get("path") or "" for location in directory.iter("Location") if location.get("path")]}
                for directory in root.iter("Directory")]

    def refresh(self, paths):
        """Scan the folder of each path in the library section that holds it. Returns the paths no section holds."""
        sections = self.sections()
        folders, missed = {}, []
        for path in paths:
            section = next((key for key, _, locations in sections if any(_inside(path, location) for location in locations if location)), None)
            if section is None:
                missed.append(path)
                continue
            folders.setdefault(section, set()).add(parent(path))
        for section, wanted in folders.items():
            for folder in sorted(wanted):
                self.request(f"/library/sections/{section}/refresh", path=folder)
        self.scanned = list(folders)
        return missed

    def scanning(self, sections):
        """Whether Plex is still scanning any of `sections`."""
        root = ElementTree.fromstring(self.request("/library/sections").content)
        return any(directory.get("refreshing") == "1" for directory in root.iter("Directory") if directory.get("key") in sections)

    def items(self, sections, paths):
        """The items whose files are `paths`, as {path: [item key, and its season's and show's for an episode]}."""
        wanted = {path.replace("\\", "/") for path in paths}
        found = {}
        for section in sections:
            for kind in ("1", "4"):
                root = ElementTree.fromstring(self.request(f"/library/sections/{section}/all", type=kind).content)
                for video in root.iter("Video"):
                    files = [part.get("file", "").replace("\\", "/") for part in video.iter("Part")]
                    for file in files:
                        if file in wanted:
                            keys = [video.get("ratingKey"), video.get("parentRatingKey"), video.get("grandparentRatingKey")]
                            found[file] = [key for key in keys if key]
        return found

    def update(self, paths, metadata=True, analyze=False, wait=SCAN_WAIT, poll=SCAN_POLL):
        """After refresh(): wait for the scan to end, then refresh the items' metadata and artwork, their seasons' and
        shows' too, and analyze their files. Returns how many of `paths` were found."""
        sections = getattr(self, "scanned", [])
        deadline = time.monotonic() + wait
        time.sleep(min(poll, wait))
        while sections and self.scanning(sections) and time.monotonic() < deadline:
            time.sleep(poll)
        found = self.items(sections, paths)
        done = set()
        for keys in found.values():
            for key in keys:
                if metadata and ("refresh", key) not in done:
                    self.request(f"/library/metadata/{key}/refresh", method="PUT")
                    done.add(("refresh", key))
            if analyze and ("analyze", keys[0]) not in done:
                self.request(f"/library/metadata/{keys[0]}/analyze", method="PUT")
                done.add(("analyze", keys[0]))
        return len(found)


class Jellyfin:
    name = "Jellyfin"
    update_type = "Created"

    def __init__(self, url, token, session=None):
        self.url, self.token = url, token
        self.session = session or requests.Session()
        self.session.headers["Authorization"] = f'MediaBrowser Token="{token}"'

    def check(self):
        response = self.session.get(self.url + "/System/Info", timeout=TIMEOUT)
        response.raise_for_status()
        info = response.json()
        return self.answered(info.get("ServerName") or self.name, info.get("Version") or "")

    def answered(self, server, version):
        return tr("{v0} answered: Jellyfin {v1}.").format(v0=server, v1=version)

    def libraries(self):
        """[{"name", "kind", "paths"}] for the server's libraries; kind is "movies", "shows", or "other"."""
        response = self.session.get(self.url + "/Library/VirtualFolders", timeout=TIMEOUT)
        response.raise_for_status()
        kinds = {"movies": "movies", "tvshows": "shows"}
        return [{"name": folder.get("Name") or "", "kind": kinds.get(folder.get("CollectionType"), "other"),
                 "paths": [path for path in folder.get("Locations") or [] if path]} for folder in response.json() or []]

    def refresh(self, paths):
        """Tell Jellyfin each path was made or changed; it looks at them itself. Returns no paths: Jellyfin doesn't say
        which it couldn't place."""
        response = self.session.post(self.url + "/Library/Media/Updated",
                                     json={"Updates": [{"Path": path, "UpdateType": self.update_type} for path in paths]}, timeout=TIMEOUT)
        response.raise_for_status()
        return []

    def items(self, paths):
        """{path: [item id, and its series' id for an episode]} for the items whose files are `paths`."""
        response = self.session.get(self.url + "/Items", params={"Recursive": "true", "IncludeItemTypes": "Movie,Episode",
                                                                  "Fields": "Path"}, timeout=TIMEOUT * 4)
        response.raise_for_status()
        wanted = {path.replace("\\", "/") for path in paths}
        found = {}
        for item in (response.json() or {}).get("Items") or []:
            path = str(item.get("Path") or "").replace("\\", "/")
            if path in wanted:
                found[path] = [value for value in (item.get("Id"), item.get("SeriesId")) if value]
        return found

    def update(self, paths, metadata=True, analyze=False, wait=SCAN_WAIT, poll=SCAN_POLL):
        """After refresh(): once Jellyfin has the files, refresh their metadata and images, and their shows'. Jellyfin
        reads media details when it scans a changed file, so there is nothing more to analyze. Returns how many of
        `paths` were found."""
        deadline = time.monotonic() + min(wait, 120)
        found = {}
        while time.monotonic() < deadline:
            time.sleep(poll)
            found = self.items(paths)
            if len(found) >= len(set(paths)):
                break
        if metadata:
            done = set()
            for ids in found.values():
                for item in ids:
                    if item not in done:
                        done.add(item)
                        response = self.session.post(self.url + f"/Items/{item}/Refresh", params={
                            "MetadataRefreshMode": "FullRefresh", "ImageRefreshMode": "FullRefresh",
                            "ReplaceAllMetadata": "false", "ReplaceAllImages": "false"}, timeout=TIMEOUT)
                        response.raise_for_status()
        return len(found)


class Emby(Jellyfin):
    """Emby, which Jellyfin was forked from, answers the same requests. It takes its API key in X-Emby-Token, wants
    changed files reported as Modified, and serves everything under /emby, which the address may or may not include."""
    name = "Emby"
    update_type = "Modified"

    def __init__(self, url, token, session=None):
        url = url.rstrip("/")
        super().__init__(url if url.lower().endswith("/emby") else url + "/emby", token, session)
        del self.session.headers["Authorization"]
        self.session.headers["X-Emby-Token"] = token

    def answered(self, server, version):
        return tr("{v0} answered: Emby {v1}.").format(v0=server, v1=version)


def client(config, session=None):
    if not config["kind"]:
        raise ValueError(tr("Choose a media server in Settings → Saving files first."))
    if not config["url"].startswith(("http://", "https://")):
        raise ValueError(tr("Enter the media server's address, such as http://192.168.1.20:32400."))
    if not config["token"]:
        raise ValueError(tr("Enter the media server's token or API key in Settings → Saving files."))
    return {"plex": Plex, "jellyfin": Jellyfin, "emby": Emby}[config["kind"]](config["url"], config["token"], session)


def explain(error, kind):
    """A short reason a request to the server failed, without the token."""
    name = KINDS.get(kind, tr("The media server"))
    if isinstance(error, requests.HTTPError) and getattr(error.response, "status_code", 0) in (401, 403):
        return tr("{v0} refused the token. Check it in Settings → Saving files.").format(v0=name)
    if isinstance(error, (requests.ConnectionError, requests.Timeout)):
        return tr("{v0} didn't answer at that address.").format(v0=name)
    if isinstance(error, ElementTree.ParseError):
        return tr("{v0} sent an answer MediaFlo couldn't read.").format(v0=name)
    return str(error) if isinstance(error, ValueError) else tr("{v0} couldn't be reached: {v1}").format(v0=name, v1=type(error).__name__)


def refresh(config, paths, session=None, **waits):
    """Ask the server to look at `paths`, the files just applied, named as this computer names them. Returns (a line
    saying what was refreshed or why not, whether it worked)."""
    name = KINDS.get(config["kind"], "")
    wanted = list(dict.fromkeys(server_path(path, config["local"], config["remote"]) for path in paths))
    if not wanted:
        return "", True
    try:
        server = client(config, session)
        missed = server.refresh(wanted)
    except Exception as error:  # noqa: BLE001  Any failure is reported, and the files stay applied.
        logging.getLogger(__name__).warning("Media server refresh failed: %s", type(error).__name__)
        return tr("Not refreshed in {v0}: {v1}").format(v0=name, v1=explain(error, config["kind"])), False
    if missed and len(missed) == len(wanted):
        return tr("Not refreshed in {v0}: no library holds these folders. Check Server path in Settings → Saving files.").format(v0=name), False
    scanned = len(wanted) - len(missed)
    metadata, analyze = config.get("metadata", False), config.get("analyze", False) and config["kind"] == "plex"
    if not (metadata or analyze):
        return tr("Asked {v0} to refresh {v1} of {v2} files.").format(v0=name, v1=scanned, v2=len(wanted)), True
    try:
        found = server.update([path for path in wanted if path not in missed], metadata, analyze, **waits)
    except Exception as error:  # noqa: BLE001
        logging.getLogger(__name__).warning("Media server metadata refresh failed: %s", type(error).__name__)
        return tr("{v0} scanned {v1} files, but couldn't refresh them: {v2}").format(
            v0=name, v1=scanned, v2=explain(error, config["kind"])), False
    done = (tr("scan, refresh, and analyze") if metadata and analyze else tr("scan and refresh") if metadata else tr("scan and analyze"))
    if not found:
        return tr("{v0} scanned {v1} files, but they weren't in its library yet to refresh. Its own refresh will pick them up.").format(
            v0=name, v1=scanned), False
    return tr("Asked {v0} to {v1} {v2} of {v3} files.").format(v0=name, v1=done, v2=found, v3=len(wanted)), True


def libraries(config, session=None):
    """The server's libraries with their folders as this computer names them, and why they couldn't be read, if so:
    ({"kind", "name", "libraries": [{"name", "kind", "paths"}]}, error text)."""
    found = {"kind": config["kind"], "name": KINDS.get(config["kind"], ""), "libraries": []}
    if not config["kind"]:
        return found, ""
    try:
        listed = client(config, session).libraries()
    except Exception as error:  # noqa: BLE001  Reported to the plugin, without the token.
        return found, explain(error, config["kind"])
    found["libraries"] = [{**library, "paths": [local_path(path, config["local"], config["remote"]) for path in library["paths"]]}
                          for library in listed]
    return found, ""


def check(config, session=None):
    """Test the address and token: a line saying how the server answered, and whether it worked."""
    try:
        return client(config, session).check(), True
    except Exception as error:  # noqa: BLE001
        return explain(error, config["kind"]), False

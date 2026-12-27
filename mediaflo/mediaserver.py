"""Tell Plex or Jellyfin to look again at the folders MediaFlo just applied files to, so the new names, tags, and
artwork show without waiting for the server's own scan.

Settings → Saving files keeps the server's kind, its address, and its token: Plex's X-Plex-Token, or a Jellyfin API
key made in its Dashboard → API Keys. The token is kept in the keyring like the metadata keys.

Plex scans one library section's folder at a time: MediaFlo lists the sections, finds the one whose folder holds each
applied file, and asks it to scan just that file's folder. Jellyfin is told which files changed, and looks at them.
Paths are compared as the server sees them; when the server runs on another computer, or in a container, and sees the
library under another path, "Server path" says what the save location is called there.
"""

import logging
import posixpath
import xml.etree.ElementTree as ElementTree
from pathlib import PurePath

import requests

from . import keystore
from .i18n import tr

KINDS = {"plex": "Plex", "jellyfin": "Jellyfin"}
TOKEN_ACCOUNT, TOKEN_SETTING = "mediaserver-token", "mediaserver/token"
TIMEOUT = 15


def load_settings(settings):
    """{"kind", "url", "token", "local", "remote"}: the server chosen in Settings, with "" for kind when none is.
    `local` and `remote` are the save location as this computer and the server name it, when they differ."""
    kind = settings.value("mediaserver/kind", "", type=str)
    return {"kind": kind if kind in KINDS else "", "url": settings.value("mediaserver/url", "", type=str).strip().rstrip("/"),
            "token": keystore.load_private(settings, TOKEN_ACCOUNT, TOKEN_SETTING) if kind in KINDS else "",
            "local": settings.value("output/directory", "", type=str).strip(),
            "remote": settings.value("mediaserver/remote_path", "", type=str).strip()}


def save_settings(settings, kind, url, token, remote=""):
    settings.setValue("mediaserver/kind", kind if kind in KINDS else "")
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

    def request(self, endpoint, **params):
        response = self.session.get(self.url + endpoint, params={**params, "X-Plex-Token": self.token},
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
        return missed


class Jellyfin:
    def __init__(self, url, token, session=None):
        self.url, self.token = url, token
        self.session = session or requests.Session()
        self.session.headers["Authorization"] = f'MediaBrowser Token="{token}"'

    def check(self):
        response = self.session.get(self.url + "/System/Info", timeout=TIMEOUT)
        response.raise_for_status()
        info = response.json()
        return tr("{v0} answered: Jellyfin {v1}.").format(v0=info.get("ServerName") or "Jellyfin", v1=info.get("Version") or "")

    def refresh(self, paths):
        """Tell Jellyfin each path was made or changed; it looks at them itself. Returns no paths: Jellyfin doesn't say
        which it couldn't place."""
        response = self.session.post(self.url + "/Library/Media/Updated",
                                     json={"Updates": [{"Path": path, "UpdateType": "Created"} for path in paths]}, timeout=TIMEOUT)
        response.raise_for_status()
        return []


def client(config, session=None):
    if not config["kind"]:
        raise ValueError(tr("Choose a media server in Settings → Saving files first."))
    if not config["url"].startswith(("http://", "https://")):
        raise ValueError(tr("Enter the media server's address, such as http://192.168.1.20:32400."))
    if not config["token"]:
        raise ValueError(tr("Enter the media server's token or API key in Settings → Saving files."))
    return (Plex if config["kind"] == "plex" else Jellyfin)(config["url"], config["token"], session)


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


def refresh(config, paths, session=None):
    """Ask the server to look at `paths`, the files just applied, named as this computer names them. Returns (a line
    saying what was refreshed or why not, whether it worked)."""
    name = KINDS.get(config["kind"], "")
    wanted = list(dict.fromkeys(server_path(path, config["local"], config["remote"]) for path in paths))
    if not wanted:
        return "", True
    try:
        missed = client(config, session).refresh(wanted)
    except Exception as error:  # noqa: BLE001  Any failure is reported, and the files stay applied.
        logging.getLogger(__name__).warning("Media server refresh failed: %s", type(error).__name__)
        return tr("Not refreshed in {v0}: {v1}").format(v0=name, v1=explain(error, config["kind"])), False
    if missed and len(missed) == len(wanted):
        return tr("Not refreshed in {v0}: no library holds these folders. Check Server path in Settings → Saving files.").format(v0=name), False
    return tr("Asked {v0} to refresh {v1} of {v2} files.").format(v0=name, v1=len(wanted) - len(missed), v2=len(wanted)), True


def check(config, session=None):
    """Test the address and token: a line saying how the server answered, and whether it worked."""
    try:
        return client(config, session).check(), True
    except Exception as error:  # noqa: BLE001
        return explain(error, config["kind"]), False

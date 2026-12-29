"""What TMDB, TheTVDB, and TVmaze answered, kept on disk, so matching still works when they can't be reached.

Every answer MediaFlo gets is saved here, under its address without the API key. When a source can't be reached,
MediaFlo uses the saved answer instead, if it has one. With Work offline on (Settings → Matching & metadata), it
doesn't try the sources at all: only shows and movies looked up before can be matched, and artwork not already
downloaded is left out. Answers older than KEEP_DAYS are removed when MediaFlo starts.
"""

import hashlib
import json
import logging
import os
import time
from pathlib import Path

from . import lazy

# Imported when first used: see lazy.py.
requests = lazy.module("requests")

from .i18n import tr

# Parameters that hold a secret, left out of the name an answer is saved under.
SECRET_PARAMS = {"api_key", "apikey", "token", "X-Plex-Token"}
KEEP_DAYS = 90
SETTING = "metadata/offline"

_state = {"offline": False, "folder": None}


_not_cached = []


def __getattr__(name):
    """NotCached, made when first asked for: it is a requests.ConnectionError, and requests is loaded only when used."""
    if name == "NotCached":
        if not _not_cached:
            class NotCached(requests.ConnectionError):
                """Working offline, and this was never looked up."""
            NotCached.__module__ = __name__
            _not_cached.append(NotCached)
        return _not_cached[0]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def configure(settings=None, offline=None, folder=None):
    """Use `settings` (Work offline) or the values given. Called at start and when Settings are saved."""
    if settings is not None:
        offline = settings.value(SETTING, False, type=bool)
    if offline is not None:
        _state["offline"] = bool(offline)
    if folder is not None:
        _state["folder"] = Path(folder)


def offline():
    return _state["offline"]


def folder():
    if _state["folder"] is None:
        from .appsettings import state_root
        _state["folder"] = state_root() / "metadata-cache"
    return _state["folder"]


def key(url, params=None):
    """The name an answer is saved under: a hash of its address and parameters, without secrets."""
    kept = sorted((str(name), str(value)) for name, value in (params or {}).items()
                  if name not in SECRET_PARAMS and value is not None)
    return hashlib.sha256(json.dumps([url, kept]).encode()).hexdigest()


def _path(name):
    return folder() / name[:2] / (name + ".json")


def load(name):
    try:
        return json.loads(_path(name).read_text(encoding="utf-8"))["data"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def store(name, data):
    path = _path(name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"saved": time.time(), "data": data}), encoding="utf-8")
        os.replace(temporary, path)
    except (OSError, TypeError, ValueError) as error:
        logging.getLogger(__name__).debug("Metadata answer not saved: %s", error)


def get_json(session, url, params=None, unwrap=None, **options):
    """`session.get(url, params)`'s JSON, saved for later; the saved answer when working offline or when the source
    can't be reached. `unwrap` picks what is kept from the answer, such as TheTVDB's "data". A missing answer raises
    NotCached when offline, and the request's own error otherwise; HTTP errors such as 404 are raised as they are."""
    name = key(url, params)
    if offline():
        data = load(name)
        if data is None:
            raise __getattr__("NotCached")(tr("Working offline, and this wasn't looked up before."))
        return data
    try:
        response = session.get(url, params=params, timeout=options.get("timeout", 20))
        response.raise_for_status()
        data = response.json()
        data = unwrap(data) if unwrap else data
    except (requests.ConnectionError, requests.Timeout):
        data = load(name)
        if data is None:
            raise
        return data
    store(name, data)
    return data


def size():
    """(answers kept, bytes they take)."""
    count = total = 0
    try:
        for path in folder().rglob("*.json"):
            count += 1
            total += path.stat().st_size
    except OSError:
        pass
    return count, total


def prune(days=KEEP_DAYS):
    """Remove answers older than `days`. Returns how many were removed."""
    limit, removed = time.time() - days * 86400, 0
    try:
        for path in folder().rglob("*.json"):
            try:
                if path.stat().st_mtime < limit:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    except OSError:
        pass
    return removed


def clear():
    """Remove every saved answer. Returns how many there were."""
    return prune(days=-1)

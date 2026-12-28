"""IDs a file already carries, so it can be looked up directly instead of searched for by name: in an .nfo file beside
it or in its show's folder (Kodi), in the video's tags, or in a folder or file name ({tmdb-603}, [tvdbid-81189])."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .core import SUPPORTED, folder_season, is_file_safely, sidecar_kind, sidecar_stem

# Where an ID was found, as the reason words (see matching.id_reason).
ORIGINS = ("nfo", "tags", "folder")
NFO_LIMIT = 1_000_000
NAME_HINT = re.compile(r"[\[{(]\s*(tmdb|imdb|tvdb)(?:id)?\s*[-=:_ ]\s*(tt\d{5,10}|\d{1,9})\s*[\]})]", re.IGNORECASE)
TAG_KEYS = {"TMDB": "tmdb", "TMDBID": "tmdb", "TMDB_ID": "tmdb", "IMDB": "imdb", "IMDBID": "imdb", "IMDB_ID": "imdb",
            "TVDB": "tvdb", "TVDBID": "tvdb", "TVDB_ID": "tvdb"}
# A TV file's tags name its episode, so only tags that say the series count.
SERIES_TAG_KEYS = {"TMDB_SERIES_ID": "tmdb", "TMDB_SHOW_ID": "tmdb", "TVDB_SERIES_ID": "tvdb", "TVDB_SHOW_ID": "tvdb",
                   "IMDB_SERIES_ID": "imdb", "IMDB_SHOW_ID": "imdb"}


def clean_id(source, value):
    """The ID as it is kept: digits for TMDB and TheTVDB, tt1234567 for IMDb, or "" when it isn't one."""
    value = (value or "").strip()
    if source == "imdb":
        return value.lower() if re.fullmatch(r"tt\d{5,10}", value, re.IGNORECASE) else ""
    return value if re.fullmatch(r"\d{1,9}", value) and int(value) > 0 else ""


def name_hints(name):
    """[(source, id)] from the server-style hints in a name."""
    found = []
    for hint in NAME_HINT.finditer(name or ""):
        source = hint.group(1).lower()
        identifier = clean_id(source, hint.group(2))
        if identifier and (source, identifier) not in found:
            found.append((source, identifier))
    return found


def nfo_ids(path, root_tag):
    """[(source, id)] from an .nfo file whose top element is `root_tag`; nothing when it is missing or not readable."""
    try:
        if not is_file_safely(path) or path.stat().st_size > NFO_LIMIT:
            return []
        root = ET.fromstring(path.read_bytes())
    except (OSError, ET.ParseError, ValueError):
        return []
    if root.tag.lower() != root_tag:
        return []
    found = []

    def add(source, value):
        identifier = clean_id(source, value)
        if identifier and (source, identifier) not in found:
            found.append((source, identifier))

    for element in root.iter("uniqueid"):
        add((element.get("type") or "").strip().lower(), element.text)
    for source in ("tmdb", "imdb", "tvdb"):
        for element in root.iter(f"{source}id"):
            add(source, element.text)
    for element in root.iter("id"):
        add("imdb", element.text)
    return found


def show_folder(path):
    folder = Path(path).parent
    return folder.parent if folder_season(folder.name) is not None else folder


def tag_ids(path, kind, probe):
    """[(source, id)] from a video's tags. `probe` reads them, as properties.probe_media does."""
    try:
        raw = (probe(path).get("format") or {}).get("tags") or {}
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
        return []
    keys = SERIES_TAG_KEYS if kind == "tv" else TAG_KEYS
    found = []
    for name, value in raw.items():
        source = keys.get(str(name).upper())
        identifier = clean_id(source, str(value)) if source else ""
        if identifier and (source, identifier) not in found:
            found.append((source, identifier))
    return found


def file_ids(item, probe=None):
    """[(source, id, origin)] for a file, best first: .nfo, then tags, then names. A movie's IDs come from its own
    .nfo (or movie.nfo when it is the only video in its folder), its tags, and its file or folder name. A TV
    episode's come from tvshow.nfo and its show folder's name, since an episode's own ID says nothing of its show."""
    path = Path(item.path)
    found = []

    def add(pairs, origin):
        for source, identifier in pairs:
            if all(known[0] != source for known in found):
                found.append((source, identifier, origin))

    if item.kind == "tv":
        folder = show_folder(path)
        add(nfo_ids(folder / "tvshow.nfo", "tvshow"), "nfo")
        if not sidecar_kind(path) and is_file_safely(path):
            add(tag_ids(path, "tv", probe or _probe), "tags")
        add(name_hints(folder.name), "folder")
        return found
    own = path.parent / (sidecar_stem(path) + ".nfo")
    add(nfo_ids(own, "movie"), "nfo")
    if not found and is_file_safely(path.parent / "movie.nfo") and alone(path):
        add(nfo_ids(path.parent / "movie.nfo", "movie"), "nfo")
    if not sidecar_kind(path) and is_file_safely(path):
        add(tag_ids(path, "movie", probe or _probe), "tags")
    add(name_hints(sidecar_stem(path)), "folder")
    add(name_hints(path.parent.name), "folder")
    return found


def alone(path):
    """Whether a video is the only one in its folder."""
    try:
        return sum(1 for other in path.parent.iterdir() if other.suffix.lower() in SUPPORTED) <= 1
    except OSError:
        return False


def _probe(path):
    from .properties import probe_media
    return probe_media(path)

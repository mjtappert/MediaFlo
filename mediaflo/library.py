"""An index of the shows and movies already in the save location, so a new episode of a show you have goes in that
show's folder, and in its season folder, and a movie that already has a folder goes in it, wherever the folder
templates would otherwise put them. A library sorted by hand, or into collections, then stays as it is.

The index is read from the folders themselves: a show is a folder with season folders in it (Season 01, Season 1,
S01), or with episodes named like S01E02 directly in it; a movie is a folder named like Title (2021) with a video in
it. It is saved in MediaFlo's app data, so the library is read in full only the first time, and then again in the
background once a day, or when you ask in Settings. In between, files MediaFlo applies are added to it as they are
moved in, and a folder that has gone since is skipped.
"""

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .core import SPECIALS_FOLDER, SUPPORTED, folder_season, normalized_name, save_location_problem

YEAR_SUFFIX = re.compile(r"\s*[\(\[]((?:19|20)\d{2})[\)\]]\s*$")
EPISODE_CODE = re.compile(r"(?i)(?:^|[^a-z0-9])s\d{1,3}[ ._-]?e\d{1,4}|(?:^|[^0-9])\d{1,2}x\d{2}(?:[^0-9]|$)")
# Folders not worth reading for shows and movies.
SKIPPED = {"@eadir", "#recycle", "$recycle.bin", "lost+found", "extras", "featurettes", "behind the scenes", "subs", "subtitles"}
# How old a saved index can be before it is read again in the background.
REFRESH_AFTER = 24 * 60 * 60


def name_key(name):
    """The name a show or movie is known by, ignoring case, punctuation, a leading The, and a year at the end."""
    name = YEAR_SUFFIX.sub("", name).replace("&", " and ")
    words = normalized_name(name).split()
    if words[:1] == ["the"]:
        words = words[1:]
    return " ".join(words)


def folder_year(name):
    found = YEAR_SUFFIX.search(name)
    return found.group(1) if found else ""


@dataclass
class LibraryIndex:
    root: Path
    # name key → [(folder, year)]
    shows: dict = field(default_factory=dict)
    movies: dict = field(default_factory=dict)
    # When the library was last read in full, in seconds since the epoch.
    built: float = 0.0

    def add(self, table, folder):
        entries = table.setdefault(name_key(folder.name), [])
        if all(existing != folder for existing, _ in entries):
            entries.append((folder, folder_year(folder.name)))

    @staticmethod
    def pick(entries, year):
        """The one folder for a name: the one with the same year, or else the only one whose name gives no other year.
        None when it is not clear, so a remake never goes in the original's folder."""
        # A folder moved or removed since the library was read is no longer a place to go.
        entries = [(folder, found) for folder, found in entries if folder.is_dir()]
        if year:
            same = [folder for folder, found in entries if found == year]
            if same:
                return same[0] if len(same) == 1 else None
            entries = [(folder, found) for folder, found in entries if not found]
        return entries[0][0] if len(entries) == 1 else None

    def show_folder(self, series, year=""):
        return self.pick(self.shows.get(name_key(series or ""), []), year) if series else None

    def movie_folder(self, title, year=""):
        return self.pick(self.movies.get(name_key(title or ""), []), year) if title else None

    def existing_folder(self, item):
        """The folder of the show or movie `item` belongs to, if the library has one."""
        if item.kind == "tv":
            return self.show_folder(item.values.get("series", ""), item.values.get("series_year", ""))
        year = (re.match(r"\d{4}", item.values.get("date", "")) or [""])[0]
        return self.movie_folder(item.values.get("title", ""), year)

    def folders_for(self, item, specials=False, digits=2):
        """The folders, inside the save location, an existing show or movie folder gives `item`, or None to use the
        folder templates."""
        target = self.existing_folder(item)
        if target is None:
            return None
        if item.kind == "tv":
            target = season_folder(target, item.season, specials, digits)
        try:
            return list(target.relative_to(self.root).parts)
        except ValueError:
            return None

    def add_folder(self, here, videos):
        """Note `here` as a show or movie folder from the videos in it: a season folder's show, a folder of episodes,
        or a folder named like Title (2021)."""
        if here == self.root:
            return
        if folder_season(here.name) is not None and here.parent != self.root:
            self.add(self.shows, here.parent)
        elif any(EPISODE_CODE.search(Path(name).stem) for name in videos):
            self.add(self.shows, here)
        elif videos and folder_year(here.name):
            self.add(self.movies, here)

    def add_applied(self, path):
        """Note the folder a file MediaFlo has just moved into the library is in."""
        path = Path(path)
        if path.suffix.lower() in SUPPORTED and self.root in path.parents:
            self.add_folder(path.parent, [path.name])

    def counts(self):
        return sum(map(len, self.shows.values())), sum(map(len, self.movies.values()))

    def to_json(self):
        relative = lambda table: {key: [[str(folder.relative_to(self.root)), year] for folder, year in entries] for key, entries in table.items()}
        return {"built": self.built, "shows": relative(self.shows), "movies": relative(self.movies)}

    @classmethod
    def from_json(cls, root, data):
        absolute = lambda table: {key: [(root / folder, year) for folder, year in entries] for key, entries in table.items()}
        return cls(root, absolute(data.get("shows", {})), absolute(data.get("movies", {})), float(data.get("built", 0)))

    def existing_parts(self, item):
        """The folders, inside the save location, of the show or movie folder `item` belongs to, or None."""
        folder = self.existing_folder(item)
        try:
            return list(folder.relative_to(self.root).parts) if folder is not None else None
        except ValueError:
            return None


def season_folder(show, season, specials=False, digits=2):
    """The season's folder in a show's folder: the one already there (Specials or Season 00 for season 0), a new one
    named like the show's other season folders (Season 1 or Season 01), or Specials for season 0 when that is chosen,
    or the show's folder itself when its episodes are not in season folders."""
    seasons = []
    try:
        seasons = [child for child in show.iterdir() if child.is_dir() and folder_season(child.name) is not None]
    except OSError:
        pass
    for child in seasons:
        if folder_season(child.name) == season:
            return child
    numbered = [child for child in seasons if child.name.casefold() != SPECIALS_FOLDER.casefold()]
    if season == 0 and specials and seasons:
        return show / SPECIALS_FOLDER
    if not numbered:
        if not seasons:
            return show
        return show / (SPECIALS_FOLDER if season == 0 and specials else f"Season {str(season).zfill(digits)}")
    example = numbered[0].name
    digits = re.search(r"\d+", example)
    number = str(season).zfill(len(digits.group())) if digits.group().startswith("0") else str(season)
    return show / (example[:digits.start()] + number + example[digits.end():])


def build(root, control=None):
    """Read the shows and movies in the folder `root`. With `control` (a workers.TaskControl), say how far it has got
    and stop when asked, returning None."""
    root = Path(root)
    index = LibraryIndex(root, built=time.time())
    said = 0.0
    for count, (current, folders, files) in enumerate(os.walk(root), 1):
        if control is not None:
            if control.cancelled:
                return None
            # A few times a second is plenty, and keeps a large library on a network share from being slowed down.
            if time.monotonic() - said > 0.25:
                said = time.monotonic()
                control.describe(folders=count, folder=str(Path(current).relative_to(root)), shows=len(index.shows), movies=len(index.movies))
        folders[:] = [name for name in folders if not name.startswith(".") and name.casefold() not in SKIPPED]
        index.add_folder(Path(current), [name for name in files if Path(name).suffix.lower() in SUPPORTED])
    return index


_cache = {}
# Background reads running now, by library: set when each one ends.
_reading = {}
_lock = threading.Lock()


def index_file():
    from .appsettings import state_root

    return state_root() / "library.json"


def _saved():
    try:
        data = json.loads(index_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(index):
    """Keep `index` with the others in library.json, one for each save location used."""
    key = str(index.root.absolute())
    with _lock:
        saved = _saved()
        if not worth_keeping(index):
            if saved.pop(key, None) is None:
                return
        else:
            saved[key] = index.to_json()
        path = index_file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(path.name + ".tmp")
            temp.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, path)
        except OSError:
            pass


def index_for(root):
    """The index of `root`: the one in memory or saved, read in full only when there is none. One more than a day old
    is used as it is and read again in the background."""
    root = Path(root)
    key = str(root.absolute())
    with _lock:
        index = _cache.get(key)
        reading = _reading.get(key)
    if index is None and reading is not None:
        # The library is being read in the background already; wait for that rather than reading it twice.
        reading.wait()
        with _lock:
            index = _cache.get(key)
    if index is None:
        data = _saved().get(key)
        index = LibraryIndex.from_json(root, data) if isinstance(data, dict) else None
        if index is None or not worth_keeping(index):
            index = build(root)
            _save(index)
        if worth_keeping(index):
            with _lock:
                _cache[key] = index
    if time.time() - index.built > REFRESH_AFTER:
        refresh_in_background(root)
    return index


def refresh(root, control=None):
    """Read the library at `root` in full now, and keep the result. Returns the new index, or None when stopped
    through `control`, leaving the one before in place."""
    index = build(root, control)
    if index is None:
        return None
    with _lock:
        if worth_keeping(index):
            _cache[str(Path(root).absolute())] = index
        else:
            _cache.pop(str(Path(root).absolute()), None)
    _save(index)
    return index


def worth_keeping(index):
    """An empty library is not kept, so a drive or share not mounted when it was read is read again once it is,
    rather than taken to be empty for a day. Reading an empty folder again costs next to nothing."""
    return index.counts() != (0, 0)


def refresh_in_background(root):
    key = str(Path(root).absolute())
    with _lock:
        if key in _reading:
            return
        done = _reading[key] = threading.Event()

    def run():
        try:
            refresh(root)
        except OSError:
            pass
        finally:
            with _lock:
                _reading.pop(key, None)
            done.set()

    threading.Thread(target=run, name="MediaFlo library index", daemon=True).start()


def prepare(root):
    """Start reading the library at `root` in the background when MediaFlo knows nothing about it yet, so the first
    file applied does not wait for it."""
    key = str(Path(root).absolute())
    with _lock:
        if key in _cache:
            return
    data = _saved().get(key)
    if not (isinstance(data, dict) and worth_keeping(LibraryIndex.from_json(Path(root), data))):
        refresh_in_background(root)


def record_applied(root, paths):
    """Add the folders of files just moved into the library at `root`, so the next lookup knows them without reading
    the library again."""
    if not root or not Path(root).is_dir():
        return
    index = index_for(root)
    with _lock:
        for path in paths:
            index.add_applied(path)
    _save(index)


# Most titles one call to titles() gives, so a large library is read in pages.
TITLES_PAGE = 500


def peek(root):
    """The index of `root` if MediaFlo has it in memory or saved, without reading the library; otherwise None, and the
    library is read in the background so a later call has it."""
    key = str(Path(root).absolute())
    with _lock:
        index = _cache.get(key)
    if index is None:
        data = _saved().get(key)
        index = LibraryIndex.from_json(Path(root), data) if isinstance(data, dict) else None
        if index is None or not worth_keeping(index):
            refresh_in_background(root)
            return None
        with _lock:
            index = _cache.setdefault(key, index)
    if time.time() - index.built > REFRESH_AFTER:
        refresh_in_background(root)
    return index


def titles(index, collections=(), offset=0, limit=TITLES_PAGE, kind=""):
    """The shows and movies in `index`, from what MediaFlo already knows and without touching the disk, as
    {"total", "offset", "titles": [{"kind": "movie" or "show", "title", "year", "folder", "collection"}]}, sorted by
    title. `kind` ("movie" or "show") keeps one kind; `offset` and `limit` (at most TITLES_PAGE) page through them."""
    from .core import collection_in

    found = []
    for name, table in (("show", index.shows), ("movie", index.movies)):
        if kind in ("", name):
            for entries in table.values():
                for folder, year in entries:
                    try:
                        parts = folder.relative_to(index.root).parts
                    except ValueError:
                        parts = ()
                    found.append({"kind": name, "title": YEAR_SUFFIX.sub("", folder.name).strip() or folder.name, "year": year,
                                  "folder": str(folder), "collection": collection_in(parts[:-1], collections)})
    found.sort(key=lambda entry: (entry["title"].casefold(), entry["year"], entry["kind"], entry["folder"]))
    offset = max(0, int(offset))
    limit = min(max(1, int(limit)), TITLES_PAGE)
    return {"total": len(found), "offset": offset, "titles": found[offset:offset + limit]}


def forget():
    """Drop the indexes held in memory, so the saved ones are read again."""
    with _lock:
        _cache.clear()


class LazyIndex:
    """Reads the library only when a file is about to be given a folder in it."""

    def __init__(self, root, specials=False, digits=2):
        self.root = Path(root)
        self.specials = specials
        self.digits = digits

    def ready(self):
        # An unmounted share is not read: it would look like an empty library.
        return not save_location_problem(self.root)

    def folders_for(self, item):
        return index_for(self.root).folders_for(item, self.specials, self.digits) if self.ready() else None

    def existing_parts(self, item):
        return index_for(self.root).existing_parts(item) if self.ready() else None

    def __eq__(self, other):
        return isinstance(other, LazyIndex) and (other.root, other.specials, other.digits) == (self.root, self.specials, self.digits)

    def __hash__(self):
        return hash((self.root, self.specials, self.digits))

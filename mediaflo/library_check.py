"""Look over the shows and movies already in the save location for what doesn't add up, from their names and folders
alone: an episode there twice, a gap in a season's episode numbers, an episode in another season's folder, an
episode without a season and episode in its name, a movie folder with more than one copy, and a movie whose name
gives another year than its folder. Nothing is changed; the files found can be added to the list to match again.

The shows and movies are the ones in the library index (library.py), so the check reads only their folders.
"""

import os
import re
from pathlib import Path

from . import library
from .core import SUPPORTED, folder_season
from .i18n import plural, tr

# S01E02, S01E02-E03, S01E02E03, and 1x02: a season and its first and last episodes.
EPISODE = re.compile(r"(?i)(?:^|[^a-z0-9])s(\d{1,3})[ ._-]?e(\d{1,4})(?:[ ._-]?-?[ ._-]?e?(\d{1,4}))?(?![0-9])|(?:^|[^0-9])(\d{1,2})x(\d{2,3})(?![0-9])")
YEAR = re.compile(r"[\(\[ ._]((?:19|20)\d{2})[\)\] ._]")
# Names that mark a video as an extra rather than a copy of the movie.
EXTRAS = re.compile(r"(?i)(?:^|[^a-z])(trailer|sample|featurette|behind ?the ?scenes|deleted ?scenes?|interview|extra)s?(?:[^a-z]|$)")

ISSUES = {
    "duplicate": "Episode there twice",
    "gap": "Missing episodes",
    "season": "In another season's folder",
    "unnumbered": "No season and episode",
    "copies": "More than one copy",
    "year": "Year differs from its folder",
}


def episode_numbers(name):
    """(season, [episodes]) from a file's name, or None: S01E02-E03 is season 1, episodes 2 and 3."""
    found = EPISODE.search(name)
    if not found:
        return None
    if found.group(1) is not None:
        season, first, last = int(found.group(1)), int(found.group(2)), found.group(3)
        last = int(last) if last is not None and int(last) > first and int(last) - first < 10 else first
        return season, list(range(first, last + 1))
    return int(found.group(4)), [int(found.group(5))]


def videos(folder):
    """The videos in `folder` and the folders inside it, leaving out hidden and extras folders."""
    found = []
    for current, folders, files in os.walk(folder):
        folders[:] = [name for name in folders if not name.startswith(".") and name.casefold() not in library.SKIPPED]
        found += [Path(current) / name for name in files if Path(name).suffix.lower() in SUPPORTED and not name.startswith(".")]
    return sorted(found)


def check_show(folder):
    """[(path, issue, details)] for one show's folder."""
    rows, seen, seasons = [], {}, {}
    for path in videos(folder):
        numbers = episode_numbers(path.stem)
        if numbers is None:
            rows.append((path, "unnumbered", tr("Its name has no season and episode, such as S01E02.")))
            continue
        season, episodes = numbers
        held = folder_season(path.parent.name) if path.parent != folder else None
        if held is not None and held != season:
            rows.append((path, "season", tr("Season {v0} by its name, in the folder for season {v1}.").format(v0=season, v1=held)))
        for episode in episodes:
            seasons.setdefault(season, set()).add(episode)
            first = seen.setdefault((season, episode), path)
            if first != path:
                rows.append((path, "duplicate", tr("S{v0:02d}E{v1:02d} is also {v2}.").format(v0=season, v1=episode, v2=first.name)))
    for season, episodes in sorted(seasons.items()):
        if season == 0:
            continue
        missing = sorted(set(range(1, max(episodes) + 1)) - episodes)
        if missing:
            shown = ", ".join(str(number) for number in missing[:12]) + ("…" if len(missing) > 12 else "")
            rows.append((folder, "gap", plural(len(missing), "Season {v0} has no episode {v1}.", "Season {v0} has no episodes {v1}.")
                         .format(v0=season, v1=shown)))
    return rows


def check_movie(folder):
    """[(path, issue, details)] for one movie's folder."""
    rows = []
    copies = [path for path in videos(folder) if path.parent == folder and not EXTRAS.search(path.stem)]
    # The copy named like its folder is the one kept; the others are listed.
    copies.sort(key=lambda path: (library.name_key(path.stem) != library.name_key(folder.name)
                                  or library.folder_year(f"{path.stem}") != library.folder_year(folder.name), path.name))
    if len(copies) > 1:
        rows += [(path, "copies", tr("{v0} has {v1} videos that aren't extras.").format(v0=folder.name, v1=len(copies)))
                 for path in copies[1:]]
    wanted = library.folder_year(folder.name)
    for path in copies:
        found = YEAR.search(f" {path.stem} ")
        if wanted and found and found.group(1) != wanted:
            rows.append((path, "year", tr("{v0} by its name, {v1} by its folder.").format(v0=found.group(1), v1=wanted)))
    return rows


def check(root, control=None):
    """[(path, issue, details)] for every show and movie in the library at `root`, shows first. With `control` (a
    workers.TaskControl), it reports progress and stops when asked."""
    index = library.index_for(root)
    shows = sorted({folder for entries in index.shows.values() for folder, _ in entries})
    movies = sorted({folder for entries in index.movies.values() for folder, _ in entries})
    folders = [(folder, check_show) for folder in shows] + [(folder, check_movie) for folder in movies]
    rows = []
    for number, (folder, look) in enumerate(folders):
        if control is not None:
            if control.cancelled:
                break
            control.report(number, len(folders))
        if folder.is_dir():
            try:
                rows += look(folder)
            except OSError:
                continue
    if control is not None:
        control.report(len(folders), len(folders))
    return rows

"""Look over the shows and movies already in the save location for what doesn't add up, from their names and folders
alone: an episode there twice, a gap in a season's episode numbers, an episode in another season's folder, an
episode without a season and episode in its name, a movie folder with more than one copy, a movie whose name gives
another year than its folder, and subtitles, .nfo files, and images left without their video. Nothing is changed; the
files found can be added to the list to match again, and the ones left without their video moved to the trash.

The shows and movies are the ones in the library index (library.py), so those checks read only their folders. The
files left without a video are looked for in every folder of the library, since a folder whose video has gone is not
in the index.
"""

import os
import re
from pathlib import Path

from . import library
from .core import SUPPORTED, folder_season, is_work_file, split_subtitle_name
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
    "orphan": "Left without its video",
}

# What a library may hold as a video, so that the subtitles, .nfo files, and images of one MediaFlo does not list are
# not taken for orphans.
VIDEO_SUFFIXES = SUPPORTED | {".avi", ".mov", ".wmv", ".ts", ".m2ts", ".mts", ".mpg", ".mpeg", ".m2v", ".flv", ".webm", ".ogm", ".ogv",
                              ".divx", ".vob", ".iso", ".3gp", ".rmvb", ".asf", ".strm", ".bdmv"}
SUBTITLE_FILES = {".srt", ".ass", ".ssa", ".sub", ".idx", ".sup", ".vtt"}
IMAGE_FILES = {".jpg", ".jpeg", ".png", ".webp", ".tbn", ".bmp", ".gif"}
# Folders that hold a video's subtitles, whose files go with the videos in the folder above.
SUBTITLE_FOLDERS = {"subs", "subtitles", "subtitle", "sub"}
# Folders of artwork, extras, and metadata that belong to the folder they are in: not looked into.
LEFT_ALONE = {"extrafanart", "extrathumbs", "extras", "extra", "featurettes", "behind the scenes", "trailers", "scenes",
              "shorts", "deleted scenes", "interviews", "metadata", "@eadir", "#recycle", "$recycle.bin", "lost+found", "theme-music"}
# Artwork named after a video, in Plex, Jellyfin, Emby, and Kodi: Movie-poster.jpg, Movie-thumb.jpg, Movie.fanart.jpg.
ARTWORK_KINDS = ("thumb", "poster", "fanart", "landscape", "banner", "logo", "clearart", "clearlogo", "discart", "disc", "backdrop",
                 "background", "cover", "folder", "keyart", "screenshot", "still", "art", "characterart", "cdart")
ARTWORK_ENDING = re.compile(rf"(?i)[-._ ](?:{'|'.join(ARTWORK_KINDS)})\d*$")
# Files that belong to the folder they are in, not to one video: poster.jpg, fanart.jpg, folder.jpg, backdrop2.jpg, and
# season01-poster.jpg, season-specials-banner.jpg, season-all-poster.jpg for the seasons of a show.
FOLDER_ARTWORK = re.compile(rf"(?i)^(?:(?:{'|'.join(ARTWORK_KINDS)}|default|movie|show|tvshow|season|series|sets?|collection|actors?|extrafanart)\d*"
                            rf"|season[-_ .]*(?:\d{{1,3}}|specials|all)(?:[-_ .]*(?:{'|'.join(ARTWORK_KINDS)}))?\d*)$")
FOLDER_NFO = {"tvshow", "season", "movie", "collection", "set", "series", "show", "artist", "album"}
# A video split in parts: Movie-cd1.mkv, Movie - pt2.mkv; the subtitles of the whole movie carry the name without it.
STACKED = re.compile(r"(?i)[-._ ]+(?:cd|disc|disk|dvd|part|pt)[-._ ]*\d{1,2}$")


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
    if control is None or not control.cancelled:
        rows += check_orphans(root, control)
    return rows


def addable(rows):
    """The files in `rows` that can be added to the list to match again: not a folder with a gap, and of the files left
    without their video, only the subtitles and images that can be matched on their own."""
    from .core import sidecar_kind

    files = [path for path, kind, _ in rows if kind != "gap" and (kind != "orphan" or sidecar_kind(path))]
    return list(dict.fromkeys(path for path in files if path.is_file()))


def orphans(rows):
    """The files in `rows` left without their video."""
    return list(dict.fromkeys(path for path, kind, _ in rows if kind == "orphan" and path.is_file()))


def stems(videos):
    """The names, in lower case, that files of these videos may start with: each video's own, and a stacked one's
    without its part."""
    found = set()
    for path in videos:
        stem = path.stem.casefold()
        found.add(stem)
        whole = STACKED.sub("", stem)
        if whole != stem:
            found.add(whole)
    return found


def goes_with(name, names):
    """Whether a file's `name`, without its ending and flags, is one of `names` or starts with one and then a break, as
    Movie.English.SDH starts with Movie."""
    name = name.casefold()
    if name in names:
        return True
    return any(name.startswith(other) and not name[len(other)].isalnum() for other in names if len(name) > len(other))


def orphan_kind(path, videos, folder_name):
    """What a file needs a video for: "file" for a subtitle, .nfo file, or image named for a video, "folder" for one that
    belongs to its folder (poster.jpg, tvshow.nfo), and "" for any other file or one a video here goes with. `videos` is
    the stems of the videos it can go with."""
    suffix = path.suffix.lower()
    if suffix in SUBTITLE_FILES:
        names = [split_subtitle_name(path.name)[0]]
    elif suffix == ".nfo":
        if path.stem.casefold() in FOLDER_NFO or path.stem.casefold() == folder_name.casefold():
            return "folder"
        names = [path.stem]
    elif suffix in IMAGE_FILES:
        if FOLDER_ARTWORK.match(path.stem) or path.stem.casefold() == folder_name.casefold():
            return "folder"
        # A title may end like artwork (Dune - Disc), so the whole name counts as well.
        names = [path.stem, ARTWORK_ENDING.sub("", path.stem)]
    else:
        return ""
    return "" if any(goes_with(name, videos) for name in names) else "file"


def scan(root, control=None):
    """{folder: ([files], [subfolders])} for every folder in the library at `root`, leaving out hidden folders and the
    ones that are left alone."""
    found = {}
    pending = [Path(root)]
    while pending:
        if control is not None and control.cancelled:
            return found
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                files, folders = [], []
                for entry in entries:
                    if entry.name.startswith("."):
                        continue
                    try:
                        directory = entry.is_dir()
                    except OSError:
                        continue
                    if directory:
                        if entry.name.casefold() not in LEFT_ALONE:
                            folders.append(folder / entry.name)
                    else:
                        files.append(folder / entry.name)
        except OSError:
            continue
        found[folder] = (files, folders)
        pending.extend(folders)
    return found


def has_video(found):
    """{folder: whether it or a folder inside it holds a video}."""
    result = {}
    for folder in sorted(found, key=lambda path: len(path.parts), reverse=True):
        files, folders = found[folder]
        result[folder] = any(path.suffix.lower() in VIDEO_SUFFIXES for path in files) or any(result.get(inner) for inner in folders)
    return result


def check_orphans(root, control=None):
    """[(path, "orphan", details)] for the subtitles (.srt .ass .ssa .sub .idx .sup .vtt), .nfo files, and images in the
    library at `root` whose video is no longer there: the one with the same name, ignoring a subtitle's language and
    flags (Movie.en.forced.srt goes with Movie.mkv) and an image's -thumb, -poster, and so on. Artwork and .nfo files of
    a folder (poster.jpg, season01-poster.jpg, tvshow.nfo) go with it, and are found only when no video is left in the
    folder or any folder in it. A folder of subtitles (Subs) goes with the videos beside it."""
    found = scan(root, control)
    videos_below = has_video(found)

    def videos_in(folder):
        return [path for path in found.get(folder, ([], []))[0] if path.suffix.lower() in VIDEO_SUFFIXES]

    rows = []
    for folder, (files, _) in sorted(found.items()):
        if control is not None and control.cancelled:
            break
        in_subtitle_folder = folder.name.casefold() in SUBTITLE_FOLDERS and folder != Path(root)
        owner = folder.parent if in_subtitle_folder else folder
        own = videos_in(owner)
        names = stems(own + (videos_in(folder) if in_subtitle_folder else []))
        for path in sorted(files):
            if is_work_file(path):
                continue
            level = orphan_kind(path, names, owner.name)
            if level == "folder":
                if not videos_below.get(owner):
                    rows.append((path, "orphan", tr("{v0} has no videos left.").format(v0=owner.name)))
            elif level == "file":
                # Subs/2_English.srt: a release's subtitle folder names its files by number, so any video beside it will do.
                if in_subtitle_folder and own:
                    continue
                rows.append((path, "orphan", tr("No video in this folder is named like it.") if own
                             else tr("There is no video in this folder for it.")))
    return rows


def trash_orphans(paths, trash):
    """Move `paths` to the trash with `trash(path)`, which returns where the file went, "" when it went but the place
    is not known, or None when it could not be moved. Returns (undo logs, problems): a log for each file whose place is
    known, so Undo can put it back."""
    logs, problems = [], []
    for path in map(Path, paths):
        try:
            where = trash(path)
        except OSError as error:
            where, reason = None, str(error)
        else:
            reason = tr("It could not be moved to the trash.")
        if where is None:
            problems.append((path.name, reason))
        elif where:
            logs.append({"original": str(path), "current": str(where), "renames": [(str(path), str(where))], "created": [],
                         "replaced": [], "tags": None, "had_artwork": False, "artwork": None})
    return logs, problems

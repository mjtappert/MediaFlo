"""Preview and perform filename-only batch renames."""

import os
import re
from dataclasses import dataclass

from .core import name_ending, path_key, safe_component, sidecar_kind, sidecar_stem, subtitle_plan
from .fileops import exists_error, same_drive, taken
from .i18n import tr


TOKEN = re.compile(r"<(Original|Inc Nr:(\d{1,10}))>", re.IGNORECASE)


@dataclass(frozen=True)
class RenameEntry:
    item: object
    target: object
    subtitles: tuple


# Words a disc rip's name has that are not the show's name: THE_FLINTSTONES_THE_COMPLETE_SERIES_DISC_3.Title201_eng_4608.
DISC_NOISE = re.compile(r"(?i)\b(?:the\s+)?complete\s+(?:series|season|collection)\b|\b(?:disc|disk|dvd|bd|cd|d)\s*\d+\b|\btitle\s*\d+\b|"
                        r"\b(?:season|series|volume|vol|part)\s*\d+\b|\bs\d{1,2}\b|\b\d+\b|\b(?:eng|fre|fra|ger|deu|spa|ita|jpn)\b")
SEASON_WORD = re.compile(r"(?i)\b(?:season|series|s)\s*0*(\d{1,2})\b")
# Release tags, which mix letters and digits like a title code but say how a file was made.
RELEASE_TAG = re.compile(r"(?i)^(?:\d{3,4}[pi]|[248]k|[xh]26[45]|av1|e?ac3|aac\d*|ddp?\d*|dts\w*|mp[34]|s\d+e\d+|\d+bit|5\.1|7\.1)$")
DISC_WORD = re.compile(r"(?i)\b(?:disc|disk|dvd)\s*\d|\btitle\s*\d|^track\s*\d")


def is_title_code(word):
    """Whether a word is a code ripping software adds, mixing letters and digits, such as Title201, t00, d3, or a disc
    label's own code; release tags such as 1080p or x265 are not."""
    return bool(re.fullmatch(r"(?i)(?=[a-z\d]*[a-z])(?=[a-z\d]*\d)[a-z\d]+", word)) and not RELEASE_TAG.match(word)


def rip_name(stem):
    """The show's name in a ripped file's name: the words before its first title code, without disc words or short
    labels at their end that are not words. "" when the name has no title code or disc word, as a home video has none."""
    words = re.sub(r"[._]+|\s-\s", " ", stem).split()
    # A name run into its number with nothing before it, as in SHOW812, is the show's name.
    glued = re.fullmatch(r"([A-Za-z]{3,})\d+", words[0]) if words else None
    if glued and not DISC_NOISE.fullmatch(words[0]):
        words = [glued.group(1), *words[1:]]
    cut = next((index for index, word in enumerate(words) if is_title_code(word)), None)
    if cut is None and not glued and not DISC_WORD.search(" ".join(words)):
        return ""
    words = DISC_NOISE.sub(" ", " ".join(words[:cut])).split()
    all_capitals = " ".join(words) == " ".join(words).upper()
    # A disc label's abbreviation comes off the end, unless it is all that is left: a short word that is not a common one,
    # nor, in a name not all in capitals, an acronym such as TAS.
    while (len(words) > 1 and len(words[-1]) <= 3 and words[-1].lower() not in COMMON_SHORT_WORDS | {"us", "uk"}
           and (all_capitals or not words[-1].isupper())):
        words.pop()
    return " ".join(words)


# Short words that are words, not a label's or a show's abbreviation.
COMMON_SHORT_WORDS = {"a", "an", "the", "of", "and", "or", "in", "on", "at", "to", "for", "with", "by", "from", "my", "me",
                      "we", "is", "it", "be", "no", "not", "new", "old", "big", "man", "men", "day", "war", "one", "two",
                      "all", "our", "you", "her", "his", "who", "how", "way", "boy", "girl", "life", "love", "home", "time"}


def show_name_words(text):
    """`text` as a show's name: separators as spaces, and capitals as a title has them when it was all one case. In a
    name all in capitals, short words other than common ones stay in capitals, as CSI or US."""
    name = " ".join(re.sub(r"[._]+", " ", text).split()).strip(" -")
    # A folder's year, as in Firefly (2002), is not part of the name.
    name = re.sub(r"\s*[(\[](?:19|20)\d{2}[)\]]$", "", name)
    if name == name.lower():
        name = " ".join(word.capitalize() for word in name.split())
        name = re.sub(r"\b(Us|Uk)\b", lambda match: match.group(1).upper(), name)
    elif name == name.upper():
        name = " ".join(word if len(word) <= 4 and word.lower() not in COMMON_SHORT_WORDS else word.capitalize() for word in name.split())
    return name


def show_from_names(items):
    """(show name, season, first episode) read from files' names for a batch rename pattern, or None when they do not
    show one. A file's match comes first, then an episode's name, then a show folder with season folders, then a
    ripped file's name before its title code. The name most files give wins; the season and first episode are those the names show,
    or 1."""
    from .core import guess, series_folder

    names, seasons, episodes = {}, {}, []
    for item in items:
        if sidecar_kind(item.path) == "image":
            continue
        found = guessed = guess(item.path)
        name, season = "", None
        if item.matched and item.kind == "tv" and item.values.get("series"):
            name, season, found = item.values["series"], item.season, item
        elif guessed.kind == "tv" and guessed.query:
            name, season = guessed.query, guessed.season
        else:
            stem = sidecar_stem(item.path) if sidecar_kind(item.path) else item.path.stem
            words = re.sub(r"[._]+", " ", stem)
            folder, folder_season = series_folder(item.path)
            if folder and folder_season is not None:
                # A show folder with season folders names the show, as in Firefly (2002)/Season 01.
                name, season = folder, folder_season
            elif DISC_WORD.search(words) or any(is_title_code(word) for word in words.split()):
                # A ripped file: the name before its title code, or the folder it is in.
                season_word = SEASON_WORD.search(words)
                name, season = rip_name(stem) or folder, int(season_word.group(1)) if season_word else None
        name = show_name_words(name)
        if not name:
            continue
        key = name.casefold()
        names.setdefault(key, [0, name])[0] += 1
        if season:
            seasons[season] = seasons.get(season, 0) + 1
        if getattr(found, "kind", "") == "tv" and found.episode:
            episodes.append(found.episode)
    if not names:
        return None
    name = max(names.values(), key=lambda entry: entry[0])[1]
    season = max(seasons, key=seasons.get) if seasons else 1
    return name, season, min(episodes) if episodes else 1


def counter_positions(items, share=False):
    """Each file's place in the count. With `share`, files in one folder whose names differ only by a subtitle
    language or -thumb, such as Title201_eng.srt and Title201_fra.srt, take the place of the first of them."""
    positions, groups = [], {}
    for index, item in enumerate(items):
        key = (path_key(item.path.parent), sidecar_stem(item.path).casefold()) if share else index
        positions.append(groups.setdefault(key, len(groups)))
    return positions


def pattern_names(items, pattern, step=1, options=None, share=False):
    if not pattern.strip():
        raise ValueError(tr("Enter a filename pattern."))
    if step < 1:
        raise ValueError(tr("The counter step must be at least 1."))
    names = []
    for index, item in zip(counter_positions(items, share), items):
        def replace_token(match):
            if match.group(1).lower() == "original":
                return sidecar_stem(item.path)
            start = match.group(2)
            return str(int(start) + index * step).zfill(len(start))

        stem = TOKEN.sub(replace_token, pattern)
        if "<" in stem or ">" in stem:
            raise ValueError(tr("Unknown or incomplete token. Use <Original> or <Inc Nr:01>."))
        if stem != safe_component(stem):
            raise ValueError(tr("The pattern produces an invalid filename. Avoid unsupported characters and leading or trailing spaces or dots."))
        # A subtitle keeps its language and a thumbnail its -thumb after the new name.
        names.append(stem + name_ending(item, options))
    return names


def rename_plan(items, pattern, step, include_subtitles, options, peers, share=False):
    entries = []
    destinations = set()
    sources = set()
    # The plan is made before anything is renamed, so each folder is listed once for all the files in it.
    listings = {}
    for item, name in zip(items, pattern_names(items, pattern, step, options, share)):
        source = item.path
        if source.is_symlink() or not source.is_file():
            message = "Not a regular file: {v0}" if sidecar_kind(source) else "Not a regular video file: {v0}"
            raise ValueError(tr(message).format(v0=source))
        target = source.with_name(name)
        subtitles = tuple((old, new) for old, new in subtitle_plan(item, name, options, peers, listings) if old != new) if include_subtitles else ()
        moves = ([(source, target)] if source != target else []) + list(subtitles)
        for old, new in moves:
            if old.is_symlink() or not old.is_file():
                raise ValueError(tr("Not a regular file: {v0}").format(v0=old))
            source_key = os.path.normcase(os.path.abspath(old))
            target_key = os.path.normcase(os.path.abspath(new))
            if source_key in sources:
                raise ValueError(tr("A file would be renamed more than once: {v0}").format(v0=old))
            if target_key in destinations:
                raise ValueError(tr("Multiple files would have the same destination: {v0}").format(v0=new))
            if new.exists() or new.is_symlink():
                raise FileExistsError(tr("Destination already exists: {v0}").format(v0=new))
            sources.add(source_key)
            destinations.add(target_key)
        entries.append(RenameEntry(item, target, subtitles))
    return entries


def rename_without_links(moves):
    """Rename files on a filesystem without hard links, such as FAT or exFAT. If one rename fails, the ones already
    done are put back before the error is raised."""
    done = []
    try:
        for old, new in moves:
            if taken(new):
                raise exists_error(new)
            os.rename(old, new)
            done.append((old, new))
    except Exception:
        for old, new in reversed(done):
            if not taken(old):
                os.rename(new, old)
        raise


def rename_entry(entry):
    source = entry.item.path
    moves = list(entry.subtitles)
    if source != entry.target:
        moves.append((source, entry.target))
    linked = []
    try:
        for old, new in moves:
            if taken(new):
                raise exists_error(new)
            os.link(old, new, follow_symlinks=False)
            linked.append(new)
    except FileExistsError:
        for path in reversed(linked):
            path.unlink(missing_ok=True)
        raise
    except OSError:
        for path in reversed(linked):
            path.unlink(missing_ok=True)
        if not all(same_drive(old, new.parent) for old, new in moves):
            raise
        rename_without_links(moves)
        entry.item.path = entry.target
        return []
    warnings = []
    for old, new in moves:
        try:
            old.unlink()
        except OSError as error:
            warnings.append(f"Could not remove original {old}: {error}. Both copies remain.")
    entry.item.path = entry.target
    return warnings

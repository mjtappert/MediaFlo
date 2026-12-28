"""Preview and perform filename-only batch renames."""

import json
import os
import re
from pathlib import Path
from dataclasses import dataclass, field, fields, replace
from datetime import datetime

from .core import (SAME_RESOLUTION, filled_labels, id_values, joined_labels, media_values, name_ending, normalized_name,
                   path_key, release_tags, safe_component, save_location_problem, sidecar_kind, sidecar_stem, subtitle_plan, uses_media)
from .fileops import exists_error, move_all, same_drive, taken
from .i18n import tr


@dataclass(frozen=True)
class RenameEntry:
    item: object
    target: object
    subtitles: tuple
    # Entries that must be renamed together, because one's new name is another's old name (a swap or a chain), share a
    # group number; 0 is an entry that stands alone. See order_plan().
    group: int = 0
    # The labels the item has once renamed (item.labels), or None to leave them as they are, and the ones it had.
    labels: tuple | None = None
    labels_before: tuple = ()
    # The folders to make first, shallowest first, and the ones made: the list is filled when the entry is renamed, so Undo can remove them.
    folders: tuple = ()
    made: list = field(default_factory=list, compare=False)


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


# ---------------------------------------------------------------------------------------------------------------------
# Rename steps: changes to a file's original name, applied in order before the pattern, as in Advanced Renamer. What they give
# is what <Original> puts in the pattern. The extension is never part of the name.
# ---------------------------------------------------------------------------------------------------------------------

# A short word a title has in lower case, except at its start.
SMALL_WORDS = {"a", "an", "the", "of", "and", "or", "but", "nor", "in", "on", "at", "to", "for", "with", "by", "from", "as", "vs", "via"}

_TAG_WORDS = r"""(?:
    \d{3,4}[pi] | [248]k | uhd | hdr10\+? | hdr | dolby[ .]?vision | dovi |
    x26[45] | h[ .]?26[45] | hevc | avc | av1 | xvid | divx | 10[- ]?bit | 8[- ]?bit |
    web[-. ]?dl | web[-. ]?rip | blu[-. ]?ray | bd[-. ]?rip | br[-. ]?rip | dvd[-. ]?rip | hdtv | remux |
    dd\+\d[. ]\d | ddp?\d(?:[. ]\d)? | e?ac3 | aac\d*(?:\.\d)? | dts(?:[-. ]?hd)?(?:[-. ]?ma)? | truehd | atmos | flac | opus | mp3 |
    5\.1 | 7\.1 | proper | repack |
    (?-i:AMZN|NF|DSNP|HMAX|ATVP|HULU|PCOK)
)"""
# A release tag with the separator before it, as in ".1080p"; and one followed by the release group that ends a name, as in "x264-GROUP".
RELEASE_TAG_TEXT = re.compile(r"[ ._]?(?<![A-Za-z0-9])" + _TAG_WORDS + r"(?![A-Za-z0-9])", re.IGNORECASE | re.VERBOSE)
RELEASE_TAG_GROUP = re.compile(r"[ ._]?(?<![A-Za-z0-9])" + _TAG_WORDS + r"-[A-Za-z0-9]+\s*$", re.IGNORECASE | re.VERBOSE)
BRACKETS = re.compile(r"\s*(?:\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\})")
EMPTY_BRACKETS_LEFT = re.compile(r"\s*(?:\(\s*\)|\[\s*\]|\{\s*\})")

REMOVE_MODES = ("characters", "first", "last", "brackets", "tags")
INSERT_PLACES = ("start", "end", "position")
CASE_MODES = ("title", "lower", "upper", "sentence")


@dataclass
class ReplaceStep:
    find: str = ""
    replace: str = ""
    regex: bool = False
    match_case: bool = False
    enabled: bool = True
    kind = "replace"


@dataclass
class RemoveStep:
    mode: str = "characters"
    text: str = ""
    count: int = 1
    enabled: bool = True
    kind = "remove"


@dataclass
class InsertStep:
    text: str = ""
    where: str = "start"
    position: int = 1
    enabled: bool = True
    kind = "insert"


@dataclass
class CaseStep:
    mode: str = "title"
    enabled: bool = True
    kind = "case"


@dataclass
class SeparatorStep:
    to_spaces: bool = True
    collapse: bool = True
    trim: bool = True
    enabled: bool = True
    kind = "separators"


STEP_KINDS = {step.kind: step for step in (ReplaceStep, RemoveStep, InsertStep, CaseStep, SeparatorStep)}
STEP_CHOICES = {"mode": REMOVE_MODES, "where": INSERT_PLACES}


def step_to_dict(step):
    return {"kind": step.kind, **{item.name: getattr(step, item.name) for item in fields(step)}}


def step_from_dict(data):
    """A step from its dict, as step_to_dict() makes it, or None when `data` is not one. Values of the wrong type or outside
    what a step accepts are replaced by its defaults, so a preset from another version still loads."""
    if not isinstance(data, dict) or data.get("kind") not in STEP_KINDS:
        return None
    kind = STEP_KINDS[data["kind"]]
    default = kind()
    values = {}
    for item in fields(kind):
        value, base = data.get(item.name, getattr(default, item.name)), getattr(default, item.name)
        if isinstance(base, bool):
            value = value if isinstance(value, bool) else base
        elif isinstance(base, int):
            value = value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10 ** 6 else base
        elif not isinstance(value, str) or len(value) > 500:
            value = base
        if kind is CaseStep and item.name == "mode" and value not in CASE_MODES:
            value = base
        if item.name in ("mode", "where") and kind is not CaseStep and value not in (REMOVE_MODES if item.name == "mode" else INSERT_PLACES):
            value = base
        values[item.name] = value
    return kind(**values)


def steps_to_list(steps):
    return [step_to_dict(step) for step in steps]


def steps_from_list(data):
    return [step for step in map(step_from_dict, data if isinstance(data, list) else []) if step is not None]


def regex_replacement(text):
    """A replacement with $1 or ${1} for a group, as well as \\1, as re.sub reads it."""
    return re.sub(r"\$(\d+)|\$\{(\d+)\}", lambda match: "\\g<" + (match.group(1) or match.group(2)) + ">", text)


def replace_problem(step):
    """Why a Replace step's regular expression or replacement cannot be used, or "" when it can."""
    if not step.regex or not step.find:
        return ""
    try:
        re.compile(step.find, 0 if step.match_case else re.IGNORECASE).sub(regex_replacement(step.replace), "")
    except (re.error, IndexError) as error:
        return tr("Not a valid regular expression: {v0}").format(v0=error)
    return ""


def step_problem(step):
    return replace_problem(step) if isinstance(step, ReplaceStep) else ""


def title_case(text):
    """`text` with each word capitalized, except short words such as of, and, and the after the first, and all-capital
    acronyms of up to four letters, such as CSI. A word with a digit (1080p, S01E02) or capitals in the middle (iPhone) is left."""
    seen = []

    def word(match):
        found = match.group()
        before = text[:match.start()]
        starts = not seen or before.endswith((" - ", ": "))
        seen.append(found)
        if any(char.isdigit() for char in found):
            return found
        lower = found.lower()
        if found.isupper() and 2 <= len(found) <= 4 and lower not in COMMON_SHORT_WORDS and lower not in SMALL_WORDS:
            return found
        if found != lower and found != found.upper():
            return found
        return lower.capitalize() if starts or lower not in SMALL_WORDS else lower

    return re.sub(r"[^\W_]+(?:['’][^\W_]+)*", word, text)


def sentence_case(text):
    lower = text.lower()
    for index, char in enumerate(lower):
        if char.isalpha():
            return lower[:index] + char.upper() + lower[index + 1:]
    return lower


def remove_release_tags(name):
    found = RELEASE_TAG_GROUP.search(name) or RELEASE_TAG_TEXT.search(name)
    if not found:
        return name
    name = RELEASE_TAG_TEXT.sub("", RELEASE_TAG_GROUP.sub("", name))
    return EMPTY_BRACKETS_LEFT.sub("", name).rstrip(" ._-")


def separators_to_spaces(name):
    def separator(match):
        # A dot between two single digits, as in 5.1, stays.
        before, after = name[max(0, match.start() - 2):match.start()], name[match.end():match.end() + 2]
        single = match.group() == "." and before[-1:].isdigit() and not before[:-1].isdigit() and after[:1].isdigit() and not after[1:].isdigit()
        return "." if single else " "

    return re.sub(r"(?<=[^\W_])[._]+(?=[^\W_])", separator, name)


def apply_step(name, step):
    """`name` after one step. Raises re.error for a regular expression that cannot be used."""
    if isinstance(step, ReplaceStep):
        if not step.find:
            return name
        flags = 0 if step.match_case else re.IGNORECASE
        if step.regex:
            return re.sub(step.find, regex_replacement(step.replace), name, flags=flags)
        return re.sub(re.escape(step.find), lambda _match: step.replace, name, flags=flags)
    if isinstance(step, RemoveStep):
        if step.mode == "characters":
            return name.translate({ord(char): None for char in step.text})
        if step.mode == "first":
            return name[step.count:]
        if step.mode == "last":
            return name[:-step.count] if step.count else name
        if step.mode == "brackets":
            for _ in range(3):
                name = BRACKETS.sub("", name)
            return name
        return remove_release_tags(name)
    if isinstance(step, InsertStep):
        if not step.text:
            return name
        if step.where == "end":
            return name + step.text
        at = min(max(step.position, 1) - 1, len(name)) if step.where == "position" else 0
        return name[:at] + step.text + name[at:]
    if isinstance(step, CaseStep):
        return {"lower": str.lower, "upper": str.upper, "sentence": sentence_case}.get(step.mode, title_case)(name)
    if step.to_spaces:
        name = separators_to_spaces(name)
    if step.collapse:
        name = re.sub(r"\s{2,}", " ", name)
    if step.trim:
        name = name.strip(" \t-–—")
    return name


def apply_steps(name, steps):
    """(name, problems): `name` after each step that is turned on, in order. A step that cannot be applied, such as a
    regular expression that is not valid, is skipped and gives a problem, (its position in `steps`, why)."""
    problems = []
    for index, step in enumerate(steps):
        if not step.enabled:
            continue
        problem = step_problem(step)
        if problem:
            problems.append((index, problem))
            continue
        try:
            name = apply_step(name, step)
        except (re.error, IndexError) as error:
            problems.append((index, tr("Not a valid regular expression: {v0}").format(v0=error)))
    return name, problems


# ---------------------------------------------------------------------------------------------------------------------
# Setup and presets
# ---------------------------------------------------------------------------------------------------------------------

@dataclass
class RenameSetup:
    """Everything that decides new names but the files: what a preset holds."""
    pattern: str = "<Original>"
    start: int = 1
    digits: int = 2
    counter_step: int = 1
    share: bool = True
    per_folder: bool = False
    steps: list = field(default_factory=list)
    sort: str = "original_asc"
    labels: tuple = ()
    keep_labels: bool = False
    # Where the folders a pattern with / names start: "file" for each file's own folder, "save" for the save location.
    folders_from: str = "file"
    # What happens to the extension: "keep", "change" (to `extension`), "lower", or "upper".
    extension_mode: str = "keep"
    extension: str = ""

    def to_dict(self):
        return {"pattern": self.pattern, "start": self.start, "digits": self.digits, "counter_step": self.counter_step,
                "share": self.share, "per_folder": self.per_folder, "steps": steps_to_list(self.steps), "sort": self.sort,
                "labels": list(self.labels), "keep_labels": self.keep_labels, "folders_from": self.folders_from,
                "extension_mode": self.extension_mode, "extension": self.extension}

    @classmethod
    def from_dict(cls, data):
        data = data if isinstance(data, dict) else {}
        base = cls()

        def number(name, low, high):
            value = data.get(name, getattr(base, name))
            return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else getattr(base, name)

        def flag(name):
            value = data.get(name, getattr(base, name))
            return value if isinstance(value, bool) else getattr(base, name)

        pattern, sort = data.get("pattern", ""), data.get("sort", base.sort)
        labels = data.get("labels")
        labels = tuple(dict.fromkeys(label for label in labels if isinstance(label, str) and label.strip() and len(label) <= 200)) \
            if isinstance(labels, list) else ()
        folders_from = data.get("folders_from", base.folders_from)
        mode, extension = data.get("extension_mode", base.extension_mode), data.get("extension", "")
        return cls(pattern if isinstance(pattern, str) and len(pattern) <= 500 and pattern.strip() else base.pattern, number("start", 0, 999999999), number("digits", 1, 10),
                   number("counter_step", 1, 999999999), flag("share"), flag("per_folder"), steps_from_list(data.get("steps")),
                   sort if isinstance(sort, str) and len(sort) <= 40 else base.sort, labels, flag("keep_labels"),
                   folders_from if folders_from in ("file", "save") else base.folders_from,
                   mode if mode in EXTENSION_MODES else base.extension_mode,
                   extension if isinstance(extension, str) and len(extension) <= 32 else "")


EXTENSION_MODES = ("keep", "change", "lower", "upper")
# The containers a video's extension can say, by extension, and the bytes that say it: (offset, bytes).
CONTAINER_EXTENSIONS = {"matroska": ("mkv", "mka", "mk3d", "webm"), "mp4": ("mp4", "m4v", "mov", "m4a", "m4b", "3gp", "3g2"), "avi": ("avi",),
                        "mpegts": ("ts", "m2ts", "mts"), "mpeg": ("mpg", "mpeg", "vob", "m2v"), "asf": ("wmv", "wma", "asf"), "flv": ("flv",),
                        "ogg": ("ogv", "ogg")}
CONTAINER_OF = {extension: family for family, extensions in CONTAINER_EXTENSIONS.items() for extension in extensions}


def extension_problem(text):
    """Why `text` cannot be a file extension (a leading dot is allowed), or "" when it can."""
    name = text.strip().lstrip(".")
    if not name:
        return tr("Type the extension to change to, such as mkv.")
    if UNSAFE_CHARACTERS.search(name) or any(char.isspace() for char in name) or "." in name:
        return tr("An extension can't have spaces, dots inside it, slashes, or any of these characters: {v0}").format(v0='< > : " | ? * \\')
    if len(name) > 16:
        return tr("An extension can be at most 16 characters.")
    return ""


def changed_ending(ending, setup, main=True):
    """`ending` (what follows a new name: .mkv, or .en.srt, or -thumb.jpg) with the extension option applied to the last
    extension. "Change to" is only for the video files being renamed (`main`); lower and upper case are for the files that go
    with them too."""
    head, dot, tail = ending.rpartition(".")
    if setup.extension_mode == "change" and main and not extension_problem(setup.extension):
        return head + "." + setup.extension.strip().lstrip(".") if dot or not ending else ending + "." + setup.extension.strip().lstrip(".")
    if setup.extension_mode in ("lower", "upper") and dot:
        return head + dot + (tail.lower() if setup.extension_mode == "lower" else tail.upper())
    return ending


def container_in(header):
    """The container a file's first bytes say, or ""."""
    if header[:4] == b"\x1aE\xdf\xa3":
        return "matroska"
    if header[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"):
        return "mp4"
    if header[:4] == b"RIFF" and header[8:12] == b"AVI ":
        return "avi"
    if header[:4] == b"\x00\x00\x01\xba" or header[:4] == b"\x00\x00\x01\xb3":
        return "mpeg"
    if header[:4] == b"\x30\x26\xb2\x75":
        return "asf"
    if header[:3] == b"FLV":
        return "flv"
    if header[:4] == b"OggS":
        return "ogg"
    if header[:1] == b"\x47" or header[4:5] == b"\x47":
        return "mpegts"
    return ""


def container_problem(context, path, ending):
    """A Problem (a warning) when the extension in `ending` is not the kind of file `path` is: renaming changes the name only,
    not what is inside. What the file is comes from its first bytes, or else from its own extension. None when it fits or is not known."""
    new = ending.rpartition(".")[2].lower()
    old = path.suffix.lstrip(".").lower()
    if new == old:
        return None
    real = context.container(path) or CONTAINER_OF.get(old, "")
    if not real or CONTAINER_OF.get(new) == real:
        return None
    return Problem("container", tr("Only the name changes, not the file: this looks like {v0} data, which a .{v1} file is not.").format(v0=real, v1=new), False)


PRESETS_KEY = "batch_rename/presets"
LAST_KEY = "batch_rename/last"


def _stored(settings, key):
    try:
        data = json.loads(settings.value(key, "", type=str) or "null")
    except (TypeError, ValueError):
        return None
    return data


def load_presets(settings):
    """{name: RenameSetup} of the saved presets, in the order they were saved."""
    data = _stored(settings, PRESETS_KEY)
    return {name: RenameSetup.from_dict(setup) for name, setup in data.items() if isinstance(name, str) and name} if isinstance(data, dict) else {}


def save_preset(settings, name, setup):
    presets = {preset: value.to_dict() for preset, value in load_presets(settings).items()}
    presets[name] = setup.to_dict()
    settings.setValue(PRESETS_KEY, json.dumps(presets, ensure_ascii=False))


def delete_preset(settings, name):
    presets = {preset: value.to_dict() for preset, value in load_presets(settings).items() if preset != name}
    settings.setValue(PRESETS_KEY, json.dumps(presets, ensure_ascii=False))


def load_last(settings):
    """The setup last used, or None."""
    data = _stored(settings, LAST_KEY)
    return RenameSetup.from_dict(data) if isinstance(data, dict) else None


def save_last(settings, setup):
    settings.setValue(LAST_KEY, json.dumps(setup.to_dict(), ensure_ascii=False))


# ---------------------------------------------------------------------------------------------------------------------
# Tokens in the pattern
# ---------------------------------------------------------------------------------------------------------------------

TOKEN_PATTERN = re.compile(r"<([^<>]*)>")
MATCH_TOKENS = ("title", "year", "show", "season", "episode", "episode title", "s00e00")
MEDIA_TOKENS = ("resolution", "video codec", "audio", "hdr", "duration")
DATE_TOKENS = ("created", "modified")
FILE_TOKENS = ("folder", "parent folder", "size")
NUMBER_TOKENS = ("season", "episode")
ALL_TOKENS = ("original", "inc nr", "labels", *MATCH_TOKENS, *MEDIA_TOKENS, *FILE_TOKENS, *DATE_TOKENS)
DEFAULT_DATE_FORMAT = "yyyy-MM-dd"
DATE_FORMAT_PARTS = re.compile(r"yyyy|yy|MM|dd|HH|mm|ss")
# Characters a title or folder name has that a filename cannot.
UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
PENDING = "…"


def token_menu():
    """The tokens Insert token offers, as (group, [(label, text to insert)])."""
    return [(tr("Match"), [(tr("Title"), "<Title>"), (tr("Year"), "<Year>"), (tr("Show"), "<Show>"), (tr("Season"), "<Season:00>"),
                           (tr("Episode"), "<Episode:00>"), (tr("Episode title"), "<Episode title>"), (tr("Season and episode"), "<S00E00>")]),
            (tr("File"), [(tr("Resolution"), "<Resolution>"), (tr("Video codec"), "<Video codec>"), (tr("Audio"), "<Audio>"), (tr("HDR"), "<HDR>"),
                          (tr("Duration"), "<Duration>"), (tr("Folder"), "<Folder>"), (tr("Parent folder"), "<Parent folder>"), (tr("Size"), "<Size>"),
                          (tr("Labels"), "<Labels>")]),
            (tr("Dates"), [(tr("Created"), f"<Created:{DEFAULT_DATE_FORMAT}>"), (tr("Modified"), f"<Modified:{DEFAULT_DATE_FORMAT}>")])]


@dataclass(frozen=True)
class Token:
    text: str
    key: str
    argument: str | None = None


def parse_pattern(pattern):
    """(parts, problems): the pattern as text and Tokens in order, and what is wrong with it, as sentences."""
    problems, parts, position = [], [], 0
    if not pattern.strip():
        return [], [tr("Enter a filename pattern.")]
    for match in TOKEN_PATTERN.finditer(pattern):
        parts.append(pattern[position:match.start()])
        position = match.end()
        name, colon, argument = match.group(1).partition(":")
        key, argument = " ".join(name.split()).casefold(), argument if colon else None
        if key not in ALL_TOKENS:
            problems.append(tr("Unknown token: {v0}").format(v0=match.group()))
            continue
        problem = format_problem(key, argument)
        if problem:
            problems.append(tr("{v0} can't be used: {v1}").format(v0=match.group(), v1=problem))
            continue
        parts.append(Token(match.group(), key, argument))
    parts.append(pattern[position:])
    if any(isinstance(part, str) and ("<" in part or ">" in part) for part in parts):
        problems.append(tr("Unknown or incomplete token. Use Insert token to see the tokens."))
    return parts, list(dict.fromkeys(problems))


def format_problem(key, argument):
    """Why a token's format (the text after its colon) is not valid, or "" when it is."""
    if key == "inc nr":
        return "" if argument and re.fullmatch(r"\d{1,10}", argument) else tr("the counter needs its start, such as <Inc Nr:01>")
    if key in NUMBER_TOKENS:
        return "" if argument is None or re.fullmatch(r"0{1,10}", argument) else tr("use 0, 00, or 000 for the digits")
    if key in DATE_TOKENS:
        return "" if argument is None or argument.strip() else tr("give a date format, such as yyyy-MM-dd")
    return "" if argument is None else tr("this token takes no format")


def format_date(moment, text):
    parts = {"yyyy": f"{moment.year:04d}", "yy": f"{moment.year % 100:02d}", "MM": f"{moment.month:02d}", "dd": f"{moment.day:02d}",
             "HH": f"{moment.hour:02d}", "mm": f"{moment.minute:02d}", "ss": f"{moment.second:02d}"}
    return DATE_FORMAT_PARTS.sub(lambda match: parts[match.group()], text)


def duration_text(minutes):
    total = round(float(minutes))
    return f"{total // 60}h{total % 60:02d}m" if total >= 60 else f"{total}m"


class TokenContext:
    """What reading tokens remembers between files and previews, such as each file's size and dates."""

    def __init__(self, upper=False):
        self.stats = {}
        # Whether details read from the video, such as a codec, are in capitals, as in Settings.
        self.upper = upper

    def container(self, path):
        """The container a video's first bytes say (see container_in), read once."""
        key = ("container", path)
        if key not in self.stats:
            try:
                with open(path, "rb") as stream:
                    self.stats[key] = container_in(stream.read(16))
            except OSError:
                self.stats[key] = ""
        return self.stats[key]

    def stat(self, path):
        if path not in self.stats:
            try:
                self.stats[path] = path.stat()
            except OSError:
                self.stats[path] = None
        return self.stats[path]


def clean_value(text):
    return " ".join(UNSAFE.sub(" ", str(text)).split())


def token_value(item, token, context):
    """(text, missing): a token's text for `item`. `missing` is why there is none, as a message naming the token, or ""
    when there is a value, or an empty one that is right, such as the HDR of a video without HDR. PENDING stands for details
    not read yet."""
    key = token.key
    values = item.values
    matched = item.matched
    tv = item.kind == "tv"
    nothing = tr("No match for {v0}").format(v0=token.text)
    if key in MATCH_TOKENS:
        if key in ("season", "episode", "s00e00"):
            # A television file's numbers come from its name when it has no match yet.
            if not (tv and item.episode):
                return "", nothing
            season, episode = item.season, item.episode
            if key == "s00e00":
                return f"S{season:02d}E{episode:02d}", ""
            number = season if key == "season" else episode
            return str(number).zfill(len(token.argument or "")), ""
        if not matched:
            return "", nothing
        if key == "title":
            text = values.get("series" if tv else "title", "")
        elif key == "show":
            text = values.get("series", "") if tv else ""
        elif key == "year":
            text = values.get("series_year", "") if tv else (values.get("date", "") or "")[:4]
        else:
            text = values.get("title", "") if tv else ""
        return (clean_value(text), "") if str(text).strip() else ("", nothing)
    if key in MEDIA_TOKENS:
        if item.media is None:
            return PENDING, ""
        media = item.media
        missing = tr("No video details for {v0}").format(v0=token.text)
        if key == "resolution":
            text = media.get("quality") or media.get("resolution") or ""
        elif key == "video codec":
            text = media.get("codec") or ""
        elif key == "audio":
            text = " ".join(part for part in (media.get("audio"), media.get("channels")) if part) if media.get("audio") else ""
        elif key == "hdr":
            # A video without HDR has an empty one; a file whose details could not be read has none to give.
            return (media.get("hdr") or "", "") if media.get("codec") else ("", missing)
        else:
            text = duration_text(media["minutes"]) if media.get("minutes") else ""
        return (str(text), "") if text else ("", missing)
    path = item.path
    if key == "folder":
        text = clean_value(path.parent.name)
    elif key == "parent folder":
        text = clean_value(path.parent.parent.name) if path.parent != path.parent.parent else ""
    else:
        stat = context.stat(path)
        if stat is None:
            return "", tr("No value for {v0}").format(v0=token.text)
        if key == "size":
            from .properties import size_text

            return size_text(stat.st_size), ""
        moment = stat.st_mtime
        if key == "created":
            moment = getattr(stat, "st_birthtime", None) or stat.st_mtime
        return format_date(datetime.fromtimestamp(moment), token.argument or DEFAULT_DATE_FORMAT), ""
    return (text, "") if text else ("", tr("No value for {v0}").format(v0=token.text))


# Stands for a / the pattern has, which makes a folder; a / that a token gives is not one, and is a problem of its own.
FOLDER_MARK = "\ue001"


def label_details(item, context):
    """The fields a label can use for `item`: what was read from the video, and its match's IDs."""
    return {**media_values(item.media, context.upper), **id_values(item.match_source or "tmdb", item.tmdb_id if item.matched else None)}


def labels_pending(item, labels):
    """Whether a label needs the video's details, which have not been read yet."""
    return item.media is None and any(uses_media(label) for label in labels)


def kept_tags(item, chosen):
    """The release tags and labels already in the file's name, as a name's tags are kept (see core.proposed_filename), without
    those `chosen` says again: 1080p, [HDR10], pt1. 4K and 2160p count as one."""
    words = set(normalized_name(" ".join(chosen)).split())
    words |= {SAME_RESOLUTION[word] for word in words if word in SAME_RESOLUTION}
    tags = release_tags(sidecar_stem(item.path))
    tags = [tag if tag.lstrip().startswith("[") else tag.replace(" ", "") for tag in tags]
    return [tag for tag in tags if not set(normalized_name(tag).split()) <= words]


def expand_pattern(parts, item, number, setup, context, original=None):
    """(names, missing, pending): the pattern's text for `item` as the `number`-th file counted (from 0), as a folder name for
    each / in the pattern and the file's name last; the messages for tokens with no value; and whether the details of the
    video are still being read. `original` is the name <Original> gives, the file's name after the steps; the labels are put
    at <Labels>, or else after the name, with the tags kept from the old name when that is on."""
    original = sidecar_stem(item.path) if original is None else original
    labels = filled_labels(setup.labels, label_details(item, context)) if setup.labels else []
    stem, missing, pending, placed = [], [], False, False
    for part in parts:
        if isinstance(part, str):
            stem.append(part.replace("/", FOLDER_MARK))
        elif part.key == "original":
            stem.append(original)
        elif part.key == "inc nr":
            start = part.argument
            stem.append(str(int(start) + number * setup.counter_step).zfill(len(start)))
        elif part.key == "labels":
            placed = True
            stem.append(joined_labels(labels, attach=False))
        else:
            text, problem = token_value(item, part, context)
            stem.append(text)
            pending = pending or text == PENDING
            if problem:
                missing.append(problem)
    names = "".join(stem).split(FOLDER_MARK)
    if placed and not labels:
        names = [re.sub(r" {2,}", " ", name).strip() for name in names]
    # Tags kept are read from the raw name, as the steps may have taken them out of the original.
    kept = kept_tags(item, labels) if setup.keep_labels else []
    kept = [tag for tag in kept if tag.strip().casefold() not in names[-1].casefold()]
    names[-1] += joined_labels([*kept, *([] if placed else labels)])
    return names, list(dict.fromkeys(missing)), pending


def steps_unused(setup):
    """Whether steps are turned on that the pattern leaves out, as it has no <Original> to put their result in."""
    parts, _ = parse_pattern(setup.pattern)
    return any(step.enabled for step in setup.steps) and not any(isinstance(part, Token) and part.key == "original" for part in parts)


def uses_video_details(pattern, labels=()):
    """Whether the pattern or a label asks for details read from the video."""
    parts, _ = parse_pattern(pattern)
    return any(isinstance(part, Token) and part.key in MEDIA_TOKENS for part in parts) or any(uses_media(label) for label in labels)


def counter_positions(items, share=False, included=None, per_folder=False, folders=None):
    """Each file's place in the count. With `share`, files in one folder whose names differ only by a subtitle
    language or -thumb, such as Title201_eng.srt and Title201_fra.srt, take the place of the first of them. A file that
    is not `included` (a list of flags) has no place, None, and takes no number; with `per_folder` each folder counts
    from the start. `folders` is the folder each file will be in, where that is not the one it is in now."""
    positions, groups = [], {}
    for index, item in enumerate(items):
        if included is not None and not included[index]:
            positions.append(None)
            continue
        folder = path_key(folders[index] if folders else item.path.parent)
        key = (folder, sidecar_stem(item.path).casefold()) if share else index
        counted = groups.setdefault(folder if per_folder else None, {})
        positions.append(counted.setdefault(key, len(counted)))
    return positions


# ---------------------------------------------------------------------------------------------------------------------
# Checking a name
# ---------------------------------------------------------------------------------------------------------------------

RESERVED_NAME = re.compile(r"(?i)^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$")
UNSAFE_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
LONGEST_NAME = 255
LONGEST_PATH = 260


@dataclass
class Problem:
    """Something wrong with one row. A blocking problem stops the rename; a warning only says."""
    kind: str
    text: str
    blocking: bool = True


def problem_label(kind):
    """The short word a row's pill shows for a kind of problem."""
    return {"empty": tr("Empty name"), "characters": tr("Bad characters"), "edge": tr("Space or dot"), "reserved": tr("Reserved name"),
            "long": tr("Too long"), "path": tr("Long path"), "duplicate": tr("Same name"), "taken": tr("Name taken"),
            "missing": tr("No value"), "wait": tr("Reading…"), "subtitle": tr("Subtitle"), "file": tr("Not a file"),
            "folder": tr("Folder"), "drive": tr("Other drive"), "container": tr("Other format")}.get(kind, tr("Problem"))


def name_problems(stem, ending, folder=None):
    """What is wrong with a new name, `stem` + `ending`, as Problems. `folder` is the path it goes in, to check the whole path."""
    if not stem.strip():
        return [Problem("empty", tr("The new name is empty."))]
    problems = []
    bad = UNSAFE_CHARACTERS.findall(stem + ending)
    if bad:
        shown = ", ".join(dict.fromkeys(char if char >= " " else tr("control characters") for char in bad))
        problems.append(Problem("characters", tr("A filename can't have these characters: {v0}").format(v0=shown)))
    if stem != stem.strip(" .") or stem != stem.lstrip():
        problems.append(Problem("edge", tr("A filename can't start or end with a space or dot.")))
    if RESERVED_NAME.match(stem.split(".")[0].rstrip()):
        problems.append(Problem("reserved", tr("{v0} is a name Windows reserves for a device.").format(v0=stem.split(".")[0].rstrip())))
    if len((stem + ending).encode("utf-8")) > LONGEST_NAME:
        problems.append(Problem("long", tr("The new name is longer than {v0} characters.").format(v0=LONGEST_NAME)))
    elif folder is not None and len(str(folder)) + 1 + len(stem + ending) > LONGEST_PATH:
        problems.append(Problem("path", tr("The whole path is longer than {v0} characters, which Windows can't open.").format(v0=LONGEST_PATH), False))
    return problems


FOLDER_KINDS = ("empty", "characters", "edge", "reserved", "long", "folder")


def folder_problems(folders):
    """What is wrong with the folder names a pattern makes, `folders` (every name but the file's own), as Problems: a / at the
    start (a path from the root), an empty or doubled one, .., and the checks a file's name gets."""
    problems = []
    for position, folder in enumerate(folders):
        if folder in (".", ".."):
            problems.append(Problem("folder", tr("A folder can't be named {v0}.").format(v0=folder)))
        elif not folder.strip():
            problems.append(Problem("folder", tr("The pattern can't start with /, as a path from the root.") if position == 0 and len(folders) > 0
                                    and folders[0] == "" else tr("A folder name in the pattern is empty. Check for a doubled or last /.")))
        else:
            problems += [Problem(found.kind if found.kind != "path" else "path", tr("Folder {v0}: {v1}").format(v0=folder, v1=found.text), found.blocking)
                         for found in name_problems(folder, "") if found.kind != "empty"]
    return problems


def missing_folders(directory):
    """The folders on the way to `directory` that do not exist yet, the shallowest first."""
    found, path = [], Path(directory)
    while not (path.exists() or path.is_symlink()) and path != path.parent:
        found.append(path)
        path = path.parent
    return found[::-1]


def directory_problem(source, directory):
    """A Problem when a file cannot be moved from `source` into `directory`, which may not exist yet, or None."""
    anchor = Path(directory)
    while not (anchor.exists() or anchor.is_symlink()) and anchor != anchor.parent:
        anchor = anchor.parent
    if not anchor.is_dir():
        return Problem("taken", tr("A file named {v0} is where the folder would go.").format(v0=anchor.name))
    if not same_drive(source, anchor):
        return Problem("drive", tr("The folder is on another drive. Batch rename moves files only within a drive; use Apply to move them elsewhere."))
    return None


@dataclass
class RowPlan:
    item: object
    included: bool = True
    # The new name with its ending, the folders (names) it goes in below its starting folder, and the original name after the steps.
    name: str = ""
    folders: tuple = ()
    cleaned: str = ""
    target: object = None
    subtitles: tuple = ()
    problems: list = field(default_factory=list)
    changed: bool = False

    @property
    def blocking(self):
        return any(problem.blocking for problem in self.problems)

    @property
    def shown(self):
        """The new name with its folders, as a relative path."""
        return "/".join([*self.folders, self.name])


@dataclass
class Plan:
    rows: list
    pattern_problems: list = field(default_factory=list)
    step_problems: dict = field(default_factory=dict)
    # The save location the folders start from, or None when each file's own folder is where they start.
    root: object = None
    # Why the extension option cannot be used, or "".
    extension_problem: str = ""

    @property
    def entries(self):
        """The renames to do, in an order that is safe, as RenameEntry."""
        entries = []
        for row in self.rows:
            if row.included and row.changed and not row.blocking:
                made = []
                for folder in [row.target.parent, *(new.parent for _, new in row.subtitles)]:
                    made += [path for path in missing_folders(folder) if path not in made]
                entries.append(RenameEntry(row.item, row.target, row.subtitles, folders=tuple(sorted(made, key=lambda path: len(path.parts)))))
        return order_plan(entries)

    @property
    def blocked(self):
        return any(row.included and row.blocking for row in self.rows)

    @property
    def ready(self):
        return not self.pattern_problems and not self.extension_problem and not self.blocked and any(row.included and row.changed for row in self.rows)


def cleaned_names(items, steps):
    """[(each file's original name after the steps, its step problems)], without its extension."""
    return [apply_steps(sidecar_stem(item.path), steps) for item in items]


def plan_rows(items, setup, options, include_subtitles, peers, excluded=(), context=None, save_location=""):
    """Plan a batch rename without raising: a Plan with a RowPlan for each of `items`, its new name, subtitles, and what is
    wrong with it. `excluded` holds the id() of the items left out; they take no number. `save_location` is where the
    folders start with folders_from "save". Nothing is renamed or made."""
    context = context or TokenContext()
    parts, pattern_problems = parse_pattern(setup.pattern)
    root = None
    if setup.folders_from == "save":
        found = save_location_problem(save_location) if save_location else tr("Set a save location in Settings → Saving files to start folders from it.")
        if found:
            pattern_problems = [*pattern_problems, found]
        else:
            root = Path(save_location)
    placed_folders = None
    extension_found = extension_problem(setup.extension) if setup.extension_mode == "change" else ""
    cleaned = cleaned_names(items, setup.steps)
    if setup.per_folder and not pattern_problems:
        # A file counts in the folder it ends up in, which the pattern may decide.
        placed_folders = [(root or item.path.parent).joinpath(*[name for name in expand_pattern(parts, item, 0, setup, context, original)[0][:-1]
                                                              if name not in ("", ".", "..")])
                          for item, (original, _) in zip(items, cleaned)]
    positions = counter_positions(items, setup.share, [id(item) not in excluded for item in items], setup.per_folder, placed_folders)
    plan = Plan([RowPlan(item, position is not None) for item, position in zip(items, positions)], pattern_problems, root=root, extension_problem=extension_found)
    listings = {}
    for row, position, (original, issues) in zip(plan.rows, positions, cleaned):
        if not row.included:
            continue
        source = row.item.path
        if source.is_symlink() or not source.is_file():
            message = "Not a regular file: {v0}" if sidecar_kind(source) else "Not a regular video file: {v0}"
            row.problems.append(Problem("file", tr(message).format(v0=source)))
            continue
        if pattern_problems:
            continue
        plan.step_problems.update(dict(issues))
        row.cleaned = original
        names, missing, pending = expand_pattern(parts, row.item, position, setup, context, original)
        stem, row.folders = names[-1], tuple(names[:-1])
        pending = pending or labels_pending(row.item, setup.labels)
        ending = changed_ending(name_ending(row.item, options), setup, not sidecar_kind(source))
        row.name = stem + ending
        if pending:
            row.problems.append(Problem("wait", tr("Reading the video's details…")))
            continue
        row.problems += [Problem("missing", text) for text in missing]
        directory = (root or source.parent).joinpath(*row.folders)
        folder_found = folder_problems(row.folders)
        row.problems += folder_found + name_problems(stem, ending, directory if not folder_found else source.parent)
        if folder_found or any(problem.kind in FOLDER_KINDS for problem in row.problems):
            continue
        if setup.extension_mode == "change" and not extension_found and not sidecar_kind(source):
            found = container_problem(context, source, ending)
            if found:
                row.problems.append(found)
        row.target = directory / row.name
        if directory != source.parent:
            found = directory_problem(source, directory)
            if found:
                row.problems.append(found)
                continue
        subtitles = ()
        if include_subtitles:
            try:
                # Lower and upper case reach the subtitles and images that go with the video, but "change to" does not.
                subtitles = tuple((old, (new if directory == source.parent else directory / new.name).with_name(changed_ending(new.name, setup, False)
                                                                                    if setup.extension_mode in ("lower", "upper") else new.name))
                                  for old, new in subtitle_plan(row.item, row.name, options, peers, listings))
                subtitles = tuple((old, new) for old, new in subtitles if old != new)
            except (ValueError, OSError) as error:
                # Subtitles beside a file whose name stays are left as they are.
                if row.target != source:
                    row.problems.append(Problem("subtitle", str(error)))
        row.subtitles = subtitles
        row.changed = row.target != source or bool(subtitles)
    check_conflicts(plan)
    return plan


def check_conflicts(plan):
    """Add the problems that come from files together: a name two files would get, and a name another file has that is not
    being renamed away. A name that is another renamed file's old one is fine; see order_plan()."""
    moves = []
    for row in plan.rows:
        if not row.included or row.target is None:
            continue
        if row.target != row.item.path:
            moves.append((row, row.item.path, row.target))
        moves.extend((row, old, new) for old, new in row.subtitles)
    sources = {path_key(old) for _, old, _ in moves}
    by_target = {}
    for row, old, new in moves:
        by_target.setdefault(path_key(new), []).append((row, old, new))
        if old != row.item.path and (old.is_symlink() or not old.is_file()):
            row.problems.append(Problem("file", tr("Not a regular file: {v0}").format(v0=old)))
    for same in by_target.values():
        rows = list(dict.fromkeys(id(row) for row, _, _ in same))
        for row, _, new in same:
            if len(rows) > 1:
                others = [other.name for other_row, other, _ in same if other_row is not row][:1]
                row.problems.append(Problem("duplicate", tr("{v0} would get the same new name.").format(v0=others[0] if others else new.name)))
            elif taken(new) and path_key(new) not in sources:
                row.problems.append(Problem("taken", tr("A file named {v0} already exists.").format(v0=new.name)))
    for row in plan.rows:
        # One problem of a kind is enough for a row.
        row.problems = [problem for index, problem in enumerate(row.problems)
                        if not any(earlier.kind == problem.kind and earlier.text == problem.text for earlier in row.problems[:index])]


def order_plan(entries):
    """`entries` in the order they are renamed, with the ones that cannot be renamed one at a time marked as a group: those whose
    new name is another's old name (a swap, or a chain A to B to C), or its own with other capitals on a filesystem that
    ignores them. A group is renamed all at once, through temporary names (see rename_together()). The others stay as they were."""
    def moves(entry):
        pairs = ([(entry.item.path, entry.target)] if entry.item.path != entry.target else []) + list(entry.subtitles)
        return pairs

    owners = {}
    for number, entry in enumerate(entries):
        for old, _ in moves(entry):
            owners[path_key(old)] = number
    parent = list(range(len(entries)))

    def find(number):
        while parent[number] != number:
            parent[number] = parent[parent[number]]
            number = parent[number]
        return number

    entangled = set()
    for number, entry in enumerate(entries):
        for old, new in moves(entry):
            other = owners.get(path_key(new))
            if other is not None:
                entangled.add(number)
                entangled.add(other)
                parent[find(number)] = find(other)
    groups, ordered, numbers = {}, [], {}
    for number, entry in enumerate(entries):
        if number in entangled:
            groups.setdefault(find(number), []).append(number)
    for number, entry in enumerate(entries):
        root = find(number)
        if number not in entangled:
            ordered.append(entry)
        elif root not in numbers:
            numbers[root] = len(numbers) + 1
            ordered.extend(replace(entries[member], group=numbers[root]) for member in groups[root])
    return ordered


def pattern_names(items, pattern, step=1, options=None, share=False, steps=(), per_folder=False, labels=(), keep_labels=False, upper=False):
    """The new names `pattern` gives `items`, with their endings. Raises ValueError for a pattern that cannot be used, or a
    name that is not valid."""
    if step < 1:
        raise ValueError(tr("The counter step must be at least 1."))
    setup = RenameSetup(pattern=pattern, counter_step=step, share=share, per_folder=per_folder, steps=list(steps), labels=tuple(labels),
                        keep_labels=keep_labels)
    parts, problems = parse_pattern(pattern)
    if problems:
        raise ValueError(problems[0])
    if any(isinstance(part, str) and "/" in part for part in parts):
        # Folders are made in the batch rename window; a name given from another computer, or typed in the list, stays in its folder.
        raise ValueError(tr("This rename can't make folders. Take the / out of the pattern, or use Batch rename in the MediaFlo window."))
    context, names = TokenContext(upper), []
    for position, item, (original, _) in zip(counter_positions(items, share, None, per_folder), items, cleaned_names(items, setup.steps)):
        (stem,), missing, pending = expand_pattern(parts, item, position, setup, context, original)
        if pending or labels_pending(item, setup.labels):
            raise ValueError(tr("Reading the video's details…"))
        if missing:
            raise ValueError(missing[0])
        ending = name_ending(item, options)
        found = next((problem for problem in name_problems(stem, ending) if problem.blocking), None)
        if found:
            raise ValueError(tr("The pattern produces an invalid filename. Avoid unsupported characters and leading or trailing spaces or dots.")
                             if found.kind in ("characters", "edge", "reserved") else found.text)
        # A subtitle keeps its language and a thumbnail its -thumb after the new name.
        names.append(stem + ending)
    return names


def rename_plan(items, pattern, step, include_subtitles, options, peers, share=False, steps=(), per_folder=False, labels=(), keep_labels=False, upper=False):
    entries = []
    destinations = set()
    sources = set()
    # The plan is made before anything is renamed, so each folder is listed once for all the files in it.
    listings = {}
    for item, name in zip(items, pattern_names(items, pattern, step, options, share, steps, per_folder, labels, keep_labels, upper)):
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


def rename_together(entries):
    """Rename the files of `entries` (one group of order_plan()) all at once, through temporary names, so a swap or a chain
    works. If one rename fails, the others are put back before the error is raised."""
    moves = []
    for entry in entries:
        if entry.item.path != entry.target:
            moves.append((entry.item.path, entry.target))
        moves.extend(entry.subtitles)
    made = []
    try:
        for entry in entries:
            made += [path for path in make_folders(entry) if path not in made]
        move_all(moves)
    except Exception:
        remove_folders(made)
        raise
    for entry in entries:
        entry.made[:] = [path for path in made if path in entry.folders]
        entry.item.path = entry.target
    return []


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


def make_folders(entry):
    """Make the folders `entry` needs that are not there, and return the ones made, shallowest first. A folder another entry
    made already is left alone."""
    made = []
    try:
        for folder in entry.folders:
            if not (folder.exists() or folder.is_symlink()):
                folder.mkdir()
                made.append(folder)
    except OSError:
        remove_folders(made)
        raise
    return made


def remove_folders(folders):
    """Remove `folders` (shallowest first) that are empty, the deepest first. One that is not empty stays."""
    for folder in sorted(folders, key=lambda path: len(Path(path).parts), reverse=True):
        try:
            Path(folder).rmdir()
        except OSError:
            pass


def rename_entry(entry):
    """Rename one file and its subtitles, making the folders they go in. Either all move or none does."""
    made = make_folders(entry)
    try:
        warnings = move_entry(entry)
    except Exception:
        remove_folders(made)
        raise
    entry.made[:] = made
    return warnings


def move_entry(entry):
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

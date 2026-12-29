from __future__ import annotations

import logging
import difflib
import os
import re
import sys
import struct
import tempfile
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from string import Formatter

from . import lazy

# Imported when first used: see lazy.py.
requests = lazy.module("requests")
from . import custom_fields, metadata_cache
from .credits import MOVIE_INFO_ATOM, is_producer, joined_names, read_movie_info, write_movie_info
from .i18n import plural, tr
from .nfo import write_nfo
from .fileops import add_name, claim, copy_file, move_file, retry_refused, same_drive, step
from .inplace import MP4_SUFFIXES, DoesNotFit, fast_start as is_fast_start, reserve_padding, write_fast_start, write_in_place
from .subtitle_check import check_subtitle_cached, subtitle_kind_cached, text_language_cached


class SourceNames(dict):
    """Each metadata source's name by ID. Plugin sources join while their plugin is installed; a source no longer
    offered is called by its ID."""

    def __missing__(self, key):
        return key


SOURCE_NAMES = SourceNames({"tmdb": "TMDB", "tvmaze": "TVmaze", "tvdb": "TheTVDB"})
LANGUAGES = [("en", "English"), ("fr", "French"), ("de", "German"), ("es", "Spanish"), ("it", "Italian"),
             ("pt", "Portuguese"), ("ja", "Japanese"), ("ko", "Korean"), ("zh", "Chinese")]


COUNTRIES = [("US", "United States"), ("GB", "United Kingdom"), ("CA", "Canada"), ("AU", "Australia"), ("FR", "France"),
             ("DE", "Germany"), ("ES", "Spain"), ("IT", "Italy"), ("JP", "Japan"), ("KR", "South Korea"), ("CN", "China")]


def tmdb_language(code, country="US"):
    return f"{code}-{country}"


def movie_certification(data, country):
    """The preferred non-empty movie certification for `country`, favoring theatrical releases."""
    releases = next((entry.get("release_dates", []) for entry in data.get("results", [])
                     if (entry.get("iso_3166_1") or "").upper() == country.upper()), [])
    priority = {3: 0, 2: 1, 4: 2, 5: 3, 6: 4, 1: 5}
    for release in sorted(enumerate(releases), key=lambda pair: (priority.get(pair[1].get("type"), 6), pair[0])):
        certification = (release[1].get("certification") or "").strip()
        if certification:
            return certification
    return ""


def tv_content_rating(data, country):
    """The TV content rating for `country`, or an empty string when TMDB has none."""
    return next(((entry.get("rating") or "").strip() for entry in data.get("results", [])
                 if (entry.get("iso_3166_1") or "").upper() == country.upper() and (entry.get("rating") or "").strip()), "")


RATING_ATOM = "----:com.apple.iTunes:iTunEXTC"
VIEWER_SCORE_ATOM = "----:com.apple.iTunes:ViewerRating"


def viewer_score(value):
    """A provider's audience average on a ten-point scale, or empty when no score is available."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= 10:
        return str(value)
    return ""
# iTunes stores a rating as "system|rating|code|". The code orders ratings for parental controls; only the US
# codes are filled in, and other countries leave it empty, which players that show the rating do not need.
US_RATING_CODES = {"mpaa": {"G": 100, "PG": 200, "PG-13": 300, "R": 400, "NC-17": 500},
                   "us-tv": {"TV-Y": 100, "TV-Y7": 200, "TV-G": 300, "TV-PG": 400, "TV-14": 500, "TV-MA": 600}}


def rating_from_tag(raw):
    """The rating label in an iTunEXTC value such as "mpaa|PG-13|300|", or the value itself when it has no system."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    parts = text.split("|")
    return (parts[1] if len(parts) > 1 else parts[0]).strip()


def rating_tag(rating, country, kind):
    """The iTunEXTC value for `rating` from `country`'s system for a movie or, with kind "tv", a TV show."""
    country = (country or "US").upper()
    if country == "US":
        system = "us-tv" if kind == "tv" else "mpaa"
    else:
        system = ("uk" if country == "GB" else country.lower()) + ("-tv" if kind == "tv" else "-movie")
    code = US_RATING_CODES.get(system, {}).get(rating, "")
    return f"{system}|{rating}|{code}|".encode()


SUPPORTED = {".mp4", ".m4v", ".mkv"}
MKV_SUFFIXES = {".mkv"}
# Files beside a video that can also be matched and renamed on their own, when no video in the list claims them.
SUBTITLE_SUFFIXES = {".srt"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
# What Kodi adds to an episode's name for its thumbnail: Firefly - S01E02 - Safe-thumb.jpg.
THUMB_MARKER = "-thumb"
FIELDS = {
    "title": ("Title", "\xa9nam"),
    "date": ("Release date", "\xa9day"),
    "description": ("Description", "ldes"),
    "genre": ("Genres", "\xa9gen"),
    "content_rating": ("Content rating", "----:com.apple.iTunes:iTunEXTC"),
    "viewer_score": ("Viewer score (out of 10)", VIEWER_SCORE_ATOM),
    "series": ("Series", "tvsh"),
    "season": ("Season", "tvsn"),
    "episode": ("Episode", "tves"),
    "episode_id": ("Episode ID", "tven"),
    "network": ("Network", "tvnn"),
    "directors": ("Directors", MOVIE_INFO_ATOM),
    "producers": ("Producers", MOVIE_INFO_ATOM),
    "cast": ("Cast", MOVIE_INFO_ATOM),
    "studio": ("Production studios", MOVIE_INFO_ATOM),
    "album": ("Album", "\xa9alb"),
    "artist": ("Artist", "\xa9ART"),
    "comment": ("Comment", "\xa9cmt"),
}
NUMERIC_FIELDS = {"season", "episode"}
EPISODE_PATTERN = re.compile(r"(?i)s(\d{1,3})[\s._-]*e(\d{1,4})(?!\d)")
SEASON_FOLDER_PATTERN = re.compile(r"(?i)(?:season[ ._-]*|s)(\d{1,3})")
EPISODE_ONLY_PATTERN = re.compile(r"(?i)^e(?:pisode)?[ ._-]*(\d{1,4})(?!\d)")
YEAR_PATTERN = re.compile(r"(?:^|(?<=\s))[\[(]?(19\d{2}|20\d{2})[\])]?(?=\s|$)")
# Release tags such as 1080p, 4K, pt1, or Part 2 are kept in filenames but left out of the search.
RELEASE_TAG_PATTERN = re.compile(r"(?i)\b(?:\d{3,4}p|[248]k|pt\s?\d{1,2}|part\s?\d{1,2}|cd\s?\d{1,2}|disc\s?\d{1,2})\b")
# Bracketed labels such as [H265] or [HDR10] are treated the same way. A bracketed year is still the year.
BRACKET_TAG_PATTERN = re.compile(r"\s*\[(?!(?:19|20)\d{2}\])[^\[\]]+\]")
# Where the tags after an episode name start: a resolution, or one of the delimiters chosen in Settings.
DEFAULT_TAG_DELIMITERS = "- . ["
RESOLUTION_TAG = r"(?<![^\W_])(?:\d{3,4}p|[248]k)(?![^\W_])"


def tag_start_pattern(delimiters):
    """Matches the start of the tags after a name. A word counts as a whole word, a hyphen or dash only with a space
    on each side (Spider-Man), and a dot only between two characters (Mr. Robot); anything else counts as written."""
    starts = [RESOLUTION_TAG]
    for delimiter in dict.fromkeys(delimiters.split()):
        text = re.escape(delimiter)
        if delimiter[0].isalnum() or delimiter[-1].isalnum():
            starts.append(rf"(?<![^\W_]){text}(?![^\W_])")
        elif set(delimiter) <= set("-–—"):
            starts.append(rf"(?<=\s){text}(?=\s)")
        elif delimiter == ".":
            starts.append(r"(?<=\S)\.(?=\S)")
        else:
            starts.append(text)
    return re.compile("(?i)" + "|".join(starts))


TAG_START = tag_start_pattern(DEFAULT_TAG_DELIMITERS)


def set_tag_delimiters(delimiters):
    """Use these delimiters, separated by spaces, from now on. Names already read are read again."""
    global TAG_START
    TAG_START = tag_start_pattern(delimiters)
    guess_cached.cache_clear()
    subtitle_keys.cache_clear()
    _identity_cache.clear()


def before_tags(name, stem):
    """An episode name without the tags that follow it: Red Coast for Red Coast.1080p, Red Coast [H265], or
    Red.Coast.720p.WEB-DL. In a filename without spaces, dots and underscores stand for them."""
    if not re.search(r"\s", stem):
        name = re.sub(r"[._]+", " ", name)
    tags = TAG_START.search(name, re.match(r"[\s._-]*", name).end())
    return name[:tags.start()] if tags else name


@dataclass
class Item:
    path: Path
    kind: str = "movie"
    query: str = ""
    season: int = 0
    episode: int = 0
    filename: str = ""
    release_tags: tuple = ()
    labels: tuple = ()
    # Details read from the video for filenames (see properties.media_details); None until they are read.
    media: dict | None = None
    # Subtitle language and CC/SDH chosen by hand, by subtitle path: {"language": "fr", "captions": True}.
    subtitle_overrides: dict = field(default_factory=dict)
    # Subtitles and images that were listed on their own, matched to this video's name, and now go with it (paths).
    companions: list = field(default_factory=list)
    values: dict = field(default_factory=dict)
    existing: dict = field(default_factory=dict)
    movie_info_tag: tuple[tuple[str, int], ...] | None = None
    locks: set = field(default_factory=set)
    tmdb_artwork: bytes | None = None
    tmdb_artwork_type: str = ""
    custom_artwork: bytes | None = None
    custom_artwork_type: str = ""
    custom_artwork_source: str = ""
    artwork_choice: str = "auto"
    existing_artwork: bool = False
    existing_artwork_data: bytes | None = None
    lock_artwork: bool = False
    tmdb_id: int | None = None
    selected: bool = True
    matched: bool = False
    match_signature: tuple | None = None
    match_confidence: str = ""
    match_score: int = 0
    # The reasons behind match_score, as given by score_candidates(); see match_flags().
    match_reasons: tuple = ()
    match_source: str = ""
    # The order a TV episode's season and episode numbers count in, from its source, such as a DVD order; "" for the
    # source's usual order. See the sources' episode_orders().
    episode_order: str = ""
    episode_order_name: str = ""
    # The collection chosen for the file, such as Kids; "" when none was chosen (see item_collection).
    collection: str = ""
    undo_log: dict = field(default_factory=dict)
    proposed: dict = field(default_factory=dict)
    status: str = "Needs a match"

    # What will be embedded: "auto" uses the matched TMDB image, "custom" a chosen image,
    # "keep" the embedded image, and "remove" deletes it.
    @property
    def artwork(self):
        return {"auto": self.tmdb_artwork, "custom": self.custom_artwork}.get(self.artwork_choice)

    @property
    def artwork_type(self):
        return {"auto": self.tmdb_artwork_type, "custom": self.custom_artwork_type}.get(self.artwork_choice, "")

    @property
    def artwork_source(self):
        if self.artwork_choice == "custom":
            return self.custom_artwork_source
        return SOURCE_NAMES.get(self.match_source, "") if self.artwork_choice == "auto" and self.tmdb_artwork else ""


@dataclass(frozen=True)
class SubtitleOptions:
    default_language: str = ""
    rename_standard: bool = True
    rename_captions: bool = True
    # Whether a thumbnail's new name ends with -thumb: "keep" it as its name has it now, "add" it, or "remove" it.
    thumbnails: str = "keep"


@dataclass(frozen=True)
class SubtitleEntry:
    path: Path
    destination: Path | None
    message: str = ""
    blocking: bool = False
    ambiguous: bool = False
    reason: str = ""
    episode_only: bool = False
    issues: tuple = ()
    # The language and CC/SDH used for the new name, and what the subtitle's name says without an override.
    language: str = ""
    captions: bool = False
    detected_language: str = ""
    detected_captions: bool = False
    forced: bool = False
    detected_forced: bool = False
    # What was guessed from the subtitle's text rather than read from its name: "language", "captions", "forced".
    guessed: tuple = ()
    # The words where the language would be in the subtitle's name, such as ("eng",) or ("1",).
    qualifiers: tuple = ()


# Words in a subtitle's name that say how it is meant to be shown rather than its language.
SUBTITLE_FLAGS = {"cc", "sdh", "closedcaptions", "closedcaption", "forced"}
# The flags that mark closed captions or SDH; new names use .cc for all of them.
CAPTION_FLAGS = SUBTITLE_FLAGS - {"forced"}
# Words some tools add after a subtitle's language that say nothing about it, as in Show.en-us.Dialog.Subtitle.srt.
# They are only left out beside a language; on their own they may be part of the title.
SUBTITLE_NOISE = {"dialog", "dialogue", "subtitle", "subtitles", "sub", "subs", "full", "default", "normal", "text"}
# A language with its region, such as en-us, fr-CA, pt_BR, or es-419. The region is left out of new names.
REGION_TAG = re.compile(r"(?i)(?<![a-z0-9])[a-z]{2,3}[-_](?:[a-z]{2}|\d{3})(?![a-z0-9])")
# Language codes read from the end of a name even when they are joined by underscores, hyphens, or spaces rather than
# dots, as disc rippers name subtitles: DISC_3.Title201_eng_4608.srt. Only three-letter codes and names are known
# here, so a title that ends in a short word such as Two keeps it, and codes that are also words or names, such as
# fin, est, or dan, are known only by their names.
KNOWN_LANGUAGE_WORDS = {
    "eng", "english", "fra", "fre", "french", "spa", "spanish", "deu", "ger", "german", "ita", "italian", "por",
    "portuguese", "nld", "dut", "dutch", "jpn", "japanese", "kor", "korean", "zho", "chi", "chinese", "rus", "russian",
    "swe", "swedish", "danish", "norwegian", "finnish", "pol", "polish", "ces", "cze", "czech", "hun", "hungarian",
    "ell", "gre", "greek", "tur", "turkish", "heb", "hebrew", "ara", "arabic", "hin", "hindi", "tha", "thai", "ukr",
    "bul", "hrv", "srp", "slk", "slv", "lav", "glg", "isl", "fas"}
_QUALIFIER_WORD = "|".join(sorted(KNOWN_LANGUAGE_WORDS | SUBTITLE_FLAGS | SUBTITLE_NOISE, key=len, reverse=True))
# The language and flags at the end of a name, and the track number some rippers add after them.
JOINED_QUALIFIERS = re.compile(rf"(?i)[._\s-]+((?:(?:{_QUALIFIER_WORD})[._\s-]+)*(?:{_QUALIFIER_WORD}))(?:[._\s-]+\d{{1,6}})?$")


def subtitle_language(value):
    """The language code a word in a subtitle's name gives, or "": en, EN, eng, and English are all "en", and a
    language with its region, such as en-us or fr-CA, is its language alone."""
    value = value.strip().lower()
    region = re.fullmatch(r"([a-z]{2,3})[-_]([a-z]{2}|\d{3})", value)
    if region and region.group(2) not in SUBTITLE_FLAGS:
        value = region.group(1)
    aliases = {"english": "en", "eng": "en", "french": "fr", "fra": "fr", "fre": "fr", "spanish": "es", "german": "de",
               "italian": "it", "portuguese": "pt", "dutch": "nl", "japanese": "ja", "korean": "ko", "chinese": "zh",
               "russian": "ru", "swedish": "sv", "danish": "da", "norwegian": "no", "finnish": "fi", "polish": "pl",
               "czech": "cs", "hungarian": "hu", "greek": "el", "turkish": "tr", "hebrew": "he", "arabic": "ar",
               "hindi": "hi", "thai": "th"}
    value = aliases.get(value, value)
    if value in SUBTITLE_FLAGS or value in SUBTITLE_NOISE or not re.fullmatch(r"[a-z]{2,3}", value):
        return ""
    return value


def normalized_name(value):
    return " ".join(re.findall(r"[^\W_]+", (value or "").casefold(), flags=re.UNICODE))


def match_confidence(query, result_title):
    """How well a TMDB title matches the search: "exact", "close", or "weak"."""
    wanted, found = normalized_name(query), normalized_name(result_title)
    if not wanted or not found:
        return "weak"
    if wanted == found:
        return "exact"
    return "close" if difflib.SequenceMatcher(None, wanted, found).ratio() >= 0.85 else "weak"


def episode_title_parts(stem):
    parts = re.split(r"\s+-\s+", stem, maxsplit=1)
    if len(parts) == 2:
        parts[1] = before_tags(parts[1], stem)
    if len(parts) != 2 or not all(part.strip() for part in parts):
        return None
    return tuple(part.strip() for part in parts)


SPECIALS_FOLDER = "Specials"


def season_digits(template):
    """How many digits a template gives {season}: 2 for {season:02d}, as in Season 01, or 1 for {season}."""
    found = re.search(r"\{season(?::0?(\d+)d)?\}", template or "")
    return int(found.group(1)) if found and found.group(1) else (1 if found else 2)


def folder_season(name):
    """The season a folder holds: 1 for Season 01, Season 1, or S01, and 0 for Season 00 or Specials. None for any
    other folder."""
    name = name.strip()
    if name.casefold() == SPECIALS_FOLDER.casefold():
        return 0
    found = SEASON_FOLDER_PATTERN.fullmatch(name)
    return int(found.group(1)) if found else None


def series_folder(path):
    folder = path.parent
    season = folder_season(folder.name)
    if season is not None:
        folder = folder.parent
    name = folder.name
    if not name or name.casefold() in {"movies", "movie", "tv", "shows", "series", "videos", "downloads", "media"}:
        name = ""
    return name, season


def episode_after_series(stem, series):
    words = list(re.finditer(r"[^\W_]+", stem, flags=re.UNICODE))
    series_words = normalized_name(series).split()
    if series_words and [word.group().casefold() for word in words[:len(series_words)]] == series_words:
        return stem[words[len(series_words) - 1].end():].strip(" ._-")
    return stem


def episode_title_query(item):
    """Series and episode title from a filename, ignoring any SxxEyy code and the tags after the episode name:
    ('Show', 'Red Coast')."""
    stem = sidecar_stem(item.path)
    match = EPISODE_PATTERN.search(stem)
    series = item.query or series_folder(item.path)[0]
    episode = before_tags(stem[match.end():] if match else episode_after_series(stem, series), stem)
    episode = RELEASE_TAG_PATTERN.sub(" ", re.sub(r"[._]+", " ", BRACKET_TAG_PATTERN.sub(" ", episode)))
    return series, re.sub(r"\s+", " ", episode).strip(" -")


def guess(path: Path) -> Item:
    item = _guess(path)
    if sidecar_kind(path):
        # A subtitle or image has no video details to read for its name.
        item.media = {}
    return item


def _guess(path):
    stem = sidecar_stem(path)
    match = EPISODE_PATTERN.search(stem)
    folder, folder_season = series_folder(path)
    episode_only = EPISODE_ONLY_PATTERN.match(stem) if not match and folder_season is not None else None
    prefix = stem[:match.start()] if match else stem
    prefix = BRACKET_TAG_PATTERN.sub(lambda tag: " " if tag.start() else tag.group(), prefix)
    prefix = re.sub(r"[._]+", " ", prefix)
    # A movie's title ends at its year, so the tags after it stay out of the search: Dune 2021 1080p BluRay is Dune.
    years = [] if match else list(YEAR_PATTERN.finditer(prefix))
    if years and prefix[:years[-1].start()].strip(" -"):
        # Only the last year is the release year; one before it is part of the title, as in Blade Runner 2049 (2017).
        prefix = prefix[:years[-1].start()]
    else:
        prefix = YEAR_PATTERN.sub(" ", prefix)
    prefix = RELEASE_TAG_PATTERN.sub(" ", prefix)
    query = re.sub(r"\s+", " ", prefix).strip(" -")
    tags = release_tags(stem)
    if match or episode_only:
        if not match or not query:
            query = folder
        return Item(path=path, kind="tv", query=query,
                    season=int(match.group(1)) if match else folder_season,
                    episode=int(match.group(2)) if match else int(episode_only.group(1)), filename=path.name,
                    release_tags=tags)
    return Item(path=path, query=query, filename=path.name, release_tags=tags)


def known_year(item):
    """The year a file's name gives, or for an episode the name of its show's folder, as 1980 for
    Magnum P.I. (1980)/Season 07/Magnum, P.I. - S07E01.mp4; "" when neither has one. An episode's own title is left
    out, as a year there says nothing about the show."""
    stem = sidecar_stem(item.path)
    if item.kind == "tv":
        match = EPISODE_PATTERN.search(stem)
        names = [stem[:match.start()] if match else "", series_folder(item.path)[0]]
    else:
        names = [stem]
    for name in names:
        years = YEAR_PATTERN.findall(re.sub(r"[._]+", " ", name))
        if years:
            return years[-1]
    return ""


def release_tags(stem):
    """Release tags in a filename, in order, without repeats (for example 1080p, 4K, pt1, [H265]).

    A bracketed label keeps the space before it, and one that starts the name is part of the title: [REC] (2007)."""
    found = [(tag.start(), (" " if tag.group()[0].isspace() else "") + tag.group().strip())
             for tag in BRACKET_TAG_PATTERN.finditer(stem) if tag.start()]
    plain = BRACKET_TAG_PATTERN.sub(lambda tag: " " * len(tag.group()) if tag.start() else tag.group(), stem)
    found += [(tag.start(), " ".join(tag.group().split())) for tag in RELEASE_TAG_PATTERN.finditer(re.sub(r"[._]", " ", plain))]
    tags = []
    for _, tag in sorted(found):
        if tag.casefold().strip() not in {existing.casefold().strip() for existing in tags}:
            tags.append(tag)
    return tuple(tags)


@lru_cache(maxsize=8192)
def guess_cached(path):
    # Read-only: subtitle matching compares names and never edits these items.
    return guess(path)


def is_work_file(path):
    """One of MediaFlo's own files in progress beside a video, such as the copy Remove audio tracks writes or a tagged
    copy about to replace the original. Their names start with a dot and hold ".mediaflo-"; they are never listed as
    videos or subtitles."""
    name = Path(path).name
    return name.startswith(".") and ".mediaflo-" in name


def sidecar_kind(path):
    """"subtitle" or "image" for a file that is renamed on its own rather than with a video, "" for a video."""
    suffix = Path(path).suffix.lower()
    return "subtitle" if suffix in SUBTITLE_SUFFIXES else "image" if suffix in IMAGE_SUFFIXES else ""


def sidecar_stem(path):
    """The part of a file's name that says what it is: without a subtitle's language and flags (Dune.2021.en.cc.srt
    is Dune.2021) or a thumbnail's -thumb."""
    path = Path(path)
    kind = sidecar_kind(path)
    if kind == "subtitle":
        return split_subtitle_name(path.name)[0]
    if kind == "image" and path.stem.casefold().endswith(THUMB_MARKER):
        return path.stem[:-len(THUMB_MARKER)]
    return path.stem


def is_file_safely(path):
    """Path.is_file(), but False for a file Windows will not even look at. On a network share, a file another program
    is writing can refuse that check (WinError 33), and one such file must not stop the rest of its folder being read."""
    try:
        return path.is_file()
    except OSError:
        return False


def listed_files(paths, wanted):
    """The files in the given paths that `wanted(path, in_folder)` accepts, once each. Folders are searched
    recursively; symbolic links to folders are not followed. MediaFlo's own files in progress are left out."""
    found = []
    seen = set()
    for path in map(Path, paths):
        in_folder = path.is_dir()
        candidates = sorted(Path(root, name) for root, _, names in os.walk(path) for name in names) if in_folder else [path]
        for candidate in candidates:
            if wanted(candidate, in_folder) and not is_work_file(candidate) and is_file_safely(candidate):
                key = os.path.normcase(os.path.abspath(candidate))
                if key not in seen:
                    seen.add(key)
                    found.append(candidate)
    return found


def collect(paths):
    """Video files in the given paths."""
    return listed_files(paths, lambda path, _in_folder: path.suffix.lower() in SUPPORTED)


def collect_sidecars(paths):
    """Subtitles and images in the given paths. A folder's images count only when they are named like an episode,
    so posters, fan art, and season images stay out."""
    def wanted(path, in_folder):
        kind = sidecar_kind(path)
        return kind == "subtitle" or kind == "image" and (not in_folder or guess_cached(path).kind == "tv")
    return listed_files(paths, wanted)


def unlinked_sidecars(paths, videos, chosen=()):
    """The subtitles and images in `paths` that no video in `videos` claims, so they are listed and renamed on their
    own. A video claims a subtitle it links now or may link once it is matched. Images never follow a video, but
    one found in a folder with a video's name, such as the artwork MediaFlo saves beside it, is left out; an image
    among the files `chosen` one by one is always listed."""
    chosen = {path_key(path) for path in map(Path, chosen)}
    folders, indexes = {}, {}
    for video in videos:
        folders.setdefault(path_key(video.path.parent), []).append(video)
    unlinked = []
    for path in paths:
        folder = path_key(path.parent)
        beside = folders.get(folder, [])
        if sidecar_kind(path) == "image":
            claimed = path_key(path) not in chosen and any(video.path.stem.casefold() == sidecar_stem(path).casefold() for video in beside)
        else:
            # Only the videos that could share the subtitle's name or episode are asked, as in subtitle_entries.
            if folder not in indexes:
                index = FolderIndex(path.parent, [], {path_key(video.path): video for video in beside}, set())
                index.unnamed = any(not video.matched and not episode_identity(video)[0] for video in beside)
                indexes[folder] = index
            index = indexes[folder]
            stem_key, series_key, number_key = subtitle_keys(path.name)
            claimed = any(may_claim_subtitle(path, video) for video in index.rivals(path, stem_key, series_key, number_key))
            if not claimed and index.unnamed:
                # An unmatched video with no series in its name may claim it once matched by its title; see may_claim_subtitle.
                series, title, number = episode_identity(guess_cached(Path(split_subtitle_name(path.name)[0] + ".mp4")))
                claimed = bool(series and (title or number))
        if not claimed:
            unlinked.append(path)
    return unlinked


def may_claim_subtitle(path, video):
    if subtitle_match_score(path, video) or subtitle_may_match_episode(path, video):
        return True
    # An unmatched video whose name gives no series, such as Red Coast.mp4, can still be matched to an episode by its
    # title, and then link a subtitle named like one: 3 Body Problem_S01E01.en.srt.
    if video.matched or episode_identity(video)[0]:
        return False
    series, title, number = episode_identity(guess_cached(Path(subtitle_parts(path, video)[0] + ".mp4")))
    return bool(series and (title or number))


def read_existing(item):
    if sidecar_kind(item.path):
        return
    if item.path.suffix.lower() in MKV_SUFFIXES:
        from .mkv import read_mkv

        values, _, has_cover, cover = read_mkv(item.path)
        item.existing.update(values)
        item.existing_artwork = has_cover
        item.existing_artwork_data = cover
        return
    from mutagen.mp4 import MP4

    tags = MP4(item.path).tags or {}
    for name, (_, atom) in FIELDS.items():
        if atom == MOVIE_INFO_ATOM:
            continue
        value = tags.get(atom)
        if value:
            if atom == RATING_ATOM:
                item.existing[name] = rating_from_tag(value[0])
            elif atom == VIEWER_SCORE_ATOM:
                item.existing[name] = bytes(value[0]).decode("utf-8", "replace")
            else:
                item.existing[name] = str(value[0])
    if tags.get(RATING_ATOM):
        # Kept whole so Undo puts back the rating system and code too.
        item.existing["content_rating_tag"] = bytes(tags[RATING_ATOM][0]).decode("utf-8", "replace")
    for key, field in custom_fields.registered().items():
        if tags.get(field.mp4_atom):
            item.existing[key] = bytes(tags[field.mp4_atom][0]).decode("utf-8", "replace")
    item.existing.update(read_movie_info(tags, item.path))
    item.movie_info_tag = tuple((bytes(value).hex(), int(value.dataformat)) for value in tags.get(MOVIE_INFO_ATOM, []))
    covers = tags.get("covr") or []
    item.existing_artwork = bool(covers)
    item.existing_artwork_data = bytes(covers[0]) if covers else None


def safe_component(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    if not value:
        raise ValueError(tr("The proposed filename is empty."))
    if re.match(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", value):
        value = "_" + value
    return value


DEFAULT_TEMPLATES = {"movie": "{title} ({year})", "tv": "{series} - S{season:02d}E{episode:02d} - {title}"}
# Fields filled in from the video itself, with a sample of each. Labels can use them too.
MEDIA_SAMPLES = {"resolution": "2160p", "quality": "4K", "codec": "H265", "hdr": "HDR10", "audio": "EAC3", "channels": "5.1",
                 "language": "ENG", "languages": "JPN+ENG"}
MEDIA_FIELDS = tuple(MEDIA_SAMPLES)
# The matched ID, as Plex ({tmdb-438631}) and Jellyfin ([tmdbid-438631]) read it from a filename, or on its own.
ID_SAMPLES = {"plex_id": " {tmdb-438631}", "jellyfin_id": " [tmdbid-438631]", "match_id": "tmdb-438631", "tmdb_id": "438631",
              "tvdb_id": "81189", "tvmaze_id": "82"}
ID_FIELDS = tuple(ID_SAMPLES)
LABEL_FIELDS = (*MEDIA_FIELDS, *ID_FIELDS)
TEMPLATE_FIELDS = ("title", "year", "series", "season", "episode", "tags", "labels", *LABEL_FIELDS)
DEFAULT_LABELS = ("{quality}", "{codec}", "pt1", "pt2")
EMPTY_BRACKETS = re.compile(r"\[\s*\]|\(\s*\)")
# Two ways of writing one resolution, so a 4K label replaces a 2160p release tag.
SAME_RESOLUTION = {"4k": "2160p", "2160p": "4k", "8k": "4320p", "4320p": "8k"}


def parse_labels(text):
    """Labels from text with one on each line, as written apart from trailing spaces, without blanks or repeats."""
    labels = []
    for line in text.splitlines():
        line = line.rstrip()
        if line.strip() and line not in labels:
            labels.append(line)
    return labels


def id_values(source, identifier):
    """The ID fields for a match: the number under its own source, and the Plex and Jellyfin tags for TMDB and
    TheTVDB, which are the sources they read from filenames. All are empty without a match."""
    values = dict.fromkeys(ID_FIELDS, "")
    if identifier in (None, "") or source not in SOURCE_NAMES:
        return values
    if f"{source}_id" in values:
        values[f"{source}_id"] = str(identifier)
    values["match_id"] = f"{source}-{identifier}"
    if source in ("tmdb", "tvdb"):
        values["plex_id"] = f" {{{source}-{identifier}}}"
        values["jellyfin_id"] = f" [{source}id-{identifier}]"
    return values


def label_error(label):
    """Why a label cannot be used in a filename, or "" when it can."""
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', label):
        return tr('Labels cannot contain any of these characters: < > : " / \\ | ? *')
    try:
        label.format(**dict.fromkeys(LABEL_FIELDS, ""))
    except (KeyError, IndexError):
        return tr("Labels can use only these fields: {v0}").format(v0=", ".join("{" + field + "}" for field in LABEL_FIELDS))
    except ValueError:
        return tr("The label has an unmatched brace or an invalid format.")
    return ""


def media_values(media, upper=False):
    """A video's details for every field, empty where one is unknown. With `upper`, codec, HDR, and language names are
    in capitals (TRUEHD); a resolution is 1080p either way."""
    values = {name: (media or {}).get(name, "") for name in MEDIA_FIELDS}
    return {name: value.upper() if upper and name not in ("resolution", "quality") else value for name, value in values.items()}


def uses_media(text):
    """Whether a name template or label asks for details read from the video."""
    try:
        return bool(template_fields(text) & set(MEDIA_FIELDS))
    except ValueError:
        return False


def filled_labels(labels, media):
    """Labels with their fields filled in. Brackets a missing detail leaves empty are dropped, and so is a label left
    with nothing: [{codec}][{hdr}] is [H264] for a video without HDR."""
    filled = []
    for label in labels:
        try:
            text = EMPTY_BRACKETS.sub("", label.format(**media)) if "{" in label else label
        except (KeyError, IndexError, ValueError):
            text = label
        if text.strip():
            filled.append(text)
    return filled


def joined_labels(labels, attach=True):
    """Release tags and labels as one piece of a filename. One that starts with a letter or digit is joined with a dot
    (.1080p); any other is added as written ([H265]). Without `attach`, the first one gets no dot, so a template can
    choose what comes before it."""
    return "".join("." + label if label[:1].isalnum() and (attach or index) else label for index, label in enumerate(labels))


def template_fields(template):
    return {re.split(r"[.\[]", name)[0] for _, name, _, _ in Formatter().parse(template) if name}


def template_error(template, kind):
    """Why a name template cannot be used, or "" when it can."""
    sample = {"title": "Title", "year": "2000", "series": "Series", "season": 1, "episode": 2, "tags": "pt1", "labels": "Label",
              **MEDIA_SAMPLES, **ID_SAMPLES}
    try:
        name = template.format(**sample)
    except (KeyError, IndexError):
        return tr("Use only these fields: {v0}").format(v0=", ".join("{" + field + "}" for field in TEMPLATE_FIELDS))
    except (ValueError, TypeError):
        return tr("The template has an unmatched brace or an invalid format.")
    if not name.strip() or name != safe_component(name):
        return tr("The template produces an invalid filename.")
    return ""


def proposed_filename(item, keep_tags=True, templates=None, upper=False, subtitle_options=None):
    templates = templates or DEFAULT_TEMPLATES
    title = item.values.get("title", "").strip()
    if item.kind == "tv":
        series = item.values.get("series", "").strip()
        if not title or not series:
            raise ValueError(tr("A series and episode title are required."))
        fields = {"title": title, "year": item.values.get("series_year", ""), "series": series,
                  "season": item.season, "episode": item.episode}
        template = templates["tv"]
    else:
        date = item.values.get("date", "")
        year = re.match(r"^\d{4}", date)
        if not title or not year:
            raise ValueError(tr("A movie title and release year are required."))
        fields = {"title": title, "year": year.group(), "series": "", "season": 0, "episode": 0}
        template = templates["movie"]
    media = {**media_values(item.media, upper), **id_values(item.match_source or "tmdb", item.tmdb_id if item.matched else None)}
    labels = filled_labels(item.labels, media)
    # A label replaces a release tag that says the same thing, so 1080p is not added twice.
    chosen = set(normalized_name(" ".join(labels)).split())
    chosen |= {SAME_RESOLUTION[word] for word in chosen if word in SAME_RESOLUTION}
    tags = [tag if tag.lstrip().startswith("[") else tag.replace(" ", "") for tag in item.release_tags] if keep_tags else []
    tags = [tag for tag in tags if not set(normalized_name(tag).split()) <= chosen]
    try:
        placed = template_fields(template)
        name = template.format(**fields, **media, tags=joined_labels(tags, attach=False), labels=joined_labels(labels, attach=False))
    except (KeyError, IndexError, ValueError) as error:
        raise ValueError(tr("The filename template could not be used: {v0}").format(v0=error)) from error
    if placed & set(LABEL_FIELDS):
        name = re.sub(r" {2,}", " ", EMPTY_BRACKETS.sub("", name)).rstrip()
    # Tags and labels the template does not place follow the name, except a tag the template already spells out.
    tags = [] if "tags" in placed else [tag for tag in tags if tag.strip().casefold() not in name.casefold()]
    name += joined_labels([*tags, *([] if "labels" in placed else labels)])
    return safe_component(name) + name_ending(item, subtitle_options)


def name_ending(item, subtitle_options=None):
    """What follows the name chosen for a file: a video's extension, an image's extension after -thumb when the
    thumbnail setting asks for it, or a subtitle's language, CC/SDH, and forced flags as its card shows them, as in
    .en.cc.srt. A subtitle whose language is not known keeps the flags its name has."""
    kind = sidecar_kind(item.path)
    if kind == "image":
        return image_ending(item.path, subtitle_options)
    if kind != "subtitle":
        return item.path.suffix
    entry = own_subtitle_entry(item, item.path.name, subtitle_options)
    if entry.language:
        return subtitle_suffix(entry.language, entry.captions, entry.forced)
    qualifiers = split_subtitle_name(item.path.name)[1]
    return (f".{qualifiers}" if qualifiers else "") + item.path.suffix


def image_ending(path, subtitle_options=None):
    """An image's new name ending: -thumb when the thumbnail setting asks for it, then its extension."""
    marked = path.stem.casefold().endswith(THUMB_MARKER)
    marked = {"add": True, "remove": False}.get((subtitle_options or SubtitleOptions()).thumbnails, marked)
    return (THUMB_MARKER if marked else "") + path.suffix


def companion_name(item, subtitle_options=None):
    """The name a matched subtitle or image listed on its own will have, without its ending: Dune (2021) for
    Dune (2021).en.cc.srt or Dune (2021)-thumb.jpg."""
    ending = name_ending(item, subtitle_options)
    if item.filename.casefold().endswith(ending.casefold()):
        return item.filename[:-len(ending)]
    return sidecar_stem(Path(item.filename))


def companion_folds(items, subtitle_options=None):
    """(file, video) for each subtitle or image listed on its own that has the same name as one video in its folder,
    or in the folder just above, as for a Subs folder beside the video: the same name as it is now, without its
    language and flags (Dune (2021).en.cc.srt goes with Dune (2021).mkv), or, once both are matched, the same name
    they will get. Files whose name more than one video shares stay listed on their own."""
    proposed, current = {}, {}
    for video in items:
        if sidecar_kind(video.path):
            continue
        current.setdefault((path_key(video.path.parent), video.path.stem.casefold()), []).append(video)
        if video.matched and video.filename:
            proposed.setdefault((path_key(video.path.parent), Path(video.filename).stem.casefold()), []).append(video)
    folds = []
    for item in items:
        if not sidecar_kind(item.path):
            continue
        names = [(current, sidecar_stem(item.path).casefold())]
        if item.matched and item.filename:
            try:
                names.insert(0, (proposed, companion_name(item, subtitle_options).casefold()))
            except (OSError, ValueError):
                pass
        chosen = None
        for videos, name in names:
            for folder in (item.path.parent, item.path.parent.parent):
                found = videos.get((path_key(folder), name))
                if found:
                    chosen = found[0] if len(found) == 1 else False
                    break
            if chosen is not None:
                break
        if chosen:
            folds.append((item, chosen))
    return folds

def companion_images(item, filename, subtitle_options=None):
    """(old, new) for the images that go with a video, named after the name it will have."""
    stem = Path(filename).stem
    return [(path, path.with_name(stem + image_ending(path, subtitle_options))) for path in map(Path, item.companions)
            if sidecar_kind(path) == "image" and is_file_safely(path)]


PREFERRED_LANGUAGE = "en"
# The Artwork language that asks for images without words, such as posters with no title on them.
TEXTLESS = "textless"


def language_rank(code, preferred=PREFERRED_LANGUAGE):
    """The preferred language first, then images without a language (often textless), then other languages. With
    TEXTLESS, images without a language come first and the rest are alike; with any language (""), images in any
    language come before ones without, as a poster usually has its title on it."""
    if preferred == TEXTLESS:
        return 2 if not code else 0
    if not preferred:
        return 1 if code else 0
    if code == preferred:
        return 2
    return 1 if not code else 0


def rank_artwork_options(options, preferred_path=None, preferred_language=PREFERRED_LANGUAGE):
    def rank(option):
        width, height = option.get("width"), option.get("height")
        area = width * height if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0 else 0
        return language_rank(option.get("iso_639_1"), preferred_language), area, option.get("file_path") == preferred_path

    return sorted((option for option in options if option.get("file_path")), key=rank, reverse=True)


# The kinds of TMDB episode group, which is how TMDB offers other episode orders.
EPISODE_GROUP_TYPES = {1: "Original air date", 2: "Absolute", 3: "DVD", 4: "Digital", 5: "Story arc", 6: "Production", 7: "TV"}
# The kinds of episode order that can be asked for across many shows at once. Each source says which of its orders
# are of which kind; a show's own order of the kind is then used.
ORDER_KINDS = {"aired": "Usual order (as aired)", "dvd": "DVD order", "absolute": "Absolute order"}


def order_kind_words(kind):
    """A kind of episode order as it reads mid-sentence: absolute order, DVD order."""
    name = tr(ORDER_KINDS[kind])
    return name if name[1:2].isupper() else name[:1].lower() + name[1:]


def order_of_kind(orders, kind):
    """The first of a show's orders, from a source's episode_orders(), that is of `kind`, as (order, name); ("", "")
    for the usual order; or None when the show has no order of that kind."""
    if kind == "aired":
        return "", ""
    return next(((order, name) for order, name, found in orders if found == kind), None)


def order_name(name, kind):
    """How an episode order is listed: its name, and what kind of order it is when the name does not say."""
    name, kind = (name or "").strip(), (kind or "").strip()
    if not name:
        return kind
    return name if not kind or kind.casefold() in name.casefold() else f"{name} ({kind})"


def not_in_order(season, episode):
    return ValueError(tr("Episode S{v0:02d}E{v1:02d} is not in this episode order.").format(v0=season, v1=episode))


def missing_in_order(season, episode):
    return ValueError(tr("This episode order has no episode S{v0:02d}E{v1:02d}.").format(v0=season, v1=episode))


def tmdb_credits(data, companies, series=None):
    credits = data.get("credits") or {}
    series_credits = (series or {}).get("credits") or {}
    crew = credits.get("crew") or data.get("crew") or []
    cast = (credits.get("cast") or series_credits.get("cast") or []) + (
        credits.get("guest_stars") or data.get("guest_stars") or [])
    return {
        "directors": joined_names(person.get("name") for person in crew if person.get("job") == "Director"),
        "producers": joined_names(person.get("name") for person in crew + (series_credits.get("crew") or [])
                                  if is_producer(person.get("job"))),
        "cast": joined_names(person.get("name") for person in cast),
        "studio": joined_names(company.get("name") for company in companies or []),
    }


class TMDB:
    source = "tmdb"

    def __init__(self, key, language="en", artwork_language=PREFERRED_LANGUAGE, country="US"):
        self.key = key.strip()
        if not self.key:
            raise ValueError(tr("Enter your TMDB API key in Settings first."))
        self.language = tmdb_language(language, country)
        self.region = country
        self.artwork_language = artwork_language
        self.session = requests.Session()
        self.episode_search_cache = {}
        self.episode_series_cache = {}
        self.episode_season_cache = {}
        self.episode_group_cache = {}

    def get(self, endpoint, **params):
        return metadata_cache.get_json(self.session, "https://api.themoviedb.org/3/" + endpoint,
                                       {"api_key": self.key, "language": self.language, "region": self.region, **params})

    def search(self, kind, query):
        if not query.strip():
            raise ValueError(tr("Enter a search term."))
        return self.get(f"search/{kind}", query=query.strip()).get("results", [])

    def by_id(self, kind, identifier):
        """The movie or show with this TMDB ID, shaped like a search result, or None when TMDB has no such title."""
        try:
            found = self.get(f"{kind}/{identifier}")
        except requests.HTTPError as error:
            if is_not_found(error):
                return None
            raise
        return found if found.get("id") else None

    def by_external_id(self, kind, source, identifier):
        """The movie or show TMDB lists for an IMDb ID, or None. One request to TMDB's /find. Other IDs are not looked up."""
        if source != "imdb":
            return None
        found = self.get(f"find/{identifier}", external_source="imdb_id")
        results = found.get("movie_results" if kind == "movie" else "tv_results") or []
        return results[0] if results else None

    def runtime(self, kind, identifier):
        """A movie's length in minutes, or 0 when TMDB doesn't say."""
        return int(self.get(f"movie/{identifier}").get("runtime") or 0) if kind == "movie" else 0

    def episode_by_title(self, item, include_folder=False):
        guessed = guess(item.path)
        if item.kind != "movie" or item.query != guessed.query or guessed.kind != "movie":
            return None
        stem = sidecar_stem(item.path)
        parts = episode_title_parts(stem)
        folder, folder_season = series_folder(item.path)
        if include_folder:
            episode_name = episode_after_series(stem, folder) if folder else ""
            if not episode_name or normalized_name(episode_name) == normalized_name(folder):
                return None
            candidates = [(folder, episode_name)]
        elif not parts and not sidecar_kind(item.path) and item.path.is_file():
            hints = {}
            for path in item.path.parent.iterdir():
                if path.suffix.lower() != ".srt" or is_work_file(path) or not is_file_safely(path):
                    continue
                subtitle_stem, _, _ = subtitle_parts(path, item)
                subtitle_parts_by_title = episode_title_parts(subtitle_stem)
                if subtitle_parts_by_title and normalized_name(subtitle_parts_by_title[1]) == normalized_name(stem):
                    hints[normalized_name(subtitle_parts_by_title[0])] = subtitle_parts_by_title
            if len(hints) > 1:
                raise ValueError(tr("Subtitles point to more than one series; set the series and episode yourself."))
            parts = next(iter(hints.values()), None)
        if not include_folder:
            candidates = [parts] if parts else []
            if not candidates and not YEAR_PATTERN.search(re.sub(r"[._]+", " ", stem)):
                words = list(re.finditer(r"[^\W_]+", stem, flags=re.UNICODE))
                for index in range(min(len(words) - 1, 5), 0, -1):
                    series_name = stem[:words[index - 1].end()].strip(" ._-")
                    episode_name = stem[words[index].start():].strip(" ._-")
                    candidates.append((re.sub(r"[._]+", " ", series_name), episode_name))
        matches = []
        for series_name, episode_name in candidates:
            season_hint = folder_season if normalized_name(series_name) == normalized_name(folder) else None
            matches.extend((series_name, *match) for match in self.episodes_named(series_name, episode_name, season_hint))
        if len(matches) > 1:
            raise ValueError(tr("Several episodes have this title; set the season and episode yourself."))
        return matches[0] if matches else None

    def episode_by_name(self, item):
        """Find a TV episode by its title, ignoring any season and episode numbers in the filename."""
        series_name, episode_name = episode_title_query(item)
        if not series_name or not episode_name:
            return None
        matches = self.episodes_named(series_name, episode_name)
        if len(matches) > 1:
            raise ValueError(tr("Several episodes have this title; set the season and episode yourself."))
        return (series_name, *matches[0]) if matches else None

    def episodes_named(self, series_name, episode_name, season_hint=None):
        search_key = normalized_name(series_name)
        if search_key not in self.episode_search_cache:
            self.episode_search_cache[search_key] = self.search("tv", series_name)
        results = self.episode_search_cache[search_key]
        series_results = [result for result in results if normalized_name(result.get("name", "")) == normalized_name(series_name)
                          or normalized_name(result.get("original_name", "")) == normalized_name(series_name)]
        if len(series_results) > 5:
            raise ValueError(tr("Too many series match this title; set the series and episode yourself."))
        matches = []
        for result in series_results:
            identifier = result["id"]
            if identifier not in self.episode_series_cache:
                self.episode_series_cache[identifier] = self.get(f"tv/{identifier}")
            series = self.episode_series_cache[identifier]
            seasons = series.get("seasons", [])
            if len(seasons) > 30:
                raise ValueError(tr("Too many seasons to find the episode by title; set it yourself."))
            for season in seasons:
                number = season.get("season_number")
                if not isinstance(number, int) or not 0 <= number <= 999:
                    continue
                if season_hint is not None and number != season_hint:
                    continue
                season_key = (identifier, number)
                if season_key not in self.episode_season_cache:
                    self.episode_season_cache[season_key] = self.get(f"tv/{identifier}/season/{number}")
                details = self.episode_season_cache[season_key]
                for episode in details.get("episodes", []):
                    episode_number = episode.get("episode_number")
                    if (isinstance(episode_number, int) and 0 < episode_number <= 9999
                            and normalized_name(episode.get("name", "")) == normalized_name(episode_name)):
                        matches.append((result, number, episode_number))
        return matches

    def episode_orders(self, identifier):
        """The other orders the show's episodes come in, as [(order, name, kind)]: its TMDB episode groups, with the
        DVD and Absolute ones marked as those kinds of ORDER_KINDS."""
        groups = self.get(f"tv/{identifier}/episode_groups").get("results", [])
        return [(group["id"], order_name(group.get("name"), EPISODE_GROUP_TYPES.get(group.get("type"), "")),
                 {3: "dvd", 2: "absolute"}.get(group.get("type"), ""))
                for group in groups if group.get("id")]

    def aired_episode(self, identifier, item):
        """(season, episode) as TMDB usually numbers the episode that is `item`'s season and episode in its order.
        In an episode group, each group is a season, numbered by its order, and episodes count from 1 within it."""
        if not item.episode_order:
            return item.season, item.episode
        if item.episode_order not in self.episode_group_cache:
            self.episode_group_cache[item.episode_order] = self.get(f"tv/episode_group/{item.episode_order}")
        for group in self.episode_group_cache[item.episode_order].get("groups", []):
            if group.get("order") != item.season:
                continue
            episodes = sorted(group.get("episodes", []), key=lambda episode: episode.get("order", 0))
            found = [episode for episode in episodes if episode.get("order") == item.episode - 1]
            if not found and 0 < item.episode <= len(episodes):
                found = [episodes[item.episode - 1]]
            if found:
                return found[0]["season_number"], found[0]["episode_number"]
        raise missing_in_order(item.season, item.episode)

    def order_position(self, identifier, order, season, episode):
        """(season, episode) in `order` for the episode TMDB usually numbers `season`, `episode`; the reverse of
        aired_episode(). Raises when the order leaves it out."""
        if not order:
            return season, episode
        if order not in self.episode_group_cache:
            self.episode_group_cache[order] = self.get(f"tv/episode_group/{order}")
        for group in self.episode_group_cache[order].get("groups", []):
            episodes = sorted(group.get("episodes", []), key=lambda found: found.get("order", 0))
            for position, found in enumerate(episodes, 1):
                if (found.get("season_number"), found.get("episode_number")) == (season, episode):
                    return group.get("order", 0), found.get("order", position - 1) + 1
        raise not_in_order(season, episode)

    def details(self, item, result):
        identifier = result["id"]
        if item.kind == "movie":
            data = self.get(f"movie/{identifier}", append_to_response="release_dates,credits")
            values = {"title": data.get("title"), "date": data.get("release_date"),
                      "description": data.get("overview"),
                      "genre": ", ".join(genre["name"] for genre in data.get("genres", []))}
            rating = movie_certification(data.get("release_dates") or {}, self.region)
            values.update(tmdb_credits(data, data.get("production_companies")))
            if rating:
                values.update(content_rating=rating, content_rating_country=self.region)
            image = data.get("poster_path")
        else:
            series = self.get(f"tv/{identifier}", append_to_response="content_ratings,credits")
            rating = tv_content_rating(series.get("content_ratings") or {}, self.region)
            if rating:
                values = {"content_rating": rating, "content_rating_country": self.region}
            else:
                values = {}
            season, episode = self.aired_episode(identifier, item)
            try:
                data = self.get(f"tv/{identifier}/season/{season}/episode/{episode}", append_to_response="credits")
            except Exception as error:
                if not is_not_found(error):
                    raise
                show = show_words(series.get("name") or result.get("name") or "", (series.get("first_air_date") or "")[:4])
                raise EpisodeMissing(tr("TMDB has no episode S{v0:02d}E{v1:02d} for {v2}.").format(v0=season, v1=episode, v2=show)) from None
            values.update({"title": data.get("name"), "date": data.get("air_date"),
                           "description": data.get("overview"), "series": series.get("name"),
                           "series_year": (series.get("first_air_date") or result.get("first_air_date") or "")[:4],
                           "season": str(item.season), "episode": str(item.episode),
                           "episode_id": f"S{item.season:02d}E{item.episode:02d}",
                           "genre": ", ".join(genre["name"] for genre in series.get("genres", [])),
                           "network": ", ".join(network["name"] for network in series.get("networks", []))})
            values.update(tmdb_credits(data, series.get("production_companies"), series))
            image = data.get("still_path")
        if score := viewer_score(data.get("vote_average")):
            values["viewer_score"] = score
        return {key: value for key, value in values.items() if value}, image

    def artwork(self, image):
        if not image:
            return None, ""
        with self.session.get("https://image.tmdb.org/t/p/original" + image, timeout=30, stream=True) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 20 * 1024 * 1024:
                    raise ValueError(tr("Artwork exceeds the 20 MB limit."))
        if data.startswith(b"\xff\xd8\xff"):
            return bytes(data), "jpeg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return bytes(data), "png"
        raise ValueError(tr("The downloaded artwork is not a JPEG or PNG image."))

    def thumbnail(self, path, size="w92"):
        with self.session.get(f"https://image.tmdb.org/t/p/{size}" + path, timeout=20) as response:
            response.raise_for_status()
            return response.content

    def redact(self, text):
        return str(text).replace(self.key, "[redacted]")

    def artwork_options(self, kind, identifier, season=0, episode=0):
        if kind == "movie":
            # Every language, not only the metadata language, so the Artwork language can choose among them.
            return self.get(f"movie/{identifier}/images", language=None).get("posters", [])
        return self.get(f"tv/{identifier}/season/{season}/episode/{episode}/images").get("stills", [])

    def best_artwork(self, item, identifier, preferred_path=None):
        season, episode = self.aired_episode(identifier, item) if item.kind == "tv" else (item.season, item.episode)
        options = rank_artwork_options(self.artwork_options(item.kind, identifier, season, episode), preferred_path,
                                       self.artwork_language)
        return self.artwork(options[0]["file_path"] if options else preferred_path)


@dataclass(frozen=True)
class Candidate:
    """A TMDB result offered for an item; `inferred` holds (series, result, season, episode) for title-only episodes."""
    result: dict
    confidence: str
    inferred: tuple | None = None
    source: str = "tmdb"
    # How sure MediaFlo is of the result, 0 to 100, and the reasons, as given by score_candidates().
    score: int = 0
    reasons: tuple = ()
    # Where the file's own ID for this result was found ("nfo", "tags", or "folder"), or "" for a result found by name.
    id_origin: str = ""

    @property
    def title(self):
        return self.result.get("title") or self.result.get("name") or "Untitled"

    @property
    def year(self):
        return (self.result.get("release_date") or self.result.get("first_air_date") or "")[:4]


CONFIDENCE_ORDER = {"exact": 0, "close": 1, "weak": 2}


class EpisodeMissing(ValueError):
    """The show chosen has no episode with the file's numbers, as when a remake with the same title has fewer seasons."""


def is_not_found(error):
    response = getattr(error, "response", None)
    return getattr(response, "status_code", None) == 404


def show_words(name, year):
    """A show as it is told apart from a remake with the same title: Magnum P.I. (2018)."""
    return f"{name} ({year})" if year else name


def find_candidates(client, item, match_by_title=False):
    if match_by_title and client.source == "tmdb" and item.kind == "tv":
        inferred = client.episode_by_name(item)
        if inferred:
            return [Candidate(inferred[1], "exact", inferred, source=client.source)]
    inferred = client.episode_by_title(item, include_folder=True) or client.episode_by_title(item)
    if inferred:
        return [Candidate(inferred[1], "exact", inferred, source=client.source)]
    candidates = [Candidate(result, match_confidence(item.query, result.get("title") or result.get("name") or ""), source=client.source)
                  for result in client.search(item.kind, item.query)]
    return sorted(candidates, key=lambda candidate: CONFIDENCE_ORDER[candidate.confidence])


# A result the file's own ID points to is as sure as a result can be short of the file being checked: automation's
# "Very sure" level (90 and up) takes it.
ID_SCORE = 95


def id_reason(origin):
    return {"nfo": tr("ID from its .nfo file"), "tags": tr("ID in its tags"), "folder": tr("ID in its file or folder name")}[origin]


def score_candidates(item, candidates, query=None):
    """Give each result a score from 0 to 100 for how sure MediaFlo is that it is the file, with the reasons: how
    close its title is to the name searched for, whether its year agrees with one in the file's name, whether another
    result has the same title, and whether other sources agree. Returns the results in the same order."""
    query = item.query if query is None else query
    wanted, year = normalized_name(query), known_year(item)
    titles = [normalized_name(candidate.title) for candidate in candidates]
    scored = []
    for position, (candidate, title) in enumerate(zip(candidates, titles)):
        reasons = []
        if candidate.id_origin:
            # The file names this title by its ID; find_id_candidates() has already checked it fits the name.
            scored.append(replace(candidate, score=ID_SCORE, reasons=((id_reason(candidate.id_origin), ID_SCORE, ""),)))
            continue
        if candidate.inferred:
            score = 85
            reasons.append(("Episode found from its title", 85, ""))
        else:
            names = [title] + [normalized_name(candidate.result.get(key)) for key in ("original_title", "original_name")]
            ratio = max((difflib.SequenceMatcher(None, wanted, name).ratio() for name in names if name and wanted), default=0)
            score = 70 if ratio == 1 else round(ratio * 60)
            reasons.append(("Title matches" if ratio == 1 else "Title is {v0}% alike", score, round(ratio * 100)))
        if year and candidate.year:
            points = 20 if candidate.year == year else -25
            reasons.append(("Year matches" if points > 0 else "Year differs from {v0}", points, year))
            score += points
        same = [index for index, (other, other_title) in enumerate(zip(candidates, titles)) if index != position
                and other_title == title and other.source == candidate.source]
        if same and not (year and candidate.year == year and all(candidates[index].year != year for index in same)):
            # The source's own first result for the title, usually the best known, is the likelier one.
            if same[0] > position and not candidate.inferred and candidate.confidence != "weak":
                reasons.append(("First of the results with this title", 5, ""))
                score += 5
            else:
                reasons.append(("Another result has the same title", -15, ""))
                score -= 15
        elif not same and not candidate.inferred and candidate.confidence != "weak":
            reasons.append(("No other result has this title", 10, ""))
            score += 10
        if any(other.source != candidate.source and other_title == title and (not candidate.year or other.year == candidate.year)
               for other, other_title in zip(candidates, titles)):
            reasons.append(("Another source agrees", 5, ""))
            score += 5
        scored.append(replace(candidate, score=max(0, min(100, score)), reasons=tuple(reasons)))
    return scored


# Files shorter than this are samples, trailers, or extras, whose length says nothing about which movie they are.
RUNTIME_LEAST = 40


def runtime_reason(file_minutes, minutes):
    """(text, points, value) for how a movie's listed length compares with the file's, or None when it says nothing:
    within 8% or 5 minutes agrees, and more than 35% and 20 minutes apart disagrees. Extended and director's cuts
    run longer than listed, so only a large gap counts against a result."""
    if file_minutes < RUNTIME_LEAST or minutes <= 0:
        return None
    gap = abs(file_minutes - minutes)
    if gap <= max(5, 0.08 * minutes):
        return ("Length matches ({v0} min)", 10, minutes)
    if gap > max(20, 0.35 * minutes):
        return ("Length differs: {v0}", -15, f"{minutes} min, file {round(file_minutes)} min")
    return None


def score_runtimes(candidates, file_minutes, runtime, tries=3):
    """The movie results with their scores changed by how their length compares with the file's, best first. Only
    the first `tries` results within 25 points of the best are looked up, since each takes a request. `runtime` is
    called with a result and gives its length in minutes. Returns the results unchanged when none was looked up."""
    if file_minutes < RUNTIME_LEAST or len(candidates) < 2:
        return candidates
    best = max(candidate.score for candidate in candidates)
    changed, looked = list(candidates), 0
    for index, candidate in enumerate(candidates):
        if looked >= tries:
            break
        if candidate.inferred or candidate.score < best - 25:
            continue
        looked += 1
        try:
            minutes = runtime(candidate)
        except Exception:
            continue
        reason = runtime_reason(file_minutes, minutes)
        if reason:
            changed[index] = replace(candidate, score=max(0, min(100, candidate.score + reason[1])),
                                     reasons=candidate.reasons + (reason,))
    if changed == list(candidates):
        return candidates
    return sorted(changed, key=lambda candidate: -candidate.score)


def score_text(reasons, separator="\n"):
    """The reasons for a score, as 'Title matches +70', one to a line unless another separator is given."""
    return separator.join(f"{tr(text).format(v0=value)} {points:+d}" for text, points, value in reasons)


# A title this alike or less is flagged as only partly alike, in orange below TITLE_ORANGE_BELOW and muted above it.
TITLE_FLAG_BELOW = 90
TITLE_ORANGE_BELOW = 75


def match_flags(reasons):
    """The weak points of a match as [(key, label, level)], most important first, from the reasons of a score (a
    Candidate's `reasons`, an Item's `match_reasons`). Nothing is returned for a strong match. The level is "orange"
    for a reason that argues against the match and "muted" for one that only calls for a look. Year and runtime
    disagreements come first, then a title only partly alike, then another result with the same title."""
    flags = {}
    for text, _points, value in reasons or ():
        if text == "Year differs from {v0}":
            flags["year"] = (1, tr("Year differs"), "orange")
        elif text == "Length differs: {v0}":
            flags["runtime"] = (2, tr("Runtime differs"), "orange")
        elif text == "Title is {v0}% alike" and isinstance(value, (int, float)) and value < TITLE_FLAG_BELOW:
            flags["title"] = (3, tr("Title only partly alike"), "orange" if value < TITLE_ORANGE_BELOW else "muted")
        elif text == "Another result has the same title":
            flags["same_title"] = (4, tr("Same title as another result"), "muted")
    return [(key, label, level) for key, (_rank, label, level) in sorted(flags.items(), key=lambda pair: pair[1][0])]


def match_flag_summary(flags):
    """(label, level) for a queue row's pill: the most important weak point, with a count when more follow; None
    for a strong match."""
    if not flags:
        return None
    label = flags[0][1] if len(flags) == 1 else tr("{v0} +{v1}").format(v0=flags[0][1], v1=len(flags) - 1)
    return label, flags[0][2]


def inferred_item(item, inferred):
    if not inferred:
        return item
    series, _, season, episode = inferred
    return replace(item, kind="tv", query=series, season=season, episode=episode)


SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def image_size(data):
    """(width, height) from a JPEG or PNG header, or None if it cannot be read."""
    try:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return struct.unpack(">II", data[16:24])
        if data.startswith(b"\xff\xd8"):
            index = 2
            while index + 9 <= len(data) and data[index] == 0xFF:
                if data[index + 1] == 0xFF:
                    index += 1
                elif data[index + 1] in SOF_MARKERS:
                    height, width = struct.unpack(">HH", data[index + 5:index + 9])
                    return width, height
                else:
                    index += 2 + struct.unpack(">H", data[index + 2:index + 4])[0]
    except struct.error:
        return None
    return None


def image_area(data):
    size = image_size(data) if data else None
    return size[0] * size[1] if size else 0


def tvmaze_still_url(tvmaze, series, season, episode):
    """URL of the TVmaze episode still for an episode, or None if TVmaze has none or cannot be reached."""
    try:
        shows = [show for show in tvmaze.search("tv", series) if normalized_name(show["name"]) == normalized_name(series)]
        if not shows:
            return None
        stills = [option for option in tvmaze.artwork_options("tv", shows[0]["id"], season, episode) if option.get("label") == "Episode still"]
        return stills[0]["file_path"] if stills else None
    except Exception as error:  # noqa: BLE001  The still is optional; the match's own artwork is used without it.
        logging.getLogger(__name__).debug("No TVmaze still for %s S%02dE%02d: %s", series, season, episode, type(error).__name__)
        return None


def tvmaze_still(tvmaze, series, season, episode):
    """The TVmaze episode still as (bytes, type); (None, "") if there is none or it cannot be downloaded."""
    url = tvmaze_still_url(tvmaze, series, season, episode)
    try:
        return tvmaze.artwork(url) if url else (None, "")
    except Exception as error:  # noqa: BLE001  The still is optional.
        logging.getLogger(__name__).debug("TVmaze still could not be downloaded: %s", type(error).__name__)
        return None, ""


def tvmaze_still_option(tvmaze, series, season, episode):
    """The TVmaze episode still as an artwork option, sized from its header, or None."""
    url = tvmaze_still_url(tvmaze, series, season, episode)
    if not url:
        return None
    try:
        data, _ = tvmaze.artwork(url)
    except Exception as error:  # noqa: BLE001  The still is optional.
        logging.getLogger(__name__).debug("TVmaze still could not be downloaded: %s", type(error).__name__)
        return None
    width, height = image_size(data) or (None, None)
    return {"file_path": url, "width": width, "height": height, "iso_639_1": None, "label": "TVmaze episode still", "source": "tvmaze"}


def fetch_candidate(client, item, candidate, tvmaze=None, orders=None, kind="aired"):
    """Return (values, artwork, image_type, warning, tmdb_id, episode order, its name, order note) for a chosen
    candidate.

    For a TV episode from another source, `tvmaze` supplies the episode still as well, and the larger image is used.
    `orders` holds the episode order chosen for each show, as (order, name) by order_key(); any other show uses its
    own order of `kind`, one of ORDER_KINDS. A show with no order of that kind uses its usual order, and the order note
    says so, so the file can be checked.
    """
    target = inferred_item(item, candidate.inferred)
    order, order_name_, note = "", "", ""
    if target.kind == "tv":
        key = order_key(candidate.source, candidate.result["id"])
        if orders and key in orders:
            order, order_name_ = orders[key]
        elif kind != "aired":
            found = order_of_kind(client.episode_orders(candidate.result["id"]), kind)
            if found is None:
                note = tr("{v0} has no {v1} for this show, so its usual order was used.").format(
                    v0=SOURCE_NAMES.get(candidate.source, candidate.source), v1=order_kind_words(kind))
            else:
                order, order_name_ = found
    target = replace(target, episode_order=order)
    values, image = client.details(target, candidate.result)
    try:
        artwork, image_type = client.best_artwork(target, candidate.result["id"], image)
        warning = ""
    except Exception as error:
        artwork, image_type, warning = None, "", client.redact(error)
    if tvmaze is not None and target.kind == "tv" and client.source != tvmaze.source:
        # TVmaze numbers episodes in their usual order, so the still is looked up by those numbers.
        aired = client.aired_episode(candidate.result["id"], target) if hasattr(client, "aired_episode") else None
        if aired is not None:
            still, still_type = tvmaze_still(tvmaze, values.get("series") or target.query, *aired)
            if still and image_area(still) > image_area(artwork):
                artwork, image_type, warning = still, still_type, ""
    return values, artwork, image_type, warning, candidate.result["id"], order, order_name_, note


def order_key(source, identifier):
    """How the episode order chosen for a show is remembered: tmdb-1437."""
    return f"{source}-{identifier}"


def episode_identity(item):
    key = (item.path, item.kind, item.query, item.season, item.episode, item.matched,
           item.values.get("series", "") if item.matched else "", item.values.get("title", "") if item.matched else "")
    if key not in _identity_cache:
        if len(_identity_cache) >= 8192:
            _identity_cache.clear()
        _identity_cache[key] = _episode_identity(item)
    return _identity_cache[key]


_identity_cache = {}


def _episode_identity(item):
    match = EPISODE_PATTERN.search(item.path.stem)
    parts = episode_title_parts(item.path.stem)
    series = item.values.get("series", "") if item.matched else ""
    title = item.values.get("title", "") if item.matched and item.kind == "tv" else ""
    if not series:
        series = (item.path.stem[:match.start()].strip(" ._-") if match else parts[0] if parts else "")
        if not series and item.kind == "tv":
            series = item.query
    if not title and match:
        trailing_title = re.match(r"\s+-\s+(.+)", item.path.stem[match.end():])
        title = before_tags(trailing_title.group(1), item.path.stem) if trailing_title else ""
    if not title and parts and not match:
        title = parts[1]
    number = (item.season, item.episode) if item.kind == "tv" and item.episode > 0 else None
    return normalized_name(series), normalized_name(title), number


def subtitle_parts(candidate, item):
    video_stem = item.path.stem
    if candidate.name[:len(video_stem)].casefold() == video_stem.casefold():
        suffix = candidate.name[len(video_stem):]
        if suffix.startswith(".") and suffix.lower().endswith(".srt"):
            return video_stem, suffix[:-4].strip("."), True
    stem, qualifiers = split_subtitle_name(candidate.name)
    return stem, qualifiers, False


@lru_cache(maxsize=8192)
def split_subtitle_name(name):
    """(the name without its language and flags, the language and flags): Movie.en.cc.srt is ("Movie", "en.cc"),
    DISC_3.Title201_eng_4608.srt is ("DISC_3.Title201", "eng"), and Show.en-us.Dialog.Subtitle.srt is
    ("Show", "en-us.Dialog.Subtitle")."""
    parts = Path(name).stem.split(".")
    qualifiers = []
    while len(parts) > 1 and (parts[-1].casefold() in SUBTITLE_FLAGS | SUBTITLE_NOISE or subtitle_language(parts[-1])):
        qualifiers.insert(0, parts.pop())
    if not any(subtitle_language(part) for part in qualifiers):
        # Without a language only the flags at the very end count, so a title that ends in a word such as Full keeps it.
        parts += qualifiers
        qualifiers = []
        while len(parts) > 1 and parts[-1].casefold() in SUBTITLE_FLAGS:
            qualifiers.insert(0, parts.pop())
    stem = ".".join(parts)
    if not any(part.casefold() not in SUBTITLE_FLAGS for part in qualifiers):
        joined = JOINED_QUALIFIERS.search(stem)
        tokens = re.split(r"[._\s-]+", joined.group(1)) if joined and joined.start() else []
        if any(token.casefold() in KNOWN_LANGUAGE_WORDS for token in tokens):
            stem = stem[:joined.start()]
            qualifiers = tokens + qualifiers
    return stem, ".".join(qualifiers)


@lru_cache(maxsize=8192)
def subtitle_keys(name):
    # Lets subtitle_entries skip files that cannot score for an item without scoring every pair.
    stem = split_subtitle_name(name)[0]
    series, _, number = episode_identity(guess_cached(Path(stem + ".mp4")))
    return normalized_name(stem), series, number


def folder_listing(folder, listings=None):
    if listings is None:
        return sorted(folder.iterdir(), key=lambda path: path.name)
    if folder not in listings:
        listings[folder] = folder_listing(folder)
    return listings[folder]


def subtitle_match_score(candidate, item):
    stem, _, exact = subtitle_parts(candidate, item)
    if exact:
        return 100
    if normalized_name(stem) == normalized_name(item.path.stem):
        return 90
    subtitle = guess_cached(Path(stem + ".mp4"))
    series, title, number = episode_identity(item)
    subtitle_series, subtitle_title, subtitle_number = episode_identity(subtitle)
    if not series or series != subtitle_series:
        return 0
    if number and subtitle_number:
        return 80 if number == subtitle_number else 0
    if title and subtitle_title and title == subtitle_title:
        return 80
    return 0


def subtitle_may_match_episode(candidate, item):
    stem, _, _ = subtitle_parts(candidate, item)
    subtitle_series, subtitle_title, subtitle_number = episode_identity(guess_cached(Path(stem + ".mp4")))
    series, title, number = episode_identity(item)
    if not series or series != subtitle_series or not (subtitle_title or subtitle_number) or not (title or number):
        return False
    if number and subtitle_number and number != subtitle_number:
        return False
    if title and subtitle_title and title != subtitle_title:
        return False
    return True


@lru_cache(maxsize=8192)
def path_key(path):
    return os.path.normcase(os.path.abspath(path))


def folder_videos(folder, candidates, listings=None):
    key = ("videos", folder)
    if listings is not None and key in listings:
        return listings[key]
    videos = {}
    for path in candidates:
        if path.suffix.lower() in SUPPORTED and not is_work_file(path):
            videos[path_key(path)] = guess_cached(path)
    if listings is not None:
        listings[key] = videos
    return videos


class FolderIndex:
    """A folder's videos and subtitles, looked up by what links them, so each video is compared only with the
    subtitles, and each subtitle only with the videos, that could share a name or an episode. Without it every
    subtitle would be compared with every video in its folder, which grows with the square of a season's size."""

    def __init__(self, folder, candidates, videos, listed, *, known_videos=None):
        self.known_videos = known_videos
        self.checked_videos = {}
        self.listed = listed
        self.subtitles = []
        # Subtitles by series and episode number, by name without language, and in name order for names starting alike.
        self.by_episode, self.by_stem = {}, {}
        for candidate in candidates:
            if candidate.suffix.lower() != ".srt" or is_work_file(candidate):
                continue
            stem_key, series_key, number_key = subtitle_keys(candidate.name)
            entry = (candidate, stem_key, series_key, number_key)
            self.subtitles.append(entry)
            self.by_stem.setdefault(stem_key, []).append(entry)
            if series_key:
                self.by_episode.setdefault((series_key, number_key), []).append(entry)
                self.by_episode.setdefault((series_key, "any"), []).append(entry)
        self.subtitles.sort(key=lambda entry: entry[0].name.casefold())
        self.names = [entry[0].name.casefold() for entry in self.subtitles]
        # Videos by name without punctuation, by series and number, and by their whole names.
        self.video_stems, self.video_episodes, self.video_names = {}, {}, {}
        for video in videos.values():
            self.video_stems.setdefault(normalized_name(video.path.stem), []).append(video)
            series, _, number = episode_identity(video)
            if series:
                self.video_episodes.setdefault((series, number), []).append(video)
                self.video_episodes.setdefault((series, "any"), []).append(video)
            self.video_names.setdefault(video.path.stem.casefold(), []).append(video)

    def subtitles_for(self, item, item_stem, item_series, item_number):
        """The subtitles that could link to `item`: named like it, or the same episode of the same series."""
        found = {}
        start = item.path.stem.casefold()
        position = bisect_left(self.names, start)
        while position < len(self.names) and self.names[position].startswith(start):
            found[id(self.subtitles[position][0])] = self.subtitles[position]
            position += 1
        for entry in self.by_stem.get(item_stem, []):
            found[id(entry[0])] = entry
        if item_series:
            for entry in self.by_episode.get((item_series, item_number), []) + self.by_episode.get((item_series, None), []):
                found[id(entry[0])] = entry
            if not item_number:
                for entry in self.by_episode.get((item_series, "any"), []):
                    found[id(entry[0])] = entry
        # In folder order, as the subtitles were found before.
        return sorted(found.values(), key=lambda entry: self.order[id(entry[0])])

    def rivals(self, candidate, stem_key, series_key, number_key, item=None):
        """The videos other than `item` that could score for a subtitle: named like it, or of its series and episode."""
        found = {}
        # A video whose name starts the subtitle's is the subtitle's name cut to the video's length.
        name = candidate.name.casefold()
        for length in range(1, len(name)):
            for video in self.video_names.get(name[:length], []):
                found[id(video)] = video
        for video in self.video_stems.get(stem_key, []):
            found[id(video)] = video
        if series_key:
            for video in self.video_episodes.get((series_key, number_key), []) + self.video_episodes.get((series_key, None), []):
                found[id(video)] = video
            if not number_key:
                for video in self.video_episodes.get((series_key, "any"), []):
                    found[id(video)] = video
        if item is None:
            return list(found.values())
        item_key = path_key(item.path)
        return [video for video in found.values() if path_key(video.path) != item_key and self.is_video(video)]

    def is_video(self, video):
        # Check that a name really belongs to a file only if it could compete for a subtitle.
        if self.known_videos is None or path_key(video.path) in self.known_videos:
            return True
        if video.path not in self.checked_videos:
            self.checked_videos[video.path] = is_file_safely(video.path)
        return self.checked_videos[video.path]



def folder_index(folder, candidates, peers, listings):
    """The FolderIndex for a folder, made once per listing of it."""
    key = ("index", folder, id(peers))
    if listings is not None and key in listings:
        return listings[key]
    videos = dict(folder_videos(folder, candidates, listings))
    known_videos = {path_key(video.path): video for video in (peers or [])
                    if video.path.parent == folder and not sidecar_kind(video.path)}
    videos.update(known_videos)
    listed = {path_key(peer.path) for peer in peers or [] if sidecar_kind(peer.path)}
    # Subtitles that go with one video are not offered to the others.
    listed |= {path_key(Path(path)) for peer in peers or [] for path in peer.companions}
    index = FolderIndex(folder, candidates, videos, listed, known_videos=known_videos.keys())
    index.order = {id(candidate): position for position, candidate in enumerate(candidates)}
    if listings is not None:
        listings[key] = index
    return index


def subtitle_entries(item, filename=None, options=None, peers=None, listings=None):
    """The subtitles that are renamed with a video, given the name it will have. A subtitle in the list as a file of
    its own is never one of them; for that file, its one entry is itself."""
    options = options or SubtitleOptions()
    filename = item.filename if filename is None else filename
    if not filename or Path(filename).name != filename or filename in {".", ".."}:
        return []
    kind = sidecar_kind(item.path)
    if kind:
        return [checked_entry(own_subtitle_entry(item, filename, options))] if kind == "subtitle" else []
    target_stem = Path(filename).stem
    entries = []
    candidates = folder_listing(item.path.parent, listings)
    index = folder_index(item.path.parent, candidates, peers, listings)
    item_stem = normalized_name(item.path.stem)
    item_series, _, item_number = episode_identity(item)
    companions = [Path(path) for path in item.companions if sidecar_kind(path) == "subtitle"]
    companion_keys = {path_key(path) for path in companions}
    # Names are compared before the file is looked at, since on a network drive each look is a round trip.
    for candidate, stem_key, series_key, number_key in index.subtitles_for(item, item_stem, item_series, item_number):
        if item.subtitle_overrides.get(str(candidate), {}).get("skip") or path_key(candidate) in companion_keys:
            continue
        # With no series on either side the subtitle cannot score as the same episode, so it is not looked at.
        same_episode = bool(item_series) and series_key == item_series and (not number_key or not item_number or number_key == item_number)
        if not (candidate.name[:len(item.path.stem)].casefold() == item.path.stem.casefold() or stem_key == item_stem or same_episode):
            continue
        if path_key(candidate) in index.listed:
            continue
        try:
            if not (candidate.is_file() or candidate.is_symlink()):
                continue
        except OSError:
            continue
        score = subtitle_match_score(candidate, item)
        if not score:
            continue
        other_videos = index.rivals(candidate, stem_key, series_key, number_key, item)
        other_scores = [subtitle_match_score(candidate, video) for video in other_videos]
        if any(other_score > score for other_score in other_scores):
            continue
        _, qualifiers, _ = subtitle_parts(candidate, item)
        found, chosen, language_tokens = read_subtitle_name(candidate, qualifiers, item.subtitle_overrides.get(str(candidate), {}), options)
        captions, language = found["captions"], found["language"]
        if (captions and not options.rename_captions) or (not captions and not options.rename_standard):
            entries.append(SubtitleEntry(candidate, None, tr("Skipped by subtitle settings"), **found))
            continue
        if score in other_scores or (score == 80 and any(subtitle_may_match_episode(candidate, video) for video in other_videos)):
            entries.append(SubtitleEntry(candidate, None, tr("Matches more than one video. Match the others, or rename or move the subtitle"), True, True, **found))
            continue
        if not language:
            entries.append(SubtitleEntry(candidate, None, missing_language_message(chosen, language_tokens), True, **found))
            continue
        reason = tr({100: "Same name as the video", 90: "Same name, ignoring punctuation"}.get(score, "Same episode"))
        entries.append(SubtitleEntry(candidate, candidate.with_name(target_stem + subtitle_suffix(language, captions, found["forced"])),
                                     "Matched by filename or episode" if score < 100 else "", reason=reason, episode_only=score < 90, **found))
    # Subtitles matched on their own to this video's name go with it, wherever they are and however they're named.
    for candidate in companions:
        override = item.subtitle_overrides.get(str(candidate), {})
        if override.get("skip") or not is_file_safely(candidate):
            continue
        found, chosen, language_tokens = read_subtitle_name(candidate, split_subtitle_name(candidate.name)[1], override, options)
        if (found["captions"] and not options.rename_captions) or (not found["captions"] and not options.rename_standard):
            entries.append(SubtitleEntry(candidate, None, tr("Skipped by subtitle settings"), **found))
        elif not found["language"]:
            entries.append(SubtitleEntry(candidate, None, missing_language_message(chosen, language_tokens), True, **found))
        else:
            entries.append(SubtitleEntry(candidate, candidate.with_name(target_stem + subtitle_suffix(found["language"], found["captions"], found["forced"])),
                                         reason=tr("Matched to the same name"), **found))
    return [checked_entry(entry) for entry in entries]


def checked_entry(entry):
    """The entry with what the subtitle's text shows about it."""
    return replace(entry, issues=tuple(check_subtitle_cached(entry.path, labelled_language(entry))))


def read_subtitle_name(candidate, qualifiers, override, options):
    """What a subtitle's name says about it, and what was chosen for it by hand: (the SubtitleEntry fields for its
    language, CC/SDH, and forced flags, the language chosen by hand, the words where the language would be)."""
    tokens = subtitle_name_words(qualifiers)
    language_tokens = [token for token in tokens if token not in SUBTITLE_FLAGS]
    detected = subtitle_language(language_tokens[0]) if len(language_tokens) == 1 else ""
    guessed = ()
    if not language_tokens:
        # A name without a language is read from the text first, as a best guess the user can change; the default
        # language in Settings is for text too short or unclear to tell.
        detected = text_language_cached(candidate)
        guessed = ("language",) if detected else ()
        detected = detected or subtitle_language(options.default_language)
    detected_captions, detected_forced, guessed_kind = subtitle_flags(tokens, candidate)
    guessed += guessed_kind
    chosen = override.get("language", "")
    found = {"language": subtitle_language(chosen) if chosen else detected, "captions": override.get("captions", detected_captions),
             "detected_language": detected, "detected_captions": detected_captions, "forced": override.get("forced", detected_forced),
             "detected_forced": detected_forced, "guessed": guessed, "qualifiers": tuple(language_tokens)}
    return found, chosen, language_tokens


def subtitle_flags(words, path=None):
    """(captions, forced, guessed) for a subtitle: CC/SDH and forced as its name's words say, or, when they say
    neither and there is a file, a best guess from its text, with the guessed flags named in `guessed`."""
    captions = any(word in CAPTION_FLAGS for word in words)
    forced = "forced" in words
    if captions or forced or not path:
        return captions, forced, ()
    # A name that says neither is checked against the text, as a best guess the user can undo.
    captions, forced = subtitle_kind_cached(path)
    return captions, forced, tuple(name for name, flag in (("captions", captions), ("forced", forced)) if flag)


def subtitle_name_words(text):
    """The words in the language part of a subtitle's name, in lower case: a language with its region becomes its
    language alone, and words that say nothing about the subtitle, such as Dialog or Subtitle, are left out."""
    text = REGION_TAG.sub(lambda tag: subtitle_language(tag.group()) or tag.group(), text)
    return [word.lower() for word in re.split(r"[.\s_-]+", text) if word and word.lower() not in SUBTITLE_NOISE]


def missing_language_message(chosen, language_tokens):
    if chosen or len(language_tokens) == 1:
        return tr("Unrecognized language")
    if language_tokens:
        return tr("Cannot identify a single language")
    return tr("Missing language; set a default in Subtitle settings")


def subtitle_suffix(language, captions=False, forced=False):
    return f".{language}{'.cc' if captions else ''}{'.forced' if forced else ''}.srt"


def own_subtitle_entry(item, filename, options=None):
    """The entry for a subtitle in the list as a file of its own. Its language, CC/SDH, and forced flags are read
    from its name as it is now, and it is renamed to `filename`, which they end when the name is proposed."""
    found, chosen, language_tokens = read_subtitle_name(item.path, split_subtitle_name(item.path.name)[1],
                                                        item.subtitle_overrides.get(str(item.path), {}), options or SubtitleOptions())
    if not found["language"]:
        return SubtitleEntry(item.path, None, missing_language_message(chosen, language_tokens), True, **found)
    return SubtitleEntry(item.path, item.path.with_name(filename), **found)


CONCERN_ORDER = {"": 0, "yellow": 1, "orange": 2, "red": 3}


def subtitle_link_concern(entry):
    """"red" blocks renaming, "orange" is a link by episode number alone, "yellow" is left unrenamed by the settings."""
    if entry.blocking:
        return "red"
    if entry.episode_only and entry.destination is not None:
        return "orange"
    return "yellow" if entry.destination is None else ""


def subtitle_concern(entries):
    """The most serious concern among linked subtitles, from how they were linked and what they contain."""
    levels = [subtitle_link_concern(entry) for entry in entries] + [level for entry in entries for level, _ in entry.issues]
    return max(levels, key=CONCERN_ORDER.get, default="")


def labelled_language(entry):
    """The language code in a subtitle's name, preferring the name it will be renamed to."""
    name = (entry.destination or entry.path).name
    for token in reversed(subtitle_name_words(name[:-4] if name.lower().endswith(".srt") else name)):
        if token.lower() in SUBTITLE_FLAGS:
            continue
        return subtitle_language(token)
    return ""


def subtitle_plan(item, filename=None, options=None, peers=None, listings=None):
    """(old, new) for the subtitles renamed with a video. A subtitle or image in the list has none."""
    if sidecar_kind(item.path):
        return []
    entries = subtitle_entries(item, filename, options, peers, listings)
    errors = [f"{entry.path.name}: {entry.message}" for entry in entries if entry.blocking]
    if errors:
        raise ValueError("Cannot rename subtitles: " + "; ".join(errors))
    return [(entry.path, entry.destination) for entry in entries if entry.destination is not None]


@dataclass(frozen=True)
class FolderLayout:
    """Where files moved to the save location go inside it: a folder template for movies and one for TV, in which each
    / starts a folder, and the collections a file can be put in, such as Main, Kids, or Anime. The first collection
    is for files not put in one."""
    movie: str = ""
    tv: str = ""
    collections: tuple = ()
    # The shows and movies already in the save location (library.LazyIndex), whose folders come before the templates.
    index: object = None
    # Season 0 episodes go in a folder named Specials rather than the one the TV template names, such as Season 00.
    specials: bool = False
    # A file with no collection chosen goes in the one its show or movie is already in, found with `index`.
    known_collections: bool = False
    # A show or movie already in the save location keeps its folder, found with `index`.
    existing_folders: bool = True

    def __bool__(self):
        return bool(self.movie.strip() or self.tv.strip() or self.index is not None)


# What "Organize TV into show and season folders" did before folder templates: Show (2005)/Season 01.
ORGANIZED_TV_FOLDERS = "{series} ({year})/Season {season:02d}"
FOLDER_FIELDS = ("collection", "title", "year", "series", "season")


def collection_in(folders, collections):
    """The collection whose folders are among `folders`, such as Kids for TV/Kids/Bluey, or "" for none."""
    folders = [part.casefold() for part in folders]
    for collection in sorted(collections, key=lambda name: -len(collection_steps(name))):
        steps = [step.casefold() for step in collection_steps(collection)]
        if steps and any(folders[index:index + len(steps)] == steps for index in range(len(folders) - len(steps) + 1)):
            return collection
    return ""


def item_collection(item, layout):
    """The collection a file goes in: the one chosen for it; or else the one its folders are already named after, so a
    file in Kids stays there; or else, with known_collections, the one its show or movie is already in; or else the
    first collection."""
    if item.collection:
        return item.collection
    found = collection_in(item.path.parent.parts, layout.collections)
    if not found and layout.known_collections and layout.index is not None and layout.collections:
        existing = layout.index.existing_parts(item)
        found = collection_in(existing, layout.collections) if existing else ""
    return found or (layout.collections[0] if layout.collections else "")


def collection_steps(collection):
    return [step.strip() for step in re.split(r"[/\\]", collection) if step.strip()]


def layout_folders(item, layout):
    """The folders a file goes in inside the save location: an existing folder for its show or movie, when the layout
    has an index of the library, or else the folder template for its kind. A folder left empty, such as {collection}
    with no collections, is skipped, and so are brackets left empty, as in Show ()."""
    if layout.index is not None and layout.existing_folders:
        existing = layout.index.folders_for(item)
        # A collection picked for the file that is not the one its show or movie is in moves it to that collection.
        if existing is not None and (not item.collection or collection_in(existing, layout.collections) == item.collection):
            return [safe_component(step) for step in existing]
    template = (layout.tv if item.kind == "tv" else layout.movie).strip()
    if not template:
        return []
    plain = lambda value: re.sub(r"[/\\]", " ", value or "").strip()
    year = item.values.get("series_year", "") if item.kind == "tv" else (re.match(r"\d{4}", item.values.get("date", "")) or [""])[0]
    fields = {"collection": "/".join(collection_steps(item_collection(item, layout))), "title": plain(item.values.get("title", "")),
              "year": year if re.fullmatch(r"\d{4}", year or "") else "", "series": plain(item.values.get("series", "")),
              "season": item.season}
    folders = []
    for raw in re.split(r"[/\\]", template):
        if layout.specials and item.kind == "tv" and item.season == 0 and "season" in template_fields(raw):
            step = SPECIALS_FOLDER
        else:
            try:
                step = raw.format(**fields)
            except (KeyError, IndexError, ValueError, TypeError) as error:
                raise ValueError(tr("The folder template could not be used: {v0}").format(v0=error)) from error
        # A field's value can itself hold a /, as a collection with a folder inside another does.
        for part in re.split(r"[/\\]", step):
            part = re.sub(r"\s+", " ", EMPTY_BRACKETS.sub("", part)).strip(" .")
            if part:
                folders.append(safe_component(part))
    return folders


def folder_template_error(template):
    """Why a folder template cannot be used, or "" when it can."""
    sample = {"collection": "Main", "title": "Title", "year": "2000", "series": "Series", "season": 1}
    try:
        text = template.format(**sample)
    except (KeyError, IndexError):
        return tr("Use only these fields: {v0}").format(v0=", ".join("{" + field + "}" for field in FOLDER_FIELDS))
    except (ValueError, TypeError):
        return tr("The template has an unmatched brace or an invalid format.")
    if re.search(r'[<>:"|?*\x00-\x1f]', text) or any(step.strip() in {".", ".."} for step in re.split(r"[/\\]", text)):
        return tr("The template produces an invalid folder name.")
    return ""


def output_path(item, destination=None, layout=None):
    """Where a file goes: its own folder, or the save location and the folders `layout` sets out inside it."""
    folder = Path(destination) if destination else item.path.parent
    if destination and layout:
        folder = folder.joinpath(*layout_folders(item, layout))
    return folder / item.filename


def artwork_sidecar_path(item, destination=None, layout=None):
    if sidecar_kind(item.path) or not item.artwork or item.lock_artwork or not item.filename or Path(item.filename).name != item.filename:
        return None
    target = output_path(item, destination, layout)
    return target.with_suffix(".jpg" if item.artwork_type == "jpeg" else ".png")


@dataclass
class ApplyPlan:
    target: Path
    same: bool
    sidecar_path: Path | None
    subtitle_moves: list
    # Existing files at the destination that applying replaces, when replacing was allowed.
    replaces: list = field(default_factory=list)
    # MP4s are written with their moov first ("fast start"), rewriting the file when it is not so already.
    fast_start: bool = False
    # Whether the files in `replaces` go to the trash rather than being deleted for good.
    trash: bool = False
    # Whether tags and artwork are written into the video. Without, it is only moved or renamed, and made fast start
    # when `fast_start` asks for it; its details go in the .nfo file and images beside it instead.
    embed: bool = True
    # Whether the tags and artwork already inside the video are removed. Only without `embed`.
    strip: bool = False


@dataclass
class StagedApply:
    temp: Path | None
    sidecar_temp: Path | None = None
    backup: object | None = None
    warnings: list = field(default_factory=list)
    subtitle_links: list = field(default_factory=list)
    subtitle_temps: list = field(default_factory=list)
    subtitle_stats: dict = field(default_factory=dict)
    stripped: bool = False


def replaceable(path, sources):
    """Whether an existing file at `path` can be replaced: a regular file that is none of the files being moved. A
    name that differs only in case is the same file on Windows and macOS, so it is never replaced."""
    if path.is_symlink() or not path.is_file():
        return False
    for source in sources:
        try:
            if path_key(path) == path_key(source) or os.path.samefile(path, source):
                return False
        except OSError:
            return False
    return True


def plan_apply(item, sidecar=False, subtitles=True, subtitle_options=None, peers=None, destination=None, layout=None, listings=None,
               replace=False, fast_start=True, embed=True, strip=False):
    """What applying will do to a file. `listings` shares folder listings between files planned together, so only
    pass it when nothing is changed between them, as in the preview before applying. With `replace`, files already at
    the destination are listed in the plan's `replaces` instead of stopping it."""
    source = item.path
    if not item.matched:
        raise ValueError(tr("Match and review this file before applying changes."))
    if item.match_signature != (item.kind, item.query, item.season, item.episode):
        raise ValueError(tr("Search again after changing the title, type, season, or episode."))
    if not item.filename or Path(item.filename).name != item.filename or item.filename in {".", ".."}:
        raise ValueError(tr("Enter a filename without a directory path."))
    if sidecar_kind(source):
        return plan_sidecar(item, subtitle_options, destination, layout, replace)
    if item.filename != safe_component(Path(item.filename).stem) + source.suffix:
        raise ValueError(tr("The filename contains unsupported characters or has a different extension."))
    if destination and save_location_problem(destination):
        raise ValueError(save_location_problem(destination))
    target = output_path(item, destination, layout)
    same = target == source
    replaces = []
    if not same and (target.exists() or target.is_symlink()):
        if not (replace and replaceable(target, [source])):
            raise FileExistsError(tr("Destination already exists: {v0}").format(v0=target.name))
        replaces.append(target)
    sidecar_path = artwork_sidecar_path(item, destination, layout) if sidecar else None
    if sidecar_path and (sidecar_path.is_symlink() or (sidecar_path.exists() and not sidecar_path.is_file())):
        raise ValueError(tr("Artwork sidecar is not a regular file: {v0}").format(v0=sidecar_path.name))
    subtitle_moves = [(old, target.parent / new.name) for old, new in subtitle_plan(item, options=subtitle_options, peers=peers, listings=listings)
                      if old != target.parent / new.name] if subtitles else []
    # Images matched on their own to this video's name are renamed with it, as subtitles are.
    subtitle_moves += [(old, target.parent / new.name) for old, new in companion_images(item, target.name, subtitle_options)
                       if old != target.parent / new.name]
    destinations = [os.path.normcase(os.path.abspath(new)) for _, new in subtitle_moves]
    if len(destinations) != len(set(destinations)):
        raise FileExistsError(tr("Multiple subtitles would have the same destination filename."))
    if sidecar_path and os.path.normcase(os.path.abspath(sidecar_path)) in destinations:
        raise FileExistsError(tr("An image going with the video would have the artwork file's name: {v0}").format(v0=sidecar_path.name))
    for old, new in subtitle_moves:
        if old.is_symlink():
            raise ValueError(tr("Subtitle is a symbolic link; move it manually: {v0}").format(v0=old.name))
        if new.exists() or new.is_symlink():
            if not (replace and replaceable(new, [source, *(moved for moved, _ in subtitle_moves)])):
                raise FileExistsError(tr("Subtitle destination already exists: {v0}").format(v0=new.name))
            replaces.append(new)
    for name in NUMERIC_FIELDS:
        value = item.values.get(name, "").strip()
        if value and name not in item.locks:
            number = int(value)
            if number < 0 or number > 0xffffffff:
                raise ValueError(tr("{v0} must be a non-negative integer.").format(v0=FIELDS[name][0]))
    score = item.values.get("viewer_score", "").strip()
    if score and "viewer_score" not in item.locks and not (
            re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", score) and 0 <= float(score) <= 10):
        raise ValueError(tr("Viewer score must be a number from 0 to 10."))
    return ApplyPlan(target, same, sidecar_path, subtitle_moves, replaces, fast_start, embed=embed, strip=strip and not embed)


def fstab_mount_points(fstab=Path("/etc/fstab")):
    """The folders /etc/fstab mounts drives and network shares on."""
    points = set()
    try:
        lines = fstab.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return points
    for line in lines:
        fields = line.split()
        if len(fields) >= 2 and not fields[0].startswith("#") and fields[1].startswith("/") and fields[1] != "/":
            points.add(fields[1].replace("\\040", " "))
    return points


def unmounted_mount(folder, fstab=Path("/etc/fstab")):
    """The mount point at or above `folder` that /etc/fstab lists but that has nothing mounted on it now, such as a
    network share not mounted again after a restart, or "" when there is none. Files written there would land on the
    disk underneath and be hidden once the share is mounted."""
    if not sys.platform.startswith("linux"):
        return ""
    points = fstab_mount_points(fstab)
    folder = Path(folder).absolute()
    for candidate in (folder, *folder.parents):
        if str(candidate) in points:
            return "" if os.path.ismount(candidate) else str(candidate)
    return ""


def save_location_problem(destination):
    """Why files cannot go to the save location now, or "" when they can."""
    if not Path(destination).is_dir():
        return tr("Save location is not an existing folder: {v0}").format(v0=destination)
    mount = unmounted_mount(destination)
    if mount:
        return tr("The save location's drive or network share is not connected: nothing is mounted on {v0}. Mount it and try again.").format(v0=mount)
    return ""


def plan_sidecar(item, subtitle_options=None, destination=None, layout=None, replace=False):
    """The plan for a subtitle or image in the list as a file of its own: it is only renamed, or moved to the save
    location like a video."""
    source = item.path
    stem = Path(item.filename).stem
    if Path(item.filename).suffix.lower() != source.suffix.lower() or stem != safe_component(stem):
        raise ValueError(tr("The filename contains unsupported characters or has a different extension."))
    if destination and save_location_problem(destination):
        raise ValueError(save_location_problem(destination))
    if sidecar_kind(source) == "subtitle":
        entry = own_subtitle_entry(item, item.filename, subtitle_options)
        if entry.blocking:
            raise ValueError(tr("Cannot rename the subtitle: {v0}").format(v0=tr(entry.message)))
    if source.is_symlink():
        raise ValueError(tr("{v0} is a symbolic link; move it manually.").format(v0=source.name))
    target = output_path(item, destination, layout)
    same = target == source
    replaces = []
    if not same and (target.exists() or target.is_symlink()):
        if not (replace and replaceable(target, [source])):
            raise FileExistsError(tr("Destination already exists: {v0}").format(v0=target.name))
        replaces.append(target)
    return ApplyPlan(target, same, None, [], replaces)


def describe_apply(item, plan, nfo=False):
    """Plain lines describing what applying will change for one file, for the preview before anything is written."""
    return [text for _, text, _ in apply_steps(item, plan, nfo)]


def apply_steps(item, plan, nfo=False):
    """What applying will change for one file, as (kind, line, count): kind is "move", "rename", "tags", "warning",
    "artwork", "sidecar", "subtitle", "nfo", or "none", and count is how many tags a "tags" step writes."""
    steps = [("replace", (tr("Move the existing {v0} to the trash and put this file in its place") if plan.trash else
                          tr("Permanently delete the existing {v0} and put this file in its place")).format(v0=path.name), 0)
             for path in plan.replaces]
    if not plan.same:
        if plan.target.parent != item.path.parent:
            steps.append(("move", tr("Move to {v0}").format(v0=plan.target), 0))
        else:
            steps.append(("rename", tr("Rename to {v0}").format(v0=plan.target.name), 0))
    if not sidecar_kind(item.path):
        fields = changed_fields(item) if plan.embed else []
        if fields:
            steps.append(("tags", tr("Update tags: {v0}").format(v0=", ".join(fields)), len(fields)))
        if plan.strip:
            suffix = item.path.suffix.lower()
            if suffix in MKV_SUFFIXES | MP4_SUFFIXES:
                steps.append(("strip", tr("Removes the tags and artwork inside the video"), 0))
                if suffix in MKV_SUFFIXES and not mkv_tags_writable():
                    steps.append(("warning", tr("Tags and artwork will not be removed: install MKVToolNix to change MKV files"), 0))
            else:
                steps.append(("strip_skipped", tr("Tags inside {v0} files can't be removed").format(v0=suffix), 0))
        elif not plan.embed and (changed_fields(item) or artwork_changes(item)):
            steps.append(("unembedded", tr("Leave the tags and artwork inside the video as they are; the .nfo file and images beside it have the new details"), 0))
        if plan.embed and item.path.suffix.lower() in MKV_SUFFIXES and not mkv_tags_writable():
            steps.append(("warning", tr("Tags and artwork will not be written: install MKVToolNix to tag MKV files"), 0))
        if plan.fast_start and is_fast_start(item.path) is False:
            steps.append(("faststart", tr("Make it fast start: the whole file is written again with its index first, so it plays while it downloads"), 0))
        if plan.embed and not item.lock_artwork:
            if item.artwork_choice == "remove" and item.existing_artwork:
                steps.append(("artwork", tr("Remove the embedded artwork"), 0))
            elif item.artwork and item.artwork != item.existing_artwork_data:
                steps.append(("artwork", tr("Embed new artwork"), 0))
        if plan.sidecar_path:
            message = "Replace the artwork file {v0}" if plan.sidecar_path.exists() else "Write the artwork file {v0}"
            steps.append(("sidecar", tr(message).format(v0=plan.sidecar_path.name), 0))
        for old, new in plan.subtitle_moves:
            if sidecar_kind(old) == "image":
                steps.append(("image", tr("Rename image {v0} to {v1}").format(v0=old.name, v1=new.name), 0))
            else:
                steps.append(("subtitle", tr("Rename subtitle {v0} to {v1}").format(v0=old.name, v1=new.name), 0))
        if nfo and not plan.target.with_suffix(".nfo").exists():
            steps.append(("nfo", tr("Write {v0}").format(v0=plan.target.with_suffix(".nfo").name), 0))
    return steps or [("none", tr("No changes"), 0)]


def changed_fields(item):
    """The labels of the tags applying writes because they differ from the file's own."""
    fields = [tr(label) for name, (label, _) in FIELDS.items() if name not in item.locks
              and item.values.get(name, "").strip() and item.values.get(name, "").strip() != item.existing.get(name, "").strip()]
    return fields + [field.label for _, field in custom_fields.changed(item.values, item.existing, item.locks)]


def artwork_changes(item):
    """Whether applying embeds new artwork or removes the file's."""
    if item.lock_artwork:
        return False
    if item.artwork_choice == "remove":
        return bool(item.existing_artwork)
    return bool(item.artwork) and item.artwork != item.existing_artwork_data


def pending_change(item, target, entries, embed=True):
    """What applying a matched video would change, without looking at the disk: "none" when its name, folder, linked
    subtitles, tags, and artwork are already as the match has them, "tags" when only its tags or artwork change, and
    "" when it is renamed or moved, its subtitles are, or it isn't matched. `target` is where it would go and
    `entries` its linked subtitles, as the queue already knows them."""
    if not item.matched or sidecar_kind(item.path) or target != item.path:
        return ""
    if any(entry.destination is not None and entry.destination != entry.path for entry in entries):
        return ""
    if not changed_fields(item) and not artwork_changes(item):
        return "none"
    # Not written into the video, new details still go in the .nfo file and images beside it.
    return "tags" if embed else ""


def change_summary(steps):
    """A few words for what applying does to a file, such as Move · 8 tags · Artwork · 2 subtitles · .nfo."""
    counts = {}
    for kind, _, count in steps:
        counts[kind] = counts.get(kind, 0) + (count if kind == "tags" else 1)
    parts = []
    for kind, words in (("replace", None), ("move", tr("Move")), ("rename", tr("Rename")), ("tags", None), ("artwork", tr("Artwork")),
                        ("sidecar", tr("Sidecar image")), ("subtitle", None), ("image", None), ("nfo", ".nfo"), ("server_art", None), ("server_art_replace", None),
                        ("faststart", tr("Rewritten as fast start")),
                        ("strip", tr("⚠ Removes embedded tags")),
                        ("warning", tr("⚠ MKV tags not written")),
                        ("none", tr("No changes"))):
        if kind not in counts:
            continue
        if kind == "tags":
            words = plural(counts[kind], "{v0} tag", "{v0} tags").format(v0=counts[kind])
        elif kind == "subtitle":
            words = plural(counts[kind], "{v0} subtitle", "{v0} subtitles").format(v0=counts[kind])
        elif kind == "image":
            words = plural(counts[kind], "{v0} image", "{v0} images").format(v0=counts[kind])
        elif kind == "replace":
            words = plural(counts[kind], "⚠ Deletes {v0} existing file", "⚠ Deletes {v0} existing files").format(v0=counts[kind])
        elif kind == "server_art":
            words = plural(counts[kind], "{v0} server image", "{v0} server images").format(v0=counts[kind])
        elif kind == "server_art_replace":
            words = plural(counts[kind], "⚠ Replaces {v0} server image", "⚠ Replaces {v0} server images").format(v0=counts[kind])
        parts.append(words)
    return " · ".join(parts)


def tag_changer(item):
    """A function that writes the item's reviewed tags and artwork into a mutagen MP4 object."""
    from mutagen.mp4 import MP4Cover, MP4FreeForm

    def change(audio):
        for name, (_, atom) in FIELDS.items():
            if atom == MOVIE_INFO_ATOM:
                continue
            value = item.values.get(name, "").strip()
            if name in item.locks or not value:
                continue
            if atom == RATING_ATOM:
                # An unchanged rating keeps the file's own value, with its rating system and code.
                if value != item.existing.get(name, "").strip():
                    audio.tags[atom] = [MP4FreeForm(rating_tag(value, item.values.get("content_rating_country"), item.kind))]
                continue
            if atom == VIEWER_SCORE_ATOM:
                audio.tags[atom] = [MP4FreeForm(value.encode("utf-8"))]
                continue
            audio.tags[atom] = [int(value) if name in NUMERIC_FIELDS else value]
        for name, field in custom_fields.registered().items():
            value = (item.values.get(name) or "").strip()
            if value and name not in item.locks:
                audio.tags[field.mp4_atom] = [MP4FreeForm(value.encode("utf-8"))]
        write_movie_info(audio.tags, item.values, item.locks)
        if not item.lock_artwork:
            if item.artwork_choice == "remove":
                audio.tags.pop("covr", None)
            elif item.artwork:
                image_type = MP4Cover.FORMAT_JPEG if item.artwork_type == "jpeg" else MP4Cover.FORMAT_PNG
                audio.tags["covr"] = [MP4Cover(item.artwork, imageformat=image_type)]
    return change


def strip_changer(audio):
    """Remove every tag item, including the cover and the title, from a mutagen MP4 object."""
    if audio.tags is not None:
        audio.tags.clear()


def strippable(path):
    """Whether the tags and artwork inside a file of this kind can be removed."""
    return Path(path).suffix.lower() in MKV_SUFFIXES | MP4_SUFFIXES


def has_embedded(path):
    """Whether a video has tags or artwork inside it for stripping to remove. False for kinds that can't be stripped."""
    suffix = Path(path).suffix.lower()
    try:
        if suffix in MKV_SUFFIXES:
            from .mkv import has_embedded as mkv_has_embedded

            return mkv_has_embedded(path)
        if suffix in MP4_SUFFIXES:
            from mutagen.mp4 import MP4

            tags = MP4(path).tags
            return bool(tags)
    except Exception:
        return False
    return False


def stripping(item, plan_strip):
    """Whether applying will remove tags and artwork from this video: asked for, supported, and something to remove."""
    return bool(plan_strip) and strippable(item.path) and not sidecar_kind(item.path) and has_embedded(item.path) \
        and (item.path.suffix.lower() not in MKV_SUFFIXES or mkv_tags_writable())


def mkv_tags_writable():
    from .mkv import tool

    return tool("mkvpropedit") is not None


def write_mkv_item(item, path, strip=False):
    from .mkv import strip_mkv, write_mkv

    if strip:
        strip_mkv(path)
        return

    write_mkv(path, item.values, item.locks, artwork=item.artwork, artwork_type=item.artwork_type,
              remove_artwork=item.artwork_choice == "remove", lock_artwork=item.lock_artwork)


def between_drives(source, folder, progress):
    """`progress` for a copy from one drive to another, or None for a copy on one drive, which is not followed."""
    return progress if progress is not None and not same_drive(source, folder) else None


def stage_apply(item, plan, backup_folder=None, progress=None):
    """Write the new tags and every new file without removing any original yet.

    With a `backup_folder`, tags are written into the video itself, wherever it will end up, and the changed region is
    backed up so it can be restored if a later step fails; the video is then moved if it is renamed. Without one, or for
    the rare layouts that cannot be changed in place, the video is copied beside the target and the copy is tagged.
    `progress` follows that copy when it goes to another drive.
    """
    with step(tr("Making the folder {v0}").format(v0=plan.target.parent)):
        plan.target.parent.mkdir(parents=True, exist_ok=True)
    staged = StagedApply(None)
    removing = not plan.embed and stripping(item, plan.strip)
    staged.stripped = removing
    if plan.strip and not strippable(item.path):
        staged.warnings.append(tr("Tags inside {v0} files can't be removed").format(v0=item.path.suffix.lower()))
    elif plan.strip and item.path.suffix.lower() in MKV_SUFFIXES and not mkv_tags_writable():
        staged.warnings.append(tr("MKVToolNix is not installed, so the tags and artwork of {v0} were not removed.").format(v0=item.path.name))
    if not plan.embed and not removing:
        return stage_unembedded(item, plan, staged, backup_folder, progress)
    if item.path.suffix.lower() in MKV_SUFFIXES:
        return stage_mkv(item, plan, staged, backup_folder, progress, removing)
    change = strip_changer if removing else tag_changer(item)
    try:
        if backup_folder is not None and item.path.suffix.lower() in MP4_SUFFIXES:
            try:
                with step(tr("Writing tags into {v0}").format(v0=item.path.name)):
                    staged.backup = write_in_place(item.path, change, backup_folder, plan.fast_start)
            except DoesNotFit:
                pass
        if staged.backup is None:
            staged.temp = make_temp(item, plan)
            written = False
            if plan.fast_start and item.path.suffix.lower() in MP4_SUFFIXES:
                # One pass that puts the updated moov first and copies the media data after it.
                try:
                    with step(tr("Copying {v0} to {v1}").format(v0=item.path.name, v1=plan.target.parent)):
                        write_fast_start(item.path, staged.temp, change, progress)
                    written = True
                except DoesNotFit:
                    pass
            if not written:
                with step(tr("Copying {v0} to {v1}").format(v0=item.path.name, v1=plan.target.parent)):
                    copy_file(item.path, staged.temp, between_drives(item.path, plan.target.parent, progress))
                with step(tr("Writing tags into the copy of {v0}").format(v0=item.path.name)):
                    retry_refused(write_mp4_tags, staged.temp, change)
        stage_extras(item, plan, staged)
    except Exception:
        discard_staged(staged)
        raise
    return staged


def stage_unembedded(item, plan, staged, backup_folder, progress=None):
    """Stage a video whose tags and artwork aren't written into it: it is only moved or renamed, unless it is an MP4
    to be made fast start, which is written again with its index first and its tags and artwork as they are."""
    try:
        # Making it fast start always writes the whole file again, so it is written to a copy, as when tagging one.
        if plan.fast_start and item.path.suffix.lower() in MP4_SUFFIXES and is_fast_start(item.path) is False:
            staged.temp = make_temp(item, plan)
            try:
                with step(tr("Copying {v0} to {v1}").format(v0=item.path.name, v1=plan.target.parent)):
                    write_fast_start(item.path, staged.temp, None, progress)
            except DoesNotFit:
                # It can't be laid out fast start, such as a fragmented MP4; it is moved as it is.
                staged.temp.unlink(missing_ok=True)
                staged.temp = None
        stage_extras(item, plan, staged)
    except Exception:
        discard_staged(staged)
        raise
    return staged


def make_temp(item, plan):
    """A new, empty temporary file beside the target, for the copy that will take its name."""
    with step(tr("Making a temporary file in {v0}").format(v0=plan.target.parent)):
        descriptor, temp_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=item.path.suffix, dir=plan.target.parent)
    os.close(descriptor)
    return Path(temp_name)


def write_mp4_tags(path, change_tags):
    from mutagen.mp4 import MP4

    audio = MP4(path)
    if audio.tags is None:
        audio.add_tags()
    change_tags(audio)
    audio.save(padding=reserve_padding)


def stage_extras(item, plan, staged):
    """Stage the artwork sidecar and the renamed subtitles beside the target."""
    if plan.sidecar_path:
        with step(tr("Writing the artwork {v0}").format(v0=plan.sidecar_path.name)):
            sidecar_descriptor, sidecar_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=plan.sidecar_path.suffix, dir=plan.target.parent)
            staged.sidecar_temp = Path(sidecar_name)
            with os.fdopen(sidecar_descriptor, "wb") as output:
                output.write(item.artwork)
    for old, new in plan.subtitle_moves:
        before = old.stat()
        with step(tr("Putting {v0} beside the video").format(v0=new.name)):
            delete_replaced(new, plan)
            linked = add_name(old, new)
        if not linked:
            # A copy rather than a hard link: remember the original so a later change to it can be noticed.
            staged.subtitle_stats[old] = before
        staged.subtitle_links.append(new)


def stage_mkv(item, plan, staged, backup_folder, progress=None, strip=False):
    """Stage an MKV. mkvpropedit edits in place, so the original is tagged directly and its earlier tags are written
    back if a later step fails. Without MKVToolNix the file is only renamed or moved."""
    from .mkv import MkvTagBackup

    writable = mkv_tags_writable()
    if not writable and not strip:
        staged.warnings.append(tr("MKVToolNix is not installed, so the tags and artwork of {v0} were not written.").format(v0=item.path.name))
    try:
        if backup_folder is not None:
            if writable:
                staged.backup = MkvTagBackup(item.path, item.existing, item.existing_artwork, item.existing_artwork_data,
                                             embedded_global_tags(item.path) if strip else None)
                write_mkv_item(item, item.path, strip)
        else:
            staged.temp = make_temp(item, plan)
            with step(tr("Copying {v0} to {v1}").format(v0=item.path.name, v1=plan.target.parent)):
                copy_file(item.path, staged.temp, between_drives(item.path, plan.target.parent, progress))
            if writable:
                with step((tr("Removing the tags inside the copy of {v0}") if strip else tr("Writing tags into the copy of {v0}")).format(v0=item.path.name)):
                    write_mkv_item(item, staged.temp, strip)
        stage_extras(item, plan, staged)
    except Exception:
        discard_staged(staged)
        raise
    return staged


def embedded_global_tags(path):
    """The global tags an MKV has now, to put back if they are removed."""
    from .mkv import global_tags
    from .properties import probe_media

    return global_tags(probe_media(path))


def delete_replaced(path, plan):
    """Move a file at the destination that the user chose to replace to the trash, or delete it, as late as possible:
    once everything else is ready, just before the new file takes its name. If it cannot go to the trash, as on some
    network shares, nothing is replaced."""
    if path not in plan.replaces:
        return
    if not plan.trash:
        path.unlink(missing_ok=True)
        return
    from .audio_tracks import move_to_trash

    if (path.exists() or path.is_symlink()) and not move_to_trash(path):
        raise OSError(tr("{v0} could not be moved to the trash, so it was not replaced. Turn off Move replaced files to the "
                         "trash to delete it instead.").format(v0=path.name))


def commit_apply(item, plan, staged, progress=None):
    """Make the staged video the destination. Raises before any original is removed if this fails. `progress` follows
    the copy when the video moves to another drive."""
    with step(tr("Replacing {v0}").format(v0=plan.target)):
        delete_replaced(plan.target, plan)
    if staged.temp is None:
        if not plan.same:
            with step(tr("Moving {v0} to {v1}").format(v0=item.path.name, v1=plan.target.parent)):
                move_file(item.path, plan.target, progress)
            if staged.backup is not None:
                staged.backup.moved_to(plan.target)
        return
    with step(tr("Giving the copy the name {v0}").format(v0=plan.target.name)):
        if plan.same:
            os.replace(staged.temp, item.path)
            return
        claim(staged.temp, plan.target)
    try:
        item.path.unlink()
    except OSError:
        plan.target.unlink()
        raise


def discard_staged(staged):
    """Remove everything staged so far after a failure before the commit, and put back tags written in place."""
    for link in staged.subtitle_links:
        link.unlink(missing_ok=True)
    remove_temps(staged, ignore_errors=True)
    if staged.backup is not None:
        try:
            staged.backup.restore()
        finally:
            staged.backup.discard()


def remove_temps(staged, ignore_errors=False):
    warnings = []
    for path in [*staged.subtitle_temps, staged.sidecar_temp, staged.temp]:
        if path is None:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            if not ignore_errors:
                warnings.append(f"A temporary file could not be removed: {path.name}: {error}")
    return warnings


def remove_original_subtitles(plan, staged):
    warnings = []
    for old, new in plan.subtitle_moves:
        try:
            if old in staged.subtitle_stats:
                before, after = staged.subtitle_stats[old], old.stat()
                unchanged = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) == (
                    after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            else:
                unchanged = os.path.samefile(old, new)
            if not unchanged:
                warnings.append(f"The original subtitle changed during processing and was kept: {old.name}")
                continue
            old.unlink()
        except OSError as error:
            warnings.append(f"The renamed subtitle exists, but its original could not be removed: {old.name}: {error}")
    return warnings


def finish_apply(item, plan, staged, nfo=False):
    """Update the item after the video is committed. Problems from here on are warnings, not failures."""
    warnings = list(staged.warnings)
    from . import plugin_badges

    plugin_badges.moved(item.path, plan.target)
    item.path = plan.target
    if plan.embed and not item.lock_artwork:
        if item.artwork_choice == "remove":
            item.existing_artwork = False
            item.existing_artwork_data = None
        elif item.artwork:
            item.existing_artwork = True
            item.existing_artwork_data = item.artwork
    if plan.strip and getattr(staged, "stripped", False):
        item.existing_artwork = False
        item.existing_artwork_data = None
    item.status = "Done"
    item.selected = False
    if staged.sidecar_temp:
        try:
            if plan.sidecar_path.is_symlink() or (plan.sidecar_path.exists() and not plan.sidecar_path.is_file()):
                raise ValueError(tr("Destination is not a regular file"))
            os.replace(staged.sidecar_temp, plan.sidecar_path)
        except (OSError, ValueError) as error:
            warnings.append(f"The video was saved, but artwork could not be written: {plan.sidecar_path.name}: {error}")
    warnings.extend(remove_temps(staged))
    if staged.backup is not None:
        staged.backup.discard()
    warnings.extend(remove_original_subtitles(plan, staged))
    if nfo:
        warnings.extend(write_nfo(item, plan.target))
    if warnings:
        item.status = "Done with warning"
    return warnings


def approved_plan(plan, replace):
    """Stop if applying would delete a file that was not shown and agreed to before, such as one that appeared since."""
    approved = {path_key(path) for path in replace}
    unexpected = [path for path in plan.replaces if path_key(path) not in approved]
    if unexpected:
        raise FileExistsError(tr("Destination already exists: {v0}").format(v0=unexpected[0].name))
    return plan


def apply_item(item, sidecar=False, subtitles=True, subtitle_options=None, peers=None, destination=None, layout=None, nfo=False,
               backup_folder=None, replace=(), progress=None, fast_start=True, trash_replaced=False, embed=True, strip=False):
    """Write one file. `replace` holds the existing files at the destination the user agreed to replace, which go to
    the trash with `trash_replaced` and are otherwise deleted for good. `progress` is called with (bytes copied, size)
    while the video is copied to another drive."""
    if sidecar_kind(item.path):
        return apply_sidecar(item, subtitle_options, destination, layout, replace, progress, trash_replaced)
    # Undo puts back only the tags applying writes: none at all when they stay out of the video.
    removing = not embed and stripping(item, strip)
    tags_written = removing or (embed and (item.path.suffix.lower() not in MKV_SUFFIXES or mkv_tags_writable()))
    original = {"path": str(item.path), "tags": dict(item.existing) if tags_written else None, "had_artwork": item.existing_artwork,
                "artwork": item.existing_artwork_data}
    if original["tags"] is not None:
        if item.path.suffix.lower() in MKV_SUFFIXES:
            original["tags"]["credits_snapshot"] = True
            if removing:
                # Every global tag the file has, so Undo puts back ones MediaFlo doesn't know too.
                original["tags"]["raw_tags"] = embedded_global_tags(item.path)
        elif item.movie_info_tag is not None:
            original["tags"]["movie_info_tag"] = item.movie_info_tag
        # Undo puts back plugin fields by these names even if the plugin is later removed.
        if fields := custom_fields.registered():
            original["tags"]["custom_fields"] = custom_fields.snapshot(fields)
    plan = approved_plan(plan_apply(item, sidecar, subtitles, subtitle_options, peers, destination, layout, replace=bool(replace),
                                    fast_start=fast_start, embed=embed, strip=strip), replace)
    plan.trash = trash_replaced
    created_before = {str(path): path.exists() for path in (plan.sidecar_path, plan.target.with_suffix(".nfo")) if path}
    replaced = []
    if plan.sidecar_path and plan.sidecar_path.is_file():
        replaced = [{"path": str(plan.sidecar_path), "data": plan.sidecar_path.read_bytes()}]
    staged = stage_apply(item, plan, backup_folder, progress)
    try:
        commit_apply(item, plan, staged, progress)
    except Exception:
        discard_staged(staged)
        raise
    warnings = finish_apply(item, plan, staged, nfo)
    renames = [(str(original["path"]), str(plan.target))] if plan.same is False else []
    renames += [(str(old), str(new)) for old, new in plan.subtitle_moves]
    created = [str(path) for path in (plan.sidecar_path, plan.target.with_suffix(".nfo"))
               if path and not created_before[str(path)] and path.exists()]
    item.undo_log = {"original": original["path"], "current": str(item.path), "renames": renames, "created": created,
                     "replaced": replaced, "deleted": [str(path) for path in plan.replaces], "tags": original["tags"],
                     "had_artwork": original["had_artwork"], "artwork": original["artwork"]}
    return warnings


def apply_sidecar(item, subtitle_options=None, destination=None, layout=None, replace=(), progress=None, trash_replaced=False):
    """Rename or move a subtitle or image in the list as a file of its own. It has no tags or artwork to write."""
    original = item.path
    plan = approved_plan(plan_sidecar(item, subtitle_options, destination, layout, bool(replace)), replace)
    plan.trash = trash_replaced
    if not plan.same:
        plan.target.parent.mkdir(parents=True, exist_ok=True)
        delete_replaced(plan.target, plan)
        move_file(original, plan.target, progress)
    item.path = plan.target
    item.status = "Done"
    item.selected = False
    item.undo_log = {"original": str(original), "current": str(item.path), "renames": [(str(original), str(plan.target))] if not plan.same else [],
                     "created": [], "replaced": [], "deleted": [str(path) for path in plan.replaces], "tags": None,
                     "had_artwork": False, "artwork": None}
    return []

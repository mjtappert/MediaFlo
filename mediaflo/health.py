"""Looks over the videos in the list for problems that can be fixed without re-encoding: MP4s that are not fast
start, audio tracks with no language, no default audio track or more than one, and files that look like copies of
each other."""

from .audio_tracks import audio_tracks
from .i18n import tr

# The kinds of problem, each with how it is fixed: "faststart" by Make fast start, "languages" in Audio languages,
# "default" by making one audio track the default in place, and "duplicate" by selecting the files to look at.
ISSUES = {
    "faststart": "Not fast start",
    "languages": "Audio with no language",
    "default": "No single default audio track",
    "duplicate": "Looks like a duplicate",
}

# Two-letter codes, as subtitle names use, and ISO 639-2 terminology codes, as the bibliographic codes tracks get.
BIBLIOGRAPHIC = {
    "en": "eng", "fr": "fre", "de": "ger", "es": "spa", "it": "ita", "pt": "por", "nl": "dut", "ja": "jpn", "ko": "kor",
    "zh": "chi", "ru": "rus", "sv": "swe", "da": "dan", "no": "nor", "fi": "fin", "pl": "pol", "cs": "cze", "hu": "hun",
    "el": "gre", "tr": "tur", "he": "heb", "ar": "ara", "hi": "hin", "th": "tha", "uk": "ukr", "fra": "fre", "deu": "ger",
    "nld": "dut", "zho": "chi", "ces": "cze", "ell": "gre", "fas": "per", "slk": "slo", "isl": "ice", "ron": "rum",
}


def bibliographic(code):
    """A language code as audio tracks store it, such as eng for en, or "" when it is not a language code."""
    code = (code or "").strip().lower()
    code = BIBLIOGRAPHIC.get(code, code)
    return code if len(code) == 3 and code.isascii() and code.isalpha() else ""


def subtitle_suggestion(languages):
    """The language to offer for audio tracks of unknown language, from the languages of a file's subtitles: the one
    language they all share, or "" when there are none or they differ."""
    codes = {bibliographic(language) for language in languages} - {""}
    return codes.pop() if len(codes) == 1 else ""


def default_fix(tracks):
    """{stream index: {"default": value}} that leaves exactly one default audio track: the first default one, or
    the first track when none is. Empty when that is already so."""
    if not tracks:
        return {}
    keep = next((track["index"] for track in tracks if track["default"]), tracks[0]["index"])
    return {track["index"]: {"default": track["index"] == keep} for track in tracks if track["default"] != (track["index"] == keep)}


def file_issues(data, fast_start):
    """[(kind, details)] for one video from its probe data and whether it is fast start (None when that does not
    apply, as for an MKV)."""
    issues = []
    if fast_start is False:
        issues.append(("faststart", tr("Its index is at the end, so it cannot play until it has downloaded.")))
    tracks = audio_tracks(data)
    unknown = sum(not track["language"] for track in tracks)
    if unknown:
        issues.append(("languages", tr("{v0} of its {v1} audio tracks have no language.").format(v0=unknown, v1=len(tracks))))
    defaults = sum(track["default"] for track in tracks)
    if tracks and defaults != 1:
        issues.append(("default", tr("None of its audio tracks is the default.") if not defaults
                       else tr("{v0} of its audio tracks are marked default.").format(v0=defaults)))
    return issues


def duplicates(files):
    """Groups of positions in `files`, a list of (size, duration in whole seconds, proposed name), that look like the
    same video: the same size and length, or the same length and proposed name. An empty value never matches."""
    groups = {}
    for position, (size, duration, name) in enumerate(files):
        if size and duration:
            groups.setdefault(("size", size, duration), []).append(position)
        if name and duration:
            groups.setdefault(("name", name.casefold(), duration), []).append(position)
    found, seen = [], set()
    for members in groups.values():
        key = tuple(members)
        if len(members) > 1 and key not in seen:
            seen.add(key)
            found.append(members)
    return found

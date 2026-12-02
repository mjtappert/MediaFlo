"""Functions and constants the main window and its parts share."""

from pathlib import Path
from PySide6.QtGui import QColor, QPixmap
from .i18n import plural, tr
from .core import (CONFIDENCE_ORDER, SUBTITLE_FLAGS, SOURCE_NAMES, find_candidates, sidecar_kind, subtitle_concern,
                   subtitle_link_concern)
from .providers import make_client


# The review tabs are narrower than Settings, so their labels take less room.
INSPECTOR_LABEL_WIDTH = 92


def match_url(item):
    """The page for a file's match on its source's website, or "" when there is none."""
    if not item.matched or item.tmdb_id in (None, ""):
        return ""
    source = item.match_source or "tmdb"
    if source == "tmdb":
        return f"https://www.themoviedb.org/{'tv' if item.kind == 'tv' else 'movie'}/{item.tmdb_id}"
    if source == "tvdb":
        return f"https://thetvdb.com/dereferrer/{'series' if item.kind == 'tv' else 'movie'}/{item.tmdb_id}"
    if source == "tvmaze":
        return f"https://www.tvmaze.com/shows/{item.tmdb_id}"
    return ""


CONFIDENCE_TEXT = {"exact": "exact title", "close": "similar title", "weak": "different title"}
STATUS_COLORS = {"✓": "#2e9d5b", "⚠": "#c98a1b", "✗": "#d64541"}
LOW_CONFIDENCE = {"close", "weak"}
SUBTITLE_CONCERN_COLORS = {"yellow": QColor(242, 194, 48, 120), "orange": QColor(232, 135, 30, 120), "red": QColor(214, 69, 65, 120)}
LOW_CONFIDENCE_BACKGROUND = QColor(201, 138, 27, 38)


def display_status(status):
    """Status values are stored in English; only the text shown to the user is translated."""
    glyph = ""
    if status.startswith("Done with warning") or status.startswith("Check match"):
        glyph = "⚠ "
    elif status == "Done":
        glyph = "✓ "
    elif status.startswith(("Failed", "Match failed")):
        glyph = "✗ "
    return glyph + tr(status)


def queue_state(item, entries):
    """(group, level, text) for a file's status pill. The group is the filter it is counted under."""
    status = item.status
    if status == "Done":
        return "done", "ready", tr("Done")
    if status.startswith("Done with warning"):
        return "done", "orange", tr("Done, with warnings")
    if status.startswith("Failed"):
        return "attention", "red", tr("Failed")
    if status.startswith("Match failed"):
        return "attention", "red", tr("Match failed")
    if status.startswith("Search again"):
        return "match", "yellow", tr("Search again")
    if not item.matched:
        return "match", "muted", tr("No match found") if status == "No matches found" else tr("Needs a match")
    if any(entry.blocking for entry in entries):
        return "attention", "red", tr("Needs attention")
    if status.startswith("Check match") or item.match_confidence in LOW_CONFIDENCE:
        return "check", "orange", tr("Check match")
    return "ready", "ready", tr("Ready")


def subtitle_pill(entries):
    """(level, text) for a file's Subtitles cell."""
    if not entries:
        return "muted", tr("None")
    blocked = sum(entry.blocking for entry in entries)
    if blocked:
        return "red", tr("{v0} · {v1} to fix").format(v0=len(entries), v1=blocked)
    concern = subtitle_concern(entries)
    if concern:
        return concern, tr("{v0} · check").format(v0=len(entries))
    return "ready", plural(len(entries), "{v0} subtitle", "{v0} subtitles").format(v0=len(entries))


def sidecar_pill(item, entries):
    """(level, text) for the Subtitles cell of a subtitle or image listed on its own: what it is, and for a
    subtitle, the language its name will end with."""
    if sidecar_kind(item.path) == "image":
        return "muted", tr("Image file")
    if not entries or entries[0].blocking:
        return "red", tr("This subtitle · set its language")
    entry = entries[0]
    code = entry.language + (" SDH" if entry.captions else "") + (" forced" if entry.forced else "")
    return subtitle_concern(entries) or "ready", tr("This subtitle · {v0}").format(v0=code)


QUEUE_FILTERS = (("all", "All"), ("match", "Needs a match"), ("check", "Check"), ("attention", "Needs attention"),
                 ("ready", "Ready"), ("done", "Done"))


def use_candidate_identity(item, candidate):
    if candidate.inferred:
        item.query, _, item.season, item.episode = candidate.inferred
        item.kind = "tv"


def make_clients(keys, languages=("en", "en", "US")):
    return {source: make_client(source, key, *languages) for source, key in keys.items()}


def gather_candidates(clients, item, match_by_title=False):
    """Search every source for one file. Returns (item, candidates best first, error text if nothing was found)."""
    candidates, errors = [], []
    for index, (source, client) in enumerate(clients.items()):
        try:
            candidates += [(index, candidate) for candidate in find_candidates(client, item, match_by_title)]
        except Exception as error:
            errors.append(tr("{v0}: {v1}").format(v0=SOURCE_NAMES[source], v1=client.redact(error)))
    candidates.sort(key=lambda pair: (CONFIDENCE_ORDER[pair[1].confidence], pair[0]))
    ordered = [candidate for _, candidate in candidates]
    return item, ordered, "" if ordered else "; ".join(errors)


def read_image_file(filename):
    """(bytes, "jpeg" or "png") for a local image. Raises ValueError for anything else or anything over 20 MB."""
    with open(filename, "rb") as image:
        data = image.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise ValueError(tr("Artwork exceeds the 20 MB limit."))
    image_type = "jpeg" if data.startswith(b"\xff\xd8\xff") else "png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ""
    if not image_type or not QPixmap().loadFromData(data):
        raise ValueError(tr("Choose a valid JPEG or PNG image."))
    return data, image_type


def subtitle_problem_lines(entries):
    """One line per problem with linked subtitles, for tooltips: how each was linked and what its contents show."""
    lines = []
    for entry in entries:
        link = subtitle_link_concern(entry)
        if link == "orange":
            lines.append(tr("{v0}: linked by episode number only").format(v0=entry.path.name))
        elif link:
            lines.append(tr("{v0}: {v1}").format(v0=entry.path.name, v1=tr(entry.message)))
        lines.extend(tr("{v0}: {v1}").format(v0=entry.path.name, v1=message) for _, message in entry.issues)
    return lines


def subtitle_kind(entry):
    """How a subtitle's name was read: its language, or the words where the language would be when they are not
    one, and whether it is marked CC/SDH."""
    return entry.detected_language or entry.qualifiers, entry.detected_captions, entry.detected_forced


def linked_subtitle_labels(entries):
    """Language labels for the subtitle files linked to a video, such as "en" or "en SDH"."""
    labels = []
    for entry in entries:
        if entry.ambiguous:
            continue
        if entry.destination is None:
            code = tr("unidentified")
        else:
            tokens = Path(entry.destination.name).stem.split(".")
            flags = []
            while len(tokens) > 1 and tokens[-1].casefold() in SUBTITLE_FLAGS:
                flags.insert(0, tokens.pop().casefold())
            code = tokens[-1] + (" SDH" if {"cc", "sdh"} & set(flags) else "") + (" forced" if "forced" in flags else "")
        labels.append(code)
    return labels

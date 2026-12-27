"""Functions and constants the main window and its parts share."""

import html
from pathlib import Path
from urllib.parse import urlencode
from PySide6.QtGui import QColor, QPixmap
from .i18n import plural, tr
from .core import CAPTION_FLAGS, SUBTITLE_FLAGS, sidecar_kind, subtitle_concern, subtitle_link_concern
from .inplace import fast_start
from .source_logos import title_url
# Kept here as well, for the parts of the window that import them from this module.
from .matching import gather_candidates, make_clients, use_candidate_identity  # noqa: F401


# The review tabs are narrower than Settings, so their labels take less room.
INSPECTOR_LABEL_WIDTH = 92


def match_url(item):
    """The page for a file's match on its source's website, or "" when there is none."""
    if not item.matched:
        return ""
    return title_url(item.match_source or "tmdb", item.kind, item.tmdb_id)


def posterdb_url(item):
    """ThePosterDB's public title search for a file's show or movie, or its home page when there is no title.
    Its search by TMDB or TVDB ID needs an account, so the title is used."""
    if item is None or not item.matched:
        return "https://theposterdb.com/"
    name = item.values.get("series" if item.kind == "tv" else "title", "").strip()
    if not name:
        return "https://theposterdb.com/"
    section = "shows" if item.kind == "tv" else "movies"
    return f"https://theposterdb.com/search?{urlencode({'term': name, 'section': section})}"


CONFIDENCE_TEXT = {"exact": "exact title", "close": "similar title", "weak": "different title"}

# Settings pages that text elsewhere can link to, as `settings:<key>`, with the titles shown in Settings.
SETTINGS_PAGES = {"general": "General", "file_list": "File queue", "metadata": "Matching & metadata", "filenames": "Filenames",
                  "output": "Saving files", "subtitles": "Subtitles", "artwork": "Artwork", "automation": "Automation", "flow": "AutomationFlo",
                  "remote": "Remote access", "undo": "Undo history", "plugins": "Plugins", "shortcuts": "Keyboard shortcuts", "about": "About"}


def settings_link_html(text, color=""):
    """`text` as rich text, with each "Settings → Page" in it a `settings:<key>` link that opens that page.
    Returns "" when the text names no Settings page, so plain text can be shown as it is."""
    escaped = html.escape(text, quote=False)
    style = f' style="color:{color}"' if color else ""
    found = False
    # Longest first, so a page whose title starts another's is not matched by the shorter one.
    for key, title in sorted(SETTINGS_PAGES.items(), key=lambda entry: -len(tr(entry[1]))):
        phrase = html.escape(f"{tr('Settings')} → {tr(title)}", quote=False)
        if phrase in escaped:
            escaped = escaped.replace(phrase, f'<a href="settings:{key}"{style}>{phrase}</a>')
            found = True
    return escaped if found else ""


def settings_page(link):
    """The Settings page key in a `settings:<key>` link, or "" for any other link."""
    scheme, _, key = str(link).partition(":")
    return key if scheme == "settings" and key in SETTINGS_PAGES else ""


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


def queue_state(item, entries, change=""):
    """(group, level, text) for a file's status pill. The group is the filter it is counted under. `change` is
    core.pending_change() for the file: "none" when applying would change nothing, "tags" when only its tags."""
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
    if not sidecar_kind(item.path) and item.media == {}:
        return "check", "orange", tr("Video details unreadable")
    if status.startswith("Check match") or item.match_confidence in LOW_CONFIDENCE:
        return "check", "orange", tr("Check match")
    if change == "none":
        return "correct", "muted", tr("Already correct")
    if change == "tags":
        return "ready", "ready", tr("Tags only")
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


QUEUE_FILTERS = (("all", "All"), ("review", "Needs review"), ("match", "Needs a match"), ("check", "Check"), ("attention", "Needs attention"),
                 ("ready", "Ready"), ("correct", "Already correct"), ("done", "Done"))


def review_issues(item, entries):
    """The review tabs and reason for each issue that needs a user's attention."""
    issues = []
    is_sidecar = sidecar_kind(item.path)
    if item.matched and (item.status.startswith("Check match") or item.match_confidence in LOW_CONFIDENCE):
        reason = "Review episode order" if "episode order" in item.status else "Check the matched title"
        issues.append(("match", 0, tr(reason)))
    if any(entry.blocking for entry in entries):
        issues.append(("subtitles", 3, tr("Check subtitle links and languages")))
    if not is_sidecar and item.media == {}:
        issues.append(("details", 0, tr("Video details could not be read")))
    return issues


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
            code = tokens[-1] + (" SDH" if CAPTION_FLAGS & set(flags) else "") + (" forced" if "forced" in flags else "")
        labels.append(code)
    return labels


def fast_start_state(item, keep):
    """How an MP4 will be laid out once applied, as (level, label, explanation), or None for other files. Before
    applying, a file that is not fast start becomes so when Keep MP4s fast start is on; once applied, it is what the
    file now is."""
    state = fast_start(item.path)
    if state is None:
        return None
    if state:
        return ("ready", tr("Fast start"), tr("Fast start: its index comes before the video, so it plays while it downloads or streams."))
    if keep and item.status not in {"Done", "Done with warning"}:
        return ("rename", tr("Becomes fast start"),
                tr("Not fast start yet: applying writes it again with its index first, so it plays while it downloads or streams."))
    return ("orange", tr("Not fast start"),
            tr("Not fast start: its index is at the end, so it has to download completely before it plays. "
               "Turn on Keep MP4s fast start in Settings → Saving files to fix it when applying."))


def match_banner(item):
    """What the Match tab's banner says about a file: (level, headline, details)."""
    from .core import SOURCE_NAMES

    source = SOURCE_NAMES.get(item.match_source, "")
    if item.status.startswith("Match failed: "):
        return "red", tr("The last match did not work"), tr(item.status)
    if not item.matched:
        return "muted", tr("Not matched yet"), tr("Use Match selected above, or change the search below.")
    if item.match_confidence in LOW_CONFIDENCE or item.status.startswith("Check match"):
        headline = tr("Check this match · score {v0}").format(v0=item.match_score) if item.match_score else tr("Check this match")
        return "orange", headline, tr("The title from {v0} differs from the filename. Make sure it is the right one.").format(
            v0=source or tr("the source"))
    confidence = tr(CONFIDENCE_TEXT.get(item.match_confidence, "checked"))
    headline = tr("Matched to {v0} · {v1}").format(v0=source or tr("the source"), v1=confidence)
    if item.match_score:
        headline = tr("{v0} · score {v1}").format(v0=headline, v1=item.match_score)
    return "ready", headline, ""


def match_card(item):
    """The Match tab's card for a matched file: {"title", "meta", "overview"}."""
    values = item.values
    if item.kind == "tv":
        year = values.get("series_year", "")
        title = values.get("series", "") + (f" · {year}" if year else "")
        parts = [f"S{item.season:02d}E{item.episode:02d}", values.get("title", ""), values.get("date", "")]
    else:
        title = values.get("title", "") + (f" · {values.get('date', '')[:4]}" if values.get("date") else "")
        parts = [values.get("date", ""), values.get("genre", "")]
    overview = values.get("description", "")
    return {"title": title, "meta": " · ".join(part for part in parts if part),
            "overview": overview if len(overview) <= 320 else overview[:317].rsplit(" ", 1)[0] + "…"}

"""A file in the list, as MediaFlo Remote shows it before applying (see ui_remote.py): what it is matched to, what
applying will change, its metadata, artwork, and subtitles, and the results of searching for another match.

Everything here is read from the window's own state on the main thread, as the inspector reads it, so another computer
sees what this one would show."""

import base64
import hashlib
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

from . import appsettings
from .core import FIELDS, SOURCE_NAMES, change_summary, plan_apply, sidecar_kind, subtitle_entries
from .i18n import plural, tr
from .subtitle_cards import content_level
from .ui_helpers import match_banner, match_card, match_url

# Artwork is sent small: enough to recognize a poster on a phone, a few tens of kilobytes.
THUMBNAIL = 360
LEVELS = {"replace": "red", "warning": "orange", "server_art_replace": "orange", "strip": "orange", "strip_skipped": "orange"}


def thumbnail(data, size=THUMBNAIL):
    """Image bytes as a small JPEG data URI, or "" when they are not an image."""
    image = QImage.fromData(data) if data else QImage()
    if image.isNull():
        return ""
    if max(image.width(), image.height()) > size:
        image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if image.hasAlphaChannel():
        image = image.convertToFormat(QImage.Format.Format_RGB32)
    raw = QByteArray()
    buffer = QBuffer(raw)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPEG", 82)
    return "data:image/jpeg;base64," + base64.b64encode(bytes(raw.data())).decode("ascii")


def thumbnail_url(option):
    """Where another computer can load a small picture of an artwork option itself, or "": TMDB's image server for
    TMDB's images, and the image itself for sources that give whole addresses."""
    path = str(option.get("file_path") or "")
    if path.startswith("http://"):
        # Phones load only https images; the image servers the sources use answer on both.
        return "https://" + path[len("http://"):]
    if path.startswith("https://"):
        return path
    if option.get("source") == "tmdb" and path.startswith("/"):
        return "https://image.tmdb.org/t/p/w342" + path
    return ""


def planned(window, item):
    """(new path or None, the steps applying would take as [{"kind", "text", "level"}], a problem or "")."""
    destination, layout = window.output_location()
    peers = [replace(peer, values=peer.values.copy()) for peer in window.items]
    nfo = appsettings.writes_nfo(window.settings)
    try:
        plan = plan_apply(item, window.sidecar.isChecked(), window.subtitles.isChecked(), window.subtitle_options(), peers,
                          destination, layout, {}, replace=True, fast_start=appsettings.keep_fast_start(window.settings),
                          embed=appsettings.embeds(window.settings),
                          strip=appsettings.strips_embedded(window.settings))
        plan.trash = appsettings.trash_replaced(window.settings)
        steps = window.planned_steps(item, plan, layout, nfo, appsettings.poster_kinds(window.settings),
                                     appsettings.art_kinds(window.settings))
    except (OSError, ValueError) as error:
        return None, [], str(error)
    return plan.target, steps, ""


def subtitles(window, item):
    """The subtitles linked to `item`, named for the name it will get, as its Subtitles tab shows them."""
    if sidecar_kind(item.path):
        return []
    try:
        return subtitle_entries(item, item.filename or item.path.name, window.subtitle_options(), window.items)
    except OSError:
        return []


def subtitle_rows(entries):
    rows = []
    for entry in entries:
        rows.append({"path": str(entry.path), "name": entry.path.name,
                     "newName": entry.destination.name if entry.destination else "",
                     "language": entry.language, "captions": entry.captions, "forced": entry.forced,
                     "guessed": list(entry.guessed), "message": entry.message, "blocking": entry.blocking,
                     "level": "red" if entry.blocking else content_level(entry) or "ready",
                     "issues": [{"level": level, "text": text} for level, text in entry.issues]})
    return rows


def fields(item):
    """The metadata MediaFlo will write, for the fields that have something: [{"key", "label", "value", "existing",
    "changed", "locked"}]."""
    shown = []
    for name, (label, _atom) in FIELDS.items():
        value, existing = item.values.get(name, "").strip(), item.existing.get(name, "").strip()
        if not value and not existing:
            continue
        shown.append({"key": name, "label": tr(label), "value": value, "existing": existing,
                      "changed": bool(value) and value != existing and name not in item.locks, "locked": name in item.locks})
    return shown


# The small copies of artwork already made, by the artwork's SHA-1, so a file looked at every second is not scaled and
# compressed again each time; the newest few are kept.
_THUMBNAILS = {}
THUMBNAILS_KEPT = 48


def artwork_thumbnail(data):
    """(key, small JPEG data URI) for artwork bytes: the key names the image, so a device can say it already has it."""
    if not data:
        return "", ""
    key = hashlib.sha1(data).hexdigest()
    image = _THUMBNAILS.pop(key, None)
    if image is None:
        image = thumbnail(data)
    _THUMBNAILS[key] = image
    while len(_THUMBNAILS) > THUMBNAILS_KEPT:
        _THUMBNAILS.pop(next(iter(_THUMBNAILS)))
    return key, image


def artwork(item):
    """The artwork that applying leaves embedded, and where it comes from."""
    if item.lock_artwork or item.artwork_choice == "keep":
        data, what = item.existing_artwork_data, "existing"
    elif item.artwork_choice == "remove":
        data, what = None, "none"
    else:
        data, what = item.artwork, "new" if item.artwork else ("existing" if item.existing_artwork else "none")
        data = data or item.existing_artwork_data
    return {"choice": item.artwork_choice, "locked": item.lock_artwork, "shows": what, "source": item.artwork_source,
            "hasExisting": bool(item.existing_artwork), "hasNew": bool(item.artwork), **dict(zip(("imageKey", "image"), artwork_thumbnail(data)))}


def server_art(window, item):
    """The Save switches of the Artwork tab for `item`: the show and season posters for TV, and the other kinds media
    servers use, each with whether it is saved when files are applied and where it goes. These are Settings → Artwork's
    choices, so they are the same for every file. [] for a file that is not matched, or a subtitle or image."""
    from .appsettings import art_kinds, art_names, art_naming, poster_kinds
    from .artwork import ART, ART_KINDS, art_place, naming_title

    if not item.matched or item.kind not in ("tv", "movie") or item.tmdb_id is None or sidecar_kind(item.path):
        return []
    posters, kinds, names = poster_kinds(window.settings), art_kinds(window.settings), art_names(window.settings)
    try:
        target, layout = window.planned_target(item)
    except (OSError, ValueError):
        target, layout = None, None
    keys = (["show", "season"] if item.kind == "tv" else []) + [kind.key for kind in ART_KINDS]
    shown = []
    for key in keys:
        if key in ("show", "season"):
            name = tr("Show poster") if key == "show" else tr("Season {v0} poster").format(v0=item.season)
            servers, on, purpose, extension = naming_title(art_naming(window.settings)), key in posters, "", "jpg"
        else:
            kind = ART[key]
            name, servers, on, purpose, extension = kind.name, kind.servers, key in kinds, kind.purpose, "png" if key == "logo" else "jpg"
        try:
            place = art_place(target, layout, key, names) if target is not None else None
        except (OSError, ValueError):
            place = None
        shown.append({"key": key, "name": name, "on": on, "servers": servers, "purpose": purpose,
                      "where": f"{place[0].name}/{place[1]}.{extension}" if place else ""})
    return shown


def diff_line(details):
    """What applying the file does, in one line for the top of its page: "Applying: renames · moves · writes 4 tags ·
    saves 2 server images"; "" when it would not change anything or cannot be applied."""
    if details.get("problem") or not details.get("matched"):
        return ""
    parts = []
    target = Path(details["target"]) if details.get("target") else None
    if target is not None and target.name != details.get("name"):
        parts.append(tr("renames"))
    if target is not None and str(target.parent) != details.get("folder"):
        parts.append(tr("moves"))
    changed = sum(bool(field.get("changed")) for field in details.get("fields") or [])
    if changed:
        parts.append(plural(changed, "writes {v0} tag", "writes {v0} tags").format(v0=changed))
    art = details.get("artwork") or {}
    choice = "keep" if art.get("locked") else art.get("choice", "auto")
    if choice == "remove":
        parts.append(tr("removes the artwork"))
    elif choice in ("auto", "custom") and art.get("source"):
        parts.append(tr("embeds artwork"))
    images = sum(bool(kind.get("on")) for kind in details.get("serverArt") or [])
    if images:
        parts.append(plural(images, "saves {v0} server image", "saves {v0} server images").format(v0=images))
    subtitles = len(details.get("subtitles") or [])
    if subtitles:
        parts.append(plural(subtitles, "moves {v0} subtitle", "moves {v0} subtitles").format(v0=subtitles))
    return tr("Applying: {v0}").format(v0=" · ".join(parts)) if parts else ""


def summaries(details):
    """What each card on MediaFlo Remote's file page says while folded, the same on the phone and in the window."""
    fields = details.get("fields") or []
    changed = sum(bool(field.get("changed")) for field in fields)
    art = details.get("artwork") or {}
    chosen = "keep" if art.get("locked") else art.get("choice", "auto")
    labels = {"auto": tr("The match's"), "custom": tr("The one you chose"), "keep": tr("The file's own"), "remove": tr("None")}
    subtitles = len(details.get("subtitles") or [])
    kinds = details.get("serverArt") or []
    return {
        "diff": diff_line(details),
        "match": (details.get("banner") or {}).get("headline", ""),
        "changes": details.get("problem") or details.get("summary", ""),
        "name": details.get("newName", ""),
        "metadata": tr("{v0} of {v1} fields change").format(v0=changed, v1=len(fields)) if changed else tr("No field changes"),
        "artwork": " · ".join(part for part in (labels.get(chosen, ""), art.get("source", "")) if part),
        "subtitles": plural(subtitles, "{v0} subtitle", "{v0} subtitles").format(v0=subtitles) if subtitles else tr("None"),
        "serverArt": tr("{v0} of {v1} saved").format(v0=sum(bool(kind.get("on")) for kind in kinds), v1=len(kinds)),
    }


def details(window, item, search=None):
    """Everything MediaFlo Remote shows for one file before applying."""
    group, level, state = window.status_state(item, window.subtitle_cache.get(id(item), []))
    entries = subtitles(window, item)
    banner_level, headline, banner_details = match_banner(item)
    target, steps, problem = planned(window, item)
    return {
        "id": str(item.path), "name": item.path.name, "folder": str(item.path.parent), "kind": item.kind,
        "query": item.query, "season": item.season, "episode": item.episode, "sidecar": sidecar_kind(item.path) or "",
        "status": state, "level": level, "locked": window.jobs.locked(item), "editable": not window.jobs.locked(item),
        "matched": item.matched, "score": item.match_score, "confidence": item.match_confidence,
        "source": SOURCE_NAMES.get(item.match_source, ""), "sourceKey": item.match_source, "sourceId": item.tmdb_id or 0,
        "link": match_url(item) if item.matched else "",
        "episodeOrder": item.episode_order_name if item.matched and item.kind == "tv" and item.episode_order else "",
        "banner": {"level": banner_level, "headline": headline, "details": banner_details},
        "card": match_card(item) if item.matched else None,
        "newName": item.filename or item.path.name, "target": str(target) if target else "", "problem": problem,
        "steps": [{"kind": kind, "text": text, "level": LEVELS.get(kind, "")} for kind, text, _ in steps],
        "summary": change_summary(steps) if steps else "",
        "fields": fields(item), "artwork": artwork(item), "subtitles": subtitle_rows(entries), "serverArt": server_art(window, item),
        "search": search or {"running": False, "error": "", "results": []},
    }

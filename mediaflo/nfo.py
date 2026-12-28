"""Kodi style .nfo files, which Kodi, Plex, Jellyfin, and Emby read, written beside a video when the option is on."""

import os
import xml.etree.ElementTree as ET
from pathlib import Path

from . import custom_fields
from .credits import split_names
from .i18n import tr


def _text(parent, tag, value):
    if value:
        ET.SubElement(parent, tag).text = str(value)


def _common(root, item):
    values = item.values
    _text(root, "plot", values.get("description"))
    for genre in (values.get("genre") or "").split(","):
        _text(root, "genre", genre.strip())
    def effective_value(field):
        reviewed = "" if field in item.locks else (values.get(field) or "").strip()
        return reviewed or item.existing.get(field, "")

    studios = split_names(effective_value("studio"))
    for studio in studios or [effective_value("network")]:
        _text(root, "studio", studio)
    for field, tag in (("directors", "director"), ("producers", "producer")):
        for name in split_names(effective_value(field)):
            _text(root, tag, name)
    for name in split_names(effective_value("cast")):
        _text(ET.SubElement(root, "actor"), "name", name)
    _text(root, "mpaa", effective_value("content_rating"))
    if score := effective_value("viewer_score"):
        ratings = ET.SubElement(root, "ratings")
        rating = ET.SubElement(ratings, "rating", name="viewer", max="10", default="true")
        _text(rating, "value", score)
    if item.tmdb_id:
        unique = ET.SubElement(root, "uniqueid", type=custom_fields.unique_id(item.match_source or "tmdb"), default="true")
        unique.text = str(item.tmdb_id)
    for key, field in custom_fields.registered().items():
        if key not in item.locks:
            _text(root, field.nfo, effective_value(key).strip())


def movie_nfo(item):
    root = ET.Element("movie")
    _text(root, "title", item.values.get("title"))
    _text(root, "year", (item.values.get("date") or "")[:4])
    _text(root, "premiered", item.values.get("date"))
    _common(root, item)
    return root


def episode_nfo(item):
    root = ET.Element("episodedetails")
    _text(root, "title", item.values.get("title"))
    _text(root, "showtitle", item.values.get("series"))
    _text(root, "season", item.season)
    _text(root, "episode", item.episode)
    _text(root, "aired", item.values.get("date"))
    _common(root, item)
    return root


def build_nfo(item):
    root = episode_nfo(item) if item.kind == "tv" else movie_nfo(item)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode", xml_declaration=False)


def write_nfo(item, target):
    """Write target's .nfo beside it. An existing .nfo is never replaced; returns any warnings."""
    path = Path(target).with_suffix(".nfo")
    if path.exists() or path.is_symlink():
        return [tr("The NFO file already exists, so it was left unchanged: {v0}").format(v0=path.name)]
    temp = path.with_name(f".mediaflo-{path.name}")
    try:
        temp.write_text('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + build_nfo(item) + "\n", encoding="utf-8")
        os.replace(temp, path)
    except OSError as error:
        temp.unlink(missing_ok=True)
        return [tr("The NFO file could not be written: {v0}: {v1}").format(v0=path.name, v1=error)]
    return []

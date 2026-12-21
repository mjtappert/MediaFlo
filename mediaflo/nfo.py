"""Kodi, Plex, and Jellyfin .nfo files, written beside a video when the option is on."""

import os
import xml.etree.ElementTree as ET
from pathlib import Path

from .i18n import tr


def _text(parent, tag, value):
    if value:
        ET.SubElement(parent, tag).text = str(value)


def _common(root, item):
    values = item.values
    _text(root, "plot", values.get("description"))
    for genre in (values.get("genre") or "").split(","):
        _text(root, "genre", genre.strip())
    _text(root, "studio", values.get("network"))
    _text(root, "mpaa", values.get("content_rating"))
    if item.tmdb_id:
        unique = ET.SubElement(root, "uniqueid", type=item.match_source or "tmdb", default="true")
        unique.text = str(item.tmdb_id)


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

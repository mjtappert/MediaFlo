"""Reads and writes Matroska (MKV) tags with MKVToolNix, which edits a file's metadata without remuxing it.

Tags are read with FFprobe. Writing needs mkvpropedit, and reading embedded cover art needs mkvextract; both come with
MKVToolNix. Tag names follow the ones FFmpeg uses when it converts an MP4 to MKV, so the two formats round-trip.
"""

import os
import platform
import re
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import custom_fields
from .i18n import tr
from .tools import find_installed
from .properties import probe_media

MKV_SUFFIXES = {".mkv"}
MKV_TAGS = {"title": "TITLE", "date": "DATE_RELEASED", "description": "DESCRIPTION", "genre": "GENRE", "series": "SHOW",
            "season": "SEASON_NUMBER", "episode": "EPISODE_SORT", "episode_id": "EPISODE_ID", "network": "NETWORK",
            "album": "ALBUM", "artist": "ARTIST", "comment": "COMMENT", "content_rating": "LAW_RATING",
            "directors": "DIRECTOR", "producers": "PRODUCER", "cast": "ACTOR", "studio": "PRODUCTION_STUDIO",
            "viewer_score": "VIEWER_SCORE"}
READ_ALIASES = {"DATE": "date", "SUMMARY": "description", "SYNOPSIS": "description"}
IMAGE_TYPES = {"jpeg": ("cover.jpg", "image/jpeg"), "png": ("cover.png", "image/png")}


def tool(name):
    """The path to an MKVToolNix program, or None if it is not installed."""
    found = find_installed(name)
    if found:
        return found
    if platform.system() == "Windows":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            candidate = Path(base) / "MKVToolNix" / f"{name}.exe"
            if base and candidate.is_file():
                return str(candidate)
    if platform.system() == "Darwin":
        # The MKVToolNix app keeps its programs inside it; the newest version wins.
        version = lambda app: [int(number) for number in re.findall(r"\d+", app.name)]
        for app in sorted(Path("/Applications").glob("MKVToolNix*.app"), key=version, reverse=True):
            candidate = app / "Contents" / "MacOS" / name
            if candidate.is_file():
                return str(candidate)
    return None


def run(command):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(tr("MKVToolNix could not run: {v0}").format(v0=error)) from error
    # mkvpropedit exits with 1 for warnings; only 2 and above are errors.
    if result.returncode >= 2:
        raise RuntimeError(tr("MKVToolNix could not change the file: {v0}").format(v0=(result.stdout + result.stderr).strip()[-400:]))
    return result


def cover_attachments(data, any_image=False):
    """(attachment number, file name, MIME type) for each embedded cover image, numbered as mkvextract counts them;
    with `any_image`, every image attachment whatever its name. Fonts and other attachments are never listed.
    FFprobe lists image attachments as video streams marked as attached pictures, and other files as attachments."""
    covers, number = [], 0
    for stream in data.get("streams", []):
        if not isinstance(stream, dict):
            continue
        attached_picture = stream.get("codec_type") == "video" and (stream.get("disposition") or {}).get("attached_pic") \
            and (stream.get("tags") or {}).get("filename")
        if stream.get("codec_type") != "attachment" and not attached_picture:
            continue
        number += 1
        tags = stream.get("tags") or {}
        name, mime = tags.get("filename", ""), tags.get("mimetype", "")
        if mime.startswith("image/") and (any_image or name.lower().startswith("cover")):
            covers.append((number, name, mime))
    return covers


def read_mkv(path):
    """(tags, all global tags, has cover, cover bytes) for an MKV. Cover bytes need mkvextract and are None without it."""
    data = probe_media(path)
    raw = {key: str(value) for key, value in ((data.get("format") or {}).get("tags") or {}).items()}
    names = {tag: field for field, tag in MKV_TAGS.items()}
    values = {}
    for key, value in raw.items():
        field = "title" if key == "title" else names.get(key.upper()) or READ_ALIASES.get(key.upper())
        if field and value and field not in values:
            values[field] = value
    upper = {key.upper(): value for key, value in raw.items()}
    for key, field in custom_fields.registered().items():
        if upper.get(field.mkv):
            values[key] = upper[field.mkv]
    covers = cover_attachments(data)
    cover = None
    extract = tool("mkvextract")
    if covers and extract:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "cover"
            try:
                run([extract, str(path), "attachments", f"{covers[0][0]}:{target}"])
                cover = target.read_bytes() if target.is_file() else None
            except (RuntimeError, OSError):
                cover = None
    return values, raw, bool(covers), cover


def tags_xml(tags):
    """A Matroska global tags file for the given names and values."""
    simple = "".join(f"<Simple><Name>{escape(name)}</Name><String>{escape(value)}</String></Simple>" for name, value in tags.items())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE Tags SYSTEM "matroskatags.dtd">\n'
            f"<Tags><Tag><Targets><TargetTypeValue>50</TargetTypeValue></Targets>{simple}</Tag></Tags>\n")


def merged_tags(raw, values, locks, clear_missing=False, custom=None):
    """The global tags to write: the file's existing tags, with each reviewed, unlocked, non-empty field replaced.
    With `clear_missing`, fields without a value are removed, which puts back a file's earlier tags exactly.
    `custom` is {value key: custom_fields.Field} for plugin fields, by default those the loaded plugins offer."""
    tags = {key: value for key, value in raw.items() if key != "title"}
    names = [(field, name, READ_ALIASES) for field, name in MKV_TAGS.items()]
    names += [(key, field.mkv, {}) for key, field in (custom_fields.registered() if custom is None else custom).items()]
    for field, name, aliases in names:
        value = (values.get(field) or "").strip()
        if field in locks or not (value or clear_missing):
            continue
        for key in [key for key in tags if key.upper() == name or aliases.get(key.upper()) == field]:
            del tags[key]
        if value:
            tags[name] = value
    return tags


def write_mkv(path, values, locks=(), artwork=None, artwork_type="", remove_artwork=False, lock_artwork=False, clear_missing=False,
              custom=None, base=None):
    """Write tags, the segment title, and cover art into an MKV in place with mkvpropedit. `base` is the set of global
    tags to start from instead of the file's own, as when putting back tags that were all removed."""
    executable = tool("mkvpropedit")
    if executable is None:
        raise RuntimeError(tr("MKVToolNix is not installed, so MKV tags cannot be written."))
    data = probe_media(path)
    raw = {key: str(value) for key, value in ((data.get("format") or {}).get("tags") or {}).items()}
    if base is not None:
        raw = {**{key: value for key, value in raw.items() if key == "title"}, **base}
    with tempfile.TemporaryDirectory() as folder:
        xml = Path(folder) / "tags.xml"
        xml.write_text(tags_xml(merged_tags(raw, values, set(locks), clear_missing, custom)), encoding="utf-8")
        command = [executable, str(path), "--tags", f"global:{xml}"]
        title = (values.get("title") or "").strip()
        if title and "title" not in locks:
            command += ["--edit", "info", "--set", f"title={title}"]
        elif clear_missing and "title" not in locks and "title" in raw:
            command += ["--edit", "info", "--delete", "title"]
        if not lock_artwork and (remove_artwork or artwork):
            for _, name, _ in cover_attachments(data):
                command += ["--delete-attachment", f"name:{name}"]
            if artwork and not remove_artwork:
                name, mime = IMAGE_TYPES.get(artwork_type, IMAGE_TYPES["jpeg"])
                image = Path(folder) / name
                image.write_bytes(artwork)
                command += ["--attachment-name", name, "--attachment-mime-type", mime, "--add-attachment", str(image)]
        run(command)


def image_type(data):
    return "png" if data and data.startswith(b"\x89PNG") else "jpeg"


def restore_mkv(path, values, had_artwork, artwork, locks=(), custom=None, base=None):
    """Put back an MKV's earlier tags and cover. A cover that could not be read before is left as it is."""
    write_mkv(path, values, locks=locks, artwork=artwork, artwork_type=image_type(artwork), remove_artwork=not had_artwork,
              lock_artwork=had_artwork and not artwork, clear_missing=True, custom=custom, base=base)


# Properties FFprobe reports among the tags that come from the file's header, not from its tag elements.
NOT_TAGS = {"encoder", "creation_time"}


def global_tags(data):
    """The file's global tag elements as FFprobe lists them, without the header properties it mixes in."""
    tags = ((data.get("format") or {}).get("tags") or {})
    return {key: str(value) for key, value in tags.items() if key.lower() not in NOT_TAGS}


def has_embedded(path):
    """Whether an MKV has a title, tag elements, or image attachments that strip_mkv would remove."""
    data = probe_media(path)
    return bool(global_tags(data) or cover_attachments(data, any_image=True))


def strip_mkv(path):
    """Remove an MKV's global tags, its segment title, and its image attachments in place with mkvpropedit. The picture,
    sound, subtitles, chapters, fonts, and other attachments are not touched. Does nothing when there is nothing to remove."""
    executable = tool("mkvpropedit")
    if executable is None:
        raise RuntimeError(tr("MKVToolNix is not installed, so MKV tags cannot be removed."))
    data = probe_media(path)
    images = cover_attachments(data, any_image=True)
    if not (global_tags(data) or images):
        return
    # An empty file name for --tags removes the global tags; --delete title removes the segment title if it has one.
    command = [executable, str(path), "--tags", "global:", "--edit", "info", "--delete", "title"]
    for _, name, _ in images:
        command += ["--delete-attachment", f"name:{name}"]
    run(command)


class MkvTagBackup:
    """Puts an MKV's earlier tags back if a later step of applying fails. mkvpropedit changes several places in the
    file, so the old tags are written again rather than restoring saved bytes."""

    def __init__(self, path, values, had_artwork, artwork, base=None):
        self.path, self.values, self.had_artwork, self.artwork = Path(path), dict(values), had_artwork, artwork
        self.base = base

    def restore(self):
        restore_mkv(self.path, self.values, self.had_artwork, self.artwork, base=self.base)

    def discard(self):
        pass

    def moved_to(self, path):
        self.path = Path(path)

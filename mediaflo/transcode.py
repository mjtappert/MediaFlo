"""Local media capabilities exposed to API v1 transcoder plugins."""

import concurrent.futures
import json
import logging
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from fractions import Fraction
from functools import lru_cache
from math import isfinite
from pathlib import Path

from PySide6.QtCore import (QByteArray, QEvent, Property, QProcess, QSettings, QSize, Qt, QTimer, QUrl,
                            QStandardPaths, Signal, Slot)
from PySide6.QtGui import QIcon, QImage
from PySide6.QtQml import QQmlComponent, qmlRegisterType
from PySide6.QtQuick import QQuickItem
from PySide6.QtWidgets import QApplication, QMessageBox

from . import appsettings, automation, keystore, pickers, plugin_apps, plugin_badges, plugin_upload, plugin_watch, remote
from .audio_tracks import valid_language
from .core import SUPPORTED, guess, known_year, listed_files, safe_component, save_location_problem
from .dialogs import language_label, language_options, natural_filename_key
from .frames import ffmpeg_executable, grab_frame
from .health import bibliographic
from .i18n import plural, tr
from .properties import duration_text as format_duration
from .taskbar_progress import BUSY as TASKBAR_BUSY, TaskbarProgress
from .properties import file_size_text, language_code, probe_media
from .plugin_destination import load_destination
from .plugins import accepts_files, plugins_isolated
from .quick import QML_DIR, QuickDialog
from .tools import find_installed
from .window_sizes import WindowSizes
from .workers import Worker

logger = logging.getLogger(__name__)


def chapter_time_label(micros):
    seconds, millis = divmod(abs(micros) // 1_000, 1_000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{'-' if micros < 0 else ''}{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def chapter_entry(start, end, tags):
    return dict(start=start, end=end, startLabel=chapter_time_label(start), endLabel=chapter_time_label(end),
                tags=tags, title=tags.get("title", ""))


def parse_chapter_time(value):
    match = re.fullmatch(r"(?:(\d{1,4}):)?([0-5]?\d):([0-5]\d)(?:\.(\d{1,3}))?", value.strip(), re.ASCII)
    if not match:
        raise ValueError(tr("Enter a chapter time as HH:MM:SS or HH:MM:SS.mmm."))
    hours, minutes, seconds, millis = match.groups()
    return ((int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)) * 1_000_000
            + int((millis or "").ljust(3, "0")) * 1_000)


CHAPTER_TEXT_LINE = re.compile(r"CHAPTER([0-9]{1,6})(NAME)?\s*=(.*)", re.IGNORECASE)


def parse_chapter_text(text, chapters, duration):
    """Apply a list of names in place, or build new markers from OGM CHAPTER/CHAPTERNAME pairs."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or "\0" in text:
        raise ValueError(tr("The chapter text file is empty or invalid."))
    if not any(CHAPTER_TEXT_LINE.fullmatch(line) for line in lines):
        if len(lines) != len(chapters):
            raise ValueError(tr("The name count ({v0}) must match the marker count ({v1}). Provide one name per marker, or use a file with chapter times.").format(
                v0=len(lines), v1=len(chapters)))
        return [{**chapter, "title": title} for chapter, title in zip(chapters, lines)]

    entries = {}
    for line in lines:
        match = CHAPTER_TEXT_LINE.fullmatch(line)
        if not match:
            raise ValueError(tr("Expected CHAPTERnn and CHAPTERnnNAME lines in the chapter text file."))
        number, name, value = match.groups()
        entry = entries.setdefault(int(number), {})
        key = "name" if name else "time"
        if key in entry:
            raise ValueError(tr("Chapter {v0} repeats a time or name.").format(v0=number))
        entry[key] = value.strip()

    if not isfinite(duration) or duration <= 0:
        raise ValueError(tr("The video duration is needed to import chapter times."))
    end = round(duration * 1_000_000)
    markers = []
    for number, entry in sorted(entries.items()):
        if "time" not in entry or "name" not in entry:
            raise ValueError(tr("Chapter {v0} must have both a time and a name.").format(v0=number))
        start = parse_chapter_time(entry["time"])
        if start >= end or (markers and start <= markers[-1][0]):
            raise ValueError(tr("Imported chapter times must increase and stay within the video duration."))
        markers.append((start, entry["name"]))
    boundaries = [start for start, _ in markers[1:]] + [end]
    return [chapter_entry(start, stop, {"title": name}) for (start, name), stop in zip(markers, boundaries)]


def chapter_metadata(chapters):
    def escape(value):
        return re.sub(r"([\\=;#\n])", r"\\\1", str(value).replace("\r", ""))

    lines = [";FFMETADATA1"]
    for chapter in chapters:
        lines += ["[CHAPTER]", "TIMEBASE=1/1000000", f"START={chapter['start']}", f"END={chapter['end']}"]
        tags = {**chapter["tags"], "title": chapter["title"]}
        lines.extend(f"{escape(key)}={escape(value)}" for key, value in tags.items() if value)
    return ("\n".join(lines) + "\n").encode()


TRANSPORT_STREAMS = frozenset((".m2ts", ".mts", ".ts"))
SOURCE_SUFFIXES = frozenset(SUPPORTED | TRANSPORT_STREAMS)


def disc_folder(path):
    """The Blu-ray folder (the one holding BDMV) for a clip in its BDMV/STREAM folder, otherwise None."""
    if path.parent.name.upper() == "STREAM" and path.parent.parent.name.upper() == "BDMV":
        return path.parent.parent.parent
    return None


CLIP_AUDIO_TYPES = frozenset((0x03, 0x04, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0xA1, 0xA2))
CLIP_GRAPHICS_TYPES = frozenset((0x90, 0x91))


def clip_languages(path):
    """{stream PID: language code} from a Blu-ray clip's CLIPINF file. A disc's .m2ts streams carry no language tags;
    the disc keeps them here instead. Empty when the file is missing or unreadable."""
    clip = path.parent.parent / "CLIPINF" / f"{path.stem}.clpi"
    if not clip.is_file():
        clip = clip.with_suffix(".CLPI")
    try:
        with clip.open("rb") as handle:
            data = handle.read(1 << 20)
        if data[:4] != b"HDMV":
            return {}
        position = int.from_bytes(data[12:16], "big") + 6
        languages = {}
        for _ in range(data[position - 1]):
            streams = data[position + 6]
            position += 8
            for _ in range(streams):
                pid, length, kind = int.from_bytes(data[position:position + 2], "big"), data[position + 2], data[position + 3]
                start = position + 5 if kind in CLIP_AUDIO_TYPES or kind == 0x92 else position + 4
                if kind in CLIP_AUDIO_TYPES or kind in CLIP_GRAPHICS_TYPES or kind == 0x92:
                    code = data[start:start + 3].decode("ascii", "replace").lower()
                    if code and valid_language(code):
                        languages[pid] = code
                position += 3 + length
        return languages
    except (OSError, IndexError):
        return {}


def disc_chapters(path, duration, existing=()):
    """Chapters for a Blu-ray clip from the disc's PLAYLIST folder, from the playlist that marks the most chapters in
    this clip. A disc's .m2ts files have no chapters of their own."""
    folder = path.parent.parent / "PLAYLIST"
    best = []
    try:
        playlists = sorted(folder.iterdir())
    except OSError:
        return []
    for playlist in playlists:
        if playlist.suffix.lower() != ".mpls":
            continue
        try:
            with playlist.open("rb") as handle:
                data = handle.read(1 << 20)
            if data[:4] != b"MPLS":
                continue
            offset = int.from_bytes(data[8:12], "big")
            items = []
            position = offset + 10
            for _ in range(int.from_bytes(data[offset + 6:offset + 8], "big")):
                length = int.from_bytes(data[position:position + 2], "big")
                clip = data[position + 2:position + 7].decode("ascii", "replace")
                items.append((clip, int.from_bytes(data[position + 14:position + 18], "big")))
                position += 2 + length
            offset = int.from_bytes(data[12:16], "big")
            starts = set()
            for mark in range(int.from_bytes(data[offset + 4:offset + 6], "big")):
                entry = data[offset + 6 + mark * 14:offset + 20 + mark * 14]
                if len(entry) < 14:
                    break
                item = int.from_bytes(entry[2:4], "big")
                if entry[1] != 1 or item >= len(items) or items[item][0] != path.stem:
                    continue
                start = round(Fraction(int.from_bytes(entry[4:8], "big") - items[item][1], 45000) * 1_000_000)
                if 0 <= start < duration * 1_000_000 - 500_000:
                    starts.add(start)
        except (OSError, IndexError):
            continue
        if len(starts) > len(best):
            best = sorted(starts)
    if len(best) < 2:
        return []
    ends = best[1:] + [round(duration * 1_000_000)]
    unused = set(range(len(existing)))
    chapters = []
    for number, (start, end) in enumerate(zip(best, ends), 1):
        match = min(unused, key=lambda index: abs(existing[index]["start"] - start), default=None)
        if match is not None and abs(existing[match]["start"] - start) <= 500_000:
            unused.remove(match)
            tags = dict(existing[match].get("tags", {}))
            title = existing[match].get("title") or tags.get("title")
        else:
            tags, title = {}, ""
        title = title or tr("Chapter {v0}").format(v0=number)
        tags["title"] = title
        chapters.append(chapter_entry(start, end, tags))
    return chapters


def file_size(path):
    try:
        return path.stat().st_size
    except OSError:
        return -1


DISC_NUMBER = re.compile(r"[ ._-]*(?<![a-z0-9])(?:d|dis[ck]|cd|vol(?:ume)?)[ ._-]*\d{1,2}(?![0-9]).*$", re.IGNORECASE)
DISC_SEASON = re.compile(r"[ ._-]*(?<![a-z0-9])(?:s|season|series)[ ._-]*(\d{1,2})(?![0-9])"
                         r"(?=$|[^a-z0-9]|[ ._-]*(?:d|dis[ck])[ ._-]*\d).*$", re.IGNORECASE)


def readable_title(text):
    text = re.sub(r"[._]+", " ", text).strip(" -")
    return " ".join(word.capitalize() if len(word) > 1 else word for word in text.split()) if text.isupper() else text


def disc_name(folder):
    """A best-effort output stem for a disc folder's name: 'Show - S01' for a season disc, else 'Title (Year)'."""
    season = DISC_SEASON.search(folder)
    if season and season.start() > 0:
        show = readable_title(folder[:season.start()])
        if show:
            return safe_component(f"{show} - S{int(season[1]):02d}")
    title_part = DISC_NUMBER.sub("", folder)
    item = guess(Path(title_part + ".mkv")) if title_part.strip(" ._-") else None
    title = readable_title(item.query) if item is not None and item.kind == "movie" else ""
    if not title:
        return safe_component(readable_title(folder) or folder)
    year = known_year(item)
    return safe_component(f"{title} ({year})" if year else title)


def transcode_sources(paths):
    """(path, disc folder name or None) for each video to encode. A Blu-ray folder gives its main clips, the ones at
    least 40% the size of its largest, so a movie's feature or a season disc's episodes are kept and menus and most
    extras are left out. Clips the disc's names file names are always kept."""
    sources, discs = [], {}
    for path in listed_files(paths, lambda path, _in_folder: path.suffix.lower() in SOURCE_SUFFIXES):
        disc = disc_folder(path)
        if disc is None:
            sources.append((path, None, path))
        else:
            discs.setdefault(disc, []).append(path)
    for disc, clips in discs.items():
        largest = max(map(file_size, clips))
        name = disc.name or disc.anchor.strip("\\/:") or "BDMV"
        named = disc_clip_names(disc)
        sources += [(clip, name, clip) for clip in clips if file_size(clip) >= largest * 0.4 or clip.stem in named]
    return [(path, disc) for path, disc, _ in sorted(sources, key=lambda source: natural_filename_key(str(source[2])))]


# Beside a disc backup's BDMV folder, a plugin that made the backup can name its clips, such as {"names": {"00801":
# "Show - S02E34"}}, so each clip's encode is named for what it is.
DISC_NAMES_FILE = "mediaflo-names.json"


def disc_clip_names(folder):
    """{clip stem: output stem} from a disc folder's names file, or {} when it has none or it can't be read."""
    try:
        names = json.loads((Path(folder) / DISC_NAMES_FILE).read_text(encoding="utf-8")).get("names")
    except (OSError, ValueError, AttributeError):
        return {}
    found = {}
    for clip, name in names.items() if isinstance(names, dict) else ():
        try:
            found[str(clip)] = safe_component(str(name))
        except ValueError:
            continue
    return found


INTERLACED_FIELD_ORDERS = frozenset(("tt", "bb", "tb", "bt"))


def interlaced_source(video):
    """Whether a video stream is interlaced: its field order says so, or, when it gives none, it is standard-definition
    PAL or NTSC video, which is nearly always interlaced."""
    order = video.get("field_order", "unknown")
    if order in INTERLACED_FIELD_ORDERS:
        return True
    if order != "unknown":
        return False
    try:
        rate = Fraction(video.get("r_frame_rate") or video.get("avg_frame_rate") or "0")
    except (ValueError, ZeroDivisionError):
        return False
    return (video.get("height"), rate) in ((576, 25), (480, Fraction(30000, 1001)))


def scan_inputs(paths, control, size_units="binary"):
    rows, failures = [], []
    for path, disc in transcode_sources(paths):
        if control.cancelled:
            break
        try:
            data = probe_media(path, chapters=True)
            stream = next((stream for stream in data["streams"] if stream.get("codec_type") == "video"
                           and not stream.get("disposition", {}).get("attached_pic")), None)
            if stream is None:
                raise ValueError(tr("No video stream found."))
            duration_text = data["format"].get("duration")
            duration = 0 if duration_text in (None, "N/A", "") else float(duration_text)
            chapters = [
                chapter_entry(round(Fraction(chapter["start_time"]) * 1_000_000),
                              round(Fraction(chapter["end_time"]) * 1_000_000), chapter.get("tags", {}))
                for chapter in data.get("chapters", [])
            ]
            chapters.sort(key=lambda chapter: chapter["start"])
            audio_tracks = [track for track in data["streams"] if track.get("codec_type") == "audio"]
            subtitle_tracks = [track for track in data["streams"] if track.get("codec_type") == "subtitle"]
            if disc is not None:
                languages = clip_languages(path)
                for track in audio_tracks + subtitle_tracks:
                    try:
                        code = languages.get(int(str(track.get("id", "")), 0))
                    except ValueError:
                        code = None
                    if code and not language_code(track):
                        track.setdefault("tags", {})["language"] = code
            for track in audio_tracks:
                track["languageLabel"] = language_label(language_code(track).lower())
            for track in subtitle_tracks:
                track["languageLabel"] = language_label(language_code(track).lower())
            best = best_audio(audio_tracks)
            runtime = format_duration(duration_text)
            details = [f'{stream.get("width", "?")} × {stream.get("height", "?")}',
                       stream.get("codec_name", "?"), file_size_text(path, size_units),
                       runtime.zfill(8) if runtime != "Unknown" else ""]
            if best is not None:
                audio_name = best.get("profile") or best.get("codec_long_name") or best.get("codec_name")
                if audio_name:
                    details.append(audio_name)
            summary = " · ".join(filter(None, details))
            row = dict(path=str(path.absolute()), name=path.name, video=stream, audio=audio_tracks,
                       duration=duration, summary=summary, chapters=chapters,
                       subtitleTracks=subtitle_tracks, subtitleCount=len(subtitle_tracks), interlaced=interlaced_source(stream))
            if disc is not None:
                named = disc_clip_names(disc_folder(path)).get(path.stem)
                row.update(name=f"{disc} · {path.name}", disc=disc,
                           stem=named or f"{disc_name(disc)} - {path.stem}",
                           summary=f"Blu-ray {path.name} · {summary}")
                disc_entries = disc_chapters(path, duration, chapters)
                if disc_entries:
                    row.update(chapters=disc_entries, chaptersEdited=True)
            rows.append(row)
        except (RuntimeError, ValueError, KeyError) as error:
            failures.append(f"{disc + ' · ' if disc else ''}{path.name}: {error}")
    return rows, failures


def grab_previews(row, control):
    duration = row["duration"]
    video = row["video"]
    try:
        video_duration = float(video.get("duration") or 0)
    except ValueError:
        video_duration = 0
    if isfinite(video_duration) and video_duration > 0:
        duration = min(duration, video_duration) if duration > 0 else video_duration
    if not isfinite(duration) or duration <= 0:
        raise ValueError(tr("The video duration is unknown, so previews cannot be sampled."))
    try:
        rate = Fraction(video.get("avg_frame_rate") or "0")
    except (ValueError, ZeroDivisionError):
        rate = Fraction(0)
    # A container can extend slightly past the last video frame, e.g. for audio padding.
    last = max(0, duration - (1.5 / float(rate) if rate > 0 else 0.25))
    frames = []
    for index in range(10):
        if control.cancelled:
            break
        seconds = last * index / 9
        # Audio can outlast the video, so the container duration may place the last samples after the final frame.
        for back_off in (0, 0.5, 2, 5):
            try:
                data, _ = grab_frame(row["path"], max(0, seconds - back_off), video, preview_width=240)
                break
            except RuntimeError:
                if back_off == 5 or seconds - back_off <= 0:
                    raise
        seconds = max(0, seconds - back_off)
        frames.append((chapter_time_label(round(seconds * 1_000_000)), data))
    return frames


SOFTWARE = {"h264": ("libx264", "libopenh264"), "hevc": ("libx265", "libkvazaar"), "av1": ("libsvtav1", "libaom-av1")}
TUNE_ENCODERS = {"h264": "libx264", "hevc": "libx265"}
FIXED_FRAME_RATES = ("24000/1001", "24", "25", "30000/1001", "30", "48", "50", "60000/1001", "60")
VIDEO_LEVELS = {
    "h264": ("1.0", "1.1", "1.2", "1.3", "2.0", "2.1", "2.2", "3.0", "3.1", "3.2",
             "4.0", "4.1", "4.2", "5.0", "5.1", "5.2", "6.0", "6.1", "6.2"),
    "hevc": ("1.0", "2.0", "2.1", "3.0", "3.1", "4.0", "4.1", "5.0", "5.1", "5.2", "6.0", "6.1", "6.2"),
    "av1": ("2.0", "2.1", "3.0", "3.1", "4.0", "4.1", "5.0", "5.1", "5.2", "5.3", "6.0", "6.1", "6.2", "6.3"),
}
LEVEL_SOFTWARE = frozenset(("libx264", "libx265", "libkvazaar", "libsvtav1"))


@lru_cache(maxsize=8)
def available_encoders(executable):
    result = subprocess.run([executable, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError(tr("Could not read FFmpeg encoders: {v0}").format(v0=result.stderr.strip()))
    return {parts[1] for line in result.stdout.splitlines() if len(parts := line.split()) >= 2
            and len(parts[0]) == 6 and parts[0][0] in "AV" and parts[1] != "="}


@lru_cache(maxsize=8)
def available_filters(executable):
    result = subprocess.run([executable, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=5,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError(tr("Could not read FFmpeg filters: {v0}").format(v0=result.stderr.strip()))
    return frozenset(parts[1] for line in result.stdout.splitlines() if len(parts := line.split()) >= 3
                     and "->" in parts[2])


def required_filters(encoding):
    """FFmpeg filters the encode needs beyond the basic ones every build has. Some builds leave out GPL filters."""
    names = {"pullup": encoding.detelecine, "bwdif": encoding.deinterlace != "off",
             "hqdn3d": encoding.denoise != "off" and encoding.denoise_method == "hqdn3d",
             "nlmeans": encoding.denoise != "off" and encoding.denoise_method == "nlmeans",
             "deblock": encoding.deblock != "off", "unsharp": encoding.sharpen != "off",
             "acompressor": encoding.audio_drc != "off"}
    return frozenset(name for name, needed in names.items() if needed)


def crop_detector():
    """An FFmpeg build with the cropdetect filter."""
    for executable in dict.fromkeys((ffmpeg_executable(), find_installed("ffmpeg"))):
        if executable and "cropdetect" in available_filters(executable):
            return executable
    raise ValueError(tr("Automatic cropping needs an FFmpeg build with the cropdetect filter."))


@lru_cache(maxsize=32)
def pixel_formats(executable, encoder):
    result = subprocess.run([executable, "-hide_banner", "-h", f"encoder={encoder}"], capture_output=True,
                            text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for line in result.stdout.splitlines():
        if line.strip().startswith("Supported pixel formats:"):
            return frozenset(line.split(":", 1)[1].split())
    return frozenset()


def video_depth(video):
    raw = str(video.get("bits_per_raw_sample", "") or "")
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    pixel = video.get("pix_fmt") or ""
    match = re.search(r"(?:p0?|gray)(9|10|12|14|16)(?:le|be)$", pixel)
    return int(match[1]) if match else 8


PIXEL_FORMATS = {8: ("yuv420p", "nv12"), 10: ("yuv420p10le", "p010le"), 12: ("yuv420p12le", "p012le")}
ENCODING_PRESETS = ("veryfast", "fast", "medium", "slow", "veryslow")
PICTURE_FIELDS = ("crop", "crop_top", "crop_bottom", "crop_left", "crop_right", "deinterlace", "detelecine", "denoise",
                  "denoise_method", "deblock", "sharpen", "grayscale", "rotate", "flip", "max_width", "scaler",
                  "anamorphic", "rate_control", "video_bitrate", "two_pass")
VIDEO_FIELDS = frozenset(("container", "codec", "quality", "max_height", "subtitles", "backend",
                          "fast_start", "align", "frame_rate", "preset", "bit_depth", "tune", "level",
                          "profile", "advanced_options", *PICTURE_FIELDS))
DENOISE_FILTERS = {
    "hqdn3d": {"light": "hqdn3d=2:1:2:3", "medium": "hqdn3d=3:2:2:3", "strong": "hqdn3d=7:7:5:5"},
    "nlmeans": {"light": "nlmeans=s=1.0", "medium": "nlmeans=s=2.0", "strong": "nlmeans=s=3.5"},
}
SHARPEN_FILTERS = {"light": "unsharp=5:5:0.4:5:5:0.0", "medium": "unsharp=5:5:0.8:5:5:0.0",
                   "strong": "unsharp=5:5:1.2:5:5:0.0"}
ROTATE_FILTERS = {90: "transpose=clock", 180: "hflip,vflip", 270: "transpose=cclock"}
DRC_FILTERS = {"light": "acompressor=threshold=-18dB:ratio=2:attack=20:release=250",
               "medium": "acompressor=threshold=-21dB:ratio=3:attack=20:release=250",
               "strong": "acompressor=threshold=-24dB:ratio=4:attack=20:release=250"}
SCALERS = ("bicubic", "lanczos", "bilinear", "spline")
# Codec names, as FFprobe reports them, that can be kept as they are when the queue lists which to pass through.
PASSTHROUGH_CODECS = ("aac", "ac3", "eac3", "dts", "truehd", "flac", "alac", "opus", "mp3")
# Software encoders that can run two passes, which reads the first pass's log on the second.
TWO_PASS_SOFTWARE = frozenset(("libx264", "libx265", "libaom-av1"))
ENCODER_PROFILES = {"h264": ("baseline", "main", "high", "high10"), "hevc": ("main", "main10"), "av1": ()}
ADVANCED_OPTION_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
ADVANCED_OPTION_VALUE = re.compile(r"[A-Za-z0-9_.,+-]+\Z")
MANAGED_ADVANCED_OPTIONS = frozenset(("profile", "level", "level-idc", "pass", "stats", "preset", "tune", "crf",
                                      "qp", "bitrate", "vbv-maxrate", "vbv-bufsize", "dump-yuv", "qpfile", "zones"))
AUDIO_ENCODERS = {"aac": "aac", "flac": "flac", "alac": "alac", "pcm_s16le": "pcm_s16le",
                  "pcm_s24le": "pcm_s24le", "opus": "libopus", "mp3": "libmp3lame", "eac3": "eac3"}
AUDIO_CHANNELS = {codec: (0, 1, 2, 6, 8) for codec in AUDIO_ENCODERS} | {"mp3": (0, 1, 2), "eac3": (0, 1, 2, 6)}
AUDIO_BITRATES = {
    "aac": (0, 96, 128, 160, 192, 256, 320, 384, 512),
    "opus": (0, 64, 96, 128, 160, 192, 256, 320, 384, 448, 510),
    "mp3": (0, 96, 128, 160, 192, 224, 256, 320),
    "eac3": (0, 128, 192, 224, 256, 384, 448, 512, 640, 768, 1024),
}


def validate_audio_options(codec, channels, bitrate):
    if (type(channels) is not int or channels not in AUDIO_CHANNELS.get(codec, (0,))
            or type(bitrate) is not int or bitrate not in AUDIO_BITRATES.get(codec, (0,))):
        raise ValueError(tr("Choose a supported channel layout and bitrate for the selected audio codec."))


def output_stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(tr("The output path is not a regular file: {v0}").format(v0=path))
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def select_encoder(codec, backend, preset="medium", depth=8, tune="none", level="auto", *,
                   audio_encoders: frozenset[str] = frozenset(), filters: frozenset[str] = frozenset(), two_pass=False):
    if codec not in SOFTWARE or backend not in ("software", "intel", "nvidia"):
        raise ValueError(tr("Invalid encoding options."))
    names = SOFTWARE[codec] if backend == "software" else (f"{codec}_{'qsv' if backend == 'intel' else 'nvenc'}",)
    if tune != "none":
        if backend != "software" or codec not in TUNE_ENCODERS:
            raise ValueError(tr("Tuning requires software H.264 (libx264) or HEVC (libx265)."))
        names = (TUNE_ENCODERS[codec],)
    if preset != "medium":
        names = tuple(name for name in names if name != "libopenh264")
    if level != "auto" and backend == "software":
        names = tuple(name for name in names if name in LEVEL_SOFTWARE)
    if two_pass and backend == "software":
        names = tuple(name for name in names if name in TWO_PASS_SOFTWARE)
    if two_pass and backend == "intel" or not names:
        raise ValueError(tr("Two-pass encoding needs software H.264, HEVC, or AV1 (libaom), or an NVIDIA GPU."))
    missing_audio = missing_filters = None
    for executable in dict.fromkeys((ffmpeg_executable(), find_installed("ffmpeg"))):
        if executable:
            absent = filters - available_filters(executable) if filters else frozenset()
            if absent:
                if missing_filters is None or len(absent) < len(missing_filters):
                    missing_filters = absent
                continue
            encoders = available_encoders(executable)
            for name in names:
                if name in encoders:
                    formats = pixel_formats(executable, name)
                    for pixel in PIXEL_FORMATS.get(depth, ()):
                        if pixel in formats:
                            missing = audio_encoders - encoders
                            if not missing:
                                return executable, name, pixel
                            if missing_audio is None or len(missing) < len(missing_audio):
                                missing_audio = missing
    if missing_audio:
        raise ValueError(tr("No compatible FFmpeg build has the required audio encoders: {v0}.").format(
            v0=", ".join(sorted(missing_audio))))
    if missing_filters:
        raise ValueError(tr("No FFmpeg build has the filters these settings need: {v0}.").format(
            v0=", ".join(sorted(missing_filters))))
    if level != "auto":
        raise ValueError(tr("No FFmpeg encoder supports the selected level {v0} at {v1}-bit. Expected: {v2}.").format(
            v0=level, v1=depth, v2=" / ".join(names)))
    if tune != "none":
        raise ValueError(tr("The selected tune requires FFmpeg with {v0} supporting {v1}-bit output.").format(
            v0=names[0], v1=depth))
    raise ValueError(tr("No FFmpeg encoder is available for {v0} ({v1}, {v2}-bit, {v3}). Expected: {v4}.").format(
        v0=codec, v1=backend, v2=depth, v3=preset, v4=" / ".join(names)))


def parse_advanced_options(codec, backend, value):
    """Parse safe, colon-separated x264/x265 key=value options and reject settings owned by the UI."""
    if not isinstance(value, str) or len(value) > 1024 or any(ord(char) < 32 for char in value):
        raise ValueError(tr("Advanced encoder options must be a single line of at most 1024 characters."))
    if not value.strip():
        return []
    if codec not in ("h264", "hevc") or backend != "software":
        raise ValueError(tr("Advanced options are available for software H.264 and HEVC only."))
    entries = value.split(":")
    if len(entries) > 64:
        raise ValueError(tr("Enter no more than 64 advanced encoder options."))
    parsed, seen = [], set()
    for entry in entries:
        key, separator, option = entry.partition("=")
        normalized = key.lower()
        if (not separator or not ADVANCED_OPTION_KEY.fullmatch(key) or not ADVANCED_OPTION_VALUE.fullmatch(option)
                or normalized in MANAGED_ADVANCED_OPTIONS or normalized in seen):
            raise ValueError(tr("Use unique key=value pairs; profile, level, preset, tune, and rate settings are controlled separately."))
        parsed.append((key, option))
        seen.add(normalized)
    return parsed


@dataclass(frozen=True)
class Encoding:
    container: str
    codec: str
    quality: int
    max_height: int
    audio: str
    subtitles: bool
    backend: str
    fast_start: bool = True
    align: bool = True
    frame_rate: str = "vfr"
    preset: str = "medium"
    bit_depth: int = 0
    tune: str = "none"
    level: str = "auto"
    keep_chapters: bool = True
    audio_languages: list[str] = field(default_factory=list)
    audio_channels: int = 0
    audio_bitrate: int = 0
    subtitle_mode: str = "legacy"
    audio_language: str = ""
    audio_language_mode: str = "missing"
    subtitle_language: str = ""
    subtitle_language_mode: str = "missing"
    # Best effort: keep only subtitles in the languages of the audio kept.
    subtitle_match_audio: bool = False
    crop: str = "none"
    crop_top: int = 0
    crop_bottom: int = 0
    crop_left: int = 0
    crop_right: int = 0
    deinterlace: str = "off"
    # Deinterlace each interlaced source whose own deinterlace setting is off.
    auto_deinterlace: bool = False
    detelecine: bool = False
    denoise: str = "off"
    denoise_method: str = "hqdn3d"
    deblock: str = "off"
    sharpen: str = "off"
    grayscale: bool = False
    rotate: int = 0
    flip: bool = False
    max_width: int = 0
    scaler: str = "bicubic"
    anamorphic: str = "auto"
    rate_control: str = "quality"
    video_bitrate: int = 0
    two_pass: bool = False
    audio_passthrough: list[str] = field(default_factory=list)
    audio_fallback: str = ""
    audio_gain: int = 0
    audio_drc: str = "off"
    profile: str = "auto"
    advanced_options: str = ""
    # A plugin's own options, kept with its presets and defaults as plain JSON values. MediaFlo doesn't read them.
    plugin_options: dict = field(default_factory=dict)

    @classmethod
    def from_options(cls, options):
        """An Encoding from a map of field names, as a plugin sends it. QML sends whole numbers as floats."""
        if not isinstance(options, dict):
            raise ValueError(tr("Invalid encoding options."))
        return cls(**cls.whole_numbers(options))

    @classmethod
    def whole_numbers(cls, options):
        """`options` with whole floats in integer fields turned into ints."""
        numbers = {name for name, kind in cls.__annotations__.items() if kind is int}
        return {key: int(value) if key in numbers and isinstance(value, float) and value.is_integer() else value
                for key, value in options.items()}

    def __post_init__(self):
        if (self.container not in ("mp4", "mkv") or self.codec not in SOFTWARE or not 0 <= self.quality <= 51
                or self.max_height not in (0, 480, 720, 1080, 2160) or self.audio not in ("copy", "copy-best", *AUDIO_ENCODERS)
                or (self.subtitles and self.container != "mkv") or self.backend not in ("software", "intel", "nvidia")
                or self.subtitle_mode not in ("legacy", "none", "copy", "forced")
                or self.frame_rate not in ("vfr", "cfr", *FIXED_FRAME_RATES) or self.preset not in ENCODING_PRESETS
                or self.bit_depth not in (0, 8, 10, 12) or self.tune not in ("none", "animation", "grain")):
            raise ValueError(tr("Invalid encoding options."))
        if self.level != "auto" and self.level not in VIDEO_LEVELS[self.codec]:
            raise ValueError(tr("The selected video level is not valid for this codec."))
        if self.profile == "high10" and (self.codec != "h264" or self.backend != "software"):
            raise ValueError(tr("The H.264 High 10 profile requires the software encoder."))
        if self.profile == "main10" and self.codec != "hevc":
            raise ValueError(tr("The Main 10 profile requires HEVC."))
        if self.profile != "auto" and self.profile not in ENCODER_PROFILES[self.codec]:
            raise ValueError(tr("The selected video profile is not valid for this codec."))
        parse_advanced_options(self.codec, self.backend, self.advanced_options)
        if not isinstance(self.audio_languages, list) or not all(
                isinstance(code, str) and code and valid_language(code) for code in self.audio_languages):
            raise ValueError(tr("Choose valid audio languages."))
        if not isinstance(self.audio_language, str) or not valid_language(self.audio_language) or \
                self.audio_language_mode not in ("missing", "all"):
            raise ValueError(tr("Choose a valid audio language."))
        if not isinstance(self.subtitle_language, str) or not valid_language(self.subtitle_language) or \
                self.subtitle_language_mode not in ("missing", "all"):
            raise ValueError(tr("Choose a valid subtitle language."))
        if type(self.subtitle_match_audio) is not bool:
            raise ValueError(tr("Invalid encoding options."))
        validate_audio_options(self.audio, self.audio_channels, self.audio_bitrate)
        self._validate_picture()
        if (not isinstance(self.audio_passthrough, list) or not set(self.audio_passthrough) <= set(PASSTHROUGH_CODECS)
                or (self.audio_passthrough and self.audio_fallback not in AUDIO_ENCODERS)
                or self.audio_fallback not in ("", *AUDIO_ENCODERS)
                or type(self.audio_gain) is not int or not -20 <= self.audio_gain <= 20
                or self.audio_drc not in ("off", *DRC_FILTERS)):
            raise ValueError(tr("Choose valid audio passthrough, gain, and dynamic range options."))
        # Settings can give back an empty map as None or "".
        options = {} if self.plugin_options in (None, "") else self.plugin_options
        plain = plain_details(options) if isinstance(options, dict) else None
        if plain is None or len(json.dumps(plain)) > 4096:
            raise ValueError(tr("Invalid plugin options."))
        object.__setattr__(self, "plugin_options", plain)

    def _validate_picture(self):
        crops = (self.crop_top, self.crop_bottom, self.crop_left, self.crop_right)
        if (self.crop not in ("none", "auto", "custom")
                or not all(type(value) is int and 0 <= value <= 4096 and value % 2 == 0 for value in crops)):
            raise ValueError(tr("Choose crop amounts that are even numbers of pixels from 0 to 4096."))
        if (self.deinterlace not in ("off", "interlaced", "all") or type(self.detelecine) is not bool
                or type(self.auto_deinterlace) is not bool
                or self.denoise not in ("off", "light", "medium", "strong") or self.denoise_method not in DENOISE_FILTERS
                or self.deblock not in ("off", "weak", "strong") or self.sharpen not in ("off", *SHARPEN_FILTERS)
                or type(self.grayscale) is not bool or self.rotate not in (0, 90, 180, 270) or type(self.flip) is not bool
                or self.scaler not in SCALERS or self.anamorphic not in ("auto", "none")):
            raise ValueError(tr("Invalid picture or filter options."))
        if type(self.max_width) is not int or not (self.max_width == 0 or 64 <= self.max_width <= 7680) \
                or self.max_width % 2:
            raise ValueError(tr("Choose a maximum width that is an even number of pixels from 64 to 7680, or Original."))
        if (self.rate_control not in ("quality", "bitrate") or type(self.video_bitrate) is not int
                or type(self.two_pass) is not bool or not 0 <= self.video_bitrate <= 200_000):
            raise ValueError(tr("Invalid video rate control options."))
        if self.rate_control == "bitrate" and self.video_bitrate < 100:
            raise ValueError(tr("Choose an average video bitrate of at least 100 kbps."))
        if self.two_pass and self.rate_control != "bitrate":
            raise ValueError(tr("Two-pass encoding needs an average bitrate."))


def encoding_depth(encoding, video):
    depth = 10 if encoding.profile in ("main10", "high10") else encoding.bit_depth or video_depth(video)
    if encoding.codec == "h264" and encoding.profile in ("baseline", "main", "high") and depth > 8:
        raise ValueError(tr("The selected H.264 profile requires 8-bit output. Choose High 10 or change bit depth."))
    if encoding.codec == "hevc" and encoding.profile == "main" and depth > 8:
        raise ValueError(tr("The HEVC Main profile requires 8-bit output. Choose Main 10 or change bit depth."))
    return depth


def video_level_id(codec, level):
    major, minor = map(int, level.split("."))
    if codec == "av1":
        return (major - 2) * 4 + minor
    return (major * 10 + minor) * (3 if codec == "hevc" else 1)


def best_audio(tracks):
    def rank(track):
        codec = track.get("codec_name", "")
        lossless = codec in ("truehd", "flac", "alac", "mlp", "wavpack") or codec.startswith("pcm_") or (
            codec == "dts" and (track.get("profile") or "").upper().startswith("DTS-HD MA"))
        bitrate = str(track.get("bit_rate", ""))
        return lossless, track.get("channels", 0), int(bitrate) if bitrate.isdigit() else 0

    return max(tracks, key=rank, default=None)


def matching_audio(tracks, mode, languages):
    if not languages or mode not in ("copy", "copy-best"):
        return tracks
    wanted = {bibliographic(code) for code in languages}
    return [track for track in tracks if (bibliographic(language_code(track)) or "und") in wanted]


def audio_plan(row, encoding):
    audio = row["audio"]
    selected = row.get("selectedAudio")
    if selected is not None:
        audio = [track for track in audio if str(track["index"]) in selected]
    else:
        candidates = matching_audio(audio, encoding.audio, encoding.audio_languages)
        if audio and not candidates:
            raise ValueError(tr("No audio tracks match the selected languages in {v0}. Change the queue languages or choose tracks for this file.").format(
                v0=Path(row["path"]).name))
        audio = candidates
        if encoding.audio == "copy-best":
            best = best_audio(audio)
            audio = [best] if best is not None else []
    default_codec = "copy" if encoding.audio == "copy-best" else encoding.audio
    plan = []
    for track in audio:
        settings = selected[str(track["index"])] if selected is not None else {}
        codec = settings.get("codec", "default")
        if codec == "default" and default_codec == "copy" and encoding.audio_passthrough and \
                track.get("codec_name") not in encoding.audio_passthrough:
            plan.append((track, encoding.audio_fallback, 0, 0))
        elif codec == "default":
            plan.append((track, default_codec, encoding.audio_channels, encoding.audio_bitrate))
        else:
            plan.append((track, codec, settings.get("channels", 0), settings.get("bitrate", 0)))
    # MKV and MP4 cannot hold Blu-ray or DVD PCM as it is, so a kept copy becomes lossless FLAC.
    plan = [(track, "flac", 0, 0) if codec == "copy" and track.get("codec_name") in ("pcm_bluray", "pcm_dvd")
            else (track, codec, channels, bitrate) for track, codec, channels, bitrate in plan]
    if encoding.container == "mp4" and any(codec == "copy" and track.get("codec_name") == "truehd"
                                           for track, codec, _, _ in plan):
        raise ValueError(tr("Use MKV to pass through TrueHD audio."))
    return plan


def output_language(track, encoding, chosen=""):
    """The language an audio track is written with: one chosen for the track, then the queue's language when it
    replaces all, then the source's own, then the queue's language for tracks without one."""
    if chosen:
        return chosen
    if encoding.audio_language and encoding.audio_language_mode == "all":
        return encoding.audio_language
    return language_code(track).lower() or encoding.audio_language


def output_subtitle_language(track, encoding):
    """The language written for a subtitle: queue override for all, source language, then missing-only override."""
    if encoding.subtitle_language and encoding.subtitle_language_mode == "all":
        return encoding.subtitle_language
    return language_code(track).lower() or encoding.subtitle_language


def audio_layout(track, codec, channels, bitrate):
    source_channels = track.get("channels") or 0
    if not channels and codec in ("mp3", "eac3") and source_channels > AUDIO_CHANNELS[codec][-1]:
        channels = AUDIO_CHANNELS[codec][-1]
    count = channels or source_channels
    if not bitrate:
        if codec == "opus":
            bitrate = 96 if count == 1 else 160 if count <= 2 else min(510, count * 64)
        elif codec == "eac3":
            bitrate = 192 if count <= 2 else 640
    return channels, count, bitrate


def output_filename(row, encoding):
    return f'{row.get("outputStem") or row.get("stem") or Path(row["name"]).stem}.{encoding.container}'


TEXT_SUBTITLE_CODECS = frozenset(("ass", "ssa", "subrip", "srt", "text", "webvtt", "mov_text"))
SIDECAR_SUFFIXES = frozenset((".srt", ".ass", ".ssa", ".vtt"))


def sidecar_name(stem, path):
    """`path`'s subtitle name moved to `stem`, keeping its language and flags: Movie.en.cc.srt is Film.en.cc.srt."""
    from .core import split_subtitle_name

    tags = split_subtitle_name(path.name)[1]
    return f"{stem}{'.' + tags if tags else ''}{path.suffix.lower()}"


def plain_details(details):
    """`details` as plain JSON values, {} when there are none, or None when they aren't plain or are too big."""
    if not details:
        return {}
    try:
        text = json.dumps(details)
    except (TypeError, ValueError):
        return None
    return json.loads(text) if isinstance(details, dict) and len(text) <= 65536 else None


def matching_subtitles(row, mode):
    return [track for track in row.get("subtitleTracks", ()) if mode == "copy"
            or (mode == "forced" and track.get("disposition", {}).get("forced"))]


def subtitles_matching_audio(row, encoding, tracks):
    """Best effort: the `tracks` in the languages of the audio `encoding` keeps from `row`. Subtitles without a
    language stay, and so do all of them when no kept audio track has a language or the audio can't be worked out."""
    try:
        audio = [track for track, *_ in audio_plan(row, encoding)]
    except (KeyError, TypeError, ValueError):
        return list(tracks)
    languages = {bibliographic(language_code(track)) for track in audio} - {""}
    if not languages:
        return list(tracks)
    return [track for track in tracks if bibliographic(language_code(track)) in languages | {""}]


def subtitle_plan(row, encoding):
    """Return explicit subtitle mappings, or None for the API 1 legacy all-MKV mapping."""
    selection = row.get("selectedSubtitles")
    if selection is None and encoding.subtitle_mode == "legacy":
        return None if encoding.subtitles else []
    plan = []
    tracks = matching_subtitles(row, encoding.subtitle_mode) if selection is None else row.get("subtitleTracks", ())
    if selection is None and encoding.subtitle_match_audio:
        tracks = subtitles_matching_audio(row, encoding, tracks)
    for track in tracks:
        index = str(track["index"])
        if selection is not None and index not in selection:
            continue
        codec = track.get("codec_name", "")
        if encoding.container == "mp4" and codec not in TEXT_SUBTITLE_CODECS:
            raise ValueError(tr("MP4 cannot keep this subtitle track ({v0}). Choose MKV or exclude the track.").format(
                v0=codec or tr("Unknown subtitle format")))
        output_codec = ("copy" if codec == "mov_text" else "mov_text") if encoding.container == "mp4" else (
            "srt" if codec == "mov_text" else "copy")
        flags = selection[index] if selection is not None else None
        plan.append((track, output_codec, flags))
    return plan


def video_filters(row, encoding):
    """The FFmpeg video filter chain for `encoding`: detelecine, deinterlace, crop, deblock, denoise, rotate and flip,
    scale, sharpen, and grayscale, in that order."""
    chain = []
    if encoding.detelecine:
        chain.append("pullup")
    if encoding.deinterlace != "off":
        chain.append(f"bwdif=mode=send_frame:deint={encoding.deinterlace}")
    crop = crop_box(row, encoding)
    if crop:
        top, bottom, left, right = crop
        chain.append(f"crop=iw-{left + right}:ih-{top + bottom}:{left}:{top}")
    if encoding.deblock != "off":
        chain.append(f"deblock=filter={encoding.deblock}")
    if encoding.denoise != "off":
        chain.append(DENOISE_FILTERS[encoding.denoise_method][encoding.denoise])
    if encoding.rotate:
        chain.append(ROTATE_FILTERS[encoding.rotate])
    if encoding.flip:
        chain.append("hflip")
    if encoding.anamorphic == "none":
        chain.append(f"scale=trunc(iw*sar/2)*2:ih:flags={encoding.scaler},setsar=1")
    if not encoding.max_width and encoding.scaler == "bicubic":
        height = f"min(ih\\,{encoding.max_height})" if encoding.max_height else "ih"
        chain.append(f"scale=-2:trunc({height}/2)*2")
    else:
        width = f"min(iw\\,{encoding.max_width})" if encoding.max_width else "iw"
        height = f"min(ih\\,{encoding.max_height})" if encoding.max_height else "ih"
        chain.append(f"scale=w={width}:h={height}:force_original_aspect_ratio=decrease:force_divisible_by=2"
                     f":flags={encoding.scaler}")
    if encoding.sharpen != "off":
        chain.append(SHARPEN_FILTERS[encoding.sharpen])
    if encoding.grayscale:
        chain.append("hue=s=0")
    return ",".join(chain)


def crop_box(row, encoding):
    """(top, bottom, left, right) pixels to crop, or None. Auto uses the borders found by `detect_crop`."""
    if encoding.crop == "custom":
        box = (encoding.crop_top, encoding.crop_bottom, encoding.crop_left, encoding.crop_right)
    elif encoding.crop == "auto":
        box = tuple(row.get("autoCrop") or (0, 0, 0, 0))
    else:
        return None
    width, height = row["video"].get("width") or 0, row["video"].get("height") or 0
    if width and height and (box[0] + box[1] >= height - 32 or box[2] + box[3] >= width - 32):
        raise ValueError(tr("The crop would leave too little of the picture in {v0}.").format(v0=Path(row["path"]).name))
    return box if any(box) else None


def detect_crop(path, duration, samples=6, timeout=60):
    """Black borders, as (top, bottom, left, right) even pixel counts, found at `samples` points through the video.
    Each side keeps the smallest border seen, so a bright scene is never cropped."""
    executable = crop_detector()
    found = []
    points = [duration * (index + 1) / (samples + 1) for index in range(samples)] if duration > 0 else [0]
    for point in points:
        result = subprocess.run([executable, "-hide_banner", "-nostdin", "-ss", f"{point:.3f}", "-i", str(path),
                                 "-map", "0:v:0", "-frames:v", "8", "-vf", "cropdetect=limit=24:round=2:reset=0",
                                 "-f", "null", "-"], capture_output=True, text=True, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        matches = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", result.stderr)
        if matches:
            found.append(tuple(map(int, matches[-1])))
    if not found:
        return (0, 0, 0, 0)
    width = max(match[0] + 2 * match[2] for match in found)
    height = max(match[1] + 2 * match[3] for match in found)
    top = min(match[3] for match in found)
    left = min(match[2] for match in found)
    bottom = min(height - match[1] - match[3] for match in found)
    right = min(width - match[0] - match[2] for match in found)
    return tuple(max(0, value - value % 2) for value in (top, bottom, left, right))


def rate_args(encoding, encoder, backend, preset, quality, pass_number=0, passlog=""):
    """Encoder arguments for constant quality or an average bitrate, and for the pass being run when it is two-pass."""
    bitrate = encoding.rate_control == "bitrate"
    rate = f"{encoding.video_bitrate}k"
    if backend == "software":
        if encoder == "libopenh264":
            return ["-rc_mode", "bitrate", "-b:v", rate] if bitrate else ["-rc_mode", "quality", "-qmin", str(quality), "-qmax", str(quality)]
        if encoder == "libkvazaar":
            return []
        if encoder == "libaom-av1":
            speed = {"veryfast": "8", "fast": "7", "medium": "6", "slow": "4", "veryslow": "2"}[preset]
            args = ["-cpu-used", speed] + (["-b:v", rate] if bitrate else ["-crf", str(quality), "-b:v", "0"])
        else:
            speed = ({"veryfast": "12", "fast": "10", "medium": "8", "slow": "5", "veryslow": "2"}[preset]
                     if encoder == "libsvtav1" else preset)
            args = ["-preset", speed] + (["-b:v", rate] if bitrate else ["-crf", str(quality)])
        if pass_number and encoder != "libx265":
            args += ["-pass", str(pass_number), "-passlogfile", passlog]
        return args
    if backend == "intel":
        return ["-preset", preset] + (["-b:v", rate] if bitrate else ["-global_quality", str(max(1, quality))])
    speed = {"veryfast": "p1", "fast": "p3", "medium": "p4", "slow": "p6", "veryslow": "p7"}[preset]
    args = ["-preset", speed, "-rc", "vbr"] + (["-b:v", rate] if bitrate else ["-cq", str(max(1, quality)), "-b:v", "0"])
    if encoding.two_pass:
        args += ["-multipass", "fullres"]
    return args


def two_pass_runs(encoding, encoder):
    """How many FFmpeg runs an encode takes: 2 for a software two-pass encode, else 1. NVIDIA GPUs make both passes
    in one run."""
    if not encoding.two_pass or encoding.backend == "nvidia":
        return 1
    if encoder not in TWO_PASS_SOFTWARE:
        raise ValueError(tr("Two-pass encoding needs software H.264, HEVC, or AV1 (libaom), or an NVIDIA GPU."))
    return 2


def encode_args(row, target, encoding, encoder, pixel, pass_number=0, passlog=""):
    """FFmpeg arguments that encode `row` to `target`. For a two-pass encode, `pass_number` 1 only analyses the video
    and writes the log at `passlog`; pass 2 makes the file."""
    container, quality, backend, preset = encoding.container, encoding.quality, encoding.backend, encoding.preset
    level = encoding.level
    video = row["video"]
    audio = audio_plan(row, encoding)
    selected = row.get("selectedAudio")
    analysing = pass_number == 1
    args = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats",
            "-protocol_whitelist", "file"]
    if encoding.align:
        args += ["-copyts", "-start_at_zero"]
    args += ["-i", row["path"]]
    chapter_input = "0" if encoding.keep_chapters else "-1"
    if encoding.keep_chapters and row.get("chaptersEdited") and not analysing:
        chapter_input = "1" if row["chapters"] else "-1"
        if chapter_input == "1":
            args += ["-protocol_whitelist", "pipe", "-f", "ffmetadata", "-i", "pipe:0"]
    args += ["-map_metadata:s:v:0", "0:s:v:0"]
    args += ["-map", f'0:{video["index"]}', "-vf", video_filters(row, encoding),
             "-c:v", encoder, "-pix_fmt", pixel]
    if analysing:
        audio = []
    for track, _, _, _ in audio:
        args += ["-map", f'0:{track["index"]}']
    # One codec for every track, unless tracks were chosen one by one or passthrough falls back for some.
    shared = selected is None and len({codec for _, codec, _, _ in audio}) == 1
    if shared:
        codec = audio[0][1]
        args += ["-c:a", AUDIO_ENCODERS.get(codec, codec)]
    for index, (track, codec, channels, bitrate) in enumerate(audio):
        settings = selected[str(track["index"])] if selected is not None else {}
        if not shared:
            args += [f"-c:a:{index}", AUDIO_ENCODERS.get(codec, codec)]
        if selected is not None:
            title = settings.get("title", "")
            if title:
                key = "handler_name" if container == "mp4" else "title"
                args += [f"-metadata:s:a:{index}", f"{key}={title}"]
        language = output_language(track, encoding, settings.get("language", ""))
        if language:
            args += [f"-metadata:s:a:{index}", f"language={language}"]
        channels, count, bitrate = audio_layout(track, codec, channels, bitrate)
        if channels:
            args += [f"-ac:a:{index}", str(channels)]
        filters = []
        if codec == "opus" and count == 6 and track.get("channel_layout") == "5.1(side)":
            filters.append("channelmap=FL-FL|FR-FR|FC-FC|LFE-LFE|SL-BL|SR-BR:5.1")
        if codec != "copy":
            if encoding.audio_drc != "off":
                filters.append(DRC_FILTERS[encoding.audio_drc])
            if encoding.audio_gain:
                filters.append(f"volume={encoding.audio_gain}dB")
        if filters:
            args += [f"-filter:a:{index}", ",".join(filters)]
        if bitrate:
            args += [f"-b:a:{index}", f"{bitrate}k"]
        elif codec == "mp3":
            args += [f"-q:a:{index}", "2"]
    args += ["-map_chapters", "-1" if analysing else chapter_input]
    if encoding.frame_rate == "vfr":
        args += ["-fps_mode", "passthrough"]
    elif encoding.frame_rate == "cfr":
        for key in ("avg_frame_rate", "r_frame_rate"):
            try:
                rate = Fraction(video.get(key) or "0")
            except (ValueError, ZeroDivisionError):
                continue
            if rate > 0:
                args += ["-r", str(rate)]
                break
        else:
            raise ValueError(tr("Could not determine the source frame rate. Use variable frame rate for this file."))
        args += ["-fps_mode", "cfr"]
    else:
        args += ["-r", encoding.frame_rate, "-fps_mode", "cfr"]
    for key, option in (("color_range", "color_range"), ("color_space", "colorspace"),
                        ("color_transfer", "color_trc"), ("color_primaries", "color_primaries")):
        if video.get(key) not in (None, "unknown", "unspecified", "reserved"):
            args += [f"-{option}", str(video[key])]
    if encoder == "libkvazaar":
        options = f"preset={preset}," + (f"bitrate={encoding.video_bitrate * 1000}"
                                         if encoding.rate_control == "bitrate" else f"qp={quality}")
        if level != "auto":
            options += f",level={level}"
        args += ["-kvazaar-params", options]
    args += rate_args(encoding, encoder, backend, preset, quality, pass_number, passlog)
    if encoding.tune != "none":
        args += ["-tune", encoding.tune]
    if encoding.profile != "auto":
        args += ["-profile:v", encoding.profile]
    advanced = parse_advanced_options(encoding.codec, backend, encoding.advanced_options)
    x265 = []
    if advanced and encoding.codec == "h264":
        args += ["-x264-params", ":".join(f"{key}={value}" for key, value in advanced)]
    elif advanced:
        x265.extend(f"{key}={value}" for key, value in advanced)
    if encoder == "libx265" and level != "auto":
        x265.append(f"level-idc={level}")
    if encoder == "libx265" and pass_number:
        x265 += [f"pass={pass_number}", f"stats={passlog}.log"]
    if x265:
        args += ["-x265-params", ":".join(x265)]
    if level != "auto" and encoder != "libx265":
        if encoder == "libsvtav1":
            args += ["-svtav1-params", f"level={level.replace('.', '')}"]
        elif backend == "intel":
            args += ["-level:v", level.replace(".", "")]
        elif backend == "nvidia" or encoder == "libx264":
            args += ["-level:v", level]
        elif encoder != "libkvazaar":
            raise ValueError(tr("The selected encoder does not support a manual video level."))
    if analysing:
        return args + ["-an", "-sn", "-f", "null", os.devnull]
    subtitles = subtitle_plan(row, encoding)
    if subtitles is None:
        args += ["-map", "0:s?", "-c:s", "copy"]
    else:
        for index, (track, codec, flags) in enumerate(subtitles):
            args += ["-map", f'0:{track["index"]}', f"-c:s:{index}", codec]
            language = output_subtitle_language(track, encoding)
            if language:
                args += [f"-metadata:s:s:{index}", f"language={language}"]
            if flags is not None:
                disposition = "+default" if flags["default"] else "-default"
                if container == "mkv":
                    disposition += "+forced" if flags["forced"] else "-forced"
                args += [f"-disposition:s:{index}", disposition]
    if container == "mp4":
        if encoding.fast_start:
            args += ["-movflags", "+faststart"]
        if encoding.align:
            args += ["-use_editlist", "1"]
    return args + ["-f", "matroska" if container == "mkv" else "mp4", str(target)]


def watched_output(path, chosen, save_directory):
    if not chosen.enabled or not save_directory or save_location_problem(save_directory) or not path.is_dir():
        return False
    directory = path.resolve()
    destination = Path(save_directory).resolve()
    for folder in chosen.folders:
        watched = Path(folder).resolve()
        if (directory == watched or watched in directory.parents) and (
                destination in watched.parents or (directory != destination and destination not in directory.parents)):
            return True
    return False


IDLE_STATS = {"file": "", "elapsed": -1.0, "remaining": -1.0, "fps": -1.0}


@lru_cache(maxsize=1)
def owns_source(plugin, identifier):
    """Whether the metadata source `identifier` is one `plugin` offers: its own ID, or "<plugin>.<key>"."""
    return plugin.metadata is not None and (identifier == plugin.identifier or identifier.startswith(plugin.identifier + "."))


def metadata_state(plugin, settings):
    """What a plugin window is told about its metadata sources: whether one of them is MediaFlo's preferred source,
    which one, and each source it offers as {"id", "key", "name"}."""
    from . import plugin_metadata

    preferred = appsettings.metadata_source(settings)
    offered = [{"id": found.identifier, "key": found.key, "name": found.name} for found in plugin_metadata.plugin_sources(plugin.identifier)]
    owned = owns_source(plugin, preferred)
    return {"preferredSource": owned, "preferredSourceKey": preferred.partition(".")[2] if owned else "", "metadataSources": offered}


# The controls plugins import from MediaFlo.PluginControls 1.0, so every plugin looks and behaves like MediaFlo.
PLUGIN_CONTROLS = ("FastWheel", "MediaScrollBar", "MediaProgressBar", "SplitPane", "StatusPill",
                   "plugin/Glyph", "plugin/Hint", "plugin/Labeled", "plugin/Card", "plugin/FormTextField",
                   "plugin/ActionButton", "plugin/FormSelect", "plugin/FormSwitch", "plugin/StatusDot",
                   "plugin/EmptyState", "plugin/AboutButton", "plugin/HistoryList", "plugin/TabStrip")
MESSAGE_LEVELS = ("info", "good", "warning", "bad")


def register_plugin_controls():
    for path in PLUGIN_CONTROLS:
        qmlRegisterType(QUrl.fromLocalFile(str(QML_DIR / f"{path}.qml")), "MediaFlo.PluginControls", 1, 0, path.rsplit("/", 1)[-1])


class TranscoderDialog(WindowSizes, QuickDialog):
    previewsChanged = Signal()
    pluginSettingsSaved = Signal()

    def __init__(self, plugin, settings, parent=None):
        super().__init__(plugin.name, parent, size=(988, 700))
        self.settings = settings
        self.defaults_key = f"plugins/{plugin.identifier}/transcode_defaults"
        self.destination_options_key = f"plugins/{plugin.identifier}/destination_options"
        self.plugin_settings_key = f"plugins/{plugin.identifier}/settings"
        self.geometry_key = f"plugins/{plugin.identifier}/window_geometry"
        self.size_name_key = f"plugins/{plugin.identifier}/window_size"
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        # Its own taskbar button on Windows, with its own progress, rather than one shared with the main window.
        if sys.platform == "win32":
            self.setProperty(pickers.STANDALONE, True)
        if plugin.logo is not None:
            self.setWindowIcon(QIcon(str(plugin.logo)))
        self.taskbar_identity = False
        self.taskbar = None
        self.presets_key = f"plugins/{plugin.identifier}/transcode_presets"
        self.scan = None
        self.verify = None
        self.crop_worker = None
        self.passlog = ""
        self.pass_number = 0
        self.preview_worker = None
        self.destination_worker = None
        self.destination_transfer = None
        self.destination_plugin = None
        self.destination_options = {}
        self.destination_staging = None
        self.preview_path = ""
        # Sidecar subtitles: the local encode of each source published so far, those waiting for theirs, and those
        # MediaFlo placed, which it may replace.
        self.encoded_outputs = {}
        self.waiting_sidecars = {}
        self.placed_sidecars = set()
        self._previews = []
        self._preview_cache: dict[str, list[dict[str, str]]] = {}
        self.process = QProcess(self)
        self.chapter_input = b""
        self.process.started.connect(self._write_chapters)
        self.process.started.connect(self._encoder_started)
        self.process.readyReadStandardOutput.connect(self._progress)
        self.process.readyReadStandardError.connect(self._errors)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.plugin_icon = plugin.icon
        self.plugin = plugin
        # The least length, in seconds, of the videos a watch-folder scan keeps; None for a scan someone asked for.
        self.watch_scan = None
        # A note about a restored queue, shown once the scan of its changed videos ends.
        self.restore_note = ""
        self.upload_worker = None
        # What the plugin lets MediaFlo on the user's other computers see and do, and its answer to the last request.
        self.remote_panel = None
        self.remote_reply = None
        self.remote_handling = False
        self.pending = []
        self.partial = None
        self.cancelled = False
        self.active_time = 0.0
        self.resumed_at = None
        self.frames = 0
        saved = settings.value(self.defaults_key, {})
        defaults, notice = {}, ""
        if not isinstance(saved, dict):
            saved = {}
            notice = tr("Saved encoding defaults could not be loaded.")
        if "encoding" in saved:
            try:
                defaults = asdict(Encoding(**saved["encoding"]))
            except (TypeError, ValueError):
                notice = tr("Saved encoding defaults could not be loaded.")
        stored_presets = settings.value(self.presets_key, {})
        presets, preset_notice = {}, ""
        try:
            if not isinstance(stored_presets, dict):
                raise ValueError
            for name, options in stored_presets.items():
                name = self._preset_name(name, presets)
                presets[name] = asdict(Encoding(**options))
        except (TypeError, ValueError):
            presets = {}
            preset_notice = tr("Saved encoding presets could not be loaded.")
        destination_options = settings.value(self.destination_options_key, {})
        if not isinstance(destination_options, dict):
            destination_options = {}
        plugin_settings = settings.value(self.plugin_settings_key, {})
        if not isinstance(plugin_settings, dict):
            plugin_settings = {}
        output = saved.get("output", "")
        if not isinstance(output, str) or (output and not self._watched(Path(output))):
            output = ""
            notice = tr("The saved output folder is no longer available to Automation.")
        if not output:
            output = next((folder for folder in automation.options(settings).folders if self._watched(Path(folder))), "")
        languages = [{**option, "code": option["code"] or "und"} for option in language_options()]
        audio_options = {codec: {"channels": list(channels), "bitrates": list(AUDIO_BITRATES.get(codec, ()))}
                         for codec, channels in AUDIO_CHANNELS.items()}
        selected_destination = getattr(parent, "selected_destination_plugin", lambda: None)()
        self.set_state(inputs=[], output=output, destinationName=selected_destination.name if selected_destination else "",
                       busy=False, encoding=False, canPause=False, paused=False, stopping=False,
                       status="", statusLevel="ready", progress=-1, defaults=defaults,
                       languages=languages, videoLevels={codec: list(levels) for codec, levels in VIDEO_LEVELS.items()},
                       audioOptions=audio_options, defaultsNotice=notice, previewStatus="", pluginVersion=plugin.version,
                       pluginName=plugin.name, pluginRepository=f"https://github.com/{plugin.updates}" if plugin.updates else "",
                       pluginUpdate=getattr(parent, "known_plugin_update", lambda _plugin: {})(plugin),
                       message={"text": "", "level": "info", "serial": 0, "milliseconds": 0},
                       hostWords={"about": tr("About %1"), "aboutVersion": tr("About %1 %2"),
                                  "updateAvailable": tr("Version %1 is available."), "update": tr("Update…"),
                                  "today": tr("Today"), "yesterday": tr("Yesterday"), "undated": tr("Undated"),
                                  "expand": tr("Expand"), "collapse": tr("Collapse")},
                       fullScreen=False, maximized=False, windowSize="standard", userPresets=presets,
                       destinationOptions=destination_options, pluginSettings=plugin_settings,
                       subtitleSettings=plugin_upload.subtitle_settings(settings), subtitlePictures=True,
                       presetNotice=preset_notice, encodeStats=IDLE_STATS, audioLanguageOverride=True, pictureFilters=True, autoDeinterlace=True,
                       scanning=False, addWhileEncoding=True, subtitleLanguageOverride=True, editWhileEncoding=True,
                       canUpload=plugin.upload is not None,
                       uploadSelected=plugin.upload is not None and settings.value(plugin_upload.SETTING, "", type=str) == plugin.identifier,
                       uploadTargets=True, uploadTarget=settings.value(plugin_upload.TARGET_SETTING, "", type=str),
                       secretsAvailable=(plugin.upload is not None or plugin.metadata is not None) and keystore.secrets_available(),
                       canSupplyMetadata=plugin.metadata is not None,
                       **metadata_state(plugin, settings),
                       uploadAction={"name": "", "running": False, "ok": True, "text": "", "progress": -1},
                       canRunActions=plugin_upload.action_path(plugin) is not None,
                       canReportActivity=True, pluginActivity="", activityProgress=-1, menuRequest={"id": "", "serial": 0},
                       watchesInputs=True, badge=plugin.badge, inputWatch=plugin_watch.load(settings, plugin.identifier),
                       watchedInputs={"serial": 0, "paths": [], "skipped": 0}, app=self._app_state(),
                       canSendFiles=True, receivesFiles=plugin.receives, acceptsFiles=accepts_files(settings, plugin), pluginsIsolated=plugins_isolated(settings),
                       receivedFiles={"serial": 0, "from": "", "fromName": "", "paths": [], "details": {}},
                       canOpenPlugins=True, sidecars=True, pluginOptions=True, subtitleMatchAudio=True, queueMemory=True,
                       remoteControl=True, remoteFolders=True, remoteRequest={"serial": 0, "kind": "", "key": "", "value": None, "paths": [], "items": []})
        register_plugin_controls()
        self.taskbar = self._taskbar()
        if self.taskbar is not None:
            self.changed.connect(self.update_taskbar)
        view = self.show_qml(plugin.entry, transcoder=self)
        self._add_message_toast(view)
        width, height = view.root.implicitWidth(), view.root.implicitHeight()
        self.standard_size = QSize(round(width) if width > 0 else self.width(), round(height) if height > 0 else self.height())
        if width > 0 or height > 0:
            self.resize(self._fitted(self.standard_size))
        geometry = settings.value(self.geometry_key, QByteArray())
        if isinstance(geometry, QByteArray) and not geometry.isEmpty():
            self.restoreGeometry(geometry)
            if self.isFullScreen():
                self.setWindowState(self.windowState() & ~Qt.WindowState.WindowFullScreen)
        # A preset reopens at its size now, which a plugin update may have changed since the window was closed.
        if settings.value(self.size_name_key, "") in ("small", "standard", "large"):
            self.resize(self._preset_size(settings.value(self.size_name_key)))
        self._sync_window_state()

    def set_destination_name(self, name):
        self.set_state(destinationName=name)

    @Slot("QVariantMap", result=bool)
    def saveDestinationOptions(self, options):
        if self.state["busy"]:
            return False
        self.settings.setValue(self.destination_options_key, dict(options))
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.set_state(status=tr("Could not save destination settings."), statusLevel="error")
            return False
        self.set_state(destinationOptions=dict(options), status=tr("Destination settings saved."), statusLevel="ready")
        return True

    def set_upload_selected(self, identifier):
        self.set_state(uploadSelected=self.plugin.upload is not None and identifier == self.plugin.identifier,
                       uploadTarget=self.settings.value(plugin_upload.TARGET_SETTING, "", type=str))

    @Slot(bool, result=bool)
    def setPreferredSource(self, preferred):
        """Make this plugin's metadata source MediaFlo's preferred one, searched first and winning ties, or, with
        `preferred` false, hand that back to TMDB. A plugin with several SOURCES keeps whichever of its own is
        preferred, or offers its first. The user can change it again in Settings → Matching & metadata."""
        from . import plugin_metadata

        if not preferred:
            return self.preferSource("")
        plugin_metadata.sync(self.settings)
        current = self.settings.value("metadata/source", "tmdb", type=str)
        offered = plugin_metadata.plugin_sources(self.plugin.identifier)
        if any(found.identifier == current for found in offered):
            return True
        return self.prefer(offered[0]) if offered else self.cannot_supply()

    @Slot(str, result=bool)
    def preferSource(self, key):
        """Make the source under `key` in this plugin's SOURCES MediaFlo's preferred one, or with "" hand the
        preference back to TMDB if one of this plugin's sources has it."""
        from . import plugin_metadata

        if self.plugin.metadata is None:
            return False
        current = self.settings.value("metadata/source", "tmdb", type=str)
        if key == "":
            if owns_source(self.plugin, current):
                self.settings.setValue("metadata/source", "tmdb")
        else:
            plugin_metadata.sync(self.settings)
            found = next((found for found in plugin_metadata.plugin_sources(self.plugin.identifier) if found.key == key), None)
            return self.prefer(found) if found is not None else self.cannot_supply()
        self.set_state(**metadata_state(self.plugin, self.settings))
        return True

    def prefer(self, found):
        self.settings.setValue("metadata/source", found.identifier)
        self.set_state(**metadata_state(self.plugin, self.settings))
        return True

    def cannot_supply(self):
        self.set_state(status=tr("{v0} cannot supply metadata until it loads without errors.").format(v0=self.plugin.name), statusLevel="error")
        return False

    @Slot(str, str, result=bool)
    def saveSecret(self, name, value):
        """Keep a password or passphrase in the system keyring, or forget it when `value` is empty."""
        try:
            saved = keystore.save_secret(self.plugin.identifier, name, value)
        except ValueError as error:
            self.set_state(status=str(error), statusLevel="error")
            return False
        if not saved:
            self.set_state(status=tr("No system keyring is available, so the secret was not saved."), statusLevel="error")
        return saved

    @Slot(str, result=bool)
    def hasSecret(self, name):
        try:
            return bool(keystore.load_secret(self.plugin.identifier, name))
        except ValueError:
            return False

    @Slot(str)
    @Slot(str, float)
    def setActivity(self, text, progress=-1.0):
        """What the plugin is doing in the background, such as "Uploading 3 files · 42 MB/s", or "" when it is done,
        and how far along it is, from 0 to 1, or -1 when not known. While set, MediaFlo's status line and the taskbar
        show it, and quitting MediaFlo asks before it stops the work."""
        text = text.strip()[:200] if isinstance(text, str) else ""
        fraction = plugin_upload.progress_fraction(progress) if text else None
        self.set_state(pluginActivity=text, activityProgress=-1 if fraction is None else fraction)

    @Slot("QVariantMap")
    def setRemote(self, description):
        """What the plugin lets the user see and do from MediaFlo on their other computers, through Remote access:
        {summary, items, settings, actions}, as docs/plugins.md describes. Call it again whenever any of it changes."""
        self.remote_panel = remote.clean_panel(description)

    @Slot(int, bool, str)
    def remoteDone(self, serial, ok, message):
        """The plugin's answer to remoteRequest `serial`: whether it was done, and what to tell the other computer."""
        if serial == self.state["remoteRequest"]["serial"]:
            self.remote_reply = {"serial": serial, "ok": bool(ok), "message": message.strip()[:500] if isinstance(message, str) else ""}

    def remote_request(self, request):
        """Pass a request from another computer to the plugin, after checking it against what the plugin offers:
        {"setting": key, "value": value} or {"action": key, "paths": [...], "items": [...]}. Returns (ok, message)."""
        name = self.plugin.name
        panel = self.remote_panel
        if panel is None:
            return False, tr("This version of {v0} cannot be controlled from another computer. Update {v0}.").format(v0=name)
        serial = self.state["remoteRequest"]["serial"] + 1
        if "browse" in request:
            setting = next((setting for setting in panel["settings"] if setting["key"] == request["browse"]), None)
            if setting is None or setting["type"] != "folder" or not setting.get("browse") or not setting["enabled"]:
                return False, tr("{v0} cannot list folders now.").format(v0=name)
            path = request.get("path")
            if not isinstance(path, str) or len(path) > 2000:
                return False, tr("Choose a folder by its full path.")
            payload = {"serial": serial, "kind": "browse", "key": setting["key"], "value": path, "paths": [], "items": []}
            done = ""
        elif "setting" in request:
            setting = next((setting for setting in panel["settings"] if setting["key"] == request["setting"]), None)
            if setting is None or not setting["enabled"]:
                return False, tr("{v0} cannot change that now.").format(v0=name)
            value = remote.setting_value(setting, request.get("value"))
            if value is None:
                return False, tr("{v0} cannot be set to that.").format(v0=setting["label"])
            payload = {"serial": serial, "kind": "setting", "key": setting["key"], "value": value, "paths": [], "items": []}
            done = tr("Changed {v0}.").format(v0=setting["label"])
        else:
            action = next((action for action in panel["actions"] if action["key"] == request.get("action")), None)
            if action is None or not action["enabled"]:
                return False, tr("{v0} cannot do that now.").format(v0=name)
            paths = []
            if action["pick"]:
                given = request.get("paths")
                paths = [str(Path(path)) for path in given if isinstance(path, str) and path] if isinstance(given, list) else []
                wanted = Path.is_dir if action["pick"] == "folder" else Path.exists
                missing = [path for path in paths if not Path(path).is_absolute() or not wanted(Path(path))]
                if not paths or missing:
                    return False, tr("Choose what {v0} should use on this computer.").format(v0=action["label"]) if not paths \
                        else tr("{v0} is not on this computer.").format(v0=missing[0])
            items = []
            if action["items"]:
                known = {item["id"] for item in panel["items"]}
                given = request.get("items")
                items = [item for item in given if item in known] if isinstance(given, list) else []
                if not items:
                    return False, tr("Choose the files for {v0} first.").format(v0=action["label"])
            payload = {"serial": serial, "kind": "action", "key": action["key"], "value": None, "paths": paths, "items": items}
            done = tr("Sent “{v0}” to {v1}.").format(v0=action["label"], v1=name)
        self.remote_reply = None
        # Nobody may be at this computer: MediaFlo's own questions, such as Clear queue's, are taken as answered, since
        # the other computer asked with the action's `confirm`.
        self.remote_handling = True
        try:
            self.set_state(remoteRequest=payload)
        finally:
            self.remote_handling = False
        reply = self.remote_reply
        if reply is not None and reply["serial"] == serial:
            return reply["ok"], reply["message"] or (done if reply["ok"] else tr("{v0} could not do that.").format(v0=name))
        return True, done

    def activity_fraction(self):
        """How far along the plugin's own work is, from 0 to 1; taskbar_progress.BUSY when it is working but cannot
        say; None when it is idle. Its encodes first, then what it reported with setActivity, then its background
        transfers."""
        state = self.state
        if state.get("busy"):
            progress, total = state.get("progress", -1), state.get("batchTotal", 0)
            if progress < 0 and not state.get("paused"):
                return TASKBAR_BUSY
            value = max(0, progress) / 100
            return (state.get("batchIndex", 1) - 1 + value) / total if total else value
        if state.get("pluginActivity"):
            fraction = state.get("activityProgress", -1)
            return fraction if fraction >= 0 else TASKBAR_BUSY
        if self.plugin.identifier in plugin_upload.background_activity():
            return plugin_upload.background_progress().get(self.plugin.identifier, TASKBAR_BUSY)
        return None

    def update_taskbar(self, force=False):
        if self.taskbar is not None:
            self.taskbar.update(self.activity_fraction(), force=force)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_subtitle_settings()
        self._claim_taskbar_identity()
        QTimer.singleShot(0, self, lambda: self.update_taskbar(force=True))

    def _claim_taskbar_identity(self):
        """On Windows, a plugin that can be an app gets a taskbar button of its own, with its own icon, instead of
        being stacked under MediaFlo's; pinning it opens the plugin."""
        if sys.platform != "win32" or not self.plugin.app or self.taskbar_identity:
            return
        from . import windows_identity

        self.taskbar_identity = True
        try:
            icon = plugin_apps.save_icon(self.plugin, ".ico")
            windows_identity.set_window(self.winId(), windows_identity.app_id(self.plugin), self.plugin.name,
                                        subprocess.list2cmdline(plugin_apps.command(self.plugin.identifier)),
                                        str(icon) if icon else "")
        except OSError as error:
            logger.warning("Could not give %s its own taskbar button: %s", self.plugin.name, error)

    def work_in_progress(self):
        """Short descriptions of the work quitting MediaFlo would stop, or [] when the plugin is idle."""
        work = []
        if self.state.get("encoding"):
            work.append(tr("encoding videos"))
        elif self.state.get("scanning") or self.scan is not None:
            work.append(tr("reading video files"))
        if self.destination_worker is not None:
            work.append(tr("sending an encode to {v0}").format(v0=self.state.get("destinationName") or tr("its destination")))
        if self.upload_worker is not None and not self.state.get("pluginActivity"):
            work.append(tr("talking to its server") if self.plugin.upload is not None else tr("working"))
        if self.state.get("pluginActivity"):
            work.append(self.state["pluginActivity"])
        if not work and self.state.get("busy"):
            work.append((self.state.get("status") or tr("working"))[:120])
        return work

    def abandon_work(self):
        """Stop everything at once because MediaFlo is quitting: the encode, a scan, and any transfer."""
        if self.scan is not None:
            self.scan.cancel()
        self.cancelled = True
        for worker in (self.destination_worker, self.upload_worker):
            if worker is not None:
                worker.cancel()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(3000)

    @Slot(str, str, result=str)
    def chooseFile(self, title, start):
        """A file the user picks, such as an SSH key, or "" when they cancel. `start` is a folder or file to begin in;
        "~" means the home folder."""
        start = os.path.expanduser(start or "~")
        return pickers.file(title.strip()[:100] or tr("Choose a file"), start) or ""

    @Slot(bool, result=str)
    def defaultFolder(self, ask):
        """MediaFlo's default folder, the one Settings scans on start, such as for files a plugin downloads. When none
        is set, or it is gone, and `ask` is true, the user picks one, which then becomes that folder. "" when there is
        none."""
        folder = self.settings.value("session/scan_folder", "", type=str).strip()
        if folder and Path(folder).is_dir():
            return folder
        if not ask:
            return ""
        chosen = pickers.folder(tr("Choose MediaFlo's default folder"), str(Path.home()))
        if not chosen:
            return ""
        self.settings.setValue("session/scan_folder", chosen)
        self.settings.sync()
        self.set_state(status=tr("{v0} is now MediaFlo's default folder, scanned each time MediaFlo opens. Change it in "
                                 "Settings → File list.").format(v0=chosen), statusLevel="ready")
        return chosen

    @Slot(result=str)
    def automationFolder(self):
        """The first folder Automation watches and applies files from, or "" when Automation is off or watches none.
        Files a plugin puts there are applied, and uploaded, without anyone adding them."""
        chosen = automation.options(self.settings)
        if not chosen.enabled:
            return ""
        return next((folder for folder in chosen.folders if Path(folder).is_dir()), "")

    @Slot(str, str, result=str)
    def chooseFolder(self, title, start):
        """Pick a folder, starting in `start` when it exists; "" when cancelled."""
        return pickers.folder(title or tr("Choose a folder"), start if start and Path(start).is_dir() else self._input_start()) or ""

    @Slot("QVariantMap", result=str)
    def setInputWatch(self, options):
        """Save the plugin's watch folder: {enabled, folder, minMinutes}. With each Automation look, videos that
        have finished arriving there are added to the queue and reported in state.watchedInputs. Returns "" when
        saved, else why not; a folder Automation watches, or the save location, cannot be watched."""
        current = plugin_watch.load(self.settings, self.plugin.identifier)
        watch = {**current, **{key: options[key] for key in ("enabled", "folder", "minMinutes") if key in options}}
        try:
            watch["minMinutes"] = max(0, int(watch["minMinutes"]))
        except (TypeError, ValueError):
            return tr("The least length must be a number of minutes.")
        watch["enabled"] = watch["enabled"] is True
        watch["folder"] = str(watch["folder"] or "")
        if watch["enabled"] or watch["folder"]:
            problem = plugin_watch.folder_problem(watch["folder"], automation.options(self.settings),
                                                  self.settings.value("output/directory", "", type=str).strip())
            if problem:
                return problem
        self.settings.setValue(plugin_watch.setting_key(self.plugin.identifier), watch)
        self.settings.sync()
        self.set_state(inputWatch=watch)
        return ""

    def _taskbar(self):
        """The window's own taskbar progress: its own button on Windows, and its own app launcher entry on Linux once
        it is added as an app. Elsewhere MediaFlo's progress shows the plugin's work."""
        if sys.platform == "win32":
            return TaskbarProgress(self)
        if self.plugin.app and plugin_apps.supported() and plugin_apps.added(self.plugin):
            return TaskbarProgress(self, desktop=plugin_apps.entry_path(self.plugin).stem)
        return None

    def _app_state(self):
        return {"supported": self.plugin.app and plugin_apps.supported(),
                "added": self.plugin.app and plugin_apps.supported() and plugin_apps.added(self.plugin)}

    def refresh_app(self):
        self.set_state(app=self._app_state())
        if sys.platform != "win32":
            if self.taskbar is not None:
                self.taskbar.update(None)
                self.changed.disconnect(self.update_taskbar)
            self.taskbar = self._taskbar()
            if self.taskbar is not None:
                self.changed.connect(self.update_taskbar)
                self.update_taskbar(force=True)

    @Slot(bool, result=str)
    def setAppLauncher(self, on):
        """Add the plugin to the app launcher, so it opens on its own with MediaFlo in the system tray, or remove it.
        Needs "app": true in plugin.json. Returns "" when done, else why not; state.app says whether it is added."""
        if not self.plugin.app:
            return tr("{v0} cannot be opened as an app.").format(v0=self.plugin.name)
        change = getattr(self.owner, "set_plugin_app", None)
        if callable(change):
            problem = change(self.plugin, bool(on))
        else:
            try:
                plugin_apps.set_added(self.plugin, bool(on))
                problem = ""
            except OSError as error:
                problem = str(error)
        self.refresh_app()
        return problem

    @Slot("QVariantList", result=int)
    def badgeFiles(self, paths):
        """Show the plugin's badge beside these files in MediaFlo's file list, for files the plugin made itself. Files
        the plugin's encodes finish get the badge without this. Needs a badge in plugin.json; returns how many files
        were marked."""
        if not self.plugin.badge:
            return 0
        try:
            return plugin_badges.mark([path for path in paths if isinstance(path, str)], self.plugin.identifier)
        except OSError:
            return 0

    def receive_watched(self, paths, minimum_seconds=0):
        """Scan videos from the plugin's watch folder into the queue, keeping those at least `minimum_seconds` long.
        False when the window is busy with something other than encoding, so they are offered again later."""
        if not paths or self.scan is not None or (self.state["busy"] and not self.state["encoding"]):
            return False
        self.watch_scan = max(0, minimum_seconds)
        self._scan([str(path) for path in paths])
        if self.scan is None:
            self.watch_scan = None
        return self.scan is not None

    @Slot("QVariantList", result=bool)
    def addFiles(self, paths):
        """Add files or folders on this computer to MediaFlo's file list, as dropping them on the main window does.
        False when none exist or MediaFlo is busy."""
        found = [str(path) for path in paths if isinstance(path, str) and os.path.isabs(path) and os.path.exists(path)]
        add = getattr(self.owner, "add_paths", None)
        if not found or not callable(add) or getattr(self.owner, "busy", False):
            return False
        add(found)
        return True

    @Slot(result="QVariantList")
    def receivers(self):
        """The other enabled plugins that take files sent to them, as [{id, name}], for a "Send to" choice."""
        listed = getattr(self.owner, "plugin_receivers", None)
        return listed(self.plugin) if callable(listed) else []

    @Slot(str, "QVariantList", result=bool)
    @Slot(str, "QVariantList", "QVariantMap", result=bool)
    def sendFiles(self, identifier, items, details=None):
        """Send files or folders on this computer, given as file URLs or absolute paths, to the plugin `identifier`,
        which must list "receives" in its manifest. Its window opens hidden if it is closed. `details` is a small map
        of plain values the receiver gets with them, such as which video they belong to. False when the plugin doesn't
        take files, nothing given is on this computer, or `details` is not plain values of at most 64 KB. With no
        files at all, the details alone are sent, such as to say the work it was sent failed."""
        paths = self.localPaths(items)
        details = plain_details(details)
        if not paths and (items or not details):
            return False
        send = getattr(self.owner, "send_plugin_files", None)
        return details is not None and callable(send) and send(self.plugin, identifier, paths, details)

    @Slot(str, result=bool)
    def hasPlugin(self, identifier):
        """Whether the other plugin `identifier` is installed and on, such as to offer handing work to it."""
        installed = getattr(self.owner, "has_plugin", None)
        return identifier != self.plugin.identifier and callable(installed) and bool(installed(identifier))

    @Slot(str, result=bool)
    def openPlugin(self, identifier):
        """Open the window of the other enabled plugin `identifier`, as its button in MediaFlo's header does, such as
        to show what it made for this one. False when it isn't installed and on."""
        opener = getattr(self.owner, "open_plugin_id", None)
        return identifier != self.plugin.identifier and callable(opener) and bool(opener(identifier))

    @Slot(str, "QVariantList", result=bool)
    def addSidecars(self, source, items):
        """Put subtitle files (SRT, ASS, SSA, or WebVTT) beside the encode of `source`, a video in this window's queue,
        as files of their own, never inside it. Each is named after the encode with its own language and flags, so
        Movie.en.forced.srt beside Film.mp4 becomes Film.en.forced.srt. They are copied once the encode is published,
        or at once when it already is; sending a name again replaces the copy MediaFlo made, but never a file it didn't.
        False when no subtitle file given is on this computer or `source` is neither queued nor encoded here."""
        files = [Path(path) for path in self.localPaths(items)
                 if Path(path).suffix.lower() in SIDECAR_SUFFIXES and Path(path).is_file()]
        if not files or not isinstance(source, str) or not source:
            return False
        target = self.encoded_outputs.get(source)
        if target is not None:
            self._place_sidecars(target, files)
            return True
        if not any(row["path"] == source for row in self.state["inputs"]):
            return False
        waiting = self.waiting_sidecars.setdefault(source, {})
        for path in files:
            waiting[sidecar_name("", path)] = path
        return True

    def _place_sidecars(self, target, files):
        placed, problems = [], []
        for path in files:
            destination = target.with_name(sidecar_name(target.stem, path))
            key = os.path.normcase(str(destination))
            if destination.exists() and key not in self.placed_sidecars:
                problems.append(tr("{v0} is already there.").format(v0=destination.name))
                continue
            partial = None
            try:
                with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".mediaflo-", suffix=".part",
                                                 delete=False) as temporary:
                    partial = temporary.name
                    temporary.write(path.read_bytes())
                os.replace(partial, destination)
            except OSError as error:
                if partial is not None:
                    Path(partial).unlink(missing_ok=True)
                problems.append(tr("{v0}: {v1}").format(v0=destination.name, v1=error))
                continue
            self.placed_sidecars.add(key)
            placed.append(str(destination))
        if placed and self.plugin.badge:
            try:
                plugin_badges.mark(placed, self.plugin.identifier)
            except OSError:
                pass
        if problems:
            self.set_state(status="\n".join([tr("Some subtitles were not put beside {v0}:").format(v0=target.name)]
                                            + problems), statusLevel="warning")
        return placed

    @Slot(result=bool)
    def askToConnectPlugins(self):
        """Ask the user, in MediaFlo's own words, to let plugins send each other files. True when they are allowed,
        already or now; the plugin cannot allow it itself."""
        if not plugins_isolated(self.settings):
            return True
        ask = getattr(self.owner, "ask_connect_plugins", None)
        return bool(ask(self.plugin)) if callable(ask) else False

    @Slot(bool, result=bool)
    def setAcceptsFiles(self, accept):
        """Let other plugins send this one files, or stop them: the user's choice, which MediaFlo keeps and checks on
        every send. Only a plugin with "receives" in its manifest can accept. Returns the saved choice."""
        accept = bool(accept) and self.plugin.receives
        self.settings.setValue(f"plugins/{self.plugin.identifier}/accepts_files", accept)
        self.settings.sync()
        self.set_state(acceptsFiles=accept)
        return accept

    def receive_files(self, sender, paths, details=None):
        """Tell the plugin another plugin sent it `paths`, with the sender's `details`; it decides what to do."""
        previous = self.state["receivedFiles"]
        self.set_state(receivedFiles={"serial": previous["serial"] + 1, "from": sender.identifier,
                                      "fromName": sender.name, "paths": list(paths), "details": dict(details or {})})

    @Slot("QVariantList", result="QVariantList")
    def localPaths(self, items):
        """The files and folders on this computer among `items`, which are file URLs, such as a DropArea's
        drop.urls, or absolute paths. Others, such as web links and missing files, are left out."""
        found = []
        for item in items or []:
            if isinstance(item, QUrl):
                path = item.toLocalFile() if item.isLocalFile() else ""
            elif isinstance(item, str):
                url = QUrl(item)
                path = url.toLocalFile() if url.isLocalFile() else item
            else:
                path = ""
            if path and os.path.isabs(path) and os.path.exists(path) and path not in found:
                found.append(path)
        return found

    @Slot("QVariantList", result=bool)
    def queueFiles(self, items):
        """Add files or folders, given as file URLs or absolute paths, to this window's queue as the Add buttons do,
        for example when they are dropped on it. False when none exist or the window is busy with something other
        than encoding."""
        paths = self.localPaths(items)
        if not paths or self.scan is not None or (self.state["busy"] and not self.state["encoding"]):
            return False
        self._scan(paths)
        return self.scan is not None

    def _input_start(self):
        """Where pickers for videos open: MediaFlo's default folder, else the main window's last folder."""
        start = getattr(self.owner, "input_directory", None)
        return self.defaultFolder(False) or (start() if callable(start) else str(Path.home()))

    @Slot(str, "QVariantMap", result=bool)
    def runUploadAction(self, name, options):
        """Run the upload adapter's or worker's action(name, options, host), such as testing a connection, on a worker
        thread. Its result appears in state.uploadAction."""
        if plugin_upload.action_path(self.plugin) is None or self.upload_worker is not None:
            return False
        try:
            module = plugin_upload.load_actions(self.plugin)
            if not callable(getattr(module, "action", None)):
                raise ValueError(tr("{v0} has no actions.").format(v0=self.plugin.name))
        except ValueError as error:
            self.set_state(uploadAction={"name": name, "running": False, "ok": False, "text": str(error), "progress": -1})
            return False
        self.upload_prompts = plugin_upload.Prompts(self)
        cancelled = threading.Event()

        def report(status, fraction, _speed):
            self.upload_worker.signals.detail.emit({"status": status, "progress": -1 if fraction is None else fraction})

        host = plugin_upload.UploadHost(self.plugin, report, cancelled, self.upload_prompts, background=True)
        options = dict(options)

        def run():
            result = module.action(name, options, host)
            return "" if result is None else str(result)

        worker = self.upload_worker = Worker(run)
        worker.control.cancel_event = cancelled
        worker.signals.detail.connect(lambda detail: self.set_state(uploadAction={
            "name": name, "running": True, "ok": True, "text": detail.get("status", ""), "progress": detail.get("progress", -1)}))
        worker.signals.finished.connect(lambda text: self._upload_action_done(name, True, text))
        worker.signals.failed.connect(lambda text: self._upload_action_done(name, False, text))
        self.set_state(uploadAction={"name": name, "running": True, "ok": True, "text": "", "progress": -1})
        worker.start()
        return True

    @Slot(str, "QVariantMap", result=bool)
    def runAction(self, name, options):
        """runUploadAction() under the name a worker plugin, which uploads nothing, would look for."""
        return self.runUploadAction(name, options)

    @Slot(str, "QVariantMap", result=str)
    def queryUpload(self, name, options):
        """The answer of the upload adapter's or worker's query(name, options, host), run at once on this thread, for
        what must be quick, such as the state of transfers the plugin runs in the background or pausing one. "" when it
        has no query() or it fails."""
        if plugin_upload.action_path(self.plugin) is None:
            return ""
        try:
            query = getattr(plugin_upload.cached_upload(self.plugin), "query", None)
            if not callable(query):
                return ""
            # Away from the window, so a plugin that is slow to answer, such as listing a large folder, never freezes
            # MediaFlo; one that takes longer than QUERY_TIMEOUT is answered with "" and left to finish on its own.
            asked = plugin_upload.QUERIES.submit(query, name, dict(options), plugin_upload.UploadHost(self.plugin, background=True))
            result = asked.result(timeout=plugin_upload.QUERY_TIMEOUT)
        except concurrent.futures.TimeoutError:
            self.set_state(status=tr("{v0} did not answer in time.").format(v0=self.plugin.name), statusLevel="error")
            return ""
        except Exception as error:
            self.set_state(status=tr("{v0}: {v1}").format(v0=self.plugin.name, v1=error), statusLevel="error")
            return ""
        return "" if result is None else str(result)

    @Slot(str, "QVariantMap", result=str)
    def queryAction(self, name, options):
        return self.queryUpload(name, options)

    @Slot("QVariantList", "QVariantList", result=bool)
    @Slot("QVariantList", "QVariantList", "QVariantMap", result=bool)
    def fixSubtitles(self, paths, fixes, pictures=None):
        """Open MediaFlo's Clean up subtitles window on the SRT files in `paths`, with the fixes named in `fixes` (keys
        such as "ocr" and "spelling") ticked, or the user's usual ones when none are. `pictures` maps an SRT file to a
        pictures.json listing the pictures its subtitles were read from, shown beside each subtitle. The changes kept
        are written with Undo, as from the main window. False when there is nothing to open, MediaFlo is busy, or it
        was cancelled."""
        from .subtitle_cleanup import FIXES, name_language

        owner = self.owner
        files = [Path(str(path)) for path in paths or []]
        files = [(path, name_language(path)) for path in files if path.suffix.lower() == ".srt" and path.is_file()]
        if not files or not hasattr(owner, "clean_up_subtitles"):
            return False
        chosen = {str(key) for key in fixes or [] if str(key) in FIXES} or set(appsettings.cleanup_fixes(self.settings))
        pictures = {str(path): str(index) for path, index in (pictures or {}).items() if index}
        return bool(owner.clean_up_subtitles(chosen, files=files, pictures=pictures))

    @Slot(str, "QVariantMap", result=str)
    def queryMetadata(self, name, options):
        """The answer of the metadata adapter's query(name, options, host), run at once on this thread, for what must
        be quick, such as how full its cache is or clearing it. The host is the one its sources get. "" when it has no
        query() or it fails."""
        if self.plugin.metadata is None:
            return ""
        from . import plugin_metadata

        try:
            module = plugin_metadata.cached_metadata(self.plugin)
            query = getattr(module, "query", None)
            if not callable(query):
                return ""
            offered = plugin_metadata.plugin_sources(self.plugin.identifier) or plugin_metadata.describe_all(
                self.plugin, module, self.state.get("pluginSettings") or {})
            if not offered:
                return ""
            result = query(name, dict(options), plugin_metadata.MetadataHost(offered[0]))
        except Exception as error:
            self.set_state(status=tr("{v0}: {v1}").format(v0=self.plugin.name, v1=error), statusLevel="error")
            return ""
        return "" if result is None else str(result)

    def request_menu(self, identifier):
        """Tell the plugin's QML which of its header button menu entries opened it; serial changes on each request."""
        self.set_state(menuRequest={"id": identifier, "serial": self.state["menuRequest"]["serial"] + 1})

    @Slot()
    def cancelUploadAction(self):
        if self.upload_worker is not None:
            self.upload_worker.cancel()

    @Slot()
    def cancelAction(self):
        self.cancelUploadAction()

    def _upload_action_done(self, name, ok, text):
        self.upload_worker = None
        self.set_state(uploadAction={"name": name, "running": False, "ok": ok, "text": text, "progress": -1})

    @Slot("QVariantMap", result=bool)
    def savePluginSettings(self, options):
        self.settings.setValue(self.plugin_settings_key, dict(options))
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.set_state(status=tr("Could not save plugin settings."), statusLevel="error")
            return False
        self.set_state(pluginSettings=dict(options))
        self.pluginSettingsSaved.emit()
        return True

    @Slot(str, str, result=bool)
    @Slot(str, str, bool, result=bool)
    def notify(self, title, message, sound=False):
        title, message = title.strip(), message.strip()
        if not 1 <= len(title) <= 100 or not 1 <= len(message) <= 500:
            self.set_state(status=tr("Plugin notifications need a title and message within the supported lengths."),
                           statusLevel="warning")
            return False
        notifier = getattr(self.owner, "notify_plugin", None)
        if callable(notifier):
            return bool(notifier(title, message, sound))
        if sound:
            QApplication.beep()
        self.set_state(status=f"{title}: {message}", statusLevel="ready")
        return True

    @Slot(str)
    @Slot(str, str)
    @Slot(str, str, int)
    def showMessage(self, text, level="info", milliseconds=4000):
        """Show a short note over the plugin's window, or in MediaFlo's status line while the window is hidden."""
        text = " ".join(str(text).split())[:300]
        level = level if level in MESSAGE_LEVELS else "info"
        serial = self.state["message"]["serial"] + 1
        self.set_state(message={"text": text, "level": level, "serial": serial,
                                "milliseconds": max(1500, min(int(milliseconds), 20_000))})
        if text and not self.isVisible():
            status_bar = getattr(self.owner, "statusBar", None)
            if callable(status_bar):
                status_bar().showMessage(f"{self.plugin.name}: {text}", max(1500, min(int(milliseconds), 20_000)))

    @Slot()
    def offerPluginUpdate(self):
        """Offer the update the About popup shows, with the same choices as MediaFlo's own update check."""
        update = self.state.get("pluginUpdate") or {}
        offer = getattr(self.owner, "offer_plugin_updates", None)
        if update.get("version") and callable(offer):
            offer([update])

    def _add_message_toast(self, view):
        root = view.root
        if not isinstance(root, QQuickItem):
            return
        component = QQmlComponent(view.engine(), QUrl.fromLocalFile(str(QML_DIR / "plugin" / "MessageToast.qml")))
        toast = component.create(view.rootContext())
        if toast is None:
            return
        toast.setParent(root)
        toast.setParentItem(root)
        self.message_toast = toast

    @Slot()
    def toggleFullScreen(self):
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._queue_window_state()
        elif event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._refresh_subtitle_settings()

    def _refresh_subtitle_settings(self):
        # MediaFlo's subtitle settings can change while the plugin is open.
        current = plugin_upload.subtitle_settings(self.settings)
        if self.state.get("subtitleSettings") != current:
            self.set_state(subtitleSettings=current)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._queue_window_state()

    def hideEvent(self, event):
        # Full screen is not reopened; the size before it is kept instead.
        if not self.isFullScreen():
            self.settings.setValue(self.geometry_key, self.saveGeometry())
            self.settings.setValue(self.size_name_key, self._window_size_name())
        super().hideEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.toggleFullScreen()
            return
        super().keyPressEvent(event)

    @Slot("QVariantMap")
    def saveDefaults(self, options):
        if self.state["busy"]:
            return
        try:
            encoding = Encoding.from_options(options)
            output = self.state["output"]
            if output and not self._watched(Path(output)):
                raise ValueError(tr("Choose an Automation watched folder before saving it as a default."))
        except (TypeError, ValueError) as error:
            self.set_state(defaultsNotice=str(error))
            return
        defaults = asdict(encoding)
        self.settings.setValue(self.defaults_key, {"encoding": defaults, "output": output})
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.set_state(defaultsNotice=tr("Could not save encoding defaults."))
            return
        self.set_state(defaults=defaults, defaultsNotice=tr("Defaults saved."))

    @staticmethod
    def _preset_name(name, presets, *, previous=""):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or not name.isprintable():
            raise ValueError(tr("Enter a preset name of 1–64 characters."))
        name = name.strip()
        if any(other != previous and other.casefold() == name.casefold() for other in presets):
            raise ValueError(tr("A preset with that name already exists."))
        return name

    def _write_presets(self, presets):
        self.settings.setValue(self.presets_key, presets)
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.set_state(presetNotice=tr("Could not save encoding presets."))
            return False
        self.set_state(userPresets=presets, presetNotice="")
        return True

    @Slot(str, "QVariantMap", result=bool)
    def saveUserPreset(self, name, options):
        if self.state["busy"]:
            self.set_state(presetNotice=tr("Wait until the current job finishes to edit presets."))
            return False
        presets = self.state["userPresets"]
        try:
            name = self._preset_name(name, presets)
            encoding = Encoding.from_options(options)
        except (TypeError, ValueError) as error:
            self.set_state(presetNotice=str(error))
            return False
        return self._write_presets({**presets, name: asdict(encoding)})

    @Slot(str, str, result=bool)
    def renameUserPreset(self, previous, name):
        if self.state["busy"]:
            self.set_state(presetNotice=tr("Wait until the current job finishes to edit presets."))
            return False
        presets = self.state["userPresets"]
        if previous not in presets:
            self.set_state(presetNotice=tr("That preset no longer exists."))
            return False
        try:
            name = self._preset_name(name, presets, previous=previous)
        except ValueError as error:
            self.set_state(presetNotice=str(error))
            return False
        return self._write_presets({name if key == previous else key: options for key, options in presets.items()})

    @Slot(str, result=bool)
    def deleteUserPreset(self, name):
        if self.state["busy"]:
            self.set_state(presetNotice=tr("Wait until the current job finishes to edit presets."))
            return False
        presets = self.state["userPresets"]
        if name not in presets:
            self.set_state(presetNotice=tr("That preset no longer exists."))
            return False
        return self._write_presets({key: options for key, options in presets.items() if key != name})

    @Slot(result=bool)
    def importUserPreset(self):
        if self.state["busy"]:
            self.set_state(presetNotice=tr("Wait until the current job finishes to edit presets."))
            return False
        path = pickers.file(tr("Import encoding preset"), filters=tr("JSON files (*.json)"))
        if not path:
            return False
        try:
            with Path(path).open("rb") as file:
                data = file.read(65537)
        except OSError as error:
            self.set_state(presetNotice=tr("Could not read the preset file: {v0}").format(v0=error))
            return False
        if len(data) > 65536:
            self.set_state(presetNotice=tr("Preset files must be no larger than 64 KiB."))
            return False
        try:
            preset = json.loads(data.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            self.set_state(presetNotice=tr("The preset file is not valid UTF-8 JSON."))
            return False
        if (not isinstance(preset, dict) or type(preset.get("version")) is not int or preset["version"] != 1
                or not isinstance(preset.get("name"), str) or not isinstance(preset.get("encoding"), dict)):
            self.set_state(presetNotice=tr("Choose a version 1 encoding preset with a name and encoding settings."))
            return False
        if not self.saveUserPreset(preset["name"], preset["encoding"]):
            return False
        self.set_state(presetNotice=tr("Preset imported."))
        return True

    @Slot(str, result=bool)
    def exportUserPreset(self, name):
        """Save a preset as a version 1 preset file, the format importUserPreset reads."""
        presets = self.state["userPresets"]
        if name not in presets:
            self.set_state(presetNotice=tr("That preset no longer exists."))
            return False
        safe = "".join("_" if char in '<>:"/\\|?*' or not char.isprintable() else char for char in name).strip(" .")
        path = pickers.save_file(tr("Export encoding preset"), str(Path.home() / f"{safe or 'preset'}.json"),
                                 tr("JSON files (*.json)"), "json")
        if not path:
            return False
        data = json.dumps({"version": 1, "name": name, "encoding": presets[name]}, indent=2, ensure_ascii=False) + "\n"
        try:
            Path(path).write_text(data, encoding="utf-8")
        except OSError as error:
            self.set_state(presetNotice=tr("Could not save the preset file: {v0}").format(v0=error))
            return False
        self.set_state(presetNotice=tr("Preset exported."))
        return True

    def _watched(self, path):
        return watched_output(path, automation.options(self.settings),
                              self.settings.value("output/directory", "", type=str).strip())

    @Slot()
    def pickFiles(self):
        filters = " ".join(f"*{suffix}" for suffix in sorted(SOURCE_SUFFIXES))
        self._scan(pickers.files(tr("Add videos"), self._input_start(), filters=f"{tr('Videos')} ({filters})"))

    @Slot()
    def pickFolder(self):
        folder = pickers.folder(tr("Scan a folder for videos"), self._input_start())
        if folder:
            self._scan([folder])

    @Slot()
    def chooseOutput(self):
        """Pick the output folder, starting in an Automation watched folder. A folder Automation does not watch yet
        can be added to it, which turns Automation on."""
        if self.state["busy"]:
            return
        chosen = automation.options(self.settings)
        start = self.state["output"] or next(iter(chosen.folders), "") or self._input_start()
        folder = pickers.folder(tr("Choose an Automation watched folder"), start)
        if not folder:
            return
        if not self._watched(Path(folder)) and not self._watch(folder):
            return
        self.set_state(output=folder, status="", statusLevel="ready")

    def _watch(self, folder):
        """Offer to have Automation watch `folder`, so encodes written there are picked up. True when it now is."""
        save_directory = self.settings.value("output/directory", "", type=str).strip()
        if not save_directory or save_location_problem(save_directory):
            self.set_state(status=tr("Set a save location in Settings → Saving files first; Automation moves the "
                                     "finished files there."), statusLevel="warning")
            return False
        chosen = automation.options(self.settings)
        if QMessageBox.question(self, tr("Watch this folder?"), tr(
                "Automation doesn't watch {v0} yet, so finished encodes there would stay put. Add it to Automation's "
                "watched folders{v1}?").format(v0=folder, v1="" if chosen.enabled else tr(" and turn Automation on")),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes) != QMessageBox.StandardButton.Yes:
            return False
        folders = chosen.folders if any(Path(known) == Path(folder) for known in chosen.folders) else (*chosen.folders, folder)
        automation.save_options(self.settings, replace(chosen, enabled=True, folders=folders))
        self.settings.sync()
        schedule = getattr(self.owner, "schedule_automation", None)
        if callable(schedule):
            schedule()
        if self._watched(Path(folder)):
            return True
        self.set_state(status=tr("{v0} can't be watched because the save location is in it. Choose another folder.").format(
            v0=folder), statusLevel="warning")
        return False

    def _scan(self, paths):
        # A running encode accepts more videos; anything else busy, including another scan, does not.
        if not paths or self.scan is not None or (self.state["busy"] and not self.state["encoding"]):
            return
        if self.state["encoding"]:
            self.set_state(scanning=True)
        else:
            self.set_state(busy=True, scanning=True, status=tr("Scanning videos…"), statusLevel="active", progress=-1)
        size_units = appsettings.size_units(self.settings)
        self.scan = Worker(lambda control: scan_inputs(paths, control, size_units), reports_progress=True)
        self.scan.signals.finished.connect(self._scanned)
        self.scan.signals.failed.connect(self._scan_failed)
        self.scan.start()

    @Slot(str)
    def _scan_failed(self, error):
        self.scan = None
        self.watch_scan = None
        self.restore_note = ""
        if self.state["encoding"]:
            self.set_state(scanning=False, status=f"{self._encoding_status()}\n{error}")
        else:
            self._stop(error)

    @Slot(object)
    def _scanned(self, result):
        rows, failures = result
        watched, self.watch_scan = self.watch_scan, None
        short = []
        if watched is not None:
            short = [row for row in rows if row["duration"] < watched]
            rows = [row for row in rows if row["duration"] >= watched]
        seen = {os.path.normcase(row["path"]) for row in self.state["inputs"]}
        added, duplicates = [], []
        for row in rows:
            key = os.path.normcase(row["path"])
            if key not in seen:
                added.append(row)
                seen.add(key)
            else:
                duplicates.append(row.get("name") or Path(row["path"]).name)
        duplicate_note = ""
        if duplicates:
            names = ", ".join(duplicates[:3]) + ("…" if len(duplicates) > 3 else "")
            duplicate_note = plural(len(duplicates), "Skipped {v0} because it is already in the queue.",
                                    "Skipped {v1} videos already in the queue: {v0}").format(v0=names, v1=len(duplicates))
        if self.state["encoding"]:
            cancelled = self.scan.control.cancelled
            self.scan = None
            self.set_state(inputs=self.state["inputs"] + added, scanning=False)
            notes = [self._join_batch(added)] if added else [tr("No new videos were found.")]
            if cancelled:
                notes.insert(0, tr("Scan cancelled."))
            self.set_state(status="\n".join(filter(None, [self._encoding_status(), *notes, self._short_note(short, watched),
                                                         duplicate_note, *failures])))
            self._publish_watched(watched, added, short)
            return
        status = tr("Videos are ready to encode.") if added else tr("No new videos were found.")
        level = "ready" if added else "warning"
        if self.scan.control.cancelled:
            status = tr("Scan cancelled.")
            level = "warning"
        elif failures:
            level = "warning" if added else "error"
        elif duplicates:
            level = "warning"
        if short:
            status += "\n" + self._short_note(short, watched)
        if duplicate_note:
            status += "\n" + duplicate_note
        if failures:
            status += "\n" + "\n".join(failures)
        if self.restore_note:
            status = self.restore_note + "\n" + status
            self.restore_note = ""
        self.set_state(inputs=self.state["inputs"] + added)
        self.scan = None
        self._stop(status, level)
        self._publish_watched(watched, added, short)

    @staticmethod
    def _short_note(short, minimum):
        if not short:
            return ""
        minutes = max(1, round(minimum / 60))
        return plural(len(short), "Left out {v0} video shorter than {v1} minutes.",
                      "Left out {v0} videos shorter than {v1} minutes.").format(v0=len(short), v1=minutes)

    def _publish_watched(self, watched, added, short):
        """Tell the plugin which videos its watch folder just added, so it can set them up and start encoding."""
        if watched is None:
            return
        previous = self.state["watchedInputs"]
        self.set_state(watchedInputs={"serial": previous["serial"] + 1, "paths": [row["path"] for row in added],
                                      "skipped": len(short)})

    @Property("QVariantList", notify=previewsChanged)
    def previews(self):
        return self._previews

    def _set_previews(self, previews):
        self._previews = previews
        self.previewsChanged.emit()

    @Slot(str)
    def previewFile(self, path):
        if path == self.preview_path:
            return
        self.preview_path = path
        cached = self._preview_cache.get(path)
        self._set_previews(cached if cached is not None else [])
        self.set_state(previewStatus=tr("Loading preview frames…") if path and cached is None else "")
        if self.preview_worker is not None:
            self.preview_worker.cancel()
        elif path and cached is None:
            self._start_preview()

    def _discard_previews(self, path):
        if path == self.preview_path:
            self.previewFile("")
        for preview in self._preview_cache.pop(path, ()):
            self.view.images.images.pop(preview["source"].rsplit("/", 1)[-1])

    def _clear_previews(self):
        self.previewFile("")
        for path in tuple(self._preview_cache):
            self._discard_previews(path)

    def _start_preview(self):
        row = next((row for row in self.state["inputs"] if row["path"] == self.preview_path), None)
        if row is None:
            self.set_state(previewStatus=tr("The selected file is no longer in the queue."))
            return
        self.preview_worker = Worker(lambda control: grab_previews(row, control), reports_progress=True)
        self.preview_worker.signals.finished.connect(self._previews_loaded)
        self.preview_worker.signals.failed.connect(self._preview_failed)
        self.preview_worker.start()

    def _current_preview(self):
        assert self.preview_worker is not None
        cancelled = self.preview_worker.control.cancelled
        self.preview_worker = None
        if cancelled and self.preview_path and self.preview_path not in self._preview_cache:
            self._start_preview()
        return not cancelled

    @Slot(object)
    def _previews_loaded(self, frames):
        if not self._current_preview():
            return
        decoded = []
        for time, data in frames:
            image = QImage.fromData(data)
            if image.isNull():
                self.set_state(previewStatus=tr("A preview frame could not be decoded."))
                return
            decoded.append((time, image))
        store = self.view.images
        previews = [{"time": time, "source": store.put(f"preview-{store.version}", image)} for time, image in decoded]
        self._preview_cache[self.preview_path] = previews
        self._set_previews(previews)
        self.set_state(previewStatus="")

    @Slot(str)
    def _preview_failed(self, error):
        if self._current_preview():
            self.set_state(previewStatus=error)

    @Slot(int, int, result=bool)
    def moveInput(self, source, target):
        return self.moveInputs([source], target)

    @Slot("QVariantList", int, result=bool)
    def moveInputs(self, sources, target):
        """Move one or more queued videos as an ordered group. During an encode only waiting videos move."""
        rows = list(self.state["inputs"])
        if not isinstance(sources, list) or not sources:
            return False
        if any(isinstance(index, bool) or not isinstance(index, (int, float))
               or (isinstance(index, float) and not index.is_integer()) for index in sources):
            return False
        indices = sorted({int(index) for index in sources})
        if len(indices) != len(sources) or any(not 0 <= index < len(rows) for index in indices):
            return False
        if not 0 <= target < len(rows) or target in indices:
            return False
        if indices[0] < target < indices[-1]:
            return False
        if self.state["encoding"]:
            waiting = {job[0]["path"] for job in self.pending}
            if any(rows[index]["path"] not in waiting for index in indices) or rows[target]["path"] not in waiting:
                return False
        elif self.state["busy"]:
            return False
        moving_paths = {rows[index]["path"] for index in indices}
        moving = [rows[index] for index in indices]
        remaining = [row for row in rows if row["path"] not in moving_paths]
        moving_down = target > indices[-1]
        insert_at = sum(index < target or (moving_down and index == target)
                        for index in range(len(rows)) if rows[index]["path"] not in moving_paths)
        reordered = remaining[:insert_at] + moving + remaining[insert_at:]
        if reordered == rows:
            return False
        rows = reordered
        if self.pending:
            order = {row["path"]: index for index, row in enumerate(rows)}
            self.pending.sort(key=lambda job: order.get(job[0]["path"], len(order)))
        self.set_state(inputs=rows)
        return True

    @Slot(int)
    def remove(self, index):
        rows = self.state["inputs"]
        if not 0 <= index < len(rows):
            return
        path = rows[index]["path"]
        if self.state["encoding"]:
            # Waiting videos can leave a running encode; the one being encoded cannot.
            if path == self.row["path"] or not any(job[0]["path"] == path for job in self.pending):
                return
            self.pending = [job for job in self.pending if job[0]["path"] != path]
            self.batch_video_overrides.pop(path, None)
            self.batch_total -= 1
            self.set_state(batchTotal=self.batch_total, batchIndex=self.batch_total - len(self.pending))
        elif self.state["busy"]:
            return
        self._discard_previews(path)
        self.set_state(inputs=rows[:index] + rows[index + 1:])

    @Slot(result=bool)
    def clearQueue(self):
        if self.state["busy"] or not self.state["inputs"]:
            return False
        if not self.remote_handling and QMessageBox.question(
            self, tr("Clear queue"),
            tr("Remove all videos from the encode queue and discard their per-file edits? No files will be deleted."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return False
        self._clear_previews()
        self.set_state(inputs=[], status=tr("Encode queue cleared."), statusLevel="ready")
        return True

    def _queue_file(self):
        return appsettings.state_root() / "plugins" / self.plugin.identifier / "queue.json"

    @staticmethod
    def _file_stamp(path):
        try:
            info = os.stat(path)
        except OSError:
            return None
        return [0 if stat.S_ISDIR(info.st_mode) else info.st_size, info.st_mtime_ns]

    @Slot("QVariantMap", result=bool)
    def saveQueue(self, extras):
        """Remember the queue, with each file's edits, for restoreQueue in a later session. `extras` holds the plugin's
        own settings to bring back with it, such as per-file choices kept in the plugin. An empty queue forgets it."""
        file = self._queue_file()
        try:
            if not self.state["inputs"]:
                file.unlink(missing_ok=True)
                return True
            rows = [{"row": row, "stamp": self._file_stamp(row["path"])} for row in self.state["inputs"]]
            file.parent.mkdir(parents=True, exist_ok=True)
            temp = file.with_name(file.name + ".tmp")
            temp.write_text(json.dumps({"version": 1, "rows": rows, "extras": dict(extras or {})}, ensure_ascii=False),
                            encoding="utf-8")
            os.replace(temp, file)
        except (OSError, TypeError, ValueError) as error:
            logger.warning("Could not save the %s queue: %s", self.plugin.identifier, error)
            return False
        return True

    @Slot()
    def forgetQueue(self):
        """Delete the queue saveQueue remembered."""
        try:
            self._queue_file().unlink(missing_ok=True)
        except OSError as error:
            logger.warning("Could not forget the %s queue: %s", self.plugin.identifier, error)

    @Slot(result="QVariantMap")
    def restoreQueue(self):
        """Bring back the queue saveQueue remembered, when this one is empty and idle. Unchanged files return with
        their edits; changed ones are scanned again without them; missing ones are left out. Returns the extras saved
        with it, or an empty map when nothing was restored."""
        if self.state["busy"] or self.state["inputs"]:
            return {}
        try:
            saved = json.loads(self._queue_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        entries = saved.get("rows") if isinstance(saved, dict) else None
        if not isinstance(entries, list):
            return {}
        rows, changed, missing = [], [], []
        for entry in entries:
            row = entry.get("row") if isinstance(entry, dict) else None
            if not isinstance(row, dict) or not isinstance(row.get("path"), str):
                continue
            stamp = self._file_stamp(row["path"])
            if stamp is None:
                missing.append(row.get("name") or Path(row["path"]).name)
            elif stamp == entry.get("stamp"):
                rows.append(row)
            else:
                changed.append(row["path"])
        if not rows and not changed and not missing:
            return {}
        notes = []
        if rows or changed:
            count = len(rows) + len(changed)
            notes.append(plural(count, "Restored {v0} video from last time.", "Restored {v0} videos from last time.").format(v0=count))
        if changed:
            notes.append(plural(len(changed), "{v0} video changed since then and was scanned again without its edits.",
                                "{v0} videos changed since then and were scanned again without their edits.").format(v0=len(changed)))
        if missing:
            names = ", ".join(missing[:3]) + ("…" if len(missing) > 3 else "")
            notes.append(plural(len(missing), "Left out {v1} because it is no longer there.",
                                "Left out {v0} videos that are no longer there: {v1}").format(v0=len(missing), v1=names))
        note = "\n".join(notes)
        self.set_state(inputs=rows, status=note, statusLevel="warning" if missing else "ready")
        if changed:
            self.restore_note = note
            self._scan(changed)
        extras = saved.get("extras")
        return extras if isinstance(extras, dict) else {}

    def _set_input_tracks(self, index, selected):
        rows = self.state["inputs"]
        row = dict(rows[index])
        if selected is None:
            row.pop("selectedAudio", None)
        else:
            row["selectedAudio"] = selected
        self._update_input(index, row)

    def _can_edit_input(self, index):
        rows = self.state["inputs"]
        if not 0 <= index < len(rows):
            return False
        if not self.state["busy"]:
            return True
        return (self.state["encoding"] and not self.state["stopping"] and self.scan is None
                and rows[index]["path"] != self.row["path"]
                and any(job[0]["path"] == rows[index]["path"] for job in self.pending))

    @Slot(int, result=bool)
    def canEditInput(self, index):
        return self._can_edit_input(index)

    def set_state(self, **values):
        # Plugins mark queue rows from these, so they are refreshed with every state change.
        encoding = values.get("encoding", self._state.get("encoding", False))
        row = getattr(self, "row", None) if encoding else None
        values.update(activePath=row["path"] if row else "",
                      queuedPaths=[job[0]["path"] for job in getattr(self, "pending", [])] if encoding else [])
        super().set_state(**values)

    def _replan_waiting(self, inputs, video_overrides):
        """Replan every waiting job of the running encode for the given rows and video settings. Nothing changes and
        the status reports why unless every job still plans and any newly replaced outputs are confirmed."""
        current_inputs = self.state["inputs"]
        waiting = tuple(self.pending)
        rows = {row["path"]: row for row in inputs}
        confirmed = {job[1]: job[6] for job in waiting if job[6] is not None}
        try:
            pending, _ = self._plan([rows[job[0]["path"]] for job in waiting], self.batch_encoding, video_overrides,
                                    self.batch_output, {os.path.normcase(str(self.target))}, inputs)
            fresh = [str(job[1]) for job in pending if job[6] is not None and job[6] != confirmed.get(job[1])]
            if fresh and not self._confirm_replacements(fresh):
                raise ValueError(tr("Kept the existing output."))
        except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
            self.set_state(status=str(error), statusLevel="error")
            return False
        # The encode can move on while the overwrite prompt is open.
        if (not self.state["encoding"] or self.state["stopping"] or self.scan is not None
                or self.state["inputs"] is not current_inputs or tuple(self.pending) != waiting):
            self.set_state(status=tr("The queue changed before the edit was applied. Try again."), statusLevel="error")
            return False
        self.pending, self.batch_video_overrides = pending, dict(video_overrides)
        return True

    def _set_inputs(self, rows):
        """Replace the queue rows, replanning waiting jobs first when an encode is running."""
        if self.state["encoding"] and not self._replan_waiting(rows, self.batch_video_overrides):
            return False
        self.set_state(inputs=rows)
        return True

    def _can_edit_queue(self):
        return not self.state["busy"] or (self.state["encoding"] and not self.state["stopping"] and self.scan is None)

    @Slot("QVariantMap", result=bool)
    def setWaitingVideo(self, settings):
        """Change the video settings of waiting files in a running encode, as {path: video fields}. All of them change
        or none do. Idle queues keep these settings in the plugin."""
        if not self.state["encoding"] or self.state["stopping"] or self.scan is not None:
            self.set_state(status=tr("This file is no longer available for editing."), statusLevel="error")
            return False
        waiting = {job[0]["path"]: job[0]["name"] for job in self.pending}
        for path, fields in settings.items():
            if path not in waiting:
                self.set_state(status=tr("This file is no longer available for editing."), statusLevel="error")
                return False
            if not isinstance(fields, dict) or not VIDEO_FIELDS.issuperset(fields):
                self.set_state(status=tr("Invalid video settings for {v0}.").format(v0=waiting[path]), statusLevel="error")
                return False
        if not settings:
            return True
        overrides = {**self.batch_video_overrides, **{path: dict(fields) for path, fields in settings.items()}}
        return self._replan_waiting(self.state["inputs"], overrides)

    def _update_input(self, index, row):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return False
        if self.state["encoding"]:
            path = rows[index]["path"]
            pending_index = next((i for i, job in enumerate(self.pending) if job[0]["path"] == path), None)
            if pending_index is None:
                return False
            old_job = self.pending[pending_index]
            seen = self._batch_keys()
            seen.discard(os.path.normcase(str(old_job[1])))
            try:
                updated, _ = self._plan([row], self.batch_encoding, self.batch_video_overrides, self.batch_output,
                                        seen, rows[:index] + [row] + rows[index + 1:])
            except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
                self.set_state(status=str(error), statusLevel="error")
                return False
            if updated[0][1] != old_job[1]:
                self.set_state(status=tr("Changing track settings cannot change the queued output filename."),
                               statusLevel="error")
                return False
            # Track and chapter edits do not authorize replacing a new or changed output.
            self.pending[pending_index] = (*updated[0][:6], old_job[6], updated[0][7])
        self.set_state(inputs=rows[:index] + [row] + rows[index + 1:])
        return True

    @Slot(int, bool, str)
    @Slot(int, bool, str, "QVariantList")
    def chooseAudioTracks(self, index, manual, mode, languages=None):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return
        tracks = matching_audio(rows[index]["audio"], mode, languages)
        best = best_audio(tracks) if mode == "copy-best" else None
        selected = {str(track["index"]): {"language": "", "codec": "default", "title": ""} for track in tracks
                    if mode != "copy-best" or track is best}
        self._set_input_tracks(index, selected if manual else None)

    @Slot(int, int, bool, str, str)
    @Slot(int, int, bool, str, str, str)
    @Slot(int, int, bool, str, str, str, int, int)
    def setAudioTrack(self, index, stream, include, language, codec, title="", channels=0, bitrate=0):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return
        row = rows[index]
        if (not valid_language(language) or codec not in ("default", "copy", *AUDIO_ENCODERS) or "\0" in title
                or not any(track["index"] == stream for track in row["audio"])):
            self.set_state(status=tr("Choose a valid audio track, language, and codec."), statusLevel="error")
            return
        if "selectedAudio" not in row:
            return
        try:
            validate_audio_options(codec, channels, bitrate)
        except ValueError as error:
            self.set_state(status=str(error), statusLevel="error")
            return
        selected = dict(row["selectedAudio"])
        if include:
            selected[str(stream)] = {"language": language, "codec": codec, "title": title.strip(),
                                     "channels": channels, "bitrate": bitrate}
        else:
            selected.pop(str(stream), None)
        self._set_input_tracks(index, selected)

    def _set_subtitle_tracks(self, index, selection):
        rows = self.state["inputs"]
        row = dict(rows[index])
        if selection is None:
            row.pop("selectedSubtitles", None)
        else:
            row["selectedSubtitles"] = selection
        self._update_input(index, row)

    @Slot(int, bool, str)
    def chooseSubtitleTracks(self, index, manual, mode):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return
        if mode not in ("none", "copy", "forced"):
            self.set_state(status=tr("Choose a valid subtitle mode."), statusLevel="error")
            return
        selected = {str(track["index"]): {flag: bool(track.get("disposition", {}).get(flag))
                                        for flag in ("default", "forced")}
                    for track in matching_subtitles(rows[index], mode)}
        self._set_subtitle_tracks(index, selected if manual else None)

    @Slot(int, int, bool, bool, bool)
    def setSubtitleTrack(self, index, stream, include, default, forced):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return
        row = rows[index]
        if "selectedSubtitles" not in row or not any(track["index"] == stream for track in row.get("subtitleTracks", ())):
            self.set_state(status=tr("Choose an embedded subtitle track to edit."), statusLevel="error")
            return
        selected = dict(row["selectedSubtitles"])
        if include:
            if default:
                selected = {key: {**flags, "default": False} for key, flags in selected.items()}
            selected[str(stream)] = {"default": default, "forced": forced}
        else:
            selected.pop(str(stream), None)
        self._set_subtitle_tracks(index, selected)

    def _set_chapters(self, index, chapters):
        return self._update_input(index, {**self.state["inputs"][index], "chapters": chapters, "chaptersEdited": True})

    @Slot(int, result=str)
    def importChapters(self, index):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return tr("This file is no longer available for editing.")
        row = rows[index]
        path = pickers.file(tr("Import chapter text"), filters=tr("Chapter text files (*.txt)"))
        if not path:
            return ""
        try:
            with Path(path).open("rb") as file:
                data = file.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                return tr("Chapter text files must be no larger than 1 MiB.")
            chapters = parse_chapter_text(data.decode("utf-8-sig"), row["chapters"], row["duration"])
        except OSError as error:
            return tr("Could not read the chapter text file: {v0}").format(v0=error)
        except UnicodeDecodeError:
            return tr("Save the chapter text file as UTF-8 and try again.")
        except ValueError as error:
            return str(error)
        rows = self.state["inputs"]
        if not self._can_edit_input(index) or rows[index] != row:
            return tr("This file changed while the chapter picker was open.")
        if not self._set_chapters(index, chapters):
            return self.state["status"]
        self.set_state(status=tr("Imported chapters for {v0}.").format(v0=row["name"]), statusLevel="ready")
        return ""

    @Slot(int, str, str, result=str)
    def addChapter(self, index, timestamp, title):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return tr("This file is no longer available for editing.")
        try:
            start = parse_chapter_time(timestamp)
        except ValueError as error:
            return str(error)
        row = rows[index]
        duration = round(row["duration"] * 1_000_000)
        if not 0 <= start < duration:
            return tr("The chapter must start before the end of the video.")
        chapters = list(row["chapters"])
        if any(chapter["start"] == start for chapter in chapters):
            return tr("A chapter already starts at that time.")
        position = next((i for i, chapter in enumerate(chapters) if chapter["start"] > start), len(chapters))
        end = chapters[position]["start"] if position < len(chapters) else duration
        if position and chapters[position - 1]["end"] > start:
            chapters[position - 1] = {**chapters[position - 1], "end": start, "endLabel": chapter_time_label(start)}
        chapters.insert(position, chapter_entry(start, end, {"title": title.strip()}))
        return "" if self._set_chapters(index, chapters) else self.state["status"]

    @Slot(int, int, str)
    def nameChapter(self, index, chapter, title):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return
        chapters = list(rows[index]["chapters"])
        if 0 <= chapter < len(chapters) and title.strip() != chapters[chapter]["title"]:
            chapters[chapter] = {**chapters[chapter], "title": title.strip()}
            self._set_chapters(index, chapters)

    @Slot(int, int)
    def removeChapter(self, index, chapter):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return
        chapters = list(rows[index]["chapters"])
        if 0 <= chapter < len(chapters):
            removed = chapters.pop(chapter)
            if chapter and chapters[chapter - 1]["end"] == removed["start"]:
                chapters[chapter - 1] = {**chapters[chapter - 1], "end": removed["end"], "endLabel": removed["endLabel"]}
            self._set_chapters(index, chapters)

    @Slot(int, result="QVariantMap")
    def movieNameFields(self, index):
        row = self.state["inputs"][index]
        source = Path(row["path"])
        stem = row.get("outputStem") or (disc_name(row["disc"]) if row.get("disc") else "")
        if stem and guess(Path(stem + source.suffix)).kind == "movie":
            year = re.search(r" \(((?:19|20)[0-9]{2})\)$", stem)
            return {"title": stem[:year.start()] if year else stem, "year": year[1] if year else ""}
        item = guess(source)
        return {"title": (item.query or source.stem) if item.kind == "movie" else "",
                "year": known_year(item) if item.kind == "movie" else ""}

    @Slot(int, str, str, result=str)
    def nameMovie(self, index, title, year):
        rows = self.state["inputs"]
        if not self._can_edit_input(index):
            return tr("This file is no longer available for editing.")
        year = year.strip()
        if year and not re.fullmatch(r"(?:19|20)[0-9]{2}", year):
            return tr("Enter a release year from 1900 to 2099, or leave it blank.")
        try:
            stem = safe_component(title)
        except ValueError as error:
            return str(error)
        if year:
            stem += f" ({year})"
        if not self._set_inputs(rows[:index] + [{**rows[index], "outputStem": stem}] + rows[index + 1:]):
            return self.state["status"]
        return ""

    @Slot(int)
    def resetName(self, index):
        rows = self.state["inputs"]
        if self._can_edit_input(index):
            row = dict(rows[index])
            row.pop("outputStem", None)
            self._set_inputs(rows[:index] + [row] + rows[index + 1:])

    @Slot(str, int, int)
    def nameEpisodes(self, show_title, season, first_episode):
        self._name_episodes(show_title, season, first_episode, None)

    @Slot(str, int, int, "QVariantList")
    def nameSelectedEpisodes(self, show_title, season, first_episode, paths):
        self._name_episodes(show_title, season, first_episode, set(paths))

    def _name_episodes(self, show_title, season, first_episode, paths):
        if not self._can_edit_queue():
            self.set_state(status=tr("This file is no longer available for editing."), statusLevel="error")
            return
        try:
            title = safe_component(show_title)
            if season < 0 or first_episode < 1:
                raise ValueError(tr("Enter a season of zero or more and a starting episode of at least one."))
        except ValueError as error:
            self.set_state(status=str(error), statusLevel="error")
            return
        # A running encode numbers only its waiting files; the file being encoded keeps its name.
        rows = list(self.state["inputs"])
        editable = [index for index, row in enumerate(rows)
                    if (paths is None or row["path"] in paths) and self._can_edit_input(index)]
        if not editable:
            self.set_state(status=tr("This file is no longer available for editing."), statusLevel="error")
            return
        for episode, index in enumerate(editable, first_episode):
            rows[index] = {**rows[index], "outputStem": f"{title} - S{season:02d}E{episode:02d}"}
        if self._set_inputs(rows):
            self.set_state(status=tr("Episode names assigned to outputs only. The source files will not be renamed."),
                           statusLevel="ready")

    @Slot()
    def resetNames(self):
        if not self._can_edit_queue():
            return
        rows = [{key: value for key, value in row.items() if key != "outputStem"} if self._can_edit_input(index) else row
                for index, row in enumerate(self.state["inputs"])]
        if self._set_inputs(rows):
            self.set_state(status=tr("Outputs will use the source names."), statusLevel="ready")

    @Slot(int, "QVariantMap", result="QVariantList")
    def subtitlesMatchingAudio(self, index, options):
        """The indexes of the queued file `index`'s subtitle tracks in the languages of the audio `options` keep, as
        the subtitle_match_audio option chooses them: best effort, so tracks without a language stay, and every
        track does when the audio's languages aren't known."""
        rows = self.state["inputs"]
        if not 0 <= index < len(rows):
            return []
        tracks = rows[index].get("subtitleTracks", ())
        try:
            encoding = Encoding.from_options(options)
        except (TypeError, ValueError):
            return [track["index"] for track in tracks]
        return [track["index"] for track in subtitles_matching_audio(rows[index], encoding, tracks)]

    @Slot(int, "QVariantMap", result="QVariantMap")
    def outputSummary(self, index, options):
        rows = self.state["inputs"]
        if not 0 <= index < len(rows):
            return {}
        row = rows[index]
        try:
            encoding = Encoding.from_options(options)
        except (TypeError, ValueError) as error:
            return {"error": str(error)}
        try:
            depth = encoding_depth(encoding, row["video"])
        except ValueError as error:
            return {"error": str(error)}
        summary = {
            "filename": output_filename(row, encoding),
            "bitDepth": depth,
            "audio": [],
            "chapters": len(row["chapters"]) if encoding.keep_chapters else 0,
            "subtitles": 0,
        }
        try:
            subtitles = subtitle_plan(row, encoding)
            summary["subtitles"] = row["subtitleCount"] if subtitles is None else len(subtitles)
        except ValueError as error:
            summary["subtitleError"] = str(error)
        try:
            plan = audio_plan(row, encoding)
        except ValueError as error:
            return {**summary, "error": str(error)}
        selected = row.get("selectedAudio", {})
        for track, codec, channels, bitrate in plan:
            _, count, rate = audio_layout(track, codec, channels, bitrate)
            settings = selected.get(str(track["index"]), {})
            language = output_language(track, encoding, settings.get("language", ""))
            summary["audio"].append({
                "codec": codec,
                "sourceCodec": track.get("profile") or track.get("codec_name") or "",
                "channels": count,
                "bitrate": rate,
                "language": language_label(language.lower()) if language else "",
                "title": settings.get("title") or track.get("tags", {}).get("title", ""),
            })
        return summary

    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList")
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList", "QVariantMap")
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList", "QVariantMap", int, int)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList", "QVariantMap", int, int, str)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList", "QVariantMap", int, int, str, str, str)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList", "QVariantMap", int, int, str, str, str, str)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList", "QVariantMap", int, int, str, str, str, str, str)
    def start(self, container, codec, quality, max_height, audio, subtitles, backend, fast_start, align, frame_rate,
              preset, bit_depth, tune="none", level="auto", keep_chapters=True, audio_languages=None, video_overrides=None,
              audio_channels=0, audio_bitrate=0, subtitle_mode="legacy", audio_language="", audio_language_mode="missing",
              subtitle_language="", subtitle_language_mode="missing"):
        if self.state["busy"] or not self.state["inputs"]:
            return
        try:
            encoding = Encoding(container, codec, quality, max_height, audio, subtitles, backend, fast_start, align,
                                frame_rate, preset, bit_depth, tune, level, keep_chapters,
                                audio_languages=[] if audio_languages is None else audio_languages,
                                audio_channels=audio_channels, audio_bitrate=audio_bitrate, subtitle_mode=subtitle_mode,
                                audio_language=audio_language, audio_language_mode=audio_language_mode,
                                subtitle_language=subtitle_language, subtitle_language_mode=subtitle_language_mode)
        except (TypeError, ValueError) as error:
            self._stop(str(error))
            return
        self._start(encoding, video_overrides)

    @Slot("QVariantMap", "QVariantMap")
    def startEncoding(self, options, video_overrides):
        """Start the queue with every Encoding field named in `options`; unnamed fields keep their defaults."""
        if self.state["busy"] or not self.state["inputs"]:
            return
        try:
            encoding = Encoding.from_options(options)
        except (TypeError, ValueError) as error:
            self._stop(str(error) if isinstance(error, ValueError) else tr("Invalid encoding options."))
            return
        self._start(encoding, video_overrides)

    def _start(self, encoding, video_overrides):
        staging = None
        try:
            destination = getattr(self.owner, "selected_destination_plugin", lambda: None)()
            selected_id = self.settings.value("plugins/destination", "", type=str)
            if selected_id and destination is None:
                raise ValueError(tr("The selected destination plugin is not available. Choose another destination in Settings."))
            transfer = load_destination(destination) if destination is not None else None
            if destination is not None:
                staging = self._new_destination_staging()
                output = str(staging)
            else:
                output = self.state["output"]
                if not output or not self._watched(Path(output)):
                    raise ValueError(tr("Enable Automation, set a save location, and choose a watched folder for output."))
            pending, replacements = self._plan(self.state["inputs"], encoding, video_overrides or {}, output, set(),
                                               self.state["inputs"])
        except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
            if staging is not None:
                try:
                    staging.rmdir()
                except OSError as cleanup_error:
                    error = ValueError(f"{error}\nCould not remove temporary folder {staging}: {cleanup_error}")
            self._stop(str(error))
            return
        if replacements and not self._confirm_replacements(replacements):
            if staging is not None:
                try:
                    staging.rmdir()
                except OSError as error:
                    self.set_state(status=tr("Encoding not started. Existing files were kept. Temporary folder: {v0} ({v1})").format(
                        v0=staging, v1=error), statusLevel="warning")
                    return
            self.set_state(status=tr("Encoding not started. Existing files were kept."), statusLevel="warning")
            return
        self.pending = pending
        self.batch_total = len(pending)
        self.batch_encoding, self.batch_output = encoding, output
        self.destination_plugin = destination
        self.destination_transfer = transfer
        self.destination_options = (self.settings.value(f"plugins/{destination.identifier}/destination_options", {})
                                    if destination is not None else {})
        self.destination_staging = staging
        self.batch_video_overrides = dict(video_overrides or {})
        self.cancelled = False
        self._next()

    def _new_destination_staging(self):
        cache = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        root = Path(cache) / "plugin-destinations" if cache else Path(tempfile.gettempdir()) / "MediaFlo" / "plugin-destinations"
        root.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="batch-", dir=root))

    def _plan(self, rows, encoding, video_overrides, output, seen, inputs):
        """The encode jobs for `rows`, and the existing outputs they would replace. `seen` holds output keys already
        taken in this batch and gains the new ones; `inputs` are all queued sources, which are never overwritten."""
        pending, replacements = [], []
        sources = {Path(row["path"]).resolve() for row in inputs}
        for row in rows:
            override = video_overrides.get(row["path"], {})
            if not isinstance(override, dict) or not VIDEO_FIELDS.issuperset(override):
                raise ValueError(tr("Invalid video settings for {v0}.").format(v0=row["name"]))
            video_options = encoding
            if override:
                fields = Encoding.whole_numbers(override)
                if fields.get("container", encoding.container) != "mkv":
                    fields["subtitles"] = False
                video_options = replace(encoding, **fields)
            if video_options.auto_deinterlace and video_options.deinterlace == "off" and \
                    row.get("interlaced", interlaced_source(row["video"])):
                video_options = replace(video_options, deinterlace="interlaced")
            target = Path(output).resolve() / output_filename(row, video_options)
            key = os.path.normcase(str(target))
            if key in seen:
                raise ValueError(tr("Two files in the queue would write to the same output: {v0}").format(v0=target))
            if target in sources:
                raise ValueError(tr("Cannot overwrite a source file: {v0}").format(v0=target))
            seen.add(key)
            stamp = output_stamp(target)
            if stamp is not None:
                if any(target.samefile(source) for source in sources):
                    raise ValueError(tr("Cannot overwrite a source file: {v0}").format(v0=target))
                replacements.append(str(target))
            depth = encoding_depth(video_options, row["video"])
            audio_encoders = frozenset(AUDIO_ENCODERS[audio_codec]
                                       for _, audio_codec, _, _ in audio_plan(row, video_options)
                                       if audio_codec in AUDIO_ENCODERS)
            executable, encoder, pixel = select_encoder(video_options.codec, video_options.backend,
                                                      video_options.preset, depth, video_options.tune, video_options.level,
                                                      audio_encoders=audio_encoders,
                                                      filters=required_filters(video_options),
                                                      two_pass=video_options.two_pass)
            two_pass_runs(video_options, encoder)
            if video_options.crop == "auto":
                crop_detector()
            encode_args(row, target, video_options, encoder, pixel)
            pending.append((row, target, executable, encoder, pixel, depth, stamp, video_options))
        return pending, replacements

    def _confirm_replacements(self, replacements):
        prompt = QMessageBox(QMessageBox.Icon.Warning, tr("Overwrite existing outputs?"),
                             tr("These output files already exist. Overwrite them after the new encodes are verified?"
                                "\n\nChoosing No leaves all files unchanged."),
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        prompt.setInformativeText("\n".join(replacements[:3]))
        if len(replacements) > 3:
            prompt.setDetailedText("\n".join(replacements))
        prompt.setDefaultButton(QMessageBox.StandardButton.No)
        answer = prompt.exec()
        prompt.deleteLater()
        return answer == QMessageBox.StandardButton.Yes

    def _batch_keys(self):
        jobs = self.pending + ([(self.row, self.target)] if self.state["encoding"] else [])
        return {os.path.normcase(str(job[1])) for job in jobs}

    def _join_batch(self, rows):
        """Add newly scanned rows to the running encode with the batch's settings. Returns a note for the status."""
        joined, skipped = [], []
        for row in rows:
            try:
                pending, replacements = self._plan([row], self.batch_encoding, self.batch_video_overrides,
                                                   self.batch_output, self._batch_keys(), self.state["inputs"])
                if replacements and not self._confirm_replacements(replacements):
                    raise ValueError(tr("Kept the existing output."))
            except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
                skipped.append(f'{row["name"]}: {error}')
                continue
            if not self.state["encoding"]:
                return tr("Encoding finished before the new videos were added.")
            self.pending += pending
            self.batch_total += 1
            joined.append(row)
        self.set_state(batchTotal=self.batch_total, batchIndex=self.batch_total - len(self.pending))
        note = plural(len(joined), "Added {v0} video to the running queue.",
                      "Added {v0} videos to the running queue.").format(v0=len(joined)) if joined else ""
        if skipped:
            note = "\n".join([note or tr("No videos were added to the running queue.")] + skipped)
        return note

    def _next(self):
        if not self.pending:
            if self.state.get("pluginSettings", {}).get("notifyQueueComplete", False):
                title = tr("{v0} queue complete").format(v0=self.windowTitle())
                message = tr("All queued transcodes have finished.")
                sound = self.state.get("pluginSettings", {}).get("playQueueChime", False)
                self.notify(title, message, bool(sound))
            message = (tr("Encoding and destination transfer complete.")
                       if self.destination_plugin is not None else
                       tr("Encoding complete. MediaFlo Automation will pick up the outputs on its next eligible pass."))
            self._stop(message, "ready")
            return
        if self.state["paused"]:
            return
        self.row, self.target, executable, encoder, pixel, self.depth, self.replacement, self.encoding = self.pending.pop(0)
        self.job_encoder = (executable, encoder, pixel)
        if self.encoding.crop == "auto" and "autoCrop" not in self.row:
            row = self.row
            self.set_state(busy=True, encoding=True, progress=-1, batchTotal=self.batch_total,
                           batchIndex=self.batch_total - len(self.pending), statusLevel="active",
                           status=tr("Finding black borders in {v0}…").format(v0=row["name"]),
                           encodeStats={**IDLE_STATS, "file": row["name"]})
            self.crop_worker = Worker(lambda: detect_crop(row["path"], row["duration"]))
            self.crop_worker.signals.finished.connect(self._crop_found)
            self.crop_worker.signals.failed.connect(self._crop_failed)
            self.crop_worker.start()
            return
        self._launch()

    @Slot(object)
    def _crop_found(self, box):
        self.crop_worker = None
        if self.cancelled or not self.state["encoding"]:
            self._stop(self._stopped_status(), "warning")
            return
        self.row["autoCrop"] = list(box)
        self._launch()

    @Slot(str)
    def _crop_failed(self, error):
        self.crop_worker = None
        if self.cancelled:
            self._stop(self._stopped_status(), "warning")
        else:
            self._stop(tr("Could not find black borders: {v0}").format(v0=error))

    def _launch(self):
        executable, encoder, pixel = self.job_encoder
        try:
            with tempfile.NamedTemporaryFile(dir=self.target.parent, prefix=".mediaflo-encode-", suffix=".part",
                                             delete=False) as file:
                self.partial = Path(file.name)
            self.pass_number = 1 if two_pass_runs(self.encoding, encoder) == 2 else 0
            self.passlog = f"{self.partial}.pass" if self.pass_number else ""
            arguments = encode_args(self.row, self.partial, self.encoding, encoder, pixel, self.pass_number, self.passlog)
        except (OSError, ValueError) as error:
            self._stop(str(error))
            return
        self.stdout = b""
        self.stderr = b""
        self.file_progress = 0.0
        self.chapter_input = b""
        if self.pass_number != 1 and self.encoding.keep_chapters and self.row.get("chaptersEdited") and self.row["chapters"]:
            self.chapter_input = chapter_metadata(self.row["chapters"])
        self.active_time, self.resumed_at, self.frames = 0.0, time.monotonic(), 0
        self.set_state(busy=True, encoding=True, progress=0 if self.row["duration"] > 0 else -1, batchTotal=self.batch_total,
                       batchIndex=self.batch_total - len(self.pending), status=self._encoding_status(), statusLevel="active",
                       encodeStats={**IDLE_STATS, "file": self.row["name"], "elapsed": 0.0})
        self.process.start(executable, arguments)

    def _encoding_status(self):
        return tr("Encoding {v0}…").format(v0=self.row["name"])

    @Slot()
    def _encoder_started(self):
        if not self.cancelled:
            self.set_state(canPause=True)

    @Slot()
    def pauseEncoding(self):
        if not self.state["canPause"] or self.state["paused"]:
            return
        pid = self.process.processId()
        if not pid:
            return
        try:
            import psutil
        except ModuleNotFoundError as error:
            if error.name != "psutil":
                raise
            self.set_state(status=tr("Pause requires psutil. Install the packages in requirements.txt and try again."),
                           statusLevel="warning")
            return
        try:
            psutil.Process(pid).suspend()
        except psutil.Error as error:
            self.set_state(status=tr("Could not pause encoding: {v0}").format(v0=error), statusLevel="error")
            return
        if self.resumed_at is not None:
            self.active_time += time.monotonic() - self.resumed_at
            self.resumed_at = None
        self.set_state(paused=True, status=tr("Paused: {v0}").format(v0=self.row["name"]), statusLevel="active",
                       encodeStats={**self.state["encodeStats"], "elapsed": self.active_time})

    @Slot()
    def resumeEncoding(self):
        if not self.state["paused"] or self.state["stopping"]:
            return
        pid = self.process.processId()
        if pid:
            import psutil

            try:
                psutil.Process(pid).resume()
            except psutil.Error as error:
                self.set_state(status=tr("Could not resume encoding: {v0}").format(v0=error), statusLevel="error")
                return
        self.resumed_at = time.monotonic()
        self.set_state(paused=False, status=self._encoding_status() if pid else tr("Verifying encoded video…"),
                       statusLevel="active")
        if not pid and self.verify is None:
            self._next()

    @Slot()
    def stopEncoding(self):
        if not self.state["encoding"] or self.state["stopping"]:
            return
        self.cancelled = True
        self.set_state(stopping=True, canPause=False, paused=False, status=tr("Stopping encoding…"), statusLevel="active")
        if self.destination_worker is not None:
            self.destination_worker.cancel()
        elif self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
        elif self.verify is None and self.crop_worker is None:
            self._stop(self._stopped_status(), "warning")

    @staticmethod
    def _stopped_status():
        return tr("Encoding stopped. Completed outputs and unfinished queue entries were kept.")

    @Slot()
    def _write_chapters(self):
        if not self.chapter_input:
            return
        if self.process.write(self.chapter_input) != len(self.chapter_input):
            self.stderr = tr("Could not send chapter markers to FFmpeg.").encode()
            self.process.kill()
        else:
            self.process.closeWriteChannel()

    def _progress(self):
        lines = (self.stdout + bytes(self.process.readAllStandardOutput())).split(b"\n")
        self.stdout = lines.pop()
        for line in lines:
            key, _, value = line.partition(b"=")
            value = value.strip()
            if key == b"frame" and value.isdigit():
                self.frames = int(value)
            elif key == b"out_time_us" and value.isdigit() and self.row["duration"] > 0:
                self.file_progress = min(1.0, int(value) / 1_000_000 / self.row["duration"])
            elif key == b"progress" and not self.state["paused"]:
                self._report_progress()

    def _encode_time(self):
        """Seconds spent encoding the current file, leaving out time spent paused."""
        return self.active_time + (time.monotonic() - self.resumed_at if self.resumed_at is not None else 0.0)

    def _report_progress(self):
        elapsed = self._encode_time()
        done = self.file_progress if self.row["duration"] > 0 else None
        if done is not None and self.pass_number:
            done = (done + self.pass_number - 1) / 2
        # Rates come from active time, as FFmpeg's own fps and speed keep counting while it is paused.
        remaining = elapsed * (1 - done) / done if done and done >= 0.01 and elapsed >= 2 else -1.0
        fps = self.frames / elapsed if self.frames and elapsed >= 1 else -1.0
        stats = {"file": self.row["name"], "elapsed": elapsed, "remaining": remaining, "fps": fps}
        if done is None:
            self.set_state(encodeStats=stats)
        else:
            self.set_state(progress=min(99, int(done * 100)), encodeStats=stats)

    def _errors(self):
        self.stderr = (self.stderr + bytes(self.process.readAllStandardError()))[-4096:]

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            if self.cancelled:
                self._stop(self._stopped_status(), "warning")
            else:
                self._stop(self.process.errorString())

    def _finished(self, code, status):
        self._errors()
        if self.cancelled:
            self._stop(self._stopped_status(), "warning")
        elif code or status != QProcess.ExitStatus.NormalExit:
            self._stop(tr("Encoding failed: {v0}").format(
                v0=self.stderr.decode(errors="replace").strip() or self.process.errorString()))
        elif self.pass_number == 1:
            self._second_pass()
        else:
            self._remove_pass_logs()
            partial = self.partial
            self.verify = Worker(lambda: probe_media(partial)["streams"][0])
            self.verify.signals.finished.connect(self._publish)
            self.verify.signals.failed.connect(self._verification_failed)
            self.set_state(canPause=False)
            self.verify.start()

    def _second_pass(self):
        executable, encoder, pixel = self.job_encoder
        self.pass_number = 2
        try:
            arguments = encode_args(self.row, self.partial, self.encoding, encoder, pixel, 2, self.passlog)
        except (OSError, ValueError) as error:
            self._stop(str(error))
            return
        self.stdout = b""
        self.stderr = b""
        self.file_progress, self.frames = 0.0, 0
        if self.encoding.keep_chapters and self.row.get("chaptersEdited") and self.row["chapters"]:
            self.chapter_input = chapter_metadata(self.row["chapters"])
        self.process.start(executable, arguments)

    def _remove_pass_logs(self):
        """Delete the logs a two-pass encode wrote beside its output, which each encoder names its own way."""
        if not self.passlog:
            return ""
        log = Path(self.passlog)
        self.passlog = ""
        problems = []
        for path in log.parent.glob(f"{log.name}*"):
            try:
                path.unlink()
            except OSError as error:
                problems.append(str(error))
        return "\n".join(problems)

    @Slot(str)
    def _verification_failed(self, error):
        if self.cancelled:
            self._stop(self._stopped_status(), "warning")
        else:
            self._stop(error)

    @Slot(object)
    def _publish(self, video):
        self.verify = None
        if self.cancelled:
            self._stop(self._stopped_status(), "warning")
            return
        depth = video_depth(video)
        if depth != self.depth:
            self._stop(tr("The encoder produced {v0}-bit video instead of the requested {v1}-bit video.").format(
                v0=depth, v1=self.depth))
            return
        level = self.encoding.level
        if level != "auto" and video.get("level") != video_level_id(self.encoding.codec, level):
            self._stop(tr("The encoder did not produce the requested video level {v0}. Try Auto or a different encoder.").format(
                v0=level))
            return
        try:
            # Only replace an output explicitly approved during preflight.
            if self.replacement is not None:
                if output_stamp(self.target) != self.replacement:
                    raise ValueError(tr("The approved output changed during encoding: {v0}").format(v0=self.target))
                os.replace(self.partial, self.target)
            elif os.name == "nt":
                os.rename(self.partial, self.target)  # Windows rename fails if the destination exists.
            else:
                os.link(self.partial, self.target)
                self.partial.unlink()
            self.partial = None
        except (OSError, ValueError) as error:
            self._stop(tr("Could not publish the encoded file: {v0}").format(v0=error))
            return
        if self.destination_transfer is not None:
            self._send_to_destination()
            return
        self._finish_published_output()

    def _send_to_destination(self):
        target = self.target
        transfer = self.destination_transfer
        options = dict(self.destination_options)
        self.set_state(canPause=False, progress=0, encodeStats=IDLE_STATS,
                       status=tr("Sending {v0} to {v1}…").format(v0=target.name, v1=self.destination_plugin.name),
                       statusLevel="active")

        def send(control):
            def report(status, fraction=None, speed=""):
                if not isinstance(status, str) or not status.strip() or len(status) > 300:
                    raise ValueError("Destination progress status must be non-empty text of at most 300 characters.")
                if fraction is not None and (isinstance(fraction, bool) or not isinstance(fraction, (int, float))
                                             or not isfinite(fraction) or not 0 <= fraction <= 1):
                    raise ValueError("Destination progress must be a fraction from 0 to 1.")
                if not isinstance(speed, str) or len(speed) > 80:
                    raise ValueError("Destination transfer speed must be text of at most 80 characters.")
                control.describe(status=status.strip(), fraction=fraction, speed=speed.strip())

            return transfer(target, target.name, options, report, control.cancel_event)

        self.destination_worker = Worker(send, reports_progress=True)
        self.destination_worker.signals.detail.connect(self._destination_progress)
        self.destination_worker.signals.finished.connect(self._destination_sent)
        self.destination_worker.signals.failed.connect(self._destination_failed)
        self.destination_worker.start()

    @Slot(object)
    def _destination_progress(self, detail):
        if not isinstance(detail, dict):
            return
        fraction = detail.get("fraction")
        status = detail.get("status", "")
        speed = detail.get("speed", "")
        if not isinstance(status, str):
            return
        if speed:
            status += " · " + speed
        progress = round(fraction * 100) if isinstance(fraction, (int, float)) and not isinstance(fraction, bool) else -1
        self.set_state(progress=progress, status=status, statusLevel="active")

    @Slot(object)
    def _destination_sent(self, result):
        self.destination_worker = None
        if result is not None:
            self._destination_failed("Destination transfer must return None on success.")
            return
        if self.cancelled:
            self._stop(self._stopped_status(), "warning")
            return
        try:
            self.target.unlink()
        except OSError as error:
            self._stop(tr("The destination received the file, but its local copy remains at {v0}: {v1}").format(
                v0=self.target, v1=error), "warning")
            return
        self._finish_published_output()

    @Slot(str)
    def _destination_failed(self, error):
        self.destination_worker = None
        if self.cancelled:
            self._stop(self._stopped_status(), "warning")
            return
        self._stop(tr("Destination transfer failed. The verified local file is available at {v0}: {v1}").format(
            v0=self.target, v1=error))

    def _finish_published_output(self):
        if self.plugin.badge and self.destination_transfer is None:
            try:
                plugin_badges.mark([str(self.target)], self.plugin.identifier)
            except OSError:
                pass
        waiting = self.waiting_sidecars.pop(self.row["path"], {})
        if self.destination_transfer is None:
            self.encoded_outputs[self.row["path"]] = self.target
            if waiting:
                self._place_sidecars(self.target, list(waiting.values()))
        self._discard_previews(self.row["path"])
        self.set_state(inputs=[row for row in self.state["inputs"] if row["path"] != self.row["path"]])
        self._next()

    def _cleanup_destination_staging(self):
        if self.destination_staging is None:
            return ""
        path = self.destination_staging
        if not path.exists():
            self.destination_staging = None
            return ""
        try:
            if next(path.iterdir(), None) is not None:
                return tr("Verified local files remain in {v0}.").format(v0=path)
        except OSError as error:
            return tr("Could not inspect the local destination folder {v0}: {v1}").format(v0=path, v1=error)
        try:
            path.rmdir()
        except OSError as error:
            return tr("Could not remove the temporary folder {v0}: {v1}").format(v0=path, v1=error)
        self.destination_staging = None
        return ""

    def _stop(self, status, level="error"):
        self.pass_number = 0
        if self._remove_pass_logs():
            status += "\n" + tr("Could not remove the two-pass logs.")
        if self.partial is not None:
            try:
                self.partial.unlink(missing_ok=True)
            except OSError as error:
                status += "\n" + tr("Could not remove the partial output: {v0}").format(v0=error)
                level = "error"
            self.partial = None
        staging_status = self._cleanup_destination_staging()
        if staging_status:
            status += "\n" + staging_status
        self.verify = None
        self.pending.clear()
        # A scan started during the encode keeps running and finishes as an ordinary scan.
        scanning = self.scan is not None and self.state["encoding"]
        if not scanning:
            self.scan = None
        self.set_state(busy=scanning, scanning=scanning, encoding=False, canPause=False, paused=False, stopping=False,
                       progress=-1, batchTotal=0, batchIndex=0, status=status, statusLevel=level, encodeStats=IDLE_STATS)

    @Slot()
    def cancel(self):
        if self.scan is not None:
            self.scan.cancel()
        elif self.state["encoding"]:
            self.stopEncoding()

    def reject(self):
        working = self.state["busy"] or bool(self.work_in_progress())
        if self.owner is not None and (working or self.state["inputs"]):
            self.hide()
            return
        if not working:
            self.close_for_shutdown()

    def close_for_shutdown(self):
        self._clear_previews()
        if self.upload_worker is not None:
            self.upload_worker.cancel()
            for signal in (self.upload_worker.signals.detail, self.upload_worker.signals.finished, self.upload_worker.signals.failed):
                signal.disconnect()
            self.upload_worker = None
        super().reject()

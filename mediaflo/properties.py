import json
import os
import re
import subprocess
from collections import Counter
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from .core import MEDIA_FIELDS, subtitle_language
from .i18n import tr
from .tools import bundled_or_installed


def ffprobe_executable():
    return bundled_or_installed("ffprobe")


@lru_cache(maxsize=16)
def tool_version(executable, flag="-version"):
    """(version, build) a program reports, such as ("8.1.3", "n8.1.3-1004-g8524289d26-20261129") for FFprobe or
    ("103.0", "v103.0") for mkvpropedit, or ("", "") when it cannot say."""
    if not executable:
        return "", ""
    try:
        result = subprocess.run([executable, flag], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return "", ""
    first = (result.stdout or result.stderr).strip().splitlines()[:1]
    match = re.search(r"(?:\bversion\s+|\s)(n?v?(\d+(?:\.\d+)+)\S*)", first[0]) if first else None
    return (match.group(2), match.group(1)) if match else ("", "")


def probe_media(path, *, chapters=False):
    executable = ffprobe_executable()
    if not executable:
        raise RuntimeError("FFprobe is unavailable for this system. Install FFmpeg or restore MediaFlo's bundled files.")
    command = [executable, "-v", "error", "-show_format", "-show_streams"]
    if chapters:
        command.append("-show_chapters")
    command += ["-of", "json", "-i", str(Path(path).absolute())]
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
    except OSError as error:
        raise RuntimeError(f"Could not start FFprobe: {error}") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Reading media properties timed out after 30 seconds.") from error
    if result.returncode:
        raise RuntimeError("Could not read media properties: " + (result.stderr.strip() or "FFprobe failed."))
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("FFprobe returned invalid media information.") from error
    if not isinstance(data, dict) or not isinstance(data.get("streams", []), list) or not isinstance(data.get("format", {}), dict):
        raise RuntimeError("FFprobe returned invalid media information.")
    return data


def duration_text(value):
    try:
        seconds = int(float(value))
        if seconds < 0:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return "Unknown"
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"


def bitrate_text(value):
    try:
        rate = int(value)
        return f"{rate / 1000:,.0f} kb/s" if rate > 0 else "Unknown"
    except (TypeError, ValueError, OverflowError):
        return "Unknown"


def size_text(size, units="binary"):
    """A file size using binary (GiB, MiB, KiB) or decimal (GB, MB, KB) units."""
    base = 1000 if units == "decimal" else 1024
    labels = ("GB", "MB", "KB") if units == "decimal" else ("GiB", "MiB", "KiB")
    if size >= base ** 3:
        return f"{size / base ** 3:,.2f} {labels[0]}"
    if size >= base ** 2:
        return f"{size / base ** 2:,.1f} {labels[1]}"
    return f"{size / base:,.0f} {labels[2]}"


def file_size_text(path, units="binary"):
    """The size of the file at `path`, or "" when it cannot be read."""
    try:
        return size_text(os.path.getsize(path), units)
    except OSError:
        return ""


def media_property_sections(data, units="binary"):
    container = data.get("format") or {}
    try:
        size = int(container.get("size"))
        formatted_size = size_text(size, units) if size >= 0 else "Unknown"
    except (TypeError, ValueError, OverflowError):
        formatted_size = "Unknown"
    sections = [("File", [("Container", container.get("format_name") or "Unknown"),
                          ("Duration", duration_text(container.get("duration"))),
                          ("Size", formatted_size), ("Overall bitrate", bitrate_text(container.get("bit_rate")))])]
    counts = {"video": 0, "audio": 0, "subtitle": 0}
    for stream in data.get("streams", []):
        if not isinstance(stream, dict):
            continue
        kind = stream.get("codec_type")
        if kind not in counts or (kind == "video" and (stream.get("disposition") or {}).get("attached_pic")):
            continue
        counts[kind] += 1
        tags = stream.get("tags") or {}
        codec = stream.get("codec_long_name") or stream.get("codec_name") or "Unknown"
        if stream.get("codec_long_name") and stream.get("codec_name"):
            codec += f" ({stream['codec_name']})"
        fields = [("Codec", codec)]
        if stream.get("profile") and stream["profile"] != "unknown":
            fields.append(("Profile", stream["profile"]))
        if kind == "video":
            width, height = stream.get("width"), stream.get("height")
            fields.append(("Resolution", f"{width} × {height}" if width and height else "Unknown"))
            try:
                rate = Fraction(stream.get("avg_frame_rate") or "0")
                if rate > 0:
                    fields.append(("Frame rate", f"{float(rate):.3f}".rstrip("0").rstrip(".") + " fps"))
            except (ValueError, ZeroDivisionError, TypeError, OverflowError):
                pass
        if kind in {"audio", "subtitle"}:
            fields.append(("Language", tags.get("language") or "Unknown"))
        if kind == "audio":
            layout = stream.get("channel_layout")
            channels = stream.get("channels")
            fields.append(("Channels", f"{channels} ({layout})" if channels and layout else str(channels or layout or "Unknown")))
            sample_rate = stream.get("sample_rate")
            fields.append(("Sample rate", f"{sample_rate} Hz" if sample_rate else "Unknown"))
        if tags.get("title"):
            fields.append(("Track title", tags["title"]))
        if stream.get("bit_rate"):
            fields.append(("Bitrate", bitrate_text(stream["bit_rate"])))
        disposition = stream.get("disposition") or {}
        flags = [label for key, label in (("default", "Default"), ("forced", "Forced"), ("hearing_impaired", "Hearing impaired"))
                 if disposition.get(key)]
        if flags:
            fields.append(("Flags", ", ".join(flags)))
        sections.append((f"{kind.capitalize()} track {counts[kind]}", fields))
    for kind, count in counts.items():
        if not count:
            sections.append((f"{kind.capitalize()} tracks", [("Tracks", "None")]))
    return sections


VIDEO_CODECS = {"hevc": "H265", "h264": "H264", "vvc": "H266", "av1": "AV1", "vp9": "VP9", "vp8": "VP8", "mpeg2video": "MPEG2",
                "mpeg1video": "MPEG1", "mpeg4": "MPEG4", "vc1": "VC1"}
AUDIO_CODECS = {"aac": "AAC", "ac3": "AC3", "eac3": "EAC3", "truehd": "TrueHD", "dts": "DTS", "flac": "FLAC", "opus": "Opus",
                "vorbis": "Vorbis", "mp3": "MP3", "mp2": "MP2", "alac": "ALAC"}
# The smallest width and height that still count as each resolution, so a cropped 1920 × 800 film is 1080p.
RESOLUTIONS = ((7600, 4300, "4320p"), (3800, 2100, "2160p"), (2500, 1400, "1440p"), (1900, 1060, "1080p"), (1260, 700, "720p"),
               (1000, 560, "576p"), (840, 470, "480p"))
CHANNELS = {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}
QUALITIES = {"4320p": "8K", "2160p": "4K"}


def language_code(stream):
    """A track's language as written in the file, in capitals (ENG), or "" when it is not set."""
    code = str((stream.get("tags") or {}).get("language") or "").strip().upper()
    return code if code.isascii() and code.isalpha() and 2 <= len(code) <= 3 and code != "UND" else ""


def media_details(data):
    """Short names for a file's main video and audio tracks, plus the audio track count for the File card.

    Returns resolution (2160p), quality (the resolution with 2160p as 4K and 4320p as 8K), codec (H265), hdr (HDR10,
    HLG, or DV; empty without HDR), audio (EAC3), channels (5.1), language (ENG, for the main audio track), and
    languages (JPN+ENG, for every audio track). Unknown filename fields are empty. HDR10+ is reported as HDR10: it
    is marked on frames, not the track."""
    details: dict[str, str | int] = dict.fromkeys(MEDIA_FIELDS, "")
    streams = [stream for stream in data.get("streams", []) if isinstance(stream, dict)]
    video = next((stream for stream in streams
                  if stream.get("codec_type") == "video" and not (stream.get("disposition") or {}).get("attached_pic")), None)
    if video:
        width, height = video.get("width"), video.get("height")
        if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
            details["resolution"] = next((name for wide, tall, name in RESOLUTIONS if width >= wide or height >= tall), f"{height}p")
            details["quality"] = QUALITIES.get(details["resolution"], details["resolution"])
        codec = video.get("codec_name") or ""
        details["codec"] = VIDEO_CODECS.get(codec, codec.upper())
        side_data = [entry.get("side_data_type", "") for entry in video.get("side_data_list") or [] if isinstance(entry, dict)]
        if any("DOVI" in name for name in side_data):
            details["hdr"] = "DV"
        else:
            details["hdr"] = {"smpte2084": "HDR10", "arib-std-b67": "HLG"}.get(video.get("color_transfer"), "")
    tracks = [stream for stream in streams if stream.get("codec_type") == "audio"]
    details["audio_track_count"] = len(tracks)
    audio = next((stream for stream in tracks if (stream.get("disposition") or {}).get("default")), tracks[0] if tracks else None)
    if audio:
        codec, profile = audio.get("codec_name") or "", audio.get("profile") or ""
        name = "PCM" if codec.startswith("pcm_") else AUDIO_CODECS.get(codec, codec.upper())
        if codec == "dts" and "DTS:X" in profile:
            name = "DTS-X"
        elif codec == "dts" and profile in ("DTS-HD MA", "DTS-HD HRA", "DTS-ES"):
            name = profile
        elif "Atmos" in profile:
            name += " Atmos"
        details["audio"] = name
        layout = str(audio.get("channel_layout") or "")
        count = audio.get("channels")
        details["channels"] = layout[:3] if layout[:1].isdigit() and layout[1:2] == "." else CHANNELS.get(count, f"{count}.0" if count else "")
        details["language"] = language_code(audio)
        details["languages"] = "+".join(dict.fromkeys(filter(None, map(language_code, [audio, *tracks]))))
    # The length in minutes, for the file list's length: rule; not a filename field.
    try:
        seconds = float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        seconds = 0
    if seconds > 0:
        details["minutes"] = round(seconds / 60, 1)
    return details


def read_media_details(path):
    """The media_details() of a file, or None when it cannot be read."""
    try:
        return media_details(probe_media(path))
    except RuntimeError:
        return None


def track_info(data):
    """Track details in probe data: audio languages, with and without codec and channel count, and embedded subtitle
    languages. Subtitles keep their forced and hearing-impaired flags."""
    info = {"audio": [], "audio_detail": [], "subtitle": [], "subtitle_files": []}
    for stream in data.get("streams", []):
        if not isinstance(stream, dict) or stream.get("codec_type") not in ("audio", "subtitle"):
            continue
        label = subtitle_language((stream.get("tags") or {}).get("language") or "") or "Unknown"
        if stream["codec_type"] == "audio":
            codec = (stream.get("codec_name") or "unknown").upper()
            channels = stream.get("channels")
            info["audio"].append(label)
            info["audio_detail"].append(f"{label} {codec} {channels}ch" if channels else f"{label} {codec}")
            continue
        disposition = stream.get("disposition") or {}
        if disposition.get("forced"):
            label += " forced"
        if disposition.get("hearing_impaired"):
            label += " SDH"
        info["subtitle"].append(label)
    return info


def track_languages(data):
    """Audio and subtitle languages in probe data."""
    info = track_info(data)
    return {"audio": info["audio"], "subtitle": info["subtitle"]}


def read_track_languages(files):
    """Read each file's tracks and add the languages of its linked subtitle files.

    `files` holds (path, linked) pairs. Returns (path, info, error); info is None when the file cannot be read.
    """
    results = []
    for path, linked in files:
        try:
            info = track_info(probe_media(path))
            info["subtitle_files"] = list(linked)
            results.append((path, info, ""))
        except RuntimeError as error:
            results.append((path, None, str(error)))
    return results


def track_labels(info, merge_files=False, details=False):
    """The labels to compare for one file. With `merge_files`, a linked subtitle file counts the same as an embedded
    track in that language; with `details`, audio is compared by codec and channel count as well as language."""
    files = list(info["subtitle_files"]) if merge_files else [f"{label} ({tr('file')})" for label in info["subtitle_files"]]
    return {"audio": list(info["audio_detail"] if details else info["audio"]), "subtitle": info["subtitle"] + files}


def compare_tracks(profiles):
    """Compare each file's audio and subtitle languages with the most common set of each kind.

    `profiles` maps a file name to its track_languages() result. Returns (common, differences): the most common set
    for each kind, and for each file what it lacks (missing) and has beyond that set (extra).
    """
    sets = {name: {kind: frozenset(labels) for kind, labels in languages.items()} for name, languages in profiles.items()}
    common = {}
    for kind in ("audio", "subtitle"):
        counts = Counter(languages[kind] for languages in sets.values())
        common[kind] = counts.most_common(1)[0][0] if counts else frozenset()
    differences = {name: {kind: (sorted(common[kind] - languages[kind]), sorted(languages[kind] - common[kind]))
                          for kind in ("audio", "subtitle")}
                   for name, languages in sets.items()}
    return common, differences

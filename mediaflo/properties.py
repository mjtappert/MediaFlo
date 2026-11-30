import json
import os
import platform
import shutil
import subprocess
from collections import Counter
from fractions import Fraction
from pathlib import Path

from .core import subtitle_language
from .i18n import tr


def ffprobe_executable():
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system in {"linux", "windows"} and machine in {"x86_64", "amd64"}:
        filename = "ffprobe.exe" if system == "windows" else "ffprobe"
        bundled = Path(__file__).parent / "vendor" / "ffprobe" / f"{system}-x86_64" / "bin" / filename
        if bundled.is_file():
            return str(bundled)
    return shutil.which("ffprobe")


def probe_media(path):
    executable = ffprobe_executable()
    if not executable:
        raise RuntimeError("FFprobe is unavailable for this system. Install FFmpeg or restore MediaFlo's bundled files.")
    command = [executable, "-v", "error", "-show_format", "-show_streams", "-of", "json", "-i", str(Path(path).absolute())]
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


def media_property_sections(data):
    container = data.get("format") or {}
    try:
        size = int(container.get("size"))
        size_text = f"{size / (1024 ** 2):,.1f} MiB" if size >= 0 else "Unknown"
    except (TypeError, ValueError, OverflowError):
        size_text = "Unknown"
    sections = [("File", [("Container", container.get("format_name") or "Unknown"),
                          ("Duration", duration_text(container.get("duration"))),
                          ("Size", size_text), ("Overall bitrate", bitrate_text(container.get("bit_rate")))])]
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

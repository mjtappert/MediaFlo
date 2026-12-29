"""Removes audio tracks from a video and chooses its default audio track, without re-encoding anything.

MP4 and M4V files are copied stream for stream by FFmpeg, and their iTunes tags and cover art are then copied back with
mutagen, since FFmpeg leaves some of them out, such as content ratings. MKV files are copied by mkvmerge from
MKVToolNix, which keeps their tags, attachments, and chapters as they are; FFmpeg would turn MKV cover art into a video
track and drop season and series tags. The copy is written beside the original and checked, and then takes its place;
the original goes to the trash or is replaced.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from mutagen.mp4 import MP4

from .frames import ffmpeg_executable
from .i18n import tr
from .inplace import top_level_atoms
from .mkv import MKV_SUFFIXES, tool as mkv_tool
from .properties import AUDIO_CODECS, CHANNELS, bitrate_text, probe_media


class Cancelled(Exception):
    """The copy was stopped before it replaced the original. Nothing was changed."""


def audio_tracks(data):
    """The audio tracks in probe data, in order: stream index, codec, language, channels, title, bitrate, default."""
    tracks = []
    for stream in data.get("streams", []):
        if not isinstance(stream, dict) or stream.get("codec_type") != "audio":
            continue
        tags = stream.get("tags") or {}
        codec, profile = stream.get("codec_name") or "", stream.get("profile") or ""
        name = "PCM" if codec.startswith("pcm_") else AUDIO_CODECS.get(codec, codec.upper() or "?")
        if codec == "dts" and profile.startswith("DTS-"):
            name = profile
        layout, channels = str(stream.get("channel_layout") or ""), stream.get("channels")
        tracks.append({"index": stream.get("index"), "codec": codec, "codec_text": name,
                       "language": str(tags.get("language") or "").lower() if tags.get("language") != "und" else "",
                       "channels": channels or 0,
                       "channels_text": layout[:3] if layout[:1].isdigit() and layout[1:2] == "." else CHANNELS.get(channels, f"{channels}.0" if channels else ""),
                       "title": str(tags.get("title") or tags.get("name") or ""),
                       "bitrate": stream.get("bit_rate") or tags.get("BPS") or "",
                       "default": bool((stream.get("disposition") or {}).get("default"))})
    return tracks


def track_text(track, bitrate=True):
    """One line describing a track: ENG · AC3 · 5.1 · 640 kb/s · “Surround”."""
    parts = [track["language"].upper() or tr("Unknown language"), track["codec_text"], track["channels_text"]]
    if bitrate and track["bitrate"]:
        parts.append(bitrate_text(track["bitrate"]))
    if track["title"]:
        parts.append(f"“{track['title']}”")
    return " · ".join(part for part in parts if part and part != "Unknown")


def track_kind(track):
    """What makes tracks in different files the same kind, such as the English AC3 5.1 track of every episode in a
    season: codec, language, channels, and title. Bitrates differ from file to file, so they are left out."""
    return (track["codec"], track["language"], track["channels"], track["title"])


def track_kinds(files):
    """Each kind of audio track in `files` (lists of tracks), in the order first seen: (kind, an example track, how
    many files have it, how many files have it as their default)."""
    kinds = {}
    for tracks in files:
        for kind in dict.fromkeys(map(track_kind, tracks)):
            example = next(track for track in tracks if track_kind(track) == kind)
            entry = kinds.setdefault(kind, [kind, example, 0, 0])
            entry[2] += 1
            entry[3] += any(track["default"] and track_kind(track) == kind for track in tracks)
    return [tuple(entry) for entry in kinds.values()]


def plan_tracks(tracks, keep_kinds, default_kind):
    """For one file: (stream indices to keep, the default track's index, why it is left alone). The default is the
    first kept track of `default_kind`, or the first kept track when the file has none. The reason is empty when the
    file changes."""
    keep = [track["index"] for track in tracks if track_kind(track) in keep_kinds]
    if not keep:
        return [], None, tr("It would have no audio tracks left.")
    default = next((track["index"] for track in tracks if track["index"] in keep and track_kind(track) == default_kind), keep[0])
    if len(keep) == len(tracks) and [track["index"] for track in tracks if track["default"]] == [default]:
        return keep, default, tr("It already has only these tracks, with this default.")
    return keep, default, ""


def free_space_needed(path):
    """The free space a copy needs: the file's size and a little room for the container."""
    return os.path.getsize(path) + 16 * 1024 * 1024


def temporary_path(path):
    path = Path(path)
    return path.with_name(f".{path.stem}.mediaflo-audio{path.suffix}")


def starts_with_moov(path):
    """Whether an MP4 keeps its tags before its media data ("fast start"), so the copy can be laid out the same way."""
    try:
        names = [name for name, _, _ in top_level_atoms(path)]
    except (OSError, ValueError):
        return False
    return b"moov" in names and b"mdat" in names and names.index(b"moov") < names.index(b"mdat")


def ffmpeg_command(executable, path, output, data, keep, default):
    """The FFmpeg command that copies an MP4 with only the `keep` audio tracks (stream indices) and `default` as the
    default track. Cover art and chapter text tracks are left out: the tags are copied back afterwards, and FFmpeg
    writes chapters again from the file's chapter list."""
    command = [executable, "-v", "error", "-nostdin", "-nostats", "-progress", "pipe:1", "-i", str(path)]
    names, audio = [], 0
    for stream in data.get("streams", []):
        if not isinstance(stream, dict):
            continue
        kind = stream.get("codec_type")
        if kind == "audio" and stream.get("index") not in keep:
            continue
        if kind == "video" and (stream.get("disposition") or {}).get("attached_pic"):
            continue
        if kind == "data" and stream.get("codec_tag_string") == "text":
            continue
        if kind not in ("video", "audio", "subtitle", "data"):
            continue
        command += ["-map", f"0:{stream['index']}"]
        tags = stream.get("tags") or {}
        # FFmpeg reads an MP4 track's name as "name" but only writes "title".
        names.append(tags.get("title") or tags.get("name") or "")
        if kind == "audio":
            flag = "+default" if stream.get("index") == default else "-default"
            command += [f"-disposition:a:{audio}", flag]
            audio += 1
    command += ["-c", "copy", "-map_metadata", "0", "-map_chapters", "0"]
    for number, name in enumerate(names):
        if name:
            command += [f"-metadata:s:{number}", f"title={name}"]
    if starts_with_moov(path):
        command += ["-movflags", "+faststart"]
    return command + ["-f", "mp4", "-y", str(output)]


def mkvmerge_command(executable, path, output, keep, default, data):
    """The mkvmerge command that copies an MKV with only the `keep` audio tracks and `default` as the default track.
    mkvmerge numbers tracks in the order FFprobe lists them, before any attachments."""
    tracks = mkv_track_streams(data)
    ids = {stream.get("index"): number for number, stream in enumerate(tracks)}
    command = [executable, "--gui-mode", "-o", str(output), "--audio-tracks", ",".join(str(ids[index]) for index in keep)]
    for index in keep:
        command += ["--default-track-flag", f"{ids[index]}:{1 if index == default else 0}"]
    return command + [str(path)]


def mkv_track_streams(data):
    """Streams mkvmerge numbers as tracks, excluding attachments and cover-art pictures."""
    return [stream for stream in data.get("streams", []) if isinstance(stream, dict) and stream.get("codec_type") != "attachment"
            and not ((stream.get("disposition") or {}).get("attached_pic") and (stream.get("tags") or {}).get("filename"))]


def mkvmerge_order_command(executable, path, output, data, order):
    """The mkvmerge command that copies every track in the requested order; positions refer to FFprobe track order."""
    tracks = mkv_track_streams(data)
    if sorted(order) != list(range(len(tracks))):
        raise RuntimeError(tr("Choose an order that includes every track exactly once."))
    track_order = ",".join(f"0:{position}" for position in order)
    return [executable, "--gui-mode", "--track-order", track_order, "-o", str(output), str(path)]


def run_copy(command, duration, progress, cancelled):
    """Run FFmpeg or mkvmerge, reporting progress from 0 to 100 and stopping when `cancelled()` becomes true."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL,
                                       text=True, encoding="utf-8", errors="replace", creationflags=flags)
        except OSError as error:
            raise RuntimeError(tr("Could not start {v0}: {v1}").format(v0=Path(command[0]).stem, v1=error)) from error
        with process:
            output = []
            for line in process.stdout:
                line = line.strip()
                output.append(line)
                if cancelled():
                    process.kill()
                    process.wait()
                    raise Cancelled()
                if line.startswith("out_time_us=") and duration > 0:
                    try:
                        progress(min(int(int(line.split("=", 1)[1]) / 1e4 / duration), 99))
                    except ValueError:
                        pass
                elif line.startswith("#GUI#progress "):
                    try:
                        progress(min(int(line.split()[1].rstrip("%")), 99))
                    except (IndexError, ValueError):
                        pass
        process.wait()
        errors.seek(0)
        message = (errors.read().decode("utf-8", errors="replace").strip()
                   or "\n".join(line for line in output if "error" in line.lower())).strip()[-400:]
    # mkvmerge exits with 1 for warnings; only 2 and above are errors.
    if process.returncode and not (process.returncode == 1 and "mkvmerge" in Path(command[0]).name.lower()):
        raise RuntimeError(tr("The copy could not be made: {v0}").format(v0=message or tr("exit code {v0}").format(v0=process.returncode)))


def copy_mp4_tags(source, target):
    """Copy every iTunes tag, including cover art and content ratings, from one MP4 to another."""
    original = MP4(source)
    copy = MP4(target)
    if copy.tags is None:
        copy.add_tags()
    copy.tags.clear()
    for key, value in (original.tags or {}).items():
        copy.tags[key] = value
    copy.save()


def duration_of(data):
    try:
        return float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


def check_copy(original, copy, keep, default):
    """Make sure the copy has the same video and subtitles, only the kept audio tracks with the right default, and the
    same length. Raises RuntimeError describing the first difference."""
    def tracks(data, kind):
        return [stream for stream in data.get("streams", []) if isinstance(stream, dict) and stream.get("codec_type") == kind
                and not (stream.get("disposition") or {}).get("attached_pic")]

    for kind, name in (("video", tr("video")), ("subtitle", tr("subtitle"))):
        if len(tracks(copy, kind)) != len(tracks(original, kind)):
            raise RuntimeError(tr("The copy has a different number of {v0} tracks, so the original was kept.").format(v0=name))
    wanted = [stream for stream in tracks(original, "audio") if stream.get("index") in keep]
    made = tracks(copy, "audio")
    if [stream.get("codec_name") for stream in made] != [stream.get("codec_name") for stream in wanted]:
        raise RuntimeError(tr("The copy's audio tracks are not the ones that were kept, so the original was kept."))
    position = [stream.get("index") for stream in wanted].index(default)
    if not (made[position].get("disposition") or {}).get("default"):
        raise RuntimeError(tr("The copy's default audio track was not set, so the original was kept."))
    before, after = duration_of(original), duration_of(copy)
    if before and abs(before - after) > max(2.0, before * 0.01):
        raise RuntimeError(tr("The copy is {v0:.0f} seconds long instead of {v1:.0f}, so the original was kept.").format(v0=after, v1=before))


def move_to_trash(path):
    """Move a file to the system trash; returns whether it worked."""
    return trash_file(path) is not None


def trash_file(path):
    """Move a file to the system trash. Returns where it went, "" when it went somewhere that cannot be found (only the
    Linux trash is looked in), and None when it could not be moved."""
    from PySide6.QtCore import QFile
    path = os.path.abspath(path)
    result = QFile.moveToTrash(path)
    if not (result[0] if isinstance(result, tuple) else result):
        return None
    try:
        return trash_location(path)
    except OSError:
        return ""


def trash_location(original):
    """Where the freedesktop trash (Linux) put the file that was at `original` a moment ago, or "": the newest of its
    entries whose .trashinfo gives that path, in the user's trash or the one on the file's own drive."""
    if not sys.platform.startswith("linux"):
        return ""
    from urllib.parse import unquote

    original = os.path.join(os.path.realpath(os.path.dirname(original)), os.path.basename(original))
    top = Path(original).parent
    while not os.path.ismount(top) and top != top.parent:
        top = top.parent
    uid = os.getuid()
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    found = []
    for trash, base in ((Path(data) / "Trash", None), (top / ".Trash" / str(uid), top), (top / f".Trash-{uid}", top)):
        for info in (trash / "info").glob("*.trashinfo"):
            try:
                stored = next((line[5:].strip() for line in info.read_text(encoding="utf-8").splitlines() if line.startswith("Path=")), "")
                stored = unquote(stored)
                if base is not None and not os.path.isabs(stored):
                    stored = str(base / stored)
                kept = trash / "files" / info.name[:-len(".trashinfo")]
                if os.path.join(os.path.realpath(os.path.dirname(stored)), os.path.basename(stored)) == original and os.path.lexists(kept):
                    found.append((info.stat().st_mtime, str(kept)))
            except (OSError, UnicodeError):
                continue
    return max(found)[1] if found else ""
def remove_audio_tracks(path, keep, default, trash=True, progress=lambda percent: None, cancelled=lambda: False):
    """Keep only the audio tracks whose stream indices are in `keep`, make `default` the default one, and copy
    everything else as it is. The copy is written beside the file and checked before it takes the file's place; the
    original then goes to the trash, or is replaced when `trash` is false. Raises RuntimeError, or Cancelled, with
    the file unchanged."""
    path = Path(path)
    data = probe_media(path)
    keep = [track["index"] for track in audio_tracks(data) if track["index"] in set(keep)]
    if not keep or default not in keep:
        raise RuntimeError(tr("Keep at least one audio track and make one of them the default."))
    mkv = path.suffix.lower() in MKV_SUFFIXES
    executable = mkv_tool("mkvmerge") if mkv else ffmpeg_executable()
    if not executable:
        raise RuntimeError(tr("mkvmerge from MKVToolNix is needed to change MKV files. Install MKVToolNix, then reopen MediaFlo.")
                           if mkv else tr("FFmpeg is unavailable for this system. Install FFmpeg to change audio tracks."))
    if shutil.disk_usage(path.parent).free < free_space_needed(path):
        raise RuntimeError(tr("There is not enough free space beside the file for its copy ({v0:,.1f} GiB needed).").format(
            v0=free_space_needed(path) / 1024 ** 3))
    output = temporary_path(path)
    command = mkvmerge_command(executable, path, output, keep, default, data) if mkv \
        else ffmpeg_command(executable, path, output, data, keep, default)
    try:
        run_copy(command, duration_of(data), progress, cancelled)
        if not mkv:
            try:
                copy_mp4_tags(path, output)
            except Exception as error:
                raise RuntimeError(tr("The tags could not be copied to the new file, so the original was kept: {v0}").format(v0=error)) from error
        check_copy(data, probe_media(output), keep, default)
        if cancelled():
            raise Cancelled()
        shutil.copymode(path, output)
        if trash and not move_to_trash(path):
            raise RuntimeError(tr("The original could not be moved to the trash, so nothing was changed. Turn off Move the originals to the trash to replace it instead."))
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    try:
        os.replace(output, path)
    except OSError as error:
        if trash:
            raise RuntimeError(tr("The original is in the trash, but the new file could not take its name: {v0}. The new file is {v1}.").format(
                v0=error, v1=output)) from error
        output.unlink(missing_ok=True)
        raise RuntimeError(tr("The new file could not replace the original, which is unchanged: {v0}").format(v0=error)) from error
    progress(100)


def reorder_mkv_tracks(path, order, progress=lambda percent: None, cancelled=lambda: False):
    """Remux an MKV with every track in `order`, without re-encoding. Return the order that restores the prior layout."""
    path = Path(path)
    if path.suffix.lower() not in MKV_SUFFIXES:
        raise RuntimeError(tr("Track order can only be changed in MKV files."))
    executable = mkv_tool("mkvmerge")
    if not executable:
        raise RuntimeError(tr("mkvmerge from MKVToolNix is needed to change MKV files. Install MKVToolNix, then reopen MediaFlo."))
    if shutil.disk_usage(path.parent).free < free_space_needed(path):
        raise RuntimeError(tr("There is not enough free space beside the file for its copy ({v0:,.1f} GiB needed).").format(
            v0=free_space_needed(path) / 1024 ** 3))
    data = probe_media(path)
    tracks = mkv_track_streams(data)
    if sorted(order) != list(range(len(tracks))):
        raise RuntimeError(tr("Choose an order that includes every track exactly once."))
    if order == list(range(len(tracks))):
        raise RuntimeError(tr("The tracks are already in this order."))
    fd, temporary = tempfile.mkstemp(prefix=f".{path.stem}.mediaflo-order-", suffix=path.suffix, dir=path.parent)
    os.close(fd)
    Path(temporary).unlink()
    output = Path(temporary)
    try:
        command = mkvmerge_order_command(executable, path, output, data, order)
        run_copy(command, duration_of(data), progress, cancelled)
        copied = probe_media(output)
        def track_signature(stream):
            tags = stream.get("tags") or {}
            disposition = stream.get("disposition") or {}
            return (stream.get("codec_type"), stream.get("codec_name"),
                    tuple(sorted((key.casefold(), str(value)) for key, value in tags.items()
                                 if key.casefold() in ("language", "language_ietf", "title", "name"))),
                    tuple(sorted(key for key, value in disposition.items() if value and key != "attached_pic")))

        expected = [track_signature(tracks[position]) for position in order]
        actual = [track_signature(stream) for stream in mkv_track_streams(copied)]
        if actual != expected:
            raise RuntimeError(tr("The copied MKV's track order or track details did not read back as expected; the original was kept."))
        original_tags = {key.casefold(): value for key, value in ((data.get("format") or {}).get("tags") or {}).items()}
        copied_tags = {key.casefold(): value for key, value in ((copied.get("format") or {}).get("tags") or {}).items()}
        if original_tags.get("title") != copied_tags.get("title"):
            raise RuntimeError(tr("The copied MKV's title did not read back as expected; the original was kept."))
        def attachment_signature(media):
            return sorted((str(stream.get("codec_name") or ""), str((stream.get("tags") or {}).get("filename") or ""),
                           str((stream.get("tags") or {}).get("mimetype") or ""))
                          for stream in media.get("streams", []) if isinstance(stream, dict)
                          and (stream.get("codec_type") == "attachment"
                               or (stream.get("disposition") or {}).get("attached_pic")))
        if attachment_signature(data) != attachment_signature(copied):
            raise RuntimeError(tr("The copied MKV's attachments did not read back as expected; the original was kept."))
        before, after = duration_of(data), duration_of(copied)
        if before and abs(before - after) > max(2.0, before * 0.01):
            raise RuntimeError(tr("The copy is {v0:.0f} seconds long instead of {v1:.0f}, so the original was kept.").format(
                v0=after, v1=before))
        if cancelled():
            raise Cancelled()
        shutil.copymode(path, output)
        os.replace(output, path)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    progress(100)
    return [order.index(position) for position in range(len(order))]


# Languages offered for audio tracks, by the ISO 639-2 code FFmpeg and MKVToolNix write. Any other three-letter code
# can be typed in.
AUDIO_LANGUAGES = [
    ("eng", "English"), ("fre", "French"), ("ger", "German"), ("spa", "Spanish"), ("ita", "Italian"), ("por", "Portuguese"),
    ("dut", "Dutch"), ("swe", "Swedish"), ("nor", "Norwegian"), ("dan", "Danish"), ("fin", "Finnish"), ("ice", "Icelandic"),
    ("pol", "Polish"), ("cze", "Czech"), ("slo", "Slovak"), ("hun", "Hungarian"), ("rum", "Romanian"), ("bul", "Bulgarian"),
    ("hrv", "Croatian"), ("srp", "Serbian"), ("slv", "Slovenian"), ("est", "Estonian"), ("lav", "Latvian"), ("lit", "Lithuanian"),
    ("gre", "Greek"), ("tur", "Turkish"), ("rus", "Russian"), ("ukr", "Ukrainian"), ("heb", "Hebrew"), ("ara", "Arabic"),
    ("per", "Persian"), ("hin", "Hindi"), ("tam", "Tamil"), ("tel", "Telugu"), ("tha", "Thai"), ("vie", "Vietnamese"),
    ("ind", "Indonesian"), ("may", "Malay"), ("fil", "Filipino"), ("chi", "Chinese"), ("jpn", "Japanese"), ("kor", "Korean"),
    ("cat", "Catalan"), ("baq", "Basque"), ("glg", "Galician"), ("wel", "Welsh"), ("gle", "Irish"), ("lat", "Latin"),
]


def valid_language(code):
    """Whether `code` can be written as a track's language: three lowercase letters, or empty for unknown."""
    return code == "" or (len(code) == 3 and code.isascii() and code.isalpha() and code.islower())


def plan_languages(tracks, choices):
    """For one file: ({stream index: new language code} for the tracks that change, why it is left alone). `choices`
    maps a track kind to its new language, "" for unknown. The reason is empty when the file changes."""
    changes = {track["index"]: choices[track_kind(track)] for track in tracks
               if track_kind(track) in choices and choices[track_kind(track)] != track["language"]}
    return changes, "" if changes else tr("Its audio tracks already have these languages.")


# What can be changed about a track in place, and whether an MP4 can hold it: MP4 tracks have a language and an
# enabled flag, which players read as the default, while forced, hearing impaired, and names need an MKV.
TRACK_FIELDS = {"language": True, "default": True, "forced": False, "hearing_impaired": False, "name": False}
MKV_FLAGS = {"default": "flag-default", "forced": "flag-forced", "hearing_impaired": "flag-hearing-impaired"}
SUBTITLE_HANDLERS = {b"sbtl", b"text", b"subt", b"clcp"}
SUBTITLE_CODECS = {"subrip": "SRT", "ass": "ASS", "ssa": "SSA", "hdmv_pgs_subtitle": "PGS", "dvd_subtitle": "VobSub", "mov_text": "Text",
                   "webvtt": "WebVTT", "dvb_subtitle": "DVB", "eia_608": "CEA-608"}


def stream_kind(stream):
    """"audio" or "subtitle" for a probed stream whose details can be edited, or None."""
    kind = stream.get("codec_type") if isinstance(stream, dict) else None
    return kind if kind in ("audio", "subtitle") else None


def track_state(data):
    """{stream index: {kind, language, name, default, forced, hearing_impaired}} for each audio and subtitle track,
    with the language "" when it is unknown."""
    state = {}
    for stream in data.get("streams", []):
        kind = stream_kind(stream)
        if kind is None:
            continue
        tags, disposition = stream.get("tags") or {}, stream.get("disposition") or {}
        language = str(tags.get("language") or "").lower()
        state[stream.get("index")] = {"kind": kind, "language": "" if language == "und" else language,
                                      "name": str(tags.get("title") or ""), "default": bool(disposition.get("default")),
                                      "forced": bool(disposition.get("forced")), "hearing_impaired": bool(disposition.get("hearing_impaired"))}
    return state


def subtitle_tracks(data):
    """The subtitle tracks embedded in probe data, in order: stream index, codec text, language, title, and flags."""
    tracks = []
    for stream in data.get("streams", []):
        if stream_kind(stream) != "subtitle":
            continue
        codec = stream.get("codec_name") or ""
        track = track_state({"streams": [stream]})[stream.get("index")]
        tracks.append({"index": stream.get("index"), "codec": codec, "codec_text": SUBTITLE_CODECS.get(codec, codec.upper() or "?"),
                       "language": track["language"], "title": track["name"], "default": track["default"],
                       "forced": track["forced"], "hearing_impaired": track["hearing_impaired"]})
    return tracks


def mp4_track_fields(moov):
    """{track ID: (kind, offset of the mdhd language field, [offsets of elng box types], offset of the tkhd flags
    byte holding "enabled")} for each sound and subtitle track in a moov box, counting from the start of the box, in
    the order the tracks are stored."""
    from .inplace import boxes

    found = {}
    for name, offset, header, size in boxes(moov, 0, len(moov)):
        if name != b"moov":
            continue
        for trak, trak_offset, trak_header, trak_size in boxes(moov, offset + header, offset + size):
            if trak != b"trak":
                continue
            track_id, field, handler, elng, flags = None, None, None, [], None
            for child, child_offset, child_header, child_size in boxes(moov, trak_offset + trak_header, trak_offset + trak_size):
                body = child_offset + child_header
                if child == b"tkhd":
                    track_id = int.from_bytes(moov[body + (20 if moov[body] == 1 else 12):][:4], "big")
                    flags = body + 3
                elif child == b"mdia":
                    for box, box_offset, box_header, _ in boxes(moov, body, child_offset + child_size):
                        inner = box_offset + box_header
                        if box == b"mdhd":
                            field = inner + (32 if moov[inner] == 1 else 20)
                        elif box == b"hdlr":
                            handler = moov[inner + 8:inner + 12]
                        elif box == b"elng":
                            elng.append(box_offset + 4)
            kind = "audio" if handler == b"soun" else "subtitle" if handler in SUBTITLE_HANDLERS else None
            if kind and track_id is not None and field is not None and flags is not None:
                found[track_id] = (kind, field, elng, flags)
    return found


def packed_language(code):
    """An ISO 639-2 code packed as an MP4 mdhd stores it: three letters of five bits each."""
    code = code or "und"
    return ((ord(code[0]) - 0x60) << 10 | (ord(code[1]) - 0x60) << 5 | (ord(code[2]) - 0x60)).to_bytes(2, "big")


def mp4_patches(path, data, edits):
    """[(file offset, new bytes, old bytes)] that make the MP4 track changes in `edits` ({stream index: {field:
    value}}, with only language and default). Only the bytes holding each language or enabled flag change, and an
    extended language box (elng), which would contradict a new language, becomes free space."""
    try:
        atoms = [atom for atom in top_level_atoms(path) if atom[0] == b"moov"]
    except (OSError, ValueError):
        atoms = []
    if len(atoms) != 1:
        raise RuntimeError(tr("The MP4 structure of {v0} could not be read.").format(v0=Path(path).name))
    _, start, size = atoms[0]
    with open(path, "rb") as source:
        source.seek(start)
        moov = source.read(size)
    try:
        fields = mp4_track_fields(moov)
    except ValueError as error:
        raise RuntimeError(tr("The MP4 structure of {v0} could not be read.").format(v0=Path(path).name)) from error
    patches = []
    for kind in ("audio", "subtitle"):
        streams = [stream for stream in data.get("streams", []) if stream_kind(stream) == kind]
        by_order = [located for located in fields.values() if located[0] == kind]
        for position, stream in enumerate(streams):
            edit = edits.get(stream.get("index"))
            if not edit:
                continue
            try:
                located = fields.get(int(str(stream.get("id")), 16))
            except (TypeError, ValueError):
                located = None
            if located is None and len(by_order) == len(streams):
                located = by_order[position]
            if located is None or located[0] != kind:
                raise RuntimeError(tr("The track {v0} could not be found in the file.").format(v0=stream.get("index")))
            _, field, elng, flags = located
            if "language" in edit:
                patches.append((start + field, packed_language(edit["language"]), moov[field:field + 2]))
                patches += [(start + offset, b"free", moov[offset:offset + 4]) for offset in elng]
            if "default" in edit:
                old = moov[flags]
                patches.append((start + flags, bytes([old | 1 if edit["default"] else old & ~1]), bytes([old])))
    return patches


def write_patches(path, patches, restore=False):
    with open(path, "r+b") as target:
        for offset, new, old in (reversed(patches) if restore else patches):
            target.seek(offset)
            target.write(old if restore else new)
        target.flush()
        os.fsync(target.fileno())


def mkvpropedit_command(executable, path, data, edits):
    """The mkvpropedit command that makes the track changes in `edits` ({stream index: {field: value}}), counting
    audio and subtitle tracks as FFprobe lists them. Setting a language also sets its IETF form."""
    command = [executable, str(path)]
    for kind, letter in (("audio", "a"), ("subtitle", "s")):
        streams = [stream for stream in data.get("streams", []) if stream_kind(stream) == kind]
        for number, stream in enumerate(streams, 1):
            edit = edits.get(stream.get("index")) or {}
            if not edit:
                continue
            command += ["--edit", f"track:{letter}{number}"]
            if "language" in edit:
                command += ["--set", f"language={edit['language'] or 'und'}"]
            if "name" in edit:
                command += ["--set", f"name={edit['name']}"] if edit["name"] else ["--delete", "name"]
            for field, flag in MKV_FLAGS.items():
                if field in edit:
                    command += ["--set", f"{flag}={int(bool(edit[field]))}"]
    return command


def edit_tracks(path, edits, kinds=("audio", "subtitle")):
    """Change the language, default, forced, and hearing impaired flags, and names of audio and subtitle tracks in
    place, without re-encoding or copying anything. `edits` maps stream indices to {field: new value}. An MP4 has only
    the bytes holding each language or enabled flag rewritten, and an MKV has its track headers edited by
    mkvpropedit. The result is checked; an MP4 that does not read back as expected is put back as it was.

    Returns {stream index: {field: earlier value}}, which given back to edit_tracks undoes the change. Raises
    RuntimeError."""
    path = Path(path)
    edits = {index: dict(edit) for index, edit in edits.items() if edit}
    if not edits:
        raise RuntimeError(tr("Nothing to change."))
    for edit in edits.values():
        if not set(edit) <= set(TRACK_FIELDS) or not valid_language(edit.get("language", "")):
            raise RuntimeError(tr("Choose a language for each track: a three-letter code such as eng."))
    mkv = path.suffix.lower() in MKV_SUFFIXES
    if not mkv and any(not TRACK_FIELDS[field] for edit in edits.values() for field in edit):
        raise RuntimeError(tr("An MP4 keeps only each track's language and default in a form that can be changed in place. "
                              "Forced, hearing impaired, and track names can be changed in MKV files."))
    data = probe_media(path)
    before = track_state(data)
    if any(index not in before or before[index]["kind"] not in kinds for index in edits):
        raise RuntimeError(tr("The file's tracks changed since they were read. Try again."))
    if mkv:
        executable = mkv_tool("mkvpropedit")
        if not executable:
            raise RuntimeError(tr("mkvpropedit from MKVToolNix is needed to change MKV files. Install MKVToolNix, then reopen MediaFlo."))
        from .mkv import run as run_mkv
        run_mkv(mkvpropedit_command(executable, path, data, edits))
        patches = None
    else:
        patches = mp4_patches(path, data, edits)
        write_patches(path, patches)
    try:
        after = track_state(probe_media(path))
    except RuntimeError:
        after = {}
    if any(after.get(index, {}).get(field) != value for index, edit in edits.items() for field, value in edit.items()):
        if patches is not None:
            write_patches(path, patches, restore=True)
            raise RuntimeError(tr("The changes did not read back as expected, so the file was put back as it was."))
        raise RuntimeError(tr("The changes did not read back as expected. Open Media properties to check the file."))
    return {index: {field: before[index][field] for field in edit} for index, edit in edits.items()}


def set_audio_languages(path, changes):
    """Give audio tracks new languages in place: `changes` maps stream indices to ISO 639-2 codes, "" for unknown.
    Returns what edit_tracks returns. Raises RuntimeError."""
    if not changes or not all(valid_language(code) for code in changes.values()):
        raise RuntimeError(tr("Choose a language for each track: a three-letter code such as eng."))
    return edit_tracks(path, {index: {"language": code} for index, code in changes.items()}, kinds=("audio",))

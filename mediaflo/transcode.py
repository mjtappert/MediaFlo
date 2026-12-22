"""Local media capabilities exposed to API v1 transcoder plugins."""

import os
import re
import stat
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field, replace
from fractions import Fraction
from functools import lru_cache
from math import isfinite
from pathlib import Path

from PySide6.QtCore import Property, QProcess, QSettings, QUrl, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtQml import qmlRegisterType
from PySide6.QtWidgets import QMessageBox

from . import automation, pickers
from .audio_tracks import valid_language
from .core import SUPPORTED, collect, guess, known_year, safe_component, save_location_problem
from .dialogs import language_label, language_options, natural_filename_key
from .frames import ffmpeg_executable, grab_frame
from .health import bibliographic
from .i18n import tr
from .properties import language_code, probe_media
from .quick import QML_DIR, QuickDialog
from .tools import find_installed
from .workers import Worker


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


def scan_inputs(paths, control):
    rows, failures = [], []
    for path in sorted(collect(paths), key=lambda path: natural_filename_key(str(path))):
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
            for track in audio_tracks:
                track["languageLabel"] = language_label(language_code(track).lower())
            best = best_audio(audio_tracks)
            summary = (f'{stream.get("width", "?")} × {stream.get("height", "?")} · '
                       f'{stream.get("codec_name", "?")} · {duration:.0f} s')
            if best is not None:
                audio_name = best.get("profile") or best.get("codec_long_name") or best.get("codec_name")
                if audio_name:
                    summary += f" · {audio_name}"
            rows.append(dict(path=str(path.absolute()), name=path.name, video=stream, audio=audio_tracks,
                             duration=duration, summary=summary, chapters=chapters))
        except (RuntimeError, ValueError, KeyError) as error:
            failures.append(f"{path.name}: {error}")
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
        data, _ = grab_frame(row["path"], seconds, video, preview_width=240)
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
            and len(parts[0]) == 6 and parts[0].startswith("V") and parts[1] != "="}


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
VIDEO_FIELDS = frozenset(("container", "codec", "quality", "max_height", "subtitles", "backend",
                          "fast_start", "align", "frame_rate", "preset", "bit_depth", "tune", "level"))


def output_stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(tr("The output path is not a regular file: {v0}").format(v0=path))
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def select_encoder(codec, backend, preset="medium", depth=8, tune="none", level="auto"):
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
    for executable in dict.fromkeys((ffmpeg_executable(), find_installed("ffmpeg"))):
        if executable:
            encoders = available_encoders(executable)
            for name in names:
                if name in encoders:
                    formats = pixel_formats(executable, name)
                    for pixel in PIXEL_FORMATS.get(depth, ()):
                        if pixel in formats:
                            return executable, name, pixel
    if level != "auto":
        raise ValueError(tr("No FFmpeg encoder supports the selected level {v0} at {v1}-bit. Expected: {v2}.").format(
            v0=level, v1=depth, v2=" / ".join(names)))
    if tune != "none":
        raise ValueError(tr("The selected tune requires FFmpeg with {v0} supporting {v1}-bit output.").format(
            v0=names[0], v1=depth))
    raise ValueError(tr("No FFmpeg encoder is available for {v0} ({v1}, {v2}-bit, {v3}). Expected: {v4}.").format(
        v0=codec, v1=backend, v2=depth, v3=preset, v4=" / ".join(names)))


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

    def __post_init__(self):
        if (self.container not in ("mp4", "mkv") or self.codec not in SOFTWARE or not 0 <= self.quality <= 51
                or self.max_height not in (0, 480, 720, 1080, 2160) or self.audio not in ("aac", "copy", "copy-best")
                or (self.subtitles and self.container != "mkv") or self.backend not in ("software", "intel", "nvidia")
                or self.frame_rate not in ("vfr", "cfr", *FIXED_FRAME_RATES) or self.preset not in ENCODING_PRESETS
                or self.bit_depth not in (0, 8, 10, 12) or self.tune not in ("none", "animation", "grain")):
            raise ValueError(tr("Invalid encoding options."))
        if self.level != "auto" and self.level not in VIDEO_LEVELS[self.codec]:
            raise ValueError(tr("The selected video level is not valid for this codec."))
        if not isinstance(self.audio_languages, list) or not all(
                isinstance(code, str) and code and valid_language(code) for code in self.audio_languages):
            raise ValueError(tr("Choose valid audio languages."))


def video_level_id(codec, level):
    major, minor = map(int, level.split("."))
    if codec == "av1":
        return (major - 2) * 4 + minor
    return (major * 10 + minor) * (3 if codec == "hevc" else 1)


def hd_audio(track):
    profile = (track.get("profile") or "").upper()
    return track.get("codec_name") == "truehd" or (
        track.get("codec_name") == "dts" and profile.startswith("DTS-HD"))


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


def encode_args(row, target, encoding, encoder, pixel):
    container, quality, backend, preset = encoding.container, encoding.quality, encoding.backend, encoding.preset
    level = encoding.level
    video = row["video"]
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
    default_audio_encoder = "aac" if encoding.audio == "aac" else "copy"
    audio_encoders = [default_audio_encoder] * len(audio)
    if selected is not None:
        for index, track in enumerate(audio):
            codec = selected[str(track["index"])]["codec"]
            if codec != "default":
                audio_encoders[index] = codec
    if container == "mp4" and any(codec == "copy" and hd_audio(track) for track, codec in zip(audio, audio_encoders)):
        raise ValueError(tr("Use MKV to pass through DTS-HD or TrueHD without stripping the lossless audio."))
    height = f"min(ih\\,{encoding.max_height})" if encoding.max_height else "ih"
    args = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats",
            "-protocol_whitelist", "file"]
    if encoding.align:
        args += ["-copyts", "-start_at_zero"]
    args += ["-i", row["path"]]
    chapter_input = "0" if encoding.keep_chapters else "-1"
    if encoding.keep_chapters and row.get("chaptersEdited"):
        chapter_input = "1" if row["chapters"] else "-1"
        if chapter_input == "1":
            args += ["-protocol_whitelist", "pipe", "-f", "ffmetadata", "-i", "pipe:0"]
    args += ["-map", f'0:{video["index"]}', "-vf", f"scale=-2:trunc({height}/2)*2",
             "-c:v", encoder, "-pix_fmt", pixel]
    for track in audio:
        args += ["-map", f'0:{track["index"]}']
    if selected is not None:
        for index, track in enumerate(audio):
            args += [f"-c:a:{index}", audio_encoders[index]]
            language = selected[str(track["index"])]["language"]
            if language:
                args += [f"-metadata:s:a:{index}", f"language={language}"]
            title = selected[str(track["index"])].get("title", "")
            if title:
                key = "handler_name" if container == "mp4" else "title"
                args += [f"-metadata:s:a:{index}", f"{key}={title}"]
    else:
        args += ["-c:a", default_audio_encoder]
    args += ["-map_chapters", chapter_input]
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
    if backend == "software":
        if encoder == "libopenh264":
            args += ["-rc_mode", "quality", "-qmin", str(quality), "-qmax", str(quality)]
        elif encoder == "libkvazaar":
            options = f"preset={preset},qp={quality}"
            if level != "auto":
                options += f",level={level}"
            args += ["-kvazaar-params", options]
        elif encoder == "libaom-av1":
            speed = {"veryfast": "8", "fast": "7", "medium": "6", "slow": "4", "veryslow": "2"}[preset]
            args += ["-cpu-used", speed, "-crf", str(quality), "-b:v", "0"]
        else:
            speed = ({"veryfast": "12", "fast": "10", "medium": "8", "slow": "5", "veryslow": "2"}[preset]
                     if encoder == "libsvtav1" else preset)
            args += ["-preset", speed, "-crf", str(quality)]
    elif backend == "intel":
        args += ["-preset", preset, "-global_quality", str(max(1, quality))]
    else:
        speed = {"veryfast": "p1", "fast": "p3", "medium": "p4", "slow": "p6", "veryslow": "p7"}[preset]
        args += ["-preset", speed, "-rc", "vbr",
                 "-cq", str(max(1, quality)), "-b:v", "0"]
    if encoding.tune != "none":
        args += ["-tune", encoding.tune]
    if level != "auto":
        if encoder == "libx265":
            args += ["-x265-params", f"level-idc={level}"]
        elif encoder == "libsvtav1":
            args += ["-svtav1-params", f"level={level.replace('.', '')}"]
        elif backend == "intel":
            args += ["-level:v", level.replace(".", "")]
        elif backend == "nvidia" or encoder == "libx264":
            args += ["-level:v", level]
        elif encoder != "libkvazaar":
            raise ValueError(tr("The selected encoder does not support a manual video level."))
    if encoding.subtitles:
        args += ["-map", "0:s?", "-c:s", "copy"]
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


@lru_cache(maxsize=1)
def register_plugin_controls():
    for name in ("FastWheel", "MediaScrollBar", "MediaProgressBar"):
        qmlRegisterType(QUrl.fromLocalFile(str(QML_DIR / f"{name}.qml")), "MediaFlo.PluginControls", 1, 0, name)


class TranscoderDialog(QuickDialog):
    previewsChanged = Signal()

    def __init__(self, plugin, settings, parent=None):
        super().__init__(plugin.name, parent, size=(988, 700))
        self.settings = settings
        self.defaults_key = f"plugins/{plugin.identifier}/transcode_defaults"
        self.scan = None
        self.verify = None
        self.preview_worker = None
        self.preview_path = ""
        self._previews = []
        self.process = QProcess(self)
        self.chapter_input = b""
        self.process.started.connect(self._write_chapters)
        self.process.started.connect(self._encoder_started)
        self.process.readyReadStandardOutput.connect(self._progress)
        self.process.readyReadStandardError.connect(self._errors)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.pending = []
        self.partial = None
        self.cancelled = False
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
        output = saved.get("output", "")
        if not isinstance(output, str) or (output and not self._watched(Path(output))):
            output = ""
            notice = tr("The saved output folder is no longer available to Automation.")
        if not output:
            output = next((folder for folder in automation.options(settings).folders if self._watched(Path(folder))), "")
        languages = [{**option, "code": option["code"] or "und"} for option in language_options()]
        self.set_state(inputs=[], output=output, busy=False, encoding=False, canPause=False, paused=False, stopping=False,
                       status="", progress=-1, defaults=defaults,
                       languages=languages, videoLevels={codec: list(levels) for codec, levels in VIDEO_LEVELS.items()},
                       defaultsNotice=notice, previewStatus="", pluginVersion=plugin.version)
        register_plugin_controls()
        self.show_qml(plugin.entry, transcoder=self)

    @Slot("QVariantMap")
    def saveDefaults(self, options):
        if self.state["busy"]:
            return
        try:
            encoding = Encoding(**options)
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

    def _watched(self, path):
        return watched_output(path, automation.options(self.settings),
                              self.settings.value("output/directory", "", type=str).strip())

    @Slot()
    def pickFiles(self):
        filters = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED))
        self._scan(pickers.files(tr("Add videos"), filters=f"{tr('Videos')} ({filters})"))

    @Slot()
    def pickFolder(self):
        folder = pickers.folder(tr("Scan a folder for videos"))
        if folder:
            self._scan([folder])

    @Slot()
    def chooseOutput(self):
        if self.state["busy"]:
            return
        folder = pickers.folder(tr("Choose an Automation watched folder"), self.state["output"])
        if folder:
            self.set_state(output=folder, status="")

    def _scan(self, paths):
        if not paths or self.state["busy"]:
            return
        self.set_state(busy=True, status=tr("Scanning videos…"), progress=-1)
        self.scan = Worker(lambda control: scan_inputs(paths, control), reports_progress=True)
        self.scan.signals.finished.connect(self._scanned)
        self.scan.signals.failed.connect(self._stop)
        self.scan.start()

    @Slot(object)
    def _scanned(self, result):
        rows, failures = result
        seen = {os.path.normcase(row["path"]) for row in self.state["inputs"]}
        added = []
        for row in rows:
            key = os.path.normcase(row["path"])
            if key not in seen:
                added.append(row)
                seen.add(key)
        status = tr("Videos are ready to encode.") if added else tr("No new videos were found.")
        if self.scan.control.cancelled:
            status = tr("Scan cancelled.")
        if failures:
            status += "\n" + "\n".join(failures)
        self.set_state(inputs=self.state["inputs"] + added)
        self._stop(status)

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
        self._set_previews([])
        self.set_state(previewStatus=tr("Loading preview frames…") if path else "")
        if self.preview_worker is not None:
            self.preview_worker.cancel()
        elif path:
            self._start_preview()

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
        if cancelled and self.preview_path:
            self._start_preview()
        return not cancelled

    @Slot(object)
    def _previews_loaded(self, frames):
        if not self._current_preview():
            return
        previews = []
        for index, (time, data) in enumerate(frames):
            image = QImage.fromData(data)
            if image.isNull():
                self.set_state(previewStatus=tr("A preview frame could not be decoded."))
                return
            previews.append({"time": time, "source": self.view.images.put(f"preview-{index}", image)})
        self._set_previews(previews)
        self.set_state(previewStatus="")

    @Slot(str)
    def _preview_failed(self, error):
        if self._current_preview():
            self.set_state(previewStatus=error)

    @Slot(int)
    def remove(self, index):
        rows = self.state["inputs"]
        if not self.state["busy"] and 0 <= index < len(rows):
            self.set_state(inputs=rows[:index] + rows[index + 1:])

    @Slot(result=bool)
    def clearQueue(self):
        if self.state["busy"] or not self.state["inputs"]:
            return False
        if QMessageBox.question(
            self, tr("Clear encode queue"),
            tr("Remove all videos from the encode queue and discard their per-file edits? No files will be deleted."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return False
        self.previewFile("")
        self.set_state(inputs=[], status=tr("Encode queue cleared."))
        return True

    def _set_input_tracks(self, index, selected):
        rows = self.state["inputs"]
        row = dict(rows[index])
        if selected is None:
            row.pop("selectedAudio", None)
        else:
            row["selectedAudio"] = selected
        self.set_state(inputs=rows[:index] + [row] + rows[index + 1:])

    @Slot(int, bool, str)
    @Slot(int, bool, str, "QVariantList")
    def chooseAudioTracks(self, index, manual, mode, languages=None):
        rows = self.state["inputs"]
        if self.state["busy"] or not 0 <= index < len(rows):
            return
        tracks = matching_audio(rows[index]["audio"], mode, languages)
        best = best_audio(tracks) if mode == "copy-best" else None
        selected = {str(track["index"]): {"language": "", "codec": "default", "title": ""} for track in tracks
                    if mode != "copy-best" or track is best}
        self._set_input_tracks(index, selected if manual else None)

    @Slot(int, int, bool, str, str)
    @Slot(int, int, bool, str, str, str)
    def setAudioTrack(self, index, stream, include, language, codec, title=""):
        rows = self.state["inputs"]
        if self.state["busy"] or not 0 <= index < len(rows):
            return
        row = rows[index]
        if (not valid_language(language) or codec not in ("default", "copy", "aac") or "\0" in title
                or not any(track["index"] == stream for track in row["audio"])):
            self.set_state(status=tr("Choose a valid audio track, language, and codec."))
            return
        if "selectedAudio" not in row:
            return
        selected = dict(row["selectedAudio"])
        if include:
            selected[str(stream)] = {"language": language, "codec": codec, "title": title.strip()}
        else:
            selected.pop(str(stream), None)
        self._set_input_tracks(index, selected)

    def _set_chapters(self, index, chapters):
        rows = self.state["inputs"]
        self.set_state(inputs=rows[:index] + [{**rows[index], "chapters": chapters, "chaptersEdited": True}]
                       + rows[index + 1:])

    @Slot(int, result=str)
    def importChapters(self, index):
        rows = self.state["inputs"]
        if self.state["busy"] or not 0 <= index < len(rows):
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
        if self.state["busy"] or not 0 <= index < len(rows) or rows[index] != row:
            return tr("This file changed while the chapter picker was open.")
        self._set_chapters(index, chapters)
        self.set_state(status=tr("Imported chapters for {v0}.").format(v0=row["name"]))
        return ""

    @Slot(int, str, str, result=str)
    def addChapter(self, index, timestamp, title):
        rows = self.state["inputs"]
        if self.state["busy"] or not 0 <= index < len(rows):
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
        self._set_chapters(index, chapters)
        return ""

    @Slot(int, int, str)
    def nameChapter(self, index, chapter, title):
        rows = self.state["inputs"]
        if self.state["busy"] or not 0 <= index < len(rows):
            return
        chapters = list(rows[index]["chapters"])
        if 0 <= chapter < len(chapters) and title.strip() != chapters[chapter]["title"]:
            chapters[chapter] = {**chapters[chapter], "title": title.strip()}
            self._set_chapters(index, chapters)

    @Slot(int, int)
    def removeChapter(self, index, chapter):
        rows = self.state["inputs"]
        if self.state["busy"] or not 0 <= index < len(rows):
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
        stem = row.get("outputStem")
        if stem and guess(Path(stem + source.suffix)).kind == "movie":
            year = re.search(r" \(((?:19|20)[0-9]{2})\)$", stem)
            return {"title": stem[:year.start()] if year else stem, "year": year[1] if year else ""}
        item = guess(source)
        return {"title": (item.query or source.stem) if item.kind == "movie" else "",
                "year": known_year(item) if item.kind == "movie" else ""}

    @Slot(int, str, str, result=str)
    def nameMovie(self, index, title, year):
        rows = self.state["inputs"]
        if self.state["busy"] or not 0 <= index < len(rows):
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
        self.set_state(inputs=rows[:index] + [{**rows[index], "outputStem": stem}] + rows[index + 1:])
        return ""

    @Slot(int)
    def resetName(self, index):
        rows = self.state["inputs"]
        if not self.state["busy"] and 0 <= index < len(rows):
            row = dict(rows[index])
            row.pop("outputStem", None)
            self.set_state(inputs=rows[:index] + [row] + rows[index + 1:])

    @Slot(str, int, int)
    def nameEpisodes(self, show_title, season, first_episode):
        if self.state["busy"]:
            return
        try:
            title = safe_component(show_title)
            if season < 0 or first_episode < 1:
                raise ValueError(tr("Enter a season of zero or more and a starting episode of at least one."))
        except ValueError as error:
            self.set_state(status=str(error))
            return
        self.set_state(inputs=[
            {**row, "outputStem": f"{title} - S{season:02d}E{episode:02d}"}
            for episode, row in enumerate(self.state["inputs"], first_episode)
        ], status=tr("Episode names assigned to outputs only. The source files will not be renamed."))

    @Slot()
    def resetNames(self):
        if not self.state["busy"]:
            self.set_state(inputs=[{key: value for key, value in row.items() if key != "outputStem"}
                                   for row in self.state["inputs"]], status=tr("Outputs will use the source names."))

    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool)
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList")
    @Slot(str, str, int, int, str, bool, str, bool, bool, str, str, int, str, str, bool, "QVariantList", "QVariantMap")
    def start(self, container, codec, quality, max_height, audio, subtitles, backend, fast_start, align, frame_rate,
              preset, bit_depth, tune="none", level="auto", keep_chapters=True, audio_languages=None, video_overrides=None):
        if self.state["busy"] or not self.state["inputs"]:
            return
        try:
            output = self.state["output"]
            if not output or not self._watched(Path(output)):
                raise ValueError(tr("Enable Automation, set a save location, and choose a watched folder for output."))
            encoding = Encoding(container, codec, quality, max_height, audio, subtitles, backend, fast_start, align,
                                frame_rate, preset, bit_depth, tune, level, keep_chapters,
                                audio_languages=[] if audio_languages is None else audio_languages)
            pending = []
            seen = set()
            sources = {Path(row["path"]).resolve() for row in self.state["inputs"]}
            replacements = []
            for row in self.state["inputs"]:
                override = (video_overrides or {}).get(row["path"], {})
                if not isinstance(override, dict) or not VIDEO_FIELDS.issuperset(override):
                    raise ValueError(tr("Invalid video settings for {v0}.").format(v0=row["name"]))
                video_options = encoding
                if override:
                    fields = dict(override)
                    if fields.get("container", encoding.container) != "mkv":
                        fields["subtitles"] = False
                    video_options = replace(encoding, **fields)
                stem = row.get("outputStem") or Path(row["name"]).stem
                target = Path(output).resolve() / f"{stem}.{video_options.container}"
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
                depth = video_options.bit_depth or video_depth(row["video"])
                executable, encoder, pixel = select_encoder(video_options.codec, video_options.backend,
                                                          video_options.preset, depth, video_options.tune, video_options.level)
                encode_args(row, target, video_options, encoder, pixel)
                pending.append((row, target, executable, encoder, pixel, depth, stamp, video_options))
        except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
            self._stop(str(error))
            return
        if replacements:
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
            if answer != QMessageBox.StandardButton.Yes:
                self.set_state(status=tr("Encoding not started. Existing files were kept."))
                return
        self.pending = pending
        self.batch_total = len(pending)
        self.cancelled = False
        self._next()

    def _next(self):
        if not self.pending:
            self._stop(tr("Encoding complete. MediaFlo Automation will pick up the outputs on its next eligible pass."))
            return
        if self.state["paused"]:
            return
        self.row, self.target, executable, encoder, pixel, self.depth, self.replacement, self.encoding = self.pending.pop(0)
        try:
            with tempfile.NamedTemporaryFile(dir=self.target.parent, prefix=".mediaflo-encode-", suffix=".part",
                                             delete=False) as file:
                self.partial = Path(file.name)
            arguments = encode_args(self.row, self.partial, self.encoding, encoder, pixel)
        except (OSError, ValueError) as error:
            self._stop(str(error))
            return
        self.stdout = b""
        self.stderr = b""
        self.chapter_input = b""
        if self.encoding.keep_chapters and self.row.get("chaptersEdited") and self.row["chapters"]:
            self.chapter_input = chapter_metadata(self.row["chapters"])
        self.set_state(busy=True, encoding=True, progress=0 if self.row["duration"] > 0 else -1, batchTotal=self.batch_total,
                       batchIndex=self.batch_total - len(self.pending), status=self._encoding_status())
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
            self.set_state(status=tr("Pause requires psutil. Install the packages in requirements.txt and try again."))
            return
        try:
            psutil.Process(pid).suspend()
        except psutil.Error as error:
            self.set_state(status=tr("Could not pause encoding: {v0}").format(v0=error))
            return
        self.set_state(paused=True, status=tr("Paused: {v0}").format(v0=self.row["name"]))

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
                self.set_state(status=tr("Could not resume encoding: {v0}").format(v0=error))
                return
        self.set_state(paused=False, status=self._encoding_status() if pid else tr("Verifying encoded video…"))
        if not pid and self.verify is None:
            self._next()

    @Slot()
    def stopEncoding(self):
        if not self.state["encoding"] or self.state["stopping"]:
            return
        self.cancelled = True
        self.set_state(stopping=True, canPause=False, paused=False, status=tr("Stopping encoding…"))
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
        elif self.verify is None:
            self._stop(self._stopped_status())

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
            if not self.state["paused"] and key == b"out_time_us" and value.isdigit() and self.row["duration"] > 0:
                self.set_state(progress=min(99, int(int(value) / 10_000 / self.row["duration"])))

    def _errors(self):
        self.stderr = (self.stderr + bytes(self.process.readAllStandardError()))[-4096:]

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._stop(self._stopped_status() if self.cancelled else self.process.errorString())

    def _finished(self, code, status):
        self._errors()
        if self.cancelled:
            self._stop(self._stopped_status())
        elif code or status != QProcess.ExitStatus.NormalExit:
            self._stop(tr("Encoding failed: {v0}").format(
                v0=self.stderr.decode(errors="replace").strip() or self.process.errorString()))
        else:
            partial = self.partial
            self.verify = Worker(lambda: probe_media(partial)["streams"][0])
            self.verify.signals.finished.connect(self._publish)
            self.verify.signals.failed.connect(self._verification_failed)
            self.set_state(canPause=False)
            self.verify.start()

    @Slot(str)
    def _verification_failed(self, error):
        self._stop(self._stopped_status() if self.cancelled else error)

    @Slot(object)
    def _publish(self, video):
        self.verify = None
        if self.cancelled:
            self._stop(self._stopped_status())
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
        self.set_state(inputs=[row for row in self.state["inputs"] if row["path"] != self.row["path"]])
        self._next()

    @Slot(str)
    def _stop(self, status):
        if self.partial is not None:
            try:
                self.partial.unlink(missing_ok=True)
            except OSError as error:
                status += "\n" + tr("Could not remove the partial output: {v0}").format(v0=error)
            self.partial = None
        self.scan = None
        self.verify = None
        self.pending.clear()
        self.set_state(busy=False, encoding=False, canPause=False, paused=False, stopping=False,
                       progress=-1, batchTotal=0, batchIndex=0, status=status)

    @Slot()
    def cancel(self):
        if self.scan is not None:
            self.scan.cancel()
        elif self.state["encoding"]:
            self.stopEncoding()

    def reject(self):
        if self.owner is not None and (self.state["busy"] or self.state["inputs"]):
            self.hide()
            return
        if not self.state["busy"]:
            self.close_for_shutdown()

    def close_for_shutdown(self):
        self.previewFile("")
        super().reject()

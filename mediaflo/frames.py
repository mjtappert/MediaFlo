"""Grabs a frame from a video at full quality, to use as artwork.

Uses the FFmpeg bundled beside FFprobe, or FFmpeg from the system path. Frames are taken at the video's own resolution,
with non-square pixels corrected to the shape the video is shown at, and HDR video tone-mapped so the frame is not
washed out. They are saved as lossless PNG, or as high-quality JPEG when the PNG would be over the 20 MB artwork limit.
"""

import os
import platform
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from .i18n import tr
from .properties import probe_media

LIMIT = 20 * 1024 * 1024
HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
TONE_MAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def ffmpeg_executable():
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system in {"linux", "windows"} and machine in {"x86_64", "amd64"}:
        filename = "ffmpeg.exe" if system == "windows" else "ffmpeg"
        bundled = Path(__file__).parent / "vendor" / "ffprobe" / f"{system}-x86_64" / "bin" / filename
        if bundled.is_file():
            return str(bundled)
    return shutil.which("ffmpeg")


def video_info(path):
    """Duration in seconds and the main video stream's details, from FFprobe."""
    data = probe_media(path)
    streams = [stream for stream in data.get("streams", []) if isinstance(stream, dict) and stream.get("codec_type") == "video"
               and not (stream.get("disposition") or {}).get("attached_pic")]
    if not streams:
        raise RuntimeError(tr("This file has no video to take a frame from."))
    try:
        duration = float((data.get("format") or {}).get("duration") or streams[0].get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {"duration": max(duration, 0.0), "stream": streams[0]}


def frame_filter(stream, preview_width=None):
    """The filter chain for one frame: HDR tone mapping, square pixels, and an optional preview size."""
    filters = []
    if stream.get("color_transfer") in HDR_TRANSFERS:
        filters.append(TONE_MAP)
    try:
        aspect = Fraction((stream.get("sample_aspect_ratio") or "1:1").replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        aspect = Fraction(1)
    if aspect > 0 and aspect != 1:
        filters.append("scale=trunc(iw*sar/2)*2:ih,setsar=1")
    if preview_width:
        filters.append(f"scale={preview_width}:-2")
    return ",".join(filters) or "null"


def run_ffmpeg(arguments):
    executable = ffmpeg_executable()
    if not executable:
        raise RuntimeError(tr("FFmpeg is unavailable for this system. Install FFmpeg to grab frames from videos."))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        result = subprocess.run([executable, "-v", "error", "-nostdin", *arguments], capture_output=True, timeout=120, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(tr("FFmpeg could not take a frame: {v0}").format(v0=error)) from error
    if result.returncode or not result.stdout:
        message = result.stderr.decode("utf-8", errors="replace").strip()[-300:]
        raise RuntimeError(tr("FFmpeg could not take a frame: {v0}").format(v0=message or tr("no frame at that time")))
    return result.stdout


def grab_frame(path, seconds, stream, preview_width=None):
    """(image bytes, "png" or "jpeg") for the frame at `seconds`. Previews are small JPEGs; full frames are PNG when
    they fit the artwork limit and high-quality JPEG otherwise."""
    common = ["-ss", f"{max(seconds, 0):.3f}", "-i", str(path), "-map", "0:V:0", "-frames:v", "1", "-vf"]
    if preview_width:
        data = run_ffmpeg(common + [frame_filter(stream, preview_width), "-c:v", "mjpeg", "-q:v", "4", "-f", "image2pipe", "-"])
        return data, "jpeg"
    data = run_ffmpeg(common + [frame_filter(stream) + ",format=rgb24", "-c:v", "png", "-f", "image2pipe", "-"])
    if len(data) <= LIMIT:
        return data, "png"
    data = run_ffmpeg(common + [frame_filter(stream) + ",format=yuvj420p", "-c:v", "mjpeg", "-q:v", "1", "-f", "image2pipe", "-"])
    if len(data) > LIMIT:
        raise RuntimeError(tr("Artwork exceeds the 20 MB limit."))
    return data, "jpeg"


def timestamp(seconds):
    seconds = int(max(seconds, 0))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60:02d}:{rest % 60:02d}"

"""Converting ASS, SSA, and WebVTT subtitles to SRT, which MediaFlo links, renames, and cleans up.

Italics, bold, and underline are kept as SRT tags; other styling, positions, and effects are left out, as are comments
and WebVTT notes and styles. Line breaks are kept.
"""

import re

from .subtitle_check import decode
from .subtitle_cleanup import Cue, render, timestamp

CONVERTIBLE = (".ass", ".ssa", ".vtt")
VTT_TIME = re.compile(r"^\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})")


def vtt_milliseconds(time):
    """Milliseconds from a WebVTT time, which may leave out the hours: 01:02.500 or 1:01:02.500."""
    parts = time.replace(",", ".").split(":")
    seconds, fraction = parts[-1].split(".")
    hours = int(parts[0]) if len(parts) == 3 else 0
    return ((hours * 60 + int(parts[-2])) * 60 + int(seconds)) * 1000 + int(fraction.ljust(3, "0")[:3])


def ass_milliseconds(time):
    """Milliseconds from an ASS time, in hundredths of a second: 0:01:02.50."""
    hours, minutes, seconds = time.strip().split(":")
    whole, _, fraction = seconds.partition(".")
    return ((int(hours) * 60 + int(minutes)) * 60 + int(whole)) * 1000 + int(fraction.ljust(3, "0")[:3])


def from_vtt(text):
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip("\n").split("\n")
        index = next((position for position, line in enumerate(lines[:2]) if VTT_TIME.match(line)), None)
        if index is None:
            # The WEBVTT header, notes, styles, and regions have no time line.
            continue
        start, end = VTT_TIME.match(lines[index]).groups()
        body = []
        for line in lines[index + 1:]:
            line = re.sub(r"<\d+:\d{2}[:.\d]*>", "", line)
            line = re.sub(r"</?(?:c|v|lang|ruby|rt)(?:[.\s][^>]*)?>", "", line)
            body.append(line.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " "))
        cues.append(Cue(len(cues) + 1, timestamp(vtt_milliseconds(start)), timestamp(vtt_milliseconds(end)), body))
    return cues


def ass_text(text):
    """SRT text from an ASS Dialogue line's text: italics, bold, and underline as tags, other overrides left out."""
    def overrides(match):
        tags = []
        for code, on in re.findall(r"\\([ibu])(\d)", match.group(0)):
            tags.append(f"<{code}>" if on != "0" else f"</{code}>")
        return "".join(tags)
    text = re.sub(r"\{[^}]*\}", overrides, text)
    return text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").split("\n")


def from_ass(text):
    fields, cues = [], []
    section = ""
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped.lower()
            continue
        if section != "[events]":
            continue
        if stripped.lower().startswith("format:"):
            fields = [name.strip().lower() for name in stripped.split(":", 1)[1].split(",")]
        elif stripped.lower().startswith("dialogue:") and fields:
            # Text is the last field and may itself hold commas.
            values = stripped.split(":", 1)[1].split(",", len(fields) - 1)
            if len(values) < len(fields):
                continue
            row = dict(zip(fields, (value.strip() if name != "text" else value for name, value in zip(fields, values))))
            try:
                start, end = ass_milliseconds(row["start"]), ass_milliseconds(row["end"])
            except (KeyError, ValueError):
                continue
            lines = [line for line in ass_text(row.get("text", "")) if line.strip()]
            if lines:
                cues.append((start, end, lines))
    cues.sort(key=lambda cue: (cue[0], cue[1]))
    return [Cue(number, timestamp(start), timestamp(end), lines) for number, (start, end, lines) in enumerate(cues, 1)]


def convert_to_srt(data, suffix):
    """SRT text for the bytes of an .ass, .ssa, or .vtt file, and how many subtitles it has."""
    text, _ = decode(data)
    cues = from_vtt(text) if suffix.lower() == ".vtt" else from_ass(text)
    return render(cues), len(cues)

"""Rules in the file list's filter box, so Select all and batch changes reach just the files that fit them.

Plain words match a file's current or new name, as before. Besides those:

    /S0[12]E/        a regular expression on the current or new name
    codec:hevc       the video codec: h264, hevc (or h265), av1, vp9, …
    res:2160p        the resolution: 480p, 720p, 1080p, 2160p (or 4k)
    audio:dts        the main audio track's format: aac, ac3, eac3, dts, truehd, …
    hdr:dv           HDR: hdr10, hlg, dv; hdr:no for none
    lang:eng         a language among the audio tracks
    ext:mkv          the file's extension
    kind:tv          tv or movie, as matched or guessed
    season:2         the season
    score:<70        the match score; files not matched have none
    length:>90       the length in minutes: >90, <30, 40-60, or 45
    size:>4g         the size: k, m, or g (1024-based), > < or a range

Words and rules are combined: every one must fit. A rule MediaFlo doesn't know is read as words. The details a rule
needs, such as the codec, are read from the videos when first asked for.
"""

import re

from .i18n import tr

MEDIA_RULES = {"codec", "res", "audio", "hdr", "lang", "length"}
RULES = MEDIA_RULES | {"ext", "kind", "season", "score", "size"}
RANGE = re.compile(r"^(?:(<=|>=|<|>|=)?\s*(\d+(?:\.\d+)?)([kmg]?)|(\d+(?:\.\d+)?)([kmg]?)\s*-\s*(\d+(?:\.\d+)?)([kmg]?))$", re.I)
UNITS = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
ALIASES = {"h265": "hevc", "x265": "hevc", "x264": "h264", "avc": "h264", "4k": "2160p", "uhd": "2160p", "hd": "1080p", "dolbyvision": "dv",
           "dovi": "dv", "ddp": "eac3", "dd": "ac3"}


class Rules:
    def __init__(self, words=(), rules=(), pattern=None, error=""):
        self.words, self.rules, self.pattern, self.error = list(words), list(rules), pattern, error

    @property
    def needs_media(self):
        return any(name in MEDIA_RULES for name, _ in self.rules)

    def __bool__(self):
        return bool(self.words or self.rules or self.pattern)


def parse(text):
    """The words, rules, and regular expression in the filter box's `text`, and what's wrong with it, if anything."""
    words, rules, pattern, error = [], [], None, ""
    text = text.strip()
    found = re.search(r"(?:^|\s)/(.+?)/(?=\s|$)", text)
    if found:
        try:
            pattern = re.compile(found.group(1), re.IGNORECASE)
        except re.error as problem:
            error = tr("The pattern between slashes isn't valid: {v0}").format(v0=problem)
        text = (text[:found.start()] + " " + text[found.end():]).strip()
    for token in text.split():
        name, colon, value = token.partition(":")
        name = name.casefold()
        if colon and name in RULES and value:
            value = value.casefold()
            if name in ("length", "size", "score", "season") and not RANGE.match(value):
                error = error or tr("“{v0}” needs a number, such as {v1}:>90 or {v1}:40-60.").format(v0=token, v1=name)
                continue
            rules.append((name, ALIASES.get(value, value)))
        else:
            words.append(token.casefold())
    return Rules(words, rules, pattern, error)


def in_range(number, text, unit_default=1):
    """Whether `number` fits `text`: >90, <30, >=4g, 40-60, or 45 (within a half either way for minutes)."""
    found = RANGE.match(text)
    if not found or number is None:
        return False
    if found.group(4) is not None:
        low = float(found.group(4)) * (UNITS[found.group(5).lower()] if found.group(5) else unit_default)
        high = float(found.group(6)) * (UNITS[found.group(7).lower()] if found.group(7) else unit_default)
        return low <= number <= high
    sign, value = found.group(1) or "=", float(found.group(2)) * (UNITS[found.group(3).lower()] if found.group(3) else unit_default)
    return {"<": number < value, ">": number > value, "<=": number <= value, ">=": number >= value,
            "=": abs(number - value) <= 0.5 * unit_default}[sign]


def fits(item, rules, size=None):
    """Whether `item` fits every word, rule, and the pattern. `size` is the file's size in bytes, if known."""
    names = (item.path.name.casefold(), (item.filename or "").casefold())
    if any(not any(word in name for name in names) for word in rules.words):
        return False
    if rules.pattern is not None and not any(rules.pattern.search(name) for name in (item.path.name, item.filename or "")):
        return False
    media = item.media or {}
    for name, value in rules.rules:
        if name == "codec":
            have = ALIASES.get(str(media.get("codec", "")).casefold(), str(media.get("codec", "")).casefold())
            if have != value:
                return False
        elif name == "res":
            if value not in (str(media.get("resolution", "")).casefold(), str(media.get("quality", "")).casefold()):
                return False
        elif name == "audio":
            if not str(media.get("audio", "")).casefold().replace("-", "").startswith(value.replace("-", "")):
                return False
        elif name == "hdr":
            have = str(media.get("hdr", "")).casefold()
            if (value in ("no", "none", "sdr") and have) or (value not in ("no", "none", "sdr") and have != value):
                return False
        elif name == "lang":
            if value not in str(media.get("languages", "")).casefold().split("+"):
                return False
        elif name == "length":
            if not in_range(media.get("minutes"), value):
                return False
        elif name == "ext":
            if item.path.suffix.casefold().lstrip(".") != value.lstrip("."):
                return False
        elif name == "kind":
            if item.kind != {"movies": "movie", "show": "tv", "shows": "tv", "episode": "tv"}.get(value, value):
                return False
        elif name == "season":
            if item.kind != "tv" or not in_range(item.season, value):
                return False
        elif name == "score":
            if not item.matched or not in_range(item.match_score, value):
                return False
        elif name == "size":
            if not in_range(size, value):
                return False
    return True

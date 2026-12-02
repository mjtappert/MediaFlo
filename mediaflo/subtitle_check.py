"""Checks the contents of SRT subtitles: whether they can be read, their timing, and whether the text matches the labelled language."""

import re
from pathlib import Path

from .i18n import plural, tr


LEVELS = {"red": 3, "orange": 2, "yellow": 1, "": 0}
TIMING = re.compile(r"^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
# Common short words of each language. Text is called a language only when its words clearly favour it.
STOPWORDS = {
    "en": {"the", "and", "you", "that", "is", "to", "it", "of", "what", "this", "i", "a", "in", "we", "have", "are", "not", "be", "for", "with"},
    "fr": {"le", "la", "les", "et", "est", "pas", "je", "tu", "vous", "que", "qui", "une", "un", "des", "ce", "il", "elle", "nous", "pour", "dans"},
    "es": {"el", "la", "los", "las", "y", "es", "no", "que", "de", "un", "una", "por", "con", "para", "lo", "se", "qué", "yo", "tu", "está"},
    "de": {"der", "die", "das", "und", "ist", "nicht", "ich", "du", "sie", "es", "ein", "eine", "zu", "mit", "wir", "was", "den", "auf", "ja", "auch"},
    "it": {"il", "lo", "la", "gli", "le", "e", "è", "non", "che", "di", "un", "una", "per", "con", "sono", "io", "tu", "mi", "ti", "questo"},
    "pt": {"o", "a", "os", "as", "e", "é", "não", "que", "de", "um", "uma", "para", "com", "você", "eu", "isso", "está", "se", "do", "da"},
    "nl": {"de", "het", "een", "en", "is", "niet", "ik", "je", "jij", "wat", "dat", "van", "met", "op", "we", "zijn", "maar", "er", "ook", "voor"},
}
LANGUAGE_NAMES = {"en": "English", "fr": "French", "es": "Spanish", "de": "German", "it": "Italian", "pt": "Portuguese", "nl": "Dutch"}
CODE_ALIASES = {"eng": "en", "fre": "fr", "fra": "fr", "spa": "es", "ger": "de", "deu": "de", "ita": "it", "por": "pt", "dut": "nl", "nld": "nl"}

_cache = {}


def decode(data):
    """(text, is_utf8). Text that is not UTF-8 is read as Windows-1252, which never fails."""
    try:
        return data.decode("utf-8-sig"), True
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), False


def milliseconds(hours, minutes, seconds, fraction):
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(fraction.ljust(3, "0"))


def detect_language(text):
    """The language code the text most likely uses, or "" when it is too short or unclear."""
    words = re.findall(r"[^\W\d_]+", text.casefold())
    if len(words) < 50:
        return ""
    scores = sorted(((sum(word in stopwords for word in words), code) for code, stopwords in STOPWORDS.items()), reverse=True)
    (best, code), (second, _) = scores[0], scores[1]
    return code if best >= 0.15 * len(words) and best >= 2 * second else ""


def check_subtitle(path, language=""):
    """Problems with a subtitle's contents, as (level, message) pairs, worst first. `language` is the labelled language code."""
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        return [("red", tr("Could not read the subtitle: {v0}").format(v0=error))]
    if not data.strip():
        return [("red", tr("The subtitle file is empty."))]
    text, utf8 = decode(data)
    issues = [] if utf8 else [("yellow", tr("The text is not UTF-8; some players may show wrong characters."))]
    cues, malformed, backwards, out_of_order, overlapping, empty = [], 0, 0, 0, 0, 0
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = [line for line in block.split("\n") if line.strip()]
        timing_index = next((index for index, line in enumerate(lines) if "-->" in line), None)
        if timing_index is None:
            continue
        match = TIMING.match(lines[timing_index])
        if not match:
            malformed += 1
            continue
        start, end = milliseconds(*match.groups()[:4]), milliseconds(*match.groups()[4:])
        if end < start:
            backwards += 1
        if cues and start < cues[-1][0]:
            out_of_order += 1
        elif cues and start < cues[-1][1]:
            overlapping += 1
        body = lines[timing_index + 1:]
        if not body:
            empty += 1
        cues.append((start, end, " ".join(body)))
    if not cues:
        return [("red", tr("No subtitle cues were found; this may not be an SRT file."))] + issues
    if malformed:
        issues.append(("orange", plural(malformed, "{v0} cue has a malformed timestamp.", "{v0} cues have malformed timestamps.").format(v0=malformed)))
    if backwards:
        issues.append(("orange", plural(backwards, "{v0} cue ends before it starts.", "{v0} cues end before they start.").format(v0=backwards)))
    if out_of_order:
        issues.append(("orange", plural(out_of_order, "{v0} cue is out of order.", "{v0} cues are out of order.").format(v0=out_of_order)))
    if overlapping:
        issues.append(("yellow", plural(overlapping, "{v0} cue overlaps the one before it.", "{v0} cues overlap the one before them.").format(v0=overlapping)))
    if empty:
        issues.append(("yellow", plural(empty, "{v0} cue has no text.", "{v0} cues have no text.").format(v0=empty)))
    labelled = CODE_ALIASES.get(language, language)
    detected = detect_language(" ".join(cue[2] for cue in cues)) if labelled in STOPWORDS else ""
    if detected and detected != labelled:
        issues.append(("orange", tr("The text looks like {v0}, but the file is labelled {v1}.").format(
            v0=tr(LANGUAGE_NAMES[detected]), v1=tr(LANGUAGE_NAMES[labelled]))))
    return sorted(issues, key=lambda issue: -LEVELS[issue[0]])


# Sound descriptions such as [door slams] or (laughing), and speaker labels such as JOHN:, which mark CC/SDH text.
CAPTION_MARKS = re.compile(r"\[[^\]]{2,}\]|\([^)]{2,}\)|^\s*-?\s*[A-Z][A-Z .'-]{1,20}:", re.MULTILINE)


def cue_texts(text):
    """(start, end, text) for each cue with valid timing."""
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = [line for line in block.split("\n") if line.strip()]
        timing_index = next((index for index, line in enumerate(lines) if "-->" in line), None)
        match = TIMING.match(lines[timing_index]) if timing_index is not None else None
        if match:
            cues.append((milliseconds(*match.groups()[:4]), milliseconds(*match.groups()[4:]), "\n".join(lines[timing_index + 1:])))
    return cues


def subtitle_kind(path):
    """A best guess from a subtitle's text: (captions, forced).

    CC/SDH text describes sounds or names speakers in at least a tenth of its cues. Forced subtitles, for foreign
    dialogue and signs, have few cues that are on screen for only a small part of the running time."""
    try:
        text, _ = decode(Path(path).read_bytes())
    except OSError:
        return False, False
    cues = cue_texts(text)
    if len(cues) < 3:
        return False, False
    marked = sum(bool(CAPTION_MARKS.search(cue[2])) for cue in cues)
    captions = marked >= max(5, 0.1 * len(cues))
    shown = sum(max(0, end - start) for start, end, _ in cues)
    running = max(end for _, end, _ in cues)
    forced = not captions and len(cues) <= 120 and running > 0 and shown / running < 0.06
    return captions, forced


_kinds = {}


def subtitle_kind_cached(path):
    """subtitle_kind, reused while the file's size and modification time stay the same."""
    try:
        stat = Path(path).stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
    except OSError:
        return False, False
    if key not in _kinds:
        if len(_kinds) >= 4096:
            _kinds.clear()
        _kinds[key] = subtitle_kind(path)
    return _kinds[key]


def text_language(path):
    """The language a subtitle's cues are written in, from their words, or "" when that is unclear."""
    try:
        text, _ = decode(Path(path).read_bytes())
    except OSError:
        return ""
    return detect_language(" ".join(cue[2] for cue in cue_texts(text)))


_languages = {}


def text_language_cached(path):
    """text_language, reused while the file's size and modification time stay the same."""
    try:
        stat = Path(path).stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
    except OSError:
        return ""
    if key not in _languages:
        if len(_languages) >= 4096:
            _languages.clear()
        _languages[key] = text_language(path)
    return _languages[key]


def check_subtitle_cached(path, language=""):
    """check_subtitle, reused while the file's size and modification time stay the same."""
    try:
        stat = Path(path).stat()
        key = (str(path), language, stat.st_size, stat.st_mtime_ns)
    except OSError:
        return check_subtitle(path, language)
    if key not in _cache:
        if len(_cache) >= 4096:
            _cache.clear()
        _cache[key] = check_subtitle(path, language)
    return _cache[key]

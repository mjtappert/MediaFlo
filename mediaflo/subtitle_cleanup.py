"""Batch cleanup of SRT subtitles, like Subtitle Edit's Fix common errors.

A file is read into cues, each chosen fix is run on every cue in turn, and what each fix changed in each cue is kept, so
the changes can be shown first and any of them left out. Applying runs the same fixes again without the ones left out.
Nothing here writes files; see clean_file() and write_clean().
"""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re

from .i18n import tr
from .subtitle_check import decode

# Subtitle Edit's usual longest line; longer ones are broken, and two short ones joined.
MAX_LINE = 43
TIME_LINE = re.compile(r"^\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})(.*)$")
TAG = re.compile(r"<[^>]*>|\{\\[^}]*\}")
FONT_TAG = re.compile(r"</?font\b[^>]*>", re.IGNORECASE)
COLOUR_TAG = re.compile(r"\{\\c&?H?[0-9A-Fa-f]*&?\}|\{\\[0-9]?c&H[0-9A-Fa-f]+&\}")
# Text that was saved as UTF-8 and read back as Windows-1252, as in â™ª for ♪ and â€™ for ’.
MOJIBAKE = re.compile("â™|â€|Ã[\u0080-¿]|Â[ -¿]")


@dataclass
class Cue:
    number: int
    start: str
    end: str
    lines: list
    # Anything after the times on the time line, such as a position, kept as it was.
    extra: str = ""


@dataclass
class Change:
    """What one fix did to one cue: `cue` is its number in the file as read, 0 for the whole file."""
    cue: int
    fix: str
    before: str
    after: str


@dataclass
class Cleaned:
    text: str
    changes: list = field(default_factory=list)
    utf8: bool = True
    # The cues as they end up, each keeping its number from the file as read.
    cues: list = field(default_factory=list)
    # Each cue's text as read, by number, before any fix.
    originals: dict = field(default_factory=dict)


def parse(text):
    """The cues in SRT text. Blocks without a time line are left out."""
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n").strip("\n﻿")):
        lines = block.split("\n")
        index = next((position for position, line in enumerate(lines[:3]) if TIME_LINE.match(line)), None)
        if index is None:
            continue
        start, end, extra = TIME_LINE.match(lines[index]).groups()
        number = int(lines[0]) if index and lines[0].strip().isdigit() else len(cues) + 1
        cues.append(Cue(number, start, end, lines[index + 1:], extra))
    return cues


def render(cues, newline="\r\n"):
    """SRT text for `cues`, numbered from 1."""
    blocks = [newline.join([str(position), f"{cue.start} --> {cue.end}{cue.extra}", *cue.lines])
              for position, cue in enumerate(cues, 1)]
    return (newline * 2).join(blocks) + newline


def visible(text):
    return TAG.sub("", text)


# Fixes that change the text of one cue at a time: (lines, context) -> lines.

def remove_font_colours(lines, context):
    return [COLOUR_TAG.sub("", FONT_TAG.sub("", line)) for line in lines]


def remove_formatting(lines, context):
    return [TAG.sub("", line) for line in lines]


def remove_extra_spaces(lines, context):
    fixed = []
    for line in lines:
        line = re.sub(r"[ \t ]{2,}", " ", line).strip()
        # No space before closing punctuation, except French, which puts one before ! ? ; :
        punctuation = r"[,.]" if context.get("language") == "fr" else r"[,.!?;:]"
        line = re.sub(r"(?<=\w) +(" + punctuation + r")(?!\.\.)", r"\1", line)
        line = re.sub(r"([(\[¿¡]) +", r"\1", line)
        line = re.sub(r" +([)\]])", r"\1", line)
        fixed.append(line)
    return fixed


def fix_missing_spaces(lines, context):
    fixed = []
    for line in lines:
        if re.search(r"(?i)www\.|https?:|@|\.(com|org|net)\b", line):
            fixed.append(line)
            continue
        # A letter straight after , ; ! ? or a sentence's full stop; not 1.5, 3:30, e.g., U.S., or an ellipsis's end.
        line = re.sub(r"(?<=[a-zà-ÿ])([,;!?])(?=[A-Za-zÀ-ÿ])", r"\1 ", line)
        line = re.sub(r"(?<=[a-zà-ÿ]{2})\.(?=[A-ZÀ-Þ](?:[a-zà-ÿ'’]|\b))", ". ", line)
        line = re.sub(r"(?<=\w)(\.\.\.|…)(?=[A-Za-zÀ-ÿ]{2})", r"\1 ", line)
        fixed.append(line)
    return fixed


def fix_line_breaks(lines, context):
    """Leave out empty lines, join two short lines that fit on one, and break a line that is too long in two near its
    middle. Dialogue, where lines start with a dash, keeps its lines."""
    lines = [line for line in lines if line.strip()]
    dialogue = len(lines) > 1 and all(visible(line).lstrip().startswith(("-", "–")) for line in lines)
    if dialogue:
        return lines
    joined = " ".join(line.strip() for line in lines)
    if len(lines) > 1 and len(visible(joined)) <= MAX_LINE:
        return [joined]
    if all(len(visible(line)) <= MAX_LINE for line in lines) or len(visible(joined)) > MAX_LINE * 2:
        return lines
    return balanced_break(joined)


def balanced_break(text):
    """Two lines from `text`, broken at the space nearest the middle, preferring one after punctuation, and never
    inside a tag."""
    middle = len(text) / 2
    spaces = [match.start() for match in re.finditer(" ", text) if text[:match.start()].count("<") == text[:match.start()].count(">")]
    if not spaces:
        return [text]
    def score(position):
        after_punctuation = text[position - 1] in ",.!?;:" if position else False
        return abs(position - middle) - (8 if after_punctuation else 0)
    best = min(spaces, key=score)
    return [text[:best].rstrip(), text[best + 1:].lstrip()]


def fix_ocr(lines, context):
    """Errors from reading picture subtitles. In English a capital I becomes a lower-case l; in French the Il that
    starts so many sentences becomes ]], [[, |l, or ||."""
    language = context.get("language", "en")
    if language == "fr":
        return [fix_french_ocr(line) for line in lines]
    if language not in ("en", ""):
        return lines
    fixed = []
    for line in lines:
        line = re.sub(r"(?<![\w'’])l(?=['’](m|ll|ve|d)\b)", "I", line)
        line = re.sub(r"(?<![\w'’-])l(?![\w'’-])", "I", line)
        line = re.sub(r"(?<![\w'’])i(?=['’](m|ll|ve|d)\b)", "I", line)
        line = re.sub(r"(?<![\w'’-])i(?![\w'’-])", "I", line)
        # A sentence starting lt, lf, ln, or ls is It, If, In, or Is.
        line = re.sub(r"(^|[.!?♪-]\s+|^<[^>]+>)l([tfns])(?=['’\s,.!?])", lambda match: match.group(1) + "I" + match.group(2), line)
        fixed.append(line)
    return fixed


# French words that start with l, for telling an extra | before one, as in |le, from the Il of |l faut, when there is
# no French dictionary.
FRENCH_L_WORDS = {"le", "la", "les", "lui", "leur", "leurs", "là", "lorsque", "loin", "long", "lendemain"}


def french_word(word):
    checker = spelling_dictionary("fr")
    return word in FRENCH_L_WORDS or (checker is not None and word in checker)


def fix_french_ocr(line):
    """French text read from a picture: the Il that starts so many sentences read as ]], [[, |l, or ||, and l read as
    |. A | before a word that already starts with l, as in |le or |les, is left out."""
    start = r"(?<![\w\[\]|])"

    def pipe_l(match):
        rest = match.group(1)
        elided = not rest and match.string[match.end():match.end() + 1] in ("'", "’")
        # l' as in |l'a is the word l', and le, la, or les a word that already has its l.
        if elided or (rest and french_word("l" + rest.lower())):
            return "l" + rest
        return "Il" + rest

    # |l followed by the rest of a word: le, la, les, and other words starting with l lose the |; |l, |ls is Il, Ils.
    line = re.sub(start + r"\|l([a-zà-ÿ]*)(?=[\s'’,.!?;:]|$)", pipe_l, line)
    # ]], [[, and || at the start of a word, before more of it or a lower-case word, are Il.
    line = re.sub(start + r"(?:\]\]|\[\[|\|\|)(?=[a-zà-ÿ'’]|\s+[a-zà-ÿ])", "Il", line)
    # || inside a word is ll, as in a||ée; a | touching a lower-case letter or an apostrophe is l, as in |e, e|le, |'homme.
    line = re.sub(r"(?<=[a-zà-ÿ])\|\|(?=[a-zà-ÿ])", "ll", line)
    return re.sub(r"(?<=[a-zà-ÿ])\||\|(?=[a-zà-ÿ'’])", "l", line)


# What a ♪ is often read as, in three kinds. A strong look-alike, such as J or an OCR's i'J, is a note at either end of
# lyrics; a weak one, such as s, &, or a bracket, only beside a strong one or a ♪, or around words that read like lyrics;
# an end-only one, such as I or |, only at the end of lyrics that start with a note. Notes come in pairs, so a line or
# subtitle that starts with one ends with one too.
STRONG_NOTE = r"[iIl1|]?['’`]?[Jj]['’`]?|[#¶♫♩Ĵ]"
WEAK_NOTE = r"[sS&*$f|\[\]]"
END_NOTE = r"[Il1|]"
NOTE_START = rf"(?:♪|{STRONG_NOTE}|{WEAK_NOTE})"
NOTE_END = rf"(?:♪|{STRONG_NOTE}|{WEAK_NOTE}|{END_NOTE})"
# What may come before a starting note or after an ending one: tags, a dialogue dash, and spaces.
NOTE_LEAD = r"\s*(?:<[^>]+>)*(?:[-–]\s*)?(?:<[^>]+>)*"
NOTE_TRAIL = r"(?:<[^>]+>)*\s*"
NOTE_PAIR = re.compile(rf"^({NOTE_LEAD})({NOTE_START})\s+(.+?)\s+({NOTE_END})({NOTE_TRAIL})$")
NOTE_AT_START = re.compile(rf"^({NOTE_LEAD})({NOTE_START})\s+")
NOTE_AT_END = re.compile(rf"\s+({NOTE_END})({NOTE_TRAIL})$")


def note_kind(token):
    """"note" for ♪, or "strong", "weak", or "end" for the kind of look-alike it is."""
    if token in ("♪",):
        return "note"
    if re.fullmatch(STRONG_NOTE, token):
        return "strong"
    if re.fullmatch(WEAK_NOTE, token):
        return "weak"
    return "end"


def reads_like_lyrics(text):
    """Words that read like a line of a song rather than a sound, such as [ door creaks ]: three words or more, in
    ordinary capitals."""
    text = visible(text).strip()
    return len(text.split()) >= 3 and text[:1].isupper() and not text.isupper()


def is_note_pair(first, last, inner):
    """Whether look-alikes `first` and `last` around `inner` are notes."""
    kinds = note_kind(first), note_kind(last)
    if kinds == ("note", "note"):
        return False
    if kinds[0] == "end":
        return False
    if kinds[1] == "end":
        return kinds[0] in ("note", "strong") and len(visible(inner).split()) >= 2
    if "note" in kinds or "strong" in kinds:
        return True
    return reads_like_lyrics(inner)


def note_evidence(cues):
    """The look-alikes this file uses for ♪: the strong and weak ones seen as pairs at both ends of a line or a cue."""
    found = set()
    for cue in cues:
        for line in cue.lines:
            match = NOTE_PAIR.match(line)
            if match and is_note_pair(match.group(2), match.group(4), match.group(3)):
                found.update({match.group(2), match.group(4)})
        if len(cue.lines) > 1:
            first, last = NOTE_AT_START.match(cue.lines[0]), NOTE_AT_END.search(cue.lines[-1])
            if first and last and is_note_pair(first.group(2), last.group(1), " ".join(cue.lines)):
                found.update({first.group(2), last.group(1)})
    return {token for token in found if note_kind(token) in ("strong", "weak")}


def fix_music_notes(lines, context):
    """Put back ♪ where it was read as J, #, ¶, s, a bracket, or other characters at the start and end of song lyrics,
    and give lyrics that start or end with a note the other one too."""
    lines = [line.replace("â™ª", "♪").replace("â™«", "♫") for line in lines]
    evidence = context.get("note_evidence", set())
    fixed = []
    for line in lines:
        match = NOTE_PAIR.match(line)
        if match and is_note_pair(match.group(2), match.group(4), match.group(3)):
            line = f"{match.group(1)}♪ {match.group(3)} ♪{match.group(5)}"
        fixed.append(line)
    if len(fixed) > 1:
        first, last = NOTE_AT_START.match(fixed[0]), NOTE_AT_END.search(fixed[-1])
        if first and last and is_note_pair(first.group(2), last.group(1), " ".join(fixed)):
            fixed[0] = first.group(1) + "♪ " + fixed[0][first.end():]
            fixed[-1] = fixed[-1][:last.start()] + " ♪" + last.group(2)
    if evidence:
        # Look-alikes the file has shown it uses for notes are notes alone too, at a line's start or end.
        def single_start(match):
            return match.group(1) + "♪ " if match.group(2) in evidence else match.group(0)

        def single_end(match):
            return " ♪" + match.group(2) if match.group(1) in evidence else match.group(0)
        fixed = [NOTE_AT_END.sub(single_end, NOTE_AT_START.sub(single_start, line, count=1), count=1) for line in fixed]
    return pair_notes(fixed)


def pair_notes(lines):
    """Lyrics that start with ♪ end with one, and the other way round: a look-alike at the other end becomes ♪, and
    otherwise one is added."""
    if not lines or not visible(" ".join(lines)).strip(" ♪♫"):
        return lines
    lines = list(lines)
    starts = re.match(rf"^{NOTE_LEAD}♪\s", lines[0])
    ends = re.search(rf"\s♪{NOTE_TRAIL}$", lines[-1])
    if starts and not ends:
        last = NOTE_AT_END.search(lines[-1])
        if last and note_kind(last.group(1)) != "note":
            lines[-1] = lines[-1][:last.start()] + " ♪" + last.group(2)
        else:
            trail = re.search(rf"{NOTE_TRAIL}$", lines[-1])
            lines[-1] = lines[-1][:trail.start()].rstrip() + " ♪" + trail.group(0).strip()
    elif ends and not starts:
        first = NOTE_AT_START.match(lines[0])
        if first and note_kind(first.group(2)) not in ("note", "end"):
            lines[0] = first.group(1) + "♪ " + lines[0][first.end():]
        else:
            lead = re.match(NOTE_LEAD, lines[0])
            lines[0] = lead.group(0) + "♪ " + lines[0][lead.end():].lstrip()
    return lines


def remove_hearing_impaired(lines, context):
    """Leave out sound descriptions in brackets or parentheses, and speaker names such as JOHN: at a line's start."""
    fixed = []
    for line in lines:
        line = re.sub(r"\s*[\[(][^\])]*[\])]\s*", " ", line)
        line = re.sub(r"^(\s*(?:<[^>]+>)*-?\s*)[A-Z][A-Z0-9 .'’-]{1,30}:\s+", r"\1", line)
        line = re.sub(r"\s{2,}", " ", line).strip()
        if visible(line).strip(" -–♪"):
            fixed.append(line)
    return fixed


_dictionaries = {}
# English misspellings a spellchecker gets wrong, or cannot fix one letter at a time: words run together and missing
# apostrophes, as subtitles often have them.
COMMON_MISSPELLINGS = {
    "alot": "a lot", "noone": "no one", "infront": "in front", "tommorow": "tomorrow", "tommorrow": "tomorrow",
    "tomorow": "tomorrow", "dont": "don't", "didnt": "didn't", "doesnt": "doesn't", "isnt": "isn't", "wasnt": "wasn't",
    "werent": "weren't", "arent": "aren't", "couldnt": "couldn't", "shouldnt": "shouldn't", "wouldnt": "wouldn't",
    "havent": "haven't", "hasnt": "hasn't", "hadnt": "hadn't", "im": "I'm", "ive": "I've", "youre": "you're",
    "theyre": "they're", "thats": "that's", "whats": "what's", "theres": "there's", "teh": "the", "adn": "and",
}
# How much more common the best correction must be than the next one for it to be used without asking.
CLEAR_LEAD = 5


def spelling_dictionary(language):
    """The spellchecker for a language, or None for one without a dictionary."""
    if language not in _dictionaries:
        try:
            from spellchecker import SpellChecker

            _dictionaries[language] = SpellChecker(language=language, distance=1)
        except Exception:
            _dictionaries[language] = None
    return _dictionaries[language]


def fix_spelling(lines, context):
    """Correct words the dictionary does not know when one word a letter away is far more common than any other, and
    common English misspellings. Names (a capital letter mid-sentence), words in capitals or with digits, short words,
    and words used several times in the file, which are probably names or slang, are left alone."""
    checker = spelling_dictionary(context.get("language") or "en")
    if checker is None:
        return lines
    repeated = context.get("repeated_words", set()) | context.get("ignored_words", set())
    english = (context.get("language") or "en") == "en"

    def correct(match):
        word = match.group(0)
        start = match.start()
        before = match.string[:start].rstrip()
        sentence_start = not before or before[-1] in ".!?♪-–\"“" or before.endswith(">")
        lower = word.lower()
        if (word[0].isupper() and not sentence_start) or lower in repeated:
            return word
        if english and lower in COMMON_MISSPELLINGS:
            fixed = COMMON_MISSPELLINGS[lower]
        else:
            if len(word) < 4 or word.isupper() or lower in checker or not checker.unknown([lower]):
                return word
            candidates = sorted(checker.candidates(lower) or [], key=lambda candidate: -checker[candidate])
            if not candidates or candidates[0] == lower or (len(candidates) > 1 and checker[candidates[0]] < CLEAR_LEAD * checker[candidates[1]]):
                return word
            fixed = candidates[0]
        return fixed[0].upper() + fixed[1:] if word[0].isupper() else fixed

    return [re.sub(r"[A-Za-zÀ-ÿ]+(?:['’][A-Za-zÀ-ÿ]+)?", correct, line) for line in lines]


def apply_replacements(lines, context):
    """The user's own replacements, [(find, replace)], from Settings. A find that starts and ends with a letter or digit
    only matches whole words; matching is case sensitive."""
    for find, replacement in context.get("replacements", ()):
        if not find:
            continue
        pattern = re.escape(find)
        if find[0].isalnum():
            pattern = r"(?<![\w])" + pattern
        if find[-1].isalnum():
            pattern += r"(?![\w])"
        lines = [re.sub(pattern, lambda _match: replacement, line) for line in lines]
    return lines


def parse_replacements(text):
    """[(find, replace)] from lines such as `Kaylie -> Kaylee`; lines without an arrow are left out."""
    pairs = []
    for line in text.splitlines():
        if "->" in line:
            find, replacement = line.split("->", 1)
            if find.strip():
                pairs.append((find.strip(), replacement.strip()))
    return pairs


def repeated_unknown_words(cues, language, times=3):
    """Words the dictionary does not know that the file uses `times` or more, which are names or slang."""
    checker = spelling_dictionary(language or "en")
    if checker is None:
        return set()
    counts = {}
    for cue in cues:
        for word in re.findall(r"[A-Za-zÀ-ÿ]+(?:['’][A-Za-zÀ-ÿ]+)?", " ".join(visible(line) for line in cue.lines)):
            counts[word.lower()] = counts.get(word.lower(), 0) + 1
    return {word for word in checker.unknown([word for word, count in counts.items() if count >= times])}


# Every fix, in the order they run: key -> (name, what it does, on in Fix common errors, function or None for the
# fixes that work on the whole file).
FIXES = {
    "encoding": ("Fix text encoding", "Save as UTF-8, and repair characters that were garbled by the wrong encoding, such as â™ª for ♪.", True, None),
    "fonts": ("Remove font colors", "Remove <font> tags and color codes, keeping italics and bold.", False, remove_font_colours),
    "formatting": ("Remove all formatting", "Remove every tag: italics, bold, underline, fonts, and positions.", False, remove_formatting),
    "hearing": ("Remove text for the hearing impaired", "Remove [sounds], (sounds), and speaker names such as JOHN:.", False, remove_hearing_impaired),
    "music": ("Fix music notes (♪)", "Put back ♪ where it was read as J, #, ¶, or other punctuation around song lyrics.", True, fix_music_notes),
    "ocr": ("Fix common OCR errors", "English: l and i that should be I, as in l'm, lt's, or a lone l. French: ]], [[, |l, and || that should be Il, and | that should be l, as in |a or e|le.", True, fix_ocr),
    "spaces": ("Fix missing spaces", "Add the space missing after a comma, full stop, or other punctuation.", True, fix_missing_spaces),
    "extra_spaces": ("Remove extra spaces", "Remove double spaces, spaces at the ends of lines, and spaces before punctuation.", True, remove_extra_spaces),
    "replace": ("Your replacements", "Replace text from your own list in Settings → Subtitles, such as a name that is always misspelled.", False, apply_replacements),
    "spelling": ("Fix spelling", "Correct misspelled words that have a single likely fix. Names and words the file uses often are left alone.", False, fix_spelling),
    "line_breaks": ("Fix line breaks", f"Join two short lines, break lines longer than {MAX_LINE} characters, and remove empty lines.", True, fix_line_breaks),
    "timing": ("Shift timing", "Move every subtitle earlier or later, or convert its times from one frame rate to another.", False, None),
    "overlaps": ("Fix overlapping times", "End a subtitle just before the next one starts when they overlap.", True, None),
    "empty": ("Remove empty subtitles", "Remove subtitles with no text left, and number the rest again.", True, None),
}
DEFAULT_FIXES = tuple(key for key, (_, _, default, _) in FIXES.items() if default)
# Frame rates subtitles are converted between: one made for a 25 fps release runs slow on a 23.976 fps one.
FRAME_RATES = (23.976, 24.0, 25.0, 29.97, 30.0)


def milliseconds(time):
    hours, minutes, seconds, fraction = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)", time).groups()
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(fraction.ljust(3, "0")[:3])


def timestamp(value):
    hours, rest = divmod(max(value, 0), 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, fraction = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{fraction:03d}"


def fix_name(key):
    """What a change is called: a fix's name, Find and replace, or Your edit for text typed in the preview."""
    return FIXES[key][0] if key in FIXES else "Find and replace" if key == "find_replace" else "Your edit"


def find_pattern(find, match_case=False, whole_word=False):
    """A pattern for `find` as typed: literal text, any case unless `match_case`, and only as a whole word when
    `whole_word`."""
    pattern = re.escape(find)
    if whole_word:
        pattern = r"(?<!\w)" + pattern + r"(?!\w)"
    return re.compile(pattern, 0 if match_case else re.IGNORECASE)


def find_and_replace(lines, pairs):
    """`lines` with each of `pairs`, [(find, replace, match_case, whole_word)], replaced in turn, a line at a time."""
    for find, replacement, match_case, whole_word in pairs:
        if find:
            pattern = find_pattern(find, match_case, whole_word)
            lines = [pattern.sub(lambda _match: replacement, line) for line in lines]
    return lines


def clean(data, fixes, language="", skip=frozenset(), options=None, edits=None):
    """Clean SRT bytes with the fixes in `fixes`, keys of FIXES, leaving out the (cue, fix) pairs in `skip`. Returns
    Cleaned with the new text and every change. `options` holds what some fixes need: "ignored_words", a set of
    words spelling leaves alone; "replacements", [(find, replace)]; and for timing, "shift_ms" and "frame_rates",
    (from, to); and "find_replace", [(find, replace, match_case, whole_word)], run after the fixes as a change of its
    own, "find_replace". `edits` holds text typed for cues, by cue number, which becomes their text after the fixes,
    as a change of its own, "edit"."""
    options = options or {}
    text, utf8 = decode(data)
    changes = []
    if "encoding" in fixes and (0, "encoding") not in skip:
        repaired = repair_mojibake(text)
        if repaired != text or not utf8:
            changes.append(Change(0, "encoding", tr("Not UTF-8") if not utf8 else tr("Garbled characters"), tr("UTF-8")))
            text, utf8 = repaired, True
    newline = "\r\n" if "\r\n" in text else "\n"
    cues = parse(text)
    originals = {cue.number: "\n".join(cue.lines) for cue in cues}
    context = {"language": language, "note_evidence": note_evidence(cues) if "music" in fixes else set(),
               "repeated_words": repeated_unknown_words(cues, language) if "spelling" in fixes else set(),
               "ignored_words": {word.lower() for word in options.get("ignored_words", ())},
               "replacements": options.get("replacements", ())}
    for cue in cues:
        for key, (_, _, _, function) in FIXES.items():
            if function is None or key not in fixes or (cue.number, key) in skip:
                continue
            fixed = function(cue.lines, context)
            if fixed != cue.lines:
                changes.append(Change(cue.number, key, "\n".join(cue.lines), "\n".join(fixed)))
                cue.lines = fixed
        if (cue.number, "find_replace") not in skip:
            replaced = find_and_replace(cue.lines, options.get("find_replace", ()))
            if replaced != cue.lines:
                changes.append(Change(cue.number, "find_replace", "\n".join(cue.lines), "\n".join(replaced)))
                cue.lines = replaced
        # Text typed for the cue comes last, right after its fixes, so it is listed with them.
        edited = (edits or {}).get(cue.number)
        if edited is not None and (cue.number, "edit") not in skip:
            lines = edited.split("\n")
            if lines != cue.lines:
                changes.append(Change(cue.number, "edit", "\n".join(cue.lines), edited))
                cue.lines = lines
    if "timing" in fixes and (0, "timing") not in skip and cues:
        shift, rates = options.get("shift_ms", 0), options.get("frame_rates")
        scale = rates[0] / rates[1] if rates and rates[0] and rates[1] and rates[0] != rates[1] else 1
        if shift or scale != 1:
            before = f"{cues[0].start} --> {cues[0].end}"
            for cue in cues:
                cue.start = timestamp(round(milliseconds(cue.start) * scale) + shift)
                cue.end = timestamp(round(milliseconds(cue.end) * scale) + shift)
            changes.append(Change(0, "timing", before, f"{cues[0].start} --> {cues[0].end}"))
    if "overlaps" in fixes:
        for cue, following in zip(cues, cues[1:]):
            if (cue.number, "overlaps") in skip or milliseconds(cue.end) <= milliseconds(following.start):
                continue
            end = timestamp(max(milliseconds(cue.start), milliseconds(following.start) - 1))
            changes.append(Change(cue.number, "overlaps", f"{cue.start} --> {cue.end}", f"{cue.start} --> {end}"))
            cue.end = end
    if "empty" in fixes:
        kept = []
        for cue in cues:
            if not visible("".join(cue.lines)).strip() and (cue.number, "empty") not in skip:
                changes.append(Change(cue.number, "empty", "\n".join(cue.lines) or tr("(empty)"), tr("(removed)")))
                continue
            kept.append(cue)
        cues = kept
    return Cleaned(render(cues, newline) if changes else text, changes, utf8, cues, originals)


def repair_mojibake(text):
    """Text that was UTF-8 but read as Windows-1252, put right; other text as it is."""
    if not MOJIBAKE.search(text):
        return text
    try:
        return text.encode("cp1252").decode("utf-8")
    except UnicodeError:
        # Only part of the file is garbled: put right the common pieces one at a time.
        for garbled in set(re.findall(r"(?:â[\u0080-⃿][\u0080-⃿]|Ã[\u0080-¿]|Â[ -¿])", text)):
            try:
                text = text.replace(garbled, garbled.encode("cp1252").decode("utf-8"))
            except UnicodeError:
                continue
        return text


def encoded(cleaned, data):
    """The bytes to write: UTF-8 when the file was UTF-8 or the encoding was fixed, otherwise Windows-1252 as it was,
    unless the new text needs UTF-8. A byte order mark the file had is kept."""
    if not cleaned.utf8:
        try:
            return cleaned.text.encode("cp1252")
        except UnicodeError:
            pass
    return ("﻿" if data.startswith(b"\xef\xbb\xbf") else "").encode("utf-8") + cleaned.text.encode("utf-8")


def name_language(path):
    """The language a subtitle's name gives, such as en for Show.en.cc.srt, or ""."""
    from .core import split_subtitle_name, subtitle_language, subtitle_name_words

    for word in subtitle_name_words(split_subtitle_name(Path(path).name)[1]):
        language = subtitle_language(word)
        if language:
            return language
    return ""


def clean_in_place(path, fixes, language="", options=None):
    """Clean one SRT file where it is. Returns {"path", "data"} with what it held before, for Undo, or None when
    nothing changed."""
    path = Path(path)
    data = path.read_bytes()
    cleaned = clean(data, fixes, language, options=options)
    if not cleaned.changes:
        return None
    temp = path.with_name(f".mediaflo-{path.name}")
    temp.write_bytes(encoded(cleaned, data))
    os.replace(temp, path)
    return {"path": str(path), "data": data}


def clean_applied(undo_log, paths, fixes, options=None):
    """Clean the subtitles that went with an applied file, at `paths` as they were before, wherever applying moved
    them. What each held before joins the file's undo log, so Undo puts it back. Returns warnings."""
    moved = {old: new for old, new in undo_log.get("renames", [])}
    warnings = []
    for path in paths:
        current = Path(moved.get(str(path), path))
        if current.suffix.lower() != ".srt" or not current.is_file():
            continue
        try:
            replaced = clean_in_place(current, fixes, name_language(current), options)
        except OSError as error:
            warnings.append(tr("The subtitle {v0} could not be cleaned up: {v1}").format(v0=current.name, v1=error))
            continue
        if replaced:
            undo_log.setdefault("replaced", []).append(replaced)
    return warnings

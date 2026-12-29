"""Run tests/subtitle_corpus.py through the cleanup, for the corpus test and for measuring it."""
from mediaflo.subtitle_cleanup import FIXES, clean, milliseconds, parse, timestamp
from tests.subtitle_corpus import CORRECT, CORRECT_DEFAULT, ERRORS

# Fixes that remove or restyle on purpose, or need the user's own words, so they are not part of "everything on".
CHOSEN = {"formatting", "fonts", "replace", "hearing"}


# What each kind of error needs on besides the usual fixes, where it is a fix that is off unless chosen.
OPTIONAL = {"hearing": {"hearing"}, "italics lines": {"italics_lines"}, "ellipsis style": {"ellipsis_style"}, "all caps": {"all_caps"},
            "french spacing": {"french_spacing"}, "missing marks": {"missing_marks"}, "accents": {"accents"}, "spelling": {"spelling"},
            "short gaps": {"gaps"}}


def as_cues(texts):
    """[(start, end, text)] for a subtitle's text, or a list of them, each given as text or (start, end, text)."""
    texts = [texts] if isinstance(texts, str) else texts
    return [item if isinstance(item, tuple) else (1000 + 3000 * number, 3000 + 3000 * number, item) for number, item in enumerate(texts)]


def srt(cues):
    return "\r\n\r\n".join(f"{number}\r\n{timestamp(start)} --> {timestamp(end)}\r\n" + text.replace("\n", "\r\n")
                           for number, (start, end, text) in enumerate(cues, 1)).encode("utf-8") + b"\r\n"


def run(language, before, fixes):
    """What cleaning `before` gives: [(start, end, text)]."""
    cleaned = clean(srt(as_cues(before)), set(fixes), language)
    return [(milliseconds(cue.start), milliseconds(cue.end), "\n".join(cue.lines)) for cue in parse(cleaned.text)]


def expected(after, before):
    """`after` as cues; one given as plain text keeps the times of the subtitle `before` it came from."""
    wanted = as_cues(after)
    if isinstance(after, str) or all(not isinstance(item, tuple) for item in (after if isinstance(after, list) else [after])):
        return [(None, None, text) for _, _, text in wanted]
    return wanted


def matches(result, after, before):
    wanted = expected(after, before)
    return len(result) == len(wanted) and all(
        (want[0] is None or want[0] == got[0]) and (want[1] is None or want[1] == got[1]) and want[2] == got[2]
        for got, want in zip(result, wanted))


def fixed_errors(fixes, optional=False):
    """[(error, result)] for every ERRORS entry: the result is None when it came out as wanted. With `optional`, the
    fixes that are off unless chosen are on for the kind of error that needs them."""
    found = []
    for entry in ERRORS:
        kind, language, before, after = entry
        result = run(language, before, set(fixes) | (OPTIONAL.get(kind, set()) if optional else set()))
        found.append((entry, None if matches(result, after, before) else result))
    return found


def false_positives(fixes, defaults_only=False):
    """[(language, text, result)] for correct text a fix changed."""
    found = []
    for language, text in CORRECT + (CORRECT_DEFAULT if defaults_only else []):
        result = run(language, text, fixes)
        if [item[2] for item in result] != [text]:
            found.append((language, text, [item[2] for item in result]))
    return found

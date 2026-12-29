"""Fixes for the errors OCR makes reading picture subtitles, and for typing slips like them, one cue at a time.

Each fix takes a cue's lines and a context and gives the new lines; see subtitle_cleanup.FIXES for how they are chosen
and shown. The context holds the language ("en", "fr", "es", "de", or "" for English), and what the whole file shows:
`styles`, such as which apostrophe it uses most.

Word lists in assets/ocr come from Subtitle Edit (MIT License, Copyright (c) Nikolaj Olsson).
"""

from functools import lru_cache
import re

from .i18n import LOCALE

OCR_WORDS = LOCALE.parent / "ocr"
TAG = re.compile(r"<[^>]*>|\{\\[^}]*\}")
WORD = r"[^\W_]"


def visible(text):
    return TAG.sub("", text)


_dictionaries = {}


def spelling_dictionary(language):
    """The spellchecker for a language, or None for one without a dictionary."""
    if language not in _dictionaries:
        try:
            from spellchecker import SpellChecker

            _dictionaries[language] = SpellChecker(language=language, distance=1)
        except Exception:
            _dictionaries[language] = None
    return _dictionaries[language]


@lru_cache(maxsize=None)
def word_list(language):
    """{wrong: right} whole-word corrections for a language, from assets/ocr/<language>.tsv."""
    return read_list(OCR_WORDS / f"{language}.tsv", pairs=True)


@lru_cache(maxsize=None)
def names(language):
    """Names a language's dictionary does not know, which the fixes that rely on it leave alone."""
    return frozenset(read_list(OCR_WORDS / f"names_{language}.txt", pairs=False))


def read_list(path, pairs):
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {} if pairs else []
    lines = [line for line in lines if line and not line.startswith("#")]
    return dict(line.split("\t", 1) for line in lines if "\t" in line) if pairs else lines


def language_of(context):
    return context.get("language") or "en"


# Text between tags, so that a fix never reads <i> as a lone i. `start` is whether a sentence starts where the piece does.

def sentence_start(text):
    """Whether a sentence starts after the visible `text`: nothing yet, or one that ended, or a dialogue dash."""
    return not text.strip() or bool(re.search(r"(?:[.!?…♪¿¡:]|(?:^|\s)[-–—])[\s\"“«»'’‘)\]]*$", text.rstrip() + " ")) and not text.rstrip().endswith(",")


def map_text(line, function):
    """`line` with function(piece, start) applied to each piece between tags, start being whether a sentence starts at
    the piece."""
    pieces = re.split(f"({TAG.pattern})", line)
    shown, out = "", []
    for piece in pieces:
        if TAG.fullmatch(piece):
            out.append(piece)
            continue
        out.append(function(piece, sentence_start(shown)) if piece else piece)
        shown += piece
    return "".join(out)


def at_start(text, position, start):
    """Whether a sentence starts at `position` in `text`, a piece that begins a sentence when `start`."""
    return start if position == 0 else sentence_start(text[:position])


def cased(word, capital):
    return word[:1].upper() + word[1:] if capital else word[:1].lower() + word[1:]


# Letters that look alike in the typefaces subtitles use.

def fix_ocr(lines, context):
    """Errors from reading picture subtitles that need no dictionary. English: a lone l or | for I, lt's for It's, ln
    for In, I'II for I'll, and a 1 or O in a number. French: Il read as ]], [[, |l, ||, ll or lI, I' for l', and Ie, Ia
    for le, la. Spanish: Io, Ia, Ios, Ias for lo, la, los, las. German: lch, lhr, lst, lm, ln for Ich, Ihr, Ist, Im, In."""
    language = language_of(context)
    if visible(" ".join(lines)).strip() in ("|", "l"):
        return lines
    fixed = []
    for line in lines:
        if language == "fr":
            line = fix_french_ocr(line)
        line = map_text(line, lambda text, start: piece_rules(text, start, language))
        fixed.append(fix_numbers(line))
    return fixed


def piece_rules(text, start, language):
    if language == "en":
        return english_rules(text, start)
    if language == "fr":
        return french_rules(text, start)
    if language == "es":
        return spanish_rules(text, start)
    if language == "de":
        return german_rules(text, start)
    return text


def initial(match, text, start, upper, lower):
    """`upper` where a sentence starts at the match, else `lower`."""
    return upper if at_start(text, match.start(), start) else lower


ENGLISH_L_WORDS = "t|f|n|s"
# Verbs that follow I'll, for an Ill or Il that lost its apostrophe: not an adjective before them.
LL_VERBS = ("be have never just always not see do get go take call tell bring make let try say need meet give find keep "
            "show wait miss ask pay send come leave stay think check help fix handle talk look kill buy cook sit").split()


def english_rules(text, start):
    # I'II, You'lI, We'Il for I'll, You'll, We'll; and I'rn for I'm.
    text = re.sub(r"(?<=\w['’])[Il1|]{2}\b", "ll", text)
    text = re.sub(r"\bI(['’])rn\b", r"I\1m", text)
    text = re.sub(r"\b(?:Ill|Il)\b(?= (?:" + "|".join(LL_VERBS) + r")\b)", "I'll", text)
    # A lone l, i, or | is I; so is it before 'm, 'll, 've, and 'd.
    text = re.sub(r"(?<![\w'’])[l|](?=['’](?:m|ll|ve|d)\b)", "I", text)
    text = re.sub(r"(?<![\w'’-])[l|](?![\w'’-])", "I", text)
    text = re.sub(r"(?<![\w'’])i(?=['’](?:m|ll|ve|d)\b)", "I", text)
    text = re.sub(r"(?<![\w'’-])i(?![\w'’-])(?!\.[a-z])", "I", text)
    text = re.sub(r"(?<![\w'’])1(?=['’](?:m|ll|ve|d)\b)", "I", text)
    text = re.sub(r"(?<![\w'’.,-])1(?= (?:am|was|have|had|will|would|think|know|don['’]t|can['’]t|do|did|can|could|need|want|"
                  r"like|love|see|just|really|mean|guess|hope|wish|said|thought|got)\b)", "I", text)
    # lt, lf, ln for It, If, In (and it, if, in inside a sentence); ls only where a sentence starts.
    def small_words(match):
        word = {"t": "t", "f": "f", "n": "n", "s": "s"}[match.group(1)]
        capital = at_start(text, match.start(), start)
        if match.group(1) == "s" and not capital:
            return match.group(0)
        return ("I" if capital else "i") + word

    return re.sub(r"(?<![\w'’-])[l|]([tfns])(?=['’]s\b|['’]t\b|[\s,.!?;:…]|$)", small_words, text)


def french_rules(text, start):
    # Il read as ll, lI, or lls, lIs: no French word is a lone ll.
    def il(match):
        return ("I" if at_start(text, match.start(), start) else "i") + "l" + match.group(1)

    text = re.sub(r"(?<![\w'’-])[l|][lI](s?)(?=[\s'’,.!?;:]|$)", il, text)
    # I' for l', L': no I' starts a French word; keep English I'm, I'll, I've, I'd.
    def elision(match):
        return "L" if at_start(text, match.start(), start) else "l"

    text = re.sub(r"(?<![\w-])I(?=['’](?![mdv]\b|ll\b|ve\b)[aeiouyàâéèêîôûhAEIOUYÀÂÉÈÊÎÔÛH])", elision, text)
    # Ie, Ia, Ies: le, la, les.
    def article(match):
        return ("L" if at_start(text, match.start(), start) else "l") + match.group(1)

    return re.sub(r"(?<![\w'’-])I(es?|a)(?![\w'’])", article, text)


def spanish_rules(text, start):
    def article(match):
        return ("L" if at_start(text, match.start(), start) else "l") + match.group(1)

    return re.sub(r"(?<![\w'’-])I(os?|as?)(?![\w'’])", article, text)


GERMAN_I_WORDS = "ch|hr|hn|hm|hnen|hre|hren|hrem|hrer|hres|st|m|n|mmer"


def german_rules(text, start):
    def ich(match):
        return ("I" if at_start(text, match.start(), start) else "i") + match.group(1)

    text = re.sub(r"(?<![\w'’-])[l|](" + GERMAN_I_WORDS + r")(?![\w'’])", ich, text)
    # A capital B after a small letter is ß: weiB, heiBt, groBe.
    return re.sub(r"(?<=[a-zäöü])B(?=[a-zäöü]|\b)", "ß", text)


# What a digit-and-letter number like 1O or 1O:3O reads as; O and o for 0, l, I, and | for 1.
NUMBER_PIECE = r"[\dOoIl|]"
UNITS = r"years?|minutes?|seconds?|hours?|days?|weeks?|months?|bucks?|dollars?|euros?|percent|%|o['’]clock|a\.m\.|p\.m\.|am|pm"


def fix_numbers(line):
    """Numbers whose digits were read as letters: 1O for 10, 1O:3O for 10:30, and lO years for 10 years."""
    def digits(text):
        return text.translate(str.maketrans("OolI|", "00111"))

    def piece(text, start):
        text = re.sub(rf"(?<![\w.,:])(?=[\dOoIl|:]*\d)(?=[\dOoIl|:]*[OoIl|])({NUMBER_PIECE}+(?::{NUMBER_PIECE}+)*)(?![\w])",
                      lambda match: digits(match.group(1)), text)
        return re.sub(rf"(?<![\w.,:])([lI|1][Oo0]+)(?=\s+(?:{UNITS})(?![\w]))", lambda match: digits(match.group(1)), text)

    return map_text(line, piece)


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


# Spanish ¿ and ¡, read as i, j, 1, l, or ! at the start of a sentence.
BRANDS = ("Phone", "Pad", "Pod", "Mac", "OS", "Tunes", "Cloud", "Watch", "Book", "Message", "Player")
SPANISH_ABBREVIATIONS = ("Sr", "Sra", "Srta", "Dr", "Dra", "Mr", "Mrs", "Ms", "Prof", "Lic", "Ing", "Sta", "Sto", "Gral", "Cap")


def fix_spanish_marks(lines, context):
    """¿ and ¡ read as i, j, 1, or ! at the start of a question or exclamation: iQué haces? is ¿Qué haces?"""
    if language_of(context) != "es":
        return lines
    pattern = re.compile(r"((?:^|(?<=[.!?…]\s)|(?<=^[-–]\s)|(?<=^[-–]))(?:<[^>]+>)*)([ij1!|l])(?=[A-ZÁÉÍÓÚÜÑ])([^.!?¿¡]*?)([?!]+)")

    def mark(match):
        lead, wrong, body, ending = match.groups()
        # iPhone? and iPad! are products.
        if re.search(rf"\b(?:{'|'.join(SPANISH_ABBREVIATIONS)})\.\s*$", match.string[:match.start(2)]):
            return match.group(0)
        word = (wrong + body).split(" ")[0]
        if wrong in "il" and word.startswith(tuple("i" + brand for brand in BRANDS)):
            return match.group(0)
        if wrong == "!" and ending[0] == "?":
            return match.group(0)
        return f"{lead}{'¿' if ending[0] == '?' else '¡'}{body}{ending}"

    return pattern.sub(mark, "\n".join(lines)).split("\n")


def fix_missing_marks(lines, context):
    """Add the ¿ or ¡ a Spanish question or exclamation lacks, where its first word starts a sentence."""
    if language_of(context) != "es":
        return lines
    abbreviations = "|".join(SPANISH_ABBREVIATIONS)
    pattern = re.compile(r"((?:^|(?<=[.!?…]\s)|(?<=[.!?…]\n)|(?<=^[-–]\s))(?:<[^>]+>)*)((?!(?:" + abbreviations
                         + r")\.)[A-ZÁÉÍÓÚÜÑ][^.!?¿¡\n]*?(?:\n[^.!?¿¡\n]+?)*)([?!]+)(?=\s|$|<)")
    def add(match):
        # Sr. García? is not a new sentence.
        if re.search(rf"\b(?:{abbreviations})\.\s*$", match.string[:match.start(2)]):
            return match.group(0)
        return f"{match.group(1)}{'¿' if match.group(3)[0] == '?' else '¡'}{match.group(2)}{match.group(3)}"

    return pattern.sub(add, "\n".join(lines)).split("\n")


# ASCII look-alikes for letters, in the order the dictionary tries them, by language.
LOOK_ALIKES = (("I", ("l", "i")), ("l", ("i", "I")), ("|", ("l", "I", "i")), ("1", ("l", "i", "I")), ("i", ("l",)),
               ("0", ("o", "O")), ("O", ("o",)), ("5", ("s", "S")), ("S", ("s",)),
               ("rn", ("m",)), ("Rn", ("M",)), ("m", ("rn",)), ("cl", ("d",)), ("d", ("cl",)),
               ("vv", ("w",)), ("VV", ("W",)), ("li", ("h",)))
GERMAN_LOOK_ALIKES = (("ii", ("ü",)), ("B", ("ß",)), ("fl", ("ß",)))
ACCENTS = {
    "fr": {"a": "àâ", "e": "éèêë", "i": "îï", "o": "ô", "u": "ùûü", "c": "ç"},
    "es": {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú", "n": "ñ"},
    "de": {"a": "ä", "o": "ö", "u": "ü"},
}
# A word is only put right to one at least this common, so a rare word that happens to be a letter away from a name
# is left alone.
MIN_USE = {"en": 2000}
# How many times more common the best correction must be than the next.
CLEAR_LEAD = 20
TOKEN = re.compile(r"[\w|]+(?:['’][\w|]+)*")


def variants(word, language, accents=False):
    """Words a letter or two away from `word` that its look-alike characters (and, with `accents`, missing accents)
    could have been, as {variant: position of the first character changed}."""
    found = {}
    rules = LOOK_ALIKES + (GERMAN_LOOK_ALIKES if language == "de" else ())
    for wrong, rights in rules:
        start = word.find(wrong)
        while start != -1:
            for right in rights:
                one = word[:start] + right + word[start + len(wrong):]
                found.setdefault(one, start)
            start = word.find(wrong, start + 1)
        # Every one of a pair at once, as in cornrnon.
        if wrong in word and word.count(wrong) > 1:
            for right in rights:
                found.setdefault(word.replace(wrong, right), word.find(wrong))
    if accents and language in ACCENTS:
        table = ACCENTS[language]
        spots = [(index, letter) for index, letter in enumerate(word) if letter.lower() in table]
        for index, letter in spots:
            for accent in table[letter.lower()]:
                one = word[:index] + (accent.upper() if letter.isupper() else accent) + word[index + 1:]
                found.setdefault(one, index)
                # A second accent, as in ete for été.
                for second, other in spots:
                    if second > index:
                        for again in table[other.lower()]:
                            found.setdefault(one[:second] + (again.upper() if other.isupper() else again) + one[second + 1:], index)
    return found


def fix_word_lists(lines, context):
    """Words OCR reads wrongly in a known way, such as tñere for there or 0f for of, from Subtitle Edit's lists."""
    language = language_of(context)
    replacements = word_list(language)
    if not replacements:
        return lines
    checker = spelling_dictionary(language)

    def piece(text, start):
        def swap(match):
            word = match.group(0)
            right = replacements.get(word)
            if right is None:
                return word
            if checker is not None and right.lower() in checker and right[:2] != "I'" and right != "I":
                if language == "de" and word[:1].isalpha():
                    # German nouns keep their capital wherever they stand.
                    right = cased(right, word[0].isupper())
                elif language != "de":
                    right = cased(right, at_start(text, match.start(), start))
            return right

        return TOKEN.sub(swap, text)

    return [map_text(line, piece) for line in lines]


def fix_look_alikes(lines, context):
    """A word the dictionary does not know, put right when swapping letters that look alike (I, l, and 1; rn and m; O
    and 0; S and 5; cl and d; vv and w; li and h; in German ii and ü, and B and ß) makes one word it does know that is far more common than any other.
    Names, words in capitals, and words the file uses often are left alone."""
    return correct_with_dictionary(lines, context, accents=False)


def fix_accents(lines, context):
    """A French, Spanish, or German word the dictionary does not know, put right when adding its missing accent makes
    exactly one word it does know, as in tres for très, mude for müde, and carino for cariño."""
    return correct_with_dictionary(lines, context, accents=True)


def correct_with_dictionary(lines, context, accents):
    language = language_of(context)
    checker = spelling_dictionary(language)
    if checker is None or (accents and language not in ACCENTS):
        return lines
    repeated = context.get("repeated_words", set()) | context.get("ignored_words", set())
    known_names = names(language)

    def piece(text, start):
        def correct(match):
            token = match.group(0)
            if language == "fr" and "'" in token.replace("’", "'"):
                parts = re.split(r"(['’])", token)
                return "".join(correct_word(part, text, match.start() + len("".join(parts[:index])), start)
                               if index % 2 == 0 else part for index, part in enumerate(parts))
            return correct_word(token, text, match.start(), start)

        def correct_word(word, text, position, start):
            lower = word.lower().replace("’", "'")
            if (len(word) < 3 or word in known_names or word.isupper() or lower in checker or lower in repeated
                    or word.isdigit() or not any(character.isalpha() for character in word)):
                return word
            capital = at_start(text, position, start)
            # A capital inside a sentence may start a name; only an I that is an l (Iie for lie) is put right there.
            name_like = word[0].isupper() and not capital and not accents
            if name_like and (language == "de" or word[0] != "I"):
                return word
            options = {}
            for candidate, where in variants(word, language, accents).items():
                if name_like and where != 0:
                    continue
                candidate_lower = candidate.lower().replace("’", "'")
                if candidate_lower in checker and checker[candidate_lower] >= MIN_USE.get(language, 0) and candidate not in known_names:
                    options.setdefault(candidate_lower, (candidate, where))
            if not options:
                return word
            # With more than one, the best must be far more common than the next, as lie is than ile.
            ranked = sorted(options, key=lambda option: -checker[option])
            if len(ranked) > 1 and checker[ranked[0]] < CLEAR_LEAD * checker[ranked[1]]:
                return word
            candidate, where = options[ranked[0]]
            if where == 0 and candidate[:1].isalpha():
                candidate = cased(candidate, capital)
            return candidate

        return TOKEN.sub(correct, text)

    return [map_text(line, piece) for line in lines]


# Apostrophes, quotes, and ellipses.
WRONG_APOSTROPHES = "”“`´ʼ′‘"
DOUBLE_APOSTROPHE = re.compile("(?:''|``|´´|‘‘|’’|′′)")


def style_of(cues):
    """What the file mostly uses where there is a choice: its apostrophe, double quotes, ellipsis, and dialogue dash.
    A tie takes the plainest, ' and " and ... and - followed by a space."""
    text = "\n".join(visible(line) for cue in cues for line in cue.lines)
    straight, curly = len(re.findall(r"(?<=\w)'", text)), len(re.findall(r"(?<=\w)’", text))
    straight_double, curly_double = text.count('"'), len(re.findall("[“”]", text))
    dots, ellipses = len(re.findall(r"(?<!\.)\.\.\.(?!\.)", text)), text.count("…")
    dashes = [match for cue in cues for line in cue.lines for match in [re.match(r"^(?:<[^>]+>)*([-–—])(\s*)(?=[^\s\d-])", line)] if match]
    spaced = sum(1 for match in dashes if match.group(2))
    kinds = {kind: sum(1 for match in dashes if match.group(1) == kind) for kind in "-–—"}
    return {"apostrophe": "’" if curly > straight else "'", "double": "“”" if curly_double > straight_double else '"',
            "ellipsis": "…" if ellipses > dots else "...", "dash_space": spaced * 2 >= len(dashes),
            "dash": max("-–—", key=lambda kind: (kinds[kind], kind == "-"))}


def fix_quotes(lines, context):
    """Quotes and apostrophes read as other marks: don”t, don``t, and it´s for don't and it's, '' for ", and the file's
    own choice of ' or ’ and of " or “ ” used all through."""
    style = context.get("styles", {})
    apostrophe, double = style.get("apostrophe", "'"), style.get("double", '"')
    language = language_of(context)

    def piece(text, start):
        text = re.sub(r"(?<=\w)(?:" + DOUBLE_APOSTROPHE.pattern + ")(?=\\w)", apostrophe, text)
        text = re.sub(f"(?<=\\w)[{WRONG_APOSTROPHES}'’](?=\\w)", apostrophe, text)
        text = DOUBLE_APOSTROPHE.sub('"', text)
        # A ' or ’ that ends a word, as in dogs' or goin', follows the file's apostrophe.
        text = re.sub(r"(?<=[a-zA-Z])['’](?!\w)", apostrophe, text) if language == "en" else text
        if double != '"' and language in ("en", "es"):
            text = convert_double_quotes(text)
        elif double == '"':
            text = re.sub("[“”]", '"', text) if language in ("en", "es") else text
        return text

    return [map_text(line, piece) for line in lines]


def convert_double_quotes(text):
    """Straight double quotes as “ before a word and ” after one."""
    opened = []

    def swap(match):
        before = text[:match.start()]
        if not before or before[-1] in " \t([{—–-“¿¡" and match.end() < len(text):
            return "“"
        return "”"

    return re.sub('"', swap, text)


def fix_apostrophe_spaces(lines, context):
    """Spaces that crept in around an apostrophe: don 't, can' t, I' m, It 's, and in French l' homme."""
    language = language_of(context)
    fixed = []
    for line in lines:
        if language == "en":
            line = re.sub(r"(?<=\w) +(?=['’](?:t|s|m|d|ll|re|ve)\b)", "", line)
            line = re.sub(r"(?<=n)(['’]) (?=t\b)", r"\1", line)
            line = re.sub(r"(?i)\b(I|you|we|they|he|she|it|that|who|what|there|here|let|how|where)(['’]) (?=(?:m|ll|re|ve|d|s)\b)",
                          lambda match: match.group(1) + match.group(2), line)
        elif language == "fr":
            elisions = r"(?i)\b(qu|jusqu|lorsqu|puisqu|quoiqu|[ldjmtsnc])"
            line = re.sub(elisions + r"( ?)(['’]) +(?=[a-zàâäéèêëîïôöùûüçhA-Z])", lambda match: match.group(1) + match.group(3), line)
            line = re.sub(elisions + r" (['’])(?=[a-zàâäéèêëîïôöùûüçhA-Z])", lambda match: match.group(1) + match.group(2), line)
        fixed.append(line)
    return fixed


def fix_ellipses(lines, context):
    """Ellipses written as two dots, five or more, or spaced dots, with no space before one that ends a line."""
    fixed = []
    for line in lines:
        if re.search(r"(?i)www\.|https?:|@|\.(com|org|net)\b|\d\.\.\d", line):
            fixed.append(line)
            continue
        line = re.sub(r"(?<![.\w])\.(?: \.){2,}", "...", line)
        line = re.sub(r"(?<=\w)\.(?: \.){2,}", "...", line)
        line = re.sub(r"\.{5,}", "...", line)
        line = re.sub(r"(?<![.\d])(?<=[^\W\d_,!?;])\.\.(?![./])", "...", line)
        line = re.sub(r"(?<![.\d])(?<=[,!?])\.\.(?![./])", "...", line)
        line = re.sub(r"(?<=\w) +(\.\.\.|…)(?=(?:</?[a-z]+>)*$)", r"\1", line)
        fixed.append(line)
    return fixed


def fix_ellipsis_style(lines, context):
    """… or ... used all through, the one the file uses most."""
    style = context.get("styles", {}).get("ellipsis", "...")
    if style == "…":
        return [re.sub(r"(?<!\.)\.\.\.(?!\.)", "…", line) for line in lines]
    return [line.replace("…", "...") for line in lines]


def fix_dashes(lines, context):
    """Dialogue dashes written one way all through the file: - Hi or -Hi, and - or – or —. A dash before a number is a
    minus and stays."""
    style = context.get("styles", {})
    dash, space = style.get("dash", "-"), " " if style.get("dash_space", True) else ""
    return [re.sub(r"^((?:<[^>]+>)*)[-–—]\s*(?=[^\s\d\-–—])", lambda match: match.group(1) + dash + space, line) for line in lines]


def fix_strays(lines, context):
    """Marks left at the end of a line by a picture's edge: a lone ` ´ | _ or ' after a space, a ` or ´ after
    punctuation, and doubled commas."""
    fixed = []
    for line in lines:
        line = re.sub(r"\s+[|_`´‘~^\\/']+\s*$", "", line)
        line = re.sub(r"(?<=[.!?,;])[`´‘]+$", "", line)
        line = re.sub(r"(?<=\w),{2,}", ",", line)
        fixed.append(line.rstrip() if line != "" else line)
    return fixed


def fix_hyphen_splits(lines, context):
    """A word split across two lines with a hyphen, as in some-/thing: joined, keeping the hyphen when the joined word
    is not one the dictionary knows (well-/known stays well-known)."""
    checker = spelling_dictionary(language_of(context))
    if checker is None or len(lines) < 2:
        return lines
    out = list(lines)
    index = 0
    while index < len(out) - 1:
        first, second = out[index], out[index + 1]
        ends = re.search(r"([^\W\d_]+)-$", first)
        starts = re.match(r"^([a-zà-ÿ]+)", second)
        if ends and starts and not re.match(r"^\s*[-–—]", second) and not re.search(r"(?:^|\s)-$", first):
            joined = ends.group(1) + starts.group(1)
            hyphen = "" if joined.lower() in checker else "-"
            out[index:index + 2] = [first[:-1] + hyphen + second]
            continue
        index += 1
    return out


def fix_italics(lines, context):
    """Italic, bold, and underline tags put right: one left open is closed, a close with no open and tags inside the same
    tag are left out, empty pairs go, </i> <i> joins, and capitals and spaces in tags (<I>, < i>) are fixed."""
    text = "\n".join(lines)
    if "<" not in text:
        return lines
    for letter in "ibu":
        text = re.sub(rf"<\s*(/?)\s*{letter}\s*>", lambda match: f"<{match.group(1)}{letter}>", text, flags=re.IGNORECASE)
        depth, out = 0, []
        for part in re.split(rf"(</?{letter}>)", text):
            if part == f"<{letter}>":
                if not depth:
                    out.append(part)
                depth += 1
            elif part == f"</{letter}>":
                if depth == 1:
                    out.append(part)
                depth = max(depth - 1, 0)
            else:
                out.append(part)
        if depth:
            trailing = re.search(r"\s*$", "".join(out)).group(0)
            out = ["".join(out).rstrip(), f"</{letter}>", trailing]
        text = "".join(out)
        text = re.sub(rf"<{letter}>\s*</{letter}>", "", text)
        text = re.sub(rf"</{letter}>([ \t]*)<{letter}>", r"\1", text)
    return [line for line in text.split("\n")]


def fix_italics_lines(lines, context):
    """Each line's italic, bold, and underline tags closed at its end and opened again on the next, so every line
    stands alone, as some players need."""
    text = "\n".join(lines)
    for letter in "ibu":
        if f"<{letter}>" not in text:
            continue
        open_now, out = False, []
        for line in text.split("\n"):
            line = ("" if not open_now else f"<{letter}>") + line
            for tag in re.findall(rf"</?{letter}>", line):
                open_now = tag == f"<{letter}>"
            if open_now:
                line += f"</{letter}>"
            line = re.sub(rf"^<{letter}></{letter}>$|^<{letter}>\s*</{letter}>", "", line)
            out.append(line)
        text = "\n".join(out)
    return text.split("\n")


def fix_all_caps(lines, context):
    """A subtitle that is all capitals in a file that is not, as sentences: names the dictionary does not know keep
    their capital."""
    if not context.get("mixed_case"):
        return lines
    shown = " ".join(visible(line) for line in lines)
    letters = [character for character in shown if character.isalpha()]
    if len(shown.split()) < 3 or not letters or any(character.islower() for character in letters):
        return lines
    language = language_of(context)
    checker = spelling_dictionary(language)

    def lower_word(match):
        word = match.group(0)
        lower = word.lower()
        if language == "en" and re.fullmatch(r"i(?:['’](?:m|ll|ve|d))?", lower):
            return "I" + lower[1:]
        if checker is not None and len(lower) > 1 and lower.replace("’", "'") not in checker:
            return word[0] + lower[1:]
        return lower

    def sentence(text, start):
        text = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)*", lower_word, text)
        text = re.sub(r"(?<=[.!?¿¡…]\s)([a-zà-ÿ])", lambda match: match.group(1).upper(), text)
        return re.sub(r"^(\W*)([a-zà-ÿ])", lambda match: match.group(1) + match.group(2).upper(), text) if start else text

    return [map_text(line, sentence) for line in lines]


def fix_french_spacing(lines, context):
    """The space French puts before ? ! ; and : (and inside « »): Pourquoi? is Pourquoi ?"""
    if language_of(context) != "fr":
        return lines
    fixed = []
    for line in lines:
        if re.search(r"(?i)www\.|https?:|@|\.(com|org|net)\b", line):
            fixed.append(line)
            continue
        line = re.sub(r"(?<=[^\W_])(?=[?!;]+(?![\w]))", " ", line)
        line = re.sub(r"(?<=[^\W\d_])(?=:(?:\s|$))", " ", line)
        line = re.sub(r"(?<=[)»\"])(?=[?!;]+)", " ", line)
        fixed.append(line)
    return fixed

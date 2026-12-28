"""Interface languages. The English text in the code is the key; each other language maps it to its own text in a
gettext catalog, assets/locale/<language>.po, read once when MediaFlo starts."""

import ast
from pathlib import Path

from PySide6.QtCore import QLocale

LOCALE = Path(__file__).with_name("assets") / "locale"


SUPPORTED = ("en", "fr", "es", "de")
# The languages that use the singular for 0 as well as 1. Spanish and German, like English, only for exactly 1.
SINGULAR_FOR_ZERO = ("fr",)
_language = "en"
_catalogs = {}
_active = {}


def system_language():
    name = QLocale.system().name().split("_")[0]
    return name if name in SUPPORTED else "en"


def configure(preference):
    """Use the saved preference ("system", "en", "fr", "es", or "de"); "system" follows the operating system."""
    global _language
    _language = preference if preference in SUPPORTED else system_language()
    _active.clear()
    _active.update(catalog(_language))


def current_language():
    return _language


def tr(text):
    if _language == "en":
        return text
    return _active.get(text, text)


def plural(count, one, many):
    """The translated singular or plural message for `count`. French uses the singular for 0 and 1."""
    singular = count in (0, 1) if _language in SINGULAR_FOR_ZERO else count == 1
    return tr(one if singular else many)


def read_catalog(path):
    """{English: translation} from a .po file: each msgid with its msgstr, skipping the header and any not yet
    translated. Strings may run over several quoted lines, as gettext's tools write them."""
    found, field, parts, entry = {}, None, [], {}

    def finish():
        if field is not None:
            entry[field] = "".join(parts)

    for line in path.read_text(encoding="utf-8").splitlines() + [""]:
        line = line.strip()
        if line.startswith(("msgid ", "msgstr ")):
            finish()
            if line.startswith("msgid ") and "msgstr" in entry:
                if entry.get("msgid") and entry["msgstr"]:
                    found[entry["msgid"]] = entry["msgstr"]
                entry = {}
            field, _, rest = line.partition(" ")
            parts = [ast.literal_eval(rest)]
        elif line.startswith('"') and field is not None:
            parts.append(ast.literal_eval(line))
        elif not line or line.startswith("#"):
            finish()
            field, parts = None, []
    finish()
    if entry.get("msgid") and entry.get("msgstr"):
        found[entry["msgid"]] = entry["msgstr"]
    return found


def catalog(language):
    """{English: translation} for `language`, read from assets/locale/<language>.po once; {} for English or a
    language without a catalog."""
    if language == "en" or language not in SUPPORTED:
        return {}
    if language not in _catalogs:
        path = LOCALE / f"{language}.po"
        _catalogs[language] = read_catalog(path) if path.exists() else {}
    return _catalogs[language]


def __getattr__(name):
    if name == "FRENCH":
        return catalog("fr")
    raise AttributeError(name)


def register(english, translation, language="fr"):
    """Add a translation whose key is defined elsewhere, such as a module's HTML constant."""
    catalog(language)[english] = translation
    if language == _language:
        _active[english] = translation






































# Tracks menu, subtitle tracks, track names, health check, command palette, step trail, and Size column.


# Text for the dialogs drawn in QML, one block per group of dialogs.

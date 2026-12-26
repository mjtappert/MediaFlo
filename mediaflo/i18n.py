"""Interface languages. The English text in the code is the key; each other language maps it to its own text in a
gettext catalog, assets/locale/<language>.po, read once when MediaFlo starts."""

import ast
from pathlib import Path

from PySide6.QtCore import QLocale

LOCALE = Path(__file__).with_name("assets") / "locale"


SUPPORTED = ("en", "fr")
_language = "en"


def system_language():
    name = QLocale.system().name().split("_")[0]
    return name if name in SUPPORTED else "en"


def configure(preference):
    """Use the saved preference ("system", "en", or "fr"); "system" follows the operating system."""
    global _language
    _language = preference if preference in SUPPORTED else system_language()


def current_language():
    return _language


def tr(text):
    if _language == "en":
        return text
    return FRENCH.get(text, text)


def plural(count, one, many):
    """The translated singular or plural message for `count`. French uses the singular for 0 and 1."""
    singular = count in (0, 1) if _language == "fr" else count == 1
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


FRENCH = read_catalog(LOCALE / "fr.po")


def register(english, french):
    """Add a translation whose key is defined elsewhere, such as a module's HTML constant."""
    FRENCH[english] = french






































# Tracks menu, subtitle tracks, track names, health check, command palette, step trail, and Size column.


# Text for the dialogs drawn in QML, one block per group of dialogs.

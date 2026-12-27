"""Plugins in MediaFlo's interface language. A plugin ships `locale/<language>.po` beside its plugin.json, such as
`locale/fr.po`, with its English text as the key, as MediaFlo's own catalog is. MediaFlo reads the one for its
language (Settings → General → Language) and:

- installs a translator for the plugin's QML files, so every qsTr("…") in them shows translated, with plurals for
  qsTr("%n files", "", count) from `msgid_plural` and `msgstr[0]`, `msgstr[1]`;
- translates the text in the plugin's AutomationFlo `flow` and header `menu`;
- gives the plugin's Python adapter `host.tr(text, count=None)` for its own messages.

Text a catalog doesn't have stays in English. Each plugin's translator only answers for its own QML files, so two
plugins with the same English never borrow each other's words.
"""

import ast
import threading
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTranslator

from . import i18n

_lock = threading.RLock()
_catalogs = {}
_translators = {}


def read_po(path):
    """{msgid: translation} from a .po file; a plural entry's translation is the list of its forms. Untranslated
    entries and the header are left out."""
    found, entry, field, parts = {}, {}, None, []

    def finish_field():
        if field is not None:
            entry[field] = "".join(parts)

    def finish_entry():
        msgid = entry.get("msgid", "")
        if not msgid:
            return
        forms = [entry[key] for key in sorted((key for key in entry if key.startswith("msgstr[")),
                                              key=lambda key: int(key[7:-1]))]
        if "msgid_plural" in entry and forms and all(forms):
            found[msgid] = forms
        elif entry.get("msgstr"):
            found[msgid] = entry["msgstr"]

    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    for line in lines + [""]:
        line = line.strip()
        keyword = line.split(" ", 1)[0] if line[:1] not in ('"', "#", "") else ""
        if keyword in ("msgid", "msgid_plural", "msgstr") or keyword.startswith("msgstr["):
            finish_field()
            if keyword == "msgid":
                finish_entry()
                entry = {}
            field = keyword
            try:
                parts = [ast.literal_eval(line[len(keyword):].strip())]
            except (ValueError, SyntaxError):
                parts = []
        elif line.startswith('"') and field is not None:
            try:
                parts.append(ast.literal_eval(line))
            except (ValueError, SyntaxError):
                pass
        elif not line or line.startswith("#"):
            finish_field()
            field, parts = None, []
    finish_field()
    finish_entry()
    return found


def plural_index(count, language=None):
    """Which plural form a count takes: French uses the first for 0 and 1, English for 1 alone."""
    language = language or i18n.current_language()
    count = abs(int(count))
    return 0 if (count <= 1 if language == "fr" else count == 1) else 1


def root_of(plugin):
    return Path(plugin.entry).parent


def catalog(plugin):
    """The plugin's translations in MediaFlo's language, read once; {} in English or without a catalog."""
    language = i18n.current_language()
    key = (plugin.identifier, language)
    with _lock:
        if key not in _catalogs:
            _catalogs[key] = {} if language == "en" else read_po(root_of(plugin) / "locale" / f"{language}.po")
        return _catalogs[key]


def translate(plugin, text, count=None):
    """`text` in MediaFlo's language from the plugin's catalog, or `text` itself. With `count`, a plural entry gives
    the form for it, and %n becomes the count."""
    if not isinstance(text, str) or not text:
        return text
    found = catalog(plugin).get(text, text)
    if isinstance(found, list):
        found = found[min(plural_index(count if count is not None else 2), len(found) - 1)]
    return found.replace("%n", str(count)) if count is not None else found


class PluginTranslator(QTranslator):
    """Answers Qt's lookups for one plugin's QML files, whose context is each file's name without .qml."""

    def __init__(self, plugin, parent=None):
        super().__init__(parent)
        self.contexts = {path.stem for path in root_of(plugin).glob("*.qml")}
        self.table = catalog(plugin)

    def translate(self, context, source, disambiguation=None, n=-1):
        if context not in self.contexts or source not in self.table:
            # Nothing, not "", so Qt keeps the English.
            return None
        found = self.table[source]
        if isinstance(found, list):
            return found[min(plural_index(n if n is not None and n >= 0 else 2), len(found) - 1)]
        return found

    def isEmpty(self):
        return not self.table


def install(plugin):
    """Install the plugin's translator once, before its window's QML is loaded. Nothing happens in English or
    without a catalog."""
    app = QCoreApplication.instance()
    if app is None or not catalog(plugin):
        return None
    with _lock:
        translator = _translators.get(plugin.identifier)
        if translator is None:
            translator = PluginTranslator(plugin, app)
            _translators[plugin.identifier] = translator
            app.installTranslator(translator)
        return translator


def forget_plugin(identifier):
    """Read a plugin's catalog again next time, as after it is installed or updated."""
    app = QCoreApplication.instance()
    with _lock:
        translator = _translators.pop(identifier, None)
        if translator is not None and app is not None:
            app.removeTranslator(translator)
        for key in [key for key in _catalogs if key[0] == identifier]:
            del _catalogs[key]


def forget():
    """Drop every catalog and translator, as when a plugin is updated or the language changes, for tests."""
    app = QCoreApplication.instance()
    with _lock:
        for translator in _translators.values():
            if app is not None:
                app.removeTranslator(translator)
        _translators.clear()
        _catalogs.clear()

"""Plugins in MediaFlo's interface language. A plugin ships `locale/<language>.po` beside its plugin.json, such as
`locale/fr.po`, with its English text as the key, as MediaFlo's own catalog is. MediaFlo reads the one for its
language (Settings → General → Language) and:

- installs a translator, from a .qm file it makes of the catalog in its app data, for the plugin's QML files, so every qsTr("…") in them shows translated, with plurals for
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
    """Which plural form a count takes: French uses the first for 0 and 1; English, Spanish, and German for 1 alone."""
    language = language or i18n.current_language()
    count = abs(int(count))
    return 0 if (count <= 1 if language in i18n.SINGULAR_FOR_ZERO else count == 1) else 1


def root_of(plugin):
    return Path(plugin.entry).parent


def catalog(plugin):
    """The plugin's translations in MediaFlo's language, read once; {} without a catalog. A plugin's English text
    needs no catalog, but locale/en.po may give the English plural forms its qsTr("%n …") strings need."""
    language = i18n.current_language()
    key = (plugin.identifier, language)
    with _lock:
        if key not in _catalogs:
            # English is the text itself; an en.po, when there is one, gives its plural forms, such as
            # "Save %n change" for qsTr("Save %n changes", "", 1).
            _catalogs[key] = read_po(root_of(plugin) / "locale" / f"{language}.po")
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


# Qt's .qm format, as QTranslator reads it: a magic number, then tagged sections.
QM_MAGIC = bytes([0x3C, 0xB8, 0x64, 0x18, 0xCA, 0xEF, 0x9C, 0x95, 0xCD, 0x21, 0x1C, 0xBF, 0x60, 0xA1, 0xBD, 0xDD])
QM_HASHES, QM_MESSAGES, QM_NUMERUS = 0x42, 0x69, 0x88
TAG_END, TAG_TRANSLATION, TAG_SOURCE, TAG_CONTEXT, TAG_COMMENT = 1, 3, 6, 7, 8
# Which plural form a count takes, in Qt's numerus rules: French, English, Spanish, and German as plural_index() says.
NUMERUS = {"fr": bytes([0x03, 1]), "en": bytes([0x01, 1]), "es": bytes([0x01, 1]), "de": bytes([0x01, 1])}


def elf_hash(data):
    value = 0
    for byte in data:
        value = ((value << 4) + byte) & 0xFFFFFFFF
        high = value & 0xF0000000
        if high:
            value ^= high >> 24
        value &= ~high & 0xFFFFFFFF
    return value or 1


def qm_bytes(table, contexts, language):
    """A .qm file holding `table` ({English: translation or [forms]}) for each of the QML `contexts`."""
    import struct

    def field(tag, data):
        return bytes([tag]) + struct.pack(">I", len(data)) + data

    messages, hashes = bytearray(), []
    for context in sorted(contexts):
        for source, found in table.items():
            forms = found if isinstance(found, list) else [found]
            hashes.append((elf_hash(source.encode("utf-8")), len(messages)))
            for form in forms:
                messages += field(TAG_TRANSLATION, form.encode("utf-16-be"))
            messages += field(TAG_SOURCE, source.encode("utf-8")) + field(TAG_COMMENT, b"")
            messages += field(TAG_CONTEXT, context.encode("utf-8")) + bytes([TAG_END])
    hashes.sort()
    hash_data = b"".join(struct.pack(">II", value, offset) for value, offset in hashes)
    return (QM_MAGIC + field(QM_HASHES, hash_data) + field(QM_MESSAGES, bytes(messages))
            + field(QM_NUMERUS, NUMERUS.get(language, NUMERUS["en"])))


def translator_file(plugin, language):
    """The plugin's catalog for `language` as a .qm file in MediaFlo's app data, written again when the catalog
    changes; None when there is nothing to translate."""
    from .appsettings import state_root
    table = catalog(plugin)
    if not table:
        return None
    source = root_of(plugin) / "locale" / f"{language}.po"
    target = state_root() / "plugin-data" / plugin.identifier / f"locale-{language}.qm"
    try:
        if not target.exists() or target.stat().st_mtime < source.stat().st_mtime:
            target.parent.mkdir(parents=True, exist_ok=True)
            contexts = {path.stem for path in root_of(plugin).glob("*.qml")}
            temporary = target.with_suffix(".part")
            temporary.write_bytes(qm_bytes(table, contexts, language))
            temporary.replace(target)
    except OSError:
        return None
    return target


def install(plugin):
    """Install the plugin's translator once, before its window's QML is loaded. Nothing happens without a catalog
    for MediaFlo's language, in English an en.po with plural forms."""
    app = QCoreApplication.instance()
    if app is None or not catalog(plugin):
        return None
    with _lock:
        translator = _translators.get(plugin.identifier)
        if translator is None:
            # Qt's own translator reads a .qm made from the catalog: QML is read on a thread of its own, where a
            # translator written in Python would wait on the main thread.
            path = translator_file(plugin, i18n.current_language())
            translator = QTranslator(app)
            if path is None or not translator.load(str(path)):
                return None
            _translators[plugin.identifier] = translator
            app.installTranslator(translator)
        return translator


QS = __import__("re").compile(r'qsTr\(\s*"((?:[^"\\]|\\.)*)"')
_app_translator = []


def install_app():
    """Translate MediaFlo's own QML, whose qsTr() text is looked up in MediaFlo's catalog: a .qm made of the strings
    its QML files use, for each file's context, written to its app data once for each version and language."""
    import json
    from . import __version__
    from .appsettings import state_root
    from .quick import QML_DIR
    language = i18n.current_language()
    app = QCoreApplication.instance()
    if language == "en" or app is None or _app_translator:
        return None
    table, contexts, own = {}, set(), i18n.catalog(language)
    for path in QML_DIR.rglob("*.qml"):
        try:
            found = QS.findall(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if found:
            contexts.add(path.stem)
        for text in found:
            english = json.loads('"' + text + '"')
            if english in own:
                table[english] = own[english]
    target = state_root() / f"locale-{language}-{__version__}.qm"
    try:
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(".part")
            temporary.write_bytes(qm_bytes(table, contexts, language))
            temporary.replace(target)
    except OSError:
        return None
    translator = QTranslator(app)
    if not translator.load(str(target)):
        return None
    app.installTranslator(translator)
    _app_translator.append(translator)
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

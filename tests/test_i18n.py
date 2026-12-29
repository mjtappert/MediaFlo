from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import unittest

from mediaflo import i18n


class PluralTests(unittest.TestCase):
    def tearDown(self):
        i18n.configure("en")

    def test_english_uses_the_singular_only_for_one(self):
        i18n.configure("en")
        self.assertEqual(i18n.plural(1, "Added {v0} file.", "Added {v0} files.").format(v0=1), "Added 1 file.")
        self.assertEqual(i18n.plural(0, "Added {v0} file.", "Added {v0} files.").format(v0=0), "Added 0 files.")
        self.assertEqual(i18n.plural(3, "Added {v0} file.", "Added {v0} files.").format(v0=3), "Added 3 files.")

    def test_french_uses_the_singular_for_zero_and_one(self):
        i18n.configure("fr")
        self.assertEqual(i18n.plural(0, "Added {v0} file.", "Added {v0} files.").format(v0=0), "0 fichier ajouté.")
        self.assertEqual(i18n.plural(2, "Added {v0} file.", "Added {v0} files.").format(v0=2), "2 fichiers ajoutés.")


if __name__ == "__main__":
    unittest.main()


class QmlFrenchTests(unittest.TestCase):
    """MediaFlo's own QML marks text with qsTr(); MediaFlo translates it from its catalog at start."""

    def test_every_qsTr_string_in_mediaflo_has_french(self):
        import json
        import re
        from mediaflo import i18n
        from mediaflo.quick import QML_DIR
        pattern = re.compile(r'qsTr\(\s*"((?:[^"\\]|\\.)*)"')
        strings = {json.loads('"' + text + '"') for path in QML_DIR.rglob("*.qml") for text in pattern.findall(path.read_text(encoding="utf-8"))}
        self.assertEqual(sorted(text for text in strings if text not in i18n.FRENCH), [])

    def test_the_inspector_and_queue_headings_show_in_french(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlComponent, QQmlEngine
        from PySide6.QtWidgets import QApplication
        from mediaflo import i18n, plugin_i18n
        from mediaflo.queue_table import QueueHeader
        QApplication.instance() or QApplication([])
        previous = i18n.current_language()
        self.addCleanup(i18n.configure, previous)
        i18n.configure("fr")
        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.appsettings.state_root", return_value=Path(folder)):
            translator = plugin_i18n.install_app()
            self.assertIsNotNone(translator)
            self.addCleanup(lambda: (QApplication.instance().removeTranslator(translator), plugin_i18n._app_translator.clear()))
            root = Path(folder) / "Inspector.qml"
            root.write_text('import QtQuick\nItem { property string title: qsTr("Search for a match") }', encoding="utf-8")
            engine = QQmlEngine()
            component = QQmlComponent(engine, QUrl.fromLocalFile(str(root)))
            self.assertEqual(component.create().property("title"), "Chercher une correspondance")
        self.assertEqual(QueueHeader(None).horizontalHeaderItem(2).text(), "Nouveau nom")


class LanguageCatalogTests(unittest.TestCase):
    """Every interface language has a catalog covering each string MediaFlo shows, with its placeholders kept."""

    LANGUAGES = [language for language in i18n.SUPPORTED if language != "en"]

    def setUp(self):
        self.addCleanup(i18n.configure, i18n.current_language())

    def catalog_or_skip(self, language):
        if not (i18n.LOCALE / f"{language}.po").exists():
            self.skipTest(f"{language}.po is not in this branch yet")
        return i18n.catalog(language)

    @staticmethod
    def code_strings():
        import ast
        from pathlib import Path
        found = set()
        for path in Path(i18n.__file__).parent.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "plural"):
                    for argument in (node.args[:1] if node.func.id == "tr" else node.args[1:3]):
                        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                            found.add(argument.value)
        return found

    @staticmethod
    def placeholders(text):
        import re
        return sorted(re.findall(r"\{[^{}]*\}|%[0-9n]", text))

    @staticmethod
    def markup(text):
        import re
        return sorted(re.findall(r"</?[A-Za-z][^>]*>", text))

    def test_supported_languages_are_english_french_spanish_and_german(self):
        self.assertEqual(i18n.SUPPORTED, ("en", "fr", "es", "de"))

    def test_every_language_covers_every_string_in_the_code(self):
        strings = self.code_strings()
        for language in self.LANGUAGES:
            with self.subTest(language=language):
                catalog = self.catalog_or_skip(language)
                self.assertEqual(sorted(text for text in strings if text not in catalog), [])

    def test_every_language_covers_every_qml_string(self):
        import json
        import re
        from mediaflo.quick import QML_DIR
        pattern = re.compile(r'qsTr\(\s*"((?:[^"\\]|\\.)*)"')
        strings = {json.loads('"' + text + '"') for path in QML_DIR.rglob("*.qml") for text in pattern.findall(path.read_text(encoding="utf-8"))}
        for language in self.LANGUAGES:
            with self.subTest(language=language):
                catalog = self.catalog_or_skip(language)
                self.assertEqual(sorted(text for text in strings if text not in catalog), [])

    def test_every_translation_keeps_the_placeholders_and_markup(self):
        for language in self.LANGUAGES:
            with self.subTest(language=language):
                catalog = self.catalog_or_skip(language)
                # A singular form may say "one" instead of the count, so a placeholder can go, but none may be added.
                broken = [text for text, found in catalog.items()
                          if not set(self.placeholders(found)) <= set(self.placeholders(text))
                          or self.markup(text) != self.markup(found)]
                self.assertEqual(broken, [])

    def test_every_translation_keeps_leading_and_trailing_spaces(self):
        for language in self.LANGUAGES:
            with self.subTest(language=language):
                catalog = self.catalog_or_skip(language)
                broken = [text for text, found in catalog.items()
                          if text[:1].isspace() != found[:1].isspace() or text[-1:].isspace() != found[-1:].isspace()]
                self.assertEqual(broken, [])

    def test_spanish_and_german_use_the_singular_only_for_one(self):
        from mediaflo import plugin_i18n
        for language in ("en", "es", "de"):
            i18n.configure(language)
            self.assertEqual([plugin_i18n.plural_index(count) for count in (0, 1, 2)], [1, 0, 1], language)
        i18n.configure("fr")
        self.assertEqual([plugin_i18n.plural_index(count) for count in (0, 1, 2)], [0, 0, 1])
        i18n.configure("es")
        self.assertEqual(i18n.plural(0, "Added {v0} file.", "Added {v0} files."), "Se añadieron {v0} archivos.")
        self.assertEqual(i18n.plural(1, "Added {v0} file.", "Added {v0} files."), "Se añadió {v0} archivo.")

    def test_a_language_without_a_catalog_falls_back_to_english(self):
        i18n.configure("xx")
        self.assertIn(i18n.current_language(), ("en", i18n.system_language()))
        self.assertEqual(i18n.catalog("xx"), {})
        self.assertEqual(i18n.tr("Cancel") if i18n.current_language() == "en" else "Cancel", "Cancel")

    def test_the_interface_language_choice_lists_every_language(self):
        import inspect
        from mediaflo import dialogs
        source = inspect.getsource(dialogs)
        for label in ("English", "Français", "Español", "Deutsch"):
            self.assertIn(f'("{label}", ', source)

    def test_a_plugin_in_english_takes_its_plural_forms_from_en_po(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlComponent, QQmlEngine
        from PySide6.QtWidgets import QApplication
        from mediaflo import appsettings, plugin_i18n
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "locale").mkdir()
            (root / "locale" / "en.po").write_text('msgid "Save %n changes"\nmsgid_plural "Save %n changes"\n'
                                                   'msgstr[0] "Save %n change"\nmsgstr[1] "Save %n changes"\n', encoding="utf-8")
            (root / "Main.qml").write_text('import QtQuick\nItem { property string one: qsTr("Save %n changes", "", 1); '
                                           'property string two: qsTr("Save %n changes", "", 2) }', encoding="utf-8")
            plugin = SimpleNamespace(identifier="sample.plurals", entry=str(root / "Main.qml"))
            self.addCleanup(plugin_i18n.forget)
            i18n.configure("en")
            with mock.patch.object(appsettings, "state_root", return_value=root / "state"):
                self.assertEqual(plugin_i18n.translate(plugin, "Save %n changes", 1), "Save 1 change")
                self.assertIsNotNone(plugin_i18n.install(plugin))
            engine = QQmlEngine()
            component = QQmlComponent(engine, QUrl.fromLocalFile(str(root / "Main.qml")))
            item = component.create()
            self.assertIsNotNone(item, component.errorString())
            self.assertEqual((item.property("one"), item.property("two")), ("Save 1 change", "Save 2 changes"))

    def test_a_plugin_without_a_catalog_for_the_language_stays_in_english(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from mediaflo import plugin_i18n
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "locale").mkdir()
            (Path(folder) / "locale" / "fr.po").write_text('msgid "Scan"\nmsgstr "Analyser"\n', encoding="utf-8")
            plugin = SimpleNamespace(identifier="sample.plugin", entry=str(Path(folder) / "Main.qml"))
            self.addCleanup(plugin_i18n._catalogs.clear)
            i18n.configure("fr")
            self.assertEqual(plugin_i18n.translate(plugin, "Scan"), "Analyser")
            for language in ("es", "de"):
                i18n.configure(language)
                self.assertEqual(plugin_i18n.translate(plugin, "Scan"), "Scan")

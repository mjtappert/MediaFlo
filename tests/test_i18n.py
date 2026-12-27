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

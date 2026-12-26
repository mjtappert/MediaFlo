from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import re
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from mediaflo.quick import Theme

QML = Path(__file__).resolve().parents[1] / "mediaflo" / "assets" / "qml"


class ThemeNameTests(unittest.TestCase):
    """Every theme.<name> the windows use is one the theme has: one that is not is undefined in QML, which Qt draws
    as white or black instead of failing, as a hover color once did."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_every_theme_name_in_the_qml_exists(self):
        meta = Theme.shared().metaObject()
        known = {meta.property(index).name() for index in range(meta.propertyCount())}
        known |= {meta.method(index).name().data().decode() for index in range(meta.methodCount())}
        used = {}
        for path in sorted(QML.rglob("*.qml")):
            for name in re.findall(r"\btheme\.([A-Za-z_]\w*)", path.read_text(encoding="utf-8")):
                used.setdefault(name, set()).add(path.relative_to(QML).as_posix())
        missing = {name: sorted(files) for name, files in used.items() if name not in known}
        self.assertEqual(missing, {})
        self.assertIn("raised", used)


if __name__ == "__main__":
    unittest.main()

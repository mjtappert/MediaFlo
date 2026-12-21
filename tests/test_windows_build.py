from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import importlib.util
import os
import struct
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImageReader
from PySide6.QtWidgets import QApplication

from mediaflo import __version__

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("windows_build", ROOT / "packaging" / "windows" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class WindowsBuildTests(unittest.TestCase):
    """The parts of the Windows build that do not need Windows; the build itself runs in the Windows installer workflow."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_icon_holds_every_size_drawn_from_the_svg(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        icon = build.make_icon(ROOT / "mediaflo" / "assets" / "mediaflo.svg", Path(folder.name) / "MediaFlo.ico")
        data = icon.read_bytes()
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind, count), (0, 1, len(build.ICON_SIZES)))
        for number, size in enumerate(build.ICON_SIZES):
            width, height, _, _, _, bits, length, offset = struct.unpack("<BBBBHHII", data[6 + 16 * number:22 + 16 * number])
            self.assertEqual((width or 256, height or 256, bits), (size, size, 32))
            image = data[offset:offset + length]
            if size == 256:
                self.assertTrue(image.startswith(b"\x89PNG"))
            else:
                # Windows shows nothing for some small PNG icons, so they are bitmaps: 40-byte header, height doubled.
                self.assertEqual(struct.unpack("<IiiHH", image[:16]), (40, size, size * 2, 1, 32))
                self.assertEqual(length, 40 + size * size * 4 + (size + 31) // 32 * 4 * size)
        reader = QImageReader(str(icon), b"ico")
        self.assertEqual(reader.imageCount(), len(build.ICON_SIZES))
        for number, size in enumerate(build.ICON_SIZES):
            reader.jumpToImage(number)
            image = reader.read()
            self.assertEqual((image.width(), image.height()), (size, size))
            # Drawn the right way up: clear corners, the white play symbol in the middle, the light bars below it.
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            self.assertGreater(image.pixelColor(size // 2, size // 2).lightness(), 200)
            self.assertLess(image.pixelColor(size // 2, size // 6).lightness(), 160)

    def test_the_version_comes_from_the_app(self):
        self.assertEqual(build.app_version(), __version__)
        self.assertEqual(build.version_numbers("1.2.0"), (1, 2, 0, 0))
        with tempfile.TemporaryDirectory() as folder:
            text = build.version_file("1.2.0", Path(folder) / "version.txt").read_text(encoding="utf-8")
        self.assertIn("filevers=(1, 2, 0, 0)", text)
        self.assertIn("StringStruct('ProductVersion', '1.2.0')", text)

    def test_both_programs_bundle_what_mediaflo_reads_beside_its_code(self):
        data = [target for _, target in build.bundled_data()]
        self.assertIn("mediaflo/assets", data)
        self.assertIn("mediaflo/vendor/ffprobe/windows-x86_64", data)
        self.assertNotIn("mediaflo/vendor/ffprobe/linux-x86_64", data)
        spec = build.pyinstaller_spec(Path("MediaFlo.ico"), Path("version.txt"), Path("cli-version.txt"))
        compile(spec, "MediaFlo.spec", "exec")
        self.assertIn('name="MediaFlo", icon=', spec)
        self.assertIn("console=False", spec)
        self.assertIn('name="mediaflo-cli"', spec)
        self.assertIn("console=True", spec)
        self.assertIn(str(ROOT / "packaging" / "windows" / "cli.py"), spec)
        self.assertIn(repr(str(ROOT / "packaging" / "pyinstaller_hooks")), spec)
        self.assertEqual(build.pyinstaller_command(Path("MediaFlo.spec"))[-1], "MediaFlo.spec")

    def test_the_installer_keeps_one_app_id_and_installs_without_administrator_rights(self):
        script = (ROOT / "packaging" / "windows" / "MediaFlo.iss").read_text(encoding="utf-8")
        self.assertIn("AppId={{9682E915-DD5C-45CB-B891-B63EAE677B27}", script)
        self.assertIn("PrivilegesRequired=lowest", script)
        self.assertIn('AppUserModelID: "MediaFlo.MediaFlo"', script)
        self.assertIn('SetCurrentProcessExplicitAppUserModelID("MediaFlo.MediaFlo")', (ROOT / "mediaflo" / "__main__.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

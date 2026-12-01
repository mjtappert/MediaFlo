import importlib.util
import os
import struct
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage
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
        with tempfile.TemporaryDirectory() as folder:
            data = build.make_icon(ROOT / "mediaflo" / "assets" / "mediaflo.svg", Path(folder) / "MediaFlo.ico").read_bytes()
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind, count), (0, 1, len(build.ICON_SIZES)))
        for number, size in enumerate(build.ICON_SIZES):
            width, height, _, _, _, bits, length, offset = struct.unpack("<BBBBHHII", data[6 + 16 * number:22 + 16 * number])
            self.assertEqual((width or 256, height or 256, bits), (size, size, 32))
            image = QImage.fromData(data[offset:offset + length], "PNG")
            self.assertEqual((image.width(), image.height()), (size, size))
            self.assertTrue(image.hasAlphaChannel())
        # The middle of the icon is drawn, not left transparent.
        self.assertGreater(QImage.fromData(data[offset:offset + length], "PNG").pixelColor(128, 128).alpha(), 0)

    def test_the_version_comes_from_the_app(self):
        self.assertEqual(build.app_version(), __version__)
        self.assertEqual(build.version_numbers("1.2.0"), (1, 2, 0, 0))
        with tempfile.TemporaryDirectory() as folder:
            text = build.version_file("1.2.0", Path(folder) / "version.txt").read_text(encoding="utf-8")
        self.assertIn("filevers=(1, 2, 0, 0)", text)
        self.assertIn("StringStruct('ProductVersion', '1.2.0')", text)

    def test_the_exe_bundles_what_mediaflo_reads_beside_its_code(self):
        command = build.pyinstaller_command(Path("MediaFlo.ico"), Path("version.txt"))
        data = [command[number + 1].split(os.pathsep)[1] for number, part in enumerate(command) if part == "--add-data"]
        self.assertIn("mediaflo/assets", data)
        self.assertIn("mediaflo/vendor/ffprobe/windows-x86_64", data)
        self.assertNotIn("mediaflo/vendor/ffprobe/linux-x86_64", data)
        self.assertIn("--windowed", command)
        self.assertEqual(command[-1], str(ROOT / "packaging" / "windows" / "launch.py"))

    def test_the_installer_keeps_one_app_id_and_installs_without_administrator_rights(self):
        script = (ROOT / "packaging" / "windows" / "MediaFlo.iss").read_text(encoding="utf-8")
        self.assertIn("AppId={{9682E915-DD5C-45CB-B891-B63EAE677B27}", script)
        self.assertIn("PrivilegesRequired=lowest", script)
        self.assertIn('AppUserModelID: "MediaFlo.MediaFlo"', script)
        self.assertIn('SetCurrentProcessExplicitAppUserModelID("MediaFlo.MediaFlo")', (ROOT / "mediaflo" / "__main__.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

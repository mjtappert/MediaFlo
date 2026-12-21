from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import configparser
import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QLibraryInfo
from PySide6.QtWidgets import QApplication

from mediaflo.quick import qml_errors

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("linux_build", ROOT / "packaging" / "linux" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
spec = importlib.util.spec_from_file_location("qml_modules", ROOT / "packaging" / "qml_modules.py")
qml_modules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qml_modules)


class LinuxBuildTests(unittest.TestCase):
    """The parts of the Linux build that need neither PyInstaller nor appimagetool; the build itself runs in the Linux
    packages workflow."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_spec_bundles_what_mediaflo_reads_beside_its_code_but_not_other_systems_ffmpeg(self):
        data = [target for _, target in build.bundled_data()]
        self.assertIn("mediaflo/assets", data)
        self.assertIn(".", data)
        self.assertFalse([target for target in data if target.endswith(("windows-x86_64", "macos-arm64"))])
        text = build.pyinstaller_spec()
        compile(text, "MediaFlo.spec", "exec")
        self.assertIn('name="MediaFlo"', text)
        self.assertIn('name="mediaflo-cli"', text)
        self.assertIn('copy_metadata("keyring")', text)
        self.assertIn(f"hookspath=[{str(ROOT / 'packaging' / 'pyinstaller_hooks')!r}]", text)

    def test_only_the_qml_modules_mediaflo_uses_are_bundled(self):
        qml = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.QmlImportsPath))
        modules = {".".join(path.parent.relative_to(qml).parts) for path in qml_modules.needed_modules(qml)}
        self.assertLessEqual({"QtQuick.Controls.Fusion", "QtQuick.Controls.Basic", "QtQuick.Layouts", "Qt.labs.qmlmodels"}, modules)
        self.assertFalse({name for name in modules if name.startswith(("QtWebEngine", "QtQuick3D", "QtQuick.Controls.Material"))})

    def test_the_smoke_test_reports_qml_that_cannot_find_its_modules(self):
        self.assertEqual(qml_errors(), [])
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "Broken.qml").write_text("import QtQuick\nimport MediaFloMissingModule\nItem {}\n", encoding="utf-8")
            errors = qml_errors(folder)
        self.assertTrue(errors)
        self.assertIn("MediaFloMissingModule", errors[0])

    def test_ffmpeg_is_copied_with_its_library_links(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "MediaFlo"
            build.copy_ffmpeg(app)
            lib = app / "_internal" / "mediaflo" / "vendor" / "ffprobe" / "linux-x86_64" / "lib"
            self.assertTrue((lib.parent / "bin" / "ffprobe").is_file())
            links = [path for path in lib.iterdir() if path.is_symlink()]
            self.assertTrue(links)
            self.assertTrue(all(path.resolve().parent == lib.resolve() for path in links))

    def test_the_menu_entry_is_valid_and_named_like_the_windows(self):
        entry = configparser.ConfigParser(interpolation=None)
        entry.optionxform = str
        entry.read_string(build.desktop_entry("mediaflo"))
        section = entry["Desktop Entry"]
        self.assertEqual((section["Exec"], section["Icon"], section["StartupWMClass"]), ("mediaflo", "mediaflo", "MediaFlo"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "MediaFlo.desktop"
            path.write_text(build.desktop_entry("mediaflo"), encoding="utf-8")
            try:
                result = subprocess.run(["desktop-file-validate", str(path)], capture_output=True, text=True)
            except FileNotFoundError:
                return
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_appimage_starts_the_command_line_with_cli_or_through_a_mediaflo_cli_link(self):
        with tempfile.TemporaryDirectory() as folder:
            appdir = Path(folder)
            programs = appdir / "usr" / build.INSTALL_DIR
            programs.mkdir(parents=True)
            for name in ("MediaFlo", "mediaflo-cli"):
                build.write(programs / name, f'#!/bin/sh\necho {name} "$@"\n', 0o755)
            build.write(appdir / "AppRun", build.app_run(), 0o755)
            run = lambda *arguments, argv0="": subprocess.run([str(appdir / "AppRun"), *arguments], capture_output=True, text=True,
                                                              env=dict(os.environ, ARGV0=argv0)).stdout.strip()
            self.assertEqual(run("--smoke-test", "report.json"), "MediaFlo --smoke-test report.json")
            self.assertEqual(run("--cli", "--version"), "mediaflo-cli --version")
            self.assertEqual(run("--version", argv0="/home/me/bin/mediaflo-cli"), "mediaflo-cli --version")

    def test_the_package_describes_itself_for_apt(self):
        control = build.control_file("9.9.9", 123456)
        fields = dict(line.split(": ", 1) for line in control.splitlines() if ": " in line and not line.startswith(" "))
        self.assertEqual((fields["Package"], fields["Version"], fields["Architecture"]), ("mediaflo", "9.9.9", "amd64"))
        self.assertEqual(fields["Installed-Size"], "123456")
        self.assertIn("libc6 (>= ", fields["Depends"])
        self.assertTrue(control.endswith("\n"))
        description = control.split("Description: ", 1)[1].splitlines()[1:]
        self.assertTrue(description and all(line.startswith(" ") for line in description))
        self.assertIn("MIT License", build.copyright_file())
        self.assertEqual(build.command_script("MediaFlo"), '#!/bin/sh\nexec /usr/lib/mediaflo/MediaFlo "$@"\n')

    def test_the_rpm_lists_its_files_and_needs_only_shared_libraries(self):
        spec = build.rpm_spec("9.9.9", Path("/build/root"))
        fields = dict(line.split(": ", 1) for line in spec.splitlines() if ": " in line and not line.startswith(("#", "%")))
        self.assertEqual((fields["Name"], fields["Version"], fields["License"], fields["AutoReqProv"]), ("mediaflo", "9.9.9", "MIT", "no"))
        self.assertIn("libc.so.6(GLIBC_", fields["Requires"])
        self.assertIn("cp -a /build/root/. %{buildroot}/", spec)
        for path in ("/usr/lib/mediaflo", "/usr/bin/mediaflo", "/usr/bin/mediaflo-cli", "/usr/share/applications/MediaFlo.desktop"):
            self.assertIn("\n" + path + "\n", spec)
        self.assertIn("%license /usr/share/licenses/mediaflo/LICENSE", spec)

    def test_installed_packages_say_which_kind_they_are(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "app"
            app.mkdir()
            (app / "MediaFlo").write_text("", encoding="utf-8")
            root = Path(folder) / "root"
            build.package_tree(root, app, "rpm")
            self.assertEqual((root / "usr" / build.INSTALL_DIR / "package").read_text(encoding="utf-8"), "rpm\n")
            self.assertTrue(os.access(root / "usr" / "bin" / "mediaflo", os.X_OK))
            self.assertTrue((root / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "mediaflo.svg").is_file())
            # The one-color tray icon, which the Omarchy bar and others draw in their own text color.
            self.assertTrue((root / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "mediaflo-symbolic.svg").is_file())


if __name__ == "__main__":
    unittest.main()

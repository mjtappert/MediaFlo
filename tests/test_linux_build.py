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
spec = importlib.util.spec_from_file_location("qt_prune", ROOT / "packaging" / "qt_prune.py")
qt_prune = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qt_prune)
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

    def test_the_builds_leave_out_the_qt_files_mediaflo_does_not_use(self):
        qt = "/x/PySide6/Qt"
        gone = [f"{qt}/translations/qtbase_ja.qm", f"{qt}/translations/qtdeclarative_pt_BR.qm", f"{qt}/translations/qt_help_ru.qm",
                f"{qt}/plugins/platformthemes/libqgtk3.so", f"{qt}/plugins/platforms/libqeglfs.so", f"{qt}/plugins/platforms/qminimal.dll",
                f"{qt}/plugins/qmltooling/libqmldbg_tcp.so", f"{qt}/plugins/generic/libqevdevtouchplugin.so",
                f"{qt}/plugins/egldeviceintegrations/libqeglfs-kms-integration.so", f"{qt}/plugins/imageformats/qtiff.dll",
                f"{qt}/plugins/imageformats/libqtga.so", "/x/PySide6/opengl32sw.dll", "/x/PySide6/QtCore.pyi"]
        kept = [f"{qt}/translations/qtbase_{code}.qm" for code in ("de", "en", "es", "fr")] + [
            f"{qt}/translations/qt_help_fr.qm", f"{qt}/plugins/platforms/libqxcb.so", f"{qt}/plugins/platforms/qwindows.dll",
            f"{qt}/plugins/platforms/libqoffscreen.so", f"{qt}/plugins/platforms/libqcocoa.dylib", f"{qt}/plugins/platforms/libqwayland.so",
            f"{qt}/plugins/platformthemes/libqxdgdesktopportal.so", f"{qt}/plugins/imageformats/libqjpeg.so",
            f"{qt}/plugins/imageformats/qsvg.dll", f"{qt}/plugins/imageformats/qico.dll", f"{qt}/plugins/imageformats/libqwebp.so",
            f"{qt}/plugins/imageformats/libqgif.so", f"{qt}/plugins/tls/libqopensslbackend.so", f"{qt}/plugins/iconengines/libqsvgicon.so",
            f"{qt}/plugins/networkinformation/libqnetworkmanager.so", f"{qt}/qml/QtQuick/Controls/Basic/Button.qml",
            "/x/wcwidth/_wcwidth_c.pyi", "/x/PySide6/Qt6Core.dll"]
        self.assertEqual([path for path in gone if not qt_prune.unused(path)], [])
        self.assertEqual([path for path in kept if qt_prune.unused(path)], [])
        entries = [(path.rsplit("/", 1)[0], path, "DATA") for path in gone + kept]
        self.assertEqual([entry[1] for entry in qt_prune.prune(entries)], kept)
        # The languages kept are those MediaFlo has a catalog for, English being its source text.
        catalogs = {path.stem for path in (ROOT / "mediaflo" / "assets" / "locale").glob("*.po")}
        self.assertEqual(set(qt_prune.LANGUAGES), catalogs | {"en"})

    def test_every_platforms_spec_prunes_the_same_way(self):
        for name in ("linux", "macos", "windows"):
            path = ROOT / "packaging" / name / "build.py"
            text = path.read_text(encoding="utf-8")
            self.assertIn("from qt_prune import install, prune", text, name)
            self.assertIn("part.binaries, part.datas = prune(part.binaries), prune(part.datas)", text, name)
        text = build.pyinstaller_spec()
        compile(text, "MediaFlo.spec", "exec")
        self.assertLess(text.index("install()"), text.index("Analysis("))
        self.assertIn(str(ROOT / "packaging"), text)

    def test_every_build_brings_the_modules_mediaflo_imports_by_name(self):
        # 1.20.2 and 1.20.3 shipped without requests: it is imported by name, which PyInstaller can't see, so
        # metadata lookups, update checks, and plugins that use it failed with "No module named 'requests'".
        import ast
        import re
        from mediaflo import lazy
        self.assertIn("requests", lazy.NAMES)
        with self.assertRaises(ValueError):
            lazy.module("something_not_listed")
        found = set()
        for path in (ROOT / "mediaflo").glob("*.py"):
            found |= set(re.findall(r'lazy\.(?:module|preload)\("([^"]+)"', path.read_text(encoding="utf-8")))
        self.assertTrue(found and found <= set(lazy.NAMES), found)
        for name in ("linux", "macos", "windows"):
            text = (ROOT / "packaging" / name / "build.py").read_text(encoding="utf-8")
            self.assertIn("*{list(LAZY_MODULES)!r}", text, name)
            self.assertIn('collect_submodules("requests")', text, name)
        self.assertEqual(build.LAZY_MODULES, lazy.NAMES)
        self.assertIn("'requests'", build.pyinstaller_spec())

    def test_the_smoke_test_fails_when_a_module_imported_by_name_is_missing(self):
        import importlib
        import json
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "smoke.json"
            # A Python that can't import requests, as the 1.20.2 builds were.
            script = ("import builtins, importlib, sys\n"
                      "real = importlib.import_module\n"
                      "def blocked(name, *args, **kwargs):\n"
                      "    if name == 'requests': raise ModuleNotFoundError(\"No module named 'requests'\")\n"
                      "    return real(name, *args, **kwargs)\n"
                      "importlib.import_module = blocked\n"
                      f"sys.argv = ['mediaflo', '--smoke-test', {str(report)!r}]\n"
                      "from mediaflo.__main__ import main\n"
                      "sys.exit(main())\n")
            result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=120,
                                    env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
            self.assertEqual(result.returncode, 1, result.stderr[-2000:])
            found = json.loads(report.read_text(encoding="utf-8"))
            self.assertIsNone(found["lazy_modules"]["requests"])
            self.assertIn("requests", found["lazy_errors"]["requests"])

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

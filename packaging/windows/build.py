"""Builds MediaFlo for Windows: MediaFlo.exe, the console mediaflo-cli.exe, and the files they share with PyInstaller,
then MediaFlo-<version>-Setup.exe with Inno Setup. On Windows, with MediaFlo's requirements and PyInstaller installed, run from anywhere:

    python packaging/windows/build.py

Each step is checked: the exe is started in smoke-test mode, and the installer is installed silently into a temporary
folder, started the same way, and uninstalled. The icon and the version shown in the exe's Properties are made from
mediaflo/assets/mediaflo.svg and mediaflo/__init__.py, so neither is kept twice in the repository.
"""

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def lazy_modules():
    """The modules MediaFlo imports by name the first time they are used (mediaflo/lazy.py NAMES), which PyInstaller
    can't find on its own; read from the source so the build and the app can't disagree."""
    import ast
    tree = ast.parse((ROOT / "mediaflo" / "lazy.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(target, "id", "") == "NAMES" for target in node.targets):
            return tuple(ast.literal_eval(node.value))
    raise SystemExit("mediaflo/lazy.py has no NAMES")


LAZY_MODULES = lazy_modules()
HERE = Path(__file__).resolve().parent
BUILD = ROOT / "build" / "windows"
DIST = ROOT / "dist"
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def app_version():
    text = (ROOT / "mediaflo" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"$', text, re.M).group(1)


def render(svg, size):
    """The SVG drawn as a square image of `size` pixels, with a transparent background."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    _app = QGuiApplication.instance() or QGuiApplication([])
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(svg)).render(painter)
    painter.end()
    return image


def png_bytes(image):
    from PySide6.QtCore import QBuffer, QIODevice
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def bitmap_bytes(image):
    """An icon image as Windows expects it below 256 pixels: a 32-bit bitmap with alpha, rows from the bottom up,
    under a header that counts the height twice for the 1-bit mask that follows. The mask is left clear, since the
    alpha already says what shows."""
    size = image.width()
    # Format_ARGB32 keeps each pixel as B, G, R, A bytes in memory, which is the bitmap's own order.
    rows = [bytes(image.constScanLine(row))[:size * 4] for row in range(size)]
    mask_row = b"\0" * ((size + 31) // 32 * 4)
    pixels = b"".join(reversed(rows))
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels) + len(mask_row) * size, 0, 0, 0, 0)
    return header + pixels + mask_row * size


def make_icon(svg, target):
    """Write a Windows .ico with the SVG drawn at each size in ICON_SIZES. The 256-pixel image is stored as PNG and the
    smaller ones as bitmaps: Explorer, shortcuts, and the taskbar show those, and some of them show nothing for a
    small PNG."""
    images = [png_bytes(image) if size == 256 else bitmap_bytes(image)
              for size, image in ((size, render(svg, size)) for size in ICON_SIZES)]
    offset = 6 + 16 * len(images)
    entries, data = b"", b""
    for size, image in zip(ICON_SIZES, images):
        # Width and height are one byte each; 0 means 256.
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset + len(data))
        data += image
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(struct.pack("<HHH", 0, 1, len(images)) + entries + data)
    return target


def version_numbers(version):
    numbers = [int(number) for number in re.findall(r"\d+", version)[:4]]
    return tuple(numbers + [0] * (4 - len(numbers)))


def version_file(version, target, name="MediaFlo.exe"):
    """The version details PyInstaller writes into the exe, shown under Properties → Details."""
    numbers = version_numbers(version)
    strings = {"CompanyName": "MediaFlo", "FileDescription": "MediaFlo", "FileVersion": version, "InternalName": "MediaFlo",
               "LegalCopyright": "MediaFlo contributors", "OriginalFilename": name, "ProductName": "MediaFlo",
               "ProductVersion": version}
    table = ",\n".join(f"          StringStruct({key!r}, {value!r})" for key, value in strings.items())
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0,
                    date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
{table}
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")
    return target


def bundled_data():
    """(source, folder in the bundle) for the files MediaFlo finds beside its own code. Only the Windows FFmpeg is included."""
    package = ROOT / "mediaflo"
    vendor = package / "vendor" / "ffprobe"
    return [(package / "assets", "mediaflo/assets"), (package / "CHANGELOG.md", "mediaflo"), (ROOT / "LICENSE", "."),
            (vendor / "windows-x86_64", "mediaflo/vendor/ffprobe/windows-x86_64"),
            (vendor / "GPL-3.0.txt", "mediaflo/vendor/ffprobe"), (vendor / "README.md", "mediaflo/vendor/ffprobe")]


def pyinstaller_spec(icon, versions, cli_versions):
    """A PyInstaller spec for one folder holding the windowed MediaFlo.exe and the console mediaflo-cli.exe, which share
    the _internal folder with Python, Qt, and MediaFlo, so the command line adds little to the installer."""
    data = [(str(source), target) for source, target in bundled_data()]
    return f"""# Made by packaging/windows/build.py; changes here are lost on the next build.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

# Leaves out the Qt plugins, translations, and files MediaFlo does not use (see packaging/qt_prune.py).
import sys
sys.path.insert(0, {str(HERE.parent)!r})
from qt_prune import install, prune
install()

# keyring finds its Windows Credential Manager backend through its package metadata.
# The spellchecker's word lists, used to clean up subtitles, are data files beside its code. _wmi lets Python's
# platform module read the Windows version without running cmd /c ver.
common = dict(pathex=[{str(ROOT)!r}], datas={data!r} + copy_metadata("keyring") + collect_data_files("spellchecker"),
              hiddenimports=collect_submodules("keyring.backends") + collect_submodules("paramiko") + ["spellchecker", "_wmi", "sqlite3", *{list(LAZY_MODULES)!r}, *collect_submodules("requests"), "certifi"], excludes=["tkinter"],
              # Bundles only the QML modules MediaFlo uses.
              hookspath=[{str(HERE.parent / "pyinstaller_hooks")!r}])
app = Analysis([{str(HERE / "launch.py")!r}], **common)
cli = Analysis([{str(HERE / "cli.py")!r}], **common)
for part in (app, cli):
    part.binaries, part.datas = prune(part.binaries), prune(part.datas)
app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="MediaFlo", icon={str(icon)!r},
              version={str(versions)!r}, console=False, upx=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="mediaflo-cli", icon={str(icon)!r},
              version={str(cli_versions)!r}, console=True, upx=False)
COLLECT(app_exe, app.binaries, app.datas, cli_exe, cli.binaries, cli.datas, name="MediaFlo", upx=False)
"""


def pyinstaller_command(spec):
    return [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(DIST),
            "--workpath", str(BUILD / "pyinstaller"), str(spec)]


def check_cli(exe, version):
    """Run mediaflo-cli.exe and check it prints MediaFlo's version."""
    output = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=120).stdout.strip().splitlines()[0]
    print(f"{exe.name} --version: {output}")
    if output != f"MediaFlo {version}":
        raise SystemExit(f"{exe} did not report MediaFlo {version}.")


def smoke_test(exe):
    """Start a built MediaFlo.exe in smoke-test mode and return what it found; raises if it did not work."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.json"
        result = subprocess.run([str(exe), "--smoke-test", str(report)], timeout=180)
        found = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    print(f"Smoke test of {exe}: {json.dumps(found)}")
    if result.returncode or not found.get("frozen"):
        raise SystemExit(f"{exe} did not start correctly (exit code {result.returncode}).")
    # keyring's Windows Credential Manager backend is WinVaultKeyring.
    if found.get("keyring") != "WinVaultKeyring":
        raise SystemExit(f"{exe} could not reach Windows Credential Manager: {found.get('keyring')}")
    return found


def check_shell_icon(path):
    """Ask Windows for the icon Explorer shows for `path`, and fail if it is blank."""
    script = ("Add-Type -AssemblyName System.Drawing; "
              f"$bitmap = [System.Drawing.Icon]::ExtractAssociatedIcon('{path}').ToBitmap(); $drawn = 0; "
              "for ($x = 0; $x -lt $bitmap.Width; $x++) { for ($y = 0; $y -lt $bitmap.Height; $y++) { "
              "if ($bitmap.GetPixel($x, $y).A -gt 0) { $drawn++ } } }; "
              "Write-Output \"$drawn $($bitmap.Width * $bitmap.Height)\"")
    output = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, check=True).stdout
    drawn, total = map(int, output.split())
    print(f"Explorer's icon for {Path(path).name}: {drawn} of {total} pixels drawn")
    if drawn < total // 4:
        raise SystemExit(f"Explorer shows a blank icon for {path}.")


def find_iscc():
    found = shutil.which("iscc")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")):
        for candidate in (Path(base) / "Inno Setup 6" / "ISCC.exe", Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe"):
            if base and candidate.is_file():
                return str(candidate)
    raise SystemExit("Inno Setup 6 was not found. Install it from jrsoftware.org, or run with --no-installer.")


def build_installer(version, icon):
    subprocess.run([find_iscc(), f"/DAppVersion={version}", f"/DSourceDir={DIST / 'MediaFlo'}", f"/DOutputDir={DIST}",
                    f"/DIconFile={icon}", str(HERE / "MediaFlo.iss")], check=True)
    return DIST / f"MediaFlo-{version}-Setup.exe"


def check_installer(setup, version):
    """Install silently into a temporary folder, start the installed copy, check its Start menu entry, and uninstall."""
    target = Path(tempfile.mkdtemp(prefix="MediaFlo install "))
    subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/DIR={target}"],
                   check=True, timeout=600)
    try:
        smoke_test(target / "MediaFlo.exe")
        check_cli(target / "mediaflo-cli.exe", version)
        shortcut = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "MediaFlo.lnk"
        if not shortcut.is_file():
            raise SystemExit(f"The installer did not add {shortcut}.")
        check_shell_icon(shortcut)
    finally:
        uninstaller = target / "unins000.exe"
        if uninstaller.is_file():
            subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=600)
            # The uninstaller finishes in a copy of itself, so give it a moment to remove the folder.
            for _ in range(60):
                if not (target / "MediaFlo.exe").exists():
                    break
                time.sleep(1)
    if (target / "MediaFlo.exe").exists():
        raise SystemExit("Uninstalling did not remove MediaFlo.exe.")
    print(f"{setup.name} installs, starts, and uninstalls.")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-installer", action="store_true", help="build and check MediaFlo.exe only")
    arguments = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("The Windows build runs on Windows.")
    version = app_version()
    icon = make_icon(ROOT / "mediaflo" / "assets" / "mediaflo.svg", BUILD / "MediaFlo.ico")
    versions = version_file(version, BUILD / "version.txt")
    cli_versions = version_file(version, BUILD / "cli-version.txt", "mediaflo-cli.exe")
    spec = BUILD / "MediaFlo.spec"
    spec.write_text(pyinstaller_spec(icon, versions, cli_versions), encoding="utf-8")
    subprocess.run(pyinstaller_command(spec), check=True)
    exe = DIST / "MediaFlo" / "MediaFlo.exe"
    check_shell_icon(exe)
    smoke_test(exe)
    check_cli(DIST / "MediaFlo" / "mediaflo-cli.exe", version)
    if not arguments.no_installer:
        setup = build_installer(version, icon)
        check_shell_icon(setup)
        check_installer(setup, version)


if __name__ == "__main__":
    main()

"""Builds MediaFlo for Apple Silicon Macs: MediaFlo.app, with the console mediaflo-cli inside it, and
MediaFlo-<version>-macOS.dmg. On a Mac, after packaging/macos/build_ffmpeg.sh and with MediaFlo's requirements and
PyInstaller installed, run from anywhere:

    python packaging/macos/build.py

The app is signed ad hoc, which Apple Silicon requires to run it, but not with an Apple Developer certificate, so the
first time it is opened macOS asks to confirm it. Each step is checked: the app is started in smoke-test mode, which
must find the bundled FFmpeg and the macOS Keychain, mediaflo-cli must report the version, and the disk image must
hold the app.
"""

import importlib.util
import json
import os
import shutil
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
LAUNCHERS = HERE.parent / "windows"
HOOKS = HERE.parent / "pyinstaller_hooks"
BUILD = ROOT / "build" / "macos"
DIST = ROOT / "dist"
FFMPEG = ROOT / "mediaflo" / "vendor" / "ffprobe" / "macos-arm64"
ICON_SIZES = (16, 32, 128, 256, 512)


def windows_build():
    """The Windows build script, for the version and the icon drawing it already has."""
    spec = importlib.util.spec_from_file_location("windows_build", LAUNCHERS / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_icon(svg, target):
    """An .icns drawn from the SVG at every size macOS uses, the larger ones twice as dense for Retina screens."""
    render = windows_build().render
    iconset = target.with_suffix(".iconset")
    shutil.rmtree(iconset, ignore_errors=True)
    iconset.mkdir(parents=True)
    for size in ICON_SIZES:
        render(svg, size).save(str(iconset / f"icon_{size}x{size}.png"))
        render(svg, size * 2).save(str(iconset / f"icon_{size}x{size}@2x.png"))
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(target)], check=True)
    return target


def bundled_data():
    package = ROOT / "mediaflo"
    vendor = package / "vendor" / "ffprobe"
    return [(package / "assets", "mediaflo/assets"), (package / "CHANGELOG.md", "mediaflo"), (ROOT / "LICENSE", "."),
            (FFMPEG, "mediaflo/vendor/ffprobe/macos-arm64"), (vendor / "GPL-3.0.txt", "mediaflo/vendor/ffprobe"),
            (vendor / "README.md", "mediaflo/vendor/ffprobe")]


def pyinstaller_spec(icon, version):
    """One app holding the windowed MediaFlo and the console mediaflo-cli, which share Python, Qt, and MediaFlo."""
    data = [(str(source), target) for source, target in bundled_data()]
    plist = {"CFBundleShortVersionString": version, "CFBundleVersion": version, "NSHighResolutionCapable": True,
             "LSMinimumSystemVersion": "12.0", "NSHumanReadableCopyright": "Copyright (c) 2026 Marc J Tappert. MIT License."}
    return f"""# Made by packaging/macos/build.py; changes here are lost on the next build.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

# Leaves out the Qt plugins, translations, and files MediaFlo does not use (see packaging/qt_prune.py).
import sys
sys.path.insert(0, {str(HOOKS.parent)!r})
from qt_prune import install, prune
install()

# The spellchecker's word lists, used to clean up subtitles, are data files beside its code.
common = dict(pathex=[{str(ROOT)!r}], datas={data!r} + copy_metadata("keyring") + collect_data_files("spellchecker"),
              hiddenimports=collect_submodules("keyring.backends") + collect_submodules("paramiko") + ["spellchecker", "sqlite3", *{list(LAZY_MODULES)!r}, *collect_submodules("requests"), "certifi"], excludes=["tkinter"],
              # Bundles only the QML modules MediaFlo uses.
              hookspath=[{str(HOOKS)!r}])
app = Analysis([{str(LAUNCHERS / "launch.py")!r}], **common)
cli = Analysis([{str(LAUNCHERS / "cli.py")!r}], **common)
for part in (app, cli):
    part.binaries, part.datas = prune(part.binaries), prune(part.datas)
app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="MediaFlo", icon={str(icon)!r}, console=False,
              target_arch="arm64", upx=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="mediaflo-cli", console=True,
              target_arch="arm64", upx=False)
folder = COLLECT(app_exe, app.binaries, app.datas, cli_exe, cli.binaries, cli.datas, name="MediaFlo", upx=False)
BUNDLE(folder, name="MediaFlo.app", icon={str(icon)!r}, bundle_identifier="io.github.mjtappert.mediaflo", info_plist={plist!r})
"""


def smoke_test(app, version):
    """Start the built app in smoke-test mode and run mediaflo-cli; raises if either did not work."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.json"
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run([str(app / "Contents" / "MacOS" / "MediaFlo"), "--smoke-test", str(report)], env=environment, timeout=180)
        found = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    print(f"Smoke test of {app.name}: {json.dumps(found)}")
    if result.returncode or not found.get("frozen"):
        raise SystemExit(f"{app} did not start correctly (exit code {result.returncode}).")
    for tool in ("ffprobe", "ffmpeg"):
        if "MediaFlo.app" not in (found.get(tool) or ""):
            raise SystemExit(f"{app} did not run its own {tool}: {found.get(tool)}")
    # keyring's macOS Keychain backend is keyring.backends.macOS.Keyring.
    if found.get("keyring") != "Keyring":
        raise SystemExit(f"{app} could not reach the macOS Keychain: {found.get('keyring')}")
    output = subprocess.run([str(app / "Contents" / "MacOS" / "mediaflo-cli"), "--version"], capture_output=True, text=True, timeout=120).stdout.strip().splitlines()[0]
    print(f"mediaflo-cli --version: {output}")
    if output != f"MediaFlo {version}":
        raise SystemExit(f"mediaflo-cli did not report MediaFlo {version}.")


def make_disk_image(app, version):
    """MediaFlo-<version>-macOS.dmg, holding the app beside a link to Applications to drag it onto."""
    staging = BUILD / "dmg"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    subprocess.run(["ditto", str(app), str(staging / app.name)], check=True)
    (staging / "Applications").symlink_to("/Applications")
    image = DIST / f"MediaFlo-{version}-macOS.dmg"
    image.unlink(missing_ok=True)
    # On GitHub's Macs hdiutil sometimes fails with "Resource busy" while Spotlight or XProtect still holds the new app;
    # it works a few seconds later.
    for attempt in range(5):
        made = subprocess.run(["hdiutil", "create", "-volname", "MediaFlo", "-srcfolder", str(staging), "-ov", "-format", "UDZO", str(image)])
        if made.returncode == 0:
            break
        if attempt == 4:
            raise subprocess.CalledProcessError(made.returncode, made.args)
        time.sleep(5 * (attempt + 1))
    with tempfile.TemporaryDirectory() as mount:
        subprocess.run(["hdiutil", "attach", str(image), "-nobrowse", "-readonly", "-mountpoint", mount], check=True, stdout=subprocess.DEVNULL)
        try:
            if not (Path(mount) / "MediaFlo.app" / "Contents" / "MacOS" / "mediaflo-cli").is_file():
                raise SystemExit(f"{image.name} does not hold MediaFlo.app with mediaflo-cli.")
        finally:
            subprocess.run(["hdiutil", "detach", mount], check=True, stdout=subprocess.DEVNULL)
    print(f"Built {image} ({image.stat().st_size // 1_000_000} MB)")
    return image


def main():
    if sys.platform != "darwin":
        raise SystemExit("The macOS build runs on macOS.")
    if not (FFMPEG / "bin" / "ffprobe").is_file():
        raise SystemExit(f"Build FFmpeg first: sh {HERE / 'build_ffmpeg.sh'}")
    version = windows_build().app_version()
    BUILD.mkdir(parents=True, exist_ok=True)
    icon = make_icon(ROOT / "mediaflo" / "assets" / "mediaflo.svg", BUILD / "MediaFlo.icns")
    spec = BUILD / "MediaFlo.spec"
    spec.write_text(pyinstaller_spec(icon, version), encoding="utf-8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(DIST),
                    "--workpath", str(BUILD / "pyinstaller"), str(spec)], check=True)
    app = DIST / "MediaFlo.app"
    # Apple Silicon only runs signed code; an ad-hoc signature over the whole app, after PyInstaller has finished.
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)
    smoke_test(app, version)
    make_disk_image(app, version)


if __name__ == "__main__":
    main()

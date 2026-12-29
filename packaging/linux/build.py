"""Builds MediaFlo for x86-64 Linux: MediaFlo and the console mediaflo-cli with the files they share, made with
PyInstaller, then MediaFlo-<version>-x86_64.AppImage, MediaFlo-<version>-amd64.deb, and MediaFlo-<version>-x86_64.rpm
from them. On Linux, with MediaFlo's requirements and PyInstaller installed, appimagetool on PATH or given with
--appimagetool, and dpkg-deb and rpmbuild installed, run:

    python packaging/linux/build.py

Build on the oldest distribution the packages should run on, since they need its version of glibc or newer; the
Linux packages workflow uses Ubuntu 22.04. Each step is checked: the app is started in smoke-test mode, which must
find the bundled FFmpeg, the spelling dictionaries, and, when a session bus is running, the Secret Service keyring;
mediaflo-cli must report the version; and the AppImage and the unpacked .deb and .rpm are started the same way.
"""

import argparse
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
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
BUILD = ROOT / "build" / "linux"
DIST = ROOT / "dist"
FFMPEG = ROOT / "mediaflo" / "vendor" / "ffprobe" / "linux-x86_64"
# Where the app goes in the .deb, and inside the AppImage under usr/.
INSTALL_DIR = "lib/mediaflo"
SUMMARY = "Review, rename, and tag your movie and TV files"
DESCRIPTION = """MediaFlo renames and tags MP4, M4V, and MKV movies and TV episodes, with titles and artwork from TMDB,
TheTVDB, or TVmaze. It shows every change before anything is written, keeps subtitles with their videos, and can undo
what it did."""


def windows_build():
    """The Windows build script, for the version and the icon drawing it already has."""
    spec = importlib.util.spec_from_file_location("windows_build", LAUNCHERS / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bundled_data():
    """(source, folder in the bundle) for the files MediaFlo finds beside its own code. FFmpeg is copied in afterwards
    by copy_ffmpeg, since PyInstaller would turn its library links into three copies of each library."""
    package = ROOT / "mediaflo"
    vendor = package / "vendor" / "ffprobe"
    return [(package / "assets", "mediaflo/assets"), (package / "CHANGELOG.md", "mediaflo"), (ROOT / "LICENSE", "."),
            (vendor / "GPL-3.0.txt", "mediaflo/vendor/ffprobe"), (vendor / "README.md", "mediaflo/vendor/ffprobe")]


def pyinstaller_spec():
    """One folder holding MediaFlo and mediaflo-cli, which share Python, Qt, and MediaFlo."""
    data = [(str(source), target) for source, target in bundled_data()]
    return f"""# Made by packaging/linux/build.py; changes here are lost on the next build.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

# Leaves out the Qt plugins, translations, and files MediaFlo does not use (see packaging/qt_prune.py).
import sys
sys.path.insert(0, {str(HOOKS.parent)!r})
from qt_prune import install, prune
install()

# keyring finds its Secret Service and KWallet backends through its package metadata.
# The spellchecker's word lists, used to clean up subtitles, are data files beside its code.
common = dict(pathex=[{str(ROOT)!r}], datas={data!r} + copy_metadata("keyring") + collect_data_files("spellchecker"),
              hiddenimports=collect_submodules("keyring.backends") + collect_submodules("paramiko") + ["spellchecker", "sqlite3", *{list(LAZY_MODULES)!r}, *collect_submodules("requests"), "certifi"], excludes=["tkinter"],
              # Bundles only the QML modules MediaFlo uses.
              hookspath=[{str(HOOKS)!r}])
app = Analysis([{str(LAUNCHERS / "launch.py")!r}], **common)
cli = Analysis([{str(LAUNCHERS / "cli.py")!r}], **common)
for part in (app, cli):
    part.binaries, part.datas = prune(part.binaries), prune(part.datas)
app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="MediaFlo", console=False, upx=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="mediaflo-cli", console=True, upx=False)
COLLECT(app_exe, app.binaries, app.datas, cli_exe, cli.binaries, cli.datas, name="MediaFlo", upx=False)
"""


def copy_ffmpeg(app):
    """Put the Linux FFmpeg where MediaFlo looks for it, keeping the links between its library names."""
    target = app / "_internal" / "mediaflo" / "vendor" / "ffprobe" / FFMPEG.name
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(FFMPEG, target, symlinks=True)


def desktop_entry(exec_name):
    """The menu entry. It is named MediaFlo.desktop, like the one install_linux.py writes, and MediaFlo gives its
    windows that name, so desktops show its icon on them."""
    return f"""[Desktop Entry]
Type=Application
Name=MediaFlo
Comment={SUMMARY}
Exec={exec_name}
Icon=mediaflo
Terminal=false
Categories=AudioVideo;Video;
StartupNotify=true
StartupWMClass=MediaFlo
"""


def app_run():
    """The AppImage's entry point: MediaFlo, or mediaflo-cli when called with --cli or through a link named
    mediaflo-cli."""
    return f"""#!/bin/sh
# Made by packaging/linux/build.py.
here="$(dirname "$(readlink -f "$0")")"
case "${{ARGV0##*/}}" in
  mediaflo-cli*) exec "$here/usr/{INSTALL_DIR}/mediaflo-cli" "$@" ;;
esac
if [ "$1" = "--cli" ]; then
  shift
  exec "$here/usr/{INSTALL_DIR}/mediaflo-cli" "$@"
fi
exec "$here/usr/{INSTALL_DIR}/MediaFlo" "$@"
"""


def command_script(program):
    return f'#!/bin/sh\nexec /usr/{INSTALL_DIR}/{program} "$@"\n'


def glibc_version():
    """The glibc the app was built against, which it needs at least."""
    name, version = platform.libc_ver()
    return version if name == "glibc" and version else "2.35"


def control_file(version, installed_kb):
    description = "\n".join(" " + (line or ".") for line in DESCRIPTION.splitlines())
    return f"""Package: mediaflo
Version: {version}
Architecture: amd64
Maintainer: Marc J Tappert <mtappert@citadelmail.com>
Installed-Size: {installed_kb}
Depends: libc6 (>= {glibc_version()}), libegl1, libgl1, libopengl0, libfontconfig1, libxkbcommon0, libdbus-1-3
Recommends: mkvtoolnix
Section: video
Priority: optional
Homepage: https://github.com/mjtappert/MediaFlo
Description: {SUMMARY}
{description}
"""


def copyright_file():
    return ("MediaFlo\nhttps://github.com/mjtappert/MediaFlo\n\n"
            + (ROOT / "LICENSE").read_text(encoding="utf-8")
            + f"\nThe MIT License covers MediaFlo's own code. FFprobe and FFmpeg, in /usr/{INSTALL_DIR}/_internal/mediaflo/vendor/ffprobe,"
            "\nare under the GNU LGPL; see the README.md there. The Python libraries bundled with MediaFlo, such as"
            "\nQt for Python (PySide6), keep their own licenses.\n")


def add_icons(root):
    """MediaFlo's icon in the hicolor theme under `root`: the SVG, PNGs for menus that do not draw SVGs, and the
    one-color icon for trays that draw symbolic icons in their own text color."""
    svg = ROOT / "mediaflo" / "assets" / "mediaflo.svg"
    icons = root / "share" / "icons" / "hicolor"
    (icons / "scalable" / "apps").mkdir(parents=True, exist_ok=True)
    shutil.copy2(svg, icons / "scalable" / "apps" / "mediaflo.svg")
    shutil.copy2(ROOT / "mediaflo" / "assets" / "mediaflo-symbolic.svg", icons / "scalable" / "apps" / "mediaflo-symbolic.svg")
    render = windows_build().render
    for size in (48, 128, 256):
        folder = icons / f"{size}x{size}" / "apps"
        folder.mkdir(parents=True, exist_ok=True)
        render(svg, size).save(str(folder / "mediaflo.png"))


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def build_appimage(app, version, appimagetool):
    appdir = BUILD / "AppDir"
    shutil.rmtree(appdir, ignore_errors=True)
    shutil.copytree(app, appdir / "usr" / INSTALL_DIR, symlinks=True)
    add_icons(appdir / "usr")
    write(appdir / "AppRun", app_run(), 0o755)
    write(appdir / "MediaFlo.desktop", desktop_entry("MediaFlo"))
    shutil.copy2(ROOT / "mediaflo" / "assets" / "mediaflo.svg", appdir / "mediaflo.svg")
    shutil.copy2(appdir / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "mediaflo.png", appdir / ".DirIcon")
    image = DIST / f"MediaFlo-{version}-x86_64.AppImage"
    image.unlink(missing_ok=True)
    # appimagetool is itself an AppImage; extracting it to run avoids needing FUSE on the build machine.
    environment = dict(os.environ, ARCH="x86_64", APPIMAGE_EXTRACT_AND_RUN="1")
    subprocess.run([appimagetool, "--no-appstream", str(appdir), str(image)], check=True, env=environment)
    print(f"Built {image} ({image.stat().st_size // 1_000_000} MB)")
    return image


def package_tree(root, app, kind):
    """The files a .deb or .rpm installs, under `root`: the app in /usr/lib/mediaflo, the mediaflo and mediaflo-cli
    commands, the menu entry, and the icons. A file named `package` beside the app says which kind of package it came
    in, so updates download the same kind."""
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(app, root / "usr" / INSTALL_DIR, symlinks=True)
    write(root / "usr" / INSTALL_DIR / "package", kind + "\n")
    add_icons(root / "usr")
    write(root / "usr" / "bin" / "mediaflo", command_script("MediaFlo"), 0o755)
    write(root / "usr" / "bin" / "mediaflo-cli", command_script("mediaflo-cli"), 0o755)
    write(root / "usr" / "share" / "applications" / "MediaFlo.desktop", desktop_entry("mediaflo"))


def build_deb(app, version):
    root = BUILD / "deb"
    package_tree(root, app, "deb")
    write(root / "usr" / "share" / "doc" / "mediaflo" / "copyright", copyright_file())
    installed = sum(path.lstat().st_size for path in root.rglob("*") if not path.is_dir()) // 1024
    write(root / "DEBIAN" / "control", control_file(version, installed))
    package = DIST / f"MediaFlo-{version}-amd64.deb"
    package.unlink(missing_ok=True)
    # xz rather than dpkg's newer default, zstd, which older Debian releases cannot unpack.
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(root), str(package)], check=True)
    print(f"Built {package} ({package.stat().st_size // 1_000_000} MB)")
    return package


def rpm_spec(version, root):
    """An rpmbuild spec that packages the files already laid out under `root`. Dependencies are listed by hand, as
    the system libraries Qt needs that PyInstaller leaves out, such as OpenGL's, since rpmbuild would otherwise list every library bundled
    with MediaFlo as something it needs and provides. Stripping and byte-compiling are turned off, as PyInstaller's
    files are already finished."""
    description = DESCRIPTION.replace("\n", " ")
    return f"""# Made by packaging/linux/build.py; changes here are lost on the next build.
%global debug_package %{{nil}}
%global __os_install_post %{{nil}}
%global _build_id_links none
%global source_date_epoch_from_changelog 0

Name: mediaflo
Version: {version}
Release: 1
Summary: {SUMMARY}
License: MIT
URL: https://github.com/mjtappert/MediaFlo
BuildArch: x86_64
AutoReqProv: no
Requires: libc.so.6(GLIBC_{glibc_version()})(64bit), libEGL.so.1()(64bit), libGL.so.1()(64bit), libOpenGL.so.0()(64bit), libfontconfig.so.1()(64bit), libxkbcommon.so.0()(64bit), libdbus-1.so.3()(64bit)
Recommends: mkvtoolnix

%description
{description}

%install
cp -a {root}/. %{{buildroot}}/

%files
/usr/{INSTALL_DIR}
/usr/bin/mediaflo
/usr/bin/mediaflo-cli
/usr/share/applications/MediaFlo.desktop
/usr/share/icons/hicolor/*/apps/mediaflo.*
/usr/share/icons/hicolor/scalable/apps/mediaflo-symbolic.svg
%license /usr/share/licenses/mediaflo/LICENSE
"""


def build_rpm(app, version):
    root = BUILD / "rpm" / "root"
    package_tree(root, app, "rpm")
    write(root / "usr" / "share" / "licenses" / "mediaflo" / "LICENSE", copyright_file())
    spec = BUILD / "rpm" / "mediaflo.spec"
    write(spec, rpm_spec(version, root))
    output = BUILD / "rpm" / "out"
    shutil.rmtree(output, ignore_errors=True)
    subprocess.run(["rpmbuild", "-bb", "--define", f"_topdir {BUILD / 'rpm' / 'top'}", "--define", f"_rpmdir {output}",
                    str(spec)], check=True)
    package = DIST / f"MediaFlo-{version}-x86_64.rpm"
    shutil.copy2(next(output.rglob("*.rpm")), package)
    print(f"Built {package} ({package.stat().st_size // 1_000_000} MB)")
    return package


def smoke_test(command, label, environment=None):
    """Start MediaFlo in smoke-test mode with `command` and return what it found; raises if it did not work."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.json"
        run_environment = dict(os.environ, QT_QPA_PLATFORM="offscreen", **(environment or {}))
        result = subprocess.run([*command, "--smoke-test", str(report)], env=run_environment, timeout=180)
        found = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    print(f"Smoke test of {label}: {json.dumps(found)}")
    if result.returncode or not found.get("frozen"):
        raise SystemExit(f"{label} did not start correctly (exit code {result.returncode}).")
    for tool in ("ffprobe", "ffmpeg"):
        if f"/mediaflo/vendor/ffprobe/{FFMPEG.name}/" not in (found.get(tool) or ""):
            raise SystemExit(f"{label} did not run its own {tool}: {found.get(tool)}")
    backend = found.get("keyring_backend", "")
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS") and not backend.startswith(("keyring.backends.SecretService", "keyring.backends.kwallet")):
        raise SystemExit(f"{label} could not reach the Secret Service keyring: {backend}")
    return found


def check_cli(command, label, version):
    output = subprocess.run([*command, "--version"], capture_output=True, text=True, timeout=120).stdout.strip().splitlines()[0]
    print(f"{label} --version: {output}")
    if output != f"MediaFlo {version}":
        raise SystemExit(f"{label} did not report MediaFlo {version}.")


def check_appimage(image, version):
    image.chmod(0o755)
    environment = {"APPIMAGE_EXTRACT_AND_RUN": "1"}
    smoke_test([str(image)], image.name, environment)
    check_cli([str(image), "--cli"], f"{image.name} --cli", version)


def check_package(package, version, kind, license_path):
    """Unpack the .deb or .rpm into a temporary folder and start MediaFlo and mediaflo-cli from there."""
    with tempfile.TemporaryDirectory() as folder:
        if kind == "deb":
            subprocess.run(["dpkg-deb", "-x", str(package), folder], check=True)
        else:
            contents = subprocess.run(["rpm2cpio", str(package)], check=True, capture_output=True).stdout
            subprocess.run(["cpio", "-idm", "--quiet"], input=contents, cwd=folder, check=True)
        for path in ("usr/bin/mediaflo", "usr/bin/mediaflo-cli", "usr/share/applications/MediaFlo.desktop",
                     "usr/share/icons/hicolor/scalable/apps/mediaflo.svg", "usr/share/icons/hicolor/scalable/apps/mediaflo-symbolic.svg",
                     license_path):
            if not (Path(folder) / path).is_file():
                raise SystemExit(f"{package.name} has no /{path}.")
        app = Path(folder) / "usr" / INSTALL_DIR
        if (app / "package").read_text(encoding="utf-8").strip() != kind:
            raise SystemExit(f"{package.name} does not say it is a {kind} package.")
        smoke_test([str(app / "MediaFlo")], package.name)
        check_cli([str(app / "mediaflo-cli")], f"{package.name} mediaflo-cli", version)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--appimagetool", default=os.environ.get("APPIMAGETOOL") or shutil.which("appimagetool"),
                        help="the appimagetool program (default: appimagetool on PATH)")
    parser.add_argument("--no-appimage", action="store_true", help="do not build the AppImage")
    parser.add_argument("--no-deb", action="store_true", help="do not build the .deb")
    parser.add_argument("--no-rpm", action="store_true", help="do not build the .rpm")
    arguments = parser.parse_args()
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        raise SystemExit("The Linux build runs on x86-64 Linux.")
    if not arguments.no_appimage and not arguments.appimagetool:
        raise SystemExit("appimagetool was not found. Put it on PATH, pass --appimagetool, or use --no-appimage.")
    if not arguments.no_deb and not shutil.which("dpkg-deb"):
        raise SystemExit("dpkg-deb was not found. Install dpkg, or use --no-deb.")
    if not arguments.no_rpm and not (shutil.which("rpmbuild") and shutil.which("rpm2cpio") and shutil.which("cpio")):
        raise SystemExit("rpmbuild, rpm2cpio, or cpio was not found. Install rpm (rpm-build on Fedora) and cpio, or use --no-rpm.")
    version = windows_build().app_version()
    BUILD.mkdir(parents=True, exist_ok=True)
    spec = BUILD / "MediaFlo.spec"
    spec.write_text(pyinstaller_spec(), encoding="utf-8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(BUILD / "dist"),
                    "--workpath", str(BUILD / "pyinstaller"), str(spec)], check=True)
    app = BUILD / "dist" / "MediaFlo"
    copy_ffmpeg(app)
    smoke_test([str(app / "MediaFlo")], "MediaFlo")
    check_cli([str(app / "mediaflo-cli")], "mediaflo-cli", version)
    DIST.mkdir(exist_ok=True)
    if not arguments.no_appimage:
        check_appimage(build_appimage(app, version, arguments.appimagetool), version)
    if not arguments.no_deb:
        check_package(build_deb(app, version), version, "deb", "usr/share/doc/mediaflo/copyright")
    if not arguments.no_rpm:
        check_package(build_rpm(app, version), version, "rpm", "usr/share/licenses/mediaflo/LICENSE")


if __name__ == "__main__":
    main()

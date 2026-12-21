# Developing MediaFlo

[Back to the MediaFlo overview](../README.md)


For a release, update `__version__` in `mediaflo/__init__.py` and add a matching section at the top of `mediaflo/CHANGELOG.md`. Publishing a GitHub release tagged `v<version>` runs the Release package workflow, which attaches `MediaFlo-<version>.zip` containing only the app; the Windows installer workflow, which attaches `MediaFlo-<version>-Setup.exe`; the macOS app workflow, which attaches `MediaFlo-<version>-macOS.dmg`; the Linux packages workflow, which attaches `MediaFlo-<version>-x86_64.AppImage`, `MediaFlo-<version>-amd64.deb`, and `MediaFlo-<version>-x86_64.rpm`; and the Arch package workflow, which builds `packaging/arch/PKGBUILD` from the tag's source archive in an Arch container and attaches `mediaflo-<version>-1-any.pkg.tar.zst`, the `PKGBUILD` with that release's checksum, and `mediaflo.db` and `mediaflo.files`, the pacman repository the latest release serves. The Tests workflow runs the suite on every pull request.

The Linux packages are built on Ubuntu 22.04, so they run on systems with its glibc or newer. To build them yourself on x86-64 Linux, install [appimagetool](https://github.com/AppImage/appimagetool), `dpkg-deb`, and `rpmbuild` (the `rpm` package on Debian and Ubuntu, `rpm-build` on Fedora), then run `python -m pip install -r requirements.txt "pyinstaller>=6.10,<7"` and `python packaging/linux/build.py`. It writes the packages to `dist`, and starts the app, the AppImage, and the unpacked .deb and .rpm to check they work; `--no-appimage`, `--no-deb`, or `--no-rpm` skips one.

The Windows installer workflow also runs on every push to a branch other than `main` and keeps the installer as a workflow artifact for a week. To build it yourself on Windows, install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then run `python -m pip install -r requirements.txt "pyinstaller>=6.10,<7"` and `python packaging/windows/build.py`. It writes `dist\MediaFlo\MediaFlo.exe` and `dist\MediaFlo-<version>-Setup.exe`, starts the exe to check that it works, and installs, starts, and uninstalls the installer the same way; `--no-installer` stops after the exe.

```sh
python -m unittest discover -s tests -v
```

Tests that create MP4 files require `ffmpeg` on the system path. No TMDB account is needed for the tests.

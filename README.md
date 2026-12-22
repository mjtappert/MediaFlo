# MediaFlo

*Less mess. More movies.*

**Organize your movie and TV files without guessing what will change.** MediaFlo is a free, open-source desktop app that finds titles and artwork, renames files, writes metadata, and keeps subtitles with their videos. It handles MP4, M4V, and MKV on Windows, macOS (Apple Silicon), and Linux.

[Download the latest release](https://github.com/mjtappert/MediaFlo/releases/latest) · [Install and run](#install-and-run) · [Screenshots](#screenshots) · [User guide](docs/user-guide.md) · [Release notes](mediaflo/CHANGELOG.md)

Reading the README from a release ZIP? The screenshots and guides are on the [MediaFlo project page](https://github.com/mjtappert/MediaFlo).

## Why MediaFlo?

- **Review changes before writing.** See proposed names, folders, tags, artwork, and subtitles together. Filter to **Needs review** and use **Next issue** to jump to anything that needs attention.
- **Undo more than a rename.** Review and reverse supported changes to names, folders, embedded tags, artwork, and subtitles. Try a small batch first and keep backups of important files.
- **Name files for your library.** Use filename and folder templates, add labels such as `4K` or a Plex ID, and put new episodes alongside shows you already have. Match by aired, DVD, or absolute episode order.
- **Handle artwork, subtitles, and tracks in batches.** Embed tags and cover art, export artwork and `.nfo` files for media servers, and link, rename, or clean up subtitles. Compare tracks across a season and correct their language labels.
- **Automate when you're ready.** Optional watch folders process confident matches and leave uncertain files for you to review. Run automation from the desktop or with `mediaflo-cli` on a headless server.

## Screenshots

### The file queue and match review

[![MediaFlo file queue showing proposed filenames, status and subtitle badges, alongside details for the selected match](docs/screenshots/main-window-light.png)](docs/screenshots/main-window-light.png)

[Open the full-size light screenshot](docs/screenshots/main-window-light.png) · [Open the full-size dark screenshot](docs/screenshots/main-window-dark.png)

[Browse more screenshots](docs/screenshots.md) for subtitles, track comparison, episode order, settings, and automation. MediaFlo can follow your desktop theme or use a fixed light or dark theme.

### Plugins in the main window

Use **Add plugins** in the top-right corner to choose a trusted local plugin folder.

[![MediaFlo header with the Add plugins button next to Undo and Settings](docs/screenshots/plugins-launcher.png)](docs/screenshots/plugins-launcher.png)

The same spot becomes the plugin launcher. During an action, its menu can reopen the plugin window, pause or resume the action, or stop it. The example below uses a generic encoder plugin.

[![Example Encoder menu in the MediaFlo header, with Open, Pause, and Stop actions](docs/screenshots/plugins-controls.png)](docs/screenshots/plugins-controls.png)

The progress pill stays at the bottom left, opposite Automation, even when the plugin window is closed. Click it to open the plugin menu.

[![Example Encoder progress at the bottom left of the MediaFlo window, opposite Automation](docs/screenshots/plugins-progress.png)](docs/screenshots/plugins-progress.png)

## Install and run

Get the file for your operating system from the [latest release downloads](https://github.com/mjtappert/MediaFlo/releases/latest). The Windows installer, macOS disk image, and Linux AppImage, `.deb`, and `.rpm` include Python, FFmpeg, and FFprobe. Open the instructions for your system below.

<details>
<summary>Windows (x86-64) — Setup.exe</summary>

1. Download and run `MediaFlo-<version>-Setup.exe`. It installs for your user without administrator rights and adds MediaFlo to the Start menu.
2. The installer is not code-signed. If SmartScreen appears, verify that you downloaded it from the MediaFlo GitHub release before choosing **More info → Run anyway**.
3. Open **MediaFlo** from the Start menu. To remove it, use **Settings → Apps** in Windows.

MediaFlo can download and run newer installers when updates are available. For MKV tagging, install [MKVToolNix](https://mkvtoolnix.download/) separately.

</details>

<details>
<summary>macOS (Apple Silicon) — disk image</summary>

1. Download and open `MediaFlo-<version>-macOS.dmg`.
2. Drag **MediaFlo** to **Applications**, then open it. The app is not signed with an Apple Developer certificate. If macOS blocks it, verify that you downloaded it from the MediaFlo GitHub release, dismiss the warning, then use **System Settings → Privacy & Security → Open Anyway**.
3. For updates, open the new disk image and replace the app in **Applications**.

Testing on macOS is limited; Intel Macs are not supported. For MKV tagging, install [MKVToolNix](https://mkvtoolnix.download/) in Applications or with Homebrew.

</details>

<details>
<summary>Linux (x86-64) — AppImage, Debian/Ubuntu, Fedora, or Arch</summary>

The AppImage, `.deb`, and `.rpm` require glibc 2.35 or newer (for example, Ubuntu 22.04, Debian 12, or Fedora 36). Replace `<version>` with the version you downloaded.

- **AppImage:** Download `MediaFlo-<version>-x86_64.AppImage`, make it executable (`chmod +x MediaFlo-*.AppImage` or use your file manager), and open it. No installation is required. MediaFlo can replace the AppImage when updating.
- **Debian, Ubuntu, Linux Mint, and Pop!_OS:** Open `MediaFlo-<version>-amd64.deb` in your software installer or run `sudo apt install ./MediaFlo-<version>-amd64.deb`. Remove it with `sudo apt remove mediaflo`.
- **Fedora:** Open `MediaFlo-<version>-x86_64.rpm` in GNOME Software or run `sudo dnf install ./MediaFlo-<version>-x86_64.rpm`. Remove it with `sudo dnf remove mediaflo`.
- **Arch Linux, Omarchy, and other Arch-based systems:** Download `mediaflo-<version>-1-any.pkg.tar.zst` and run `sudo pacman -U ./mediaflo-<version>-1-any.pkg.tar.zst`. The package uses your system's Python, PySide6, and FFmpeg. Remove it with `sudo pacman -R mediaflo`.

To update with `pacman -Syu`, add the following to `/etc/pacman.conf`. The packages are **unsigned**: this configuration trusts packages as GitHub serves them. Use the direct-download option above if you don't want to add a repository.

```ini
[mediaflo]
SigLevel = Optional TrustAll
Server = https://github.com/mjtappert/MediaFlo/releases/latest/download
```

Then install with `sudo pacman -Syu mediaflo`. The release also includes a `PKGBUILD` for building with `makepkg`.

Linux packages add MediaFlo to your application menu and provide the `mediaflo` and `mediaflo-cli` commands. Run the AppImage with `--cli` to use it from a terminal. For MKV tagging, install your distribution's `mkvtoolnix` package (`mkvtoolnix-cli` on Arch). Settings, the file list, and Undo history are shared when switching between Linux install methods.

</details>

<details>
<summary>Run from a folder — Linux or Windows ZIP</summary>

Extract `MediaFlo-<version>.zip` to a permanent, writable folder. Keep all of its files together.

- **Linux:** Run `./install_linux.sh` in the folder. If you already have Python 3.10 or newer, `python3 install_linux.py` runs setup directly. Setup creates `.venv` and adds MediaFlo to your application menu without `sudo`. If `venv` or `pip` is missing, install your distribution's Python packages for them and try again.
- **Windows:** Double-click `MediaFlo.bat`. First launch creates `.venv-windows`; it may take a few minutes. If setup fails, the launcher stays open to show the error. Create a desktop shortcut to the launcher rather than moving it out of the folder.

First setup needs internet access. If Python 3.10 or newer isn't available, the launcher installs Python 3.12 for your user (using [uv](https://docs.astral.sh/uv/) on Linux, or winget with uv as a fallback on Windows). On Linux, rerun setup after updating, or remove the old `.venv` and rerun setup if you move the folder.

**Manual Linux setup** (no application-menu entry):

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m mediaflo
```

</details>

## Quick start

1. **Choose a metadata provider.** On first launch, add a TMDB or TheTVDB key, or skip setup and use TVmaze for TV without a key. You can change providers in **Settings → Matching & metadata → Providers & API keys**. Online matches and artwork need internet access.
2. **Add files or scan a folder.** Start with a few videos and their matching SRT files, then choose **Match selected** to review the results.
3. **Review the proposed edits.** Check the names, destination, artwork, tags, and subtitles. Leave the save location empty to keep files in their current folders.
4. **Apply when ready.** Read the final preview, then confirm. Open **Undo** to search for a past change and review what can be restored.

MKV renaming works without extra tools; writing MKV tags or cover art needs [MKVToolNix](https://mkvtoolnix.download/). Check **Settings → About → Tools** to see what's available.

## Learn more

- [User guide](docs/user-guide.md) — settings, matching, naming, artwork, subtitles, and undo.
- [Command line](docs/user-guide.md#command-line) and [automation](docs/user-guide.md#automation) — batch jobs, watch folders, and headless setup.
- **Local plugins:** Click **Add plugins** in the top bar (or go to Settings → Plugins) to enable a trusted folder containing `plugin.json` or several plugin subfolders, or install a plugin from its public GitHub repository or a downloaded .zip file. Settings → Plugins lists each plugin with a button to remove it. Enabled plugins appear in that same spot and in the tray menu, and MediaFlo checks their repositories for updates. To create a plugin, give your coding agent the [plugin authoring instructions](docs/plugins/AGENTS.md).
- [Development and packaging](docs/development.md) — local builds, releases, and tests.
- [Full change history](mediaflo/CHANGELOG.md)

## License and credits

MediaFlo is released under the [MIT License](LICENSE). Bundled FFprobe and FFmpeg are under the GNU LGPL; see the [FFprobe notices](mediaflo/vendor/ffprobe/README.md). Other bundled libraries retain their licenses; separately installed MKVToolNix is under the GNU GPL.

MediaFlo uses the TMDB API but is not endorsed, certified, or otherwise approved by TMDB. Metadata is provided by TheTVDB; consider [contributing](https://thetvdb.com) or [subscribing](https://thetvdb.com/subscribe). TV information from [TVmaze](https://www.tvmaze.com) is licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). See the [provider logo credits](mediaflo/assets/sources/README.md).

MediaFlo is independent of Plex, Jellyfin, and Kodi. Plex is a trademark of Plex, Inc. Kodi is a registered trademark of the XBMC Foundation. Jellyfin is the name of the Jellyfin project.

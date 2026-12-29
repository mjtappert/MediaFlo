# MediaFlo

*Less mess. More movies.*

**Organize your movie and TV files without guessing what will change.** MediaFlo is a free, open-source desktop app that finds titles and artwork, renames files, writes metadata, and keeps subtitles with their videos. It handles MP4, M4V, and MKV on Windows, macOS (Apple Silicon), and Linux.

[Download the latest release](https://github.com/mjtappert/MediaFlo/releases/latest) · [Install and run](#install-and-run) · [Screenshots](#screenshots) · [Plugins](#plugins) · [User guide](docs/user-guide.md) · [Release notes](mediaflo/CHANGELOG.md)

Reading the README from a release ZIP? The screenshots and guides are on the [MediaFlo project page](https://github.com/mjtappert/MediaFlo).

## Why MediaFlo?

Renaming a library by hand is slow, and a tool that changes hundreds of files at once is only as good as its worst guess. MediaFlo is built so you can see each guess and check it before anything is written. If you change your mind afterwards, you can take it back.

- **See every change before it happens.** Each file shows its new name, folder, tags, artwork, and subtitles side by side. **Needs review** and **Next issue** take you to the files that need a decision. Files that are already right say **Already correct**. Filter rules such as `codec:hevc length:>90` narrow a big queue to what you're working on.
- **Know why a match was chosen.** Every result has a score from 0 to 100 and the reasons for it, including whether a movie's length fits the file. Fix one episode's show and give it to the rest of the season in one click. Answers are kept, so matching works offline too.
- **Undo the whole change, not just the rename.** Undo puts back names, folders, embedded tags, artwork, and subtitles. Try a small batch first, and keep backups of files you can't replace.
- **Your library, your naming.** Filename and folder templates, labels such as `4K` or a Plex ID, and aired, DVD, or absolute episode order. New episodes land beside the shows you already have. **Check the library** finds episodes there twice, gaps in a season, stray copies, and subtitles, .nfo files, and images left without their video, and Plex, Jellyfin, or Emby refreshes after each apply.
- **You decide what touches the file.** Embed tags and cover art, save artwork and `.nfo` files beside the video for your media server, or do both. Or save only the artwork and `.nfo` files, so the video itself is never written to.
- **Batch the tedious parts.** Link, rename (with cleaning steps, tokens, folders, and extensions), and clean up subtitles, and compare audio tracks across a season to fix their language labels.
- **Automate without losing control.** Watch folders apply the matches MediaFlo is confident about and leave the rest for you. Run them from the desktop, or with `mediaflo-cli` on a headless server.
- **Run it where your files are.** MediaFlo is free and open source for Windows, macOS (Apple Silicon), and Linux, in English, French, Spanish, and German. Control a home server from another computer with [MediaFlo Remote](#mediaflo-remote), or from your phone with the iOS and Android app, over Tailscale or your local network. [Plugins](#plugins) add more, installed from GitHub or a `.zip` and updated alongside MediaFlo.

## Screenshots

### The file queue and match review

[![MediaFlo file queue showing proposed filenames, status and subtitle badges, alongside details for the selected match, with the AniMatch button, Plugins ▾ with Courier's and Subtext's icons, and Flow ▾ in the header](docs/screenshots/main-window-light.png)](docs/screenshots/main-window-light.png)

[Open the full-size light screenshot](docs/screenshots/main-window-light.png) · [Open the full-size dark screenshot](docs/screenshots/main-window-dark.png)

### Already correct, filter rules, and one show for a whole season

A file that is already named, filed, and tagged as its match says **Already correct**, with a filter of its own. The filter box takes rules such as `kind:tv codec:h264`, so Select all reaches just those files. In Choose matches, the show picked for one episode can go to the rest of the season in one click.

[![The file queue with Arrival (2016).mkv marked Already correct, an Already correct filter beside Needs a match and Ready, and Severance episodes marked Ready](docs/screenshots/already-correct-light.png)](docs/screenshots/already-correct-light.png)

[![The queue filtered with kind:tv codec:h264, showing only the four TV episodes](docs/screenshots/filter-rules-light.png)](docs/screenshots/filter-rules-light.png)

[![Choose matches with Severance (2022) chosen for the first episode, scored 92 with Title matches +70 and Year matches +20, and a Use for 2 more files of this show button](docs/screenshots/same-show-light.png)](docs/screenshots/same-show-light.png)

Already correct (light: [full size](docs/screenshots/already-correct-light.png) · dark: [full size](docs/screenshots/already-correct-dark.png)) · Filter rules (light: [full size](docs/screenshots/filter-rules-light.png) · dark: [full size](docs/screenshots/filter-rules-dark.png)) · One show for the season (light: [full size](docs/screenshots/same-show-light.png) · dark: [full size](docs/screenshots/same-show-dark.png))

### Your library: Plex, Jellyfin, and Emby, and checking what is there

Choose Plex, Jellyfin, or Emby in **Settings → Saving files → Media server**, and MediaFlo has it scan the files it applies. Turn on **Refresh their metadata and artwork after the scan** to have the server reload their details and artwork once its scan is done, so new posters and .nfo files show at once, and **Analyze them too (Plex only)** to have Plex read their codecs, resolution, and audio again. **More ▾ → Check the library…** looks over the files already there for episodes there twice, missing episodes, stray copies, and files left without their video. To browse the whole library as posters, add the [Stacks](https://github.com/mjtappert/Stacks) plugin.

[![Settings → Saving files → Media server with Plex chosen, its address, a hidden token, Server path /data/media, and Test connection saying Plex answered with 3 libraries](docs/screenshots/media-server-light.png)](docs/screenshots/media-server-light.png)

[![Check the library listing an episode with no season and episode, an episode there twice, one in another season's folder, missing episodes 3 to 5, and a movie folder with a second copy whose year differs, with Add 4 files to the list](docs/screenshots/library-check-light.png)](docs/screenshots/library-check-light.png)

Media server (light: [full size](docs/screenshots/media-server-light.png) · dark: [full size](docs/screenshots/media-server-dark.png)) · Check the library (light: [full size](docs/screenshots/library-check-light.png) · dark: [full size](docs/screenshots/library-check-dark.png))

### Welcome and setup

The first time MediaFlo opens, a short setup walks through it in four steps. **Set up** goes on from the welcome, **Back** returns, and **Skip setup** closes from any step, keeping what was chosen. Everything is optional and can be changed later in Settings; **Settings → General → Open setup…** opens it again. After the update to MediaFlo 1.19.8, everyone sees the setup once, without the disclaimer.

1. **Welcome:** read the disclaimer and pick the theme and how buttons are labelled: icons and labels, icons only (each button names itself in its tooltip), or adaptive, which drops the labels as the window narrows. Plugins follow the same setting.
2. **Metadata:** add a TMDB or TheTVDB key, choose what applying writes (tags and artwork inside the video, images and an .nfo file beside it, or both), and see where the data comes from.
3. **MediaFlo Remote:** share this MediaFlo over Tailscale, on your local network, or both; let other devices through this computer's firewall; get the phone app, or choose **Pair a phone…** to go straight to the QR code.
4. **Plugins and automation:** pick a plugin to install it from GitHub, and open automation or AutomationFlo.

| Light | Dark |
| --- | --- |
| [![Step 1 of 4, Welcome to MediaFlo, in light mode: the disclaimer, Appearance with Theme and Button labels above a preview of the buttons, and what setup covers, with Skip setup and Set up](docs/screenshots/setup-1-welcome-light.png)](docs/screenshots/setup-1-welcome-light.png) | [![Step 1 of 4, Welcome to MediaFlo, in dark mode](docs/screenshots/setup-1-welcome-dark.png)](docs/screenshots/setup-1-welcome-dark.png) |
| [![Step 2 of 4, Metadata, in light mode: TMDB and TheTVDB key fields, the four choices of what applying writes, and the metadata sources' credits](docs/screenshots/setup-2-metadata-light.png)](docs/screenshots/setup-2-metadata-light.png) | [![Step 2 of 4, Metadata, in dark mode](docs/screenshots/setup-2-metadata-dark.png)](docs/screenshots/setup-2-metadata-dark.png) |
| [![Step 3 of 4, MediaFlo Remote, in light mode: switches for Tailscale and the local network, the firewall command with Copy, and Get the phone app and Pair a phone](docs/screenshots/setup-3-remote-light.png)](docs/screenshots/setup-3-remote-light.png) | [![Step 3 of 4, MediaFlo Remote, in dark mode](docs/screenshots/setup-3-remote-dark.png)](docs/screenshots/setup-3-remote-dark.png) |
| [![Step 4 of 4, Plugins and automation, in light mode: tiles for four plugins with their logos, then Automation and AutomationFlo, with Get started](docs/screenshots/setup-4-plugins-light.png)](docs/screenshots/setup-4-plugins-light.png) | [![Step 4 of 4, Plugins and automation, in dark mode](docs/screenshots/setup-4-plugins-dark.png)](docs/screenshots/setup-4-plugins-dark.png) |
| [![A quick setup, shown once after an update, in light mode: a note that it shows up once to help with what's new, then Appearance and what setup covers](docs/screenshots/setup-after-update-light.png)](docs/screenshots/setup-after-update-light.png) | [![A quick setup after an update, in dark mode](docs/screenshots/setup-after-update-dark.png)](docs/screenshots/setup-after-update-dark.png) |

### AutomationFlo

**AutomationFlo** draws how files move into, through, and out of MediaFlo on this computer: where they come from, what your plugins do with them, MediaFlo itself, what sends them on, and where they end up, with an arrow for each step. Solid arrows happen on their own, dashed gray ones by hand, dashed blue ones bring titles and artwork, and orange ones need a look. Point at a tile to trace its arrows; click it for a card with what it does, its folders, which open in your file manager, and a way straight to where it is set up. Open it from **Flow ▾ → AutomationFlo…** at the top of the window or **Ctrl+Shift+F**. **Settings → Automation & history → AutomationFlo** shows it small, with **Open full view**, and MediaFlo Remote shows it on the phone. Plugins describe their own part, such as the folder Subtext saves SRT files in.

[![AutomationFlo with five lanes: Watch folders and Added by hand come in, AniMatch sends titles and artwork and Subtext saves SRT files to its folder, MediaFlo applies files to Movies and TV Shows, media server artwork goes beside them, and Courier uploads them to a server over SFTP](docs/screenshots/automationflo-light.png)](docs/screenshots/automationflo-light.png)

[![AutomationFlo with Subtext's card open: what it does, its Subtitles folder, a route it has turned off, and Open Subtext, with Subtext's arrows standing out and the rest faded](docs/screenshots/automationflo-card-light.png)](docs/screenshots/automationflo-card-light.png)

AutomationFlo (light: [full size](docs/screenshots/automationflo-light.png) · dark: [full size](docs/screenshots/automationflo-dark.png)) · A tile's card (light: [full size](docs/screenshots/automationflo-card-light.png) · dark: [full size](docs/screenshots/automationflo-card-dark.png))

### Button labels: icons only and adaptive

**Settings → General → Appearance → Button labels** has three choices:

- **Icons and labels** (the default): every button shows its icon and its name.
- **Icons only**: buttons show just their icons, and each one names itself in a tooltip. Buttons that open a menu keep a small ▾ after the icon. The plugin buttons at the top of the window shrink to icons too, so three plugins fit before **Plugins ▾** instead of one.
- **Adaptive**: labels stay while they fit and drop as the window narrows, so a wide window looks like Icons and labels and a narrow one like Icons only. In the main window, the empty queue's **Add files** and **Scan folder** buttons always show just their icons.

[![MediaFlo's main window with Icons only: the toolbar, the match card, Apply, and the header's AniMatch, Courier, and Subtext buttons show just their icons, followed by Flow ▾, Undo, and Settings](docs/screenshots/button-labels-icons-light.png)](docs/screenshots/button-labels-icons-light.png)

[![A narrow MediaFlo window with Adaptive: Undo, Settings, Apply, and the plugin buttons have dropped their labels, while the toolbar, which still fits, keeps them](docs/screenshots/button-labels-adaptive-light.png)](docs/screenshots/button-labels-adaptive-light.png)

Icons only (light: [full size](docs/screenshots/button-labels-icons-light.png) · dark: [full size](docs/screenshots/button-labels-icons-dark.png)) · Adaptive at [1000 pixels wide](docs/screenshots/button-labels-adaptive-wide-light.png) and at 640 pixels wide (light: [full size](docs/screenshots/button-labels-adaptive-light.png) · dark: [full size](docs/screenshots/button-labels-adaptive-dark.png))

Plugin windows follow the same setting, and **Settings → Plugins → Show plugin buttons as icons only** decides on its own how the plugin buttons in the main window's header look. It is on by default with Adaptive, always on with Icons only, and can be turned on with Icons and labels.

[Browse more screenshots](docs/screenshots.md) for subtitles, track comparison, episode order, settings, automation, and MediaFlo Remote. MediaFlo can follow your desktop theme or use a fixed light or dark theme.

## Plugins

Plugins add their own windows and tools to MediaFlo, such as an encoder that works through a queue of files. They are written in Qt Quick (QML), use MediaFlo's theme, and open from the main window or the tray. Plugins run inside MediaFlo and are not sandboxed, so only add plugins you trust.

### Available plugins

- **[AniMatch](https://github.com/mjtappert/AniMatch)**: Find the right episode for every anime. Adds AniDB as a metadata source, maps TV seasons to AniDB's entries, and is built to take more anime sources later.
- **[Courier](https://github.com/mjtappert/Courier)**: Uploads the files you apply to your own servers over SFTP, with saved connections and background transfers.
- **[Stacks](https://github.com/mjtappert/Stacks)**: Your whole library, on the shelf. Shows every movie and show in your Plex or Jellyfin libraries, or MediaFlo's save location, as posters from the artwork beside your files, with filters by library and collection. It lists what needs a look, such as episodes there twice, missing episodes, and copies in more than one quality, and sends those files to MediaFlo's queue. It only reads your library. Needs MediaFlo 1.19.4 or later.
- **[Subtext](https://github.com/mjtappert/Subtext)**: Reads the picture subtitles from discs and saves them as SRT text subtitles, with Tesseract OCR. Needs MediaFlo 1.14.7 or later.

These are also listed in MediaFlo itself, under **Settings → Plugins → Available plugins**, from the [`plugins.json`](plugins.json) file in this repository. Install any of them there with one click, or by entering its repository, such as `mjtappert/AniMatch`, under **From GitHub**.

### Add and install plugins

Click **Add plugins** in the top-right corner, the **Do more with plugins** link under the empty file list, or open **Settings → Plugins**, to get started. **Available plugins** there lists them with an Install button, and **Browse plugins** opens the [list above](#available-plugins). Once you have no use for them, turn off **Suggest plugins while none are installed** to hide the button and the link.

[![MediaFlo header with the outlined Add plugins button next to Flow ▾, Undo, and Settings](docs/screenshots/plugins-launcher.png)](docs/screenshots/plugins-launcher.png)

There are three ways to add a plugin:

- **From GitHub:** Under **Install a plugin**, enter the plugin's public repository as `owner/name` or paste its github.com link, then click **Install**. MediaFlo downloads the latest release and unpacks it into its own plugins folder.
- **From a .zip file:** Click **Install or update…** to install a plugin or update an installed one from a downloaded archive, including releases from private repositories.
- **From a folder:** Turn on **Use plugins** and, under **Install a plugin → From a folder**, choose a folder that contains `plugin.json`, or a folder with several plugin subfolders. This suits plugins you are writing or keep in a Git checkout.

Installing turns plugins on. Installing a newer version the same way replaces the old one. MediaFlo checks every plugin before installing it, and refuses archives that hold more than one plugin, contain paths outside the plugin folder, or are larger than 100 MB.

### Manage and update plugins

**Settings → Plugins → Installed plugins** lists each plugin with its version, where it came from, and the GitHub repository its updates come from. A plugin that provides a logo shows it beside its name, and a plugin early in its development shows a small **ALPHA**, **BETA**, or **RC** (release candidate) badge.

[![Settings → Plugins with the plugin folder, busy indicator, and plugin suggestions switch, Install a plugin with Browse plugins, from GitHub, or from a .zip file, and Installed plugins listing AniMatch, Courier, and Subtext with their logos, on and off switches, BETA badges, repositories, Add as app, Remove buttons, arrows to order the plugin buttons, and Check plugins now](docs/screenshots/plugins-settings.png)](docs/screenshots/plugins-settings.png)

- **Update checks:** When MediaFlo checks for its own updates, at startup or with **Settings → About → Check for updates now**, it also checks each plugin's repository for a newer release. Click **Check plugins now** to check only your plugins.
- **Updates folder:** Choose a folder, such as Downloads, under **Settings → Plugins → Updates folder**. Each check also looks there for release .zip files of plugins you have installed and offers to install newer ones. This is how plugins from private repositories stay up to date: download the release .zip into that folder. Other .zip files there are left alone.
- **One-click updates:** When an update is available, MediaFlo shows the current and new versions. Plugins installed by MediaFlo update with **Install update**. For plugins in your own folder, **Release page** opens the download. If the plugin is open and idle, its window reloads with the new version right away; if it is working or has files queued, it switches once that work and its queue are done.
- **Repositories:** A plugin names its update repository in its manifest. You can set or change it in the plugin's field and click **Save**. Private repositories can't be checked on GitHub, so MediaFlo says so and looks for their releases in the updates folder instead.
- **On or off:** The switch beside each plugin turns it off without removing it. A plugin that is off has no button, takes no part in Automation, metadata, or uploads, and AutomationFlo and MediaFlo Remote leave it out, until you turn it back on and save.
- **Remove:** **Remove** deletes the plugin's files after you confirm. If the plugin folder is a Git repository, MediaFlo warns that unpushed work will be lost.

### Use plugins

Enabled plugins appear in the top-right corner of the main window and in the tray menu. With one or two plugins, each gets its own button. With three or more, the first plugin keeps its button and **Plugins ▾**, drawn as the other plugins' icons, opens a launcher with every plugin, what each is doing, and a pin to give one its own button. With **Show plugin buttons as icons only** on in **Settings → Plugins**, up to three plugins get their own icon buttons, and from four, the first three keep theirs beside **Plugins ▾**. It is on by default when **Button labels** is **Adaptive**, always on with **Icons only**, and can be turned on with labels too. Drag a plugin's button sideways, or drag plugins around the launcher, to change the order; drag one out of the launcher onto the header to give it a button there. The up and down arrows beside each plugin under **Settings → Plugins → Installed plugins** do the same. While a plugin is working, its button becomes a menu that can reopen its window, or pause, resume, or stop its work. Plugins can also add their own entries to that menu. A plugin window's size choices (Small, Standard, Large, Maximize) work on Hyprland too, and the window reopens at the size you last chose. Below, the launcher is open: AniMatch is pinned to the header, and Courier and Subtext wait in **Plugins ▾**.

[![The Plugins ▾ launcher open under the MediaFlo header, listing AniMatch, Courier, and Subtext with what each is doing and a pin, AniMatch pinned to the header, with Manage plugins and AutomationFlo](docs/screenshots/plugins-controls.png)](docs/screenshots/plugins-controls.png)

A progress pill stays at the bottom left, opposite Automation, even when the plugin window is closed. With several plugins at work, each has its own pill. Click one to open that plugin, or for its own controls while it encodes. The plugin button marks busy work with a gentle pulsing ring by default; choose a pulsing underline or a dot instead under **Settings → Plugins → Busy indicator**.

[![Courier upload progress at the bottom left of the MediaFlo window](docs/screenshots/plugins-progress.png)](docs/screenshots/plugins-progress.png)

Hover over the pill to see a card with the plugin's icon and what it is doing. For an encoder, the card also shows the current file, its place in the batch, time spent, time left, and frames per second.

[![Progress card over the plugin pill, showing Courier uploading 3 files at 42%](docs/screenshots/plugins-progress-card.png)](docs/screenshots/plugins-progress-card.png)

MediaFlo asks you to wait for plugin work to finish, or cancel it, before closing.

Plugins can also upload the files you apply to a server. Pick the server from the switch beside **Move to** in the footer. A plugin can queue those uploads and send them in the background, show their progress on its button, and pick up unfinished transfers the next time MediaFlo starts.

Plugins can also supply metadata. A metadata plugin adds its sources beside TMDB, TheTVDB, and TVmaze: **Find matches**, **Match all**, and the Match window search them; their artwork appears in the Artwork tab; and they can add fields of their own to the Metadata tab, which MediaFlo embeds in the video and the .nfo file. Choose a plugin's source as the preferred source in **Settings → Matching & metadata**.

### Use plugins as "apps"

Some plugins are useful on their own, so you can open them like any other app without going through MediaFlo's window. Courier is one: add it as an "app" and it appears in your app menu (Linux) or Start menu (Windows) with its own name and icon.

- **Add it:** MediaFlo offers to add the plugin as an app the first time you open it. You can also click **Add as app** beside it in **Settings → Plugins**; the button then becomes **Remove app**. Courier also has its own **Courier in the app launcher** switch in its settings.
- **Open it:** Opening Courier from the app menu shows only Courier's window, with MediaFlo waiting in the system tray. Closing the window leaves MediaFlo running there, so uploads carry on. If you don't use the tray, opening a plugin as an app turns on **Keep MediaFlo running in the system tray**.
- **On the taskbar:** On Windows, the plugin's window gets its own taskbar button, with its own icon and progress, instead of being stacked under MediaFlo's. Pin that button to open the plugin straight from the taskbar. If a pin made before MediaFlo 1.14.3 opens a second button, unpin it and pin the plugin again from the Start menu.
- **From a terminal:** `mediaflo --plugin courier` does the same, using the plugin's id.

Only one MediaFlo runs at a time, so opening a plugin's app while MediaFlo is already running just opens the plugin's window. Plugins as apps need MediaFlo 1.14.2 or later, and aren't available on macOS yet.

### Write a plugin

A plugin is a folder with a `plugin.json` manifest and a QML panel. The manifest can also give a version, an icon or its own symbol, a settings-list logo, a brand color for its button, extra menu entries, an alpha or beta stage, whether it can be used on its own as an app, and the GitHub repository to check for updates. Plugins can use MediaFlo's shared controls, presets, and FFmpeg-based tools, and small Python adapters let them deliver encodes to a destination, upload applied files with transfers queued in the background, add a metadata source, or do their own work on files, such as making subtitles that follow MediaFlo's naming. Copy the [starter plugin](docs/plugin-template) to begin, and open a pull request adding yours to [`plugins.json`](plugins.json) to have it listed. Start with the human-readable [plugin API guide](docs/plugins.md); the detailed [plugin authoring instructions](docs/plugins/AGENTS.md) cover implementation requirements and release workflow.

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

First setup needs internet access. If Python 3.10 or newer isn't available, the launcher installs Python 3.15 for your user (using [uv](https://docs.astral.sh/uv/) on Linux, or winget with uv as a fallback on Windows). On Linux, rerun setup after updating, or remove the old `.venv` and rerun setup if you move the folder. MediaFlo needs only `PySide6-Essentials`, about 430 MB smaller than `PySide6`; a `.venv` or `.venv-windows` made earlier with the full `PySide6` keeps working, and removing it before rerunning setup makes a smaller one.

**Manual Linux setup** (no application-menu entry):

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m mediaflo
```

</details>

## Quick start

1. **Choose a metadata provider.** On first launch, the setup's Metadata step takes a TMDB or TheTVDB key, or skip setup and use TVmaze for TV without a key. You can change providers in **Settings → Matching & metadata → Providers & API keys**. Online matches and artwork need internet access.
2. **Add files or scan a folder.** Start with a few videos and their matching SRT files, then choose **Match selected** to review the results. Double-click a name in the list to fix it before matching.
3. **Review the proposed edits.** Check the names, destination, artwork, tags, and subtitles. Leave the save location empty to keep files in their current folders.
4. **Apply when ready.** Read the final preview, then confirm. Open **Undo** to search for a past change and review what can be restored.

MKV renaming works without extra tools; writing MKV tags or cover art needs [MKVToolNix](https://mkvtoolnix.download/). Check **Settings → About → Tools** to see what's available.

### Batch rename and RenameFlo

**Batch rename…** renames files from a pattern, with no match needed. It opens with or without a selection: drop files or folders on its list, or use **Add files…** and **Add folder…**. For renaming without the rest of MediaFlo, turn on **Settings → General → Tools → Add RenameFlo as an app** to open it from your app launcher (Linux and Windows), with MediaFlo in the system tray, or run `mediaflo --tool renameflo`. See the [user guide](docs/user-guide.md).

## MediaFlo Remote

Run MediaFlo on a home server or virtual machine and control it from another computer, or from your phone or tablet, over [Tailscale](https://tailscale.com/) from anywhere your tailnet reaches, or on your local network. Nothing is opened to the internet, and nothing needs forwarding on your router: Tailscale carries the connection, MediaFlo answers only your tailnet (and your local network, if you turn that on), and only to its pairing code.

1. Install Tailscale on both computers and sign them in to the same tailnet. Both need MediaFlo 1.17.0 or later; opening one file, reviewing matches, and batch rename need 1.18.0 or later on the computer you control.
2. On the computer to control, open **Settings → Remote access**, turn on **Over Tailscale, from anywhere**, and **Copy** the pairing code. On Windows, also choose **Allow through Windows Firewall**, which lets in only computers on your tailnet, on MediaFlo's port (47823 unless you change it).
3. On your computer, open **MediaFlo Remote** from **Flow ▾ → MediaFlo Remote…** beside **Undo** at the top of the window, or **Ctrl+Shift+R**. Choose **Add computer** and enter its Tailscale name (such as `media-server`) or `100.x` address, the port, and the code.

[![Settings → Remote access with sharing over Tailscale turned on, the port, the pairing code with Copy and New code, Let them control plugins too, and Open MediaFlo Remote](docs/screenshots/remote-settings-light.png)](docs/screenshots/remote-settings-light.png)

The MediaFlo Remote window then shows the other computer in three tabs: **Automation**, to follow its looks and run or pause it; **File queue**, to match, apply, and remove files in its queue, with each match's source and score; and **Plugins**, to follow, pause, and stop their work and, for plugins that support it, add files from that computer's folders, change their main settings, and start their work. Related plugin actions share a menu, such as **Rip ▾**, and the rest wait in **More ▾**. Choose a file to open its page: its match, with **Search again** and the results to choose from, what applying will change, the new name, the metadata, the artwork, and the subtitles, and **Apply this file**. **Match ▾** offers **Review matches…**, to pick the right match for each selected file, and **Match top results**. **Batch rename…** renames the selected files with a pattern, a counter, and the original name, previewed by that computer first and recorded there for **Undo**. A pill beside the computer's name says whether it is reached on the local network or over Tailscale, or isn't answering, and **Test connection** checks it. The File queue can be searched and filtered to files needing a look, matched, or not; in a wide window a file opens beside the list, and its page starts with what applying does in one line. The main window's keyboard shortcuts work here too. The button at the top right switches the window between standard, large, small, and full-screen sizes. While others can connect to this MediaFlo, a green dot marks **Flow ▾**.

[![MediaFlo Remote connected to a media server, showing its automation: the next look, Run now, Pause automation, Look again, and Clear, and the files it set aside](docs/screenshots/remote-window-light.png)](docs/screenshots/remote-window-light.png)

[![MediaFlo Remote's Plugins tab with a plugin ripping a disc: its progress with Pause and Stop, Start, the Rip menu open with Rip selected titles, Rip main feature, and Rip all titles, Read disc, Look for drives, and More, its settings, and its titles](docs/screenshots/remote-plugins-light.png)](docs/screenshots/remote-plugins-light.png)

[![The MediaFlo Remote window's file page: the poster, what the file is, and Apply this file beside cards for the match with search results, what applying changes, the new name, and metadata](docs/screenshots/remote-file-light.png)](docs/screenshots/remote-file-light.png)

Settings (light: [full size](docs/screenshots/remote-settings-light.png) · dark: [full size](docs/screenshots/remote-settings-dark.png)) · Automation (light: [full size](docs/screenshots/remote-window-light.png) · dark: [full size](docs/screenshots/remote-window-dark.png)) · File queue (light: [full size](docs/screenshots/remote-files-light.png) · dark: [full size](docs/screenshots/remote-files-dark.png)) · Plugins (light: [full size](docs/screenshots/remote-plugins-light.png) · dark: [full size](docs/screenshots/remote-plugins-dark.png)) · One file (light: [full size](docs/screenshots/remote-file-light.png) · dark: [full size](docs/screenshots/remote-file-dark.png))

**On your local network:** turn on **On my local network** under **Settings → Remote access** (MediaFlo 1.18.1 or later) to connect from the same Wi-Fi or wired network. Tailscale isn't needed; since MediaFlo 1.19.8 each switch works on its own, and with Tailscale off, computers on your tailnet are refused. Those connections use HTTPS with a certificate MediaFlo makes for that computer; the QR code and link carry its fingerprint, so MediaFlo Remote trusts only that computer. On Windows, choose **Allow through Windows Firewall** again after turning it on.

### MediaFlo Remote for iOS and Android

The [MediaFlo Remote app](https://github.com/mjtappert/MediaFlo-Remote) does the same on a phone or tablet: automation, the file list with each file's page, poster, and Grab frame, review matches, batch rename, plugins, and several computers to switch between. It follows MediaFlo's look, in light and dark.

1. Install Tailscale on your phone or tablet and sign in to the same tailnet, or turn on local network access as above.
2. Download the app from its [releases page](https://github.com/mjtappert/MediaFlo-Remote/releases/latest): `MediaFlo-Remote-<version>-arm64.apk` for nearly every Android phone (`-arm32.apk` for older 32-bit phones), or the unsigned `.ipa` for iOS, which you sign and install with [Sideloadly](https://sideloadly.io/) or [AltStore](https://altstore.io/).
3. On the computer to control, open **Settings → Remote access** and choose **Show QR code** under **Pair a phone or tablet** (MediaFlo 1.17.5 or later). In the app, choose **Add computer**, then **Scan QR code**. You can also paste the `mediaflo://pair` link from **Copy link**, or type the name, port, and code.

The app keeps the pairing code in the phone's secure storage (the iOS Keychain or Android Keystore). See the [app's README](https://github.com/mjtappert/MediaFlo-Remote#readme) for screenshots.

See [MediaFlo Remote](docs/user-guide.md#mediaflo-remote) in the user guide.

## Learn more

- [User guide](docs/user-guide.md) — settings, matching, naming, artwork, subtitles, and undo.
- [Command line](docs/user-guide.md#command-line) and [automation](docs/user-guide.md#automation) — batch jobs, watch folders, and headless setup.
- [Plugins](#plugins) — install, update, and remove plugins, or read the [plugin API guide](docs/plugins.md) and [plugin authoring instructions](docs/plugins/AGENTS.md).
- [Development and packaging](docs/development.md) — local builds, releases, and tests.
- [Full change history](mediaflo/CHANGELOG.md)

## License and credits

MediaFlo is released under the [MIT License](LICENSE). Bundled FFprobe and FFmpeg are under the GNU LGPL; see the [FFprobe notices](mediaflo/vendor/ffprobe/README.md). Other bundled libraries retain their licenses; separately installed MKVToolNix is under the GNU GPL.

MediaFlo uses the TMDB API but is not endorsed, certified, or otherwise approved by TMDB. Metadata is provided by TheTVDB; consider [contributing](https://thetvdb.com) or [subscribing](https://thetvdb.com/subscribe). TV information from [TVmaze](https://www.tvmaze.com) is licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). See the [provider logo credits](mediaflo/assets/sources/README.md).

MediaFlo is independent of Plex, Jellyfin, Emby, and Kodi. Plex is a trademark of Plex, Inc. Kodi is a registered trademark of the XBMC Foundation. Jellyfin is the name of the Jellyfin project. Emby is a trademark of Emby LLC.

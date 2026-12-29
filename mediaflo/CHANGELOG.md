# Change notes

## 1.20.4

**Fixes**
- **Plugins up to date, said out loud.** Checking for updates, or **Check plugins now** in Settings → Plugins, now shows a note when your plugins are up to date, as it does for MediaFlo itself.
- **"No module named 'requests'" in the Windows, macOS, and Linux builds.** 1.20.2 and 1.20.3 started faster by loading the module MediaFlo uses for the internet only when it is first needed, and the builds left it out. Checking for updates, metadata lookups, the media server, the plugin list, and plugins that go online, such as metadata sources, failed. The builds bring it again, and each build now checks before release that every module MediaFlo loads this way, and HTTPS's certificates, are there.

## 1.20.3

**Clean up subtitles**
- **Many more OCR errors fixed.** On a test set of 221 errors that Tesseract-style OCR makes in English, French, Spanish, and German subtitles, the usual fixes put right 196, up from 50, and none of 182 correct lines are changed. New fixes, on by default: **Fix known OCR misreadings** (word lists from Subtitle Edit, MIT License, for each language), **Fix look-alike letters** (`tirne` for `time`, `wlth` for `with`, `fiIm`, `0ne`, `5he`, `vvhy`, `fiir` for `für`, using the dictionary and only for a word it does not know, never a name), **Fix quotes and apostrophes**, **Fix spaces around apostrophes** (`don 't`, `l' homme`), **Fix ellipses**, **Fix dialogue dashes**, **Remove stray marks**, **Join words split with a hyphen**, **Fix italics tags**, **Fix ¿ and ¡** (Spanish `iQué?` and `jNo!`), **Merge repeated subtitles**, **Fix subtitles that are too short**, and **Number the subtitles again**. Fix common OCR errors also reads `I'II`, `1O`, `lch`, `Ie`, `Io`, and `weiB`, per language. Each shows by name in the preview and can be left out on its own.
- **Off unless you choose them.** **Restore missing accents**, **Add missing ¿ and ¡**, **Add the space before ? ! ; and :** (French), **Use one kind of ellipsis**, **Fix text in all capitals**, **Close italics on every line**, and **Leave a gap between subtitles**. Remove text for the hearing impaired now also removes `[sounds]` that run over two lines and the dash left on the one line that stays.
- **Fixes to existing fixes.** Fix common OCR errors turned `<i>` into `<I>` and `i.e.` into `I.e.`; it no longer reads tags as text. Fix line breaks now also evens out three lines and a last line with a single word. Spelling no longer changes a name's first letter (`Iggy` to `Piggy`), a word that stops at an apostrophe (`goin'`), or Spanish text, whose dictionary lacks too many ordinary words. Right-click a look-alike letters or accents change to always leave a word alone.

**Check the library**
- **Files left without their video.** Check the library now also lists subtitles (`.srt .ass .ssa .sub .idx .sup .vtt`), `.nfo` files, and images whose video is no longer there. Names are compared the way MediaFlo links them: a subtitle's language and flags (`.en.forced`, `.sdh`) and an image's `-thumb`, `-poster`, or `-fanart` are left off, a stacked video's `-cd1` is too, and a `Subs` folder goes with the videos beside it. A folder's own artwork and `.nfo` files (`poster.jpg`, `folder.jpg`, `season01-poster.jpg`, `tvshow.nfo`, `movie.nfo`) are only listed when the folder has no videos at all. **Move N files left without their video to the trash** asks first, and Undo puts back the ones it can find in the trash (on Linux); **Add N files to the list** takes the subtitles and images MediaFlo can match on their own.

**For plugins**
- **What is stable.** docs/plugin-api-stability.md says which parts of the plugin API are stable and which are provisional, how a plugin checks what the MediaFlo it runs in can do, and which MediaFlo version added each part, from 1.12.4 on. Parts added in 1.18 and earlier are stable and only grow. Parts added in 1.19 (host events, the library's titles, posters in remote panels, sample encodes, the window size in the manifest, and the rest of that list) are provisional, and become stable when 1.21 ships if they have not changed.
- **How a part is deprecated.** It is announced here, under For plugins, and keeps working for at least three minor versions and six months, whichever is longer. From the release that announces it, MediaFlo logs a warning, once for each plugin and part, when a plugin uses it. Nothing is deprecated now.
- **English plurals.** A plugin's `qsTr("%n files", "", 1)` read "1 files" in English. A `locale/en.po` with the English plural forms now gives "1 file"; see docs/plugins.md, Translations.
- **The page is tested.** A test checks its lists against the code: the manifest fields MediaFlo reads, the values in `transcoder.state`, the host methods, the events, and the shared controls.

**Fixes**
- **Batch rename and RenameFlo let go of their window when closed.** Each one stayed in memory, with its own QML engine, until MediaFlo quit, and they filled the terminal with "of null" warnings as it did.

## 1.20.2

**MediaFlo Remote**
- **Less to download.** A phone or another computer showing this MediaFlo now only downloads its state when it changed: each answer carries an `ETag`, and asking again with it gets a short "not modified" while nothing is different, which is most polls. This MediaFlo also builds the state once a second however many devices ask, and the Remote window no longer redraws when nothing changed. MediaFlo Remote 0.3.5 on phones asks this way; older apps and older MediaFlo keep working as before. The protocol is in docs/user-guide.md.

**Under the hood**
- **No more "of null" warnings in the terminal** when AutomationFlo, MediaFlo Remote, or a menu closes, or when MediaFlo quits: their windows unload their QML before they go.
- **Less CPU in the main window.** The main window and the icons on buttons no longer ask Python about every event they get, such as each frame's update and every mouse move; they listen for the theme changing instead, and still follow Light, Dark, and the Omarchy theme and its corners.
- **Smaller Linux, Windows, and macOS builds.** The builds leave out Qt files MediaFlo and its plugins never use: Qt's translations for languages MediaFlo has no catalog for, plugins for boards without a desktop (EGLFS, framebuffer, VNC, evdev input), QML debugging, TIFF, TGA, ICNS and WBMP picture formats, Qt Quick Controls' designer files, PySide6's typing stubs, the GTK 3 platform theme with the GTK libraries it pulled in, and on Windows the software OpenGL renderer (opengl32sw.dll). The Linux folder went from 450 MB to 381 MB.
- **Python 3.15.** The Windows, macOS, and Linux builds now bring Python 3.15 instead of 3.12. When the source install finds no Python 3.10 or newer, it now installs 3.15.
- **Less CPU while idle.** MediaFlo watched every event in the app to keep dialogs over the window they were opened from, so each animation frame and timer anywhere, plugins' windows included, went through Python. It now watches only dialogs. On a setup with automation, sharing, and several plugins in the tray, that was most of the 6% of a core MediaFlo used while doing nothing.
- **A diagnostic report.** Start MediaFlo with `MEDIAFLO_PROFILE=1` to have it write, every minute, what kept it busy: see docs/user-guide.md, Diagnostics.
- **See what MediaFlo runs on.** Settings → About → Tools lists the Python MediaFlo runs on, whether it came with MediaFlo or from your computer, and its Qt and PySide6 versions. `mediaflo-cli --version` prints the same on a second line, handy when reporting a problem.
- **Hidden plugin windows are unloaded.** A plugin window keeps its own QML engine in memory while hidden. One that has been hidden and idle for 10 minutes (nothing running, no files queued, no background work, no update waiting) is now closed and made again the next time it is opened, from the header, the launcher, the tray, another plugin, a watch folder, or Remote access. A plugin that handles host events stays loaded, and so does one with a Remote access panel while another computer has connected in the last 10 minutes. With five plugins loaded and hidden this frees about 43 MB (312 MB to 269 MB). `MEDIAFLO_KEEP_PLUGINS=1` turns it off.
- **A smaller install.** MediaFlo asks for PySide6-Essentials instead of the whole PySide6, which brought Qt WebEngine, Qt PDF and the other add-on modules that MediaFlo and its plugins never import. A fresh source install's Python environment goes from 717 MB to 287 MB. An environment made earlier keeps working as it is; delete `.venv` (or `.venv-windows`) and run setup again to get the smaller one. Plugins can rely on the Essentials modules only: see docs/plugins.md.
- **Faster start.** The window you open now appears before MediaFlo has finished starting: the tray icon, the metadata sources plugins supply, and Remote access follow once it has drawn, and the networking library is loaded when first used. Opened from its app launcher icon, a plugin no longer waits for the main window's file list, which is read when the main window is first opened from the tray, and asks FFmpeg for its encoders and the keyring for its secrets while the rest of MediaFlo is made. Measured from launch until the window is drawn, the median of 10 to 15 starts each: the main window from 0.83 s to 0.60 s, a plugin opened as an app from 1.30 s to 0.92 s, and RenameFlo from 0.96 s to 0.72 s.

## 1.20.1

**Fixes**
- **Windows and macOS builds.** 1.20.0's Windows installer and macOS app didn't build; this release has them.
- **Batch rename at small sizes.** On a narrow window, **Move up** and **Move down** show as arrows, named in their tooltips, so the row fits.

## 1.20.0

**RenameFlo**
- **Batch rename as an app of its own.** **Settings → General → Tools → Add RenameFlo as an app** puts RenameFlo in your app launcher on Linux or your Start menu on Windows. Opening it shows only RenameFlo, empty and ready for files, with MediaFlo kept in the system tray (or handed the request, when it is already running). It has its own icon and taskbar button, and **RenameFlo…** in the tray menu opens it too.

**Batch rename**
- **Opens with no files, and takes files by drag and drop.** Batch rename no longer asks you to select files first. With nothing selected it opens with the same drop area as the file list (**Drop videos or folders here**, with **Add files…** and **Add folder…**). Drop files or folders anywhere over its list, also when it already has files, to add them. Folders are searched with their subfolders for videos, files already listed are skipped, and subtitles and images follow their video as before.
- **Dropped files stay out of the file list.** They are renamed on disk and recorded for Undo, which puts them back without adding them to the list. A dropped file that is also in the list is renamed there too. **Remove from list** takes a row out of the window without touching the file.

## 1.19.9

**Batch rename**
- **Steps clean the original name.** **+ Add step ▾** changes each file's original name (without its extension) before the pattern is used, in the order listed, and `<Original>` puts the cleaned name in the pattern. The pattern starts as `<Original>`, so steps alone clean existing names, a pattern alone builds names from tokens, and both together give names such as `<Original> (<Year>)`. With steps on and no `<Original>` in the pattern, a hint says so, and each row shows the cleaned name in a muted line under its original. The steps: **Replace** (text, or a regular expression with `\1` or `$1` for groups, with Match case; one that isn't valid is explained in its step and skipped), **Remove** (characters, the first or last number of characters, text in brackets, or release tags), **Insert** (at the start, the end, or a position), **Change case** (Title Case keeps small words lower case and short acronyms, lower, UPPER, or Sentence), and **Separators** (dots and underscores to spaces, repeated spaces, trimming). Each step has a switch, can be removed, and can be dragged to a new place.
- **More tokens.** **Insert token ▾** lists `<Title>`, `<Year>`, `<Show>`, `<Season>`, `<Episode>`, `<Episode title>`, `<S00E00>`, `<Resolution>`, `<Video codec>`, `<Audio>`, `<HDR>`, `<Duration>`, `<Folder>`, `<Parent folder>`, `<Created>`, `<Modified>`, and `<Size>`, with formats such as `<Episode:00>` and `<Modified:yyyy-MM-dd>`. A token with no value marks its row **No value** and the tooltip names it. Video details are read in the background. **Restart in each folder** counts again in every folder.
- **Labels.** **Labels ▾** adds the labels from Settings → Filenames to every file renamed, filled in from each video's details, at `<Labels>` in the pattern or after the name. **Keep labels already in the name** (off by default) keeps the old name's release tags such as `1080p`, `[HDR10]`, or `pt1` without repeating a chosen label, where `4K` and `2160p` count as one. The chosen labels stay on the files for a later Apply, and Undo puts the earlier ones back.
- **Problems are shown before you rename.** Each row has a pill and a tooltip for a repeated new name, a name a file that isn't renamed already has, characters a filename can't have, Windows reserved names, a trailing space or dot, an empty name, or a part over 255 characters, and Rename stays off until the included files have none. A path over 260 characters only warns. Files that swap or chain names are renamed through temporary names and put back if one fails, and Undo restores them all with their subtitles.
- **Checkboxes, presets, and size.** A file left out isn't renamed and takes no counter number, and a file whose name wouldn't change is dimmed and skipped. **Presets ▾** saves, loads, and deletes the pattern, counter, steps, sort, labels, and keep switch, and the last setup comes back. The window has the window size button at the top right and remembers the size you chose.
- **Folders from the pattern.** A `/` in the pattern makes a folder, as in `<Show>/Season <Season:00>/<Show> - <S00E00>`. **Folders** start from each file's own folder (the default) or the save location in Settings. Missing folders are made, `..`, absolute paths, and empty folder names are refused in the row, and each folder name is checked like a filename. Subtitles move with their video, the preview shows the folders in a muted tone before the name, and moving to another drive uses MediaFlo's move. Undo moves files back and removes the folders it made if they are empty. **Restart in each folder** counts by the folder a file ends up in. A pattern with `/` can't be used from MediaFlo Remote, which says so.
- **Rename extensions too.** **Extension** keeps each file's own (the default), **Change to…** a new one such as `mkv`, or makes it **Lowercase** or **Uppercase**. Change to applies to the videos being renamed; subtitles and images keep their own extensions, and the case choices apply to them too. A row whose new extension doesn't fit what the file is, such as an `.avi` renamed `.mkv`, gets an **Other format** warning that doesn't stop the rename: only the name changes, not what is inside the file.

**Fixes**
- **Windows fit short screens.** Batch rename and the other large windows size themselves from the room their screen has, below the desktop's bars, and Batch rename can shrink to a minimum height of 520 pixels, so its title bar no longer ends up under a top bar on a 1600×900 screen.
- **Small windows fit their content.** At the Small window size, Batch rename wraps its option rows, counter, and step controls, scrolls its settings when the window is short, and keeps the file list in view, so no button, toggle, or text runs past the window's edge.

## 1.19.8

**All users will see the new setup once after updating to this release.** Many settings and features have been added recently, so MediaFlo opens a short setup the first time it starts after the update, without the disclaimer you already accepted. Skip it from any step, or open it again any time from **Settings → General → Open setup…**.

**Getting started**
- **A setup in four steps.** The first-run welcome is now a short setup: the welcome, disclaimer, and appearance; metadata keys and what applying writes; MediaFlo Remote, with sharing, the firewall step for this computer, and the phone app; and plugins, automation, and AutomationFlo. **Set up** walks through it, **Back** returns, and **Skip setup** closes from any step, keeping what was chosen.
- **Install a plugin from the setup.** The last step shows the plugins available on GitHub with their logos; picking one opens Settings → Plugins with it filled in, ready to install.

**Matching**
- **Files that carry an ID are matched by it.** A movie's or show's ID in an .nfo file beside it (`<uniqueid>`, `<tmdbid>`, `<imdbid>`, `<tvdbid>`, or `tvshow.nfo` in a show's folder), in the video's tags, or in a file or folder name such as `{tmdb-603}`, `[tmdbid-603]`, `{imdb-tt0133093}`, or `[tvdbid-81189]` is looked up directly, with one request that is saved like other answers, instead of searching by name. The result is marked **Very sure** with the reason "ID from its .nfo file", "ID in its tags", or "ID in its file or folder name", so automation applies it. An IMDb ID alone is found through TMDB. For TV, the ID gives the show and the season and episode still come from the filename. An ID for a source that is turned off is ignored, and so is one whose title doesn't fit the name or whose year is more than a year off; MediaFlo then searches by name and the result's reasons say why. Files without IDs match as before.
- **Weak matches say why.** A file in the list whose match has a weak point shows a small pill under its new name, such as **Year differs**, **Runtime differs**, **Title only partly alike**, or **Same title as another result**. Only the most important one shows, with a count when there are more; hover it for every reason and the score. Strong matches show nothing new.
- **Compare results at a glance.** In Choose matches, each result shows the same pills beside its title, so you can compare results without opening their details.

**Automation**
- **Preview a pass.** **Settings → Automation → Preview a pass** looks through the watched folders once without applying anything and lists each file with the match found, its score, and whether it would be applied, left for you to check, or skipped, with the reason: below the minimum score, a title's own minimum, a kind turned off, still changing within the Wait time, already handled, or no match. Copy the report or save it as text. Nothing is moved, written, uploaded, or set aside, so the next look treats every file as new.
- **Report only, don't apply.** A new switch makes the scheduled looks do the same. Automation activity shows "Would apply …" and the like for each file, and files are never touched until the switch is turned off.
- **A minimum score for particular titles.** **Minimum for titles** in Settings → Automation gives a show or movie a minimum score of its own, written as `Dune = 90` or `Dune (2021) = 90`, one per line. It replaces **Apply matches** for that title, higher or lower, in looks and previews, and a preview says when it decided. Settings without these choices behave as before.

**Media server**
- **Emby as a media server.** Choose **Emby** under **Settings → Saving files → Media server**, with its address (port 8096, with or without `/emby`) and an API key from **Dashboard → API Keys**. After each apply MediaFlo tells Emby which files changed, can refresh their metadata and artwork once Emby has them, and **Test connection** and **Check the library** work as with Plex and Jellyfin. Plugins that read the library see `"emby"` as the server's kind.

**Saving files**
- **Remove the tags already inside your videos.** With **Settings → Saving files → What applying writes** set to **Only artwork images and an .nfo file beside it**, the new switch **Also remove tags and artwork already inside the video** (off by default) removes the title, tags, and cover art inside each video when it is applied, so only the .nfo file and images beside it describe it. Turning it on asks twice, because videos applied from then on, including by automation, lose what players and media servers read from inside them. An MKV loses its global tags, title, and image attachments, keeping fonts and other attachments; an MP4 or M4V loses its tag items, cover included; other kinds, such as .avi, are left as they are with a warning. The picture, sound, subtitles, and chapters aren't touched, **Review changes** says "Removes the tags and artwork inside the video" for each file, and **Undo** puts the tags and cover back. The setup doesn't offer it.

**Remote access**
- **Tailscale and the local network are separate switches.** Settings → Remote access has **Over Tailscale, from anywhere** and **On my local network**; either one shares this MediaFlo. Sharing on the local network no longer needs the Tailscale switch on, and with Tailscale off, computers on the tailnet are refused. Setups that already share keep working as before.

**Settings**
- **Quick actions beside each page's title.** Plugins has **Install or update…**, Automation has **Preview a pass**, and Remote access has **Show QR code** and **Copy pairing code** at the top right, so they stay in reach however long the page is. They're still in their cards too.

**Plugins**
- **Installed plugins come first.** Settings → Plugins now opens on **Use plugins**, which turns every plugin on or off (it was **Enable local plugins**, further down), then your plugins, with **Check plugins now**. The folder of local plugins is now **Install a plugin → From a folder**, beside the other ways to install, and the rest of that card is **How plugins look and work**.
- **A list of plugins inside MediaFlo.** Settings → Plugins → **Available plugins** lists a short, curated set of plugins you don't have yet, each with its logo, name, category, and what it does. **Install** uses the same GitHub install as **From GitHub**, and one that needs a newer MediaFlo shows **Needs MediaFlo** and the version. Once any plugin is installed the list starts folded; click its title to open or fold it, and MediaFlo remembers. **Browse plugins** still opens the full list on GitHub.
- **Works offline, and stays current.** The list ships with MediaFlo. When Plugins opens, MediaFlo also reads the newest list from GitHub in the background, and keeps the built-in one if it can't.
- **The setup's plugin step reads the same list**, so the two always agree.

**Languages**
- **Español and Deutsch.** The interface now comes in Spanish and German as well as English and French. Choose **Español** or **Deutsch** under **Settings → General → Interface language**; the change applies the next time MediaFlo opens. Plugins that ship a Spanish or German catalog (`locale/es.po`, `locale/de.po`) show in that language too, and any plugin without one stays in English.

**For plugins**
- **Host events.** A plugin's window can react to what happens in MediaFlo without polling. Connect to `transcoder.hostEvent(name, details)` and check `transcoder.state.events`. `filesAdded` gives the paths added to the list, `filesApplied` each applied file's old and new path, kind, title and year or show, season and episode, and matched ID, `automationPass` a summary of an Automation pass with its files, and `pluginFinished` that another plugin's action, queue, or file send finished. Events reach windows that are open or hidden, a handler that fails doesn't affect MediaFlo, and a manifest's new `events` list asks for only some. See docs/plugins.md, Host events.
- **The library's titles.** `transcoder.queryLibrary({offset, limit, kind})` in QML and `host.library_titles()` in an adapter give MediaFlo's own index of the shows and movies in the save location, with each one's title, year, folder, and collection, a page at a time, so a plugin needn't scan the folders. Check `transcoder.state.libraryTitles`. See docs/plugins.md, The library's titles.
- **Get a plugin listed.** Add an entry to `plugins.json` in MediaFlo's repository with a pull request. See docs/plugins.md, The plugin index.
- **A starter plugin.** docs/plugin-template/ is a small working plugin to copy: a window using the shared controls, a Python worker, a French catalog, and a README on running it as a local plugin and releasing it.

**Fixes**
- Closing Settings or a plugin's window no longer prints "Cannot read property … of null" warnings in the terminal.

## 1.19.7

**For plugins**
- **Posters and details pages in a plugin's remote panel.** A plugin that checks `transcoder.state.remoteRich` can describe its panel with `layout: "posters"`, give items an `image`, `badge`, `percent`, and `opens`, and answer a new `"details"` request with a page of its own: backdrop, poster, title, badges, text, sections of facts and rows, and actions. Images must be JPEG or PNG files in the plugin's data folder. See docs/plugins.md, Remote control.
- **Release candidates.** A plugin's manifest can give its stage as `"rc"`, shown as an RC badge in Settings → Plugins, as ALPHA and BETA are.

**MediaFlo Remote**
- **Poster grids and details pages.** A plugin panel that asks for posters is shown as a grid of tiles with the poster, title, a badge, a percent ring, and its status. Items with a page open it, with Back, the backdrop faded behind the top, facts, rows, and the page's buttons. Panels that don't ask for posters look as before. Needs MediaFlo 1.19.7 on both computers.

## 1.19.6

**Saving files**
- **Choose what applying writes.** Settings → Saving files → What applying writes picks one of: tags and artwork embedded in the video only; embedded, with artwork images beside it; embedded, with images and an .nfo file; or only images and an .nfo file beside it, which leaves the video itself unchanged. It takes the place of the .nfo and sidecar artwork switches, and starts as they were set.
- **Without embedding, the video isn't written to.** Applying renames or moves it and writes its .nfo file and images, and Review changes says the tags inside it stay as they are. Keep MP4s fast start still applies: an MP4 that isn't fast start is written again with its index first, its tags and artwork as they were. Undo removes the .nfo file and images and leaves the video's tags alone.

## 1.19.5

**The file queue**
- **Subtitles and images go with the video they're named for, from the start.** **Put subtitles and images with the video they're named for** is on unless you turn it off, and has moved to Settings → File queue → When files are added.

**For plugins**
- **Plugins can keep their data in SQLite.** The Windows, macOS, and Linux builds now include Python's sqlite3 module, which plugins that keep a database need, and each build checks it's there before it's released.

## 1.19.4

**Your media server**
- **Refresh metadata and artwork after the scan.** With **Refresh their metadata and artwork after the scan** on in Settings → Saving files → Media server, MediaFlo waits for Plex or Jellyfin to finish scanning the files it applied, then has the server reload their details and artwork, and their shows' and seasons', so new posters, backdrops, and .nfo files show at once.
- **Analyze them too (Plex only)** has Plex read the files' codecs, resolution, and audio again, as after removing audio tracks or making an MP4 fast start.

**The file queue**
- **French everywhere again.** The file queue's column headings, the Match, Metadata, and Artwork tabs, and a few artwork hints and field names showed in English with MediaFlo in French. They are in French now.
- **Subtitles go with the video they're named for, before matching.** With **Put subtitles and images with the video they're named for** on, a subtitle or image listed on its own, such as one in a Subs folder, that has a video's name without its language and flags goes with that video as soon as it is added, ignoring case: Subs/DUNE (2021).EN.srt goes with Dune (2021).mkv. Before, both had to be matched first.

**For plugins**
- **Your libraries, for plugins that look over them.** A plugin's worker can ask where the library is: MediaFlo's save location and collections, and the libraries the media server chosen in Settings → Saving files reports (Plex or Jellyfin), with their folders as this computer names them.
- **A plugin can open Large the first time.** Its manifest can ask for its window's first size; after that MediaFlo remembers the size you leave it at.
- **Plugins in your language.** Plugins can come with their own translations, and show in the language chosen in Settings → General → Language, as MediaFlo does.
- **File sizes in plugins follow Settings → General → Appearance**, in decimal (GB) or binary (GiB) units, and change in every open plugin window when the setting does.

## 1.19.3

**Matching**
- **Already correct.** A matched file whose name, folder, subtitles, tags, and artwork already are what the match gives says **Already correct**, with a filter of its own, so review covers only real changes; one that only needs its tags or artwork written says **Tags only**.
- **Use for the rest of this show.** In Choose matches, once the right show is picked for one episode, one button gives it to the other files of that show in the window, from the same name or folder. Each keeps its own season and episode.
- **A movie's length counts.** When several results have the same title, a result whose length is close to the file's scores higher and one far off lower, as the score's reasons say. Extended cuts aren't marked down.
- **Work offline.** Every answer TMDB, TheTVDB, and TVmaze give is kept, without your keys, and used when they can't be reached. **Work offline** in Settings → Matching & metadata doesn't go online at all; saved answers can be cleared there, and ones older than 90 days are removed.

**Your library**
- **Refresh Plex or Jellyfin after applying.** Settings → Saving files → **Media server** takes the server's address and token (kept in the keyring), with **Test connection**. After each apply MediaFlo asks the server to look at the files it changed; Review changes says it will, and a note says how it went. **Server path** is for a server that sees the save location under another name.
- **Check the library.** **More ▾ → Check the library…** looks over the shows and movies in the save location for an episode there twice, gaps in a season, an episode in another season's folder, an episode without a season and episode, a movie folder with more than one copy, and a year that differs from its folder. Nothing is changed; the files can be added to the list to match again.

**The file queue**
- **Filter rules.** Besides words, the filter takes rules such as `codec:hevc`, `res:2160p`, `audio:dts`, `hdr:dv`, `lang:fra`, `length:>90`, `size:>4g`, `score:<70`, `kind:tv`, `season:2`, `ext:mkv`, or a pattern between slashes, `/S0[12]E/`. Select all then picks just the files that fit.
- Settings → File list is now **File queue**, as the queue is called everywhere else.

**AutomationFlo**
- Pointing at any plugin draws its arrows in its own color, Subtext's orange and Spindle's gray included. An arrow needing a look keeps its orange and ⚠.

## 1.19.2

**Encoding for plugins**
- **AMD and Apple GPUs.** Encoding can use AMD graphics (VAAPI on Linux, AMF on Windows) and Apple's VideoToolbox, besides Intel and NVIDIA. Plugins are told which encoders this computer can use, and an AMD GPU that can't encode the chosen codec, such as AV1 on older cards, is reported before the queue starts.
- **Sample encodes.** A plugin can encode 30 seconds from the middle of a file to show how big it comes out and how it looks beside the source.
- **Outputs already there.** A plugin can choose to skip those files, add a number to the new name, or replace them, besides asking as before.
- **Sizes.** Plugins see each file's size, about how big an average-bitrate encode comes out, and how big each file came out.
- **Update a preset** with new settings, keeping its name.
- Audio formats read the everyday way in encoders' file summaries, such as AAC for "LC" and Dolby Digital (AC-3) for ac3.

## 1.19.1

- **Pairing a phone works before saving.** Turning sharing or local network access on or off in Settings → Remote access, showing the QR code, copying the link, and making a new code while the QR code shows put sharing to use at once, so a phone scanning the code can connect without pressing Save first.
- **MediaFlo Remote on a phone can use this computer's colors**, such as an Omarchy theme's, not just light or dark: MediaFlo sends the colors its theme is mixed from (MediaFlo Remote 0.3.1).
- Settings → Remote access names Flow ▾ as the way into MediaFlo Remote.

## 1.19.0

**AutomationFlo**
- The first time it opens, a card says how to read it; **?** brings it back. **Simplify** leaves out what is turned off, so only what happens now is drawn. With no watch folders and no plugins, it offers **Set up Automation** and **Add plugins**.
- A plugin at work shows what it is doing and how far along on its tile, and files move along every arrow it uses, the long ones across lanes included.
- Watch folders count as off while none are chosen.
- Screen readers hear each tile's state in words and where it sends files, and activating a tile opens its card.
- Flow ▾ works out what needs a look at most every two seconds, so many plugins don't slow the window, and its tooltip just says what it holds; its menu says what needs a look.

**MediaFlo Remote window**
- A pill beside the computer's name says how it is reached: **Local network**, **Tailscale**, **Connecting**, or **Not answering**. **Test connection** in the gear menu says how it answered and how quickly, and pointing at a computer's button says when it last answered.
- The **File queue** has a search box and filters for files needing a look, matched, or not. MediaFlo 1.19.0 on the other computer searches its whole list, past the first 500 files.
- In a window 1200 pixels wide or more, a file opens beside the list; turn off **Side by side** to have it fill the window.
- A file's page starts with what applying does in one line, such as *Applying: renames · moves · writes 6 tags · saves 2 server images*. Its cards stay open or folded as you left them, and its poster shows large when clicked.
- Keyboard shortcuts as in the main window: **Ctrl+A**, **Delete**, **Ctrl+M**, **Ctrl+B**, and **Ctrl+Return**, with **Ctrl+1** to **Ctrl+3** for the tabs and **F5** to refresh. Settings → Keyboard shortcuts lists them.
- A plugin at work says once, above its actions, that some wait until it is done.

**Settings**
- **Show notifications** in Settings → General → In the background, on until turned off, decides whether MediaFlo and its plugins show desktop notifications.
- Each plugin's on and off switch in Settings → Plugins leads its line, so the switches line up; the Plugins ▾ launcher says how many plugins are turned off.

**For MediaFlo Remote on phones (0.3.0)**
- The remote state takes a search, a filter, and a limit, and says how many files match and whether this MediaFlo is light or dark. See `mediaflo/remote.py`.

## 1.18.4

- **AutomationFlo** draws how files move into, through, and out of MediaFlo on this computer, in five lanes: where they come from (watch folders, files you add by hand, a plugin's disc drive or watch folder), the plugins that prepare them, MediaFlo, what sends them on (media server artwork, an upload plugin such as Courier), and where they end up. Solid arrows happen on their own, dashed gray ones by hand, dashed blue ones bring titles and artwork, and orange ones need a look, such as a missing watch folder or a plugin that isn't taking files; moving dots mark work going on now. Point at a tile, or click it, to make its arrows stand out in a plugin's own color. A tile's card says what it does, lists its folders, which open in your file manager, and goes straight to where it is set up; opening a plugin from there opens its settings. Open it from **Flow ▾ → AutomationFlo…** or Ctrl+Shift+F, in a window with MediaFlo's size button, or small in **Settings → Automation & history → AutomationFlo**. MediaFlo Remote 0.2.4 shows it on the phone.
- Plugins describe their own part of AutomationFlo with a `"flow"` in `plugin.json`, read from their saved settings, or with `transcoder.setFlow()`; a route a plugin has turned off isn't drawn, and its card names it instead. Spindle 0.4.3, TME 0.8.4, Subtext 0.4.5, Courier 0.6.6, and AniMatch 0.3.2 do. See AutomationFlo in the plugin guide.
- **Flow ▾** at the top of the window holds AutomationFlo and MediaFlo Remote, in place of the MediaFlo Remote button. It shows a green dot while other computers can connect and an orange one while something in AutomationFlo needs a look. Undo keeps its own button.
- **Plugins ▾** replaces the More plugins menu: it shows the other plugins' icons, and opens a launcher with every plugin, what each is doing, and a pin to give one its own button in the header. Clicking a plugin opens it. Drag plugins around the launcher to reorder them, or out onto the header to give one a button.
- **Turn a plugin off without removing it** with the switch beside it in **Settings → Plugins**. A plugin that is off has no button, takes no part in Automation, metadata, or uploads, and AutomationFlo and MediaFlo Remote leave it out, until you turn it back on.

## 1.18.3

- **Refresh** in the MediaFlo Remote window has a refresh icon instead of the search one.
- On the MediaFlo Remote window's file page, a card's title no longer turns white when the pointer is over it; it lightens a little, as other lists in MediaFlo do.
- **Remote access keeps its secrets in the system keyring**, as MediaFlo already does with your TMDB and TheTVDB keys: this computer's pairing code, the private key of its local network certificate, and the pairing codes of the computers the MediaFlo Remote window connects to. They are moved out of MediaFlo's settings the first time they are read. Without a keyring, they stay in settings as before, and MediaFlo's log says so.
- **Downloads are checked against their SHA-256.** Plugin releases and MediaFlo's own updates must match the SHA-256 GitHub records for each release file, shown beside it on the release page. A file that does not match is removed and refused.
- A plugin slow to answer a question from its window, such as listing a large folder, no longer freezes MediaFlo: plugins' quick questions run away from the window and are given two seconds.
- MediaFlo Remote on another device no longer shows one file's search results or artwork for another file added later in its place.
- With a long queue, MediaFlo Remote lists the first 500 files and says how many there are, so looking at a busy computer every few seconds stays quick. A file's artwork is sent once, not on every look.
- MediaFlo Remote's file cards say the same thing on the phone and in the MediaFlo Remote window, as MediaFlo now words them.
- A plugin written for a newer plugin API says to update MediaFlo, instead of that its manifest is invalid. Plugin windows can read `transcoder.state.mediafloVersion` and `pluginApi`.
- French settings paths say **Paramètres** throughout, as the Settings window does.
- For contributors: French is in a gettext catalog, `mediaflo/assets/locale/fr.po`, instead of `i18n.py`; the plugin host API is in `plugin_host.py`; MediaFlo Remote's window is split into a QML file per page; and a test checks that every theme color the QML names exists.

## 1.18.2

- **The welcome screen introduces MediaFlo Remote.** Turn on sharing over Tailscale or your local network, get the app for iOS and Android, or choose **Pair a phone…** to go straight to the QR code under Settings → Remote access.
- **Review changes shows a dot beside each change,** as MediaFlo Remote does: blue for a change, orange for a warning, and red for what replaces a file already there.
- **MediaFlo Remote asks before applying files that would replace one.** On a phone or another computer, applying a file that replaces one already at its destination, or artwork already there, now asks first and then replaces it, instead of leaving the file to apply on this computer.
- **MediaFlo Remote has the Artwork tab's Save switches:** show and season posters, backgrounds, clear logos, banners, square art, and landscape art for media servers, on each file's page.
- The MediaFlo Remote window's file page is laid out like the phone's: the poster, what the file is, and **Apply this file** on the left, and its parts as cards that fold to one line on the right. Metadata is a table of what changes, artwork shows at its own shape, and **Grab frame…** takes a frame from the video on that computer. A narrow window stacks it as the phone does.
- The MediaFlo Remote window scrolls with the mouse wheel as the rest of MediaFlo does, and its lists keep their place as they refresh every few seconds instead of jumping back to the top.
- MediaFlo Remote calls its second tab **File queue**, as MediaFlo does.
- On Linux, **Settings → Remote access** shows the ufw command that lets your local network reach MediaFlo, with a Copy button. Many Linux desktops turn ufw on, and it drops connections from phones without saying so.
- Posters and artwork from sources that give plain `http` addresses load on phones, which only load `https` images.

## 1.18.1

- **Remote access on your local network.** Under **Settings → Remote access**, **Also let devices on my local network connect** lets phones, tablets, and computers on the same Wi-Fi or wired network connect, with or without Tailscale. These connections use HTTPS with a certificate MediaFlo makes for this computer. The QR code and pairing link carry the certificate's fingerprint, so MediaFlo Remote trusts only this computer. A device given the address by hand first asks this MediaFlo to prove, with the pairing code, that the certificate is its own, and sends the code only after that. Plain HTTP is still answered only over Tailscale, so older phones and computers keep working there. On Windows, **Allow through Windows Firewall** lets in the local network too once this is on.
- The MediaFlo Remote window connects to a computer's local address, such as `192.168.1.20` or `nas.local`, over HTTPS in the same way.
- MediaFlo Remote on a phone shows the **poster** of each matched file's show or movie, and of each search result in **Search again** and **Review matches**.
- **Grab frame** from MediaFlo Remote on a phone: choose a moment in the video with a preview, and the frame is taken here at full resolution as the file's artwork, as **Grab frame…** does on the Artwork tab.

## 1.18.0

- **MediaFlo Remote shows each file before it is applied.** Choose a file on the File list to see what it is matched to and from which source, with the same banner and card as the Match tab; what applying will change, as Review changes lists it; its new name; the metadata that will be written; its artwork; and its subtitles, named for the new name.
- From there you can **search again** with another search, kind, season, or episode and use another result, **rename** the file, choose **the match's artwork, the file's own, none, or another image** the source has, and fix a subtitle's **language, CC/SDH, or forced** flag. Nothing is written until the file is applied, and looking at search results leaves its match alone until you use one.
- **Match ▾ → Review matches…** on the File list searches the selected files and lets you choose the match for each, from every source, before using them, as Match selected does here. **Match top results** matches them with the top result, as before.
- The File list in MediaFlo Remote says which source each match came from beside its score.
- **Batch rename…** on MediaFlo Remote's File list renames the selected files there from one pattern with a counter, as Batch rename does here: insert the counter or the original name, set its start, digits, and step, sort or move the files to number them in order, and see every new name and subtitle before renaming. It starts from the show's name the files give, renames in the write queue, and is recorded for Undo on that computer.
- Searching or downloading artwork from another computer never opens a message on this one: problems are told to the other computer instead.

## 1.17.5

- Remote MediaFlo is now **MediaFlo Remote**, with its own icon: MediaFlo's tile with the signal arcs of the remote button in its corner.
- **MediaFlo Remote for phones and tablets**: an app for iOS and Android that does what the MediaFlo Remote window does, in testing at [MediaFlo-Remote](https://github.com/mjtappert/MediaFlo-Remote/releases). Under **Settings → Remote access**, **Pair a phone or tablet** shows a QR code to scan with it, and **Copy link** copies the same pairing link to paste or send to your device. Both hold the pairing code, so the QR code stays hidden until you show it.
- Plugins with their own symbol show it in MediaFlo Remote on other computers and phones, even where the plugin isn't installed.
- Plugins can share a folder only they can see, such as on their server, for MediaFlo Remote to browse: **Browse…** beside it lists the folders there to choose from. Courier 0.6.5 uses this for its upload folder. See Remote control in the plugin guide.
- MediaFlo Remote shows what an action changed as soon as it is done, instead of on its next look a few seconds later.

## 1.17.4

- Remote MediaFlo shows plugins in their own colors and icons when the other computer runs an older MediaFlo, using the same plugins installed here, instead of showing them all in blue.

## 1.17.3

- Remote MediaFlo has its own button beside Undo at the top of the main window, and **Ctrl+Shift+R** opens it. A green dot on the button shows that other computers can connect to this MediaFlo.
- The Remote MediaFlo window was redesigned to match the rest of MediaFlo. Its buttons no longer get cut off in the standard size, empty and connecting states have proper cards, and a button at the top right switches between standard, large, small, and full-screen sizes, as in other MediaFlo windows.
- Refresh and a menu for editing or removing the computer replace the row of buttons over the other computer's name.
- On the Plugins tab, related plugin actions share a menu, such as **Rip ▾** for ripping selected titles, the main feature, or all titles, and actions beyond the first few wait in **More ▾**. Actions that can't be used yet say why beneath the buttons.
- Each plugin on the Plugins tab shows its icon in its own color, as on its button in the main window.
- Text on the Plugins tab wraps instead of being cut off: plugin names and status, the activity, settings, and queue. In a narrow window, the plugin list becomes a row across the top.
- Under Settings → Remote access, the pairing code has its own labeled line.

## 1.17.2

- Fixed MediaFlo 1.17.0 and 1.17.1 not opening once **Let my other computers connect over Tailscale** was turned on. A problem sharing this MediaFlo is now shown under Settings → Remote access instead of stopping MediaFlo from opening.
## 1.17.1

- On Windows, **Settings → Automation & history → Remote access** has an **Allow through Windows Firewall** button. Windows Firewall drops connections from other computers to MediaFlo without saying so, so Remote MediaFlo could not connect even with Tailscale working. The button asks for an administrator's permission once, then lets in only computers on your Tailscale network, on MediaFlo's port.
- When the other computer does not answer, Remote MediaFlo now says to check that Remote access is on there and, on Windows, that MediaFlo is allowed through its firewall, rather than suggesting Tailscale is not connected.
- Remote MediaFlo keeps its title, computers, and status together at the top of the window while it connects or a computer is being added, instead of spreading them down the window.
## 1.17.0

- **Remote MediaFlo**: see and control MediaFlo on another of your computers, such as a home server or a virtual machine, over Tailscale. Turn on **Settings → Automation & history → Remote access** on that computer and copy its pairing code, then choose **More ▾ → Remote MediaFlo…** here and add it by its Tailscale name or address. From there you can follow its automation, run a look now, pause or resume it, and try a waiting file now; match, apply, and remove files in its file list; and pause, resume, or stop what its plugins are doing.
- Plugins can be controlled from another computer too. A plugin that supports it shares its queue, a few of its settings, and its main actions, such as adding files, which are chosen from that computer's folders, and starting work. **Let them control plugins too** under Remote access turns this off, leaving other computers to only see what plugins are doing and pause or stop it. Plugins that aren't running there can be started from afar, out of sight.
- Plugins can describe what they offer from another computer and act on what the user does there; see Remote control in the plugin guide.
## 1.16.2

- Plugins with a queue can remember it between sessions: the videos waiting in it come back the next time with their edits and the plugin's own settings for them. Videos changed since are scanned again, and ones that are gone are left out with a note saying so.

## 1.16.1

- A plugin that was handed work by another can now tell it the work failed or was stopped, even when it made no files, so the plugin that asked stops saying the work is still going and shows why.
- Encoder plugins can keep choices of their own in their presets and saved defaults, such as whether to hand subtitles to another plugin when the queue starts.
- Encoder plugins can keep, as best they can, only the subtitles in the languages of the audio being kept, so a film kept with French and English audio keeps just its French and English subtitles. Subtitles without a language are kept, and so are all of a file's subtitles when its audio has no language.
- Plugins can tell whether another plugin is installed and on, so they can leave out options that need it.

## 1.16.0

- Plugins can hand work to each other and get the results back. Files one plugin sends another can carry a note of what they are for, such as which tracks to read or which video they belong to, and a plugin can open another's window so you can review what it made.
- Encoder plugins can save subtitles beside an encode as files of their own, named after it, such as `Film.en.srt` and `Film.en.forced.srt` beside `Film.mp4`, instead of putting them inside it. Subtitles that arrive before the encode is done wait for it. Sent again, for example after you corrected them, they replace the copies MediaFlo made, but never a file that was already there.

## 1.15.7

- The update offers now show what they update: MediaFlo's icon when a new MediaFlo is available, and each plugin's own coloured logo when plugin updates are.

## 1.15.6

- Plugins can draw tabs like the Match, Metadata, Artwork, and Subtitles tabs, with a new shared **TabStrip** control, so a plugin's sections read as tabs rather than buttons. A tab can show a count beside its name, and the tabs can be changed with the arrow keys.

## 1.15.5

- A new **Button labels** setting in Settings → General → Appearance chooses how buttons look: **Icons and labels**, the default, **Icons only**, where each button's name shows in its tooltip, or **Adaptive**, which shows labels while they fit and drops them as the window narrows; the empty file list's add and scan buttons always show just their icons in it. Plugin windows follow it too. A button that opens a menu keeps a small ▾ beside its icon, so Match all and Add stay apart from plain buttons, and with plugin buttons as icons the top bar fits three plugins before **More ▾** instead of one. That is always so with Icons only, on by default with Adaptive, and can be turned on with labels too, with **Show plugin buttons as icons only** in Settings → Plugins.
- Plugins can be reordered by dragging their buttons at the top of the window: sideways, onto More to move one into its menu, or out of the More menu, where entries can also be dragged up and down.
- Buttons in MediaFlo and its plugins show their tooltips again on desktops that report no hover support, such as some Wayland sessions, so a button showing only its icon still names itself.
- The tooltip of a button showing only its icon now gives just its name, such as **Remove**, **Sort**, or **Settings**, rather than a longer description.
- The shared plugin buttons shorten a label that doesn't fit, ending it with an ellipsis.
- **Remove** above the file list now shows a trash can instead of a cross, and **More ▾ → Clear queue** a trash can with lines beside it, so the two read apart when buttons show only icons. **Unmatch** in the Match tab gets a broken-link icon, so it also shows only its icon with Icons only and in a narrow window with Adaptive.
- **Labels**, **Episode order**, and **Clean up subtitles** in the **More** menu no longer stay greyed out after the menu was opened while MediaFlo was busy, such as while it read files just added.
- The welcome screen shown the first time MediaFlo opens now lets you pick the theme and button labels, with a preview of the buttons.
- Double-click a file's name in the file list to change it. A file not matched yet is renamed on disk right away, with its matching subtitles when the Subtitles page renames them with videos, its search is read again from the new name, and Undo can put it back. For a matched file, this changes the name it will get when you apply. Enter or clicking away keeps the name, and Escape leaves it as it was.

## 1.15.4

- Automation now picks up subtitles that turn up in a watched folder on their own, such as ones a plugin writes to a folder of its own after their video was put away. Each is matched like a video and moved beside its movie or episode in the library, under the same rules as videos. A subtitle beside its video in a watched folder still goes with that video.
- The Clean up subtitles window has a menu beside its search box that lists each kind of change with how many there are, and leaves the kinds you untick out of the list. Line breaks, for one, change most two-line subtitles and can bury the fixes worth checking. Changes left out of the list are still made. Plugins that open this window get the menu too.
- Encoder plugins can ask for interlaced videos to be deinterlaced automatically. A video counts as interlaced when its field order says so, or when it is PAL or NTSC standard definition with no field order given. A video with its own deinterlace setting keeps it.

## 1.15.3

- When an apply fails, its message now says which step failed, such as copying a video to its folder, writing its tags, or giving the copy its name, instead of only the system's error.
- On Windows, opening a file MediaFlo has just written is tried again for a few seconds if it is refused, as happens while a virus scanner or a NAS briefly holds a new file.
- Moving files between two shared folders on the same NAS no longer fails with "[WinError 17] The system cannot move the file to a different disk drive". Each drive letter or share now counts as its own drive, so the file is copied across with progress.
- The frame grabber's slider and the Square crop size slider can be dragged again. Only their buttons and keys moved them before.
- The Collections and Watch boxes in Settings, and the subtitle correction box, show their scroll bar along the right edge when the text is long, instead of a grey dot in the top-left corner.

## 1.15.2

- Applying to a network share that hides files starting with a dot, such as a Synology NAS used from Windows, no longer fails with "Permission denied" on a `.mediaflo-` temporary file.
- Copying a read-only file no longer leaves a read-only copy that MediaFlo then can't finish writing.
- Files already at the destination that you choose to replace now go to the trash by default instead of being deleted for good. A new switch in Settings → Saving files, **Move replaced files to the trash**, on by default, chooses this, and Review changes has a switch to change it for one apply. If a replaced file can't go to the trash, it isn't replaced. On a network share, the share's own recycle bin keeps it, if it has one.

## 1.15.1

- Each plugin's progress pill at the bottom left now opens that plugin's own controls, and hovering it shows only that plugin's card. Before, every pill listed all plugins.
- A new **Updates folder** under Settings → Plugins. **Check plugins now**, and the update check at startup, also look there for release .zip files of plugins you have installed, and offer to install newer ones. Plugins from private repositories, which can't be checked on GitHub, stay up to date this way. Other .zip files there are left alone.
- When a plugin can't be checked on GitHub, MediaFlo now says why and points to the updates folder.
- When a plugin that backs up discs names the clips on a backup, such as marking them as episodes, encoding a disc backup uses those names for its files. It also encodes every named clip, including short ones it would otherwise leave out as extras. The disc's own files aren't changed.
- Quitting while background work is finishing no longer logs a spurious error.

## 1.15.0

- Plugins can send files they finish to another plugin, such as handing finished files on to be worked on next. Both sides are off until you turn them on: the sending plugin needs a place chosen to send to, and the receiving plugin must be set to accept files from other plugins. The status line says what was sent where.
- A new switch in Settings → Plugins, **Keep plugins from sending files to each other**, on by default. While it is on, no plugin can hand files to another. A plugin that works with others asks before it is turned off, in MediaFlo's own words, and can't turn it off itself.

## 1.14.9

- A new switch in Settings → Subtitles, **Put matched subtitles and images with their video**, off by default. When it is on, a subtitle or image listed on its own that is matched to the same name as a video beside it, or in the folder just above, leaves the list and goes with that video, keeping the language and flags chosen for it, and is renamed and undone with it.
- **Clean up subtitles** and **Correct** can show the picture a subtitle was read from, when a plugin that reads picture subtitles provides one, so you can check the text against it. Switch between the picture as it was on screen and as it was read, or hide the pictures.
- In Settings → Plugins, **Check plugins now** sits at the top of Installed plugins, so it's no longer below a long list of plugins.

## 1.14.8

- Plugins that make subtitles can follow MediaFlo's subtitle settings and naming: they can read your default subtitle language and renaming choices, tell whether a subtitle is CC/SDH or forced the way MediaFlo does, from its name or its text, and name subtitles as MediaFlo would.
- Key results, such as files added, applied or undone, labels or fields changed, or a plugin failing to load, now show in a short note that floats above the footer and fades away, instead of only in the faint status line.

## 1.14.7

- Plugins can do their own work on files, such as reading or converting them, in the background without becoming a place to send files. Their progress shows in the plugin's window, and quitting MediaFlo asks first while they work. This background work can use the same FFmpeg and FFprobe as MediaFlo.
- Plugins that make subtitles can open them in **Clean up subtitles**, with the fixes that suit them already ticked, so you can review and correct them there, with Undo.

## 1.14.6

- An empty file list is simpler: an icon, a title, and Add files and Scan folder buttons, centred in a dashed outline that lights up while files are dragged over it. The column headings wait until there are files.
- While no plugins are installed, a "Do more with plugins" link under the empty file list opens Settings → Plugins, like the Add plugins button. A new switch there, **Suggest plugins while none are installed**, hides both.
- The Add plugins button is outlined rather than filled, so it no longer outweighs the buttons for your files.
- Settings → Plugins has a **Browse plugins** button that opens the list of available plugins, with the repository to enter for each.
- Plugins' empty-list messages can be drop targets too, drawn and lit up just like MediaFlo's empty file list, and can end with a small link.

## 1.14.5

- Plugins can take files dropped on their windows. Dropped files and folders join the plugin's queue just as they do when added with its buttons, and plugins that do something else with files, such as uploading them, can use the dropped files directly.
- Updating a plugin no longer needs a restart. Its open window reloads with the new version once its current work and queue are done; until then it keeps working, and MediaFlo says when the new version takes over.
- Settings → Plugins is tidier: each plugin's version sits beside its name, its buttons line up at the right of its heading, and they shrink to icons in a narrow window. The page also shows the new version straight away after an update installed from the update check.
- Drop-downs in Settings share one width, so they line up down each page.
- Plugins can use MediaFlo's own controls: buttons, fields, drop-downs, switches, cards, status dots and pills, empty-list messages, a history grouped by day like Automation's, and the split view between the file list and details, which the main window now uses too. Plugins built with them look and behave like MediaFlo, and get its fixes and theme changes.
- Status colours have one set of names for MediaFlo and plugins: good, warning, bad, info, remote, and muted.
- A plugin's About (i) button can come from MediaFlo, titled with the plugin's name and version, linking its repository, and offering its update when one is available.
- Plugins can show short notes at the bottom of their window, which fade on their own, or show in the status line while the window is hidden.
- Metadata plugins can answer quick questions from their window, such as how much they have cached, or clear their cache.
- Plugins can name the oldest MediaFlo version they work with. An older MediaFlo then refuses to install or update them and says which version they need, instead of opening a broken window.
- Plugins can size their windows exactly, for example widening them for a second pane, and set their smallest size.

## 1.14.4

- On Windows, MediaFlo no longer runs PowerShell or changes your taskbar pins to keep plugin app shortcuts up to date. It writes its Start menu shortcuts itself, and only when they need changing. Windows security flagged that pattern after 1.14.3 and removed MediaFlo. If a plugin pinned to the taskbar opens a second button, unpin it and pin it again from the Start menu.

## 1.14.3

- In Settings → Plugins, a plugin's repository field now shrinks to make room for its buttons, so Add as app or Remove app and Remove stay on the same line instead of Remove wrapping below.
- On Windows, a plugin that can be used as an app now has its own taskbar button, with its own icon, instead of being stacked under MediaFlo's. Pinning it to the taskbar opens the plugin. Plugin windows also show the plugin's logo as their window icon.
- The Clean up subtitles window has the same window size button as plugin windows, at its top right, in place of the Full screen button at the bottom left: Small, Standard, Large, Maximize, or Full screen (F11). It still opens large.

## 1.14.2

- **Plugins as apps.** A plugin made to work on its own, such as Courier, can be added to your app launcher (the app menu on Linux, the Start menu on Windows) with its own name and icon. Opening it there shows only the plugin's window, with MediaFlo waiting in the system tray; closing the window leaves MediaFlo running there. MediaFlo offers this the first time such a plugin opens, and Settings → Plugins has an Add as app button beside it.
- Only one MediaFlo runs at a time. Starting it again, from the app launcher or a plugin's app entry, brings the running MediaFlo forward or opens the plugin, instead of starting a second copy.
- The status line no longer grows a row for each task or the file writes, which pushed the window's contents up. The task's progress, Cancel, and the file writes now sit in the status line as compact pills, beside plugins' work and automation.
- Plugins can say how far along their background work is. The status line shows a real progress bar for it, along with details such as transfer speed, and the taskbar shows the same progress.
- On Windows, each plugin window has its own taskbar button with its own progress, and taskbar progress is more reliable.

## 1.14.1

- **Match scores.** Each result is scored from 0 to 100 for how sure MediaFlo is of it: how alike the titles are, whether the year agrees with the file's name or its show's folder, whether another result has the same title, and whether another source found it too. The Match window shows each result's score, coloured green, orange, or red, and lists the reasons for the one chosen; the Match tab shows the score of each matched file.
- Settings → Automation's similar-titles switch is now **Apply matches**, a choice of the least score a match needs to be applied on its own: Very sure (90 and up), Sure (75 and up), or Fairly sure (60 and up). The switch carries over: off becomes Sure, on becomes Fairly sure. With Very sure, a show or movie that shares its title with another and has no year to tell them apart is left for you to check.
- `mediaflo-cli match --auto --min-score 75` takes each top result scoring at least 75, whatever its title. The command line shows each result's score, and `--json` includes it.
- Window plugins can watch a folder of their own with Automation: once a file or folder there stops changing, MediaFlo adds its videos above a chosen length to the plugin's queue, opening the plugin hidden if needed, so the plugin can work on them without anyone adding them.
- Plugins can badge the files they make. The badge, in the plugin's colour, shows beside the file's name in the file list, with "Made by" and the plugin's name in its tooltip, and stays with the file when Apply renames or moves it.

## 1.14.0

- **Plugins can now supply metadata.** A plugin can add its own metadata source beside TMDB, TheTVDB, and TVmaze, for example a database for a kind of show the built-in sources cover poorly. Its titles, details, and artwork are searched with the others in Find matches and Match all.
- Plugin metadata sources appear in Match all ▾, the Match window, and Settings → About with their provider's logo, link to each title on the provider's site, and credit the provider as it requires.
- Settings → Matching & metadata lists each plugin source with an Open settings button for its own options and keys, and any plugin source can be chosen as the preferred source. A plugin can also offer to become the default provider when you ask it to.
- Each built-in provider (TMDB, TheTVDB, TVmaze) can be turned off in Settings → Matching & metadata, so it is never searched and no longer shows up in Match all, the Match window, or the preferred-source list. Pair it with a metadata plugin to use only the sources you want.
- When the preferred source is turned off or its plugin is removed, the first source still on is used instead; a missing source is never quietly searched as TMDB.
- One plugin can supply several metadata sources, each listed, credited, and chosen on its own, so a plugin can grow to cover more databases.
- Metadata plugins can add their own fields, such as the provider's ID or rating. They appear in the Metadata tab, are embedded in MP4 and MKV tags, are written to .nfo files, and are put back by Undo like MediaFlo's own fields.
- A plugin's artwork shows in the Artwork tab, the artwork picker, and sidecar posters, the same as the built-in providers'.
- Move to can offer more than one upload destination from a plugin, so you can choose which server applied files go to.
- The plugin developer guide documents metadata sources, including the required provider credit and Information button.

## 1.13.6

- Improved plugin support.

## 1.13.5

- Clicking Install in Settings → Plugins right after typing a GitHub repository now installs the plugin. Before, the repository only counted after pressing Enter, so the click did nothing.

## 1.13.4

- Plugin windows close, and MediaFlo quits, normally after an encode.
- Each plugin gets its own button on the main window, in an order you choose with the arrows in Settings → Plugins. With three or more, the rest share a More plugins menu that shows which are working.
- The plugin button's busy indicator is now a pulsing ring by default.
- Plugins can upload applied files to a server, picked from the switch beside Move to and clearly marked as remote.
- Plugins that work in the background can keep MediaFlo running in the tray, turning it on when they are installed or updated, and quitting while a plugin is working asks before stopping it.
- Settings → Plugins shows each plugin's logo right beside its name, or its icon when it has no logo.
- Plugins can supply their own symbol, drawn in the theme's text color on their button, in menus, and in the tray menu.
- Plugins can name a brand color; their header button then gets a soft wash of it that reads in light, dark, and Omarchy themes.
- Plugins can add entries to their header button's menu, such as one shown only while their upload server is ready.
- The footer no longer overlaps in a narrow window: the upload target's address shortens, and the selection count and collection button make room first.
- Settings → Saving files lines up the plugin choices and their Configure buttons, and shows the gear on them again.
- Settings → Plugins shows a plugin's new version as soon as its update installs.
- A plugin window's size choices (Small, Standard, Large, Maximize) now work on Hyprland, which ignores the sizes apps ask for and reports every window as maximized.
- A plugin window closed at a size preset reopens at that preset, even when an update changed the plugin's size.
- Menus with checks and icons draw each check in its own column, so it never covers an icon.
- The upload target beside the Upload to switch is drawn like the buttons around it, with a small badge naming the server's kind.
- Plugins can queue uploads and send them in the background: their button shows the progress, quitting asks before stopping them, and unfinished transfers can pick up again the next time MediaFlo starts.
- Plugins can bring files to this computer into MediaFlo's default folder, an Automation folder, or straight into the file list.
- A plugin early in its development can show an ALPHA or BETA badge beside its name in Settings → Plugins.

## 1.13.3

- Plugins can export their saved configurations to disk.

## 1.13.2

- Bug fixes and plugin improvements.

## 1.13.1

- Bug fixes.

## 1.13.0

- **Plugin output destinations and notifications.** Select a destination provider in Settings → Saving files. Providers can report transfer progress, save their settings, and leave a local recovery copy if a transfer fails. Plugins can request desktop notifications with an optional sound.
- **Clearer plugin management.** Installed plugin lists refresh immediately, optional plugin logos appear in Settings, and the human-readable plugin API guide documents destination providers.

## 1.12.7

- Even more bug fixes.

## 1.12.6

- Bug fixes and performance improvements.

## 1.12.5

- **Install plugins from GitHub or a .zip file.** In Settings → Plugins, enter a plugin's public GitHub repository, as `owner/name` or a link, or choose a plugin .zip file you downloaded. MediaFlo unpacks it into its own plugins folder and turns plugins on. Installing a newer version the same way updates it.
- **Plugin updates.** Each plugin can name the repository its updates come from, in its manifest or in Settings → Plugins. MediaFlo checks it along with its own updates, and **Check plugins now** checks on demand. Plugins installed from GitHub update in one click.
- **Manage plugins.** Settings → Plugins lists every plugin, each with its repository and a **Remove** button that deletes its files after you confirm.
- **Plugins in the tray.** The tray menu lists your plugins to open, and every item has an icon. Icons follow the system's light or dark colors, even when MediaFlo uses a different theme.
- **Progress for plugins.** Hover over a plugin's progress indicator to see what it's working on, elapsed time, and estimated time remaining.
- Plugins can use shared presets and open in full screen.
- Buttons in Settings fit their text with larger fonts and in French.

## 1.12.4

- Added support for trusted local plugins. See [AGENTS.md](../docs/plugins/AGENTS.md) for plugin authoring instructions.

## 1.12.3

- Multiline Settings fields keep keyboard focus while typing. Editing settings, including artwork naming toggles, no longer jumps the page back to the top.
- Long subtitle filenames, rename previews, and controls wrap inside the right-hand subtitle cards.

## 1.12.2

- **Hotfix: Add Files and Scan Folder work again.** Fixed a window ownership bug that could leave MediaFlo stuck on “Scanning…” after closing a picker.
- Reduced unnecessary file checks on network shares, moved the subtitle cleanup menu to QML, and polished menu icons and message dialogs.

## 1.12.1

- **Updates install with the tray on.** Installing an update now closes MediaFlo fully, even when automation keeps it in the tray, so the installer actually runs.

## 1.12.0

- **The move to QML is complete.** The whole window, toolbar and menus included, is now QML, and the underlying work is wrapped up.

## 1.11.5

- **More cleanup after the move to QML.** The review panel now uses plain state instead of hidden widgets, reducing unnecessary work behind the scenes.

## 1.11.4

- **Faster and smoother.** Theme changes apply instantly and fade smoothly across the whole window, including from the toggle and from Settings, which also previews a theme as soon as you pick it. Settings opens faster, too.
- **Cleanup after the move to QML.** Settings and the bottom bar of the main window are now drawn entirely in QML, without the hidden older controls they used behind the scenes, so the app does less work in the background.
- **A tidier File card.** The Fast start badge sits on the Video tile, aligned with the resolution and codec, and the card shows how many audio tracks a file has and their languages.
- **Clearer Media properties.** Details are grouped by track with even, compact spacing, and long values wrap.
- **Bug fixes.** Queue table headers no longer disappear at certain window sizes, the **Insert label** menu in Automation settings lists its labels again, and an Automation settings note no longer hides the one before it.

## 1.11.3

### Highlights

- **Smaller downloads.** Installers and packages now include only the Qt modules MediaFlo uses, rather than unused components such as the embedded browser. Each build also checks that all QML windows load.
- **Search Settings.** Search across every Settings page, or press Ctrl+F. Choose a result to open its page and highlight the matching card.
- **Search Undo history.** Find a change by description, date, time, or a filename it touched. Use the search box or press Ctrl+F in the **Undo** window.

### Workflow improvements

- **A clearer Settings layout.** Pages are grouped into **App**, **Media workflow**, **Automation & history**, and **Help**. The **Metadata** and **Save location** pages have clearer names, and settings are organized into short cards.
- **Easier artwork settings.** **Settings → Artwork → For media servers** shows each image's filename and **Save** switch, including show and season posters.
- **Open files while they are being written.** Select queued files and open their tabs to see what's being written. Editing controls remain unavailable until the job finishes.
- **Quicker access to Settings.** Click Settings links in places such as API key notices, content-rating notes, and Automation activity to open the relevant page.
- **Compact queue filtering and sorting.** The magnifier or Ctrl+F opens a search flyout without shifting the toolbar. It stays highlighted while a filter is active; the sort button shows the current order and the available choices.

### Interface fixes

- **Clearer track comparison focus.** The Compare tracks window no longer outlines the first option on opening. Tab moves directly between options and shows focus as you navigate.
- **Clearer subtitle status.** Files without subtitles show a grey **None** badge instead of an empty cell.
- **Restored metadata-provider status.** **Settings → About** again shows the TMDB, TheTVDB, and TVmaze logos and uses green and red to show which tools are available.
- **More recognizable buttons.** Common actions such as **Match selected**, **Undo**, **Search again**, and **Choose file** now have icons. Menu items that open a window retain the trailing "…".

## 1.11.2

- **Cast, crew, and studios.** Matches from TMDB, TheTVDB, and TVmaze propose the credits each source supplies. Edit or keep directors, producers, cast, and production studios in **Metadata → Credits**. MediaFlo writes them to MP4/M4V and MKV tags and to new optional NFO files. TV network remains a separate field.
- **More ratings.** TheTVDB now supplies age certifications for the country selected in **Settings → Metadata**. TMDB and TVmaze viewer scores appear in their own field and are never treated as age certifications.
- **Import poster sets.** In the Artwork tab, open a title search on ThePosterDB, then import downloaded images or a ZIP. Review each image's resolution and assign it to the movie, show, or season. MediaFlo asks before overwriting existing posters and offers to remove copies with other file extensions.
- **Save posters now or with the video.** Use **Apply now** without renaming or tagging the video, or **Save with video** to preview the imported artwork and save it alongside the applied file. Queued previews show ThePosterDB and the image resolution. With MediaFlo naming, a movie poster uses the video's filename stem, including any labels and tags in the planned name.
- **Artwork refinements.** Poster-set actions are at the top of **Artwork for media servers** and can be hidden in **Settings → Artwork**. Applying a poster set preserves the other artwork previews, and the cover art card is more compact.
- **Find files that need review.** Filter the queue with **Needs review**, then use **Next issue** in the review panel header to jump to the file and tab that need attention.
- **Filename-first queue on narrow panes.** Compact cards put the proposed and original filenames above the status and subtitle badges. Wide panes keep adjustable columns, and long badges shorten without spilling out of their columns.

## 1.11.1

This release adds content ratings, track reordering for MKV files, easier field-by-field review, and a set of interface refinements, including corners that follow Omarchy's window rounding.

### New features

- **Content ratings.** Matches from TMDB now include a content rating for the country chosen in **Settings → Metadata**. It is written to `.nfo` files as `<mpaa>`, and embedded in MP4 files as an iTunes rating and in MKV files as a `LAW_RATING` tag. In the Metadata tab you can type a rating yourself, reset it, or keep the one already in the file. Ratings from outside the US are left out of the MP4 iTunes tag, which only has US codes.
- **Track order.** **Tracks ▾ → Track order…** reorders the tracks of an MKV file with a quick remux and nothing re-encoded, and appears in **Undo…**.
- **Re-read video details.** Files whose video details could not be read have a button to read them again.
- **File size units.** **Settings → General** chooses between decimal (GB/MB) and binary (GiB/MiB) sizes.
- **Double-click to apply a match.** Double-clicking a result in the match window applies it.

### Reviewing metadata

- **Keep and Reset.** Each field has a compact **Keep** chip beside it, and a ↺ inside the field that appears only once you edit it. **Reset all** and **Keep all** at the top of the tab act on every field at once. Fields now fill the space up to the Keep chip.

### Interface

- **Corners follow Omarchy.** With the Omarchy theme, MediaFlo's corners follow Hyprland's window rounding, from rounded down to fully square, and update when you toggle Omarchy's corners.
- **Shorter right-click menu.** Track actions are grouped in a **Tracks** submenu.
- **Status bar and footer** are rebuilt in QML to match the rest of the window.
- **Tooltips and scrollbars** have a cleaner, more modern look, with thinner scrollbars.
- **Subtitle problems.** Banners lead with the problem, notes are coloured by severity, and problem cards offer **Don't link this subtitle** and **Move to trash**.
- **Automation activity.** Each file's outcome is shown as a status pill with room at the window edge.

### Fixes

- MediaFlo no longer prints QML warnings when it starts or as you move around the window.

## 1.11.0


MediaFlo's interface has been rebuilt from Qt Widgets in Qt Quick/QML. The main window, review inspector, Settings, and every dialog are new, with smoother motion, a cleaner look, and a layout that works from a half-screen window up. Your files, settings, and workflows carry over unchanged. Alongside the new interface come in-place subtitle and track-name editing, a health check, a command palette, and more.

### A new interface in QML

- **Main window.** The file list sits in a rounded well, each file is a card with an accent outline when selected, and the empty list is a clear drop target that lights up as you drag files over it. A new **Size** column shows each video's size and sorts by it. The status bar along the bottom uses the same small text as the rest of the window, with automation and the write queue shown as compact chips and slim progress bars.
- **Step trail.** The numbered steps at the top show how many files are at each step and take you to them when clicked.
- **Review inspector.** Match, Metadata, Artwork, and Subtitles share one consistent design, with pill switches for on/off options. Match search puts title and type side by side, and TV season and episode fields appear only when needed, with plus and minus buttons.
- **Choosing matches.** Each result is a card with its poster, title and year, source, the start of its overview, and a coloured badge for how closely its title matches.
- **Artwork chooser.** Artwork is shown as cards with each image's size and language, and thumbnails and the large preview fade in as they arrive. Cover-art actions sit beside a larger preview.
- **Settings.** Settings is rebuilt with clearer navigation and pages. Appearance, tray, and start-at-log-in options are together under **General**, and API key fields come first under **Metadata**. Keyboard shortcuts are shown as keycaps.
- **Dialogs.** Apply preview, Undo, match review, batch editing and renaming, track tools, artwork and frame tools, automation activity, and results are all rebuilt to match.
- **Works in a half-screen window.** In narrow windows the details move under the file list, toolbar buttons wrap instead of clipping, and the Size and Subtitles columns stay in view.

### New features

- **Subtitle tracks.** Change the language of embedded subtitles and turn their Default, Forced, and SDH flags on or off, in place with nothing re-encoded. MP4 files keep a language and default only; forced and SDH need an MKV.
- **Track names.** Rename or clear the names of audio and subtitle tracks in MKV files, such as `Encoded by …`, in place.
- **Undo for track changes.** Changes to audio languages, subtitle tracks, and track names appear in **Undo…**, which puts the earlier values back.
- **Languages from subtitles.** When an audio track has no language and a file's subtitles are all in one language, Audio languages offers to use it.
- **Tracks menu.** The File card has **Audio languages…** as its own button and a **Tracks ▾** menu for Remove audio tracks, Subtitle tracks, Track names, and Compare tracks.
- **Health check.** **More ▾ → Health check…** finds MP4s that are not fast start, audio with no language, no single default audio track, and likely duplicates, with a button to fix or select each kind.
- **Renumber episodes.** **More ▾ → Renumber episodes…** numbers the embedded episode tags of the selected files in list order, from any start number and step, with a preview.
- **Command palette.** Press **Ctrl+K**, type part of a command, and press Enter.
- **Subtitle cleanup.** Find and replace across every subtitle line, with optional case and whole-word matching. Turn on **Show every line** to review and edit lines MediaFlo didn't flag. Each subtitle has one row, with a tag for each proposed change you can leave out.
- **Open destination folder.** Right-click a matched file to open the folder it will be moved to, alongside **Show original in folder**.
- **What Apply copies.** The count beside Apply says how much will be written again in full, and its tooltip says which files and why.
- **Try now.** In automation activity, a file marked **Still being written** that is actually ready can skip the waiting period with **Try now…**.
- **Taskbar progress.** Active work shows on the Windows taskbar, in the macOS Dock, and in Linux taskbars that support the LauncherEntry progress API, such as KDE Plasma.
- **Tidier More menu.** **More ▾** is grouped by what each option touches: the selected files' details, the files on disk, automation, and finally Clear queue.

## 1.10.7

Change the language of audio tracks without re-encoding, and see each video's file size.

### Changes you'll notice

- **Audio languages.** The new **Audio languages…** button in the Match tab's File card, also in the file list's right-click menu, changes the language of audio tracks, such as a German track marked English or a track with no language. Choose a language for each kind of track in the selected files, or type a three-letter code such as `jpn`; every selected file with that kind of track gets it. Nothing is re-encoded or copied: an MP4 has only the bytes holding each language rewritten and keeps its size, and an MKV is edited in place with mkvpropedit. MediaFlo reads the languages back afterwards, and puts an MP4 back as it was if they are not right.
- **File size.** The File card's summary now ends with the video's size, such as `1080p · H264 · AC3 5.1 · ENG · 4.37 GiB`.

## 1.10.6

A tray icon in the bar's own color, and MediaFlo says it is not affiliated with Plex, Jellyfin, or Kodi.

### Changes you'll notice

- **Tray icon in the bar's color.** MediaFlo's tray icon is now a one-color version of its tile, which trays that recolor symbolic icons, such as Omarchy's bar, draw in their own text color like the other apps' icons: white in Tokyo Night, dark in a light theme. The pacman package, the .deb, and the .rpm install it; where it is not installed, as on Windows, a Mac, or from the AppImage, the tray keeps MediaFlo's full-color icon.
- **Media servers credited.** The About page and the README now say MediaFlo is an independent project, not affiliated with, endorsed, or sponsored by Plex, Inc., the Jellyfin project, or the XBMC Foundation, with the trademark notices for Plex and Kodi®. MediaFlo only saves artwork and .nfo files with the names those media servers read.

## 1.10.5

Automation says what it passed over and why, and can look again, and a pacman package for Arch Linux and Omarchy keeps MediaFlo up to date with the rest of the system.

### Changes you'll notice

- **pacman package.** Each release now has `mediaflo-<version>-1-any.pkg.tar.zst` for Arch Linux, Omarchy, and other Arch-based systems. It uses the system's own Python, PySide6, and FFmpeg, so it is under 1 MB. Add the `[mediaflo]` repository to `/etc/pacman.conf`, as the README shows, and `sudo pacman -Syu` or `omarchy update` keeps MediaFlo up to date; or install a release's package with `sudo pacman -U`. The release's `PKGBUILD` builds the same package with `makepkg`.
- **Updates for a pacman install.** When a new version is out, a copy pacman installed downloads the new package and shows the `sudo pacman -U` command for it, rather than a .deb.
- **mediaflo-cli without questionary.** Where the `questionary` library is not installed, as with the pacman package, `mediaflo-cli` works as with `--auto` rather than stopping when it would ask a question.
- **What automation passed over, and why.** A look used to say only "Automation: 1 still being written", while other files waited without a word. The Automation activity window now lists each file a look passes over: **Still being written**, with the time it will be looked at; **In your list**, as automation leaves the files in your list to you; or **Set aside**, with when and why an earlier look left it, such as the top match having a different title. The status bar counts them too, as in "Automation: 1 still being written, 2 set aside earlier, 1 in your list." A look that passes over the same files as the one before replaces it in the list rather than adding another.
- **Look again.** The new **Look again** button in the Automation activity window has automation try the files it set aside as if they were new, now, rather than once they change or a day has passed.

### Fixes

- **A file dated in the future.** A file whose modified time was further ahead than the wait, as on a network drive whose clock is off, counted as still being written at every look and was never applied. It is now looked at.

## 1.10.4

Posters in your artwork language, show and season posters saved on their own, a Textless choice, and shows with the same title told apart.

### Changes you'll notice

- **Show and season posters each have their own switch.** Turning the show poster's **Save** on or off in the Artwork tab no longer turns the season poster's with it. Settings → Artwork has **Save show posters** and **Save season posters**. If you had posters on before, both stay on until you change one.
- **Textless artwork.** Settings → Metadata → Artwork has a new **Textless (no words)** choice, for posters without their title on them. **Any language** now prefers images with words, in any language. Square art is still cut from a poster without words when there is one.

### Fixes

- **Posters in your artwork language, or the next best.** MediaFlo asked TMDB only for images in your artwork language and ones without words. With a language TMDB has no posters in, every show and season poster came back textless, often the same picture for the show and a season, and the clear logo was missing. MediaFlo now looks at images in every language and picks your language first, then textless, then the rest, as Settings says.
- **Shows with the same title.** Magnum P.I. (1980) episodes were matched to the 2018 remake, which TMDB lists first, and seasons the remake does not have failed with "404 Client Error". The year in a file's name or its show's folder, such as Magnum P.I. (1980), now picks between shows with the same title. When Match all, automation, or `mediaflo-cli` takes the top result on its own and that show has no such episode, the next show with the same title is tried. A show missing an episode is now named with its year: "TMDB has no episode S07E01 for Magnum P.I. (2018)."

## 1.10.3

Automation works again on Windows, and you can now see what it is doing.

### Changes you'll notice

- **Automation activity.** While automation is on, a button in the status bar says what it is doing: looking through the watched folders and how many files it has done, when it looks next, or that it is paused. Click it, or choose **More ▾ → Automation activity…** or **Automation activity…** in the tray's menu, to see each look of this session and every file in it, as Waiting, Matching, Applying, Applied, Left for you, Failed, or Still being written, with why a file was left or where it went. The window updates as a look goes, and has **Run now**, **Pause automation**, and **Clear** for the finished looks. Looks that found nothing new are not listed. **Run automation now** opens it rather than showing a message once it is done.

### Fixes

- **Automation on Windows.** In the MediaFlo app on Windows, a look through the watched folders that found a new file stopped with "Automation stopped: 'NoneType' object has no attribute 'isatty'", so nothing was applied. It now matches and applies files as it does elsewhere. `mediaflo-cli watch` was not affected.

## 1.10.2

Fast start MP4s now have their index straight after the start of the file, as Plex wants.

### Fixes

- **Fast start for Plex.** A file MediaFlo had tagged before could keep a block of empty space, left from its old tags, in front of its index once made fast start, so Plex did not count it as optimized for streaming. Making a file fast start now lays it out as ffmpeg's faststart does, with its index right after the start of the file and no empty space in front, and a file counts as fast start only when its index starts within its first 256 KB. Files left with empty space in front show the blue bolt again; **More ▾ → Make fast start** or Apply fixes them, and Plex sees them as optimized once it analyzes them again.

## 1.10.1

Make MP4s fast start without matching them, and the fast start bolt now says what a file is right after it was written.

### Changes you'll notice

- **Make fast start, with no match.** Select MP4s and choose **More ▾ → Make fast start**, or right-click them, to write them again with their index first, so they play while they download or stream. Nothing else changes: not their names, tags, artwork, or modification time. It runs in the write queue, skips files that are fast start already, and checks there is room for the copy each file is written to first. From a terminal, `mediaflo-cli fast-start <files or folders>` does the same, with `--dry-run` to list the files it would write.

### Fixes

- **The fast start bolt is right after writing.** A file MediaFlo had tagged before could still show the orange crossed-out bolt, or the blue one, once it was made fast start, until MediaFlo was restarted, as when it was added to the list again straight away. The file was fast start; MediaFlo now sees it at once.
- **Into ▾ names the collection a file goes in once it is known.** When matching found that a file's show or movie is already in a collection, such as Kids/General, the menu ticked it but the button still named the first collection until it was chosen again.

## 1.10.0

Artwork for media servers, MP4s kept fast start, and labels for automation.

### Artwork for media servers

- **More than posters.** Besides show and season posters, MediaFlo can now save a background (`fanart.jpg`), a clear logo (`clearlogo.png`), a banner (`banner.jpg`), square art (`squareArt.jpg`) for the Plex phone and tablet apps, and a landscape picture (`landscape.jpg`) for Jellyfin and Kodi, from TMDB, TheTVDB, or TVmaze. Turn on the ones you want under **Settings → Artwork → For media servers**, or with the **Save** switch on each one in the Artwork tab.
- **See what will be saved.** The Artwork tab shows a tile for each kind with the image that will be saved, found as soon as you select a file. Click a picture to choose another, or use ▾ to choose a file or go back to the best one. The file list shows how many images each file will save, such as **+5 images**, with the names when you point at it, and the review before Apply lists each one.
- **Named for your server.** **Name artwork for** picks Plex, Jellyfin, Kodi, or MediaFlo, which names them `Poster` and `Season 01`, and each name can be changed to your own; season posters go where the chosen server looks for them. Automation uses the same names.
- **Square art from the poster.** Square art is cut from the show poster you chose, or the source's best poster without words on it, keeping clear of the poster's text where it can. Click it to move or resize the square yourself.
- **Saved once, never overwritten unasked.** A batch saves each image once for each show or season, and nothing is downloaded for files already there. An existing image is kept unless you pick one, and then MediaFlo shows the two side by side and asks before replacing it. Undo removes images it saved and puts back ones it replaced.
- **Show artwork stays in the show folder.** A show's poster, logo, and other artwork are saved in the show's folder, never in a season folder, also when an episode goes into the show's existing season folder and the TV folder template has none. Movies sharing a folder get their file name in front, as in `Dune (2021)-fanart.jpg`.
- **Automation** saves the same artwork, with the best image for each.

### Fast start

- **MP4s are kept fast start.** **Keep MP4s fast start**, on by default under **Settings → Save location**, keeps an MP4's index before its video, so it plays while it downloads or streams. Tags are still written in place when a file is fast start already; a file that is not, or whose new tags would no longer fit at the front, is written again once with its index first. The audio and video are copied as they are, never re-encoded, and Undo keeps files fast start too.
- **See which files are.** A lightning bolt beside each MP4's new name says how it will be once applied: green when it is fast start, blue when applying makes it so, and orange, crossed out, when it will not be. **Media properties** and the File line in the Match tab say so too, and the review before Apply lists **Make it fast start** for each file that will be written again.

### Automation

- **Labels for movies and TV.** **Movie labels** and **TV labels** under **Settings → Automation** add labels, such as `{quality}` or `{plex_id}`, to the name of every file applied on its own.

### Fixes

- **Copy progress in a long write queue is shown in full.** The sizes, speed, and time left of a copy to another drive have a line of their own in the queue's card, instead of losing their start beside the file count, as in `File 1234 of 2000`.
- **Show posters stay out of season folders.** With **Save show and season posters** on, an episode put in its show's existing season folder by a TV folder template without one no longer has the show poster saved in that season folder.

## 1.9.0

Automation: MediaFlo can now watch your downloads folders and file new videos into your library on its own, from the system tray or a headless server, while still never guessing. New episodes join the shows you already have, specials get a home, and a share that is not mounted is never mistaken for your library.

### Automation

- **Apply new files on their own.** Turn on **Settings → Automation** and choose folders to watch, such as your downloads folder. Every 15 minutes, or at the interval you choose, MediaFlo matches each new video and applies it as Match all and Apply would: tags, artwork, a new name, its subtitles, and a move into the save location. It is off until you turn it on.
- **It only applies what it is sure of.** A file is applied only when it has not changed for 5 minutes, so downloads can finish; when its top match has the same title, or a similar one if you allow it; and when nothing is already where it would go, since existing files are never replaced. Anything else stays where it is and is added to the file list for you to check, and looked at again when it changes or a day later. Files already in the list are never touched.
- **Every run can be undone.** Each look that applies files is one change in **Undo…**.
- **Sensible defaults for where things go.** Movies and TV go in the folders set under Save location, or in `Movies/{collection}/{title} ({year})` and `TV Shows/{collection}/{series} ({year})/Season 01` when none are set, and you choose which collection new movies and new shows go in.
- **Runs in the system tray.** **Keep MediaFlo running in the system tray when its window is closed** leaves it working in the background, with a tray menu to open it, run automation now, pause it, or quit, a tooltip saying what it is doing, and a notification when a look applies or leaves files while the window is closed. Turning automation on turns this on too.
- **Starts when you log in.** **Start MediaFlo when you log in** adds it to your login items on Linux, Windows, and Mac, starting as just its tray icon when it stays in the tray.
- **One MediaFlo at a time runs it.** You can have more than one window open, but only one runs automation and has the tray icon, so two never apply the same file.
- **Headless, from the command line.** `mediaflo-cli watch` does the same without a window or a display, for a Plex box or any server: `--once` for cron or a systemd timer, with exit codes for scripts, and `--interval` and `--settle` for timing. The README has cron and systemd examples.
- **Run now.** **More ▾ → Run automation now** looks straight away.

### Your library, as it is

- **New episodes join the shows you already have.** MediaFlo reads the shows and movies already in the save location, so a new episode goes in its show's existing folder and season folder, and a new season gets a folder named like the show's others, even when your templates would put it elsewhere. A movie that already has a folder goes in it. Shows are matched by name and year, so a remake never goes in the original's folder. **Put shows and movies you already have in their existing folders** is on unless you turn it off.
- **The right collection, picked for you.** Once a file is matched, **Into … ▾** and the list show the collection its show or movie is already in, with or without automation. Choose another one to move it there instead. **Choose the collection a show or movie you already have is in** is on unless you turn it off.
- **The library is remembered, not read every time.** MediaFlo reads the save location in full once, keeps what it found, adds the files it applies, and reads it again in the background once a day. **Read the library again** under Save location does it now, says how far it has got, and can be stopped.
- **A share that is not mounted is never your library.** When the save location is a network share or drive that `/etc/fstab` mounts but that is not mounted, as after a restart, MediaFlo says so and applies nothing there, rather than filling the empty folder underneath on your own disk. Automation waits until it is back.

### Specials

- **Specials or Season 00.** **Specials go in** under Save location puts season 0 episodes, named `S00E01`, in a season folder such as `Season 00` or in one named `Specials`. A file in a `Specials` folder is read as season 0 of the show above it.

### Also

- **The README** has a section on automation, the command line on a server, and new screenshots.

## 1.8.0

MediaFlo for Linux as an AppImage, a .deb, and an .rpm, and MediaFlo is now open source under the MIT License.

### Changes you'll notice

- **AppImage, .deb, and .rpm for Linux.** Each release now includes `MediaFlo-<version>-x86_64.AppImage`, which runs on any x86-64 distribution with glibc 2.35 or newer without installing anything; `MediaFlo-<version>-amd64.deb` for Debian, Ubuntu, Linux Mint, and Pop!_OS; and `MediaFlo-<version>-x86_64.rpm` for Fedora. The .deb and .rpm add MediaFlo to the applications menu and the `mediaflo` and `mediaflo-cli` commands. All three include Python, FFprobe, and FFmpeg, and keep API keys in the system keyring. Run the AppImage with `--cli` for the command line. Settings, undo history, and the file list are shared with a copy run from its folder.
- **Updates for the Linux packages.** When a new version is out, the AppImage downloads it, puts it in place of the one you run, and restarts; the .deb and .rpm download their package and open it in your software installer.
- **Open source under the MIT License.** The license is included with every download, and **Settings → About** links to it.

### Fixes

- **MediaFlo's icon on its windows on Wayland.** MediaFlo's windows now name the menu entry they belong to, so Wayland desktops can show its icon on them rather than a generic one.

## 1.7.5

Batch rename starts with the show's name, big folders load much faster, and MediaFlo opens faster on Linux.

### Changes you'll notice

- **Batch rename starts with the show's name.** **Start with the show's name from the filenames**, on by default and remembered, fills in a pattern such as `Firefly - S01E<Inc Nr:01>` when Batch rename opens. The name comes from the files' matches, their filenames, or a show folder with Season folders inside it; disc rips named after the disc keep the show's name and leave out disc, title, and track codes. A season or episode number found in the names is used for the season and the counter's starting number. Edit the pattern as before, or turn the switch off to start with an empty one.

### Fixes

- **Big folders load much faster.** Linking subtitles, artwork, and .nfo files to their videos no longer compares every file with every other one. A folder of 500 episodes with subtitles scans in about half a second instead of about 12, and refreshing the list after a change takes a fraction of a second instead of about 25.
- **Faster start on Linux.** Finding the system keyring no longer loads the parts of the keyring library meant for Mac and Windows, which looked for Apple libraries by running `ldconfig`, `gcc`, and `ld` each time MediaFlo started. The window opens about a fifth sooner. A keyring chosen with `PYTHON_KEYRING_BACKEND` or keyring's own settings file is still used.

## 1.7.4

No more flash at launch on Windows, and more French OCR fixes.

### Fixes

- **No window flashes at launch on Windows.** A small window no longer appears for a moment before MediaFlo opens. Programs started while it loads, including Python's own check of the Windows version, now run without a console window.
- **French `|` read as l.** In French subtitles, **Fix common OCR errors** turns a `|` that stands for an l into one (`|a maison`, `e|le`, `|'homme`, `a||ée`), and leaves out a `|` before a word that already starts with l (`|le`, `|la`, `|les`, `|l'a`). `|l` alone is still `Il`.

## 1.7.3

Correcting subtitles by hand in the cleanup preview now works. 1.7.2 was not released on its own; its changes are below.

### Fixes

- **Correcting a subtitle opens a window of its own.** Double-click a change, or right-click it and choose **Correct this subtitle…**, to type what the subtitle should say, with its line breaks and what it said before for reference. Before, the text was typed into the narrow After column, where it was squeezed and hard to read on Linux, and could be lost if Apply was clicked while typing.
- **Your correction is shown at once.** The **Your edit** change is listed right after the subtitle's other changes, in bold, and selected, instead of after every other change in the file.

## 1.7.2

Correct subtitles yourself in the cleanup preview, a full-screen cleanup window, and French OCR fixes.

### Changes you'll notice

- **Correct a change yourself.** In **Clean up subtitles**, double-click a change's After text to type the right text, with / between lines. It becomes a **Your edit** change, which can be unticked like any other. Your edits and unticked changes are kept when fixes are turned on or off.
- **A bigger cleanup window.** It opens at most of the screen, and **Full screen** or F11 fills it; Esc puts it back.
- **French OCR errors.** **Fix common OCR errors** turns `]]`, `[[`, `|l`, and `||` at the start of a word in French subtitles into `Il`, as in `]] est parti` and `[[s sont`.

## 1.7.1

Music notes that come in pairs, and windows that open without flickering on Windows.

### Fixes

- **Music notes come in pairs.** Lyrics that start with ♪ now end with one too, and the other way round, in a line or a whole subtitle.
- **More look-alikes become ♪:** OCR's `i'J`, `l'J`, `'J`, and `J'`; `s`, `&`, and `[` `]` around lyrics or beside another note; and `I`, `l`, `|`, or `1` at the end of lyrics that start with a note. Sound descriptions such as `[ door creaks ]` and words such as "J. Edgar" or "So am I" are left alone.
- **No more flicker on Windows.** Opening Settings, the welcome window, Review changes, Match selected, or Clean up subtitles no longer flashes small empty windows before the window appears.

## 1.7.0

Subtitle cleanup, conversion to SRT, renumbering into another episode order, and the TVmaze logo.

### Changes you'll notice

- **Clean up subtitles.** **More ▾ → Clean up subtitles** fixes common problems in the selected files' SRT subtitles, like Subtitle Edit: **Fix common errors…**, which remembers the fixes you used, or one fix at a time. The fixes repair text encoding and garbled characters, remove font colors, formatting, or text for the hearing impaired, fix music notes, OCR errors, missing and extra spaces, spelling, line breaks, and overlapping times, apply your own replacements, shift timing or convert it between frame rates, and remove empty subtitles. Every change is shown first and can be unticked, and Undo puts the files back.
- **Music notes put back.** ♪ read as `J`, `#`, `¶`, or other punctuation around song lyrics, and garbled `â™ª`, become ♪ again; once a file shows the character it uses, lone ones at a line's start or end are fixed too.
- **Spelling with care.** Words are corrected only when one fix is far more likely than any other, in the subtitle's language; names, slang, and words a file uses often are left alone, and a right-click in the preview leaves a word alone for good.
- **Settings → Subtitles → Subtitle cleanup** holds your replacements (`Kaylie -> Kaylee`), the words spelling leaves alone, and **Clean up linked subtitles when applying**.
- **Convert ASS, SSA, and WebVTT to SRT**, beside the selected videos, keeping the originals, so they are linked, renamed, and cleaned up like the rest.
- **Renumber files into another episode order.** **More ▾ → Episode order → Renumber the files into** gives files their numbers in a DVD, absolute, or any other order a show has, or back into the aired order; applying renames them.
- **`mediaflo-cli clean-subtitles`** cleans up subtitles from a terminal, with `--fix`, `--shift`, `--frame-rates`, `--dry-run`, and `--yes`.
- **The TVmaze logo** now credits TVmaze wherever TMDB's and TheTVDB's logos do, as TVmaze's brand guidelines allow.

### Fixes

- A test that sometimes failed, depending on which of two background reads finished first, now passes every time.

## 1.6.0

Alternate episode orders, and proper credit for TMDB, TheTVDB, and TVmaze.

### Changes you'll notice

- **Alternate episode orders.** For files numbered in a DVD or absolute order, choose **TV episode order** in **Settings → Metadata**, **Match all ▾**, or at the bottom of the **Match selected** window. Each show uses its own order of that kind on its source (TMDB episode groups, TheTVDB season types, TVmaze alternate lists), each file's episode is looked up by its position in that order, and files keep their season and episode numbers. Under **Selected**, the Match selected window lists every order a show has, such as a TMDB story arc. After matching, **More ▾ → Episode order** or the right-click menu changes the selected files. A show without the order asked for keeps its usual one and is marked **Check match**. Each show's choice is remembered; `mediaflo-cli match --episode-order dvd` sets the kind from a terminal.
- **Source logos and credits.** TMDB and TheTVDB are credited with their own logos, linked to the title on their site, in the Match selected window, the Match tab, Settings → Metadata, and About; TVmaze, which publishes no logo for others to use, by name. The logos follow light and dark themes and stay smaller than MediaFlo's own.
- **Required notices.** About and the welcome window show TMDB's notice ("This application uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB."), TheTVDB's credit with links to contribute or subscribe, TVmaze's CC BY-SA 4.0 credit, and that MediaFlo is not affiliated with or endorsed by any of them.
- The API key fields show the TMDB and TheTVDB logos, and About and the welcome window show the MediaFlo logo beside their title.

### Fixes

- About said TheTVDB and TVmaze "are not endorsed by this product", the reverse of what was meant. It now says MediaFlo is not affiliated with or endorsed by them.
- TVmaze is spelled the way TVmaze writes it.

## 1.5.2

Replace files already at the destination, and see how fast files copy to another drive.

### Changes you'll notice

- **Replace a file that is already at the destination.** Instead of stopping with "Destination already exists", **Review changes** marks the file **Replaces a file**, and Apply asks once more before going ahead. The existing file is deleted permanently: it does not go to the trash, and Undo cannot bring it back. Existing subtitles in the way are replaced the same way. `mediaflo-cli match --replace` does the same from a terminal.
- **Copy speed for moves to another drive.** While a file is copied to another drive or network share, the write queue shows how much is copied, how fast, and how long is left, such as `1.2 GB of 4.5 GB · 85 MB/s · 38 s left`, and the progress bar moves as the file copies. Moves on the same drive are instant and show no speed.

### Fixes

- Two selected files that would go to the same place are no longer both applied; the second is marked **Not applied** in **Review changes**.

## 1.5.1

Clearer example collections.

### Fixes

- The example collections in **Settings → Save location**, the README, and `mediaflo-cli match --help` are now Main, Kids, and Anime.

## 1.5.0

Folders and collections for your library, a folder to scan when MediaFlo opens, and a tidier toolbar.

### Changes you'll notice

- **Folders and collections.** **Settings → Save location** now sets the folders movies and TV go in beneath the save location, such as `movies/{collection}/{title} ({year})` and `tvshows/{collection}/{series} ({year})/Season {season:02d}`. Folders that do not exist yet are created. Collections are your own list, such as General, Additional, Kids/General, or Anime. Choose one for the selected files with the **Into … ▾** button beside **Move to …**, or from the right-click menu. A file already in a collection's folder stays in that collection, and others go in the first. `mediaflo-cli match --collection` does the same. **Organize TV into show and season folders** becomes the TV template `{series} ({year})/Season {season:02d}`.
- **Scan a folder when MediaFlo opens.** Choose it under **Settings → File list**; new videos in it and its subfolders are added after your saved list is restored.
- **Save artwork as a sidecar image by default.** A new switch under **Settings → Artwork**, off unless you turn it on.
- The file list settings have their own **File list** tab, and **Labels** moved into **More ▾**.

### Fixes

- Subtitles named `.closedcaptions` or `.closedcaption`, such as `Show_S02E01.en.closedcaptions.srt`, are now read as English CC and renamed to `.en.cc.srt`.

## 1.4.0

A command line for every platform, and MediaFlo for Apple Silicon Macs.

### Changes you'll notice

- **A command line.** `mediaflo-cli scan`, `match`, `rename`, and `undo` work from a terminal with the same settings, keys, and Undo history as the app. `match` lists each file's results to pick with the arrow keys, then the files to apply, ticked with Space; `--auto`, `--yes`, `--dry-run`, and `--json` are there for scripts. Linux installs it in `~/.local/bin`, and the Windows installer can add it to your PATH.
- **MediaFlo for Apple Silicon Macs.** Download `MediaFlo-<version>-macOS.dmg` and drag MediaFlo to Applications. FFmpeg 9.1 is included; the app is not yet signed by Apple, so the first launch needs **Open Anyway** in System Settings → Privacy & Security.

## 1.3.0

FFmpeg 9.1, a clearer Review changes window, regional subtitle languages, and plainer text throughout.

### Changes you'll notice

- Shorter, plainer descriptions and messages throughout, in English and French.
- **The Review changes window is easier to read.** Each file is one row with its new name, what it was, and a short summary such as Move · 8 tags · 2 subtitles; files that cannot be applied come first. Select a file to see every step in full.
- **FFmpeg 9.1.** The FFprobe and FFmpeg that come with MediaFlo are now 9.1, the current release, instead of 8.1.3.

### Fixes

- Subtitles with a regional language and extra words, such as `Heartland_S20E02.en-us.Dialog.Subtitle.srt`, are now read as English (`.en.srt`) and link to their video. `fr-ca`, `pt-BR`, and `es-419` work the same way.

## 1.2.6

Undo keeps changes for 30 days, and shows exactly what undoing a change does.

### Changes you'll notice

- **Undo keeps changes for 30 days**, instead of only the last 10. **Settings → Undo history** can limit it by days, number of changes, or storage size, and shows how much space it uses.
- **The Undo window shows what undoing does.** Changes are grouped by day; select one to see each file it touched and what will be put back, renamed, or deleted.

## 1.2.5

MediaFlo stays responsive while a long write queue runs on a network drive.

### Fixes

- MediaFlo no longer stops responding while a long write queue runs on a network drive. The list no longer looks at every subtitle again each time the queue moves to the next file.

## 1.2.4

Settings → About shows the version of each tool MediaFlo runs, and the Match tab searches by a file's new name after a batch rename.

### Changes you'll notice

- **Settings → About lists each tool's version.** The Tools card now shows the version of FFprobe, FFmpeg, and MKVToolNix that MediaFlo runs, whether it came with MediaFlo or was found on your system: for example, version 8.1.3 (n8.1.3-1004-g8524289d26-20261129) for the included FFmpeg.

### Fixes

- After a batch rename, the Match tab searches by each file's new name. A file matched before it was renamed, such as a ripped subtitle that Match all took for a movie, is set to search again with its new name, keeping its details until then; and files listed by an earlier version of MediaFlo, which read their names differently, are no longer mistaken for ones whose search was typed by hand. A search you typed yourself, and the match it found, are still kept.

## 1.2.3

Subtitles named by disc rippers get their language, Batch rename numbers a title's subtitles together, and thumbnails can drop -thumb.

### Changes you'll notice

- **Subtitles named by disc rippers are understood.** A language joined with underscores and followed by a track number, as in `THE_FLINTSTONES_DISC_3.Title201_eng_4608.srt`, is now read as English, so these subtitles get their language and link to their video. Language names such as `- Spanish` are read too.
- **A subtitle without a language in its name is read from its text.** English, French, Spanish, German, Italian, Portuguese, and Dutch are recognized; its card says the language was read from the text so you can correct it. The default language in Settings is now for text too short or unclear to tell.
- **Batch rename numbers a title's subtitles together.** With **Give a title's subtitles in each language, and its thumbnail, one number**, on by default, `Title201_eng.srt` and `Title201_fra.srt` become `E01.en.srt` and `E01.fr.srt` instead of `E01` and `E02`.
- **Choose whether thumbnails end with `-thumb`.** **Settings → Filenames → Episode thumbnails** keeps `-thumb` as the image's name has it, always adds it (Kodi), or never adds it (Plex).

## 1.2.2

Subtitles and episode thumbnails can now be matched and renamed without their video.

### Changes you'll notice

- **Subtitles and episode thumbnails can be renamed on their own.** A subtitle (`.srt`) that no video in the list links to, such as one downloaded after its video was renamed or a folder of subtitles alone, now gets a row of its own. Match it like a video and it is named with your movie or TV template, ending in the language, CC/SDH, and forced flags set on its card in the Subtitles tab: `Dune (2021).en.cc.srt`. Episode thumbnails (`.jpg`, `.jpeg`, `.png`) work the same way and keep a Kodi-style `-thumb`. Applying one only renames it, or moves it to the save location; it has no tags, artwork, or .nfo. A subtitle with its own row is never renamed with a video as well.

## 1.2.1

This release fixes subtitle checking on Windows network drives while audio tracks are being removed.

### Fixes

- On Windows, removing audio tracks from files on a network drive no longer makes every file in that folder say "Could not inspect" under Subtitles. The copy being written beside each file was locked by the program writing it, and checking it failed the whole folder. MediaFlo now leaves its own files in progress out of folder listings and scans, and skips any file Windows refuses to check instead of giving up on the folder.

## 1.2.0

MediaFlo now keeps working while it writes your files, and comes with a Windows installer.

### Changes you'll notice

- **A Windows installer.** Download `MediaFlo-<version>-Setup.exe` from the release page: it installs MediaFlo for your user without administrator rights, with Python included, adds it to the Start menu with its own icon, and can be uninstalled from Settings → Apps. Installed copies update by downloading the new installer. The installer is not code-signed yet, so SmartScreen may warn about it the first time. The `MediaFlo.bat` launcher in the app package still works, and shares its settings with the installed app.
- **MediaFlo stays usable while it writes files.** Apply, Batch rename, and Remove audio tracks go into a write queue and run one job at a time, so you can keep matching and editing other files, and queue more. Files waiting or being written show Queued or Writing… and can't be changed until they're done.
- **The write queue's progress is in the status bar.** Hover over it for a card showing the file being written and how far through it is, the whole job's progress, how long it has run, about how long is left, and the jobs waiting. Click it, or the progress bar, to drop a waiting job or stop the running one after its current file.
- **Results open in their own window** instead of stopping the app until they are closed.
- **The File card shows each video's details by itself.** Select a file and its resolution, codec, audio, and language, such as 1080p · H264 · AC3 5.1 · ENG, appear under Media properties without opening it.

### Fixes

- The review tabs' names are the right colour as soon as MediaFlo opens, and after switching themes, instead of only after a tab is clicked.
- Batch rename no longer freezes the window while it renames files.

## 1.1.0

This release removes audio tracks you don't want, such as a low-quality AAC track beside an AC3 one, from a whole season at a time and without re-encoding.

### New

- **Remove audio tracks** from the selected files, for example a whole season, without re-encoding them, and choose which remaining track plays by default. Choose it in the Match tab's File card or by right-clicking files. Tracks are chosen by kind (language, codec, channels, and title), so episodes whose bitrates differ get the same choice, and a table shows which tracks each file has and what it will be left with. MP4 files are copied with FFmpeg and MKV files with mkvmerge; tags, chapters, subtitles, and artwork are kept. MediaFlo asks twice, and the originals go to the trash by default.

### Fixes

- On Windows, MediaFlo shows its own icon in the taskbar instead of Python's.

## 1.0.1

MediaFlo 1.0.0 was a big release, with a redesigned interface, labels, and new subtitle and artwork options; see the [1.0.0 release notes](https://github.com/mjtappert/MediaFlo/releases/tag/v1.0.0). This release makes choosing files simpler.

### Changes you'll notice

- **Files are chosen by selecting them.** The check boxes beside each file are gone. Apply and Batch rename now act on the selected files, the same ones Match selected, Labels, and Edit fields use. Ctrl+A selects every file, and the count beside Apply says how many are selected.
- **Space no longer checks files.** Select them instead.

### Other changes

- Settings → About lists the tools MediaFlo runs (FFprobe, FFmpeg, and MKVToolNix), whether it can find each one, and what is missing without it. Without MKVToolNix, MKV files are still renamed and moved but their tags and cover art are not written; About says how to install it.
- About credits MKVToolNix and links its website.

## 1.0.0

MediaFlo 1.0 brings a redesigned interface, filenames built from your own templates and labels, and more control over subtitles and artwork.

### Changes you'll notice

- **New names follow your templates exactly.** Release tags from the old name, such as .1080p or [H265], are no longer kept unless you turn on Keep release tags in Settings → Filenames. This applies to existing installs too. Add back what you want with Labels.
- **Subtitles may be renamed differently.** A subtitle whose name says neither CC/SDH nor forced is now checked against its text and can become .cc or .forced. Its card in the Subtitles tab says when a flag was guessed, and you can switch it off.
- **Movie titles end at their release year**, so tags after the year stay out of searches. A year that is part of a title, as in Blade Runner 2049 (2017), is kept.
- **The file list's columns are reset once.** Status comes first, and each file's original name shows under its new one.
- **Buttons moved:** Match selected… and Match all sit beside Add, Undo… is beside Settings and no longer in More, and the Metadata tab's Keep existing check boxes are Keep buttons beside each field.

### Interface

- A redesigned look. Each file shows its status and subtitles as coloured labels, with its new name above the old one. Filters above the list show only the files that need a match, a check, or attention, and Filter files… narrows the list by name.
- The check box above the file list checks every file, then none, then the files you had checked.
- Settings, the Match, Metadata, Artwork, and Subtitles tabs, and every other window share one layout: a title, a status banner where there is an outcome, cards with aligned labels and each hint under its control, and a button bar. On/off settings are switches, and menus and dropdown lists have a cleaner look.
- The Match tab shows the matched title, its poster and overview, and a link to it on its source's website. The Metadata tab says how many fields will change and notes a field's value in the file only when it differs.
- The match review shows each result's poster, overview, and how well its title matches, with the search for another title beside the results it replaces.
- Settings → Keyboard shortcuts lists every shortcut.
- If a newly chosen match cannot be loaded, the file says it is still matched to the earlier result instead of looking unchanged.

### Filenames and labels

- Add your own labels to filenames, such as 1080p, 4K, [H265], or [HDR10]. Labels ▾ above the file list turns a label on or off for the selected files and adds new ones; the list is kept in Settings → Filenames.
- Labels and name templates can use details read from each video: {resolution}, {quality} (4K in place of 2160p), {codec}, {hdr}, {audio}, {channels}, {language}, and {languages}. A label such as [{codec}][{resolution}][{hdr}] becomes [H265][2160p][HDR10] for one file and [H264][1080p] for another. They can be written in upper case.
- Labels and templates can include the matched ID: {plex_id} adds {tmdb-438631} and {jellyfin_id} adds [tmdbid-438631] for TMDB and TheTVDB matches; {match_id}, {tmdb_id}, {tvdb_id}, and {tvmaze_id} give the ID on its own.
- Name templates accept {tags} and {labels} to choose where release tags and labels go, show a live example in Settings, and Insert field adds fields to them.
- Tags after an episode's name no longer get into searches or stop subtitles from linking. Settings → Filenames chooses the delimiters that end an episode name.
- Bracketed tags already in a filename, such as [H265], are treated like other release tags and left out of the title search.

### Subtitles

- Set a subtitle's language, CC/SDH, and forced flag by hand on its card in the Subtitles tab. With several files selected, their subtitles named the same way change too. The choices are kept with the file list.
- Forced subtitles are named .forced after the language and any .cc, as in Movie.en.forced.srt.

### Artwork

- Grab frame… in the Artwork tab takes a frame from the video at full resolution, as lossless PNG (or high-quality JPEG over 20 MB), with non-square pixels corrected and HDR tone-mapped. The same moment can be used for the selected files or every file in the list.
- The artwork choice, the artwork lock, and a chosen image can apply to every selected file: turn on Apply to all selected files in the Artwork tab.
- Saving artwork as an image file beside each video moved from the bottom of the window to the Artwork tab.

### Other

- About credits ThePosterDB and links each service's website.
- MediaFlo includes FFmpeg beside FFprobe, from the same verified FFmpeg-Builds archives.

### Known limits

- HDR10+ is reported as HDR10.
- Plex and Jellyfin ID tags are made for TMDB and TheTVDB matches only. For TV episodes, the ID is the show's.
- Guessing CC/SDH and forced subtitles from their text is a best effort; check the Subtitles tab on your first batch.

## 0.8.2

- Retag files in their current folders even when a save location is set: uncheck Move to … beside Apply. The choice is remembered.
- Files applied without problems leave the list after Apply; files with warnings or failures stay. Turn this off in Settings → Appearance → File list.

## 0.8.1

- Retag every MP4 in place, whichever drive it ends up on. A file that is not renamed is just retagged where it is. When a fast-start file's new tags do not fit, they are written at the end of the file instead of copying it; the audio and video data never move.
- Move and rename files on filesystems without hard links, such as FAT and exFAT, and move files to another drive, including when undoing. Nothing at the destination is ever replaced.

## 0.8.0

- Write MP4 tags in place, without copying the video, when the destination is on the same drive and the tags fit. The changed part of the file is backed up first and put back if a later step fails or MediaFlo closes unexpectedly. Otherwise the video is copied as before. Turn this off in Settings → Save location.
- Support MKV files. They can be added, matched, renamed, and moved; tags and cover art are written in place with MKVToolNix when it is installed.
- Review what Apply will do to each file before anything is written, and export the list as CSV.
- Keep the file list, matches, and edits between sessions. Turn this off in Settings → Appearance → Startup.
- Check subtitle contents: empty or unreadable files, missing cues, broken timing, text that is not UTF-8, and text in a different language than its label. Problems colour the Subtitles column and are listed in the Subtitles tab's new Quality column.
- Save show and season posters in the show folder as Poster and Season 01, Season 02, and so on, from TMDB, TheTVDB, or TVMaze, or from an image you choose. Open ThePosterDB from the Artwork tab to download one yourself.
- Edit the same field in several files at once with Edit fields… (Ctrl+E).
- Compare tracks can count subtitle files like embedded tracks and compare audio codecs and channels.
- One welcome window on first launch, with the disclaimer and optional TMDB and TheTVDB keys.
- The Proposed column bolds renamed files and dims unchanged ones; inactive inspector tabs are easier to read; messages use proper singular and plural forms in English and French; Subtitles cells that open the Subtitles tab show a pointing hand; the artwork button now reads Browse artwork….
- Releases include a MediaFlo-<version>.zip with only the app, and the updater downloads it. Tests run automatically on GitHub.

## 0.7.2

- The Subtitles column is coloured when a file's subtitles need a look: red when linking needs attention, orange when a subtitle was linked by episode number alone, and yellow when subtitle settings leave it unrenamed. Click the cell to open the Subtitles tab.

## 0.7.1

- For TV episodes matched through TMDB or TheTVDB, the TVMaze episode still is also loaded, and the larger image becomes the default artwork.
- The Browse TMDB artwork picker lists the TVMaze episode still for TV episodes too, and credits TVMaze when you choose it.
- Scan folder and drops of folders include subfolders. The scan runs in the background with a progress bar and a Cancel button, and the status bar reports how many files were added.
- Compare tracks includes subtitle files linked to each video, marked "(file)", so a subtitle you have linked counts alongside the embedded ones.
- Media properties and Compare tracks buttons have an outlined style so they stand out from the other controls.
- Media properties, Results, and Compare tracks windows keep only a close button in the title bar.
- On first launch, explain that MediaFlo needs a TMDB or TheTVDB API key, with a button to open Settings. Shown only when no key is saved.
- Rows whose match has a similar or different title are highlighted in the queue, so they are easy to spot before applying.
- Match episodes by episode title with TMDB, ignoring season and episode numbers in the filename. Choose it under Settings → Metadata → Match episodes by; the default is still season and episode number.
- Compare tracks checks the audio and subtitle languages of every file in the list against the most common set. A summary lists the files that differ first, with what is missing or extra, and highlights those cells.
- Undo changes in the More menu opens a list of the last 10 changes, newest first. Choose any one to undo it. A change is held back while a newer change touched the same files, and the list says which one to undo first.

## 0.6.1

- Show the best-effort and zero-liability notice the first time MediaFlo starts. It is also on the About page.

## 0.6.0

- Undo last change in the More menu. It puts back names, subtitles, tags, and cover art, removes files the apply created, and restores any artwork file it overwrote. The last 20 changes are kept, and batch renames can be undone too.
- Optional .nfo files for Kodi, Plex, and Jellyfin, written beside each applied video with its title, plot, and metadata ID. Off by default; turn it on in Settings → Save location. An existing .nfo is never overwritten.
- Name templates for movies and TV episodes in Settings → Filenames, for example {title} ({year}) or {series} - S{season:02d}E{episode:02d} - {title}.
- Batch rename's example uses the show name from your queue.
- The About page states that MediaFlo is provided on a best-effort basis and that the authors accept zero liability.

## 0.5.5

- Fix the Languages group in Settings → Metadata, whose rows overlapped. The Metadata page now scrolls like the About page.

## 0.5.4

- Pick artwork in English first, then images without a language, then other languages; within each group the highest resolution wins.
- Choose the language and country for metadata and the language for artwork in Settings → Metadata. English is the default. Country applies to TMDB.
- Choose the interface language in Settings → Appearance: follow the system, English, or Français. Restart MediaFlo to apply it.
- Translate the interface, status messages, and error messages into French, and load Qt's French buttons when French is selected.

## 0.5.3

- Check GitHub for a newer release when MediaFlo starts, and offer to download it. Turn the startup check off in Settings → About, or check now with the button there.
- Downloaded updates are saved to your Downloads folder; replace the MediaFlo folder with them, keeping .venv, and run the installer again.

## 0.5.2

- The welcome guide and other messages describe matching with the metadata sources instead of naming only TMDB.

## 0.5.1

- Search every available source at once: TMDB and TheTVDB when their keys are saved, and TVMaze, which needs no key. Each result shows its source, and each poster comes from the service that returned it.
- Add TVMaze and TheTVDB as metadata sources, with a preferred source in Settings → Metadata. The TMDB key moved to that page too.
- Match all offers a menu: all sources, or TMDB, TheTVDB, or TVMaze only. When every file is already matched, it offers to re-match them.
- Each matched file keeps the source it came from, so artwork and the Browse button name that source. TVMaze matches offer the show poster as well as the episode still.
- Put the title box on its own row in the Match tab, with Season and Episode beneath it.
- Fix the description field overlapping the embedded-value note in Metadata.
- Keep the file list and inspector side by side when settings were saved by an older layout.
- Sort menu items no longer repeat the word Sort.
- The Linux installer can install Python 3.12 for your user when the system has none, using uv.
- The Windows launcher can install Python 3.12 for your user, using winget or uv.

## 0.5.0

- Reorganize the window into a file list and an inspector with Match, Metadata, Artwork, and Subtitles tabs, so the fields you edit stay in view.
- Simplify the toolbar: an Add menu, a More menu, a sort dropdown, and an apply bar that shows the checked count.
- Add a row menu for matching, checking, moving, showing the folder, and removing files.
- Flatten the file table, color the status, and show a short guide for an empty list.
- Show the poster, overview, and reason for each match in the match review, and let you search for another title.
- Keep the TMDB picker's posters aligned in square tiles with a loading placeholder.
- Use a sidebar for Settings, and drop the "Ready" status message.
- Rename the matching actions to Match selected, Match all, and Unmatch.

## 0.4.1

- Fix a crash when background results arrived after the window that requested them had moved on.
- Load poster thumbnails reliably in the match review, and retry any that fail.
- Restyle dropdowns, spin box buttons, and scrollbars to match the rest of the app.
- Keep release tags such as 1080p, 4K, or pt1 in new filenames, separated by a dot, and leave them out of the TMDB search. A new Filenames setting can strip them.
- Redesign the TMDB artwork picker as a thumbnail grid with a language filter and a larger preview.

## 0.4.0

- Remember the last folder used to add or scan media.
- Find matches for any number of selected files in one review dialog, with posters and title-match labels.
- Flag matches whose title differs from the filename for checking, and show progress with cancel for matching, applying, and batch work.
- Show ✓, ⚠, and ✗ status markers, a file summary in the status bar, and keyboard shortcuts.
- Store the TMDB key in the system keyring when one is available.
- Simplify artwork to one choice per file; a matched image and a chosen image are kept separately.
- Confirm before removing files that have unwritten changes; the window size is remembered.
- Link subtitles faster in large folders.
- Show linked subtitles in a table with each status, the new name, and why it was linked, plus a summary.
- Remove the File list settings tab and automatic column fitting; set column widths by dragging.

## 0.3.0

- Organize processed media in a chosen save location and TV folder hierarchy.
- Sort and reorder files in the queue and batch renamer.
- Rename batches with patterns, counters, and matching subtitles.

## 0.2.9

- Sort or drag rows in the file queue and batch renamer to control their order.
- Choose a save location and optionally organize TV into show and season folders.

## 0.2.8

- Preview and rename checked files with patterns and counters, without changing metadata.
- Highlight the Add files and Scan folder actions.

## 0.2.7

- Make About attribution readable, including with larger text.

## 0.2.6

- Add a portable Linux installer and application-menu launcher.

## 0.2.5

- Add a double-click Windows launcher with automatic first-run setup.

## 0.2.4

- Recognize more TV episode filenames and use series and season folders when matching.
- Match episode titles without a separator before falling back to movies.

## 0.2.3

- Show video and audio track details in a media properties window.
- Bundle FFprobe for 64-bit Linux and Windows and credit FFmpeg in About.
- Widen the Apply column so its header fits beside the handles.

## 0.2.2

- Identify TV episodes by series and episode title when season and episode numbers are missing.
- Match differently named subtitles by episode, while flagging ambiguous links.

## 0.2.1

- Clear the file queue, with confirmation before discarding unwritten changes.
- Replace file-list instructions with column drag and resize handles.

## 0.2.0

- Refresh artwork review controls and the TMDB image picker for easier selection.

## 0.1.3

- Download original-resolution TMDB artwork and choose the largest image by default.

## 0.1.2

- Move the TMDB attribution to Settings → About.
- Use the MediaFlo logo in the desktop launcher.

## 0.1.1

- Preview embedded, local, and TMDB artwork with image dimensions.
- Choose alternative TMDB or local artwork, or remove embedded artwork.

## 0.1.0

- Automatically fit filename columns, with a settings reset and column drag guidance.
- Remember the file list's height and customizable column layout.
- Manage settings and About in a single tabbed window.
- Replace existing artwork sidecars, with an optional overwrite warning.
- Review, match, tag, and rename movie and TV files in batches.
- Discover adjacent SRT subtitles and rename them with language and caption markers.
- Customize subtitle handling and follow system or manual appearance settings.
- Add a MediaFlo logo, app version, and change notes.
- Warn before closing with unapplied changes.

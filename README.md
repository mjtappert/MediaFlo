# MediaFlo

MediaFlo is a desktop app for reviewing, renaming, and tagging MP4, M4V, and MKV movies and TV episodes on Linux and Windows. It looks up titles and artwork with TMDB, TheTVDB, or TVMaze. Music is not supported yet.

MKV files can be added, matched, and renamed as they are. Writing their tags and cover art needs [MKVToolNix](https://mkvtoolnix.download/): on Linux install your distribution's `mkvtoolnix` (or `mkvtoolnix-cli`) package; on Windows use the installer from the MKVToolNix website. Without it, MediaFlo renames MKV files and says that their tags were not written. MKV tags are written in place by `mkvpropedit`; if a later step fails, MediaFlo writes the earlier tags back.

## Screenshots

![The queue with matched files, a low-confidence match highlighted, and the inspector](docs/screenshots/main-window.png)

![The Subtitles tab showing a linked subtitle file and its rename status](docs/screenshots/subtitles-tab.png)

![The Compare tracks summary, with differing files listed first](docs/screenshots/compare-tracks.png)

## Install and run

MediaFlo needs Python 3.10 or later. If your computer doesn't have it, the installers add Python 3.12 for your user only, without administrator rights, and need an internet connection.

**Linux**

Extract or copy the complete MediaFlo folder to a permanent, writable location. Open a terminal in that folder and run:

```sh
./install_linux.sh
```

This uses your system Python if it is 3.10 or newer. Otherwise it installs Python 3.12 for your user with [uv](https://docs.astral.sh/uv/) into `~/.local`. If you already have Python 3.10 or newer, `python3 install_linux.py` does the same setup directly.

The installer creates a `.venv` Python environment, installs the dependencies, and adds **MediaFlo** to your applications menu for your user. The first setup needs internet access; no `sudo` is needed. If Python reports that `venv` or `pip` is unavailable, install your distribution's Python venv/pip packages and try again. Run the installer again after updating MediaFlo to refresh dependencies and the launcher.

Keep the project folder in place: the launcher uses its location. If you move the folder, remove or rename its `.venv` folder and run the installer again to recreate the environment and update the launcher. If an unrelated launcher already exists at the install location, setup will ask you to move it rather than overwrite it.

To set up and launch manually instead (this does not install an application-menu entry):

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m mediaflo
```

On later launches, run `.venv/bin/python -m mediaflo` from the MediaFlo folder without activating the environment.

**Windows**

Extract or copy the complete MediaFlo folder to a writable location, then double-click `MediaFlo.bat`. You can right-click it and choose **Send to → Desktop (create shortcut)** for easier access. Keep the launcher in the MediaFlo folder; a desktop shortcut can point to it there.

The first launch creates a separate `.venv-windows` environment and downloads the required Python packages, so it needs internet access and may take a few minutes. Later launches reuse that environment and open the app without a terminal window. If Python 3.10 or newer cannot be found, the launcher installs Python 3.12 for your user with winget, or with uv if winget is unavailable. If setup fails, the launcher keeps its window open with an error message. Internet access is also needed whenever package requirements change.

Use **Settings → Metadata** to choose where titles and artwork come from: TMDB (the default, movies and TV), TVMaze (TV only, no key needed), or TheTVDB (movies and TV, with its own project key from thetvdb.com). TMDB can also find an episode from its title; the other sources match by season and episode number. To match TV files by episode title instead, choose **Episode title (TMDB only)** under **Match episodes by**. The season and episode numbers in the filename are then ignored; a title that matches no episode falls back to the usual search.

On first launch, a welcome window shows the disclaimer and lets you enter a TMDB key, a TheTVDB key, or both; you can skip them and add them later. You need a TMDB account and API key for searches with TMDB. Enter the **API key**, not the API Read Access Token, under **Settings → Metadata**. It is stored in your operating system's keyring when one is available, such as Secret Service on Linux or Windows Credential Manager. Otherwise it is kept unencrypted in your local user settings. Don't share it. The app needs internet access to search and fetch artwork. This product uses the TMDB API but is not endorsed or certified by TMDB. Changes in the settings window take effect when you choose **Save**; **Cancel** discards them.

Use **Settings → Filenames** to keep release tags such as 1080p, 4K, or pt1 in new filenames; they are on by default and always left out of the TMDB search. Use **Settings → Appearance** to follow the system or choose Light or Dark. The choice is saved locally. On Omarchy, System uses the active Omarchy palette and follows theme changes; on other desktops, it uses the color scheme or palette reported by Qt's system integration.

Use **Settings → About** to see the app version, latest change notes, and third-party attribution. The complete [change history](mediaflo/CHANGELOG.md) is in the project.

Select a video and choose **Media properties** to see its resolution, codecs, audio languages and other track details. Choose **Compare tracks** to check the audio and subtitle languages of every file in the list: the summary lists the files whose tracks differ from the most common set, with what is missing or extra, and highlights those cells. Languages come from each file's embedded tracks and its linked subtitle files, which are marked "(file)". Check **Treat subtitle files like embedded tracks** to count a subtitle file the same as an embedded track in that language, and **Compare codecs and channels** to compare audio by codec and channel count as well as language. MediaFlo includes FFprobe and FFmpeg for x86-64 Linux (glibc 2.28 or newer) and x86-64 Windows, so no separate FFmpeg installation or internet connection is needed for media properties or grabbing frames on those systems. On other architectures it uses FFprobe from the system PATH, if available. See the [FFprobe notices](mediaflo/vendor/ffprobe/README.md) for licenses and source information. Keep the bundled files together when copying the app.

## Workflow

For filename-only batch renaming, check the desired video files and choose **Batch rename…**. Enter a pattern without the extension; for example, `Firefly - S01E<Inc Nr:01>` produces episode numbers 01, 02, 03, and so on in the order shown. Sort by original or new name, drag rows, or use **Move up/down** to change that order; restore the initial order with **Original queue order**. Sorting by new name uses the current preview, then recalculates counters. Use the counter controls and **Insert counter** to set its starting number and padding, and **Step** to change the increment. **Insert original name** adds the existing filename without its extension. Review the preview and confirm before files are renamed. Matching SRT subtitles follow the subtitle renaming setting in the main window and your subtitle settings. This tool does not require a TMDB match or change embedded metadata. It will not overwrite existing files; rename cycles and destinations that already exist must be handled separately.

1. Add MP4, M4V, or MKV files and SRT subtitles, drop files or folders onto the list, or scan a folder. Folder scans include files in the folder and all its subfolders, with progress shown in the status bar and a Cancel button; files already in the list are skipped. Matching subtitles appear in their video's Subtitles column and preview, rather than as separate rows. Sort by original or proposed name, drag rows, or use **Move up/down** to reorder the queue. **Original queue order** restores the order files were added.

2. Select each file and check the search title and movie/TV type; for TV, confirm its season and episode. **Match selected…** (Ctrl+M) finds TMDB results for the selected files and opens one review dialog for all of them: each file lists its results with posters and a title-match label, and you can pick a different result, leave a file unchanged, or use the top suggestions. **Match all** (Ctrl+Shift+M) takes the top result for every unmatched file, including unchecked files, and flags any whose title differs for checking. MediaFlo recognizes episode codes such as `3 Body ProblemS01E01` and `3 Body Problem_S1E1`. It also tries to identify a series and episode by title, including names such as `3 Body Problem Countdown`, before treating the file as a movie. A series folder and optional season folder (such as `Season 01` or `S1`) can provide missing context; an explicit episode code takes precedence over the folder. Episode-title matching requires a matching TMDB series and episode and can use a series named in a subtitle. Otherwise it lists the TMDB results, best title match first. Review every result before applying; **Unmatch selected** clears a match and restores the original filename and embedded metadata. Ambiguous episode titles require manual selection.
3. Review the proposed filename and metadata. Edit them as needed; checking **Keep existing** preserves the value already embedded in the file, including an empty field. Each field shows its embedded value beneath it, changed fields are outlined, and **↺** returns a field to its proposed value. Empty proposed fields leave existing tags unchanged. The artwork panel shows the source and pixel dimensions of the image that will be embedded. When matching, MediaFlo downloads the available TMDB poster or episode still with the highest pixel count at its original resolution. For a TV episode matched through TMDB or TheTVDB, the TVMaze episode still is also checked, and whichever image is larger becomes the default. Use **Browse artwork** or **Choose file** to pick another image; for a TV episode, the picker also lists its TVMaze still. **Grab frame…** takes a frame from the video itself at its full resolution: move the slider, or step 5 seconds at a time, and watch the preview. Frames are saved as lossless PNG, or as high-quality JPEG when the PNG would be over 20 MB; non-square pixels are corrected to the shape the video is shown at, and HDR video is tone-mapped so the frame is not washed out. **Take this frame from** can use the same moment for the selected files or for every file in the list, for example the same point in every episode of a season; files shorter than that moment use their last second. The artwork menu selects **Use matched image**, **Keep embedded**, **Remove artwork**, or **Chosen image**. The artwork picker lists images largest first and previews the original that will be embedded. Images larger than 20 MB are rejected, not downscaled. **Keep existing artwork** preserves the embedded image regardless of any selection; uncheck it to change the selection. Matching subtitles in the same folder are previewed and renamed by default; uncheck the subtitle option to leave them alone for the entire batch.
4. Check the files you want to process and choose **Apply** at the bottom of the window. A review window lists what will happen to each file—renames, moves, tag changes, artwork, subtitles, and .nfo files—and marks files that cannot be applied. Choose **Export…** to save the list as a CSV file. Optional sidecar artwork is off by default. When enabled, it replaces an existing JPG or PNG sidecar with the same destination name and format. Video and subtitle destinations are not overwritten.

Add files and Scan folder remember their last selected folder across launches. On first use, or if that folder is unavailable, they open the system Videos folder when available, otherwise the home folder. This is separate from the save location.

Drag the divider below the file list to change its height. Column headers show drag handles for reordering and edge grips for resizing; these layout preferences are saved locally. Long filenames are shortened to fit their columns; drag a column's edge to widen it, and the width is kept. Status shows ✓ for done, ⚠ for files to check, and ✗ for failures.

To set the same series, season, genres, network, album, artist, or comment in several files, select them and choose **More ▾ → Edit fields…** (Ctrl+E) or right-click them. Fields left blank are not changed.

Shortcuts: Ctrl+O add files, Ctrl+Shift+O scan folder, Ctrl+M match selected files, Ctrl+Shift+M match all, Ctrl+B batch rename, Ctrl+E edit fields, Ctrl+Return apply checked files, Ctrl+, settings. In the file list, Space checks the selected rows and Delete removes them without changing the files on disk.

Use **More ▾ → Clear queue** to remove all files from the list without modifying or deleting them. MediaFlo asks for confirmation if the queue contains unwritten changes.

**Settings → Artwork** controls the warning shown before replacing existing artwork sidecars; the warning is enabled by default and the choice is saved locally. Sidecars are written only for selected replacement artwork, not when preserving or removing embedded artwork. Removing artwork never deletes existing sidecar files. The check is made before processing, so files created during the batch may not be listed. Artwork is staged before the video is committed and replaced afterward; if replacement fails, the video remains saved and the batch reports a warning. Symbolic-link and non-file artwork destinations are not replaced.

For TV episodes, the Artwork tab also has **Show and season posters**. With **Settings → Save location → Save show and season posters** turned on, applying saves the show poster as `Poster` and each season's poster as `Season 01`, `Season 02`, and so on, all in the show folder, as JPEG or PNG. The show folder must be known: TV organization is on, or the episode is in a `Season NN` folder. By default the best poster from the matched source (TMDB, TheTVDB, or TVMaze) is used and existing posters are kept; choose **Browse…** or **Choose file…** to pick one, which then replaces the existing poster for that show or season. **Open ThePosterDB** opens its website in your browser: ThePosterDB has no public API and its terms do not allow automated downloads, so download a poster there yourself and use **Choose file…**. Poster choices are not kept between sessions. Undo removes posters it wrote and restores ones it replaced.

When a save location is set, a **Move to …** checkbox appears beside **Apply**. Uncheck it to tag and rename files in their current folders, for example to retag a library that is already organized; the choice is remembered. After Apply, files that were applied without problems leave the list; files with warnings or failures stay so you can check them, and undo adds files back. Turn this off under **Settings → Appearance → File list**.

**Settings → Save location** optionally moves processed videos, matching subtitles, and enabled artwork sidecars to a selected folder. Leave it empty to keep files in their original folders. Enable TV organization to create `Show Name (Year)/Season 01/` beneath the selected folder; the year is the series start year from TMDB, and is omitted if unknown. Movies go directly in the selected folder. The filename-only batch renamer always works in the original folder.

MediaFlo writes MP4 tags into the video itself, without copying it: only the small part of the file that holds the tags changes, and the audio and video data stay untouched. A file that is not renamed is simply retagged where it is. Before writing, MediaFlo backs up the part it changes to its app-data folder; if a later step fails, or MediaFlo closes unexpectedly, the file is put back the way it was. When a file starts with its tags ("fast start") and the new tags no longer fit there, the updated tags are written at the end of the file and the old space is left empty, so the audio and video data still never move; such a file then no longer starts with its tags, which only matters when it is streamed over plain HTTP. Renamed files are then moved: on the same drive this is instant, using a hard link or, on filesystems without them such as FAT and exFAT, a rename; to another drive the tagged file is copied to its destination and the original removed, which needs free space there for that file. Nothing at the destination is ever replaced. Turn off in-place writing under **Settings → Save location** to have MediaFlo tag a copy of each video instead. Files are processed individually; a failure does not roll back earlier successes. Keep backups of important media and try a small batch first. The file list, matches, and edits are saved when the app closes and restored the next time it starts; files that were moved or deleted in the meantime are left out. Turn this off under **Settings → Appearance → File list**.

When restoring is turned off, closing with unapplied file edits or match choices asks for confirmation. Simply adding files does not change them and does not trigger the warning.

The Subtitles column is coloured when something needs a look. Red means linking needs attention or the file is empty, unreadable, or has no subtitle cues. Orange means a subtitle was linked by episode number alone, has broken timing, or its text looks like a different language than its label. Yellow means subtitle settings leave it unrenamed, or the text is not UTF-8, has overlapping cues, or has empty cues. Click the cell to open the Subtitles tab, whose Quality column lists each problem. Language checks cover English, French, Spanish, German, Italian, Portuguese, and Dutch. Subtitles must be in the same folder as the video. MediaFlo accepts the original video basename, and can also link differently named subtitles using a matching series and episode number or a matched episode title. For example, after matching `3 Body Problem - Red Coast.mp4`, it can link `3 Body Problem_S01E01.en.srt`. Links that match multiple videos are flagged instead of guessed; rename or move the subtitle to resolve them. Check the subtitle preview after matching and before applying changes. Subtitle filenames need a language such as `.en.srt` or `.fr.srt`; language codes are case-insensitive, and English/ENG and French/FRE/FRA are also recognized. Other two- or three-letter codes are kept as given. A CC or SDH marker, before or after the language, becomes `.cc` after it: for example, `.en.SDH.srt` becomes `.en.cc.srt`. Separators between markers can be dots, spaces, hyphens, or underscores. Adjacent subtitles are discovered automatically and previewed; only their filenames change, not their contents or metadata.

Open **Settings → Subtitles** to set an optional default language for filenames without one, or choose whether to rename regular subtitles and CC/SDH captions. With no default, a missing or ambiguous language prevents the associated video from being changed; the preview explains why. Set a default only if you know the unlabeled files' language. Turning off a subtitle category or subtitle renaming leaves those files behind unchanged when the video is renamed. These choices are saved locally. A conflicting subtitle destination prevents that video from being changed. Symbolic-link subtitles are not renamed. If removing an original subtitle fails after the video is saved, both copies are kept and the batch reports a warning.

Movie filenames default to `Title (Year).mp4`; TV filenames default to `Series - S01E01 - Episode Title.mp4`. The proposed name can be edited. Plex and Jellyfin may prefer online or sidecar metadata depending on their library configuration; embedding artwork does not guarantee either player will display it.

## Development

For a release, update `__version__` in `mediaflo/__init__.py` and add a matching section at the top of `mediaflo/CHANGELOG.md`. Publishing a GitHub release tagged `v<version>` runs the Release package workflow, which attaches `MediaFlo-<version>.zip` containing only the app; the Tests workflow runs the suite on every pull request.

```sh
python -m unittest discover -s tests -v
```

Tests that create MP4 files require `ffmpeg` on the system path. No TMDB account is needed for the tests.

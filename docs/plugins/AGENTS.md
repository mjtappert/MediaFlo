# MediaFlo plugin authoring instructions

Give your coding agent a link to this guide. If it reads an `AGENTS.md` file
automatically, add the link to that file in your plugin repository. For example:

> Build a MediaFlo plugin that [describe the task]. Follow the MediaFlo plugin
> authoring guide at [link]. Start with its manifest and QML panel, and verify
> the plugin in MediaFlo at its minimum dialog size.

These instructions apply to MediaFlo builds that include **Settings → Plugins**.

Before using a part of the API, check its tier in the [plugin API stability
page](../plugin-api-stability.md): stable parts only grow, provisional ones
(anything added in the last few minor versions) may change in any minor
version, and a deprecated one keeps working for at least three minor versions
and six months. The page also lists what each MediaFlo version added and how to
check, in QML and in an adapter, that the MediaFlo a plugin runs in has a part.

## What to build

- Build a Qt Quick panel, not a standalone application. Use a root `Item` and
  let MediaFlo provide the dialog, theme, and window sizing.
- Keep the plugin in its own folder. Put `plugin.json` and the entry `.qml`
  file directly in that folder. Keep any additional QML and assets local to
  the plugin; do not reference absolute paths into a MediaFlo checkout.
- API 1 loads QML and does not discover Python entry points or give plugins
  arbitrary new backend capabilities, except for the documented optional
  adapters: output destination, upload, metadata source, and worker. If a feature needs another host operation
  that isn't exposed, propose a host API addition rather than depending on
  private Python or QML internals.
- Plugins are trusted local code and are not sandboxed. Document any local
  files, services, or capabilities the plugin uses. Do not silently change
  source media or settings.

For example, save this as `plugin.json` next to `Example.qml`:

```json
{
  "api": 1,
  "id": "example-panel",
  "name": "Example Panel",
  "entry": "Example.qml"
}
```

Save the manifest as UTF-8. Use an ID that starts with a lowercase ASCII
letter and contains only lowercase ASCII letters, digits, or hyphens. IDs
must be unique within the configured folder. Use a display name of 1–24
characters after trimming whitespace. In
**Settings → Plugins**, select either one plugin folder or a folder of
immediate plugin subfolders, enable plugins, and save. A single plugin gets
its own launcher; multiple plugins appear in the **Plugins** menu.
An optional `version` string (up to 32 characters, e.g. `"0.1.0"`) identifies
your plugin release independently of the MediaFlo version and manifest API.
An optional `icon` string, such as `"video"`, selects a shared [MediaFlo
icon](../../mediaflo/icons.py) for the single-plugin launcher.
An optional `logo` string names a PNG, JPEG, WebP, or SVG image inside the
plugin folder. It appears beside the plugin in **Settings → Plugins**; paths
outside the plugin folder are rejected.
An optional `symbol` string names an SVG file inside the plugin folder: a
16×16 line drawing that strokes or fills in `currentColor`. MediaFlo draws it in
the theme's text color in place of `icon` on the plugin's button, in menus, and
in the tray menu. Keep a shared `icon` too, because older MediaFlo versions
ignore `symbol` but reject icon names they do not know.
An optional `color` string gives the plugin's brand color as `#rrggbb`. MediaFlo
draws the plugin's header button with a soft wash of it (about 14% on light
themes and 22% on dark ones) and an outline in it, instead of the accent fill.
Text and symbol stay in the theme's text color, so they read on every theme,
including Omarchy themes, whose colors change with the desktop. To configure it
properly:
- Use the main color of the plugin's logo, so the button, the logo in
  **Settings → Plugins**, and the plugin's own window header match.
- Pick a mid-tone with real saturation, such as `#1fb85a` or `#7e47d8`. Very
  light or very dark colors, grays, and near-black vanish as a wash on one of
  the themes.
- Avoid red, orange, and the theme's accent blue, which MediaFlo uses for errors,
  warnings, and its own actions.
- Do not draw the color into the plugin's `symbol`; the symbol must stay
  `currentColor` so MediaFlo can draw it in the theme's text color.
An optional `menu` list adds up to four entries to the plugin's header button,
such as `{"id": "browse", "text": "Browse the server", "icon": "folder",
"when": "uploadReady"}`. Leave `when` out to always show an entry; use
`"uploadReady"` for entries that need the plugin's server. Choosing an entry
opens the plugin's window and sets `transcoder.state.menuRequest` to `{id,
serial}`. Handle it when `serial` grows, both on load and when the state
changes, since the state object is replaced on every update:
```qml
property int handledRequest: 0
readonly property var menuRequest: transcoder.state.menuRequest || ({ id: "", serial: 0 })
onMenuRequestChanged: handleMenu()
Component.onCompleted: handleMenu()
function handleMenu() {
    if (menuRequest.serial <= handledRequest)
        return
    handledRequest = menuRequest.serial
    // act on menuRequest.id
}
```
An optional `mediaflo` string names the oldest MediaFlo version the plugin
works with, such as `"1.14.5"`. Older MediaFlo refuses to install or update it
and says which version it needs. Set it when the plugin uses a feature that
version added, instead of checking for the feature (MediaFlo 1.14.5 and later
honour it; older versions ignore it).
An optional `stage` string, `"alpha"` or `"beta"`, marks a plugin that is early
in development. MediaFlo shows a small ALPHA or BETA badge beside its name in
**Settings → Plugins**. Leave it out once the plugin is stable. The plugin may
show the same badge in its own window header.
An optional `badge` string, at most 12 characters such as the plugin's name,
marks the files the plugin makes in MediaFlo's file list (MediaFlo 1.14.1 and
later). It is drawn in the plugin's `color`, with "Made by" and the plugin's
name in its tooltip, and follows the file when Apply renames or moves it.
Outputs the plugin's encodes finish are marked automatically; mark other files
the plugin writes with `badgeFiles(paths)`, which needs the manifest `badge`
(`state.badge` is the badge, or `""`). Add a badge when users benefit from
knowing where a file came from, such as files a plugin made without anyone
adding them.
An optional `updates` string names a public GitHub repository as
`"owner/name"`. When MediaFlo checks for its own updates, it also reads that
repository's latest release and offers it when the release tag, such as
`v0.2.0`, is newer than `version`. Private repositories cannot be read without
signing in to GitHub, so MediaFlo skips them quietly. Users can also set or
change the repository for each plugin in **Settings → Plugins**.
Four optional strings each name a Python adapter, a `.py` file inside the
plugin folder, for work the QML window cannot do alone:

| Field | Adapter | Use it to | MediaFlo |
| --- | --- | --- | --- |
| `destination` | [Output destination](#output-destination-adapter) | Receive finished encodes, chosen in **Settings → Saving files**. | 1.13.0 |
| `upload` | [Upload](#upload-adapter) | Upload the files Apply and Automation write; appears under **Move to**. | 1.13.4 |
| `worker` | [Worker](#worker-adapter) | Do the plugin's own work on files in the background, such as reading or converting them. | 1.14.7 |
| `metadata` | [Metadata source](#metadata-source-adapter) | Supply titles, details, and artwork beside the built-in sources. | 1.14.0 |

A plugin may name several, except `upload` and `worker` together. Upload and
worker adapters share one `host` object. Python adapters run as trusted code
with the user's permissions, just like the plugin's QML.

### Output destination adapter

The destination module defines:

```python
def transfer(file_path, filename, options, report, cancelled):
    ...
```

MediaFlo calls this function on a worker thread for each verified transcode.
`file_path` is a `pathlib.Path` to a local staging file; `filename` is its
suggested output name; `options` is the dictionary saved by that plugin's QML
window in `transcoder.state.destinationOptions`; `report` is the progress
callback; and `cancelled` is a `threading.Event`. Return `None` only after a
successful transfer. Raise an exception on failure. The host deletes the
staging file after success and retains it, reporting its location, after a
failure or cancellation.

Call `report(status, fraction=None, speed="")` when transfer status changes.
`status` must be non-empty text of at most 300 characters; `fraction` is
`None` or a number from 0 to 1; and `speed` is optional display text of at most
80 characters. The host shows these values in the active plugin pill and
progress bar. Check `cancelled.is_set()` during long transfers and stop promptly
when requested. Do not write secrets to status text or the manifest. The
destination plugin decides the remote path and its overwrite policy.

For example, the plugin's QML can edit and persist adapter options:

```qml
TextField {
    id: server
    text: transcoder.state.destinationOptions.server ?? ""
}
Button {
    text: qsTr("Save destination")
    onClicked: transcoder.saveDestinationOptions({ server: server.text })
}
```

The provider's `transfer()` receives `{"server": ...}` in `options`. Use an OS
credential store for passwords or tokens rather than saving them in these
ordinary QSettings values.

### Upload adapter

MediaFlo 1.13.4 adds an optional `"upload": "upload.py"` manifest field for
plugins that copy the files Apply and Automation write somewhere else, such as
an SFTP server. The module defines:

```python
def upload(files, options, host):        # required, worker thread
    ...
def target(options):                     # optional, main thread, no network
    return {"kind": "SFTP", "label": "me@host:/media", "ready": True}
def targets(options):                    # optional, main thread, no network
    return {"library": {"host": "nas", "folder": "/media"}}
def action(name, options, host):         # optional, worker thread
    ...
```

`targets` lists the destinations users can choose beside **Move to**, by stable
ID. The host passes the chosen option map to `target` and `upload`. Use the
empty ID to preserve a legacy selection. When a selected ID is no longer
listed, Apply and Automation will not select another destination. Detect host
support with `transcoder.state.uploadTargets`; `uploadTarget` holds the
selected destination ID.

`files` is a list of `{"path", "relative", "group", "source", "root",
"staged"}`:
- `path`: the local file.
- `relative`: its path under the remote folder.
- `group`: the applied change it belongs to.
- `source`: where it was before the change, or `""` when the change wrote it.
- `root`: the save location it is under.
- `staged`: true for a copy made only to be uploaded.

Return `{"uploaded": [paths], "errors": {path: message}, "removeLocal": ...}` or
`None` when everything uploaded. `removeLocal` is a bool for every change, or a
list of uploaded paths for only the changes holding them. The host deletes
local copies only for changes whose files all uploaded, and always deletes
staged ones. `host` provides `report(status, fraction, speed)`, `cancelled`,
`interactive`, `ask(title, text, secret=False)`, `choose(title, text,
choices)`, `secret(name)`, `data_folder`, `memory` (one dict per plugin, shared
by every call while MediaFlo runs), `background`, `activity(text)`, and
`tool(name)` (MediaFlo's `"ffmpeg"` or `"ffprobe"` path, or `""`; 1.14.7+), and,
for plugins that make subtitles, `subtitle_settings()`, `subtitle_kind(path="",
name="")` (`{"captions", "forced", "guessed"}` from a name or title, else the
SRT's text), and `subtitle_suffix(language, captions, forced)` (1.14.8+; check
with `hasattr`). Follow MediaFlo's subtitle naming with these rather than your
own rules; see [Plugins that make subtitles](../plugins.md#plugins-that-make-subtitles). When
`host.interactive` is false (Automation), never wait for an answer: fail with a
clear message instead.

When `host.background` is true, MediaFlo keeps running after the call, so
`upload` may return `{"queued": [paths]}` and send the files from its own
threads. Queued files count as uploaded and the host never deletes them, so the
plugin removes them after sending, as `staged` and its settings say. When
`host.background` is false (a one-off command-line run), upload before
returning. Report background work with `host.activity("Uploading 3 files")`
from any thread and `host.activity("")` when done. Add a progress from 0 to 1
when known, `host.activity("Uploading 3 files · 42 MB/s", 0.4)`, and put a
transfer speed in the text: the status line shows both (MediaFlo 1.14.2 or
later). The plugin button then shows
it is working, and quitting asks first.

Two more optional functions support a queue:
- `resume(options, host)` runs once at start, off the main thread. Pick up
  work saved in `host.data_folder` and return quickly.
- `query(name, options, host)` runs on a MediaFlo worker thread for quick questions,
  such as queue state, or pause, resume, and cancel. Never touch the network
  in it, and answer within two seconds or get `""`. QML calls `transcoder.queryUpload(name, options)` and gets the result
  as text, or `""` when it failed.

From QML, check `transcoder.state.canUpload`, then use
`transcoder.saveSecret(name, value)`, `transcoder.hasSecret(name)`,
`transcoder.chooseFile(title, start)`, and
`transcoder.runUploadAction(name, options)`, whose result is in
`transcoder.state.uploadAction` (`{name, running, ok, text}`). Actions get a
background host, so they may queue work too, such as downloads.
Saving with `transcoder.savePluginSettings(...)` refreshes the footer target
shown in the main window.

Plugins that bring files to this computer can call:
- `transcoder.defaultFolder(ask)`: MediaFlo's default scan folder. When none is
  set and `ask` is true, the user chooses one.
- `transcoder.automationFolder()`: the first watched Automation folder, or
  `""`. Files placed there are applied and uploaded automatically.
- `transcoder.addFiles(paths)`: adds files to the main window's list, as a drop
  does. It returns false when none exist or MediaFlo is busy.

These need MediaFlo 1.13.4; check `typeof transcoder.addFiles === "function"`.

To hand files to another plugin (MediaFlo 1.15.0; check
`typeof transcoder.sendFiles === "function"`):
- Plugins are kept apart until the user allows it (`state.pluginsIsolated`,
  on by default). When the user turns on a send or accept setting while it is
  on, call `transcoder.askToConnectPlugins()`; MediaFlo asks and returns true
  once allowed.
- `transcoder.receivers()`: `[{id, name}]`, the enabled plugins the user lets
  take files. Offer them in a setting that is off by default. Tell the user
  that a plugin is listed only once its own accept setting is on, and call
  `receivers()` again when the choice is opened.
- `transcoder.sendFiles(id, paths)`: sends existing local paths; false when
  that plugin does not accept files.
- A plugin that takes files sets `"receives": true` in `plugin.json` and
  offers its own setting, off by default, that calls
  `transcoder.setAcceptsFiles(on)` (saved in `state.acceptsFiles`). Files
  arrive in `state.receivedFiles` as `{serial, from, fromName, paths, details}`; queue
  them, and start work only if the user asked for that in another setting.
- Leave `receives` out of metadata sources and other plugins that do not
  work on files the user adds; they should not offer the accept setting.
- MediaFlo 1.16.0: `transcoder.sendFiles(id, paths, details)` adds a small
  map of plain values (64 KB of JSON at most), received as
  `receivedFiles.details` (`{}` when none), such as which video results belong
  to, so work can be sent back to the plugin that asked for it.
  `transcoder.openPlugin(id)` opens another enabled plugin's window
  (`state.canOpenPlugins`).
- MediaFlo 1.16.1: `transcoder.hasPlugin(id)` is true when another plugin is
  installed and on. Hide what you offer through a plugin that isn't, and keep
  showing it on older hosts, which lack the slot.
- MediaFlo 1.16.2: when `state.queueMemory` is true, `transcoder.saveQueue(extras)`
  remembers the queue rows with their edits plus `extras` (plain values the
  plugin keeps itself, such as per-file settings keyed by path); an empty queue
  forgets it. Call `transcoder.restoreQueue()` once at start-up; it refills an
  empty, idle queue (changed files are rescanned without edits, missing ones
  left out) and returns the saved `extras` or `{}`. Save only after restoring,
  so the empty start-up queue never overwrites what was saved, and call
  `transcoder.forgetQueue()` when the user turns the setting off. Offer it as
  a setting that is on by default.
- MediaFlo 1.16.1: `sendFiles(id, [], details)` sends the details alone.
  Answer every request for results this way when there are no files, such as
  `{subtitlesFor, status: "failed" | "stopped", reason}`, and have the asking
  plugin end its waiting state on it, so it never shows work as still going.
- MediaFlo 1.16.0, encoders: `transcoder.addSidecars(source, paths)` copies
  SRT, ASS, SSA, or WebVTT files beside the encode of the queued `source` once
  it is published (or at once if it is), named after the encode with each
  file's own language and flags. Re-sending replaces MediaFlo's own copies
  only. Never embed such subtitles yourself (`state.sidecars`).

### Worker adapter

For work on files that is not an upload, such as reading subtitles from a
video, name a Python file in the manifest's `"worker"` field (MediaFlo 1.14.7
or later). It may define `action(name, options, host)` (worker thread),
`query(name, options, host)` (a worker thread, two seconds at most), and `resume(options, host)`,
with the same `host` as the upload adapter. The plugin does not become an
upload target. A manifest names `upload` or `worker`, not both.

From QML, call `transcoder.runAction(name, options)`, read
`transcoder.state.uploadAction` (`{name, running, ok, text, progress}`), ask
quick questions with `transcoder.queryAction(name, options)`, and stop with
`transcoder.cancelAction()`. Report progress with `host.report(text, fraction)`
and check `host.cancelled.is_set()` often. Set `"mediaflo": "1.14.7"` in the
manifest, or check `typeof transcoder.runAction === "function"`.

To review SRT files the plugin wrote, call `transcoder.fixSubtitles(paths,
fixes)`, which opens MediaFlo's **Clean up subtitles** window on them with
fixes such as `"ocr"` and `"spelling"` ticked, and records the result with
Undo. Reuse it rather than building a subtitle editor (MediaFlo 1.14.7). A
third argument maps each `.srt` path to a `pictures.json` index of the pictures
its lines were read from, shown beside each line (MediaFlo 1.14.9, when
`transcoder.state.subtitlePictures`); see "Reviewing subtitles a plugin made" in
plugins.md for the format.

### Metadata source adapter

Name a Python file in the manifest's `metadata` field to supply titles,
details, and artwork beside TMDB, TheTVDB, and TVmaze (MediaFlo 1.14.0 or
later). The plugin `id` is the source ID and cannot be `tmdb`, `tvdb`, or
`tvmaze`. A metadata plugin still needs its QML `entry`, which holds its
settings.

Required, and checked in review:
- The plugin window **must** have an **Information** (or **About**) button
  that opens a page crediting the provider in the words it requires, linking
  to its site and terms, showing its logo wherever the provider requires it,
  and saying the plugin and MediaFlo are not endorsed by the provider unless
  they are.
- The adapter **must** set `ATTRIBUTION`, the provider's required credit (plain
  text, at most 500 characters). MediaFlo will not load it without one.
- The plugin **must** follow all of the provider's other terms: rate limits
  (use `host.wait(seconds)`), caching rules (use `host.data_folder`), client
  registration, user agreements, and logo rules. Omit `LOGO` when the
  provider's brand rules do not allow its logo in MediaFlo.

```python
NAME = "AniBase"                      # optional, at most 24 characters
KINDS = ("tv",)                       # optional: ("movie", "tv") by default
SITE = "https://anibase.example"      # optional
ATTRIBUTION = "Data from AniBase. Not endorsed by AniBase."  # required
LOGO = "provider.svg"                 # optional: SVG or PNG in the plugin folder
LOGO_DARK = "provider-dark.svg"       # optional


def title_url(kind, identifier):      # optional
    return f"https://anibase.example/anime/{identifier}"


class Client:
    def __init__(self, host):
        self.host = host

    def search(self, kind, query):
        self.host.wait(2)
        return [{"id": 7, "name": "Cowboy Bebop", "first_air_date": "1998-04-03",
                 "poster_path": "https://anibase.example/7.jpg"}]

    def details(self, item, result):
        values = {"series": result["name"], "year": 1998, "season": item.season,
                  "episode": item.episode, "title": "Asteroid Blues"}
        return values, result.get("poster_path")


def client(host):
    return Client(host)
```

MediaFlo's **Settings → Matching & metadata** lists the source with an
**Open settings** button that opens the plugin window, so put the provider's
options and keys there (`transcoder.saveSecret`, then `host.secret` in the
adapter). To let the user make the source MediaFlo's default provider, add a
switch bound to `transcoder.state.preferredSource` that calls
`transcoder.setPreferredSource(checked)`; check
`transcoder.state.canSupplyMetadata` first. Never change it without the user
asking.

For quick questions from the window, such as the cache size or clearing the
cache, define `query(name, options, host)` in the adapter and call
`transcoder.queryMetadata(name, options)` from QML (MediaFlo 1.14.5 or later).
It returns the answer as text, `""` without `query` or on failure, and runs on
the window's thread, so keep it fast and never search or fetch there.

The provider logo (`LOGO`, `LOGO_DARK`) is shown in the Match window,
**Match all ▾**, **Settings → Matching & metadata**, and **Settings → About**.
Without `LOGO`, the manifest `logo` is used.

Optional attributes: `FIELDS` declares custom metadata fields, e.g.
`FIELDS = {"anibase_id": {"label": "AniBase ID", "mkv": "ANIBASE_ID", "mp4":
"ANIBASE_ID", "nfo": "anibaseid"}, "score": "AniBase score"}`. Return them from
`details` under the same names; MediaFlo shows them in the Metadata tab, embeds
them (MKV global tag, MP4 freeform `----:com.apple.iTunes:<mp4>`), writes them
in .nfo files, and undoes them. Names match `[a-z][a-z0-9_]{0,31}`, labels are
at most 40 characters, at most 20 fields, and no field may reuse a tag MediaFlo
writes (`TITLE`, `RATING`, `plot`, `uniqueid`, …). `UNIQUE_ID = "anibase"` sets
the .nfo `<uniqueid type>` (defaults to the plugin `id`). See
[Custom fields](../plugins.md#custom-fields).

Several sources: set `SOURCES = {"key": spec, ...}` (up to 8, keys
`[a-z][a-z0-9-]{0,23}`), where each spec is a dict or object with the
single-source attributes plus its own `client(host)`. Source IDs are
`<plugin id>.<key>`; never rename a key once released. Options, secrets,
`data_folder`, and `memory` are shared by the plugin (use
`host.data_folder / host.key`); `wait` is per source. QML gets
`transcoder.state.metadataSources` (`[{id, key, name}]`) and
`transcoder.state.preferredSourceKey`, and calls
`transcoder.preferSource(key)` (`""` hands it back to TMDB). Raise
`LookupError` from `details` for a missing episode. See
[Several sources in one plugin](../plugins.md#several-sources-in-one-plugin).

Optional client methods: `episode_by_title(item, include_folder)`,
`episode_orders(id)`, `order_position(id, order_id, season, episode)`,
`aired_episode(id, item)`, `art_options(media, id, key)`,
`poster_options(series_id, season)`, `artwork_options(kind, id, season,
episode)`, `artwork(url)`, and `redact(text)`; see
[Metadata sources](../plugins.md#metadata-sources) for their formats.
`host` offers `language`, `artwork_language`, `country`, `options`,
`secret(name)`, `session`, `memory`, `data_folder`, and `wait(seconds)`. The
client runs on worker threads; raise an exception with a short message on
failure.

Support the command line: the adapter also runs from `mediaflo-cli match` and
`mediaflo-cli watch` (`--source <id>`), headless and without the plugin
window. Never import Qt or QML or prompt; take settings from `host.options`
and keys from `host.secret` (`""` on a server without a keyring, so name the
missing key in the error). Each run is a new process, so `host.memory` starts
empty and `host.wait` does not pace against the app or other runs: keep
caches, download dates, and ban markers in `host.data_folder`. Check it with
`mediaflo-cli match --source <id> --auto --dry-run <folder>`.

### Background work and the tray

Add `"tray": true` to the manifest when the plugin works in the background.
MediaFlo then turns on **Keep MediaFlo running in the system tray** when the
plugin is installed and again with each new `version`; a user who turns it off
keeps it off until the plugin's next update.

Add `"app": true` too when the plugin is useful on its own, as Courier is
(MediaFlo 1.14.2 or later). The user can then add it to their app launcher, and opening it there
shows only the plugin's window, with MediaFlo in the tray. MediaFlo offers this
the first time the plugin opens and in Settings → Plugins. A plugin may offer a
switch of its own: `transcoder.state.app` is `{supported, added}`, and
`transcoder.setAppLauncher(on)` returns `""` or the reason it failed. Show the
switch only when `state.app` exists and `state.app.supported` is true. The
entry runs `mediaflo --plugin <id>`; a second start of MediaFlo hands its
request to the one already running, so the plugin must not assume the main
window is open or visible. Older MediaFlo ignores `app`. See
[Plugins as apps](../plugins.md#plugins-as-apps).

The app entry and the window take their name from `name` and their icon from
`logo`, so give an app plugin a `logo` that reads well from 16 to 256 pixels.
On Windows (MediaFlo 1.14.3 or later), the plugin's window gets its own
taskbar button and progress under the AppUserModelID `MediaFlo.Plugin.<id>`.
MediaFlo handles the window icon, taskbar identity, and Start menu shortcut:
do not set them from the plugin, do not write shortcuts, launcher entries, or
taskbar pins yourself, and do not run shell or PowerShell commands to do so.
Security software treats programs that rewrite shortcuts or pins as malware.
Changing the plugin's `id` gives it a new app entry and identity, so keep the
`id` stable once it has shipped.

While the plugin does work of its own, such as a transfer started from its
window, call `transcoder.setActivity("Uploading 3 files")`, and
`transcoder.setActivity("")` when done (check
`transcoder.state.canReportActivity` first). Pass a second argument from 0 to 1
when the plugin knows how far along it is, `setActivity("Uploading 3 files ·
42 MB/s", 0.4)`, so the status line and the taskbar show real progress
(MediaFlo 1.14.2 or later; -1 means not known). The activity shows in the footer,
closing the plugin window hides it instead of stopping it, and quitting
MediaFlo asks the user to confirm before stopping the work. Encodes, scans,
destination transfers, and upload actions count as work automatically. Work an
upload adapter runs on its own threads is reported with `host.activity(text)`
instead (see the upload adapter section). Save it so `resume()` can continue it
after a restart.

### Remote control

MediaFlo 1.17.0 can be controlled from MediaFlo on another computer. Every
plugin should let the user do its main work from there: when
`transcoder.state.remoteControl` is set, call `transcoder.setRemote(description)`
with its queue (`items`), a few key `settings`, and its main `actions` (adding
files with `pick: "files"` or `"folder"`, starting, removing selected rows with
`items: true`), at start and whenever any of it changes. Handle
`transcoder.state.remoteRequest` from a `Connections` on `transcoder`'s
`changed` signal, not `onJobChanged` (changes made inside that binding's update
are lost), guarding on its growing `serial`, as if the user
had done it in the window, and answer with `transcoder.remoteDone(serial, ok,
message)` before returning. Never open a dialog for a remote request, and never
put secrets in the description. See [Remote control](../plugins.md#remote-control).

### AutomationFlo

MediaFlo 1.18.4 draws how files move through it, plugins included. Add a
`"flow"` to `plugin.json` saying what the plugin does (`does`, `how`) and where
its files come from and go (`inputs`, `outputs`: folders, a disc drive, other
plugins by ID, MediaFlo's queue, a server, files beside each video). Read
values from the plugin's saved settings with `{"setting": key, "default":
value}`, and use `"is"` to turn a route on only while a setting has a value,
so the schematic is right while the window is closed. Give each route the
`configure` key of the setting that changes it. When the flow depends on more
than saved settings, call `transcoder.setFlow(flow)` whenever it changes.
Opening the plugin from AutomationFlo sets a top-level `showSettings` property
to `true` and emits `transcoder.configureRequested(key)`; name the settings
view's visibility `showSettings`. Older MediaFlo ignores `"flow"`. See
[AutomationFlo](../plugins.md#automationflo).

### Publish a release users can install

**Settings → Plugins → Install a plugin** installs a plugin from its public
repository's latest GitHub release, or from a plugin `.zip` file the user
downloaded, such as a release asset from a private repository. MediaFlo downloads the release's first
`.zip` file, or GitHub's source archive when there is none. The archive must
hold exactly one `plugin.json`, either at its top or inside one folder, such
as `Example/plugin.json`. MediaFlo validates the manifest and unpacks the
plugin into its own plugins folder, named by the plugin `id`. Installing again
replaces that copy. Name the release tag after `version`, such as `v0.2.0`, so
update checks can compare them. Archives must not contain links or paths
outside the plugin folder, and may be at most 100 MB. Installing a `.zip`
file follows the same rules, so attach the same file to each release.

## Match the interface

| Area | Follow MediaFlo's pattern |
| --- | --- |
| Theme | Bind to the host's live `theme` values. Use `theme.window` for the canvas, `theme.panel` for cards, `theme.raised` for hover surfaces, `theme.border` for outlines, `theme.text` for labels, and `theme.muted` for supporting text. Use `theme.accent` with `theme.accentText` for the primary action, and scale corner radii with `theme.corner`. Avoid hard-coded light or dark colors. Buttons with an icon and a label follow `theme.buttonLabels` (`labels`, `icons`, or `adaptive` below `theme.compactWidth`; MediaFlo 1.15.5+): `ActionButton` does this itself, and a plugin's own button should hide its label and name itself in a tooltip the same way, defaulting to `labels` on older hosts, with `hoverEnabled: true` so the tooltip shows on every desktop and a small ▾ after the icon when it opens a menu. |
| Layout | Start with about 16 px outer margins, 12–16 px card padding, and 8 px between related controls. Use `ColumnLayout`, `RowLayout`, or `GridLayout` and allow labels and paths to wrap or elide. Prefer one column at narrow widths. Set the entry item's `implicitWidth` and `implicitHeight` to request an initial window size; the host caps it to available screen space. |
| Controls | Start with native Qt Quick Controls under the host's MediaFlo style. Keep standard focus, keyboard interaction, and enabled states. Use compact outlined secondary buttons and one accent-filled primary action. If you customize the visuals, keep the underlying `Button`, `ComboBox`, `Switch`, or other control. |
| Icons | The `icons` context map contains small SVG line icons from [icons.py](../../mediaflo/icons.py). Reuse appropriate keys such as `add`, `folder`, `edit`, `video`, or `check`. The SVG's `COLOR` token is replaced with the foreground color before displaying it. Give icon-only buttons an accessible name. |
| Menus | Use the stock `Menu`, `MenuItem`, `MenuSeparator`, and nested `Menu { title: … }` for right-click and button menus. The host's MediaFlo style draws them like MediaFlo's own menus in the live theme, so don't restyle them. The themed `MenuItem` adds `shortcutText`, `tip`, and `iconName` (with `leadWidth: 22` on every entry) on MediaFlo 1.12.0 and later. See [Context menus](../plugins.md#context-menus). |
| Drops | One `DropArea` over the whole window, enabled only while the plugin can take files. A plugin that works through videos adds drops to MediaFlo's queue with `transcoder.queueFiles(drop.urls)`; one with a list of its own turns them into paths with `transcoder.localPaths(drop.urls)` (both MediaFlo 1.14.5). A plugin that takes no files has no `DropArea`. Show one highlight: the `EmptyState` (`dropTarget`, `dropping`) while the list is empty, an accent outline over the list otherwise. See [Taking files](../plugins.md#taking-files) and [Drop targets](../plugins.md#drop-targets). |
| Scrolling | Import `MediaFlo.PluginControls 1.0`. Use `FastWheel { flickable: view }` inside a vertical `Flickable` or `ListView` and `ScrollBar.vertical: MediaScrollBar {}` for the shared scrollbar. Avoid nested vertical scroll areas unless a list needs its own scroll region. Set `enabled: view.contentHeight > view.height` on the inner `FastWheel` so it does not intercept wheel events when the list fits. |
| Workflow | Keep the main action, cancel button, and job status easy to find. Separate dense tasks with tabs or cards. Label settings as per-file or queue-wide. Show previews where useful and make destructive or irreversible actions explicit. |

Use `qsTr()` for user-facing text. Provide readable empty, busy, and error
states, and keep the layout stable while the user is typing or scrolling.
Don't rely on color alone to convey status. Prefer built-in accessibility
semantics over manually drawn controls.

### Tabs, controls, and previews

- Keep branding small: a themed icon, the plugin name, and at most a short
  optional tagline. Leave a small gap and a theme-colored divider between
  fixed tabs and the scrollable pane so content does not touch the tabs.
- Switch between a window's sections, such as a queue and its video, audio,
  and subtitle settings, with `TabStrip`, not a row of buttons, so they read
  as places rather than actions and look like MediaFlo's inspector tabs. Keep
  buttons for things that act, such as Add files or Start. Show a count, such
  as the queue's length, with a tab's `count` rather than in its name. On
  hosts before 1.15.6, create it with `Qt.createQmlObject` inside `try` and
  keep a fallback; TME does this.
- Group related settings by task. For example, put format and playback in
  one column and encoder and quality in another, then stack them at narrow
  widths. Cap dropdown widths rather than stretching them across the window;
  start with roughly 13 px field labels and 14 px dropdown values and options.
- Match MediaFlo's rounded text inputs and visible focus outline. Give
  formatted inputs a persistent label and place format guidance below the
  field instead of relying on a placeholder.
- Keep a shared queue destination above the scrollable area. At wider
  widths, place the queue beside the selected file's details; stack the
  queue first at narrow widths.
- For checkboxes, keep `CheckBox` semantics and style the indicator like
  MediaFlo: an 18 px rounded square, accent fill with a contrasting checkmark
  when selected, and a distinct keyboard focus outline. Align dependent fields
  under the option label. Use switches for feature-level on/off settings.
- For a short sequence of previews, center one full frame with a small peek
  at adjacent frames. Use previous/next arrows instead of a horizontal
  scrollbar, preserve the image aspect ratio, and show a count or timestamp.
  Keep file navigation separate from preview navigation, and reserve the same
  space for the previews and their loading placeholder so content does not jump.
- Keep actions that apply to every tab (such as saving defaults) outside the
  scrollable content. Prefer a compact footer with a divider, status text,
  and Start or active-job controls over a second large titled card. For progress, use
  `MediaProgressBar` from `MediaFlo.PluginControls 1.0`, not a stock Qt
  `ProgressBar`. Set its range and value for known progress, use `indeterminate`
  only when the total is unknown, and provide an accessible name.
- Put plugin preferences that are not part of an encode, such as
  notifications and automation, in a **Settings** card opened from a header
  button with the `settings` (gear) icon. Do not spend main-screen space on
  them, and do not use the gear for anything else, such as presets.
- Follow MediaFlo's **Button labels** setting (MediaFlo 1.15.5+), which the
  user sets once for MediaFlo and every plugin: `theme.buttonLabels` is
  `"labels"` (icons and labels), `"icons"` (icons only, the label in the
  tooltip), or `"adaptive"` (labels only while there is room). Give header,
  toolbar, and footer buttons both an `iconName` and a `text` so they can
  shrink; `ActionButton` then handles the tooltip, accessible name, and the
  ▾ of a menu button (text ending in ▾ or `opensMenu`). Use `text: ""` with a
  `tip` only for buttons that are always icon-only, such as the gear. Under
  Adaptive the label drops below `theme.compactWidth`; bind `roomy` to
  whether a row of buttons fits to drop labels by fit instead, binding the
  whole row to the same value. Bind to the setting live, since Settings
  previews it, and treat an undefined value on older hosts as `"labels"`. Do
  not add a label setting of your own. See [Button labels](../plugins.md#button-labels).
- In the main window's header, MediaFlo shows a plugin's button as just its
  `symbol` or `icon` from `plugin.json`, named by its `name`, when **Show
  plugin buttons as icons only** is on (always with Icons only, by default
  with Adaptive). Pick a symbol that is recognizable without the name.
- Give the window an **About** button with the `info` (**i**) icon, and show
  the plugin's version (`transcoder.state.pluginVersion`) in the popup it opens, for
  example in its title: "About Example 1.2.0". Do not show the version beside
  the plugin's name in the header. On MediaFlo 1.14.5 or later, use
  `AboutButton` from `MediaFlo.PluginControls 1.0`, which does this and offers
  updates.
- Build the window from the shared controls in `MediaFlo.PluginControls 1.0`
  (`ActionButton`, `FormTextField`, `FormSelect`, `FormSwitch`, `Card`,
  `Labeled`, `Hint`, `Glyph`, `StatusDot`, `StatusPill`, `EmptyState`,
  `HistoryList`, `SplitPane`, `AboutButton`) rather than copies of your own, so the plugin
  matches MediaFlo and gets its fixes. Colour states only with the status
  names `good`, `warning`, `bad`, `info`, `remote`, and `muted`.
- Show short results with `transcoder.showMessage(text, level)`, not message
  boxes or a status line of your own; with a footer bar, set `messageInset` on
  the root item to its height. Give empty lists an `EmptyState` with a
  title, a one-line hint, and the button that fills them, and use one, with a
  `warning` icon and a fix, when the plugin can't work yet. Only a list that
  takes dropped files is a drop target: set `dropTarget` and bind `dropping`
  to the `DropArea`, so the empty list itself is where files go, and hide any
  other drop outline while it shows (MediaFlo 1.14.6 or later). See
  [Empty states](../plugins.md#empty-states).
- Show past work (finished jobs, transfers) in a `HistoryList`, which groups it
  by day like MediaFlo's Automation history.
- For a list beside its details, use `SplitPane`, and save its `fraction` from
  `onMoved` so it reopens where the user left it.
- Label settings **Entire queue** or **Selected file** next to the controls.
  Make inherited options explicit (for example **Use queue codec**) and say
  what the save-defaults action does not save. Do not copy track selections
  between sources by track number.
- For queue rows, match MediaFlo: tint selected rows, mark the current row
  with a short, centered 3 px accent, and leave a 14 px leading gutter before
  the text. For bulk edits, show the selection count and offer **Select all**;
  do not apply edits to unselected rows.
- Give queue rows a right-click menu, as MediaFlo's file list has, with
  the plugin's own actions for the selection: per-file edits first, then
  reordering, then **Show in folder**, then **Remove from queue**. Right-clicking
  a row outside the selection selects it first; right-clicking inside the
  selection keeps it. Open the same menu with the Menu key and Shift+F10, show
  each action's key with `shortcutText`, and disable entries that don't apply,
  such as edits to the file being encoded.

## Minimal panel

Save this as `Example.qml`. It uses the host theme and shared scrolling
without importing private MediaFlo QML files.

```qml
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import MediaFlo.PluginControls 1.0

Item {
    implicitWidth: 790
    implicitHeight: 560

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 10

        Label {
            text: qsTr("Example Panel")
            color: theme.text
            font.pixelSize: 22
            font.bold: true
        }

        Flickable {
            id: view
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            contentWidth: width
            contentHeight: card.height
            ScrollBar.vertical: MediaScrollBar {}
            FastWheel { flickable: view }

            Frame {
                id: card
                width: view.width - 16
                padding: 14
                background: Rectangle {
                    color: theme.panel
                    border.color: theme.border
                    radius: 12 * theme.corner
                }
                contentItem: Label {
                    text: qsTr("Put the plugin's main task here.")
                    color: theme.muted
                    wrapMode: Text.Wrap
                }
            }
        }

        Button {
            Layout.alignment: Qt.AlignRight
            text: qsTr("Close")
            onClicked: dialog.close_dialog()
        }
    }
}
```

The host provides `theme`, `icons`, and `dialog` as context objects. API 1
panels also receive the `transcoder` context object. Use it only for supported
media operations: for example, `pickFiles()`, `pickFolder()`, and
`chooseOutput()` open native pickers, while `transcoder.state` reports queued
inputs, output, busy status, and progress. While encoding, `transcoder.state.encodeStats`
holds the current `file`, `elapsed` and `remaining` seconds, and `fps`; `elapsed`,
`remaining`, and `fps` are measured from time spent encoding, excluding pauses,
and are `-1` when unknown. Older hosts omit it, so hide stats when it is
undefined. The scan's input `summary` can be displayed as-is; it includes the
source file size in the user's preferred units and runtime as `hh:mm:ss` when
available. Scans accept MKV, MP4, M4V, and MPEG transport streams (`.m2ts`,
`.mts`, `.ts`). A Blu-ray folder (`BDMV/STREAM`) adds its main clips, those at
least 40% the size of its largest. Their `disc` is the disc folder's name and
`stem`, the default output name, is a best-effort title from it with the clip
number appended, such as `Blue (2026) - 00800` or `Show - S01 - 00004`. Disc
clips carry no language tags or chapters of their own, so the scan fills audio
and subtitle languages from the disc's `CLIPINF` files and chapters from its
`PLAYLIST` files. Chapter titles exposed by the media probe are kept when their
times match those playlist marks; marks without names use numbered titles.
Encoding writes the chapter metadata to the output. See [transcode.py](../../mediaflo/transcode.py)
for the exposed slots and state in the target host version. Media output
intended for Automation goes in an eligible watched folder; publish completed
files only and leave sources untouched. Ask before replacing an existing
output, default to keeping it, and reject duplicate targets in the same queue.

`transcoder.state.pluginSettings` and `savePluginSettings(options)` provide a
per-plugin persistent settings map. `transcoder.state.subtitleSettings`
(1.14.8+) holds MediaFlo's `defaultLanguage`, `renameStandard`, and
`renameCaptions` subtitle settings. Call `transcoder.notify(title, message,
sound)` to request a desktop notification; the title is limited to 100
characters and the message to 500. Notifications use the system tray when the
desktop supports it, otherwise the host shows the text in a short note over
MediaFlo's main window (its status line before 1.14.8). The optional `sound` argument requests the platform alert sound; system
notification preferences may override it.

On MediaFlo 1.14.1 and later (`state.watchesInputs`), a plugin can watch a
folder of its own with Automation. Save it with
`setInputWatch({enabled, folder, minMinutes})`, which returns `""` or the
reason it was refused. A folder Automation watches, or the save location,
cannot be used. `chooseFolder(title, start)` picks one, and the saved watch is
in `state.inputWatch`. With each Automation look, MediaFlo takes each file or
folder directly in the watch folder once nothing in it has changed for
Automation's wait time. It opens the plugin's window hidden if needed and adds
the videos at least `minMinutes` long to the queue. Then it bumps
`state.watchedInputs` to `{serial, paths, skipped}`. React to a new `serial`
by setting up `paths` and starting the queue when idle; while encoding, they
join the running batch. Give the user their own switch for this in the
plugin's Settings card, and say that MediaFlo Automation must be on
(`automationFolder()` returns `""` when it is off).

Audio encoders in `start()` and `setAudioTrack()` use the IDs `aac`, `eac3`, `flac`,
`alac`, `pcm_s16le`, `pcm_s24le`, `opus`, and `mp3`. Use `copy` for
passthrough, `copy-best` for automatic best-track passthrough, and `default`
to inherit the queue codec on individual tracks. Label PCM bit depth and
make it clear that MP3 downmixes surround audio to stereo and that FFmpeg's
E-AC-3 encoder supports at most 5.1. Use `state.audioOptions` for the
available channel and bitrate values. `outputSummary(index, options)` uses the
same plan as encoding; use it for the selected file's pre-encode summary.
Every kept audio and subtitle track is written with its source language unless
the queue provides a missing-only or all-tracks override. Every kept audio
track may also use its per-track language choice. When
`state.audioLanguageOverride` is true, `start()` takes two more arguments after
`subtitle_mode`, also accepted as
`audio_language` and `audio_language_mode` options: a three-letter code
(empty for none) given to tracks without a language (`missing`) or to every
track without its own choice (`all`). When `state.subtitleLanguageOverride` is
true, `start()` takes two more arguments after the audio language pair (or
after `subtitle_mode` if the audio override is unsupported), also accepted as
`subtitle_language` and `subtitle_language_mode` options. Older hosts omit the
flags; leave the corresponding arguments and options out there.

### Options map, picture, rate control, and encoder options (MediaFlo 1.13.6)

When `state.pictureFilters` is true, `startEncoding(options, videoOverrides)`
starts the queue from one map of option names, the same names `outputSummary`
and `setWaitingVideo` use; names left out keep their defaults, and unknown
names are rejected. Prefer it to the positional `start(...)`, which still works.
The picture, filter, sizing, and rate options below may also be set per file in
`videoOverrides` and `setWaitingVideo`. Older hosts omit the flag and reject
these names, so send them only when the flag is true.

| Option | Values |
| --- | --- |
| `crop` | `none`, `auto` (black borders found before each file encodes), `custom` |
| `crop_top`, `crop_bottom`, `crop_left`, `crop_right` | Even pixels, 0 to 4096, for `custom` |
| `deinterlace` | `off`, `interlaced` (only frames marked interlaced), `all` |
| `detelecine` | `true` or `false` |
| `denoise` / `denoise_method` | `off`, `light`, `medium`, `strong` / `hqdn3d`, `nlmeans` |
| `deblock` | `off`, `weak`, `strong` |
| `sharpen` | `off`, `light`, `medium`, `strong` |
| `grayscale`, `flip` | `true` or `false`; `flip` mirrors left to right |
| `rotate` | `0`, `90`, `180`, `270` clockwise |
| `max_width` | `0` for none, or an even width from 64 to 7680; works with `max_height` and keeps the aspect ratio |
| `scaler` | `bicubic`, `lanczos`, `bilinear`, `spline` |
| `anamorphic` | `auto` keeps the source pixel shape; `none` makes square pixels |
| `rate_control` / `video_bitrate` | `quality` uses `quality`; `bitrate` uses `video_bitrate` in kb/s, 100 to 200000 |
| `two_pass` | Needs `bitrate`; software H.264, HEVC (x265), AV1 (libaom), or NVIDIA |
| `profile` | `auto`; H.264 `baseline`, `main`, `high`, or software `high10`; HEVC `main` or `main10` |
| `advanced_options` | Single-line colon-separated x264/x265 `key=value` options; software H.264 or HEVC only. The profile, level, preset, tune, and rate settings are controlled separately |
| `audio_passthrough` / `audio_fallback` | Source codecs to copy (`aac`, `ac3`, `eac3`, `dts`, `truehd`, `flac`, `alac`, `mp3`, `opus`) when `audio` is `copy` or `copy-best`; other tracks use the fallback encoder ID, which is then required |
| `audio_gain` | Whole decibels, -20 to 20, for encoded tracks |
| `audio_drc` | `off`, `light`, `medium`, `strong` dynamic range compression for encoded tracks |

`audio_channels` also accepts `1` for mono. Some FFmpeg builds leave out the
detelecine, `hqdn3d` denoise, and black-border filters; MediaFlo then uses
another installed FFmpeg that has them, or reports which are missing.
Color tags and supported mastering-display/content-light metadata follow the
source video. Dynamic HDR10+ and Dolby Vision metadata depend on the FFmpeg
build, encoder, and filters used; verify the output before removing the source.

### Subtitles that follow the audio (MediaFlo 1.16.1)

When `state.subtitleMatchAudio` is true, the options map takes
`subtitle_match_audio` (`true` or `false`, default `false`). As best it can,
it keeps only the subtitle tracks, of those `subtitle_mode` keeps, in the
languages of the audio tracks the encode keeps. Codes such as `en` and `eng`
match. Tracks without a language stay, and every track stays when no kept
audio track has a language. A file's own subtitle track choice is never
filtered. `transcoder.subtitlesMatchingAudio(index, options)` returns the
indexes of the queued file's subtitle tracks that match, whatever
`subtitle_mode` is, for example to hand only those to another plugin. Older
hosts omit the flag and reject the option.

### Plugin options in presets (MediaFlo 1.16.1)

When `state.pluginOptions` is true, the options map also takes
`plugin_options`: a map of the plugin's own plain JSON values, up to 4 KB, that
MediaFlo keeps with saved presets, imported and exported presets, and saved
defaults but never reads. Use it for a choice that belongs to a preset but not
to the encode, such as handing files to another plugin when the queue starts.
Older hosts omit the flag and reject the name, so send it only when the flag is
true.

Audio language priority is per-track choice, all-tracks queue override, source,
then missing-only override. Subtitles use all-tracks queue override, source,
then missing-only override. Use lowercase three-letter language codes.

The plugin window can be minimized and maximized, and remembers its size
between sessions. It never reopens full screen. Call
`transcoder.setWindowSize(name)` with `small`, `standard`, `large`,
`maximized`, or `fullScreen` to offer preset sizes; `state.windowSize` names the
current one, or `custom` after the user resizes, alongside `state.maximized`
and `state.fullScreen`. Older hosts lack the slot; fall back to
`showNormal()`, `showMaximized()`, and `showFullScreen()` there.

On MediaFlo 1.14.5 or later, `transcoder.windowGeometry()` reports the
window's place, size, screen room, smallest size, and size name;
`transcoder.resizeWindow(width, height)` sets an exact size that stays on
screen; and `transcoder.setMinimumWindowSize(width, height)` sets the smallest
size. Use them for sizes the plugin's layout needs, such as widening the window
for a second pane, and keep `setWindowSize` for the sizes the user picks.

Plugin dialogs are modeless so users can keep working in MediaFlo. The main
window automatically shows host-managed scan and encode progress in a
compact pill at the left of the footer status line, opposite Automation,
and marks the plugin launcher as
active with a dot, pulsing ring, or pulsing underline, as chosen in Settings. Hovering the pill shows a card with each busy plugin's current file,
progress, time spent, estimated time left, and frame rate.
Plugins do not need to register a separate progress reporter. Keep
plugin work independent of other queues; show the current file and batch
position when available. With no enabled plugin, the host shows an **Add
plugins** shortcut in the launcher area.
Closing a plugin window with queued inputs or active work hides it. Reopening
from the launcher restores the same window and queue within the MediaFlo
session. Keep scan cancellation and encode stopping separate from closing the
window. The host launcher offers **Open**, **Pause encoding** / **Resume encoding**,
and **Stop encoding** during an active encode. In the panel, use
`pauseEncoding()`, `resumeEncoding()`, and `stopEncoding()`, with `encoding`,
`canPause`, `paused`, and `stopping` from `transcoder.state` controlling availability.
Use the shared `pause`, `play`, and `stop` icons on these controls.
Stop discards the partial output but keeps completed outputs and the unfinished
queue. When `transcoder.state.addWhileEncoding` is true, `pickFiles()` and
`pickFolder()` also work during an encode: `state.scanning` is true while the
new videos are read, and they join the running batch with its settings.
`queueFiles(drop.urls)` does the same for files dropped on the window, on
MediaFlo 1.14.5 and later.
`remove(index)` takes out any waiting video, but not the one being encoded.
`moveInput(from, to)` reorders one video; `moveInputs(indices, to)` moves the
given indices together in their queue order. Both return `true` on success;
during an encode only waiting videos move, and they are encoded in their new
order. Check `typeof transcoder.moveInputs === "function"` before offering
group reordering.
On newer hosts, `nameSelectedEpisodes(showTitle, season, firstEpisode, paths)`
numbers only the given source paths, in queue order, without changing the
other output names. During an encode, only selected waiting files are numbered.
Check `typeof transcoder.nameSelectedEpisodes === "function"` before offering
this action; `nameEpisodes(showTitle, season, firstEpisode)` still applies to
the whole editable queue.
While a batch is encoding, `canEditInput(index)` is true for waiting videos
whose audio or subtitle tracks can still be changed. Those edits update the
pending job; the video currently being encoded cannot be changed.
When `transcoder.state.editWhileEncoding` is true, waiting videos also accept
`nameMovie`, `resetName`, and chapter edits; `nameEpisodes` and `resetNames`
change only the waiting videos. `setWaitingVideo(settings)` takes a map from
waiting paths to video fields (the keys of the per-file video overrides passed
to `start(...)`) and returns `true` only when every job was replanned; on
`false`, the status explains why and nothing changed. `state.activePath` is the
path being encoded and `state.queuedPaths` lists the waiting paths in order;
both are empty when no encode is running. Rows in neither are not part of the
running batch.
Older hosts omit the flag and keep the queue fixed until the encode ends. Use
`transcoder.clearQueue()` for an explicit **Clear queue** action:
it asks for confirmation, leaves files untouched, and returns `true` only
when the queue was cleared.

## Verify before shipping

- Open the plugin inside the MediaFlo build you intend to support. The
  `MediaFlo.PluginControls` module and context objects are supplied by the
  host; a standalone QML viewer is not an integration test.
- Check the dialog at its minimum size (480 × 320), at a normal desktop
  size, and in light and dark themes. Check live theme changes, long paths,
  keyboard focus, and wheel and scrollbar behavior.
- Exercise the real primary action, errors, cancel behavior, and reopening.
  Keep file scanning or other slow work off the UI thread, and never present
  failed work as successful.
- Run Qt tests with `QT_QPA_PLATFORM=offscreen` when testing without a display.
- Set `"mediaflo"` in the manifest to the version that added the newest part you use, and look at the changelog's **For plugins** notes before each MediaFlo release: that is where changes to provisional parts and deprecations are announced (see [Plugin API stability](../plugin-api-stability.md)).

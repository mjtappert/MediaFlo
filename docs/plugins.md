# Developing MediaFlo plugins

MediaFlo plugins add a QML window to the app. They are trusted local code and
run inside MediaFlo; they are not sandboxed. This guide describes the current
plugin API. For detailed authoring rules and edge cases, see the
[plugin authoring reference](plugins/AGENTS.md). Which parts are stable, and
which may still change, is on the [stability page](plugin-api-stability.md).

## What a plugin contains

A plugin is a folder with a `plugin.json` manifest and a QML entry file:

```text
example-plugin/
├── plugin.json
├── Example.qml
├── logo.svg
└── worker.py        (optional Python adapter)
```

The smallest manifest is:

```json
{
  "api": 1,
  "id": "example-plugin",
  "name": "Example Plugin",
  "entry": "Example.qml"
}
```

Manifest fields:

| Field | Required | Meaning |
| --- | --- | --- |
| `api` | Yes | Must be `1`. |
| `id` | Yes | Unique lowercase ID using letters, numbers, and hyphens; starts with a letter. |
| `name` | Yes | Display name, 1–24 characters. |
| `entry` | Yes | QML file directly inside the plugin folder. |
| `version` | No | Plugin release version, up to 32 characters. |
| `icon` | No | A shared MediaFlo icon name for the plugin launcher. |
| `logo` | No | PNG, JPEG, WebP, or SVG image inside the plugin folder. Shown in **Settings → Plugins**. |
| `symbol` | No | SVG line drawing inside the plugin folder, on a 16×16 view box, that strokes or fills in `currentColor`. MediaFlo draws it in the theme's text color on the plugin's button, in menus, and in the tray menu, in place of `icon`. Keep `icon` set to a shared icon so older MediaFlo versions still load the plugin. |
| `color` | No | The plugin's brand color as `#rrggbb`, such as `"#1fb85a"`. MediaFlo washes a soft, see-through tint of it over the plugin's header button, with an outline in it, and keeps the text and symbol in the theme's text color, so the button reads in light, dark, and Omarchy themes. Without it the button uses the accent color. |
| `updates` | No | Public GitHub repository (`owner/name`) for update checks. |
| `destination` | No | Python adapter file that receives verified transcodes when selected in **Settings → Saving files**. |
| `upload` | No | Python adapter file that uploads the files Apply and Automation write, such as to a server. MediaFlo 1.13.4 or later. |
| `worker` | No | Python adapter file whose `action()`, `query()`, and `resume()` do the plugin's own work, such as reading or converting files, without making it an upload target. A plugin names `upload` or `worker`, not both. MediaFlo 1.14.7 or later. See [Worker adapters](#worker-adapters). |
| `metadata` | No | Python adapter file that supplies titles, details, and artwork as a metadata source beside TMDB, TheTVDB, and TVmaze. MediaFlo 1.14.0 or later. See [Metadata sources](#metadata-sources). |
| `menu` | No | Up to four extra entries for the plugin's header button, each `{"id", "text", "icon", "when"}`. `id` is lowercase letters, digits, and dashes; `text` is up to 40 characters; `icon` is an optional shared icon name; `when` is `""` (always) or `"uploadReady"` (while the plugin is the chosen upload target and its `target()` is ready). When an entry shows, the button gets a ▾ and opens a menu with **Open** and the entries. Choosing one opens the plugin's window and sets `transcoder.state.menuRequest` to `{id, serial}`; `serial` grows with each choice. MediaFlo 1.13.4 or later; older versions ignore it. |
| `stage` | No | `"alpha"` or `"beta"` while the plugin is early in development, or `"rc"` for a release candidate, nearly done. **Settings → Plugins** shows a small ALPHA, BETA, or RC badge beside its name, with a tip saying what it means. Leave it out once the plugin is stable. MediaFlo 1.13.4 or later; `"rc"` needs 1.19.7, and older MediaFlo refuses a plugin that gives it, so set `"mediaflo": "1.19.7"` with it, or wait until your users have updated. |
| `badge` | No | Short text, at most 12 characters, such as the plugin's name. The main window's file list shows it in the plugin's `color` beside each file the plugin made, with "Made by" and the plugin's name in its tooltip. The badge stays with the file when Apply renames or moves it. MediaFlo 1.14.1 or later; older versions ignore it. |
| `tray` | No | `true` when the plugin works in the background. MediaFlo turns on **Keep MediaFlo running in the system tray** when the plugin is installed or updated to a new `version`; the user can turn it off again until the next update. MediaFlo 1.13.4 or later. |
| `mediaflo` | No | The oldest MediaFlo version the plugin works with, such as `"1.14.5"`. A MediaFlo older than that refuses to install or update the plugin and says which version it needs, so the plugin can use newer features without checking for them. MediaFlo 1.14.5 or later; older versions ignore it, so a plugin that must still run on them keeps its own checks. |
| `app` | No | `true` when the plugin can be used on its own, as an app. Needs `"tray": true`. See [Plugins as apps](#plugins-as-apps). MediaFlo 1.14.2 or later; older versions ignore it. |
| `window` | No | The size the plugin's window first opens at, before the user picks one: `"small"`, `"standard"` (the default, the size the QML asks for), or `"large"`. MediaFlo 1.19.4 or later; older versions open at standard. |
| `receives` | No | `true` when other plugins may send the plugin files, such as one plugin handing the files it finishes to another to work on next. The user must also let the plugin take them, in the plugin; see [Sending files to another plugin](#sending-files-to-another-plugin). MediaFlo 1.15.0 or later; older versions ignore it. |
| `events` | No | The [host events](#host-events) the plugin wants, such as `["filesApplied", "automationPass"]`. Its window is only sent those; leave it out to get all of them. An unknown name makes the manifest invalid in MediaFlo 1.19.8 or later; older versions ignore the field and send nothing. |

### A starting point

[plugin-template](plugin-template/README.md) is a small working plugin to copy:
a manifest, a window built from the shared controls, a Python worker, a French
catalog, and steps for running it as a local plugin and releasing it.

### Python adapters

The QML window is all a plugin needs. To do more than its window can, a plugin
names a Python file in its manifest for each kind of work it takes on.
Adapters run in MediaFlo's own Python, which has the standard library,
`requests`, `paramiko`, and PySide6's Essentials modules (`QtCore`, `QtGui`,
`QtWidgets`, `QtQml`, `QtQuick`, `QtQuickControls2`, `QtNetwork`, `QtSvg`, `QtDBus`, `QtSql`, and the
rest of [PySide6-Essentials](https://pypi.org/project/PySide6-Essentials/)).
The Add-on modules (`QtWebEngine*`, `QtMultimedia*`, `QtPdf*`, `QtCharts`, `QtQuick3D`,
`QtWebSockets`, and so on) are not installed with MediaFlo, so an adapter or a
window must not import them; a source install made before this changed may
still have them, which is not something to rely on. In QML, use `QtQuick`,
`QtQuick.Controls`, `QtQuick.Layouts`, `QtQuick.Templates`, and
`Qt.labs.qmlmodels`. From MediaFlo 1.19.5, its Windows, macOS,
and Linux builds also bring `sqlite3`, for a plugin that keeps its data in a
database; a plugin that needs it sets `"mediaflo": "1.19.5"`.

| Field | Kind | What it does | Must define | MediaFlo | Section |
| --- | --- | --- | --- | --- | --- |
| `destination` | Destination | Receives finished encodes, such as to send them to a server, when chosen in **Settings → Saving files**. | `transfer(...)` | 1.13.0 | [Destination adapters](#destination-adapters) |
| `upload` | Upload | Uploads the files Apply and Automation write, and appears under **Move to** in the main window's footer. | `upload(files, options, host)` | 1.13.4 | [Upload adapters](#upload-adapters) |
| `worker` | Worker | Does the plugin's own work on files in the background, such as reading or converting them, without becoming a place to send files. | nothing; `action`, `query`, and `resume` are each optional | 1.14.7 | [Worker adapters](#worker-adapters) |
| `metadata` | Metadata source | Supplies titles, details, and artwork beside MediaFlo's built-in sources, in the app and on the command line. | `client(host)` and `ATTRIBUTION` | 1.14.0 | [Metadata sources](#metadata-sources) |

A plugin may name several of these, except `upload` and `worker` together: an
upload adapter already offers `action`, `query`, and `resume`. Upload and
worker adapters share the same `host` object, with progress, questions,
secrets, a data folder, MediaFlo's FFmpeg and FFprobe, and its subtitle rules.
Adapters run as trusted code with the user's permissions, and older MediaFlo
versions ignore the fields they do not know, so set `mediaflo` in the manifest
when the plugin can't work without one.

MediaFlo can install plugins from a public GitHub release or a ZIP archive.
Developers can also load a local plugin folder from **Settings → Plugins**.
Installed plugins can be updated, have their update repository changed, and be
removed there. A plugin's logo is optional; without one, the installed list
shows its name and version.

When an update installs while the plugin's window is open, MediaFlo reloads the
window from the new version without a restart. It waits while the plugin is
working, has files queued, or reports background activity, and reloads once it
is idle. A reload makes a new QML window and loads the adapter again, so keep
anything that must survive it in saved settings or in the host's memory rather
than in QML properties; `host.memory` is kept.

## The QML window

The `transcoder` object a plugin window calls is MediaFlo's plugin host API, kept
together in [plugin_host.py](../mediaflo/plugin_host.py).

MediaFlo loads the manifest's `entry` as a QML component. The host supplies
`dialog`, `theme`, `icons`, and `transcoder` context objects. Use the shared
theme colors and icon map so the window follows the user's appearance and
remains consistent with the rest of MediaFlo.

The `transcoder` object is the plugin's host service. Its `state` property
contains the queue, output folder, busy/encoding state, progress, and other
host-supported values. Check capabilities before using newer methods or state
fields; older MediaFlo versions may not provide them.

For example, a small panel can expose the current host state and let someone
add files:

```qml
import QtQuick
import QtQuick.Controls

Item {
    id: root
    implicitWidth: 480
    implicitHeight: 320

    readonly property var service: typeof transcoder === "undefined" ? null : transcoder
    readonly property var job: service ? service.state : ({})

    Column {
        anchors.centerIn: parent
        spacing: 12

        Label { text: job.status || qsTr("Ready") }

        Button {
            text: qsTr("Add files…")
            enabled: service && !job.busy
            onClicked: service.pickFiles()
        }
    }
}
```

Typical entry points include:

- `transcoder.pickFiles()` and `transcoder.pickFolder()` to add video files.
- `transcoder.chooseOutput()` to choose an eligible output folder.
- `transcoder.start(...)` to plan and start a batch. On MediaFlo 1.13.6 or
  later, where `state.pictureFilters` is true, `transcoder.startEncoding(options,
  videoOverrides)` takes the same options as one map instead, including
  cropping, picture filters, sizing, average bitrate and two-pass encoding, and
audio passthrough, gain, and dynamic range. It also accepts H.264 / HEVC
encoder profiles and safe, single-line advanced x264 / x265 `key=value`
options. Video color tags and supported mastering-display/content-light
metadata follow the source; dynamic HDR10+ and Dolby Vision preservation
depends on the selected FFmpeg build, encoder, and filters.
- `transcoder.pauseEncoding()`, `resumeEncoding()`, and `stopEncoding()` for
  an active batch.
- `transcoder.outputSummary(index, options)` to preview the output plan.
- MediaFlo 1.19.2 adds, for encoding plugins (check each before use):
  - `state.backends` lists the encoders this computer can use, from
    `software`, `intel`, `nvidia`, `amd` (VAAPI on Linux, AMF on Windows), and
    `apple` (VideoToolbox). Pass one as the `backend` option. An AMD GPU that
    can't encode the chosen codec fails before the queue starts.
  - Where `state.existingOutputs` is true, `startEncoding`'s options may hold
    `existingOutputs`: `"ask"` (the default, the confirmation as before),
    `"skip"` to leave those files out, `"number"` to add ` (2)`, ` (3)`, and so
    on before the extension, or `"replace"` to replace them once the new file
    is verified.
  - Where `state.sampleEncode` is true, `transcoder.encodeSample(path, options,
    videoOverrides)` encodes up to 30 seconds from the middle of a queued file
    as `startEncoding` would, then deletes it. `state.sample` says
    `{running, path, error, seconds, bytes, perMinute, estimate, sourceBytes,
    sourceFrame, sampleFrame}`: its size, about how big the whole file comes
    out, and a frame of it beside the same frame of the source, as JPEG data
    URIs.
  - `outputSummary` adds `exists`, whether the planned output is already in the
    output folder, and, for an average bitrate, `estimate` in bytes. Each
    queued row has its `size` in bytes, and after each file is verified
    `state.lastOutput` says `{source, path, bytes, sourceBytes}`.
  - Where `state.presetUpdate` is true, `transcoder.updateUserPreset(name,
    options)` saves options over a saved preset.
  - Rows' summaries and `outputSummary`'s `sourceCodec` name audio formats the
    everyday way, such as AAC and Dolby Digital (AC-3).
- `transcoder.setWindowSize(name)` to offer small, standard, large, maximized,
  and full-screen sizes when the host supports it. `state.windowSize` names the
  current preset, so a size menu can check it. MediaFlo remembers the preset
  and reopens the window at it, and the presets also work on Hyprland.
- `transcoder.defaultFolder(ask)` returns MediaFlo's default folder, the one it
  scans at start, for example to hold files the plugin downloads. When none is
  set and `ask` is true, the user picks one, which becomes the default.
  `transcoder.automationFolder()` returns the first folder Automation watches,
  or `""` when Automation is off. Files placed there are applied, and uploaded,
  without anyone adding them. `transcoder.addFiles(paths)` adds files or
  folders to the main window's file list, as dropping them does; it returns
  false when none exist or MediaFlo is busy. These need MediaFlo 1.13.4 or
  later; check `typeof transcoder.addFiles === "function"` first.
- `transcoder.setInputWatch({enabled, folder, minMinutes})` gives the plugin a
  watch folder of its own, checked with each Automation look while Automation
  is on. Each file or folder directly in it is taken once nothing in it has
  changed for Automation's wait time: MediaFlo opens the plugin's window hidden
  if it is closed, adds the videos at least `minMinutes` long to the queue (they
  join a running encode), and sets `transcoder.state.watchedInputs` to
  `{serial, paths, skipped}`. Watch `serial` to set up and start encoding the
  new `paths`. Each item is taken once, and again only if it changes. It
  returns `""` when saved, else the reason; a folder Automation watches, or the
  save location, cannot be the watch folder. The saved watch is in
  `transcoder.state.inputWatch`, and `transcoder.chooseFolder(title, start)`
  picks a folder. These need MediaFlo 1.14.1 or later; check
  `transcoder.state.watchesInputs` first.
- Files the plugin's encodes finish get the plugin's `badge` in the main
  window's file list. For files the plugin makes another way,
  `transcoder.badgeFiles(paths)` marks them and returns how many it marked. It
  needs a `badge` in `plugin.json` and MediaFlo 1.14.1 or later; check
  `transcoder.state.badge` first.
- `transcoder.state.app` is `{supported, added}`: whether the plugin can be
  added to the app launcher on this system, and whether it is.
  `transcoder.setAppLauncher(on)` adds or removes it and returns `""`, or why
  it could not. Both need `"app": true` in `plugin.json` and MediaFlo 1.14.2
  or later; check `transcoder.state.app` first. See
  [Plugins as apps](#plugins-as-apps).
- `transcoder.notify(title, message, sound)` to request a desktop notification;
  when the desktop has no notification-capable system tray, MediaFlo shows the
  title and message in a short note over its main window instead (before
  MediaFlo 1.14.8, in its status line).
- `transcoder.showMessage(text, level, milliseconds)` shows a short note at the
  bottom of the plugin's window, with a dot in the `level`'s colour (`info`,
  `good`, `warning`, or `bad`), and fades it after `milliseconds` (4000 by
  default). While the window is hidden, the note shows in MediaFlo's status
  line instead. Use it for results such as "Uploaded 3 files." instead of a
  message box or a status line of your own, and keep desktop notifications for
  work that finishes while nobody is watching. If the window has a footer bar,
  set `property int messageInset` on its root item to the bar's height so the
  note floats just above it. Needs MediaFlo 1.14.5 or later;
  check `typeof transcoder.showMessage === "function"` first.
- `transcoder.windowGeometry()` returns `{x, y, width, height, availableWidth,
  availableHeight, minimumWidth, minimumHeight, state}`, where `state` is the
  size name, as in `state.windowSize`. `transcoder.resizeWindow(width, height)`
  sets an exact size, fitted to the screen, leaving full screen or maximized
  first and moving the window only as far as it takes to stay on screen; for
  example, a plugin that opens a second pane can widen its window by the pane's
  width, and narrow it again when the pane closes. `transcoder.setMinimumWindowSize(width,
  height)` keeps the window at least that big. Prefer the `setWindowSize`
  presets for anything the user picks. These need MediaFlo 1.14.5 or later;
  check `typeof transcoder.resizeWindow === "function"` first.
- `transcoder.state.pluginSettings` and
  `transcoder.savePluginSettings(options)` for plugin-specific persistent
  options.
- `transcoder.state.subtitleSettings`, MediaFlo's own subtitle settings, which
  a plugin that makes subtitles can follow: `defaultLanguage` (a language code,
  or `""`), `renameStandard` and `renameCaptions` (whether MediaFlo renames
  regular and CC/SDH subtitles). It updates when the plugin's window is shown
  or comes to the front, and needs MediaFlo 1.14.8 or later. See
  [Plugins that make subtitles](#plugins-that-make-subtitles).

Put the plugin's own preferences, such as notifications and automation, in a
**Settings** card opened from a gear button in the window's header, not on the
main screen. Keep the main screen for the work itself: the queue, its
destination, and the main action.

Show the plugin's version in its **About** (**i**) popup, for example as the
popup's title "About Example 1.2.0", using `transcoder.state.pluginVersion`.
Do not put the version beside the plugin's name in the window header; keep the
header to the name, an optional ALPHA or BETA badge, and the header buttons.

`AboutButton` from the shared controls below does this for you: its popup is
titled with the plugin's name and version, shows what you place inside it, such
as a disclaimer, then your `license` text and the repository named by
`updates` in `plugin.json`, and offers an update when MediaFlo has found one
(`transcoder.state.pluginUpdate`, `{}` when there is none).

### Shared controls

`import MediaFlo.PluginControls 1.0` gives plugins the controls MediaFlo
itself is drawn with, so every plugin looks and behaves the same and picks up
MediaFlo's fixes and theme changes without its own copies.

#### Catalog

What a plugin's QML can use:

| Module or object | Purpose |
| --- | --- |
| `MediaFlo.PluginControls 1.0` | MediaFlo's shared controls, listed below. |
| `QtQuick.Controls` | Qt's controls, drawn in MediaFlo's style: menus, menu items, separators, and tooltips match the app without extra work. |
| `transcoder` | The host: state, settings, queue, actions, notes, notifications, and window size. See [The QML window](#the-qml-window). |
| `theme` | MediaFlo's colours, including the status colours, for the current light, dark, or Omarchy theme. From MediaFlo 1.19.4, `theme.sizeUnits` (`"binary"` or `"decimal"`, from **Settings → General → Appearance**) and `theme.sizeText(bytes)`, a size as MediaFlo shows it, such as 4.37 GiB or 4.69 GB. Read `theme.sizeUnits` in the same binding so the text follows a change. |
| `icons` | MediaFlo's line icons, by name, for `iconName`. |

The shared controls:

| Control | Purpose |
| --- | --- |
| `ActionButton` | A button: plain, primary, danger, or icon-only. |
| `FormTextField` | A text field. |
| `FormSelect` | A drop-down. |
| `FormSwitch` | An on/off switch. |
| `Card` | A Settings card with a title and description. |
| `Labeled` | A muted label over its control. |
| `Hint` | A short muted note, with links if needed. |
| `Glyph` | One of MediaFlo's line icons. |
| `StatusDot` | A dot in a status colour. |
| `StatusPill` | A status dot and label on a faint wash. |
| `EmptyState` | What an empty list shows, and where files are dropped. |
| `HistoryList` | A history grouped by day, newest first. |
| `TabStrip` | Tabs that switch between a window's sections, as in MediaFlo's inspector. |
| `SplitPane` | Two panes side by side with a handle between them. |
| `AboutButton` | The header's (i) button and its About popup. |
| `MediaProgressBar` | A progress bar. |
| `MediaScrollBar` | A scroll bar. |
| `FastWheel` | Faster mouse-wheel scrolling for a `Flickable`. |

The short notes at the bottom of a plugin's window come from
`transcoder.showMessage()`; MediaFlo draws them, so they need no control.

#### Properties and behaviour

| Control | What it is |
| --- | --- |
| `ActionButton` | A button. `primary` fills it with the accent, `danger` draws it in the bad colour, `iconName` adds an icon; with an icon and no `text`, it is a square icon button named by `tip`. With an icon and `text`, it follows the user's **Button labels** setting (MediaFlo 1.15.5+): `labelHidden` is true when the label moves into the tooltip, under Icons only or under Adaptive while `roomy` is false. `roomy` defaults to the window being at least `theme.compactWidth` wide; bind it yourself to drop labels by fit instead. Text ending in ▾, or `opensMenu`, marks a button that opens a menu; with its label hidden, a small ▾ after the icon still says so. A label that doesn't fit the button's width is elided. |
| `FormTextField`, `FormSelect`, `FormSwitch` | A text field, a drop-down (a list of strings, or of objects shown by `textRole`), and an on/off switch. |
| `Card`, `Labeled`, `Hint` | A Settings card with a `title` and `description`; a muted label over its control; a short muted note. |
| `Glyph` | One of MediaFlo's line icons by `iconName`, drawn in `ink`. |
| `StatusDot`, `StatusPill` | A status dot, or a dot and `label` on a faint wash, in a `level`'s colour; `pulse` breathes the dot while work runs. |
| `EmptyState` | What an empty list shows, centered in the space it fills: `iconName`, `title`, `hint`, and buttons placed inside; `busy` shows a moving bar instead of the icon. `dropTarget` draws a dashed outline for a list that takes drops, `dropping` lights it in `dropColor` with `dropTitle`, and `linkText` adds a small link that emits `linkClicked` (these need MediaFlo 1.14.6). See [Drop targets](#drop-targets) and [Empty states](#empty-states). |
| `HistoryList` | A history grouped by day, newest first, like MediaFlo's Automation history: each day is a heading that opens and closes, and only the newest starts open. `entries` holds objects with a time under `timeRole` (default `time`), and by default a `title`, `details`, `status`, and `level`. A `delegate` Component draws rows itself from its `entry` and `entryIndex` properties, using `timeText(entry)` for the time. Keep `expandedDays` in plugin settings from `onDayToggled` to remember which days are open. |
| `TabStrip` | A row of tabs drawn like MediaFlo's Match, Metadata, Artwork, and Subtitles: the current one in the accent and underlined, spread evenly across the strip unless `fill` is false, over a rule that `rule: false` leaves out. `model` holds names, or objects with `text` and optionally `count` (a small pill after the name, such as a queue's length), `level` (`good`, `warning`, `bad`, or `info`, to colour that pill), and `enabled: false`. Set `currentIndex` from your own state and change it in `onActivated: index => …`, which fires on a click, or on the arrow keys, Home, and End while the strip has focus; disabled tabs are skipped. Screen readers hear a list of page tabs. Tabs are text only, so the Button labels setting leaves them as they are (MediaFlo 1.15.6+). |
| `SplitPane` | Two items, `first` and `second`, side by side with a handle to drag between them, as between MediaFlo's file list and details. `fraction` is the first's share; save it from `onMoved` and set it again on open. `stackWidth` stacks them in a narrower window, and `showSecond: false` hides the second. |
| `AboutButton` | The header's (i) button and its About popup, described above. |
| `MediaProgressBar`, `MediaScrollBar`, `FastWheel` | A progress bar, a scroll bar, and faster wheel scrolling for a `Flickable`. |

Status colours have one set of names everywhere, in `theme` and in every
`level`: `good` (done, connected), `warning` (needs a look, paused), `bad`
(failed), `info` (working, news), `remote` (anything leaving this computer),
and `muted` (idle). Use them instead of your own colours.

All of these need MediaFlo 1.14.5 or later, except `MediaProgressBar`,
`MediaScrollBar`, and `FastWheel`, and `TabStrip`, which needs 1.15.6. A plugin that also supports older hosts can
create them with `Qt.createQmlObject("import MediaFlo.PluginControls 1.0; SplitPane {}", parent)`
inside `try`, and fall back to its own when that fails.

Plugins may request notifications with a title, message, and optional chime.
Keep notification text short and useful; `title` is limited to 100 characters
and `message` to 500. The chime uses the platform alert sound and may be
unavailable or overridden by desktop settings.

### Button labels

MediaFlo's **Settings → General → Appearance → Button labels** (also offered
in the welcome and setup) decides how buttons that have both an icon and a label
look, in MediaFlo and in every plugin window at once (MediaFlo 1.15.5+):

| Mode | `theme.buttonLabels` | Buttons show |
| --- | --- | --- |
| Icons and labels (default) | `"labels"` | The icon and the label. |
| Icons only | `"icons"` | Just the icon; the label becomes the tooltip and the accessible name stays the label. |
| Adaptive | `"adaptive"` | The label while there is room, and just the icon once there isn't. |

The user can change it at any time, and Settings previews it live, so bind to
`theme.buttonLabels` rather than reading it once.

`ActionButton` from `MediaFlo.PluginControls` follows it for you. Give a button
both `iconName` and `text`; `text` is then also its tooltip and screen-reader
name when the label is hidden:

```qml
ActionButton { text: qsTr("Add files…"); iconName: "add"; onClicked: addFiles() }
ActionButton { text: qsTr("Match all ▾"); iconName: "search"; onClicked: menu.popup() }
ActionButton { iconName: "settings"; tip: qsTr("Settings") }   // always icon-only
```

- **Adaptive** hides a label while `roomy` is false. By default `roomy` is the
  window being at least `theme.compactWidth` (760) pixels wide. For a toolbar
  that should drop its labels only when they stop fitting, bind `roomy`
  yourself, for example `roomy: toolbar.width >= toolbar.labelledWidth`, where
  `labelledWidth` is a property you compute on the toolbar as the sum of each
  button's own `labelledWidth` (its width with the label shown) plus spacing.
  Bind every button in a row to the same value so they switch together.
- **Menu buttons.** Text ending in ▾, or `opensMenu: true`, marks a button
  that opens a menu. With the label hidden, a small ▾ stays after the icon so
  it still reads as a menu.
- **Icon-only buttons** (an `iconName` with no `text`) are square in every
  mode; name them with `tip`.
- **Buttons without an icon** always keep their label. Give each header and
  toolbar button an icon so Icons only can shrink it.
- `labelHidden` and `square` say how a button is drawn right now, for
  layouts that depend on it.

A plugin that draws its own buttons should do the same: hide the label when
`theme.buttonLabels === "icons"`, or `"adaptive"` with too little room; put
the label in a `ToolTip` and `Accessible.name`; set `hoverEnabled: true` so
the tooltip shows on desktops that report no hover support; and keep a small ▾
after the icon of a menu button. Treat an undefined `theme.buttonLabels`, on
MediaFlo before 1.15.5, as `"labels"`.

The main window's header follows the setting for plugins too. With **Show
plugin buttons as icons only** (in **Settings → Plugins**; always on with Icons
only and on by default with Adaptive), each plugin's header button shows just
its `symbol` or `icon` from `plugin.json`, with its `name` as the tooltip, and
three plugins fit before **More** instead of one. Give your plugin a `symbol`
or `icon` that is recognizable on its own.

### Taking files

A plugin takes files in one of two ways, or not at all. Pick one per list.

**MediaFlo's file queue**, for plugins that work through a list of videos, such
as an encoder or a subtitle reader. The host reads each video and keeps the
list in `transcoder.state.inputs`. Nothing is encoded unless the plugin starts
an encode, so a worker plugin can use the queue just to hold its videos.

- Add with `transcoder.pickFiles()` and `transcoder.pickFolder()`, the usual
  **Add videos** and **Add folder** buttons, and with
  `transcoder.queueFiles(urls)` for drops (MediaFlo 1.14.5). Folders are
  searched for videos, disc folders and transport streams such as `.m2ts`
  included, and files already in the list are skipped. `queueFiles` returns
  false when nothing it was given is on this computer, or the window is busy
  with something other than encoding.
- `state.scanning` is true while new files are being read.
- Each row in `state.inputs` has `path`, `name`, `duration`, `summary`,
  `video`, `audio`, `subtitleTracks`, and `chapters` (FFprobe's streams, with a
  `languageLabel` on each track); a row from a disc also has `disc`.
- Remove one with `remove(index)`, and reorder with `moveInput(from, to)` or,
  on newer hosts, `moveInputs(indices, to)`. `clearQueue()` asks before
  emptying the list and speaks of the encode queue, so a plugin that does not
  encode should offer its own **Clear** that calls `remove` from the last row
  to the first.
- For encoders: when `state.addWhileEncoding` is true, files can join a
  running batch. On hosts that support it, `canEditInput(index)` reports
  whether a waiting file's audio or subtitle track selections can still be
  changed; changes update that pending job without affecting the file
  currently encoding. When `state.editWhileEncoding` is also true, waiting
  files can be renamed, numbered as TV episodes, and given new chapters, and
  `setWaitingVideo({path: fields})` changes their video settings.
  `state.activePath` and `state.queuedPaths` name the file being encoded and
  the files waiting, so a plugin can mark each row.

**A list of its own**, for plugins whose files are not videos to work through,
such as one that uploads any file to a folder it is browsing. Turn drops into
paths with `transcoder.localPaths(urls)` (MediaFlo 1.14.5), which keeps the
files and folders on this computer and leaves out web links and missing files,
and keep the list in the plugin's settings or `host.memory`. Do not call
`queueFiles`; `state.inputs` then stays empty.

**No files**, for plugins such as metadata sources or settings panels. Leave
out the `DropArea`, so dropping on the window does nothing.

### Sending files to another plugin

A plugin can hand files it made to another plugin to work on next. MediaFlo
keeps plugins apart until the user allows it, and both sides also need the
user's say-so, all off by default:

- **Settings → Plugins → Keep plugins from sending files to each other** is on
  by default, shown in `transcoder.state.pluginsIsolated`. While it is on,
  `receivers()` is empty and `sendFiles` refuses. When the user turns on a
  sending or accepting setting in a plugin while this is on, call
  `transcoder.askToConnectPlugins()`: MediaFlo asks the user in its own words
  and returns true once they allow it. A plugin cannot turn it off itself.

- The receiving plugin sets `"receives": true` in its manifest, and offers a
  setting that calls `transcoder.setAcceptsFiles(on)`. MediaFlo keeps the
  choice, shows it in `transcoder.state.acceptsFiles`, and checks it on every
  send, so nothing reaches a plugin the user has not let take files.
  Only plugins that work on files the user picks, such as tools that convert,
  read or upload them, should set it. Metadata sources and other plugins that
  never take files from the user should leave `receives` out, so they never
  show the setting or appear as a place to send files.
- The sending plugin offers a setting to choose where to send its files.
  `transcoder.receivers()` lists the enabled plugins that accept files, as
  `[{id, name}]`, and `transcoder.sendFiles(id, paths)` sends them. It returns
  false when that plugin does not accept files, or none of the paths are
  local files or folders that exist.
  Only plugins whose own accept setting is on are listed, so say so beside
  the setting, especially when the list is empty, and call `receivers()` again
  when the user opens the choice: they may have turned a plugin's accept
  setting on since.

MediaFlo opens the receiving plugin's window hidden if it is closed, and sets
`transcoder.state.receivedFiles` to `{serial, from, fromName, paths, details}`; `from`
is the sending plugin's ID, filled in by MediaFlo. Watch `serial`, and treat the
paths like files the user added: queue them, and only start work on them if the
user asked for that in a setting of the plugin's own. These need MediaFlo 1.15.0
or later; check `typeof transcoder.sendFiles === "function"` before sending and
`transcoder.state.receivesFiles` before offering to accept.

#### Sending work back

From MediaFlo 1.16.0, `transcoder.sendFiles(id, paths, details)` can carry a
small map of plain values (at most 64 KB as JSON) that the receiver gets in
`receivedFiles.details`, which is `{}` otherwise. Use it to say what the files
are for, such as which tracks to work on, or which video some subtitles belong
to, so a plugin can send its results back to the one that sent it the work.
From MediaFlo 1.16.1, `sendFiles(id, [], details)` with no files sends the
details alone, for example `{subtitlesFor, status: "failed", reason}` when the
work produced nothing, so the plugin waiting for it never keeps saying the work
is still going. MediaFlo shows no message of its own for these; the receiver
says what happened. A plugin that sends work back should answer every request
this way, whether it worked, failed, or was stopped.
`transcoder.openPlugin(id)` opens another enabled plugin's window, for example
to let the user review what it made; it returns false when that plugin isn't
installed and on. Check `transcoder.state.canOpenPlugins` first. From MediaFlo
1.16.1, `transcoder.hasPlugin(id)` says whether another plugin is installed and
on, so a plugin can leave out what it offers through that plugin when it isn't.

From MediaFlo 1.16.2, a plugin with a queue can keep it between sessions when
`transcoder.state.queueMemory` is true. `transcoder.saveQueue(extras)` saves the
queue's rows, with each file's edits, and `extras`, a map of the plugin's own
plain values to bring back with it, such as per-file settings it keeps itself.
Call it whenever the queue or those values change; saving an empty queue forgets
it. `transcoder.restoreQueue()` brings the saved queue back when the plugin's
queue is empty and idle, and returns the saved `extras`, or `{}` when there was
nothing to restore. Files that haven't changed come back with their edits; files
that changed are scanned again without them; files that are gone are left out,
and the status says so. `transcoder.forgetQueue()` deletes the saved queue, such
as when the user turns the plugin's setting for it off. Each plugin has its own
saved queue. Offer remembering as a setting that is on by default, and leave out
any results that only mattered to the last session.

An encoder plugin can keep subtitles as files of their own beside an encode
rather than inside it: `transcoder.addSidecars(source, paths)` takes SRT, ASS,
SSA, or WebVTT files for `source`, a video in the plugin's queue, and copies
them beside its encode once it is published, or at once when it already is.
Each is named after the encode and keeps its own language and flags, so
`Disc.en.forced.srt` beside `Film.mp4` becomes `Film.en.forced.srt`. Sending a
name again replaces the copy MediaFlo made, such as after the user corrected
the subtitles, but MediaFlo never replaces a file it didn't put there. Encodes
sent to a destination plugin get no sidecars. Check `transcoder.state.sidecars`.

A plugin that backs up a disc can say what its clips are, so their encodes are
named for them rather than for the disc. Write `mediaflo-names.json` beside the
backup's `BDMV` folder, mapping clip names (without `.m2ts`) to output names:

```json
{"names": {"00801": "Show Name - S01E05", "00802": "Show Name - S01E06"}}
```

MediaFlo encodes every named clip, even one it would otherwise leave out as an
extra, and names it as given, so the renamer can match it as an episode. The
disc's own files are left untouched.

### Drop targets

When a list takes files, the whole window should take them, with exactly one
highlight showing where they will land:

- Put one `DropArea` over the whole window, above everything else. Enable it
  only while the plugin can take files: not while its settings are open, and
  not while it is busy with work that can't take more.
- Accept a drag in `onEntered` only when it carries files, so the pointer
  shows that a drop is not possible otherwise, and accept the drop only when
  the files were taken.
- While the list is empty, its `EmptyState` is the highlight: set
  `dropTarget: true` and bind `dropping` to the `DropArea`'s `containsDrag`.
  It lights up with `dropTitle`, such as "Drop to add".
- While the list has files, outline the list, or the window, in `theme.accent`
  while `containsDrag`.
- Never show both at once: hide the outline while the empty state shows.

```qml
DropArea {
    id: dropArea
    anchors.fill: parent
    z: 1000
    enabled: !root.showSettings && !root.busy
    onEntered: drag => drag.accepted = drag.hasUrls
    onDropped: drop => {
        // A list of its own: root.addPaths(transcoder.localPaths(drop.urls))
        if (transcoder.queueFiles(drop.urls))
            drop.acceptProposedAction()
    }
}

EmptyState {
    visible: transcoder.state.inputs.length === 0
    anchors.fill: parent
    iconName: "video"
    busy: transcoder.state.scanning
    title: busy ? qsTr("Reading videos…") : qsTr("No videos yet")
    hint: qsTr("Add videos or a folder, or drop them here.")
    dropTarget: true
    dropping: dropArea.containsDrag
    dropTitle: qsTr("Drop to add")
    ActionButton { text: qsTr("Add videos"); iconName: "add"; primary: true; onClicked: transcoder.pickFiles() }
    ActionButton { text: qsTr("Add folder"); iconName: "folder"; onClicked: transcoder.pickFolder() }
}

Rectangle {          // over the list while it has files
    anchors.fill: list
    visible: dropArea.containsDrag && transcoder.state.inputs.length > 0
    color: "transparent"
    border.width: 2
    border.color: theme.accent
    radius: 10 * theme.corner
}
```

### Empty states

Use an `EmptyState` wherever a list is empty or the plugin can't work yet, so
the window never shows a blank area:

- **An empty list**: say what is missing in `title`, how to add it in `hint`,
  and put the actions inside as `ActionButton`s, the main one `primary`. Set
  `busy` while files are being read, with a title such as "Reading videos…".
- **Can't work yet**, such as a tool that isn't installed, a server not set up,
  or a MediaFlo that is too old: a `warning` icon, what is wrong, and a button
  to fix it, such as one that opens the plugin's settings.
- **Takes no drops**: leave `dropTarget` false. Only lists that take files are
  drop targets.

`dropTarget`, `dropping`, `dropTitle`, `dropColor`, and `linkText` need
MediaFlo 1.14.6 or later. Set `"mediaflo": "1.14.6"` in the manifest, or create
the `EmptyState` with `Qt.createQmlObject` inside `try` and keep your own
otherwise.

### Context menus

A plugin can give its rows and other items a right-click menu with the
standard `Menu`, `MenuItem`, and `MenuSeparator` from `QtQuick.Controls`; no
host method is needed. MediaFlo loads plugin windows under its own MediaFlo
style, so these controls are drawn exactly like MediaFlo's own menus: a
rounded card in the theme's colors that follows light, dark, and custom
themes, with themed hover, check marks, separators, disabled entries, and
submenus. Leave the menu's `background`, `contentItem`, and `delegate` alone so
it keeps that look; set them only if the menu must look different.

On MediaFlo 1.12.0 and later, the themed `MenuItem` also takes:

| Property | Meaning |
| --- | --- |
| `shortcutText` | A key shown at the right of the entry, such as `"Del"`. It only shows the key; handle the key on the item. |
| `tip` | A longer description, shown as a tooltip while the pointer rests on the entry. |
| `iconName` | One of the `icons` map's keys, drawn before the text in the entry's text color. Set `leadWidth: 22` on every entry of the menu so their text lines up. |
| `logoLight`, `logoDark` | A logo before the text for light and dark themes, in place of `iconName`. |

```qml
import QtQuick
import QtQuick.Controls

Item {
    id: root
    readonly property var service: typeof transcoder === "undefined" ? null : transcoder
    property int menuIndex: -1

    ListView {
        id: queue
        anchors.fill: parent
        model: service ? service.state.inputs : []
        delegate: ItemDelegate {
            required property int index
            required property var modelData
            width: ListView.view.width
            text: modelData.name
            TapHandler {
                acceptedButtons: Qt.RightButton
                onTapped: {
                    root.menuIndex = index
                    rowMenu.popup()
                }
            }
        }
    }

    Menu {
        id: rowMenu
        MenuItem { text: qsTr("Move to top"); onTriggered: root.service.moveInput(root.menuIndex, 0) }
        MenuSeparator {}
        MenuItem {
            text: qsTr("Remove from queue")
            shortcutText: qsTr("Del")
            tip: qsTr("The file itself is not deleted.")
            onTriggered: root.service.remove(root.menuIndex)
        }
    }
}
```

`popup()` opens the menu at the pointer and keeps it inside the window. Choose
the row under the pointer before it opens, keeping a multi-file selection when
the row is part of it, so the entries act on what the user sees selected. Open
the same menu from the keyboard with the Menu key and Shift+F10, with
`popup(item, x, y)` at the current row. Disable entries that don't apply, such
as editing the file being encoded, rather than hiding them, so the menu keeps
its shape, and ask before anything that discards the user's work.

For a custom `Popup`, use the `theme` colors so it matches: `theme.raised` for
its fill, `theme.border` for its outline, `theme.text` and `theme.muted` for
text, and `theme.selected` for the highlighted entry, with corners scaled by
`theme.corner`.

Some newer encoding options are exposed behind state flags. For example,
check `state.audioLanguageOverride` or `state.subtitleLanguageOverride`
before adding their corresponding arguments to `start(...)`. Leave unsupported
arguments out so the same plugin can run on older hosts.

A plugin's own choices can travel with its presets too. When
`state.pluginOptions` is true (MediaFlo 1.16.1), add a `plugin_options` map of
plain JSON values to the options you save as a preset or as defaults, and read
it back from `state.userPresets` and `state.defaults`. MediaFlo keeps it but
never reads it.

Subtitles can follow the audio too. When `state.subtitleMatchAudio` is true
(MediaFlo 1.16.1), the `subtitle_match_audio` option keeps, as best it can,
only the subtitle tracks in the languages of the audio tracks being kept.
Tracks without a language stay, and so does every track of a file whose kept
audio has no language. A file's own subtitle track choice is never filtered.
`transcoder.subtitlesMatchingAudio(index, options)` gives the indexes of the
queued file's subtitle tracks that this keeps, such as to hand only those to
another plugin.

The [plugin authoring reference](plugins/AGENTS.md) has the complete host
surface, option ordering, sample UI patterns, and compatibility details.

## Destination adapters

A plugin can optionally own the destination for completed encodes by naming a
Python adapter in the manifest's `destination` field:

```json
{
  "api": 1,
  "id": "example-destination",
  "name": "Example Destination",
  "entry": "Example.qml",
  "destination": "destination.py"
}
```

Destination adapters require MediaFlo 1.13.0 or later. Plugins without an
adapter continue to use local output folders, and older MediaFlo builds ignore
the optional manifest field.

The adapter must define `transfer(file_path, filename, options, report,
cancelled)`. MediaFlo calls it on a worker thread with a verified local file,
its suggested output filename, the plugin's saved options, a progress callback,
and a `threading.Event` cancellation token. Return `None` only after the remote
transfer completes; raise an exception on failure. MediaFlo removes the local
staging file only after success. On failure or cancellation, it keeps the file
in a recovery folder and reports its path.

`report(status, fraction=None, speed="")` updates the plugin's active footer
pill. `status` is non-empty text (up to 300 characters), `fraction` is either
`None` or a number from 0 to 1, and `speed` is optional display text (up to 80
characters). The provider controls the status and speed wording. Check
`cancelled.is_set()` during long transfers and stop promptly when requested.

Users select the provider in **Settings → Saving files**. Its QML window can
edit provider options through `transcoder.state.destinationOptions` and
`transcoder.saveDestinationOptions(options)`. Use that window for setup and
credentials; do not put secrets in the manifest or report them in status text.
The adapter is trusted Python code, runs with the user's permissions, and
should avoid overwriting remote files unless its own configuration explicitly
allows it.

## Upload adapters

A plugin can upload the files Apply and Automation write, for example to an
SFTP server, by naming a Python adapter in the manifest's `upload` field.
Upload adapters require MediaFlo 1.13.4 or later. Users pick the upload target
from the switch beside **Move to** in the main window's footer, or in
**Settings → Saving files**. MediaFlo marks a remote target clearly and, when no
save location is set, writes files to a staging folder first and removes them
once they are uploaded.

The adapter must define `upload(files, options, host)` and may define
`target(options)`, `action(name, options, host)`, `resume(options, host)`, and
`query(name, options, host)`, and `targets(options)`:

- `upload` runs on a worker thread after the files are written. `files` is a
  list of dicts:
  - `path`: the local file.
  - `relative`: where it goes under the remote folder.
  - `group`: which applied change it belongs to.
  - `source`: where the file was before the change, or `""` for a file the
    change wrote. A plugin can use it to recognize a file it downloaded earlier.
  - `root`: the save location the file is under.
  - `staged`: true for a copy made only to be uploaded.

  Return `{"uploaded": [paths], "errors": {path: message}, "removeLocal":
  ...}`, or `None` when every file was uploaded. `removeLocal` is true to delete
  local copies for every change, or a list of uploaded paths to delete only the
  changes holding them. MediaFlo deletes local copies only for changes whose
  files all uploaded, and always deletes staged copies. Undo changes only files
  on this computer.
- When `host.background` is true, MediaFlo keeps running after the call, so
  `upload` may instead return `{"queued": [paths]}` and send the files later
  from its own threads. Queued files count as uploaded, but MediaFlo never
  deletes them, staged or not. The plugin removes them once they are sent, as
  `staged` and its own settings say. `host.background` is false for one-off
  runs, such as Automation from the command line, so upload at once then.
- `target(options)` returns `{"kind": "SFTP", "label": "me@host:/media",
  "ready": bool}`, shown in the footer and the Apply preview. It runs on the
  main thread, so it must not touch the network.
- `targets(options)` runs without network access and returns a mapping of stable
  destination IDs to option maps. List only destinations that should appear in
  **Move to**. MediaFlo passes the chosen option map to `target` and `upload`
  for Apply and Automation. The empty ID preserves an existing single-target
  selection; if the selected ID disappears, MediaFlo does not choose another
  destination automatically. `transcoder.state.uploadTargets` indicates host
  support, and `uploadTarget` is the currently selected destination ID.
  Plugin actions and startup resume still use their own options.
- `action(name, options, host)` runs a named job from the plugin window, such
  as testing a connection. QML calls `transcoder.runUploadAction(name,
  options)` and reads the result from `transcoder.state.uploadAction`
  (`{name, running, ok, text}`); `transcoder.cancelUploadAction()` stops it.
  Actions run with a background host, so they may queue work too, such as
  downloads.
- `resume(options, host)` runs once when MediaFlo starts, off the main thread,
  so the plugin can carry on with work it saved, such as transfers left
  unfinished at the last quit. Return quickly and do the work on your own
  threads.
- `query(name, options, host)` answers quick questions from the plugin window
  on the main thread, such as the state of queued transfers, or pausing one.
  QML calls `transcoder.queryUpload(name, options)` and gets the result as text
  (JSON works well), or `""` when the plugin has no `query` or it failed. It
  must not touch the network or block.

The `host` object offers `report(status, fraction=None, speed="")`,
`cancelled` (a `threading.Event`), `interactive` (false for unattended
Automation runs), `ask(title, text, secret=False)` and `choose(title, text,
choices)` for questions such as a one-time code or trusting a new server,
`secret(name)` for passwords kept in the system keyring, `data_folder` for the
plugin's own files, and `memory`, a dict kept while MediaFlo runs and shared by
every call to the plugin, which is where a transfer queue can live. It also
offers `background`, described above, `activity(text, progress=None)`, and
`tool(name)`, the path of the `"ffmpeg"` or `"ffprobe"` MediaFlo uses (its own
copy or an installed one), or `""` when there is none, from MediaFlo 1.14.7.
From MediaFlo 1.19.4 it also offers `libraries()`, for plugins that look over
the user's library: `{"saveLocation", "collections", "server"}`, where
`server` is `{"kind", "name", "libraries", "error"}` for the media server
chosen in **Settings → Saving files** (`kind` is `"plex"`, `"jellyfin"`,
`"emby"`, or `""` for none), and each library is `{"name", "kind", "paths"}` with `kind`
`"movies"`, `"shows"`, or `"other"` and its folders as this computer names
them, after **Server path**. It asks the server, so call it from `action()`,
not `query()`.
From MediaFlo 1.19.8 it also offers `library_titles(offset=0, limit=500,
kind="")`, MediaFlo's own index of the shows and movies in the save location, so
a plugin need not scan the folders itself; see [The library's
titles](#the-librarys-titles). It reads the library the first time MediaFlo has
no index of it, so call it from `action()`, not `query()`.
From MediaFlo 1.14.8 it also offers `subtitle_settings()`, `subtitle_kind()`,
and `subtitle_suffix()`, described in
[Plugins that make subtitles](#plugins-that-make-subtitles).

Call `activity(text)` from any thread with what the plugin is doing in the
background, such as `"Uploading 3 files · 42 MB/s"`, and with `""` when it is
done. While it is set, the plugin's button shows it is working, the status line
shows the text, and quitting MediaFlo asks first. Pass `progress`, a number
from 0 to 1, when the plugin knows how far along it is: the status line then
shows a bar instead of a busy one, and the taskbar shows the same progress.
`progress` needs MediaFlo 1.14.2 or later.

In QML, check `transcoder.state.canUpload` before using these features.
`state.uploadSelected` says whether the user picked this plugin as the upload
target, and `state.secretsAvailable` whether a keyring is available.
`transcoder.saveSecret(name, value)` and `transcoder.hasSecret(name)` keep
secrets out of the plugin's settings, and `transcoder.chooseFile(title,
start)` asks for a file such as an SSH key. Never put secrets in options,
status text, or logs.

## Worker adapters

A plugin that works on files itself, rather than sending them somewhere, names a
Python file in the manifest's `worker` field (MediaFlo 1.14.7 or later):

```python
def action(name, options, host):         # optional, worker thread
    host.report("Reading subtitles", 0.4)
    return "Done"
def query(name, options, host):          # optional, a worker thread, quick (2 s at most)
    return "{}"
def resume(options, host):               # optional, once at start, off the main thread
    ...
```

These work exactly like the upload adapter's functions of the same names, with
the same `host`, but the plugin never appears under **Move to** or in
**Settings → Saving files**. QML calls `transcoder.runAction(name, options)`
and reads the result from `transcoder.state.uploadAction` (`{name, running,
ok, text, progress}`, where `progress` is the last fraction passed to
`host.report`, or -1); `transcoder.queryAction(name, options)` answers at once
and `transcoder.cancelAction()` sets `host.cancelled`. One action runs at a
time; `runAction` returns false while another is running.
`transcoder.state.canRunActions` is true when the plugin has a worker or an
upload adapter. Check `typeof transcoder.runAction === "function"` or set
`"mediaflo": "1.14.7"` in the manifest.

From MediaFlo 1.18.3, `query()` runs on a MediaFlo worker thread rather than
the window's, and MediaFlo waits at most two seconds for its answer. A query
that takes longer gets `""` and is left to finish on its own, so keep queries
quick and do long work in `action()`. Code that `query()` shares with the
plugin's other threads must be thread-safe.

## Plugins that make subtitles

A plugin that writes subtitles, such as by reading picture subtitles from a
video or a disc, should name and label them the way MediaFlo does, so
MediaFlo matches them to their videos and renames them with everything else
later. MediaFlo gives such plugins its settings, its detection, its naming, and
its review window, so they need no rules of their own.

### Naming

MediaFlo names a subtitle after its video, followed by the language, then `cc`
for CC/SDH, then `forced`, each optional except the language:

```text
Movie (2020).mkv
Movie (2020).en.srt
Movie (2020).en.cc.srt
Movie (2020).fr.forced.srt
Movie (2020).en.cc.forced.srt
```

`host.subtitle_suffix(language, captions=False, forced=False)` returns that
end, such as `".en.cc.srt"`, with the language as MediaFlo writes it. It accepts
two- or three-letter codes and names, such as `"eng"`, `"fre"`, or `"French"`,
keeps any other two- or three-letter code as it is, and returns `""` for an
empty language, `"und"`, or a name MediaFlo doesn't know. Use
MediaFlo's default subtitle language for those, or ask the user.

### MediaFlo's subtitle settings

`host.subtitle_settings()` in Python, and `transcoder.state.subtitleSettings`
in QML, return:

| Key | Meaning |
| --- | --- |
| `defaultLanguage` | The language MediaFlo gives subtitles whose language it can't tell, as a code, or `""` when none is set. |
| `renameStandard` | Whether MediaFlo renames regular subtitles with their videos. |
| `renameCaptions` | Whether MediaFlo renames CC/SDH subtitles with their videos. |

The QML copy updates when the plugin's window is shown or comes to the front.
Python reads the current settings on every call.

### CC/SDH and forced

`host.subtitle_kind(path="", name="")` says whether a subtitle is CC/SDH and
whether it is forced, exactly as MediaFlo decides it:

1. From `name`, such as a file name or a track title like `"English SDH"`:
   `cc`, `sdh`, or `closed captions` mark CC/SDH, and `forced` marks forced.
2. When the name says neither and `path` is an SRT file, from its text, as a
   best guess. Text that describes sounds, such as `[door slams]`, or names
   speakers, such as `JOHN:`, in at least a tenth of its cues is CC/SDH. Text
   with few cues, on screen for only a small part of the running time, is
   forced.

It returns `{"captions": bool, "forced": bool, "guessed": bool}`, where
`guessed` is true when the flags came from the text. Tell the user when a flag
was guessed, so they can check it. A track's own disposition flags, such as
FFprobe's `hearing_impaired` and `forced`, are more certain than either, so use
them first when the source has them.

### A worked example

A worker that reads a track to an SRT, then names it as MediaFlo would:

```python
def name_for(video, track, srt, host):
    if not hasattr(host, "subtitle_kind"):           # MediaFlo before 1.14.8
        return video.with_suffix(f".{track['language'] or 'und'}.srt")
    kind = host.subtitle_kind(str(srt), track.get("title", ""))
    captions = track.get("hearing_impaired") or kind["captions"]
    forced = track.get("forced") or kind["forced"]
    language = track.get("language") or host.subtitle_settings()["defaultLanguage"]
    suffix = host.subtitle_suffix(language, captions, forced) or ".und.srt"
    return video.with_name(video.stem + suffix)
```

Read video files with `host.tool("ffprobe")` and `host.tool("ffmpeg")`, which
are MediaFlo's own copies or the installed ones, instead of bundling your own.

### Your own settings, or MediaFlo's

A plugin can offer its own choices, such as whether to add `cc` or `forced` at
all, and a choice to follow MediaFlo, which uses `subtitle_kind` and
`subtitle_suffix` as above. Make following MediaFlo the default when
`transcoder.state.subtitleSettings` exists, and hide that choice when it
doesn't, on MediaFlo before 1.14.8. Plugin `query()` answers reach QML as text,
so return JSON when QML needs these answers.

### Reviewing subtitles a plugin made

A plugin that writes SRT subtitles, such as by reading picture subtitles, can
hand them to MediaFlo's **Clean up subtitles** window instead of building its
own review: `transcoder.fixSubtitles(paths, fixes)` opens it on those `.srt`
files with the named fixes ticked (`"ocr"`, `"spelling"`, `"spaces"`,
`"extra_spaces"`, `"line_breaks"`, `"empty"`, and the others it lists), or with
the user's usual fixes when `fixes` is empty. The user sees each change, can
correct lines, and applies; the changes go into MediaFlo's history with Undo. It
returns false when no file exists, MediaFlo is busy, or the user cancels.
MediaFlo 1.14.7 or later; check `typeof transcoder.fixSubtitles === "function"`.

A plugin that read the subtitles from pictures can also pass the pictures, so
the user can check each line against what was on screen:
`transcoder.fixSubtitles(paths, fixes, pictures)`, where `pictures` maps each
`.srt` path to a `pictures.json` index. The index lists, for each subtitle, its
number, its start in seconds, and one or more pictures by file name, relative
to the index's folder:

```json
{"cues": [{"number": 2, "start": 3.5,
           "pictures": [{"source": "000001-source.png", "read": "000001.png"}]}]}
```

`source` is the picture as it was on screen and `read` is the one the plugin
read the text from; either may be left out. Subtitles are matched to pictures
by their start time, then by number, so later fixes that renumber or remove
lines don't misplace them. Files outside the index's folder are ignored.
**Clean up subtitles** and **Correct** then show the picture of the selected
line. The plugin owns the pictures and should delete them when they are no
longer needed, such as when the user clears its queue. MediaFlo 1.14.9 or
later; check `transcoder.state.subtitlePictures`.

## Metadata sources

A plugin can supply metadata from a service MediaFlo does not include, such as
an anime database, by naming a Python adapter in the manifest's `metadata`
field. Metadata sources require MediaFlo 1.14.0 or later; older versions ignore
the field. The source's ID is the plugin `id`, which cannot be `tmdb`, `tvdb`,
or `tvmaze`. Matches, Undo history, and the `{match_id}` field remember it, as
in `anibase-7`.

While the plugin is installed and turned on, its source is searched with the
built-in ones for **Find matches** and **Match all**, appears in **Match all ▾**
with the provider's logo, can be the **Preferred source** in **Settings →
Matching & metadata**, shows its logo and a link to the title in the Match
window, and is credited in **Settings → About**. MediaFlo never needs an API
key for it; the plugin keeps its own options and secrets.

**Settings → Matching & metadata** lists each plugin source under the built-in
providers, with its logo, what it covers, and an **Open settings** button that
saves Settings and opens the plugin's window. Put the provider's options, such
as an API key or client name, in that window. Save keys with
`transcoder.saveSecret(name, value)` and read them in the adapter with
`host.secret(name)`.

Users can turn off any of the built-in providers there, so a plugin source can stand in for one entirely. A plugin can also offer to replace TMDB as the default provider. In QML, check
`transcoder.state.canSupplyMetadata`, show whether the plugin's source is
preferred with `transcoder.state.preferredSource`, and call
`transcoder.setPreferredSource(true)` to make it the preferred source, searched
first and winning ties, or `transcoder.setPreferredSource(false)` to hand that
back to TMDB. It returns false when the adapter could not load. Only change it
when the user asks, such as with a **Use as MediaFlo's default provider**
switch; the user can change it again in Settings.

### Provider credit and terms (required)

Every metadata plugin **must**:

- Give an **Information** (or **About**) button in its own window. It opens a
  page that credits the provider in the words the provider asks for, links to
  the provider's site and terms, shows the provider's logo where the provider
  requires it, and states that MediaFlo and the plugin are not endorsed by the
  provider unless they are.
- Set `ATTRIBUTION` in the adapter to the provider's required credit. MediaFlo
  refuses to load an adapter without one and shows it in **Settings → About**.
- Follow every other requirement the provider sets, such as request limits,
  caching rules, a registered client name, user agreements, and where its
  logo must or must not appear. Use `host.wait(seconds)` for rate limits and
  `host.data_folder` for caches the provider allows.
- Use the provider's logo only as its brand guidelines permit. When they do
  not allow it, leave `LOGO` out and MediaFlo shows the plugin's own logo.

### The adapter

The adapter module must define `client(host)`, returning an object with
`search` and `details`. It may set these module attributes:

| Attribute | Required | Meaning |
| --- | --- | --- |
| `ATTRIBUTION` | Yes | The credit the provider requires, up to 500 characters of plain text. |
| `NAME` | No | The source's name as users see it, up to 24 characters. Defaults to the plugin name. |
| `KINDS` | No | `("movie", "tv")` (the default), `("tv",)`, or `("movie",)`. Searches for other kinds report that the source does not cover them. |
| `SITE` | No | The provider's website, `http://` or `https://`. |
| `LOGO` | No | The provider's logo, an SVG or PNG file inside the plugin folder, drawn about 16 pixels tall on light backgrounds in the Match window, **Match all ▾**, Settings, and About. Defaults to the manifest `logo`. |
| `LOGO_DARK` | No | A version of `LOGO` for dark backgrounds. Defaults to `LOGO`. |
| `title_url(kind, id)` | No | Function returning the `https://` page for a movie or show, opened from the Match window. |
| `FIELDS` | No | Extra metadata fields the source fills in; see [Custom fields](#custom-fields). |
| `UNIQUE_ID` | No | The `type` of the `<uniqueid>` MediaFlo writes in .nfo files for this source's matches, such as `"anidb"`. Lowercase letters, numbers, `-`, and `_`. Defaults to the plugin `id`. |

The client runs on worker threads and must not touch QML.

- `search(kind, query)` returns a list of result dicts for `kind` (`"movie"`
  or `"tv"`), best first. Each needs `id` and `title` (movies) or `name`
  (shows), and may have `release_date` or `first_air_date` (`YYYY-MM-DD`),
  `overview`, and `poster_path` (a full image URL).
- `details(item, result)` returns `(values, image_url)` for the chosen
  `result`. `item` is the file being matched, with `kind`, `query`, `season`,
  and `episode`. `values` maps MediaFlo's template fields to text or numbers,
  such as `title`, `year`, and, for TV, `series`, `season`, `episode`, and the
  episode `title`. `image_url` is the artwork to save, or `None`.

Optional methods, each with a safe default when missing:
`episode_by_title(item, include_folder)` returns `(series, result, season,
episode)` for a file named by episode title, or `None`;
`episode_orders(id)` returns `[(order_id, name, kind), ...]`, where `kind` is
`"dvd"`, `"absolute"`, or `""` for any other order, and
`order_position(id, order_id, season, episode)` places an episode in one;
`aired_episode(id, item)` returns the usual `(season, episode)`;
`art_options(media, id, key)`, `poster_options(series_id, season)`, and
`artwork_options(kind, id, season, episode)` return image dicts with
`file_path` (a full URL) and optional `width`, `height`, and `iso_639_1`;
`artwork(url)` returns `(bytes, "jpg" or "png")`; and `redact(text)` removes
secrets from error text.

`host` gives the adapter `name`, `identifier`, `language`,
`artwork_language`, and `country` from Settings, `options` (the plugin's saved
settings), `secret(name)` (saved with `transcoder.saveSecret`), `session` (a
`requests` session with MediaFlo's user agent), `memory` (a dict kept while
MediaFlo runs), `data_folder`, and `wait(seconds)`, which spaces this plugin's
requests at least that far apart across every thread. Raise an exception with
a short message when something fails; MediaFlo shows it beside the other
sources' results.

The adapter may also define `query(name, options, host)` for quick questions
from the plugin window, such as how full its cache is or clearing it (MediaFlo
1.14.5 or later). QML calls `transcoder.queryMetadata(name, options)` and gets
the result as text, `""` when the adapter has no `query` or it fails. It runs at
once on the window's thread, so it must not search or fetch; `host` is the one
the adapter's first source gets.

```python
def query(name, options, host):
    if name == "cacheSize":
        folder = Path(host.data_folder)
        return json.dumps({"bytes": sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())})
    return ""
```

### Several sources in one plugin

A plugin can offer more than one source, such as two databases for the same
kind of media. Instead of module attributes, set `SOURCES` to a dict of up to
8 sources, each under a lowercase key (letters, numbers, and `-`, up to 24
characters). Each entry is a dict or an object with the same attributes as a
single-source adapter, including its own `client(host)`:

```python
SOURCES = {
    "anibase": {"NAME": "AniBase", "ATTRIBUTION": "Data from AniBase.", "LOGO": "anibase.svg",
                "KINDS": ("tv",), "client": AniBaseClient},
    "animelist": {"NAME": "AnimeList", "ATTRIBUTION": "Data from AnimeList.", "client": AnimeListClient},
}
```

Each source gets the ID `<plugin id>.<key>`, such as `myplugin.anibase`, and
appears on its own everywhere MediaFlo lists sources, with its own logo,
credit, fields, and request spacing. Keep the keys the same between releases,
because MediaFlo saves the preferred source and each match's source by ID.
`host.identifier` is the source ID, and `host.key` its key. `host.options`,
`host.secret(name)`, `host.data_folder`, and `host.memory` belong to the whole
plugin, so keep each source's caches apart, for example in
`host.data_folder / host.key`. `host.wait(seconds)` spaces each source's
requests on its own.

In the plugin window, `transcoder.state.metadataSources` lists the sources as
`[{"id", "key", "name"}]`, and `transcoder.state.preferredSourceKey` is the key
of the plugin's source that is preferred, or `""`. Call
`transcoder.preferSource(key)` to make one preferred, or
`transcoder.preferSource("")` to hand the preference back to TMDB.
`transcoder.setPreferredSource(true)` prefers the plugin's first source.

Raise `LookupError` from `details` when the show has no episode with the
file's numbers; MediaFlo then tries the next match, as it does for the
built-in sources. MediaFlo loads the adapter again when any Python file in the
plugin folder changes.

### Custom fields

A source can fill in fields MediaFlo does not have, such as its own ID or
rating. Declare them in `FIELDS`, then return them from `details` under the
same names:

```python
FIELDS = {
    "anibase_id": {"label": "AniBase ID", "mkv": "ANIBASE_ID", "mp4": "ANIBASE_ID", "nfo": "anibaseid"},
    "score": "AniBase score",   # just a label: mkv SCORE, mp4 SCORE, nfo score
}
```

Each field appears in the Metadata tab under **More**, where it can be edited,
reset, or kept like MediaFlo's own fields. Applying writes it as a Matroska
global tag (`mkv`) in MKV files, as an iTunes freeform atom
`----:com.apple.iTunes:<mp4>` in MP4 files, and as an `<nfo>` element in .nfo
files, and Undo puts back what the file had before. MediaFlo reads the tags
back when a file is added.

Names are lowercase letters, numbers, and `_` (up to 32 characters), with a
label of up to 40 characters and at most 20 fields. `mkv` is uppercase letters,
numbers, and `_`; `nfo` is lowercase. A field cannot reuse a tag MediaFlo
writes itself, such as `TITLE`, `iTunEXTC`, `plot`, or `uniqueid`, and two
fields cannot share a tag. MediaFlo refuses an adapter with an invalid field
and shows why in Settings → Plugins. Undeclared fields `details` returns are
not written to files.

### The command line

The adapter also runs from `mediaflo-cli match` and `mediaflo-cli watch`,
searched like the built-in sources and chosen with `--source <id>`. There it
has no window and often no display, so:

- Never import Qt or QML, open a window, or ask the user anything; take
  everything from `host`. Raise an exception with a short message instead.
- Read settings from `host.options` and keys from `host.secret(name)`, which
  the plugin window saved. On a server without a keyring `host.secret` returns
  `""`, so say which key is missing rather than failing obscurely.
- Each run is a new process: `host.memory` starts empty, and `host.wait`
  spaces requests only within that run, not against the app or another run.
  Keep caches, download dates, and ban or pause markers in
  `host.data_folder` so scheduled runs follow the provider's limits too.

Test it with `mediaflo-cli match --source <id> --auto --dry-run <folder>`.

## Host events

From MediaFlo 1.19.8, MediaFlo tells a plugin's window what happens, so the
plugin need not poll. Check `transcoder.state.events`; it is `true` when the
window gets them, and `transcoder.state.eventNames` lists the ones this plugin
is sent. Connect to the `hostEvent(name, details)` signal:

```qml
Connections {
    target: transcoder
    function onHostEvent(name, details) {
        if (name === "filesApplied")
            console.log(details.count + " applied, first: " + details.files[0].path)
    }
}
```

- Events reach the window while it is open and while it runs hidden, such as a
  tray plugin's. A plugin whose window has not been opened since MediaFlo
  started is not sent what happened before. A window that is hidden and has
  nothing to do is unloaded (see [Hidden windows are unloaded](#hidden-windows-are-unloaded)),
  and a window with no `onHostEvent` handler is not sent events after that.
- `details` is a map of plain values. Paths are as this computer names them.
  Lists of files are cut at 200 entries; `count` is always the full number.
- Events arrive on a later turn of MediaFlo's event loop, never inside the
  action that caused them, so a handler may call `transcoder` freely. A handler
  that throws is logged by QML and MediaFlo carries on; one plugin's mistake
  does not stop the others from being told.
- To get only some, list them in the manifest's `events`. Without the field a
  plugin is sent every event, including ones added later, so ignore names you
  don't know.
- An event is never sent to the plugin that caused it. Use `transcoder.state`
  and your own signals for what a plugin does itself.

| Event | When | `details` |
| --- | --- | --- |
| `filesAdded` | Files or folders were added to MediaFlo's list, with Add files, a drop, Open with, or the command line. Not for files already in the list. | `count`, `kinds` (`"movie"`, `"tv"`, `"subtitle"`, `"image"`), `paths` (the files added). |
| `filesApplied` | **Apply** finished files in MediaFlo's window. | `count`, `via` (`"window"`), `files`: one map per applied file, below. |
| `automationPass` | An Automation pass ended, or stopped on an error. It carries the files that pass applied, as `filesApplied` does for **Apply**. | `ok`, `manual` (asked for with **Look now**), `dryRun` (true when **Report only, don't apply** is on, so nothing was applied), `error` (text when `ok` is false, or the reason the pass did not run), `applied`, `left`, `failed`, `waiting`, `setAside`, `listed` (counts), `summary` (the sentence MediaFlo shows), `files` (as below). |
| `pluginFinished` | Another plugin finished work: its action ended, its encode queue completed, or it sent files to another plugin. | `id` and `name` of the plugin, `kind` (`"action"`, `"queue"`, or `"sentFiles"`), `ok`, `result` (short text, at most 300 characters). `"action"` also has `action`, its name; `"sentFiles"` has `to`, the receiver's ID, and `paths`. |

Each map in `files` has `path` (where the file is now), `oldPath` (where it was
before), and `kind`: `"movie"`, `"tv"`, `"subtitle"`, or `"image"`. A movie has
`title` and `year`; an episode has `show`, `season`, `episode`, `title`, and
`year` (the show's, when known). When the file is matched, `source` (`"tmdb"`,
`"tvdb"`, or `"tvmaze"`) and `id` say which entry. Only files that were applied
as items of their own are listed, so a subtitle that went with its video is not.

```json
{"count": 1, "via": "window", "files": [
  {"path": "/media/Movies/Dune (2021)/Dune (2021).mkv", "oldPath": "/in/dune.2021.mkv",
   "kind": "movie", "title": "Dune", "year": "2021", "source": "tmdb", "id": "438631"}]}
```

Only passes and applies run by the MediaFlo that has the plugin's window send
events; Automation run from the command line or another MediaFlo does not.
Events are tips, not a log. MediaFlo does not queue them for a window that is
closed or keep them for one that starts later, so read the library or the
files themselves when you need the full picture.

### The library's titles

From MediaFlo 1.19.8, a plugin can ask for MediaFlo's index of the shows and
movies in the save location, the one it keeps for putting new files in the
right folder, without scanning the folders. It costs next to nothing: it is
read from memory, and MediaFlo reads the library again in the background about
once a day and adds each file it applies. Check `transcoder.state.libraryTitles`.

In QML, `transcoder.queryLibrary({offset: 0, limit: 500, kind: "show"})` answers
at once. In an adapter, `host.library_titles(offset=0, limit=500, kind="")`
answers the same way, and reads the library first if MediaFlo has no index of it
yet. All options are optional: `kind` is `"movie"` or `"show"` to keep one
kind, and `limit` is at most 500, so page through a large library with
`offset` until `offset + titles.length >= total`.

```json
{"ready": true, "saveLocation": "/media", "total": 812, "offset": 0, "titles": [
  {"kind": "movie", "title": "Dune", "year": "2021", "folder": "/media/Movies/Dune (2021)", "collection": ""},
  {"kind": "show", "title": "Bluey", "year": "2018", "folder": "/media/TV/Kids/Bluey (2018)", "collection": "Kids"}]}
```

- Titles are sorted by name. `year` is the one in the folder's name, `""`
  when it has none. `collection` is the one of **Settings → Saving files** the
  folder is in, `""` for none. `folder` is the show's folder (not a season's)
  or the movie's.
- `ready` is `false`, with no titles, when there is no save location, it is not
  connected, or the QML call found MediaFlo has no index yet. In that last case
  MediaFlo has started reading in the background: ask again in a few seconds.
- The index lists folders, not files, so it has no file counts or seasons. A
  folder listed may have gone since the last read; check it before relying on it.
- It is the save location only. For the media server's libraries, use
  `host.libraries()`.

## Background work

Work a plugin does on its own, such as a transfer started from its window,
should be declared with `transcoder.setActivity(text)` while it runs and
cleared with `transcoder.setActivity("")` when it is done. The text appears in
the footer, and closing the plugin window only hides it. Quitting MediaFlo
while a plugin is encoding, scanning, sending files, running an upload action,
or has declared activity shows a warning the user must confirm; confirming
stops the work. Check `transcoder.state.canReportActivity` before calling
`setActivity`. Upload adapters report their own threads' work with
`host.activity(text)` instead, which works even when the plugin window was
never opened. Save queued work in `host.data_folder` and pick it up again in
`resume()`, since quitting stops it.

Both take an optional progress, from 0 to 1: `transcoder.setActivity(text,
progress)` and `host.activity(text, progress)`. Put what someone would want to
glance at, such as a transfer speed, in the text, and the progress in the
number. MediaFlo shows the text and a bar in the status line and the progress
on the taskbar. On Windows, the plugin's window has its own taskbar button with
its own progress; on Linux, a plugin added as an app shows it on its own app
entry, where the desktop supports launcher progress. Encodes show their
progress there on their own. The progress argument needs MediaFlo 1.14.2 or
later; leave it out, or pass -1, when the plugin cannot say.

## AutomationFlo

MediaFlo 1.18.4 draws how files move into, through, and out of MediaFlo as a
schematic, **AutomationFlo**: in Settings → Automation & history →
AutomationFlo, in its own window from the **Flow ▾** menu or Ctrl+Shift+F, and
in MediaFlo Remote. Tiles sit in five lanes, *Comes from*, *Plugins*,
*MediaFlo*, *Sends on*, and *Ends up in*, joined by arrows: solid for what
happens on its own, dashed gray for what someone does by hand, dashed blue for
titles and artwork, and orange for something that needs a look.

MediaFlo draws what it knows itself: Automation's watch folders, files added by
hand, the save location's Movies and TV folders, media server artwork, the
upload plugin and its server, metadata plugins, a plugin's watch folder from
`setInputWatch`, and whether a plugin is taking files from others. A plugin
says the rest, what it does and where its own files come from and go, in its
manifest's `"flow"`:

```json
"flow": {
  "does": "Rips discs to MKV files, or backs them up whole", "how": "MakeMKV",
  "inputs": [{"id": "disc", "kind": "drive", "label": "Disc drive", "configure": "drive"}],
  "outputs": [
    {"id": "rips", "kind": "folder", "label": "Rips", "auto": true, "configure": "outputFolder",
     "path": {"setting": "outputFolder", "default": "~/Videos/Spindle"}},
    {"id": "send", "kind": "plugin", "label": "sends rips", "to": {"setting": "sendTo"}, "on": {"setting": "sendTo"}},
    {"id": "add", "kind": "queue", "label": "adds rips", "auto": true,
     "on": {"setting": "addToMediaFlo", "default": false}}
  ]
}
```

- `does` is a short sentence and `how` a word or two, such as the tool it uses,
  shown on the plugin's tile and card.
- Each input or output has an `id`, a `kind`, and a `label` for its arrow or
  tile. Inputs are `folder`, `drive`, `plugin` (with `from`, a plugin ID),
  `manual`, `queue` (files the user adds to the plugin's own queue), or
  `server`. Outputs are `folder`, `beside` (next to each video), `plugin` (with
  `to`), `queue` (MediaFlo's file queue), `server`, or `metadata`.
- `path` is a folder. A folder output that is one of Automation's watch folders
  is drawn as an arrow back to Watch folders rather than a tile of its own.
  Every folder also shows on the plugin's card, where it opens in the file
  manager.
- `auto: true` draws the arrow solid; leave it out for work someone starts.
- `on` says whether the route is in use. A route that is off isn't drawn; the
  plugin's card names it instead, as *Turned off in Spindle: adds rips*.
- `configure` is the setting the route's tile opens to; see below.

Any text, and `on`, may be `{"setting": key, "default": value}`, read from the
plugin's saved settings (`savePluginSettings`), so the schematic is right while
the plugin's window is closed. Add `"is": value` to ask whether the setting is
that value, as Subtext does for its two places to save SRT files:

```json
{"id": "beside", "kind": "beside", "label": "SRT beside each video",
 "on": {"setting": "saveTo", "default": "folder", "is": "beside"}},
{"id": "folder", "kind": "folder", "label": "Subtitles", "path": {"setting": "outputFolder", "default": "~/Videos/Subtext"},
 "on": {"setting": "saveTo", "default": "folder", "is": "folder"}}
```

When the flow depends on something the settings don't hold, such as TME's
output folder, which MediaFlo keeps with its encode defaults, give the whole
flow at run time with `transcoder.setFlow(flow)`, in the same shape. MediaFlo
keeps the last one given for while the window is closed, and it replaces the
manifest's. Check `typeof transcoder.setFlow === "function"` first. It returns
`false` when the flow isn't valid.

Opening a plugin from AutomationFlo opens its settings. MediaFlo sets a
top-level `showSettings` property to `true` when the plugin's root item has
one, and emits `transcoder.configureRequested(key)` with the route's
`configure` key, or `"settings"`, so a plugin can show a page of its own or
scroll to the setting:

```qml
Connections {
    target: transcoder
    ignoreUnknownSignals: true
    function onConfigureRequested(key) { root.showSettings = true; settingsList.show(key) }
}
```

While a plugin works, its tile shows what it is doing and a bar with its
progress, from `transcoder.setActivity(text, progress)` or `host.activity(text,
progress)` (see [Background work](#background-work)), and files move along its
arrows; give a progress where you can (MediaFlo 1.19.0). **Simplify** leaves out
what is turned off, routes with `"on": false` included.

MediaFlo before 1.18.4 ignores `"flow"`, so it is safe to add without raising
the plugin's `mediaflo` version.

## Remote control

MediaFlo 1.17.0 can be seen and controlled from MediaFlo on another of the
user's computers, through **MediaFlo Remote** (see the README). Any plugin's
background work shows there with Pause, Resume, and Stop, as it does in the
footer. A plugin can also offer its queue, a few settings, and its main actions,
so the user can, for example, add files on that computer and start the work
without sitting at it. The other computer draws them with MediaFlo's own
controls; the plugin only describes them.

The user allows it with **Let them control plugins too** in **Settings →
Remote access**, which is on by default. Off, nothing a plugin describes is
shared and nothing is sent to it. A plugin that is not open there can be
started from the other computer: MediaFlo opens its window hidden, which runs
its QML as usual.

Check `transcoder.state.remoteControl` before using it. Describe what to share
in one property and pass it to `transcoder.setRemote(description)` at start
and whenever it changes:

```qml
readonly property var remoteDescription: ({
    summary: qsTr("%1 queued").arg(queue.length),
    items: queue.map(row => ({ id: row.path, title: row.name, detail: row.folder,
                               status: row.status, level: row.level, progress: row.fraction })),
    settings: [
        { key: "preset", type: "choice", label: qsTr("Preset"), value: preset,
          options: presets.map(name => ({ value: name, label: name })) },
        { key: "watch", type: "switch", label: qsTr("Watch folder"), value: watching, enabled: canWatch }
    ],
    actions: [
        { key: "add", label: qsTr("Add videos"), pick: "files", extensions: ["mkv", "mp4"] },
        { key: "start", label: qsTr("Start"), primary: true, enabled: !busy && queue.length > 0 },
        { key: "remove", label: qsTr("Remove"), items: true },
        { key: "clear", label: qsTr("Clear queue"), confirm: qsTr("Remove everything from the queue?") }
    ]
})
onRemoteDescriptionChanged: if (transcoder.state.remoteControl) transcoder.setRemote(remoteDescription)
Component.onCompleted: if (transcoder.state.remoteControl) transcoder.setRemote(remoteDescription)
```

| Part | What it holds |
| --- | --- |
| `summary` | One line about where the plugin is, shown beside its name. |
| `items` | Up to 500 rows, usually the queue: `id` (unique, often the path), `title`, `detail`, `status`, `level` (`good`, `warning`, `bad`, `info`, `remote`, or `muted`), and `progress` from 0 to 1 (leave it out when there is none). |
| `settings` | Up to 40, each with a `key` (letters, digits, `_`, `.`, or `-`), a `type`, a `label`, and optionally a `note` and `enabled: false`. `switch` has a true or false `value`. `choice` has `options`, each `{value, label}`; values are sent back as text. `number` has a whole-number `value`, `minimum`, `maximum`, and `suffix`. `text` has a `value` and a `placeholder`. `folder` (MediaFlo 1.17.5 and later; check `transcoder.state.remoteFolders`) is a folder only the plugin can see, such as on its server: a `value` and a `placeholder`, and `browse: true` to let the user choose it by browsing. While they browse, put what you found in its `listing`, `{path, parent, folders: [{name, path}], more, loading, problem}`. |
| `actions` | Up to 12 buttons, each with a `key`, a `label`, and optionally `note` (its tooltip), `enabled: false`, `primary: true`, and `confirm` (a question the user answers first). `pick: "files"` or `"folder"` lets the user choose files or a folder on the plugin's computer first, with `extensions` limiting the files shown. `items: true` sends the rows the user selected. |

Anything malformed is left out. Share only what is useful from a distance;
passwords and other secrets should never be in the description.

What the user does arrives in `transcoder.state.remoteRequest`, `{serial,
kind, key, value, paths, items}`, with a larger `serial` each time. `kind` is
`"setting"`, with the new `value`; `"action"`, with the chosen `paths` or
selected `items`; or `"browse"`, asking a browsable `folder` setting to list
the folder in `value` (empty for where to start). MediaFlo has already checked it against the description: the
key exists and is enabled, the value is one the setting takes, the paths exist
on this computer, and the items are rows in the list. Do it as if the user had
done it in the window, then answer with `transcoder.remoteDone(serial, ok,
message)`. The message is shown on the other computer; leave it empty to show
MediaFlo's own ("Changed Preset.", or "Sent “Start” to Plugin."):

Handle it from `transcoder`'s `changed` signal, not from a binding on
`transcoder.state` such as `onJobChanged`: what the request changes in
MediaFlo, like a row taken out of the queue, is lost when it is done inside
that binding's own update.

```qml
property int handledRemote: 0
Connections {
    target: transcoder.state.remoteControl ? transcoder : null
    function onChanged() { handleRemote(transcoder.state.remoteRequest) }
}
function handleRemote(request) {
    if (!request || request.serial <= handledRemote)
        return
    handledRemote = request.serial
    if (request.kind === "setting" && request.key === "preset")
        applyPreset(request.value)
    else if (request.key === "add")
        transcoder.queueFiles(request.paths)
    else if (request.key === "start" && !startQueue()) {
        transcoder.remoteDone(request.serial, false, qsTr("Add something to the queue first."))
        return
    }
    transcoder.remoteDone(request.serial, true, "")
}
```

Answer while handling the request, not later, so the other computer hears how
it went. A `"browse"` request is answered as soon as the listing has started:
set the setting's `listing` with `loading: true`, then with the folders, or a
`problem`, once you have them. The other computer asks again until `loading`
is false, and choosing a folder there sends it as a `"setting"` request.

```qml
// In the description's settings, where MediaFlo can browse it (and a text box on older MediaFlo):
transcoder.state.remoteFolders
    ? { key: "folder", type: "folder", label: qsTr("Upload folder"), value: folder, browse: true, listing: remoteListing }
    : { key: "folder", type: "text", label: qsTr("Upload folder"), value: folder }
``` Do not open dialogs in answer to a remote request: nobody may be at
this computer, and the window may be hidden. MediaFlo's own questions, such as
the one `transcoder.clearQueue()` asks, are taken as answered while a remote
request is handled; give the action a `confirm` so the user is asked there
instead.

### Posters and details pages

MediaFlo 1.19.7 and later let a panel show its items as a grid of posters and
open a page for one item. Check `transcoder.state.remoteRich` first; older
MediaFlo ignores everything below. Older MediaFlo Remote windows and phone apps
show a poster panel as the usual list.

Panel keys:

| Key | What it holds |
| --- | --- |
| `layout` | `"list"` (the default) or `"posters"`: items as 2:3 poster tiles instead of rows. Settings and actions are unchanged. |
| `details` | The page of the item the user opened, or `null` or absent when none is. |

Item keys, besides those above:

| Key | What it holds |
| --- | --- |
| `image` | Absolute path to a JPEG or PNG of at most 20 MB inside the plugin's own data folder (`host.data_folder` for its Python). Any other path is dropped. Other computers get an opaque token for it, never the path, and ask MediaFlo for the picture. |
| `badge` | Short text on the tile's corner, at most 24 characters, such as `4K HDR`. |
| `percent` | A whole number from 0 to 100, drawn as a ring: red below 40, orange to 74, yellow to 99, green at 100. |
| `opens` | `true` when the item has a details page. Tapping the tile asks for it. |

`details` is `{id, title, subtitle, image, backdrop, text, badges, sections,
actions}`: `id` is the item it belongs to; `title` and `subtitle` up to 300
characters; `image` is the poster and `backdrop` a wide picture shown faded
behind the top, both paths as for items; `text` is plain text up to 4000
characters; `badges` up to 8 of `{label, level}`; `sections` up to 12 of
`{heading, facts, rows}`, where `facts` (up to 16) are `{label, value, badge,
level}` tiles and `rows` (up to 200) are `{id, title, detail, status, level}`;
`actions` up to 8, in the form of panel actions without `pick`, `extensions`,
and `items`.

When the user opens an item, `remoteRequest` has `kind: "details"`, `value` and
`items[0]` the item's `id`. Build its `details`, call `setRemote` with it, and
answer with `remoteDone` while handling the request. If the user presses one of
the details' actions, the request is the usual `kind: "action"` with `key` the
action's key and `items` the details' `id` (and the `id`s of rows in its
sections, when the other computer sent them). The other computer asks for the
page again afterwards, so build it again from the current state.

```qml
readonly property var remoteDescription: ({
    layout: transcoder.state.remoteRich ? "posters" : "list",
    items: movies.map(m => ({ id: m.id, title: m.title, detail: m.year, image: m.posterPath,
                              badge: m.quality, percent: m.percentComplete, opens: true })),
    actions: [],
    details: openId === "" ? null : {
        id: openId, title: current.title, subtitle: current.summary,
        image: current.posterPath, backdrop: current.backdropPath, text: current.plot,
        badges: [{ label: current.quality, level: "info" }],
        sections: [{ heading: qsTr("Seasons"),
                     rows: current.seasons.map(s => ({ id: s.id, title: s.name, detail: s.episodes,
                                                       status: s.missing, level: "warning" })) }],
        actions: [{ key: "search", label: qsTr("Search for missing"), confirm: qsTr("Search now?") }]
    }
})
// In handleRemote(request):
if (request.kind === "details")
    openId = request.value
```

Only items with `opens: true` can be asked for. The files named by `image` and
`backdrop` must still be there when the other computer asks; if a file
changes, its token changes, and the new one arrives with the next description.

## Translations

A plugin can show in MediaFlo's interface language, chosen in **Settings →
General → Interface language** (MediaFlo 1.19.4 or later). MediaFlo's
languages are English, French (`fr`), Spanish (`es`), and German (`de`); the
last two need MediaFlo 1.19.8 or later. Put a gettext catalog for each
language you ship beside `plugin.json`, such as `locale/fr.po`, `locale/es.po`,
or `locale/de.po`, with the English text as the key, as MediaFlo's own catalog
is. In a language the plugin has no catalog for, it shows in English:

```
msgid "Scan library"
msgstr "Analyser la bibliothèque"

msgid "%n files"
msgid_plural "%n files"
msgstr[0] "%n fichier"
msgstr[1] "%n fichiers"
```

- Every `qsTr("…")` in the plugin's QML files shows translated. For counts,
  write `qsTr("%n files", "", count)` and give the plural forms, as above;
  French uses the first for 0 and 1, and English, Spanish, and German only
  for 1. English shows the text as written, so `qsTr("%n files", "", 1)`
  reads "1 files" unless the plugin ships a `locale/en.po` with the English
  forms (`msgstr[0] "%n file"`, `msgstr[1] "%n files"`); MediaFlo 1.20.3 and
  later read it, and it needs only the plural entries.
- The `does`, `how`, `label`, and `note` text of the manifest's `flow`, and
  its `menu` entries, are looked up in the same catalog.
- A Python adapter translates its own messages with `host.tr(text,
  count=None)`; format them afterwards, as in
  `host.tr("Reading {name}…").format(name=title)`.
- Text the catalog doesn't have stays in English, so a catalog can be added a
  little at a time. A plugin's catalog only answers for its own QML files.
- `theme.language` is MediaFlo's language, (`"en"`, `"fr"`, `"es"`, or
  `"de"`), for a plugin that picks between singular and plural text itself:
  French uses the singular for 0 and 1, the others only for 1.
- MediaFlo reads the language when it starts, so a change applies to plugins
  once MediaFlo is opened again, as it does to MediaFlo.

## Hidden windows are unloaded

Every plugin window keeps its own QML engine in memory, about 12 MB. A window
that is hidden and idle for 10 minutes is closed to free it, and made again,
as new, the next time anything opens it: the header, the launcher, the tray,
another plugin that sends it files, a watch folder with new videos, or a
Remote access `start_plugin`. What must survive belongs in the plugin's saved
settings or its own files, not in QML properties.

MediaFlo never unloads a window that is shown or minimized, or that:

- is busy, has files in its queue, or reports work, such as an encode, a scan,
  a transfer, or `transcoder.setActivity()` text. A plugin that works in the
  background without a window open must report it with `setActivity`;
- belongs to a plugin with background activity (an upload or an adapter's
  work), or is waiting to be replaced by an update;
- has a handler for `hostEvent` (a `Connections` with `onHostEvent`), since
  only a loaded window is sent [host events](#host-events);
- published a Remote access panel with `transcoder.setRemote()`, while Remote
  access shares plugins and another computer has talked to this MediaFlo in
  the last 10 minutes. After that the plugin is unloaded like any other, and
  the other computer's **Start** opens it again.

The `tray` and `app` fields do not keep a window loaded: they keep MediaFlo
running. Metadata sources and adapters run from the plugin's Python and never
needed the window. Set `MEDIAFLO_KEEP_PLUGINS=1` in the environment to turn
unloading off while debugging.

## Plugins as apps

A plugin with `"app": true` (and `"tray": true`) can be used on its own, as an
app, without the MediaFlo window. Courier, which uploads files to a server, is
one example: added as an app, it opens straight to its own window from the app
menu or Start menu. Opening it starts MediaFlo hidden in the
system tray if it is not running, and opens only the plugin's window. Closing
the window leaves MediaFlo in the tray, so background work carries on. A
plugin opened as an app turns on **Keep MediaFlo running in the system tray**
if it is off.

The user adds a plugin to their app launcher (the app menu on Linux, the Start
menu on Windows) in one click:

- MediaFlo offers it the first time the plugin's window opens.
- **Settings → Plugins** has an **Add as app** button beside the plugin, which
  becomes **Remove app** once it is added.
- The plugin can offer its own switch with `transcoder.state.app` and
  `transcoder.setAppLauncher(on)`, for example in its settings.

The entry has the plugin's name and its `logo`, and runs `mediaflo --plugin
<id>`, which anyone can also run from a terminal or a shortcut of their own.
The plugin's window uses its `logo` as its icon. On Windows (MediaFlo 1.14.3 or
later), the window of a plugin with `"app": true` has its own taskbar button,
with the plugin's name and icon, rather than being stacked under MediaFlo's.
MediaFlo gives the window and the Start menu shortcut the same
AppUserModelID, `MediaFlo.Plugin.<id>`, so pinning that button, or pinning the
shortcut, opens the plugin. MediaFlo never changes existing taskbar pins: a pin
made before 1.14.3 opens a second button until the user pins the plugin again.
When MediaFlo starts, it updates the app entries of plugins already added if
the plugin's name or logo, or MediaFlo's location, changed.
Removing the plugin removes its entry. Only one MediaFlo runs at a time: a
second start hands its request to the one already running, which shows its
window or opens the plugin. Adding plugins as apps is not available on macOS
yet.

## The plugin index

**Settings → Plugins → Available plugins** lists the plugins in `plugins.json`,
at the root of MediaFlo's repository. A copy ships in `mediaflo/assets/`, so the
list works offline; when Plugins opens, MediaFlo also reads the newest one from
`https://raw.githubusercontent.com/mjtappert/MediaFlo/main/plugins.json` in the
background, and keeps the built-in copy if that fails. The setup's plugin step
shows the same list.

To have your plugin listed, open a pull request that adds an entry to
`plugins.json` and, for a logo, an SVG at `mediaflo/assets/plugins/<id>.svg`
(the copy in `mediaflo/assets/plugins.json` must match the root one). The plugin
must be on a public GitHub repository with a release users can install. Each
entry is an object in `plugins`:

| Field | Meaning |
| --- | --- |
| `id`, `name` | The plugin's `id` and `name` from `plugin.json`. |
| `repository` | `owner/name`, which **Install** downloads the latest release of. |
| `summary` | One line, up to 160 characters. |
| `description` | A few sentences, shown in the Install button's tooltip. |
| `category` | A word such as `Library`, `Subtitles`, `Metadata`, or `Uploads`. |
| `mediaflo` | The oldest MediaFlo it works with, as in `plugin.json`. Older ones show **Needs MediaFlo** and no Install button. |
| `color` | `#rrggbb`, as in `plugin.json`. |
| `logo` | `mediaflo/assets/plugins/<id>.svg`. |
| `screenshot` | Optional `https` address of a picture; kept for a later release. |
| `i18n` | Optional `{"fr": {"summary": "…", "description": "…"}}`. |

Entries with a missing or invalid field are skipped.

## Compatibility and safety

Plugins should treat optional host features as capabilities: test the
corresponding state flag or method before exposing a control or calling it.

The [plugin API stability page](plugin-api-stability.md) says which parts of the
API are stable, which are still provisional, how a part is deprecated (announced
under **For plugins** in the changelog, kept working for at least three minor
versions and six months, with a warning logged when a plugin uses it), and in
which MediaFlo version each part appeared.

The manifest's `"api"` is the plugin API it is written for; MediaFlo speaks
API 1, and a plugin for a newer API is refused with a message to update
MediaFlo. Features added within API 1 are dated by the manifest's `"mediaflo"`
field, the oldest MediaFlo the plugin works with, which MediaFlo checks when it
installs or loads the plugin. In the window, `transcoder.state.mediafloVersion`
(such as `"1.18.3"`) and `transcoder.state.pluginApi` (MediaFlo 1.18.3 and
later) say what the plugin is running in.
Keep source files unchanged, validate user input, and only publish completed
outputs. Do not silently overwrite an existing destination.

**Plugins are trusted code.** A plugin's QML runs in MediaFlo's window, and its
Python adapters run inside MediaFlo with the user's permissions: they can read
and write the user's files and reach the network. Install only plugins you
trust, from repositories you know.

MediaFlo checks what it downloads: a plugin release's `.zip` file, and
MediaFlo's own updates, must match the SHA-256 GitHub records for the file when
it is uploaded, shown beside each file on the release page. A file that does not
match is removed and refused. This catches a damaged or swapped download; it
cannot vouch for a release its author's account published, so the trust above
still applies. Attach your plugin's `.zip` file to each release, rather than
relying on GitHub's source archive, which has no SHA-256 to check.

## Further reading

- [Plugin authoring reference](plugins/AGENTS.md)
- [Plugin API stability](plugin-api-stability.md)
- [Plugin installation and management in the user guide](user-guide.md)
- [Plugin release workflow](plugins/AGENTS.md#publish-a-release-users-can-install)

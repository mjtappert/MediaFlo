# Developing MediaFlo plugins

MediaFlo plugins add a QML window to the app. They are trusted local code and
run inside MediaFlo; they are not sandboxed. This guide describes the current
plugin API. For detailed authoring rules and edge cases, see the
[plugin authoring reference](plugins/AGENTS.md).

## What a plugin contains

A plugin is a folder with a `plugin.json` manifest and a QML entry file:

```text
example-plugin/
├── plugin.json
├── Example.qml
├── logo.svg
└── destination.py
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
| `menu` | No | Up to four extra entries for the plugin's header button, each `{"id", "text", "icon", "when"}`. `id` is lowercase letters, digits, and dashes; `text` is up to 40 characters; `icon` is an optional shared icon name; `when` is `""` (always) or `"uploadReady"` (while the plugin is the chosen upload target and its `target()` is ready). When an entry shows, the button gets a ▾ and opens a menu with **Open** and the entries. Choosing one opens the plugin's window and sets `transcoder.state.menuRequest` to `{id, serial}`; `serial` grows with each choice. MediaFlo 1.13.4 or later; older versions ignore it. |
| `stage` | No | `"alpha"` or `"beta"` while the plugin is early in development. **Settings → Plugins** shows a small ALPHA or BETA badge beside its name, with a tip saying it is early. Leave it out once the plugin is stable. MediaFlo 1.13.4 or later; older versions ignore it. |
| `tray` | No | `true` when the plugin works in the background. MediaFlo turns on **Keep MediaFlo running in the system tray** when the plugin is installed or updated to a new `version`; the user can turn it off again until the next update. MediaFlo 1.13.4 or later. |

MediaFlo can install plugins from a public GitHub release or a ZIP archive.
Developers can also load a local plugin folder from **Settings → Plugins**.
Installed plugins can be updated, have their update repository changed, and be
removed there. A plugin's logo is optional; without one, the installed list
shows its name and version.

## The QML window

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
- `transcoder.notify(title, message, sound)` to request a desktop notification;
  notifications fall back to the app status line when the desktop has no
  notification-capable system tray.
- `transcoder.state.pluginSettings` and
  `transcoder.savePluginSettings(options)` for plugin-specific persistent
  options.

Plugins may request notifications with a title, message, and optional chime.
Keep notification text short and useful; `title` is limited to 100 characters
and `message` to 500. The chime uses the platform alert sound and may be
unavailable or overridden by desktop settings.

The queue supports removal and reordering through `remove(index)`,
`moveInput(from, to)`, and, on newer hosts, `moveInputs(indices, to)` for moving
selected files together. When `state.addWhileEncoding` is true, files can join
a running batch. `state.scanning` reports when those new files are being read.
On hosts that support it, `canEditInput(index)` reports whether a waiting
file's audio or subtitle track selections can still be changed; changes update
that pending job without affecting the file currently encoding. When
`state.editWhileEncoding` is also true, waiting files can be renamed, numbered
as TV episodes, and given new chapters, and `setWaitingVideo({path: fields})`
changes their video settings. `state.activePath` and `state.queuedPaths` name
the file being encoded and the files waiting, so a plugin can mark each row.

Some newer encoding options are exposed behind state flags. For example,
check `state.audioLanguageOverride` or `state.subtitleLanguageOverride`
before adding their corresponding arguments to `start(...)`. Leave unsupported
arguments out so the same plugin can run on older hosts.

The [plugin authoring reference](plugins/AGENTS.md) has the complete host
surface, option ordering, sample UI patterns, and compatibility details.

## Output destinations

A plugin can optionally own the destination for completed transcodes by
declaring a Python adapter:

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
`query(name, options, host)`:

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
offers `background`, described above, and `activity(text)`. Call
`activity(text)` from any thread with what the plugin is doing in the
background, such as `"Uploading 3 files"`, and with `""` when it is done. While
it is set, the plugin's button shows it is working and quitting MediaFlo asks
first.

In QML, check `transcoder.state.canUpload` before using these features.
`state.uploadSelected` says whether the user picked this plugin as the upload
target, and `state.secretsAvailable` whether a keyring is available.
`transcoder.saveSecret(name, value)` and `transcoder.hasSecret(name)` keep
secrets out of the plugin's settings, and `transcoder.chooseFile(title,
start)` asks for a file such as an SSH key. Never put secrets in options,
status text, or logs.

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

## Compatibility and safety

Plugins should treat optional host features as capabilities: test the
corresponding state flag or method before exposing a control or calling it.
Keep source files unchanged, validate user input, and only publish completed
outputs. Do not silently overwrite an existing destination. Since plugins run
with the user's permissions, install only plugins you trust.

## Further reading

- [Plugin authoring reference](plugins/AGENTS.md)
- [Plugin installation and management in the user guide](user-guide.md)
- [Plugin release workflow](plugins/AGENTS.md#publish-a-release-users-can-install)

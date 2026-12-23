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
| `updates` | No | Public GitHub repository (`owner/name`) for update checks. |
| `destination` | No | Python adapter file that receives verified transcodes when selected in **Settings → Saving files**. |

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
- `transcoder.start(...)` to plan and start a batch.
- `transcoder.pauseEncoding()`, `resumeEncoding()`, and `stopEncoding()` for
  an active batch.
- `transcoder.outputSummary(index, options)` to preview the output plan.
- `transcoder.setWindowSize(name)` to offer small, standard, large, maximized,
  and full-screen sizes when the host supports it.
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

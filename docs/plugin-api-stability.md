# Plugin API stability

This page says which parts of the plugin API a plugin can rely on, which may
still change, how a part is retired, how a plugin finds out what the MediaFlo
it runs in can do, and in which MediaFlo version each part appeared. The API
itself is described in the [plugin guide](plugins.md) and the [plugin authoring
reference](plugins/AGENTS.md); this page only classifies it.

The plugin API is `"api": 1`. MediaFlo 1.20.3 speaks it and refuses a plugin
for a newer one. Everything below is within API 1.

## Tiers

Each part of the API has a tier.

| Tier | What it means |
| --- | --- |
| **Stable** | Shipped in at least three minor versions (such as 1.18, 1.19, and 1.20). Within API 1 it is only ever added to: a name, an argument's place and meaning, a returned shape, and a unit stay as documented. New optional fields, arguments, state values, and events may appear, so a plugin ignores what it does not know. A stable part is retired only through [deprecation](#how-a-part-is-deprecated). |
| **Provisional** | Newer than that. It works and is documented, but MediaFlo may change or remove it in any minor version, with a note under **For plugins** in the changelog. A plugin that uses one checks for it (see [Checking what MediaFlo can do](#checking-what-mediaflo-can-do)) and sets `mediaflo` in its manifest to the version that added it. A provisional part becomes stable once it has shipped unchanged in three minor versions, and the changelog says so. |
| **Internal** | Not documented for plugins, or documented as not to be relied on, such as state values MediaFlo's own windows use. They can change or go at any time, in a patch release too. |

So at MediaFlo 1.20 a part added in 1.18 or earlier is stable, and one added in
1.19 or 1.20 is provisional; the 1.19 ones become stable when 1.21 ships.

What counts as breaking: removing or renaming a part, changing the type or
meaning of a value, no longer accepting something it accepted, requiring
something new (a new required manifest field, say), and raising `api`. Patch
releases (1.20.*x*) never break a stable part, except to fix a security problem
or a bug that makes the documented behaviour impossible; the changelog says
when that happens. A security fix may also remove or limit a part with shorter
notice than the deprecation period below, and says why.

How MediaFlo itself looks or performs, the exact text of its messages, and the
order of events within a turn of its event loop are not part of the API.

## Checking what MediaFlo can do

A plugin that runs on more than one MediaFlo version checks before it uses a
part that is newer than the oldest version it supports.

- **The manifest.** `"api"` is the plugin API the plugin is written for; a
  MediaFlo that speaks an older one says to update MediaFlo instead of loading
  the plugin (MediaFlo 1.18.3 and later; older versions call the manifest
  invalid). `"mediaflo"` is the oldest MediaFlo the plugin works with, such as
  `"1.19.8"`; a MediaFlo older than that refuses to install or update it and
  says which version it needs (MediaFlo 1.14.5 and later; older versions ignore
  the field). Setting it is the simplest check, and it lets the plugin use
  everything up to that version without testing for it.
- **The version.** In the window, `transcoder.state.mediafloVersion` is the
  MediaFlo version, such as `"1.20.2"`, and `transcoder.state.pluginApi` the
  plugin API, `1` (MediaFlo 1.18.3 and later). Compare versions by their
  numbers, not as text: as text, `"1.9.0"` sorts after `"1.19.0"`. Prefer a
  state flag or a method check below when the part has one.
- **State flags.** Most newer parts have a flag in `transcoder.state` that is
  `true` when the part is there, such as `state.events` or
  `state.sampleEncode`. Test it before showing a control or calling the method,
  and treat a missing flag as false: older versions do not have the key.
- **Methods.** `typeof transcoder.queryLibrary === "function"` is true when the
  host has the method. This is the check for a method that has no flag.
- **Adapters.** The `host` an adapter receives is a plain Python object, so
  test for a newer member with `hasattr(host, "library_titles")` or
  `getattr(host, "libraries", None)`. An adapter module's optional functions
  and attributes are looked up by name, so one that an older MediaFlo does not
  know is ignored.
- **Shared controls.** A control newer than the oldest supported MediaFlo can
  be made with `Qt.createQmlObject("import MediaFlo.PluginControls 1.0; SplitPane {}", parent)`
  inside `try`, falling back to the plugin's own.
- **Remote panels and events.** MediaFlo ignores the parts of a remote panel
  description it does not know, and sends a window only the host events it
  knows, so these need no check beyond `state.remoteRich` for posters and
  `state.events` for events.

## How a part is deprecated

1. **Announced.** The changelog of the release that deprecates a part says so
   under **For plugins**: what, why, and what to use instead, with the first
   version it may stop working in. The [list below](#deprecated-now) and the
   plugin guide say so too.
2. **Kept working.** A deprecated part keeps working, unchanged, for at least
   three minor versions after the one that announced it and at least six months
   after that release, whichever is longer. Announced in 1.21.0, it works in
   1.21, 1.22, and 1.23 at least, so 1.24.0 is the earliest that may remove it,
   and only if 1.21.0 is more than six months old by then.
3. **Warned about.** From the announcing release, MediaFlo logs a warning, once
   for each plugin and each part in a run, when a plugin uses a deprecated one:
   "Plugin *id* uses *name*, which is deprecated since MediaFlo *x* and may stop
   working in MediaFlo *y*. Use *z* instead." It appears in the terminal MediaFlo
   was started from. The code is `mediaflo/plugin_deprecation.py`.
4. **Removed.** Only in a minor version, never a patch, and the changelog says
   "Removed" under **For plugins**. A change that cannot be made compatibly
   would raise `api`, and the changelog would say so at least six months before
   MediaFlo stopped loading plugins for API 1.

A provisional part is not deprecated first: it may change or go in any minor
version, with a changelog note.

### Deprecated now

Nothing is deprecated.

| Part | Deprecated in | Works until at least | Use instead |
| --- | --- | --- | --- |

## What is stable

The tables list every documented part with its tier and the MediaFlo version
that added it. A test checks the names against the code, so a part listed here
exists, and a state value MediaFlo adds has to be listed.

### Manifest fields

`plugin.json`. See [What a plugin contains](plugins.md#what-a-plugin-contains).

| Field | Tier | Since | Notes |
| --- | --- | --- | --- |
| `api` | Stable | 1.12.4 | `1` only. |
| `id` | Stable | 1.12.4 | Lowercase letters, digits, and hyphens. |
| `name` | Stable | 1.12.4 | 1 to 24 characters. |
| `entry` | Stable | 1.12.4 | The QML file. |
| `version` | Stable | 1.12.4 | |
| `icon` | Stable | 1.12.5 | |
| `updates` | Stable | 1.12.5 | |
| `logo` | Stable | 1.13.0 | |
| `destination` | Stable | 1.13.0 | A [destination adapter](#adapters). |
| `symbol` | Stable | 1.13.4 | |
| `color` | Stable | 1.13.4 | |
| `menu` | Stable | 1.13.4 | Up to four entries. |
| `stage` | Stable | 1.13.4 | `"alpha"` and `"beta"`; `"rc"` is provisional (1.19.7). |
| `tray` | Stable | 1.13.4 | |
| `upload` | Stable | 1.13.4 | An [upload adapter](#adapters). |
| `metadata` | Stable | 1.14.0 | A [metadata adapter](#adapters). |
| `badge` | Stable | 1.14.1 | |
| `app` | Stable | 1.14.2 | Needs `"tray": true`. |
| `mediaflo` | Stable | 1.14.5 | Older versions ignore it. |
| `worker` | Stable | 1.14.7 | A [worker adapter](#adapters). |
| `receives` | Stable | 1.15.0 | |
| `flow` | Stable | 1.18.4 | What AutomationFlo draws. |
| `window` | Provisional | 1.19.4 | The window's first size. |
| `events` | Provisional | 1.19.8 | The [host events](#host-events) wanted. |

### `transcoder.state`

What a window reads from `transcoder.state`. A flag is `true` when the part it
names is there; a missing key is false. Values may gain keys, so read the ones
you need.

| Name | Tier | Since | What it holds |
| --- | --- | --- | --- |
| `busy` | Stable | 1.12.4 | Something is running in the window. |
| `canPause` | Stable | 1.12.4 | The running batch can be paused. |
| `defaults` | Stable | 1.12.4 | The saved encoding defaults. |
| `encoding` | Stable | 1.12.4 | A batch is encoding. |
| `inputs` | Stable | 1.12.4 | The queue: each row's `path`, `name`, `duration`, `summary`, `video`, `audio`, `subtitleTracks`, `chapters`. |
| `languages` | Stable | 1.12.4 | The audio and subtitle languages to choose from. |
| `output` | Stable | 1.12.4 | The output folder. |
| `paused` | Stable | 1.12.4 | The batch is paused. |
| `pluginVersion` | Stable | 1.12.4 | The plugin's own `version`. |
| `progress` | Stable | 1.12.4 | The batch's progress from 0 to 1, or -1. |
| `status` | Stable | 1.12.4 | The status line's text. |
| `stopping` | Stable | 1.12.4 | A stop was asked for and has not finished. |
| `audioOptions` | Stable | 1.12.5 | The channels and bitrates each audio codec takes. |
| `encodeStats` | Stable | 1.12.5 | Elapsed time, time left, and speed of the file being encoded. |
| `fullScreen` | Stable | 1.12.5 | The window is full screen. |
| `userPresets` | Stable | 1.12.5 | The saved encoding presets. |
| `addWhileEncoding` | Stable | 1.13.0 | Files can join a running batch. |
| `audioLanguageOverride` | Stable | 1.13.0 | `start()` takes a language for audio. |
| `destinationOptions` | Stable | 1.13.0 | The saved options of a destination adapter. |
| `maximized` | Stable | 1.13.0 | The window is maximized. |
| `pluginSettings` | Stable | 1.13.0 | The plugin's own saved settings. |
| `scanning` | Stable | 1.13.0 | New files are being read. |
| `subtitleLanguageOverride` | Stable | 1.13.0 | `start()` takes a language for subtitles. |
| `windowSize` | Stable | 1.13.0 | The window's size preset: `small`, `standard`, `large`, `maximized`, `fullScreen`, or `custom`. |
| `activePath` | Stable | 1.13.1 | The file being encoded. |
| `editWhileEncoding` | Stable | 1.13.1 | Waiting files can be edited while another encodes. |
| `queuedPaths` | Stable | 1.13.1 | The files waiting. |
| `canReportActivity` | Stable | 1.13.4 | `setActivity()` can be used. |
| `canUpload` | Stable | 1.13.4 | The plugin has an upload adapter. |
| `menuRequest` | Stable | 1.13.4 | The header menu entry the user chose: `{id, serial}`. |
| `secretsAvailable` | Stable | 1.13.4 | A system keyring is available. |
| `uploadAction` | Stable | 1.13.4 | The result of the last action: `{name, running, ok, text, progress}`. |
| `uploadSelected` | Stable | 1.13.4 | The user chose this plugin as the upload target. |
| `pictureFilters` | Stable | 1.13.6 | `startEncoding()` takes cropping, filters, sizing, and bitrate options. |
| `canSupplyMetadata` | Stable | 1.14.0 | The plugin has a metadata adapter. |
| `metadataSources` | Stable | 1.14.0 | The metadata sources: `[{id, key, name}]`. |
| `preferredSource` | Stable | 1.14.0 | Whether the plugin's source is the preferred one. |
| `preferredSourceKey` | Stable | 1.14.0 | The key of the preferred source. |
| `uploadTarget` | Stable | 1.14.0 | The chosen destination's ID. |
| `uploadTargets` | Stable | 1.14.0 | An upload adapter can list several destinations. |
| `badge` | Stable | 1.14.1 | The plugin's `badge` text. |
| `inputWatch` | Stable | 1.14.1 | The saved watch folder. |
| `watchedInputs` | Stable | 1.14.1 | What the watch folder took: `{serial, paths, skipped}`. |
| `watchesInputs` | Stable | 1.14.1 | `setInputWatch()` can be used. |
| `app` | Stable | 1.14.2 | `{supported, added}` for the app launcher. |
| `message` | Stable | 1.14.5 | The note `showMessage()` shows. |
| `pluginUpdate` | Stable | 1.14.5 | An update MediaFlo has found for the plugin, or `{}`. |
| `canRunActions` | Stable | 1.14.7 | The plugin has a worker or an upload adapter. |
| `subtitleSettings` | Stable | 1.14.8 | MediaFlo's subtitle settings. |
| `subtitlePictures` | Stable | 1.14.9 | `fixSubtitles()` takes pictures. |
| `acceptsFiles` | Stable | 1.15.0 | The user lets other plugins send this plugin files. |
| `pluginsIsolated` | Stable | 1.15.0 | Plugins are kept from sending each other files. |
| `receivedFiles` | Stable | 1.15.0 | The files another plugin sent: `{serial, from, fromName, paths, details}`. |
| `receivesFiles` | Stable | 1.15.0 | The plugin's manifest has `receives`. |
| `canOpenPlugins` | Stable | 1.16.0 | `openPlugin()` can be used. |
| `sidecars` | Stable | 1.16.0 | `addSidecars()` can be used. |
| `pluginOptions` | Stable | 1.16.1 | Presets and defaults keep a `plugin_options` map. |
| `subtitleMatchAudio` | Stable | 1.16.1 | The `subtitle_match_audio` option is understood. |
| `queueMemory` | Stable | 1.16.2 | `saveQueue()` and `restoreQueue()` can be used. |
| `remoteControl` | Stable | 1.17.0 | The plugin can describe a panel for MediaFlo Remote. |
| `remoteRequest` | Stable | 1.17.0 | What the user did there: `{serial, kind, key, value, paths, items}`. |
| `remoteFolders` | Stable | 1.17.5 | A remote `folder` setting can be browsed. |
| `mediafloVersion` | Stable | 1.18.3 | The MediaFlo version, such as `"1.20.2"`. |
| `pluginApi` | Stable | 1.18.3 | The plugin API MediaFlo speaks, `1`. |
| `backends` | Provisional | 1.19.2 | The encoders this computer can use. |
| `existingOutputs` | Provisional | 1.19.2 | `startEncoding()` takes `existingOutputs`. |
| `lastOutput` | Provisional | 1.19.2 | `{source, path, bytes, sourceBytes}` after each file is verified. Not there until the first one is. |
| `presetUpdate` | Provisional | 1.19.2 | `updateUserPreset()` can be used. |
| `sample` | Provisional | 1.19.2 | The sample encode's progress and result. |
| `sampleEncode` | Provisional | 1.19.2 | `encodeSample()` can be used. |
| `remoteRich` | Provisional | 1.19.7 | A remote panel can show posters and details pages. |
| `eventNames` | Provisional | 1.19.8 | The events this plugin is sent. |
| `events` | Provisional | 1.19.8 | The window is sent host events. |
| `libraryTitles` | Provisional | 1.19.8 | `queryLibrary()` can be used. |

Not for plugins (internal; they can change or go in any release): `activityProgress`, `autoDeinterlace`, `canSendFiles`, `defaultsNotice`, `destinationName`, `hostWords`, `pluginActivity`, `pluginName`, `pluginRepository`, `presetNotice`, `previewStatus`, `statusLevel`, `videoLevels`.

### Host methods

What a window calls on `transcoder`. Arguments and results are in the [plugin
guide](plugins.md#the-qml-window) and the [authoring reference](plugins/AGENTS.md).
Methods that are not documented are not listed.

| Method | Tier | Since | What it does |
| --- | --- | --- | --- |
| `pickFiles` | Stable | 1.12.4 | Choose videos to add to the queue. |
| `pickFolder` | Stable | 1.12.4 | Choose a folder of videos to add. |
| `chooseOutput` | Stable | 1.12.4 | Choose the output folder. |
| `remove` | Stable | 1.12.4 | Take a row out of the queue. |
| `clearQueue` | Stable | 1.12.4 | Ask, then empty the queue. |
| `start` | Stable | 1.12.4 | Plan and start a batch. |
| `pauseEncoding` | Stable | 1.12.4 | Pause the batch. |
| `resumeEncoding` | Stable | 1.12.4 | Carry on. |
| `stopEncoding` | Stable | 1.12.4 | Stop it. |
| `outputSummary` | Stable | 1.12.5 | Preview the output plan. |
| `setWindowSize` | Stable | 1.13.0 | Offer the size presets. |
| `moveInput` | Stable | 1.13.0 | Move one queue row. |
| `moveInputs` | Stable | 1.13.0 | Move several. |
| `canEditInput` | Stable | 1.13.0 | Whether a waiting file's tracks can still be changed. |
| `savePluginSettings` | Stable | 1.13.0 | Save the plugin's own settings. |
| `saveDestinationOptions` | Stable | 1.13.0 | Save a destination adapter's options. |
| `notify` | Stable | 1.13.0 | A desktop notification. |
| `setWaitingVideo` | Stable | 1.13.1 | Change waiting files' video settings. |
| `saveSecret` | Stable | 1.13.4 | Keep a secret in the system keyring. |
| `hasSecret` | Stable | 1.13.4 | Whether one is kept. |
| `chooseFile` | Stable | 1.13.4 | Ask for a file. |
| `defaultFolder` | Stable | 1.13.4 | MediaFlo's default folder. |
| `automationFolder` | Stable | 1.13.4 | The first folder Automation watches. |
| `addFiles` | Stable | 1.13.4 | Add files to the main window's list. |
| `runUploadAction` | Stable | 1.13.4 | Run an upload adapter's action. |
| `queryUpload` | Stable | 1.13.4 | Ask an upload adapter's `query()`. |
| `cancelUploadAction` | Stable | 1.13.4 | Stop the action. |
| `setActivity` | Stable | 1.13.4 | Say what the plugin is doing in the background. |
| `startEncoding` | Stable | 1.13.6 | Start a batch from one map of options. |
| `setPreferredSource` | Stable | 1.14.0 | Make the plugin's metadata source the preferred one. |
| `setInputWatch` | Stable | 1.14.1 | Give the plugin a watch folder. |
| `chooseFolder` | Stable | 1.14.1 | Ask for a folder. |
| `badgeFiles` | Stable | 1.14.1 | Badge files the plugin made. |
| `setAppLauncher` | Stable | 1.14.2 | Add or remove the plugin's app entry. |
| `queueFiles` | Stable | 1.14.5 | Queue dropped files. |
| `localPaths` | Stable | 1.14.5 | Turn dropped URLs into paths on this computer. |
| `showMessage` | Stable | 1.14.5 | A short note at the bottom of the window. |
| `windowGeometry` | Stable | 1.14.5 | The window's size and the screen's. |
| `resizeWindow` | Stable | 1.14.5 | Set an exact size. |
| `setMinimumWindowSize` | Stable | 1.14.5 | Keep the window at least this big. |
| `runAction` | Stable | 1.14.7 | Run a worker adapter's action. |
| `queryAction` | Stable | 1.14.7 | Ask its `query()`. |
| `cancelAction` | Stable | 1.14.7 | Stop the action. |
| `fixSubtitles` | Stable | 1.14.7 | Open Clean up subtitles for SRT files. |
| `sendFiles` | Stable | 1.15.0 | Send files, and from 1.16.0 details, to another plugin. |
| `receivers` | Stable | 1.15.0 | The plugins that can be sent files. |
| `setAcceptsFiles` | Stable | 1.15.0 | Let other plugins send this one files. |
| `addSidecars` | Stable | 1.16.0 | Put subtitles beside an encode. |
| `openPlugin` | Stable | 1.16.0 | Open another plugin's window. |
| `hasPlugin` | Stable | 1.16.1 | Whether another plugin is installed and on. |
| `subtitlesMatchingAudio` | Stable | 1.16.1 | The subtitle tracks that follow the audio. |
| `saveQueue` | Stable | 1.16.2 | Keep the queue between sessions. |
| `restoreQueue` | Stable | 1.16.2 | Bring it back. |
| `forgetQueue` | Stable | 1.16.2 | Delete it. |
| `setRemote` | Stable | 1.17.0 | Describe the plugin's panel for MediaFlo Remote. |
| `remoteDone` | Stable | 1.17.0 | Answer a request from MediaFlo Remote. |
| `setFlow` | Stable | 1.18.4 | Describe the plugin's part of AutomationFlo. |
| `encodeSample` | Provisional | 1.19.2 | Encode up to 30 seconds to try the settings. |
| `updateUserPreset` | Provisional | 1.19.2 | Save options over a saved preset. |
| `queryLibrary` | Provisional | 1.19.8 | MediaFlo's index of the shows and movies in the save location. |
| `hostEvent` | Provisional | 1.19.8 | A signal: `hostEvent(name, details)`. |

### Adapters

Python files a manifest names. MediaFlo looks each function and attribute up by
name and ignores ones it does not know.

| Adapter | Tier | Since | Functions and attributes |
| --- | --- | --- | --- |
| Destination | Stable | 1.13.0 | `transfer(file_path, filename, options, report, cancelled)` |
| Upload | Stable | 1.13.4 | `upload(files, options, host)`, `target(options)`, `action(name, options, host)`, `resume(options, host)`, `query(name, options, host)`; `targets(options)` since 1.14.0 |
| Worker | Stable | 1.14.7 | `action(name, options, host)`, `query(name, options, host)`, `resume(options, host)` |
| Metadata source | Stable | 1.14.0 | `client(host)`, `ATTRIBUTION`, `NAME`, `KINDS`, `SITE`, `LOGO`, `LOGO_DARK`, `title_url`, `FIELDS`, `UNIQUE_ID`, `SOURCES` |

The `host` object an upload, worker, or metadata adapter receives:

| Member | Tier | Since | What it is |
| --- | --- | --- | --- |
| `report` | Stable | 1.13.0 | `report(status, fraction=None, speed="")`. |
| `ask` | Stable | 1.13.4 | A question, such as a one-time code. |
| `choose` | Stable | 1.13.4 | A question with choices. |
| `secret` | Stable | 1.13.4 | A secret from the system keyring. |
| `activity` | Stable | 1.13.4 | Background activity text and progress. |
| `interactive` | Stable | 1.13.4 | False for unattended runs. |
| `data_folder` | Stable | 1.13.4 | The plugin's own folder. |
| `background` | Stable | 1.13.4 | Whether MediaFlo keeps running after the call. |
| `memory` | Stable | 1.13.4 | A dict kept while MediaFlo runs. |
| `tool` | Stable | 1.14.7 | The path of FFmpeg or FFprobe. |
| `subtitle_settings` | Stable | 1.14.8 | MediaFlo's subtitle settings. |
| `subtitle_kind` | Stable | 1.14.8 | Whether a subtitle is CC/SDH or forced. |
| `subtitle_suffix` | Stable | 1.14.8 | A subtitle's name ending. |
| `libraries` | Provisional | 1.19.4 | The media server's libraries. |
| `tr` | Provisional | 1.19.4 | Text in the plugin's catalog. |
| `library_titles` | Provisional | 1.19.8 | The shows and movies in the save location. |

### Host events

`hostEvent(name, details)`, from MediaFlo 1.19.8: see [Host
events](plugins.md#host-events). The events and their details are provisional.

| Event | Tier | Since |
| --- | --- | --- |
| `filesAdded` | Provisional | 1.19.8 |
| `filesApplied` | Provisional | 1.19.8 |
| `automationPass` | Provisional | 1.19.8 |
| `pluginFinished` | Provisional | 1.19.8 |

### The library's titles

`transcoder.queryLibrary({offset, limit, kind})` and
`host.library_titles(offset, limit, kind)`, with `state.libraryTitles`, are
provisional since 1.19.8. See [The library's titles](plugins.md#the-librarys-titles).

### Remote panel protocol

What a plugin gives `transcoder.setRemote(description)` and gets back in
`state.remoteRequest`, for MediaFlo Remote: see [Remote
control](plugins.md#remote-control).

| Part | Tier | Since |
| --- | --- | --- |
| `summary`, `items`, `settings`, and `actions`; setting types `switch`, `choice`, `number`, and `text`; requests `setting` and `action`; `remoteDone(serial, ok, message)` | Stable | 1.17.0 |
| Setting type `folder` and the `browse` request | Stable | 1.17.5 |
| `layout: "posters"`, items' `image`, `badge`, `percent`, and `opens`, and the `details` request | Provisional | 1.19.7 |

### Shared QML components

`import MediaFlo.PluginControls 1.0`: see [Shared
controls](plugins.md#shared-controls). The properties each documents have its
tier; a property added later says which version added it in the guide.

| Component | Tier | Since |
| --- | --- | --- |
| `MediaProgressBar` | Stable | 1.12.4 |
| `MediaScrollBar` | Stable | 1.12.4 |
| `FastWheel` | Stable | 1.12.4 |
| `ActionButton` | Stable | 1.14.5 |
| `FormTextField` | Stable | 1.14.5 |
| `FormSelect` | Stable | 1.14.5 |
| `FormSwitch` | Stable | 1.14.5 |
| `Card` | Stable | 1.14.5 |
| `Labeled` | Stable | 1.14.5 |
| `Hint` | Stable | 1.14.5 |
| `Glyph` | Stable | 1.14.5 |
| `StatusDot` | Stable | 1.14.5 |
| `StatusPill` | Stable | 1.14.5 |
| `EmptyState` | Stable | 1.14.5 |
| `HistoryList` | Stable | 1.14.5 |
| `SplitPane` | Stable | 1.14.5 |
| `AboutButton` | Stable | 1.14.5 |
| `TabStrip` | Stable | 1.15.6 |

The `theme` and `icons` objects are stable: the status colour names `good`,
`warning`, `bad`, `info`, `remote`, and `muted` (1.14.5), and the theme colours
the guide names. `theme.sizeUnits` and `theme.sizeText(bytes)` are provisional
(1.19.4). Plugin translations (`locale/*.po`) are provisional: French from
1.19.4, Spanish and German from 1.19.8.

## Version history

What each MediaFlo version added to the plugin API, from the changelog and the
code. Versions that added nothing are left out. A part's tier is in the tables
above.

| MediaFlo | Added |
| --- | --- |
| 1.12.4 | Plugins and API 1: the manifest's `api`, `id`, `name`, `entry`, and `version`; the `transcoder` host with the queue and encoding state, `start`, pause, resume, stop, and the file and folder pickers; the progress bar, scroll bar, and fast wheel controls. |
| 1.12.5 | Manifest `icon` and `updates`; `userPresets`, `outputSummary`, `audioOptions`, `encodeStats`, `fullScreen`. |
| 1.13.0 | Manifest `logo` and `destination`; destination adapters (`transfer`) and `destinationOptions`; `pluginSettings` and `savePluginSettings`; `notify`; window size presets (`setWindowSize`, `windowSize`, `maximized`); `moveInput` and `moveInputs`; `canEditInput`; `addWhileEncoding`, `audioLanguageOverride`, `subtitleLanguageOverride`, `scanning`. |
| 1.13.1 | `activePath`, `queuedPaths`, `editWhileEncoding`, `setWaitingVideo`. |
| 1.13.4 | Upload adapters and the `host` object (`ask`, `choose`, `secret`, `activity`, `interactive`, `data_folder`, `background`); `runUploadAction`, `queryUpload`, `cancelUploadAction`; secrets (`saveSecret`, `hasSecret`) and `chooseFile`; `defaultFolder`, `automationFolder`, `addFiles`; `setActivity`; manifest `symbol`, `color`, `menu`, `stage`, and `tray`. |
| 1.13.6 | `startEncoding` and `pictureFilters`. |
| 1.14.0 | Metadata adapters (`client`, `ATTRIBUTION`, `SOURCES`, `FIELDS`), `metadataSources`, `preferredSource`, `setPreferredSource`; several upload destinations (`targets`, `uploadTargets`, `uploadTarget`). |
| 1.14.1 | Manifest `badge` and `badgeFiles`; `setInputWatch` with `inputWatch` and `watchedInputs`; `chooseFolder`. |
| 1.14.2 | Manifest `app`, `setAppLauncher`, and `state.app`; a progress for `activity`. |
| 1.14.5 | Manifest `mediaflo`; the shared controls (`MediaFlo.PluginControls`); `queueFiles` and `localPaths`; `showMessage`; `windowGeometry`, `resizeWindow`, `setMinimumWindowSize`; one set of status colour names. |
| 1.14.6 | `EmptyState` drop targets. |
| 1.14.7 | Worker adapters, `runAction`, `queryAction`, `cancelAction`, `canRunActions`; `fixSubtitles`; `host.tool`. |
| 1.14.8 | `subtitleSettings`; `host.subtitle_settings`, `subtitle_kind`, `subtitle_suffix`. |
| 1.14.9 | Pictures for `fixSubtitles` (`subtitlePictures`). |
| 1.15.0 | Manifest `receives`; `sendFiles`, `receivers`, `setAcceptsFiles`; `acceptsFiles`, `receivesFiles`, `receivedFiles`, `pluginsIsolated`. |
| 1.15.5 | `ActionButton` follows the user's Button labels setting. |
| 1.15.6 | `TabStrip`. |
| 1.16.0 | `addSidecars`; `openPlugin` and `canOpenPlugins`; details with `sendFiles`. |
| 1.16.1 | `hasPlugin`; `pluginOptions`; `subtitleMatchAudio` and `subtitlesMatchingAudio`; `sendFiles` with details alone. |
| 1.16.2 | `saveQueue`, `restoreQueue`, `forgetQueue`, `queueMemory`. |
| 1.17.0 | Remote panels: `setRemote`, `remoteDone`, `remoteControl`, `remoteRequest`. |
| 1.17.5 | The remote `folder` setting and `remoteFolders`. |
| 1.18.3 | `mediafloVersion` and `pluginApi`; a plugin for a newer API is refused with a message to update; `query()` runs on a worker thread. |
| 1.18.4 | Manifest `flow` and `setFlow` for AutomationFlo. |
| 1.19.2 | Provisional: `backends`, `existingOutputs`, `encodeSample` with `sampleEncode` and `sample`, `updateUserPreset` with `presetUpdate`, `lastOutput`; `outputSummary` adds `exists` and `estimate`. |
| 1.19.4 | Provisional: manifest `window`; `host.libraries()`; plugin translations; `theme.sizeUnits` and `theme.sizeText`. |
| 1.19.5 | `sqlite3` in the Windows, macOS, and Linux builds. |
| 1.19.7 | Provisional: posters and details pages in remote panels (`remoteRich`); manifest stage `"rc"`. |
| 1.19.8 | Provisional: host events (`events`, `eventNames`, `hostEvent`, manifest `events`); the library's titles (`libraryTitles`, `queryLibrary`, `host.library_titles`); Spanish and German plugin catalogs. |
| 1.20.2 | A plugin can rely on PySide6's Essentials modules only; a hidden plugin window is unloaded after 10 minutes idle, and `MEDIAFLO_KEEP_PLUGINS=1` turns that off. |
| 1.20.3 | `locale/en.po` gives a plugin's English plural forms; this page and its deprecation rule. |

## Keeping this page true

`tests/test_plugin_api_stability.py` checks this page against the code: every
manifest field MediaFlo reads is listed, and every listed one is read; every
state value the window sets is listed, and every flag or method listed is
there; the events and shared controls match the code; the adapter functions and
`host` members exist; the tier of each part follows the rule above for the
current MediaFlo version; and the list of deprecated parts matches
`plugin_deprecation.DEPRECATED`. When MediaFlo ships a new minor version, the
test says which provisional parts have become stable.

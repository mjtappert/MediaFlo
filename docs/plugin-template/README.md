# Plugin template

A small working MediaFlo plugin to copy. It has a window with MediaFlo's shared controls (`AboutButton`, `Card`,
`ActionButton`, `StatusPill`, `Hint`), a Python worker adapter that the window calls, and a French catalog.

| File | What it is |
| --- | --- |
| `plugin.json` | The manifest. Change `id`, `name`, `entry`, and add `updates` once it has a repository. |
| `MyPlugin.qml` | The window. It follows MediaFlo's theme and Button labels setting. |
| `worker.py` | Optional Python adapter. Delete it, and `worker` in the manifest, if the window is all you need. |
| `logo.svg` | Shown in Settings → Plugins. Replace it with your own. |
| `locale/fr.po` | Translations, with the English text as the key. Add other languages the same way, or remove the folder. |

## Make your own

1. Copy this folder and rename it, such as `my-plugin`.
2. In `plugin.json`, set a unique lowercase `id`, your `name` (up to 24 characters), `entry` (rename `MyPlugin.qml` to match), and
   `color`. Set `mediaflo` to the oldest MediaFlo your plugin works with.
3. Edit the QML. Every user-visible string goes through `qsTr()`, and colors come from `theme`.

## Run it in MediaFlo

1. Open **Settings → Plugins**, turn on **Use plugins**, and under **Install a plugin → From a folder** choose the folder (the plugin folder itself, or a
   folder holding several plugins) in **Plugin folder**.
2. Save. The plugin's button appears at the top of the window, or under **Plugins ▾**.
3. After editing, reopen the plugin window, or save Settings again, to load the changes.

## Release it

1. Put the plugin on a public GitHub repository and set `"updates": "owner/name"` in `plugin.json`.
2. Raise `version`, tag a release such as `v0.1.0`, and attach a `.zip` of the plugin folder to it. The archive holds one
   `plugin.json`, at its top or inside one folder.
3. Anyone can then install it from **Settings → Plugins → Install a plugin** by entering `owner/name`.
4. To have it listed in MediaFlo's **Available plugins**, open a pull request that adds an entry to `plugins.json`
   (see [The plugin index](../plugins.md#the-plugin-index)).

See [docs/plugins.md](../plugins.md) for the whole plugin API.

from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import inspect
import unittest.mock
import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import __version__, plugin_deprecation, plugin_destination, plugin_events, plugin_metadata, plugin_upload, plugins
from mediaflo.plugin_deprecation import DEPRECATED, Deprecation, warn_deprecated
from mediaflo.plugins import Plugin
from mediaflo.transcode import PLUGIN_CONTROLS, TranscoderDialog

DOCS = Path(__file__).resolve().parents[1] / "docs"
PAGE = (DOCS / "plugin-api-stability.md").read_text(encoding="utf-8")
CURRENT = tuple(int(part) for part in __version__.split(".")[:3])
# State values the window sets only once there is something to say, so they are not in it at first.
LATER = {"lastOutput"}


def section(heading):
    """The lines of the page under a heading, up to the next heading of its level or above."""
    level = len(heading) - len(heading.lstrip("#"))
    lines, found = [], False
    for line in PAGE.splitlines():
        if found and re.match(rf"^#{{1,{level}}} ", line):
            break
        if line.strip() == heading:
            found = True
        elif found:
            lines.append(line)
    assert found, heading
    return lines


def rows(heading, *, after=None):
    """The rows of the first table under a heading (or the one after `after` appears), as lists of cells."""
    lines = section(heading)
    if after:
        lines = lines[next(index for index, line in enumerate(lines) if after in line):]
    first = next(index for index, line in enumerate(lines) if line.startswith("|"))
    table = []
    for line in lines[first:]:
        if not line.startswith("|"):
            break
        table.append(line)
    return [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in table[2:]]


def name_of(cell):
    return cell.strip("`")


def version_of(text):
    return tuple(int(part) for part in text.split("."))


class Host:
    """One real plugin window, made once, to read the state it starts with."""
    dialog = None
    folder = None

    @classmethod
    def state(cls):
        if cls.dialog is None:
            cls.app = QApplication.instance() or QApplication([])
            cls.folder = tempfile.TemporaryDirectory()
            entry = Path(cls.folder.name) / "Example.qml"
            entry.write_text("import QtQuick\nItem {}\n", encoding="utf-8")
            cls.dialog = TranscoderDialog(Plugin("Example", entry, "example"),
                                          QSettings(str(Path(cls.folder.name) / "test.ini"), QSettings.Format.IniFormat))
        return cls.dialog


def tearDownModule():
    if Host.dialog is not None:
        Host.dialog.close_for_shutdown()
        Host.dialog.deleteLater()
        Host.folder.cleanup()


class StabilityPageTests(unittest.TestCase):
    def test_every_manifest_field_mediaflo_reads_is_listed_and_every_listed_one_is_read(self):
        source = inspect.getsource(plugins)
        read = set(re.findall(r'manifest(?:\.get\(|\[)"(\w+)"', source)) | set(re.findall(r'adapter_path\(root, manifest, "(\w+)"', source))
        listed = {name_of(row[0]) for row in rows("### Manifest fields")}
        self.assertEqual(listed, read)
        guide = (DOCS / "plugins.md").read_text(encoding="utf-8")
        self.assertEqual([field for field in listed if f"| `{field}` |" not in guide and field != "flow"], [])

    def test_every_value_the_window_sets_is_listed_and_every_stable_flag_is_in_it(self):
        state = Host.state().state
        table = rows("### `transcoder.state`")
        listed = {name_of(row[0]): row for row in table}
        internal = set(re.findall(r"`(\w+)`", next(line for line in section("### `transcoder.state`") if line.startswith("Not for plugins"))))
        self.assertEqual(sorted(set(state) - set(listed) - internal), [], "a state value is not on the stability page")
        self.assertEqual(sorted(internal & set(listed)), [])
        self.assertEqual(sorted(internal - set(state)), [], "an internal value is not in the window's state")
        stable = [name for name, row in listed.items() if row[1] == "Stable"]
        self.assertGreater(len(stable), 40)
        self.assertEqual(sorted(name for name in stable if name not in state), [], "a state value documented as stable is not in the window's state")
        provisional = [name for name, row in listed.items() if row[1] == "Provisional" and name not in LATER]
        self.assertEqual(sorted(name for name in provisional if name not in state), [])
        for name in LATER:
            self.assertIn(name, listed)
            self.assertNotIn(name, stable)

    def test_the_state_the_guides_name_is_state_the_window_has(self):
        state = set(Host.state().state) | LATER
        mentioned = set()
        for path in (DOCS / "plugins.md", DOCS / "plugins" / "AGENTS.md", DOCS / "plugin-template" / "README.md"):
            mentioned |= set(re.findall(r"\bstate\.([A-Za-z]\w*)", path.read_text(encoding="utf-8")))
        # Keys of what a state value holds, or of a value that is not the window's.
        parts = {"count", "serial"}
        self.assertEqual(sorted(name for name in mentioned - state - parts if not name.startswith(("job", "inputs"))), [])

    def test_every_listed_host_method_is_on_the_window(self):
        window = Host.state()
        for row in rows("### Host methods"):
            name = name_of(row[0])
            self.assertTrue(hasattr(window, name), f"transcoder.{name} is documented as {row[1]} but the window has no {name}")
            if name != "hostEvent":
                self.assertTrue(callable(getattr(window, name)), name)

    def test_the_events_are_the_ones_mediaflo_sends(self):
        self.assertEqual([name_of(row[0]) for row in rows("### Host events")], list(plugin_events.EVENT_NAMES))

    def test_the_shared_components_are_the_ones_plugins_can_import(self):
        listed = [name_of(row[0]) for row in rows("### Shared QML components")]
        self.assertEqual(sorted(listed), sorted(path.rsplit("/", 1)[-1] for path in PLUGIN_CONTROLS))

    def test_the_adapter_functions_and_host_members_exist(self):
        sources = "\n".join(inspect.getsource(module) for module in (plugin_upload, plugin_destination, plugin_metadata))
        for row in rows("### Adapters"):
            for name in re.findall(r"`(\w+)\(|`([A-Z_]+)`", row[3]):
                name = next(part for part in name if part)
                self.assertTrue(re.search(rf'["\']{name}["\']|\b{name}\b', sources), f"{row[0]} adapter: {name}")
        host = inspect.getsource(plugin_upload.UploadHost)
        members = [name_of(row[0]) for row in rows("### Adapters", after="The `host` object")]
        self.assertGreater(len(members), 10)
        for name in members:
            self.assertTrue(hasattr(plugin_upload.UploadHost, name) or f"self.{name} =" in host or f"self._{name}" in host, name)

    def test_each_tier_follows_the_rule_for_this_version(self):
        """Stable once a part has shipped in three minor versions; before that, provisional."""
        tables = [("### Manifest fields", 3), ("### `transcoder.state`", 3), ("### Host methods", 3), ("### Adapters", 3),
                  ("### Host events", 3), ("### Shared QML components", 3)]
        wrong = []
        for heading, _ in tables:
            for row in rows(heading) + (rows(heading, after="The `host` object") if heading == "### Adapters" else []):
                tier, since = row[1], row[2]
                self.assertIn(tier, ("Stable", "Provisional"), (heading, row))
                self.assertLessEqual(version_of(since), CURRENT, (heading, row))
                shipped = CURRENT[1] - version_of(since)[1] + 1 if version_of(since)[0] == CURRENT[0] else 99
                if (tier == "Stable") != (shipped >= 3):
                    wrong.append(f"{name_of(row[0])} (since {since}) is {tier}; it has shipped in {shipped} minor versions")
        self.assertEqual(wrong, [], "Promote provisional parts that have shipped in three minor versions, in docs/plugin-api-stability.md")

    def test_the_version_history_runs_in_order_up_to_this_version(self):
        versions = [version_of(row[0]) for row in rows("## Version history")]
        self.assertEqual(versions, sorted(set(versions)))
        self.assertLessEqual(versions[-1], CURRENT)
        self.assertEqual(versions[0], (1, 12, 4))

    def test_the_policy_says_what_the_guides_and_the_code_say(self):
        self.assertIn("at least\n   three minor versions", PAGE)
        self.assertIn("at least six months", PAGE)
        self.assertIn("**For plugins**", PAGE)
        for path in (DOCS / "plugins.md", DOCS / "plugins" / "AGENTS.md"):
            self.assertIn("plugin-api-stability.md", path.read_text(encoding="utf-8"), path.name)
        self.assertIn("plugin_deprecation.py", PAGE)

    def test_the_deprecated_parts_listed_are_the_ones_in_the_code(self):
        listed = {name_of(row[0]): row for row in rows("### Deprecated now") if row[0]}
        self.assertEqual(set(listed), set(DEPRECATED))
        for name, row in listed.items():
            self.assertEqual((row[1], row[2], row[3]), (DEPRECATED[name].announced, DEPRECATED[name].removal, DEPRECATED[name].replacement))
        self.assertEqual("Nothing is deprecated." in PAGE, not DEPRECATED)


class DeprecationWarningTests(unittest.TestCase):
    def setUp(self):
        plugin_deprecation._warned.clear()
        self.addCleanup(plugin_deprecation._warned.clear)

    def test_a_deprecated_part_warns_once_for_each_plugin(self):
        entry = Deprecation("1.21.0", "1.24.0", "transcoder.newThing()")
        with unittest.mock.patch.dict(DEPRECATED, {"transcoder.oldThing()": entry}):
            with self.assertLogs("mediaflo.plugins", "WARNING") as logged:
                self.assertTrue(warn_deprecated("example", "transcoder.oldThing()"))
                self.assertFalse(warn_deprecated("example", "transcoder.oldThing()"))
                self.assertTrue(warn_deprecated("other", "transcoder.oldThing()"))
            self.assertEqual(len(logged.records), 2)
            self.assertEqual(logged.records[0].getMessage(),
                             "Plugin example uses transcoder.oldThing(), which is deprecated since MediaFlo 1.21.0 and may stop working in "
                             "MediaFlo 1.24.0. Use transcoder.newThing() instead.")

    def test_a_part_that_is_not_deprecated_does_not_warn(self):
        with self.assertNoLogs("mediaflo.plugins", "WARNING"):
            self.assertFalse(warn_deprecated("example", "transcoder.start"))


if __name__ == "__main__":
    unittest.main()

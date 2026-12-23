import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediaflo import plugin_badges
from mediaflo.plugins import load_plugin


class PluginBadgeTests(unittest.TestCase):
    def test_marked_files_keep_their_badge_when_apply_moves_them(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            records = folder / "badges.json"
            made, moved = folder / "title_t00.mp4", folder / "Movie (2020).mp4"
            made.touch()
            self.assertEqual(plugin_badges.mark([str(made), str(folder / "missing.mp4"), "relative.mp4"], "tme", records), 1)
            made.rename(moved)
            plugin_badges.moved(made, moved, records)
            self.assertEqual(plugin_badges.load(records), {plugin_badges.key(moved): "tme"})
            moved.unlink()
            plugin_badges.mark([], "tme", records)
            plugin_badges.save(plugin_badges.load(records), records)
            self.assertEqual(plugin_badges.load(records), {})

    def test_apply_carries_the_badge_to_the_new_name(self):
        from mediaflo.core import Item, finish_apply

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            records = folder / "badges.json"
            source, target = folder / "title_t00.mp4", folder / "Movie (2020).mp4"
            source.touch()
            plugin_badges.mark([str(source)], "tme", records)
            source.rename(target)
            item = Item(source, filename=target.name, media={})
            with patch("mediaflo.plugin_badges.store_file", return_value=records):
                try:
                    finish_apply(item, type("Plan", (), {"target": target})(), type("Staged", (), {"warnings": []})())
                except Exception:  # Only the rename record matters here, not the rest of finishing an apply.
                    pass
            self.assertEqual(plugin_badges.load(records), {plugin_badges.key(target): "tme"})

    def test_manifest_badge_is_short_text(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Main.qml").write_text("import QtQuick\nItem {}\n")
            manifest = {"api": 1, "id": "encoder", "name": "Encoder", "entry": "Main.qml"}
            (root / "plugin.json").write_text(json.dumps({**manifest, "badge": " ENC "}))
            self.assertEqual(load_plugin(root).badge, "ENC")
            (root / "plugin.json").write_text(json.dumps({**manifest, "badge": "A much too long badge"}))
            with self.assertRaises(ValueError):
                load_plugin(root)


if __name__ == "__main__":
    unittest.main()

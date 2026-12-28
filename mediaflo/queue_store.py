"""Saves the file list between sessions, so matches and edits are not lost when MediaFlo closes."""

import hashlib
import json
import os
from pathlib import Path

from .core import guess, read_existing


SAVED_FIELDS = ("kind", "query", "season", "episode", "filename", "labels", "media", "subtitle_overrides", "companions", "values", "proposed", "locks", "tmdb_artwork_type",
                "custom_artwork_type", "custom_artwork_source", "artwork_choice", "lock_artwork", "tmdb_id", "selected",
                "matched", "match_signature", "match_confidence", "match_score", "match_reasons", "match_source", "episode_order", "episode_order_name", "collection", "status")
ARTWORK_FIELDS = ("tmdb_artwork", "custom_artwork")


class QueueStore:
    def __init__(self, root):
        self.root = Path(root)
        self.file = self.root / "queue.json"
        self.artwork_dir = self.root / "artwork"

    def save(self, items):
        """Save the items in list order. Artwork is stored once per image, named by its content."""
        self.artwork_dir.mkdir(parents=True, exist_ok=True)
        entries, kept = [], set()
        for item in items:
            entry = {"path": str(item.path)}
            for name in SAVED_FIELDS:
                value = getattr(item, name)
                entry[name] = sorted(value) if isinstance(value, set) else list(value) if isinstance(value, tuple) else value
            for name in ARTWORK_FIELDS:
                data = getattr(item, name)
                entry[name] = self._stash(data) if data else ""
                kept.add(entry[name])
            entries.append(entry)
        temp = self.file.with_name("queue.json.tmp")
        temp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, self.file)
        for path in self.artwork_dir.glob("*.bin"):
            if path.name not in kept:
                path.unlink(missing_ok=True)

    def _stash(self, data):
        name = hashlib.sha256(data).hexdigest() + ".bin"
        path = self.artwork_dir / name
        if not path.exists():
            path.write_bytes(data)
        return name

    def load(self):
        """Return (items, missing): the restored items, and the saved paths that are gone or can no longer be read."""
        try:
            entries = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return [], []
        items, missing = [], []
        for entry in entries if isinstance(entries, list) else []:
            path = Path(entry.get("path", ""))
            if not path.is_file():
                missing.append(str(path))
                continue
            item = guess(path)
            try:
                read_existing(item)
            except Exception:
                missing.append(str(path))
                continue
            for name in SAVED_FIELDS:
                if name in entry:
                    setattr(item, name, entry[name])
            item.locks = set(item.locks)
            item.labels = tuple(item.labels)
            item.match_signature = tuple(item.match_signature) if item.match_signature else None
            item.match_reasons = tuple(tuple(reason) for reason in item.match_reasons or ())
            for name in ARTWORK_FIELDS:
                stored = self.artwork_dir / entry[name] if entry.get(name) else None
                setattr(item, name, stored.read_bytes() if stored and stored.is_file() else None)
            items.append(item)
        return items, missing

    def clear(self):
        self.file.unlink(missing_ok=True)
        for path in self.artwork_dir.glob("*.bin") if self.artwork_dir.is_dir() else []:
            path.unlink(missing_ok=True)

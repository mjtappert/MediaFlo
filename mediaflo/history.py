"""Keeps a record of applied changes so they can be undone."""

import json
import os
import uuid
from datetime import datetime
from pathlib import Path

from mutagen.mp4 import MP4Cover

from .core import FIELDS
from .i18n import tr
from .fileops import move_file
from .inplace import write_tags_safely


KEEP = 10
NUMERIC_ATOMS = {"tvsn", "tves"}


class History:
    def __init__(self, root):
        self.root = Path(root)
        self.file = self.root / "history.json"
        self.artwork_dir = self.root / "artwork"

    def batches(self):
        if not self.file.exists():
            return []
        return json.loads(self.file.read_text(encoding="utf-8"))

    def _save(self, batches):
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.file.with_name("history.json.tmp")
        temp.write_text(json.dumps(batches, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, self.file)

    def record(self, description, undo_logs):
        """Save one batch. `undo_logs` holds each applied item's undo_log."""
        if not undo_logs:
            return None
        self.artwork_dir.mkdir(parents=True, exist_ok=True)
        entries = []
        for log in undo_logs:
            artwork_file = ""
            if log.get("had_artwork") and log.get("artwork"):
                artwork_file = self._stash(log["artwork"])
            replaced = [{"path": old["path"], "data_file": self._stash(old["data"])} for old in log.get("replaced", [])]
            entries.append({"original": log["original"], "current": log["current"], "renames": log["renames"],
                            "created": log["created"], "replaced": replaced, "tags": log["tags"],
                            "had_artwork": bool(log.get("had_artwork")), "artwork_file": artwork_file})
        batches = self.batches()
        batch = {"id": uuid.uuid4().hex, "time": datetime.now().isoformat(timespec="seconds"),
                 "description": description, "entries": entries}
        batches.append(batch)
        for old in batches[:-KEEP]:
            for entry in old["entries"]:
                self._discard_files(entry)
        self._save(batches[-KEEP:])
        return batch["id"]

    def _stash(self, data):
        path = self.artwork_dir / f"{uuid.uuid4().hex}.bin"
        path.write_bytes(data)
        return str(path)

    @staticmethod
    def _discard_files(entry):
        for path in [entry.get("artwork_file"), *(old["data_file"] for old in entry.get("replaced", []))]:
            if path:
                Path(path).unlink(missing_ok=True)

    def blockers(self, batch_id):
        """Newer batches that touched the same files. Undo them first."""
        batches = self.batches()
        index = [batch["id"] for batch in batches].index(batch_id)
        paths = batch_paths(batches[index])
        return [batch for batch in batches[index + 1:] if batch_paths(batch) & paths]

    def undo(self, batch_id):
        """Undo one batch. Returns (description, problems)."""
        batches = self.batches()
        batch = batches.pop([batch["id"] for batch in batches].index(batch_id))
        problems = []
        for entry in reversed(batch["entries"]):
            problems.extend(undo_entry(entry, self.root.parent / "recovery"))
        for entry in batch["entries"]:
            self._discard_files(entry)
        self._save(batches)
        return batch["description"], problems


def batch_paths(batch):
    """Every path a batch touched, before or after its change."""
    paths = set()
    for entry in batch["entries"]:
        paths.update([entry["original"], entry["current"], *entry["created"], *(old["path"] for old in entry["replaced"])])
        paths.update(path for pair in entry["renames"] for path in pair)
    return paths


def undo_entry(entry, backup_folder=None):
    problems = []
    for path in entry["created"]:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError as error:
            problems.append(tr("Could not remove {v0}: {v1}").format(v0=Path(path).name, v1=error))
    for old in entry.get("replaced", []):
        try:
            Path(old["path"]).write_bytes(Path(old["data_file"]).read_bytes())
        except OSError as error:
            problems.append(tr("Could not restore {v0}: {v1}").format(v0=Path(old["path"]).name, v1=error))
    current = Path(entry["current"])
    if current.exists() and entry["tags"] is not None:
        try:
            restore_tags(current, entry, backup_folder)
        except Exception as error:
            problems.append(tr("Could not restore the tags of {v0}: {v1}").format(v0=current.name, v1=error))
    for old, new in reversed(entry["renames"]):
        new_path, old_path = Path(new), Path(old)
        if new_path.exists() and not old_path.exists():
            try:
                move_file(new_path, old_path)
            except OSError as error:
                problems.append(tr("Could not rename {v0} back: {v1}").format(v0=new_path.name, v1=error))
        else:
            problems.append(tr("Could not rename {v0} back: the original name is taken or the file is missing.").format(v0=new_path.name))
    return problems


def restore_tags(path, entry, backup_folder=None):
    """Put back the tags and artwork the file had before. Written in place when that is safe."""
    if Path(path).suffix.lower() == ".mkv":
        from .mkv import restore_mkv

        artwork = Path(entry["artwork_file"]).read_bytes() if entry.get("artwork_file") and Path(entry["artwork_file"]).exists() else None
        restore_mkv(path, entry["tags"], bool(entry.get("had_artwork")), artwork)
        return

    def change(tags):
        for name, (_, atom) in FIELDS.items():
            if name in entry["tags"]:
                value = entry["tags"][name]
                tags.tags[atom] = [int(value) if atom in NUMERIC_ATOMS else value]
            else:
                tags.tags.pop(atom, None)
        if entry.get("had_artwork") and entry.get("artwork_file") and Path(entry["artwork_file"]).exists():
            data = Path(entry["artwork_file"]).read_bytes()
            image_type = MP4Cover.FORMAT_PNG if data.startswith(b"\x89PNG") else MP4Cover.FORMAT_JPEG
            tags.tags["covr"] = [MP4Cover(data, imageformat=image_type)]
        else:
            tags.tags.pop("covr", None)

    write_tags_safely(path, change, backup_folder)

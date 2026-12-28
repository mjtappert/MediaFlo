"""Keeps a record of applied changes so they can be undone."""

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from mutagen.mp4 import MP4Cover, MP4FreeForm

from . import custom_fields
from .core import FIELDS, RATING_ATOM, VIEWER_SCORE_ATOM, rating_tag
from .credits import MOVIE_INFO_ATOM, MOVIE_INFO_FIELDS
from .i18n import tr
from .fileops import move_all, move_file
from .inplace import write_tags_safely


NUMERIC_ATOMS = {"tvsn", "tves"}
# The kinds of limit Undo can keep changes by, each with its default: days, changes, or megabytes.
UNDO_LIMITS = {"days": 30, "count": 100, "size": 1024}


@dataclass(frozen=True)
class Retention:
    """How long Undo keeps changes: for `value` days ("days"), the `value` most recent changes ("count"), or the most
    recent changes that fit in `value` MB ("size"). The most recent change is always kept."""
    kind: str = "days"
    value: int = 30


class History:
    def __init__(self, root, retention=Retention(), keep_fast_start=True):
        self.root = Path(root)
        # Undoing keeps MP4s fast start, as Settings → Saving files → Keep MP4s fast start says.
        self.keep_fast_start = keep_fast_start
        self.file = self.root / "history.json"
        self.artwork_dir = self.root / "artwork"
        self.retention = retention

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
                            "created": log["created"], "replaced": replaced, "deleted": log.get("deleted", []), "tags": log["tags"],
                            "had_artwork": bool(log.get("had_artwork")), "artwork_file": artwork_file,
                            "tracks": {str(index): fields for index, fields in (log.get("tracks") or {}).items()},
                            "track_order": list(log.get("track_order") or [])})
            if log.get("together"):
                entries[-1]["together"] = True
            if log.get("labels"):
                entries[-1]["labels"] = log["labels"]
            if log.get("outside_queue"):
                entries[-1]["outside_queue"] = True
            if log.get("created_folders"):
                entries[-1]["created_folders"] = log["created_folders"]
            if log.get("uploaded"):
                entries[-1]["uploaded"] = log["uploaded"]
        batches = self.batches()
        batch = {"id": uuid.uuid4().hex, "time": datetime.now().isoformat(timespec="seconds"),
                 "description": description, "entries": entries}
        batches.append(batch)
        self._save(self._drop_old(batches))
        return batch["id"]

    def kept(self, batches, retention=None, now=None):
        """The batches `retention` (this history's own by default) keeps, oldest first."""
        retention = retention or self.retention
        if retention.kind == "count":
            return batches[-max(retention.value, 1):]
        if retention.kind == "size":
            kept, total = [], 0
            for batch in reversed(batches):
                total += batch_size(batch)
                if kept and total > retention.value * 1024 * 1024:
                    break
                kept.append(batch)
            return kept[::-1]
        cutoff = (now or datetime.now()) - timedelta(days=retention.value)
        return [batch for batch in batches if batch_time(batch) >= cutoff] or batches[-1:]

    def _drop_old(self, batches):
        kept = self.kept(batches)
        ids = {batch["id"] for batch in kept}
        for old in batches:
            if old["id"] not in ids:
                for entry in old["entries"]:
                    self._discard_files(entry)
        return kept

    def would_drop(self, retention):
        """How many changes `retention` would remove now."""
        batches = self.batches()
        return len(batches) - len(self.kept(batches, retention))

    def prune(self):
        """Remove the changes this history's retention no longer keeps. Returns how many were removed."""
        batches = self.batches()
        kept = self._drop_old(batches)
        if len(kept) != len(batches):
            self._save(kept)
        return len(batches) - len(kept)

    def storage(self):
        """(changes, bytes) the history keeps now, its record and the artwork it would put back."""
        batches = self.batches()
        return len(batches), sum(map(batch_size, batches))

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
            problems.extend(undo_entry(entry, self.root.parent / "recovery", self.keep_fast_start))
        # Folders a batch rename made are removed once every file is back, if nothing else is in them.
        made = [folder for entry in batch["entries"] for folder in entry.get("created_folders", [])]
        for folder in sorted(set(made), key=lambda path: len(Path(path).parts), reverse=True):
            try:
                Path(folder).rmdir()
            except OSError:
                pass
        for entry in batch["entries"]:
            self._discard_files(entry)
        self._save(batches)
        return batch["description"], problems


def batch_time(batch):
    try:
        return datetime.fromisoformat(batch["time"])
    except (KeyError, TypeError, ValueError):
        # A change whose time cannot be read is kept, as if it were made now.
        return datetime.now()


def batch_size(batch):
    """The space one change takes: its record and the artwork files it keeps."""
    size = len(json.dumps(batch, ensure_ascii=False).encode("utf-8"))
    for entry in batch["entries"]:
        for path in [entry.get("artwork_file"), *(old.get("data_file") for old in entry.get("replaced", []))]:
            try:
                size += Path(path).stat().st_size if path else 0
            except OSError:
                pass
    return size


def blocked_by(batches):
    """{batch id: the newest later batch that changed some of the same files}. Such a change is undone first."""
    newest, blocked = {}, {}
    for batch in reversed(batches):
        paths = batch_paths(batch)
        later = [newest[path] for path in paths if path in newest]
        if later:
            blocked[batch["id"]] = max(later, key=lambda other: other["time"])
        for path in paths:
            newest.setdefault(path, batch)
    return blocked


def undo_steps(entry):
    """What undoing one file's change does, in the order it happens, as (text, problem) pairs; `problem` is True for
    a step that cannot be done as things are now."""
    steps = [(tr("Delete {v0}, which this change created").format(v0=Path(path).name), False) for path in entry.get("created", [])]
    steps += [(tr("Put back the earlier {v0}").format(v0=Path(old["path"]).name), False) for old in entry.get("replaced", [])]
    if entry.get("tags") is not None:
        custom = custom_fields.from_snapshot(entry["tags"].get("custom_fields"))
        values = [f"{tr(FIELDS[name][0])}: {value}" for name, value in entry["tags"].items() if name in FIELDS]
        values += [f"{custom[name].label}: {value}" for name, value in entry["tags"].items() if name in custom]
        steps.append((tr("Put back its earlier tags: {v0}").format(v0="; ".join(values)) if values else tr("Clear the tags this change wrote"), False))
        steps.append((tr("Put back its earlier cover art") if entry.get("had_artwork") else tr("Remove its cover art, as it had none before"), False))
    if entry.get("tracks"):
        steps.append((tr("Put back the earlier languages, flags, and names of its audio and subtitle tracks"), False))
    if entry.get("track_order"):
        steps.append((tr("Put back the earlier order of its tracks"), False))
    # Files renamed together, as in a swap, are put back together: a name one of them gets back is free once that one moves.
    moving = {os.path.normcase(os.path.abspath(new)) for _, new in entry["renames"]} if entry.get("together") else set()
    for old, new in reversed(entry.get("renames", [])):
        old_path, new_path = Path(old), Path(new)
        if new_path.parent == old_path.parent:
            text = tr("Rename {v0} back to {v1}").format(v0=new_path.name, v1=old_path.name)
        else:
            text = tr("Move {v0} back to {v1}").format(v0=new_path.name, v1=old_path.parent)
        if not new_path.exists():
            steps.append((text + " — " + tr("it is no longer there, so this cannot be done"), True))
        elif old_path.exists() and os.path.normcase(os.path.abspath(old_path)) not in moving:
            steps.append((text + " — " + tr("that name is taken now, so this cannot be done"), True))
        else:
            steps.append((text, False))
    steps += [(tr("Remove the folder {v0} this change made, if it is empty").format(v0=Path(path).name), False) for path in entry.get("created_folders", [])]
    # Files this change replaced were deleted for good, so Undo says it cannot bring them back.
    steps += [(tr("The earlier {v0} that this change replaced was deleted permanently and cannot be put back").format(v0=Path(path).name), True)
              for path in entry.get("deleted", [])]
    if entry.get("uploaded"):
        steps.append((tr("The copies uploaded to {v0} stay there; Undo changes only the files on this computer").format(v0=entry["uploaded"]), True))
    return steps or [(tr("Nothing to put back"), False)]


def batch_paths(batch):
    """Every path a batch touched, before or after its change."""
    paths = set()
    for entry in batch["entries"]:
        paths.update([entry["original"], entry["current"], *entry["created"], *(old["path"] for old in entry["replaced"])])
        paths.update(path for pair in entry["renames"] for path in pair)
    return paths


def undo_entry(entry, backup_folder=None, keep_fast_start=True):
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
            restore_tags(current, entry, backup_folder, keep_fast_start)
        except Exception as error:
            problems.append(tr("Could not restore the tags of {v0}: {v1}").format(v0=current.name, v1=error))
    if current.exists() and entry.get("tracks"):
        from .audio_tracks import edit_tracks
        try:
            edit_tracks(current, {int(index): fields for index, fields in entry["tracks"].items()})
        except Exception as error:
            problems.append(tr("Could not put back the tracks of {v0}: {v1}").format(v0=current.name, v1=error))
    if current.exists() and entry.get("track_order"):
        from .audio_tracks import reorder_mkv_tracks
        try:
            reorder_mkv_tracks(current, entry["track_order"])
        except Exception as error:
            problems.append(tr("Could not put back the track order of {v0}: {v1}").format(v0=current.name, v1=error))
    if entry.get("together") and entry["renames"]:
        try:
            move_all([(new, old) for old, new in reversed(entry["renames"])])
        except OSError as error:
            problems.append(tr("Could not rename the files back: {v0}").format(v0=error))
        return problems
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


def restore_tags(path, entry, backup_folder=None, keep_fast_start=True):
    """Put back the tags and artwork the file had before. Written in place when that is safe."""
    if Path(path).suffix.lower() == ".mkv":
        from .mkv import restore_mkv

        artwork = Path(entry["artwork_file"]).read_bytes() if entry.get("artwork_file") and Path(entry["artwork_file"]).exists() else None
        locks = () if entry["tags"].get("credits_snapshot") else (*MOVIE_INFO_FIELDS, "viewer_score")
        restore_mkv(path, entry["tags"], bool(entry.get("had_artwork")), artwork, locks=locks,
                    custom=custom_fields.from_snapshot(entry["tags"].get("custom_fields")), base=entry["tags"].get("raw_tags"))
        return

    def change(tags):
        for name, (_, atom) in FIELDS.items():
            if atom == MOVIE_INFO_ATOM:
                continue
            if name in entry["tags"]:
                value = entry["tags"][name]
                if atom == RATING_ATOM:
                    raw = entry["tags"].get("content_rating_tag")
                    tags.tags[atom] = [MP4FreeForm(raw.encode() if raw else rating_tag(value, "US", "movie"))]
                elif atom == VIEWER_SCORE_ATOM:
                    tags.tags[atom] = [MP4FreeForm(value.encode("utf-8"))]
                else:
                    tags.tags[atom] = [int(value) if atom in NUMERIC_ATOMS else value]
            elif atom != VIEWER_SCORE_ATOM or "movie_info_tag" in entry["tags"]:
                tags.tags.pop(atom, None)
        for name, field in custom_fields.from_snapshot(entry["tags"].get("custom_fields")).items():
            if entry["tags"].get(name):
                tags.tags[field.mp4_atom] = [MP4FreeForm(entry["tags"][name].encode("utf-8"))]
            else:
                tags.tags.pop(field.mp4_atom, None)
        if "movie_info_tag" in entry["tags"]:
            previous = entry["tags"]["movie_info_tag"]
            if previous:
                tags.tags[MOVIE_INFO_ATOM] = [MP4FreeForm(bytes.fromhex(value), dataformat=kind) for value, kind in previous]
            else:
                tags.tags.pop(MOVIE_INFO_ATOM, None)
        if entry.get("had_artwork") and entry.get("artwork_file") and Path(entry["artwork_file"]).exists():
            data = Path(entry["artwork_file"]).read_bytes()
            image_type = MP4Cover.FORMAT_PNG if data.startswith(b"\x89PNG") else MP4Cover.FORMAT_JPEG
            tags.tags["covr"] = [MP4Cover(data, imageformat=image_type)]
        else:
            tags.tags.pop("covr", None)

    write_tags_safely(path, change, backup_folder, keep_fast_start)

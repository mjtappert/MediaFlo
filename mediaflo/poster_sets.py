"""Reading downloaded poster sets and applying them as one undoable change."""

import os
import re
import tempfile
import uuid
import zipfile
from pathlib import Path

from PySide6.QtGui import QPixmap

from .i18n import tr
from .posters import POSTER_SUFFIXES

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_SET_IMAGES = 100
MAX_SET_BYTES = 200 * 1024 * 1024
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


def image_data(data):
    """Validate an image and return its bytes and output type."""
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(tr("Artwork exceeds the 20 MB limit."))
    image_type = "jpeg" if data.startswith(b"\xff\xd8\xff") else "png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ""
    if not image_type or not QPixmap().loadFromData(data):
        raise ValueError(tr("Choose a valid JPEG or PNG image."))
    return data, image_type


def season_from_filename(filename):
    """A season number stated unambiguously as 'Season 1' or 'S01' in a poster filename, or None."""
    matches = re.findall(r"(?<![A-Za-z0-9])(?:season[\s._-]*|s)(\d{1,3})(?!\d)", Path(filename).stem, re.IGNORECASE)
    seasons = set(map(int, matches))
    return seasons.pop() if len(seasons) == 1 else None


def read_poster_set(paths):
    """Read selected JPEG/PNG files and ZIP images without extracting archive paths."""
    images = []
    total_bytes = 0

    def add(name, data):
        nonlocal total_bytes
        data, image_type = image_data(data)
        total_bytes += len(data)
        if total_bytes > MAX_SET_BYTES:
            raise ValueError(tr("The selected poster set is larger than 200 MB."))
        images.append({"name": name, "data": data, "type": image_type, "season": season_from_filename(name)})
        if len(images) > MAX_SET_IMAGES:
            raise ValueError(tr("The selected poster set contains more than 100 images."))

    for selected in map(Path, paths):
        if selected.suffix.lower() != ".zip":
            try:
                with selected.open("rb") as image:
                    data = image.read(MAX_IMAGE_BYTES + 1)
                add(selected.name, data)
            except OSError as error:
                raise OSError(tr("Could not read {v0}: {v1}").format(v0=selected.name, v1=error)) from error
            continue
        try:
            with zipfile.ZipFile(selected) as archive:
                for info in archive.infolist():
                    member = Path(info.filename)
                    if info.is_dir() or member.suffix.lower() not in IMAGE_SUFFIXES:
                        continue
                    if "__MACOSX" in member.parts or member.name.startswith("._"):
                        continue
                    if info.file_size > MAX_IMAGE_BYTES:
                        raise ValueError(tr("{v0} in {v1} exceeds the 20 MB image limit.").format(
                            v0=member.name, v1=selected.name))
                    if total_bytes + info.file_size > MAX_SET_BYTES:
                        raise ValueError(tr("The selected poster set is larger than 200 MB."))
                    with archive.open(info) as image:
                        data = image.read(MAX_IMAGE_BYTES + 1)
                    if len(data) != info.file_size:
                        raise ValueError(tr("Could not read {v0} from {v1}.").format(v0=member.name, v1=selected.name))
                    add(f"{selected.name} · {info.filename}", data)
        except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError) as error:
            raise ValueError(tr("Could not read poster archive {v0}: {v1}").format(v0=selected.name, v1=error)) from error
    if not images:
        raise ValueError(tr("No JPEG or PNG images were found in the selected files."))
    return images


def poster_files(folder, stem):
    """The existing poster images with this stem. Errors are surfaced to the caller."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    wanted = {f"{stem}{suffix}".casefold() for suffix in POSTER_SUFFIXES}
    try:
        matches = sorted(path for path in folder.iterdir() if path.name.casefold() in wanted and path.is_file())
    except OSError:
        raise
    if any(path.is_symlink() for path in matches):
        raise ValueError(tr("MediaFlo will not replace a symbolic link: {v0}").format(
            v0=next(path for path in matches if path.is_symlink())))
    return matches


def write_poster_set(assignments, history, remove_alternates=False):
    """Write all (folder, stem, image bytes, type) assignments, recording one undoable batch."""
    if not assignments:
        raise ValueError(tr("Choose at least one poster to apply."))

    prepared = []
    claimed = set()
    committed = []
    try:
        for folder, stem, data, image_type in assignments:
            folder = Path(folder)
            target = folder / f"{stem}.{'png' if image_type == 'png' else 'jpg'}"
            key = os.path.normcase(str(target.resolve()))
            if key in claimed:
                raise ValueError(tr("Two posters are assigned to the same destination: {v0}").format(v0=target))
            claimed.add(key)
            if not folder.exists():
                folder.mkdir(parents=True, exist_ok=True)
            existing = poster_files(folder, stem)
            backups = {path: path.read_bytes() for path in existing
                       if path == target or remove_alternates}
            temp = folder / f".mediaflo-poster-{uuid.uuid4().hex}.tmp"
            with temp.open("xb") as output:
                output.write(data)
            prepared.append({"folder": folder, "target": target, "temp": temp, "existing": existing,
                             "backups": backups})

        logs = []
        for entry in prepared:
            os.replace(entry["temp"], entry["target"])
            committed.append(entry)
            for old in entry["existing"]:
                if old != entry["target"] and remove_alternates:
                    old.unlink()
            logs.append({
                "original": str(entry["target"]), "current": str(entry["target"]), "renames": [],
                "created": [] if entry["target"] in entry["backups"] else [str(entry["target"])],
                "replaced": [{"path": str(path), "data": data} for path, data in entry["backups"].items()],
                "deleted": [], "tags": None, "had_artwork": False, "artwork": None,
            })
        batch_id = history.record(tr("Imported poster set"), logs)
        return batch_id, len(logs)
    except (OSError, ValueError) as error:
        rollback_errors = []
        for entry in reversed(committed):
            try:
                if entry["target"] not in entry["backups"]:
                    entry["target"].unlink(missing_ok=True)
                for path, data in entry["backups"].items():
                    path.write_bytes(data)
                for old in entry["existing"]:
                    if old != entry["target"] and remove_alternates and old not in entry["backups"]:
                        old.unlink(missing_ok=True)
            except OSError as rollback_error:
                rollback_errors.append(str(rollback_error))
        for entry in prepared:
            entry["temp"].unlink(missing_ok=True)
        if rollback_errors:
            raise OSError(tr("{v0}. Some files could not be restored: {v1}").format(
                v0=error, v1="; ".join(rollback_errors))) from error
        raise


def poster_set_key(item):
    """The show or movie a poster set belongs to."""
    return (item.match_source or "tmdb", item.tmdb_id, item.kind)


def poster_set_place(item, layout, names, target, file_named=False):
    """(folder, stem) for a poster set's target ("show", "movie", or "season:N") given `item`'s path once applied, or
    None when it has no safe place. With `file_named`, a movie's poster takes the movie's own file name, labels and all."""
    from .artwork import art_place

    if target == "show" and item.kind == "tv":
        return art_place(item, layout, "show", names)
    if target == "movie" and item.kind == "movie":
        if file_named:
            return Path(item.path).parent, Path(item.path).stem
        return art_place(item, layout, "movie_poster", names)
    if target.startswith("season:") and item.kind == "tv":
        try:
            season = int(target.partition(":")[2])
        except ValueError:
            return None
        return art_place(item, layout, "season", names, season=season)
    return None


def replace_poster(folder, stem, data, image_type, remove_alternates=False):
    """Write one poster over any with the same name, removing ones with another extension when asked. Returns
    (created paths, replaced [{"path", "data"}]) for undo."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{stem}.{'png' if image_type == 'png' else 'jpg'}"
    existing = poster_files(folder, stem)
    removing = [path for path in existing if path == target or remove_alternates]
    replaced = [{"path": str(path), "data": path.read_bytes()} for path in removing]
    temp = folder / f".mediaflo-poster-{uuid.uuid4().hex}.tmp"
    try:
        with temp.open("xb") as output:
            output.write(data)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    for path in removing:
        if path != target:
            path.unlink()
    return ([] if target in existing else [str(target)]), replaced


def write_queued_poster_sets(applied, layout, queued):
    """Write the poster sets saved to go with their videos, once for each show or movie among the files just applied,
    named for where those files went. What is written is added to the undo log of the file that took it. Returns
    (the keys of the sets written, {id(item): warnings})."""
    written, warnings = [], {}
    for item in applied:
        key = poster_set_key(item)
        entry = queued.get(key)
        if entry is None or key in written:
            continue
        written.append(key)
        claimed = set()
        for target, data, image_type in entry["images"]:
            try:
                place = poster_set_place(item, layout, entry["names"], target, entry["file_named"])
                if place is None:
                    raise ValueError(tr("MediaFlo could not tell which folder it goes in."))
                folder, stem = place
                destination = os.path.normcase(str(Path(folder) / stem).casefold())
                if destination in claimed:
                    raise ValueError(tr("Two posters are assigned to the same destination: {v0}").format(v0=Path(folder) / stem))
                claimed.add(destination)
                created, replaced = replace_poster(folder, stem, data, image_type, entry["remove_alternates"])
                item.undo_log.setdefault("created", []).extend(created)
                item.undo_log.setdefault("replaced", []).extend(replaced)
            except (OSError, ValueError) as error:
                warnings.setdefault(id(item), []).append(
                    tr("A poster from the poster set could not be saved: {v0}").format(v0=error))
    return written, warnings

"""Writes MP4 tags into the file itself, without copying its media data.

An MP4 keeps its tags in the small moov box and its audio and video in mdat. When the new tags fit in the space the old
tags and their padding take up, or when moov comes after the media data, only the moov box (or the end of the file) is
rewritten. When moov comes first and the tags no longer fit, an updated moov is written at the end of the file and the
old one becomes free space, so the media data still never moves; the file then no longer starts with its moov ("fast
start"), which only matters for streaming over plain HTTP. Before writing, the changed region is saved to a recovery
folder so an interrupted write can be undone.
"""

import json
import os
import shutil
import struct
import tempfile
import uuid
from pathlib import Path

MP4_SUFFIXES = {".mp4", ".m4v"}
RESERVE = 64 * 1024  # Free space left after the tags, so later edits fit without moving anything.


def reserve_padding(info):
    """Leave room after the tags when the file is being rewritten anyway, so the next edit can be made in place."""
    return max(info.padding, RESERVE)


class DoesNotFit(Exception):
    """The new tags need more room than the file has without moving its media data. Nothing was written."""


def top_level_atoms(path):
    """(name, offset, size) for each top-level box in an MP4."""
    total = os.path.getsize(path)
    atoms, offset = [], 0
    with open(path, "rb") as source:
        while offset + 8 <= total:
            source.seek(offset)
            header = source.read(16)
            size, name = struct.unpack(">I4s", header[:8])
            if size == 1:
                size = struct.unpack(">Q", header[8:16])[0]
            elif size == 0:
                size = total - offset
            if size < 8 or offset + size > total:
                raise ValueError(f"The MP4 structure of {Path(path).name} could not be read.")
            atoms.append((name, offset, size))
            offset += size
    return atoms


CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}


def boxes(data, start, end):
    """(name, offset, header length, size) for each box in data[start:end]."""
    offset = start
    while offset + 8 <= end:
        size, name = struct.unpack(">I4s", data[offset:offset + 8])
        header = 8
        if size == 1:
            size, header = struct.unpack(">Q", data[offset + 8:offset + 16])[0], 16
        elif size == 0:
            size = end - offset
        if size < header or offset + size > end:
            raise ValueError("The MP4 structure could not be read.")
        yield name, offset, header, size
        offset += size


def shift_chunk_offsets(moov, delta):
    """Add `delta` to every chunk offset (stco and co64) in a moov box."""
    data = bytearray(moov)

    def walk(start, end):
        for name, offset, header, size in boxes(data, start, end):
            if name in CONTAINERS:
                walk(offset + header, offset + size)
            elif name in (b"stco", b"co64"):
                body = offset + header
                count = struct.unpack(">I", data[body + 4:body + 8])[0]
                width, fmt = (4, ">I") if name == b"stco" else (8, ">Q")
                for index in range(count):
                    position = body + 8 + index * width
                    struct.pack_into(fmt, data, position, struct.unpack(fmt, data[position:position + width])[0] + delta)

    walk(0, len(data))
    return bytes(data)


class RegionBackup:
    """A copy of one region of a file, kept in the recovery folder until the write that changes it has finished."""

    def __init__(self, folder, path, offset, data, file_size):
        self.folder = Path(folder)
        self.path, self.offset, self.data, self.file_size = Path(path), offset, data, file_size
        self.name = uuid.uuid4().hex

    @classmethod
    def create(cls, folder, path, start, end):
        with open(path, "rb") as source:
            source.seek(start)
            data = source.read(end - start)
        backup = cls(folder, path, start, data, os.path.getsize(path))
        backup.folder.mkdir(parents=True, exist_ok=True)
        (backup.folder / f"{backup.name}.bin").write_bytes(data)
        (backup.folder / f"{backup.name}.json").write_text(json.dumps(
            {"path": str(path), "offset": start, "file_size": backup.file_size}), encoding="utf-8")
        return backup

    def restore(self):
        """Put the region back and trim the file to its old size."""
        with open(self.path, "r+b") as target:
            target.seek(self.offset)
            target.write(self.data)
            target.truncate(self.file_size)

    def discard(self):
        for suffix in (".json", ".bin"):
            (self.folder / f"{self.name}{suffix}").unlink(missing_ok=True)

    def moved_to(self, path):
        """Point the backup at the file's new name after a rename, so recovery still finds it."""
        self.path = Path(path)
        (self.folder / f"{self.name}.json").write_text(json.dumps(
            {"path": str(path), "offset": self.offset, "file_size": self.file_size}), encoding="utf-8")


def recover_interrupted(folder):
    """Restore files whose tag writes were interrupted, for example by a crash. Returns the restored paths."""
    restored = []
    folder = Path(folder)
    for record in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data_file = record.with_suffix(".bin")
        try:
            info = json.loads(record.read_text(encoding="utf-8"))
            if Path(info["path"]).is_file() and data_file.is_file():
                backup = RegionBackup(folder, info["path"], info["offset"], data_file.read_bytes(), info["file_size"])
                backup.restore()
                restored.append(info["path"])
        except (OSError, ValueError, KeyError):
            pass
        record.unlink(missing_ok=True)
        data_file.unlink(missing_ok=True)
    return restored


def write_in_place(path, change_tags, backup_folder):
    """Change the tags of an MP4 in place. `change_tags` edits a mutagen MP4 object.

    Returns a RegionBackup the caller discards once the whole apply has succeeded, or restores if a later step fails.
    Raises DoesNotFit, with the file untouched, when the tags would need the media data to move.
    """
    from mutagen.mp4 import MP4

    atoms = top_level_atoms(path)
    moov = [atom for atom in atoms if atom[0] == b"moov"]
    if len(moov) != 1:
        raise DoesNotFit
    _, moov_offset, moov_size = moov[0]
    moov_last = all(offset < moov_offset for name, offset, _ in atoms if name == b"mdat")
    end = os.path.getsize(path) if moov_last else moov_offset + moov_size
    backup = RegionBackup.create(backup_folder, path, moov_offset, end)

    def padding(info):
        if info.padding >= 0:
            return info.padding  # Same size as before: nothing after the tags moves.
        if moov_last:
            return RESERVE  # Only the end of the file grows.
        raise DoesNotFit

    try:
        audio = MP4(path)
        if audio.tags is None:
            audio.add_tags()
        change_tags(audio)
        audio.save(padding=padding)
    except DoesNotFit:
        backup.discard()
        return relocate_moov(path, change_tags, backup_folder, atoms)
    except Exception:
        backup.restore()
        backup.discard()
        raise
    return backup


def relocate_moov(path, change_tags, backup_folder, atoms):
    """Write an updated moov, with room for later edits, at the end of the file and turn the old moov into free space.

    The media data does not move, so the chunk offsets stay as they were. Only the old moov's header is overwritten and
    the file grows; restoring that header and trimming the file undoes it. Raises DoesNotFit, with the file untouched,
    for layouts this cannot handle: fragmented files, media data before moov, or a last box without a set size.
    """
    from mutagen.mp4 import MP4

    _, moov_offset, moov_size = next(atom for atom in atoms if atom[0] == b"moov")
    if any(name == b"moof" for name, _, _ in atoms) or any(offset < moov_offset for name, offset, _ in atoms if name == b"mdat"):
        raise DoesNotFit
    with open(path, "rb") as source:
        source.seek(atoms[-1][1])
        if struct.unpack(">I", source.read(4))[0] == 0:
            raise DoesNotFit
        source.seek(moov_offset)
        old = source.read(moov_size)
    header = 16 if struct.unpack(">I", old[:4])[0] == 1 else 8
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder) / "moov.mp4"
        temp.write_bytes(old)
        audio = MP4(temp)
        if audio.tags is None:
            audio.add_tags()
        change_tags(audio)
        audio.save(padding=reserve_padding)
        new = temp.read_bytes()
    # Mutagen moved every chunk offset by the change in size, expecting the media data to move after the tags. It
    # stays where it is, so take that shift back out.
    new = shift_chunk_offsets(new, len(old) - len(new))
    free = struct.pack(">I4s", moov_size, b"free") if header == 8 else struct.pack(">I4sQ", 1, b"free", moov_size)
    backup = RegionBackup.create(backup_folder, path, moov_offset, moov_offset + header)
    try:
        with open(path, "r+b") as target:
            target.seek(0, os.SEEK_END)
            target.write(new)
            target.flush()
            os.fsync(target.fileno())
            target.seek(moov_offset)
            target.write(free)
            target.flush()
            os.fsync(target.fileno())
    except BaseException:
        backup.restore()
        backup.discard()
        raise
    return backup


def write_tags_safely(path, change_tags, backup_folder=None):
    """Change an MP4's tags in place when that is safe, otherwise on a copy that then replaces the original."""
    from mutagen.mp4 import MP4

    if backup_folder is not None and Path(path).suffix.lower() in MP4_SUFFIXES:
        try:
            write_in_place(path, change_tags, backup_folder).discard()
            return
        except DoesNotFit:
            pass
    descriptor, temp_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=Path(path).suffix, dir=Path(path).parent)
    os.close(descriptor)
    try:
        shutil.copy2(path, temp_name)
        audio = MP4(temp_name)
        if audio.tags is None:
            audio.add_tags()
        change_tags(audio)
        audio.save(padding=reserve_padding)
        os.replace(temp_name, path)
    except Exception:
        Path(temp_name).unlink(missing_ok=True)
        raise

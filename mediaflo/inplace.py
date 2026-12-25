"""Writes MP4 tags into the file itself, without copying its media data, and keeps MP4s "fast start".

An MP4 keeps its tags and its index in the small moov box and its audio and video in mdat. A fast start file has moov
before mdat, so players and media servers can start playing it while it is still downloading or streaming.

When the new tags fit in the space the old tags and their padding take up, only the moov box is rewritten. When they do
not, or when moov comes after the media data, keeping the file fast start means writing it again with an updated moov
first (write_fast_start); the media data is copied as it is, never re-encoded. Without fast start, moov at the end of
the file is rewritten in place, and a moov at the start that has outgrown its space is moved to the end instead, so the
media data never moves. Before writing in place, the changed region is saved to a recovery folder so an interrupted
write can be undone.
"""

import json
import os
import shutil
import struct
import tempfile
import uuid
from pathlib import Path
from .fileops import copy_dates, copy_file, open_for_writing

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


def map_chunk_offsets(moov, change):
    """A copy of a moov box with each chunk offset (stco and co64) set to change(position, offset), positions counting
    every offset in the order they are stored. Raises DoesNotFit when a 32-bit offset would no longer fit."""
    data = bytearray(moov)
    position = [0]

    def walk(start, end):
        for name, offset, header, size in boxes(data, start, end):
            if name in CONTAINERS:
                walk(offset + header, offset + size)
            elif name in (b"stco", b"co64"):
                body = offset + header
                count = struct.unpack(">I", data[body + 4:body + 8])[0]
                width, fmt = (4, ">I") if name == b"stco" else (8, ">Q")
                for index in range(count):
                    where = body + 8 + index * width
                    new = change(position[0], struct.unpack(fmt, data[where:where + width])[0])
                    position[0] += 1
                    if new < 0 or (width == 4 and new > 0xFFFFFFFF):
                        raise DoesNotFit
                    struct.pack_into(fmt, data, where, new)

    walk(0, len(data))
    return bytes(data)


def chunk_offsets(moov):
    found = []
    map_chunk_offsets(moov, lambda _position, offset: found.append(offset) or offset)
    return found


def shift_chunk_offsets(moov, delta):
    """Add `delta` to every chunk offset in a moov box: a number, or a function giving the shift for each offset."""
    shift = delta if callable(delta) else (lambda _offset: delta)
    return map_chunk_offsets(moov, lambda _position, offset: offset + shift(offset))


_fast_start_cache = {}
# Boxes that only hold empty space, such as an old moov MediaFlo once left in front when new tags did not fit.
PADDING = {b"free", b"skip", b"wide"}
# How far into the file the moov can start for it to count as fast start: past the file type box and the small boxes
# some encoders put first, but not past empty space left in front of it, which a player would have to download
# before it could start, and which Plex does not count as optimized for streaming.
FAST_START_WITHIN = 256 * 1024


def layout_fast_start(atoms):
    """Whether top-level `atoms` are laid out fast start: the moov before all the media data, and near the start."""
    moov = [offset for name, offset, _ in atoms if name == b"moov"]
    if len(moov) != 1:
        return None
    media = [offset for name, offset, _ in atoms if name == b"mdat"]
    if media and min(media) < moov[0]:
        return False
    return moov[0] <= FAST_START_WITHIN


def fast_start(path):
    """True when an MP4 has its moov before its media data and near the start (layout_fast_start), False when not, and
    None for other files or when it cannot be told. Remembered for each version of the file, so a long list on a network share is read once: a file
    written again is a new file on disk with a new change time, even when MediaFlo keeps its size and modification
    time, as it does when it makes a file it tagged before fast start."""
    path = Path(path)
    if path.suffix.lower() not in MP4_SUFFIXES:
        return None
    try:
        status = path.stat()
        key = (str(path), status.st_size, status.st_mtime_ns, status.st_ino, status.st_ctime_ns)
        if key in _fast_start_cache:
            return _fast_start_cache[key]
        found = layout_fast_start(top_level_atoms(path))
    except (OSError, ValueError, struct.error):
        return None
    _fast_start_cache[key] = found
    return found


def tagged_moov(old, change_tags):
    """`old`, a moov box, with `change_tags` applied and room left for later edits, and its chunk offsets as they
    were, whatever its new size."""
    from mutagen.mp4 import MP4

    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder) / "moov.mp4"
        temp.write_bytes(old)
        audio = MP4(temp)
        if audio.tags is None:
            audio.add_tags()
        change_tags(audio)
        audio.save(padding=reserve_padding)
        new = temp.read_bytes()
    # Mutagen moves the chunk offsets it takes to come after the tags, which depends on where they were; put back
    # exactly the ones the moov had, in the order they are stored, and let the caller shift them for where it goes.
    original = chunk_offsets(old)
    return map_chunk_offsets(new, lambda position, _offset: original[position])


def write_fast_start(source, target, change_tags=None, progress=None):
    """Write the MP4 `source` to `target` laid out as ffmpeg's faststart does: its file type box, then its moov, with
    its tags changed by `change_tags` and room left in it for later edits, then any other boxes that came before the
    media, then the media. Empty boxes in front of the media are left out. The media data is copied as it is, in one
    pass. `progress` is called with (bytes written, size). Raises DoesNotFit, writing nothing, for layouts this cannot
    handle, such as fragmented files."""
    atoms = top_level_atoms(source)
    moov = [atom for atom in atoms if atom[0] == b"moov"]
    if len(moov) != 1 or any(name == b"moof" for name, _, _ in atoms):
        raise DoesNotFit
    _, moov_offset, moov_size = moov[0]
    media = [offset for name, offset, _ in atoms if name == b"mdat"]
    first_media = min(media) if media else moov_offset + moov_size
    with open(source, "rb") as reader:
        reader.seek(moov_offset)
        old = reader.read(moov_size)
        last_name, last_offset, _ = atoms[-1]
        reader.seek(last_offset)
        # A last box that runs to the end of the file without a size cannot have moov put after it safely.
        if struct.unpack(">I", reader.read(4))[0] == 0 and last_offset < moov_offset:
            raise DoesNotFit
    new = tagged_moov(old, change_tags) if change_tags else old
    front = [(offset, size) for name, offset, size in atoms if offset < first_media and name != b"moov" and name not in PADDING]
    file_type = [(offset, size) for name, offset, size in atoms if name == b"ftyp" and offset < first_media]
    others = [piece for piece in front if piece not in file_type]
    after = [(offset, size) for name, offset, size in atoms if offset >= first_media and name != b"moov"]
    order = [*file_type, None, *others, *after]
    # Where each box kept starts in the new file, so every chunk offset can be moved with the media it points into.
    position, starts = 0, []
    for piece in order:
        if piece is None:
            position += len(new)
            continue
        starts.append((piece[0], piece[1], position))
        position += piece[1]
    total = position

    def moved(_position, offset):
        for old_start, size, new_start in starts:
            if old_start <= offset < old_start + size:
                return new_start + offset - old_start
        raise DoesNotFit

    new = map_chunk_offsets(new, moved)
    written = 0
    with open(source, "rb") as reader, open_for_writing(target) as writer:
        for piece in order:
            if piece is None:
                writer.write(new)
                written += len(new)
                continue
            offset, size = piece
            reader.seek(offset)
            remaining = size
            while remaining:
                data = reader.read(min(remaining, 8 * 1024 * 1024))
                if not data:
                    raise OSError("The file ended sooner than its boxes said.")
                writer.write(data)
                remaining -= len(data)
                written += len(data)
                if progress:
                    progress(written, total)
        writer.flush()
        os.fsync(writer.fileno())
    copy_dates(source, target)


class NoRoom(OSError):
    """The drive has no room for the copy made while a file is written again. Holds the bytes needed and free."""


def make_fast_start(path, progress=None):
    """Write an MP4 again with its moov first, changing nothing else: not its tags, name, artwork, or modification time.
    The copy is written beside it and then takes its place, so the file is never left half written. Returns False when
    it is fast start already, or is not an MP4. Raises NoRoom, writing nothing, when the drive cannot hold the copy,
    and DoesNotFit for layouts that cannot be changed, such as fragmented files."""
    path = Path(path)
    if fast_start(path) is not False:
        return False
    needed, free = path.stat().st_size + RESERVE * 4, shutil.disk_usage(path.parent).free
    if free < needed:
        raise NoRoom(needed, free)
    descriptor, temp_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=path.suffix, dir=path.parent)
    os.close(descriptor)
    try:
        write_fast_start(path, temp_name, None, progress)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return True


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


def write_in_place(path, change_tags, backup_folder, keep_fast_start=False):
    """Change the tags of an MP4 in place. `change_tags` edits a mutagen MP4 object.

    Returns a RegionBackup the caller discards once the whole apply has succeeded, or restores if a later step fails.
    Raises DoesNotFit, with the file untouched, when the tags would need the media data to move, or, with
    `keep_fast_start`, when the file is not fast start or would stop being so: write_fast_start then writes it again.
    """
    from mutagen.mp4 import MP4

    atoms = top_level_atoms(path)
    moov = [atom for atom in atoms if atom[0] == b"moov"]
    if len(moov) != 1:
        raise DoesNotFit
    _, moov_offset, moov_size = moov[0]
    moov_last = all(offset < moov_offset for name, offset, _ in atoms if name == b"mdat")
    if keep_fast_start and layout_fast_start(atoms) is False:
        raise DoesNotFit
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
        if keep_fast_start:
            raise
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
    # The media data does not move, so the chunk offsets stay as they were.
    new = tagged_moov(old, change_tags)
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


def write_tags_safely(path, change_tags, backup_folder=None, keep_fast_start=True):
    """Change an MP4's tags in place when that is safe, otherwise on a copy that then replaces the original; with
    `keep_fast_start`, a copy with its moov first."""
    from mutagen.mp4 import MP4

    if backup_folder is not None and Path(path).suffix.lower() in MP4_SUFFIXES:
        try:
            write_in_place(path, change_tags, backup_folder, keep_fast_start).discard()
            return
        except DoesNotFit:
            pass
    descriptor, temp_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=Path(path).suffix, dir=Path(path).parent)
    os.close(descriptor)
    try:
        if keep_fast_start:
            try:
                write_fast_start(path, temp_name, change_tags)
                os.replace(temp_name, path)
                return
            except DoesNotFit:
                pass
        copy_file(path, temp_name)
        audio = MP4(temp_name)
        if audio.tags is None:
            audio.add_tags()
        change_tags(audio)
        audio.save(padding=reserve_padding)
        os.replace(temp_name, path)
    except Exception:
        Path(temp_name).unlink(missing_ok=True)
        raise

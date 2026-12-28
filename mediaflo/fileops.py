"""Moving and renaming files without replacing anything, on any drive and on filesystems without hard links.

A hard link is tried first because it cannot replace an existing file. Where hard links are not available (FAT, exFAT,
many network shares), a plain rename is used after checking that the destination is free. Across drives, the file is
copied beside its destination and then put in place, reporting how far the copy has got if asked.
"""

import errno
import os
import shutil
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


# How much is copied between progress reports.
CHUNK = 16 * 1024 * 1024

# Windows refuses to open a file while another program holds it, and calls that "Permission denied". A virus scanner,
# or a NAS indexing new videos, can hold a file MediaFlo has just made for a moment, so opening it is tried again.
RETRY_DELAYS = (0.2, 0.5, 1, 2, 3) if os.name == "nt" else ()


def refused(error):
    return isinstance(error, PermissionError) or any(isinstance(arg, PermissionError) for arg in getattr(error, "args", ()))


def retry_refused(action, *args, **kwargs):
    """Call `action`, trying again for a few seconds while it is refused with "Permission denied" on Windows."""
    for delay in RETRY_DELAYS:
        try:
            return action(*args, **kwargs)
        except Exception as error:
            if not refused(error):
                raise
            time.sleep(delay)
    return action(*args, **kwargs)


@contextmanager
def step(description):
    """Name what was being done when an error is raised inside, so the message says which step failed."""
    try:
        yield
    except Exception as error:
        if not getattr(error, "mediaflo_step", ""):
            try:
                error.mediaflo_step = description
            except AttributeError:
                pass
        raise


def error_text(error):
    """An error's message, after the step that failed when one was named."""
    described = getattr(error, "mediaflo_step", "")
    return f"{described}: {error}" if described else str(error)


def taken(path):
    return path.exists() or path.is_symlink()


def exists_error(path):
    return FileExistsError(errno.EEXIST, "Destination already exists", str(path))


def move_all(moves):
    """Rename every (old, new) pair, all or none, though the new names are the old names of the others, as in a swap or a
    chain (A to B and B to C). Each file is first renamed to a temporary name beside it, and then to its new name. If a
    rename fails, the ones done are put back and the error is raised; if some cannot be put back, the error names them."""
    moves = [(Path(old), Path(new)) for old, new in moves]
    def key(path):
        return os.path.normcase(os.path.abspath(path))

    sources = {key(old) for old, _ in moves}
    done = []
    try:
        for _, new in moves:
            if taken(new) and key(new) not in sources:
                raise exists_error(new)
        token = f"{os.getpid()}-{time.monotonic_ns()}"
        temporary = [old.with_name(f".mediaflo-{token}-{number}.tmp") for number, (old, _) in enumerate(moves)]
        for (old, _), name in zip(moves, temporary):
            os.rename(old, name)
            done.append((old, name))
        for (_, new), name in zip(moves, temporary):
            if taken(new):
                raise exists_error(new)
            os.rename(name, new)
            done.append((name, new))
    except Exception as error:
        stuck = []
        for old, new in reversed(done):
            try:
                os.rename(new, old)
            except OSError:
                stuck.append(new)
        if stuck:
            raise OSError("{v0}. Could not put back: {v1}".format(v0=error, v1=", ".join(str(path) for path in stuck))) from error
        raise


def same_drive(first, second):
    """Whether a file can be renamed from one path to the other. On Windows, shared folders on one NAS volume report
    the same device, yet a rename between two drive letters or two shares is refused, so those count as different."""
    if os.name == "nt":
        drives = {os.path.splitdrive(os.path.abspath(path))[0].casefold() for path in (first, second)}
        if len(drives) > 1:
            return False
    try:
        return os.stat(first).st_dev == os.stat(second).st_dev
    except OSError:
        return False


def claim(temp, target):
    """Give a temporary file in the target's folder the target's name, without replacing an existing file."""
    try:
        os.link(temp, target)
    except FileExistsError:
        raise
    except OSError:
        if taken(target):
            raise exists_error(target)
        os.rename(temp, target)
        return
    temp.unlink()


def open_for_writing(path):
    """Open `path` to be written from the start, creating it if needed. Windows refuses to recreate an existing hidden
    file, and network shares such as Synology's show every name starting with a dot as hidden, so the temporary files
    MediaFlo makes beside a destination are opened as they are and emptied instead."""
    descriptor = retry_refused(os.open, path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
    try:
        os.ftruncate(descriptor, 0)
        return os.fdopen(descriptor, "wb")
    except BaseException:
        os.close(descriptor)
        raise


def copy_dates(source, target):
    """Give `target` the dates and permissions of `source`, as shutil.copystat does, but keep it writable: MediaFlo
    still writes tags into the copy, and a read-only original would otherwise make that fail."""
    shutil.copystat(source, target)
    mode = os.stat(target).st_mode
    if not mode & stat.S_IWRITE:
        os.chmod(target, mode | stat.S_IWRITE)


def copy_file(source, target, progress=None):
    """Copy a file with its dates and permissions, as shutil.copy2 does. With `progress`, it is called with (bytes
    copied, size) as the copy goes."""
    size, copied = os.path.getsize(source), 0
    if progress is not None:
        progress(0, size)
    with open(source, "rb") as reader, open_for_writing(target) as writer:
        # Where it works, the system copies each piece itself, and a network share can copy it without sending it here
        # and back. Between drives it usually does not, and the pieces are read and written instead.
        direct = hasattr(os, "copy_file_range")
        while True:
            count = 0
            if direct:
                try:
                    count = os.copy_file_range(reader.fileno(), writer.fileno(), CHUNK)
                except OSError:
                    direct = False
                if direct and not count and copied < size:
                    direct = False
            if not direct:
                data = reader.read(CHUNK)
                writer.write(data)
                count = len(data)
            if not count:
                break
            copied += count
            if progress is not None:
                progress(copied, size)
    copy_dates(source, target)


def copy_beside(source, target, progress=None):
    """Copy a file to its target's folder and give it the target's name. The source is kept."""
    descriptor, name = tempfile.mkstemp(prefix=".mediaflo-", suffix=Path(source).suffix, dir=Path(target).parent)
    os.close(descriptor)
    temp = Path(name)
    try:
        copy_file(source, temp, progress)
        claim(temp, Path(target))
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def add_name(source, target):
    """Make `target` a second name for `source`, or a copy where hard links are not available. The source is kept.
    Returns True for a hard link, False for a copy."""
    source, target = Path(source), Path(target)
    if taken(target):
        raise exists_error(target)
    try:
        os.link(source, target, follow_symlinks=False)
        return True
    except FileExistsError:
        raise
    except OSError:
        pass
    copy_beside(source, target)
    return False


def move_file(source, target, progress=None):
    """Move a file without replacing an existing one. If the original cannot be removed after a copy, the copy is
    removed and the error raised, so the file is never left in two places. `progress` follows a copy to another drive;
    a move on one drive is instant and does not report."""
    source, target = Path(source), Path(target)
    if taken(target):
        raise exists_error(target)
    try:
        os.link(source, target, follow_symlinks=False)
    except FileExistsError:
        raise
    except OSError:
        if same_drive(source, target.parent):
            if taken(target):
                raise exists_error(target)
            os.rename(source, target)
            return
        copy_beside(source, target, progress)
    try:
        source.unlink()
    except OSError:
        target.unlink(missing_ok=True)
        raise

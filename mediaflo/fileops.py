"""Moving and renaming files without replacing anything, on any drive and on filesystems without hard links.

A hard link is tried first because it cannot replace an existing file. Where hard links are not available (FAT, exFAT,
many network shares), a plain rename is used after checking that the destination is free. Across drives, the file is
copied beside its destination and then put in place, reporting how far the copy has got if asked.
"""

import errno
import os
import shutil
import tempfile
from pathlib import Path


# How much is copied between progress reports.
CHUNK = 16 * 1024 * 1024


def taken(path):
    return path.exists() or path.is_symlink()


def exists_error(path):
    return FileExistsError(errno.EEXIST, "Destination already exists", str(path))


def same_drive(first, second):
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


def copy_file(source, target, progress=None):
    """Copy a file with its dates and permissions, as shutil.copy2 does. With `progress`, it is called with (bytes
    copied, size) as the copy goes."""
    if progress is None:
        shutil.copy2(source, target)
        return
    size, copied = os.path.getsize(source), 0
    progress(0, size)
    with open(source, "rb") as reader, open(target, "wb") as writer:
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
            progress(copied, size)
    shutil.copystat(source, target)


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

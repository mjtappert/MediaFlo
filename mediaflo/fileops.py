"""Moving and renaming files without replacing anything, on any drive and on filesystems without hard links.

A hard link is tried first because it cannot replace an existing file. Where hard links are not available (FAT, exFAT,
many network shares), a plain rename is used after checking that the destination is free. Across drives, the file is
copied beside its destination and then put in place.
"""

import errno
import os
import shutil
import tempfile
from pathlib import Path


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


def copy_beside(source, target):
    """Copy a file to its target's folder and give it the target's name. The source is kept."""
    descriptor, name = tempfile.mkstemp(prefix=".mediaflo-", suffix=Path(source).suffix, dir=Path(target).parent)
    os.close(descriptor)
    temp = Path(name)
    try:
        shutil.copy2(source, temp)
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


def move_file(source, target):
    """Move a file without replacing an existing one. If the original cannot be removed after a copy, the copy is
    removed and the error raised, so the file is never left in two places."""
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
        copy_beside(source, target)
    try:
        source.unlink()
    except OSError:
        target.unlink(missing_ok=True)
        raise

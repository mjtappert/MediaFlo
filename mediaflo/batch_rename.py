"""Preview and perform filename-only batch renames."""

import os
import re
from dataclasses import dataclass

from .core import name_ending, path_key, safe_component, sidecar_kind, sidecar_stem, subtitle_plan
from .fileops import exists_error, same_drive, taken
from .i18n import tr


TOKEN = re.compile(r"<(Original|Inc Nr:(\d{1,10}))>", re.IGNORECASE)


@dataclass(frozen=True)
class RenameEntry:
    item: object
    target: object
    subtitles: tuple


def counter_positions(items, share=False):
    """Each file's place in the count. With `share`, files in one folder whose names differ only by a subtitle
    language or -thumb, such as Title201_eng.srt and Title201_fra.srt, take the place of the first of them."""
    positions, groups = [], {}
    for index, item in enumerate(items):
        key = (path_key(item.path.parent), sidecar_stem(item.path).casefold()) if share else index
        positions.append(groups.setdefault(key, len(groups)))
    return positions


def pattern_names(items, pattern, step=1, options=None, share=False):
    if not pattern.strip():
        raise ValueError(tr("Enter a filename pattern."))
    if step < 1:
        raise ValueError(tr("The counter step must be at least 1."))
    names = []
    for index, item in zip(counter_positions(items, share), items):
        def replace_token(match):
            if match.group(1).lower() == "original":
                return sidecar_stem(item.path)
            start = match.group(2)
            return str(int(start) + index * step).zfill(len(start))

        stem = TOKEN.sub(replace_token, pattern)
        if "<" in stem or ">" in stem:
            raise ValueError(tr("Unknown or incomplete token. Use <Original> or <Inc Nr:01>."))
        if stem != safe_component(stem):
            raise ValueError(tr("The pattern produces an invalid filename. Avoid unsupported characters and leading or trailing spaces or dots."))
        # A subtitle keeps its language and a thumbnail its -thumb after the new name.
        names.append(stem + name_ending(item, options))
    return names


def rename_plan(items, pattern, step, include_subtitles, options, peers, share=False):
    entries = []
    destinations = set()
    sources = set()
    # The plan is made before anything is renamed, so each folder is listed once for all the files in it.
    listings = {}
    for item, name in zip(items, pattern_names(items, pattern, step, options, share)):
        source = item.path
        if source.is_symlink() or not source.is_file():
            message = "Not a regular file: {v0}" if sidecar_kind(source) else "Not a regular video file: {v0}"
            raise ValueError(tr(message).format(v0=source))
        target = source.with_name(name)
        subtitles = tuple((old, new) for old, new in subtitle_plan(item, name, options, peers, listings) if old != new) if include_subtitles else ()
        moves = ([(source, target)] if source != target else []) + list(subtitles)
        for old, new in moves:
            if old.is_symlink() or not old.is_file():
                raise ValueError(tr("Not a regular file: {v0}").format(v0=old))
            source_key = os.path.normcase(os.path.abspath(old))
            target_key = os.path.normcase(os.path.abspath(new))
            if source_key in sources:
                raise ValueError(tr("A file would be renamed more than once: {v0}").format(v0=old))
            if target_key in destinations:
                raise ValueError(tr("Multiple files would have the same destination: {v0}").format(v0=new))
            if new.exists() or new.is_symlink():
                raise FileExistsError(tr("Destination already exists: {v0}").format(v0=new))
            sources.add(source_key)
            destinations.add(target_key)
        entries.append(RenameEntry(item, target, subtitles))
    return entries


def rename_without_links(moves):
    """Rename files on a filesystem without hard links, such as FAT or exFAT. If one rename fails, the ones already
    done are put back before the error is raised."""
    done = []
    try:
        for old, new in moves:
            if taken(new):
                raise exists_error(new)
            os.rename(old, new)
            done.append((old, new))
    except Exception:
        for old, new in reversed(done):
            if not taken(old):
                os.rename(new, old)
        raise


def rename_entry(entry):
    source = entry.item.path
    moves = list(entry.subtitles)
    if source != entry.target:
        moves.append((source, entry.target))
    linked = []
    try:
        for old, new in moves:
            if taken(new):
                raise exists_error(new)
            os.link(old, new, follow_symlinks=False)
            linked.append(new)
    except FileExistsError:
        for path in reversed(linked):
            path.unlink(missing_ok=True)
        raise
    except OSError:
        for path in reversed(linked):
            path.unlink(missing_ok=True)
        if not all(same_drive(old, new.parent) for old, new in moves):
            raise
        rename_without_links(moves)
        entry.item.path = entry.target
        return []
    warnings = []
    for old, new in moves:
        try:
            old.unlink()
        except OSError as error:
            warnings.append(f"Could not remove original {old}: {error}. Both copies remain.")
    entry.item.path = entry.target
    return warnings

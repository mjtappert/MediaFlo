"""Automatic mode, off unless turned on: watch folders, match the videos that turn up, and apply the ones matched with
confidence to the save location, tags, artwork, subtitles, and all, as Match all and Apply would. Anything it is not
sure of is left where it is for you to check. The window runs a pass at an interval while it is open, and
`mediaflo-cli watch` runs them without the window.

What a file must meet to be applied on its own:

- It has not changed for a while, so a copy or download still being written is left until it is finished.
- Its top match has the same title as its name (or a similar one, if chosen), from a source with a key or TVmaze.
- Applying it is possible as it is: its subtitles' languages are known and nothing is already where it would go.
  Existing files are never replaced.

A file left alone is remembered with its size and time, and looked at again once it changes, or a day later in case
it was left because of something passing, such as no internet connection. Each pass that applies files is one change in
Undo.
"""

import json
import os
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace

from . import appsettings, plugin_events, plugin_upload
from .core import (apply_item, collect, collect_sidecars, guess, guess_cached, parse_labels, path_key, proposed_filename, read_existing,
                   save_location_problem, sidecar_kind, unlinked_sidecars)
from .i18n import plural, tr
from .plugins import configured_plugins
from .subtitle_cleanup import clean_applied

# Folders used when Settings → Saving files has no folder templates, so movies and TV are kept apart. A {collection}
# with no collections set up is left out.
DEFAULT_MOVIE_FOLDERS = "Movies/{collection}/{title} ({year})"
DEFAULT_TV_FOLDERS = "TV Shows/{collection}/{series} ({year})/Season {season:02d}"
DEFAULT_INTERVAL = 15
DEFAULT_SETTLE = 5
# The least score a match needs to be applied on its own, as Settings → Automation offers it.
MIN_SCORES = ((90, "Very sure (90 and up)"), (75, "Sure (75 and up)"), (60, "Fairly sure (60 and up)"))
DEFAULT_MIN_SCORE = 75


@dataclass
class Options:
    enabled: bool = False
    folders: tuple = ()
    interval: int = DEFAULT_INTERVAL
    settle: int = DEFAULT_SETTLE
    min_score: int = DEFAULT_MIN_SCORE
    movies: bool = True
    tv: bool = True
    movie_collection: str = ""
    tv_collection: str = ""
    list_left: bool = True
    movie_labels: tuple = ()
    tv_labels: tuple = ()
    # Passes only report what they would do (see run_pass's dry run), so nothing is applied or set aside.
    report_only: bool = False
    # A minimum score of their own for particular shows or movies, one "Title = 90" or "Title (2021) = 90" each.
    floors: tuple = ()


def options(settings):
    folders = settings.value("automation/folders", "", type=str)
    return Options(enabled=settings.value("automation/enabled", False, type=bool),
                   folders=tuple(watched_folder(line) for line in folders.splitlines() if line.strip()),
                   interval=max(1, settings.value("automation/interval", DEFAULT_INTERVAL, type=int)),
                   settle=max(0, settings.value("automation/settle", DEFAULT_SETTLE, type=int)),
                   min_score=settings.value("automation/min_score", legacy_min_score(settings), type=int),
                   movies=settings.value("automation/movies", True, type=bool),
                   tv=settings.value("automation/tv", True, type=bool),
                   movie_collection=settings.value("automation/movie_collection", "", type=str),
                   tv_collection=settings.value("automation/tv_collection", "", type=str),
                   list_left=settings.value("automation/list_left", True, type=bool),
                   movie_labels=tuple(parse_labels(settings.value("automation/movie_labels", "", type=str))),
                   tv_labels=tuple(parse_labels(settings.value("automation/tv_labels", "", type=str))),
                   report_only=settings.value("automation/report_only", False, type=bool),
                   floors=tuple(line.strip() for line in settings.value("automation/floors", "", type=str).splitlines() if line.strip()))


def legacy_min_score(settings):
    """The score that stands for the switch earlier versions had: only the same title, or similar titles as well."""
    return 60 if settings.value("automation/similar_titles", False, type=bool) else DEFAULT_MIN_SCORE


def watched_folder(text):
    """A folder as typed, with ~ and variables such as %USERPROFILE% or $HOME filled in."""
    return os.path.expandvars(os.path.expanduser(text.strip()))


def save_options(settings, chosen):
    settings.setValue("automation/enabled", chosen.enabled)
    settings.setValue("automation/folders", "\n".join(chosen.folders))
    settings.setValue("automation/interval", chosen.interval)
    settings.setValue("automation/settle", chosen.settle)
    settings.setValue("automation/min_score", chosen.min_score)
    settings.remove("automation/similar_titles")
    settings.setValue("automation/movies", chosen.movies)
    settings.setValue("automation/tv", chosen.tv)
    settings.setValue("automation/movie_collection", chosen.movie_collection)
    settings.setValue("automation/tv_collection", chosen.tv_collection)
    settings.setValue("automation/list_left", chosen.list_left)
    settings.setValue("automation/movie_labels", "\n".join(chosen.movie_labels))
    settings.setValue("automation/tv_labels", "\n".join(chosen.tv_labels))
    settings.setValue("automation/report_only", chosen.report_only)
    settings.setValue("automation/floors", "\n".join(chosen.floors))


def parse_floor(line):
    """(title, year, score) from a line such as "Dune = 90" or "Dune (2021) = 90"; the year is "" if not given. Raises
    ValueError saying what is wrong."""
    title, equals, number = line.rpartition("=")
    number = number.strip().rstrip("%").strip()
    if not equals or not number.isdigit() or not 0 <= int(number) <= 100:
        raise ValueError(tr("Write each one as a title, =, and a score from 0 to 100, such as Dune = 90: {v0}").format(v0=line))
    found = re.fullmatch(r"(.*?)\s*\((\d{4})\)", title.strip())
    title, year = (found.group(1), found.group(2)) if found else (title.strip(), "")
    if not title:
        raise ValueError(tr("A title is missing before the =: {v0}").format(v0=line))
    return title, year, int(number)


def floor_problem(lines):
    """The first thing wrong with the lines of minimum scores for titles, or ""."""
    for line in lines:
        try:
            parse_floor(line)
        except ValueError as error:
            return str(error)
    return ""


def floor_scores(floors):
    """The scores of the lines that can be read."""
    return [parse_floor(line)[2] for line in floors if not floor_problem([line])]


def floor_for(floors, title, year=""):
    """The minimum score set for a matched show or movie, or None. A floor with a year only fits that year, and is
    preferred to one for the title alone; lines that cannot be read are ignored."""
    found = None
    for line in floors:
        try:
            name, wanted, score = parse_floor(line)
        except ValueError:
            continue
        if name.casefold() != title.strip().casefold() or (wanted and wanted != year):
            continue
        if found is None or (wanted and not found[0]):
            found = (wanted, score)
    return None if found is None else found[1]


def matched_title(item):
    """(title, year) of what a file was matched to: the show for TV, the movie for a film."""
    if item.kind == "tv":
        return item.values.get("series", ""), str(item.values.get("series_year", "") or "")
    return item.values.get("title", ""), item.values.get("date", "")[:4]


def match_words(item):
    """The match as a person reads it: "Dune (2021)" or "Show S01E02"; "" when there is none."""
    title, year = matched_title(item)
    if not title:
        return ""
    if item.kind == "tv":
        return f"{title} S{item.season:02d}E{item.episode:02d}"
    return f"{title} ({year})" if year else title


def layout(settings):
    """The folder templates from Settings → Saving files, with the defaults for any left empty."""
    chosen = appsettings.folder_layout(settings)
    return replace(chosen, movie=chosen.movie.strip() or DEFAULT_MOVIE_FOLDERS, tv=chosen.tv.strip() or DEFAULT_TV_FOLDERS)


@dataclass
class PassResult:
    applied: list = field(default_factory=list)  # (old path, new path, warnings)
    left: list = field(default_factory=list)  # (path, why it was left)
    failed: list = field(default_factory=list)  # (path, error)
    waiting: int = 0  # files changed too recently to touch yet
    set_aside: int = 0  # files an earlier look left that have not changed since
    listed: int = 0  # files in the window's list, which are left to you
    problem: str = ""  # why the pass did not run at all
    dry_run: bool = False  # nothing was changed or set aside; `preview` says what would have happened
    preview: list = field(default_factory=list)  # PreviewEntry, in the order the files were decided
    files: list = field(default_factory=list)  # what plugins are told of each applied file (plugin_events.file_details)

    def summary(self):
        if self.problem:
            return self.problem
        if self.dry_run:
            return self.preview_summary()
        parts = []
        if self.applied:
            parts.append(plural(len(self.applied), "applied {v0} file", "applied {v0} files").format(v0=len(self.applied)))
        if self.left:
            parts.append(plural(len(self.left), "left {v0} for you to check", "left {v0} for you to check").format(v0=len(self.left)))
        if self.failed:
            parts.append(plural(len(self.failed), "{v0} failed", "{v0} failed").format(v0=len(self.failed)))
        if self.waiting:
            parts.append(plural(self.waiting, "{v0} still being written", "{v0} still being written").format(v0=self.waiting))
        if self.set_aside:
            parts.append(plural(self.set_aside, "{v0} set aside earlier", "{v0} set aside earlier").format(v0=self.set_aside))
        if self.listed:
            parts.append(plural(self.listed, "{v0} in your list", "{v0} in your list").format(v0=self.listed))
        return tr("Automation: {v0}.").format(v0=", ".join(parts)) if parts else tr("Automation: nothing new.")

    def counts(self):
        return {outcome: sum(entry.outcome == outcome for entry in self.preview) for outcome in OUTCOMES}

    def preview_summary(self):
        counts = self.counts()
        if not self.preview:
            return tr("Automation: nothing new. Nothing was changed.")
        parts = [plural(counts["apply"], "would apply {v0} file", "would apply {v0} files").format(v0=counts["apply"]),
                 plural(counts["leave"], "would leave {v0} for you to check", "would leave {v0} for you to check").format(v0=counts["leave"]),
                 plural(counts["skip"], "would skip {v0}", "would skip {v0}").format(v0=counts["skip"])]
        return tr("Automation: {v0}. Nothing was changed.").format(v0=", ".join(parts))

    def report_text(self):
        """The dry run as plain text, one file to a line, for copying or saving."""
        lines = [self.summary(), ""]
        for entry in self.preview:
            parts = [outcome_words(entry.outcome), str(entry.path)]
            if entry.match:
                parts.append(entry.match + (tr(", score {v0}").format(v0=entry.score) if entry.score is not None else ""))
            if entry.why:
                parts.append(entry.why)
            lines.append(" | ".join(parts))
        return "\n".join(lines) + "\n"


@dataclass
class PreviewEntry:
    path: Path
    outcome: str  # "apply", "leave" (for you to check), or "skip"
    match: str = ""  # such as "Dune (2021)" or "Show S01E02"
    score: int | None = None
    why: str = ""


OUTCOMES = ("apply", "leave", "skip")


def outcome_words(outcome):
    """What a dry run would do with a file, as a person reads it."""
    return {"apply": tr("Would apply"), "leave": tr("Would leave for you to check"), "skip": tr("Would skip")}[outcome]


# How long a file left alone is skipped while it does not change.
REMEMBER_FOR = 24 * 60 * 60


class Memory:
    """The files a pass left alone, with their size, when, and why, so later passes skip them until they change or a
    day has passed."""

    def __init__(self, path):
        self.path = path
        try:
            self.left = json.loads(path.read_text(encoding="utf-8")).get("left", {})
        except (OSError, ValueError, AttributeError):
            self.left = {}

    @staticmethod
    def stamp(path):
        status = path.stat()
        return [status.st_size, status.st_mtime_ns]

    def unchanged(self, path, now=None):
        entry = self.left.get(path_key(path))
        # [size, modified, when] or, since 1.10.5, [size, modified, when, why].
        if not entry or len(entry) not in (3, 4) or (time.time() if now is None else now) - entry[2] > REMEMBER_FOR:
            return False
        try:
            return entry[:2] == self.stamp(path)
        except OSError:
            return False

    def remember(self, path, now=None, why=""):
        try:
            self.left[path_key(path)] = self.stamp(path) + [time.time() if now is None else now, why]
        except OSError:
            pass

    def reason(self, path):
        """(when, why) a file was set aside; why is "" for one set aside before 1.10.5 kept it."""
        entry = self.left.get(path_key(path)) or [0, 0, 0]
        return entry[2], (entry[3] if len(entry) > 3 else "")

    def save(self):
        # Forget files that are gone, so the record does not grow for ever.
        self.left = {key: value for key, value in self.left.items() if Path(key).exists()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"left": self.left}, indent=1), encoding="utf-8")


class Owner:
    """Only one MediaFlo at a time runs automation and shows the tray icon, so two never apply the same file: the one
    holding this lock, which the window and mediaflo-cli watch both take. A lock left by a MediaFlo that has ended is
    taken over."""

    def __init__(self):
        self.lock = None

    def claim(self):
        if self.lock is None:
            from PySide6.QtCore import QLockFile

            path = appsettings.state_root() / "automation.lock"
            path.parent.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(path))
            if lock.tryLock(0):
                self.lock = lock
        return self.lock is not None

    def release(self):
        if self.lock is not None:
            self.lock.unlock()
            self.lock = None


def memory_path():
    return appsettings.state_root() / "automation.json"


def forget_set_aside():
    """Have the next look try the files earlier looks set aside, as if they were new."""
    memory = Memory(memory_path())
    memory.left = {}
    memory.save()


def clock(moment):
    return time.strftime("%H:%M", time.localtime(moment))


def candidates(chosen, destination, skip, memory, now, *, bypass_settle=None):
    """The videos in the watched folders a pass should look at, and the ones it leaves this time as [(path, state,
    why)]: "settling" while still being written, "listed" when in `skip`, and "set_aside" when an earlier look left it
    and it has not changed. Files already in the save location are left alone without a word, unless they are in a
    watched folder inside it, such as Media/Inbox."""
    destination = Path(destination).absolute()
    skip = {path_key(path) for path in skip}
    bypass_key = path_key(bypass_settle) if bypass_settle is not None else None
    ready, others, seen = [], [], set()
    for folder in (Path(folder).absolute() for folder in chosen.folders):
        if not folder.is_dir():
            continue
        inbox = destination in folder.parents
        videos = collect([folder])
        # Subtitles a video here links, or may once matched, go with it; the rest, such as ones read from a disc after
        # its video was put away, are matched and moved on their own, as the window lists them on their own.
        subtitles = [path for path in collect_sidecars([folder]) if sidecar_kind(path) == "subtitle"]
        lone = unlinked_sidecars(subtitles, [guess_cached(path) for path in videos]) if subtitles else []
        for path in videos + lone:
            key = path_key(path)
            if key in seen:
                continue
            seen.add(key)
            absolute = path.absolute()
            if not inbox and (absolute == destination or destination in absolute.parents):
                continue
            if key in skip:
                others.append((path, "listed", tr("Automation leaves the files in your list to you.")))
                continue
            if memory.unchanged(path, now):
                when, why = memory.reason(path)
                others.append((path, "set_aside", tr("Set aside at {v0}: {v1}").format(v0=clock(when), v1=why) if why
                               else tr("Set aside at {v0}").format(v0=clock(when))))
                continue
            try:
                changed = path.stat().st_mtime
            except OSError:
                continue
            # A time further ahead than the wait is a clock that is off, as on some network drives, not a file being
            # written; waiting for it would wait for ever.
            wait = chosen.settle * 60
            if key != bypass_key and -wait < changed - now <= wait:
                others.append((path, "settling", tr("Looked at after {v0}").format(v0=clock(changed + wait))))
                continue
            ready.append(path)
    return ready, others


def upload_applied(settings, items, destination, out=lambda text: None, background=False):
    """Upload what was just applied through the plugin chosen in Settings → Saving files, with no one to answer its
    questions. `background` is true when MediaFlo keeps running, so the plugin may queue the files. Returns each item's
    warnings."""
    if not settings.value(plugin_upload.SETTING, "", type=str):
        return [[] for _ in items]
    try:
        plugin = plugin_upload.selected_plugin(settings, configured_plugins(settings, appsettings.state_root() / "plugins"))
        if plugin is None:
            raise ValueError(tr("the upload plugin chosen in Settings → Saving files is not available."))
        options = plugin_upload.selected_options(settings, plugin)
        module = plugin_upload.load_upload(plugin)
    except (OSError, ValueError, RuntimeError) as error:
        return [[tr("Not uploaded: {v0}").format(v0=error)] for _ in items]

    said = [""]

    def report(status, _fraction, _speed):
        if status != said[0]:
            said[0] = status
            out(status)

    host = plugin_upload.UploadHost(plugin, report, background=background)
    return plugin_upload.upload_applied(plugin, module, options,
                                        [item.undo_log for item in items], destination, host)


def run_pass(settings, skip=(), out=lambda text: None, now=None, memory=None, chosen=None,
             report=lambda path, state, why="": None, *, bypass_settle=None, background=False, dry_run=False):
    """Look through the watched folders once and apply what can be applied with confidence. `skip` holds files not to
    touch, such as the ones in the window's list; `chosen` replaces the options in Settings. `report(path, state, why)`
    is told as each file moves through the pass: "settling" (still being written), "listed", "set_aside", "queued",
    "matching", "applying", "applied" (`why` is where it went), "left", or "failed". `bypass_settle` skips only the
    modified-time wait for one path during this pass. With `dry_run`, or when the options say to only report, nothing
    is applied, moved, written, uploaded, or recorded in Memory, so a later pass still looks at every file; each file
    is reported as "would_apply", "would_leave", or "would_skip", and the PassResult's `preview` lists them. Returns a
    PassResult."""
    from .cli import apply_options, match_items, preview, read_details

    chosen = chosen or options(settings)
    dry = dry_run or chosen.report_only
    result = PassResult(dry_run=dry)
    destination = settings.value("output/directory", "", type=str).strip()
    if not destination:
        result.problem = tr("Automation needs a save location; choose one in Settings → Saving files.")
        return result
    if save_location_problem(destination):
        result.problem = tr("Automation is waiting for the save location: {v0}").format(v0=save_location_problem(destination))
        return result
    if not chosen.folders:
        result.problem = tr("Automation has no folders to watch; add them in Settings → Automation.")
        return result
    memory = memory or Memory(memory_path())
    paths, others = candidates(chosen, destination, skip, memory, time.time() if now is None else now,
                               bypass_settle=bypass_settle)
    states = [state for _, state, _ in others]
    result.waiting, result.set_aside, result.listed = states.count("settling"), states.count("set_aside"), states.count("listed")

    def decide(path, outcome, why="", match="", score=None):
        """Say what a dry run would do with a file."""
        result.preview.append(PreviewEntry(path, outcome, match, score, why))
        report(path, f"would_{outcome}", why if not match else (f"{match}: {why}" if why else match))
        out(f"{outcome_words(outcome)}: {path.name}" + (f" ({match})" if match else "") + (f": {why}" if why else ""))

    reasons = {"settling": tr("still changing within the Wait time. {v0}"), "set_aside": tr("already handled. {v0}"), "listed": "{v0}"}
    for path, state, why in others:
        if dry:
            decide(path, "skip", reasons[state].format(v0=why))
        else:
            report(path, state, why)
    everything = list(map(guess, paths))
    guessed = [item for item in everything if (chosen.tv if item.kind == "tv" else chosen.movies)]
    if dry:
        for item in everything:
            if all(item is not other for other in guessed):
                decide(item.path, "skip", tr("TV episodes are turned off in Settings → Automation.") if item.kind == "tv"
                       else tr("Movies are turned off in Settings → Automation."))
    for item in guessed:
        report(item.path, "queued")
    items = []
    for item in guessed:
        path = item.path
        if sidecar_kind(path):
            items.append(item)
            continue
        try:
            read_existing(item)
        except Exception as error:
            if dry:
                decide(path, "skip", tr("it could not be read: {v0}").format(v0=error))
                continue
            result.failed.append((path, str(error)))
            report(path, "failed", str(error))
            memory.remember(path, why=str(error))
            continue
        item.values = item.existing.copy()
        items.append(item)
    if not items:
        if not dry:
            memory.save()
        return result
    notes = {}
    tops = {}
    floors = chosen.floors
    lowest = min([chosen.min_score, *floor_scores(floors)])

    def note(text):
        out(text)
        # match_items reports skipped files as "✗ name: why" or "? name: why"; keep the reason for the list.
        name, _, why = text[2:].partition(": ")
        notes[name] = why

    # The score chosen in Settings decides which top results are taken, whatever their titles; a title's own minimum
    # may be lower, so the least of them lets those through to be judged once their title is known.
    arguments = SimpleNamespace(source=None, auto=True, accept_weak=False, min_score=lowest, json=False,
                                episode_order=None, sidecar=False, here=False, replace=False)

    def below(score, needed, title, year, own):
        if own:
            return tr("its top match scored {v0}, below the {v1} set for {v2}").format(v0=score, v1=needed, v2=title)
        return tr("its top match scored {v0}, below the {v1} set in Settings").format(v0=score, v1=needed)

    def skipped(item, top):
        tops[id(item)] = top
        own = floor_for(floors, top.title, str(top.year or ""))
        if own is not None or lowest != chosen.min_score:
            notes[item.path.name] = below(top.score, chosen.min_score if own is None else own, top.title, "", own is not None)

    matched = match_items(items, settings, arguments, note, starting=lambda item: report(item.path, "matching"), skipped=skipped)
    confident, decided_by_floor = [], {}
    for item in matched:
        title, year = matched_title(item)
        own = floor_for(floors, title, year)
        needed = chosen.min_score if own is None else own
        if own is not None:
            decided_by_floor[id(item)] = own
        if item.match_score >= needed:
            confident.append(item)
        else:
            notes[item.path.name] = below(item.match_score, needed, title, year, own is not None)
    matched_ids = {id(item) for item in confident}
    for item in items:
        if id(item) not in matched_ids:
            why = notes.get(item.path.name) or tr("no match it was sure of")
            if dry:
                top = tops.get(id(item))
                if item.matched:
                    decide(item.path, "leave", why, match_words(item), item.match_score)
                elif top is not None:
                    decide(item.path, "leave", why, top.title + (f" ({top.year})" if top.year else ""), top.score)
                else:
                    decide(item.path, "skip", tr("no match found. {v0}").format(v0=notes.get(item.path.name, "")).strip())
                continue
            result.left.append((item.path, why))
            report(item.path, "left", why)
            memory.remember(item.path, why=why)
    if not confident:
        if not dry:
            memory.save()
        return result
    apply = apply_options(settings, arguments)
    # Without tags in the video, its artwork is always saved beside it.
    apply.update(destination=destination, layout=layout(settings),
                 sidecar=settings.value("artwork/save_sidecar", False, type=bool) or not apply["embed"])
    index = apply["layout"].index
    naming = appsettings.naming(settings)
    for item in confident:
        report(item.path, "queued", tr("matched; waiting to be applied"))
    for item in confident:
        # The labels chosen for its kind, in its new name as More ▾ → Labels would put them.
        labels = chosen.tv_labels if item.kind == "tv" else chosen.movie_labels
        if labels:
            item.labels = tuple(labels)
            read_details(item, naming)
            try:
                item.filename = proposed_filename(item, *naming)
            except ValueError:
                pass
        # A show or movie already in the library stays with it; the default collection is for new ones.
        if index is None or index.existing_parts(item) is None:
            item.collection = (chosen.tv_collection if item.kind == "tv" else chosen.movie_collection) or item.collection
    peers = [replace(item, values=item.values.copy()) for item in items]
    rows = preview(confident, peers, apply, out, False)
    backup = appsettings.state_root() / "recovery" if settings.value("output/write_in_place", True, type=bool) else None
    logs, applied_items = [], []
    for item, plan, error in rows:
        if dry:
            match = match_words(item)
            if plan is None:
                decide(item.path, "leave", error, match, item.match_score)
            else:
                own = decided_by_floor.get(id(item))
                decide(item.path, "apply", tr("its score is at or above the {v0} set for this title").format(v0=own) if own is not None else "",
                       match, item.match_score)
            continue
        if plan is None:
            result.left.append((item.path, error))
            report(item.path, "left", error)
            memory.remember(item.path, why=error)
            continue
        original = item.path
        report(original, "applying")
        try:
            subtitle_paths = [old for old, _ in plan.subtitle_moves] + ([item.path] if item.path.suffix.lower() == ".srt" else [])
            warnings = apply_item(item, apply["sidecar"], apply["subtitles"], apply["subtitle_options"], peers,
                                  apply["destination"], apply["layout"], apply["nfo"], backup, [], fast_start=apply["fast_start"],
                                  embed=apply["embed"], strip=apply.get("strip", False))
            if apply["subtitles"] and appsettings.clean_on_apply(settings):
                warnings += clean_applied(item.undo_log, subtitle_paths, appsettings.cleanup_fixes(settings), appsettings.cleanup_options(settings))
            logs.append(item.undo_log)
            applied_items.append(item)
            result.applied.append((original, item.path, warnings))
            result.files.append(plugin_events.safe_file_details(item, original, item.path))
            report(original, "applied", str(item.path))
            out(f"✓ {original.name} → {item.path}")
        except Exception as error:
            result.failed.append((original, str(error)))
            report(original, "failed", str(error))
            memory.remember(original, why=str(error))
            out(f"✗ {original.name}: {error}")
    if logs:
        from . import library
        from .artwork import write_server_artwork
        from .cli import history

        # Posters and the other artwork chosen in Settings, as Apply in the window saves them; Undo removes them too.
        posters, kinds = appsettings.poster_kinds(settings), appsettings.art_kinds(settings)
        if posters or kinds:
            art_warnings = write_server_artwork(applied_items, apply["layout"], appsettings.source_keys(settings),
                                                appsettings.language_settings(settings), {}, posters, kinds, appsettings.art_names(settings))
            result.applied = [(old, new, warnings + art_warnings.get(id(item), []))
                              for (old, new, warnings), item in zip(result.applied, applied_items)]
        upload_warnings = upload_applied(settings, applied_items, destination, out, background)
        result.applied = [(old, new, warnings + extra) for (old, new, warnings), extra in zip(result.applied, upload_warnings)]
        # Files whose local copies were removed after they were uploaded have nothing left here to undo or list.
        kept = [not item.undo_log.get("local_removed") for item in applied_items]
        logs = [log for log, keep in zip(logs, kept) if keep]
        library.record_applied(destination, [new for (_, new, _), keep in zip(result.applied, kept) if keep])
        if logs:
            history(settings).record(plural(len(logs), "Automatically applied {v0} file", "Automatically applied {v0} files").format(v0=len(logs)), logs)
    if not dry:
        memory.save()
    return result

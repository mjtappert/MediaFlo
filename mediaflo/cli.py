"""MediaFlo on the command line: scan, match, batch rename, and undo, with the same settings, API keys, naming, and
Undo history as the window. In a terminal, results are picked with the arrow keys and files ticked with Space;
--auto and --yes make the same choices without asking, for scripts."""

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

from . import __version__, appsettings, metadata_cache
from .batch_rename import rename_entry, rename_plan
from .fileops import error_text
from .core import (SOURCE_NAMES, apply_item, apply_steps, change_summary, collect, collect_sidecars,
                   fetch_candidate, guess, path_key, plan_apply, proposed_filename, read_existing, unlinked_sidecars, uses_media)
from .history import History, blocked_by, undo_steps
from .subtitle_cleanup import FIXES, clean, clean_applied, encoded, name_language
from .i18n import plural
from .matching import fetch_first, gather_candidates, make_clients, set_match, use_candidate_identity
from .providers import make_client

CONFIDENCE_WORDS = {"exact": "exact title", "close": "similar title", "weak": "different title"}


class Stop(Exception):
    """Ends the command with a message and an exit code."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def interactive():
    # A window started without a console, as on Windows, has no stdin or stdout at all. The questions are asked with
    # questionary, which some systems' packages leave out; without it, mediaflo-cli works as with --auto.
    if not all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout)):
        return False
    import importlib.util

    return importlib.util.find_spec("questionary") is not None


def load_items(paths):
    """The videos in `paths`, and the subtitles and thumbnails no video claims, read as the window reads them."""
    missing = [str(path) for path in paths if not Path(path).exists()]
    if missing:
        raise Stop("Not found: " + ", ".join(missing))
    items, problems = [], []
    for path in collect(paths):
        item = guess(path)
        try:
            read_existing(item)
        except Exception as error:
            problems.append(f"{path.name}: {error}")
            continue
        item.values = item.existing.copy()
        items.append(item)
    items += [guess(path) for path in unlinked_sidecars(collect_sidecars(paths), items, chosen=paths)]
    return items, problems


def search_text(item):
    if item.kind == "tv":
        return f"TV · {item.query or '?'} S{item.season:02d}E{item.episode:02d}"
    return f"Movie · {item.query or '?'}"


def candidate_text(item, candidate):
    year = f" ({candidate.year})" if candidate.year else ""
    episode = ""
    if candidate.inferred:
        episode = f" S{candidate.inferred[2]:02d}E{candidate.inferred[3]:02d}"
    elif item.kind == "tv":
        episode = f" S{item.season:02d}E{item.episode:02d}"
    return f"{candidate.title}{year}{episode} · {SOURCE_NAMES.get(candidate.source, candidate.source)} · {CONFIDENCE_WORDS.get(candidate.confidence, '')} · score {candidate.score}"


def ask(question):
    """Ask a questionary question; Ctrl+C stops the command instead of returning None."""
    try:
        return question.unsafe_ask()
    except KeyboardInterrupt:
        raise Stop("Stopped. Nothing more was changed.", 130) from None


def choose_candidate(item, candidates):
    """The result to use for `item`, "search" to search again with another title, or None to skip it."""
    import questionary

    choices = [questionary.Choice(candidate_text(item, candidate), value=candidate) for candidate in candidates]
    choices += [questionary.Choice("Search with a different title…", value="search"), questionary.Choice("Skip this file", value=None)]
    return ask(questionary.select(f"{item.path.name}  ({search_text(item)})", choices=choices,
                                  instruction="(↑/↓ to move, Enter to pick)"))


def read_details(item, naming):
    """Read the video details a template or label asks for, and propose the name again with them."""
    templates = list(naming[1].values())
    if item.media is not None or not any(map(uses_media, [*templates, *item.labels])):
        return
    from .properties import read_media_details

    item.media = read_media_details(item.path) or {}
    try:
        item.filename = proposed_filename(item, *naming)
    except ValueError:
        pass


def match_items(items, settings, args, out, starting=lambda item: None, skipped=lambda item, top: None):
    """Match each file, asking which result to use or taking the top one with --auto. Returns the matched files.
    `starting(item)` is called as each file's turn comes, and `skipped(item, top)` with the top result of one left
    unmatched for scoring below --min-score."""
    keys = appsettings.source_keys(settings)
    if args.source:
        if args.source not in keys:
            if args.source in ("tmdb", "tvdb"):
                raise Stop(f"Add your {SOURCE_NAMES[args.source]} API key in MediaFlo's Settings → Matching & metadata first.")
            raise Stop(f"Unknown source {args.source}. Sources you can use: {', '.join(keys)}.")
        keys = {args.source: keys[args.source]}
    languages = appsettings.language_settings(settings)
    clients, tvmaze = make_clients(keys, languages), appsettings.tvmaze_stills(settings, languages)
    by_title, naming = appsettings.match_episodes_by_title(settings), appsettings.naming(settings)
    asking = interactive() and not args.auto and not args.json
    matched = []
    for item in items:
        starting(item)
        while True:
            _, candidates, error = gather_candidates(clients, item, by_title)
            if not candidates:
                out(f"✗ {item.path.name}: {error or 'No matches found'}")
                choice = None
                if asking:
                    import questionary

                    choice = ask(questionary.select(f"{item.path.name}: no matches", choices=[
                        questionary.Choice("Search with a different title…", value="search"), questionary.Choice("Skip this file", value=None)]))
            elif asking:
                choice = choose_candidate(item, candidates)
            elif getattr(args, "min_score", None) is not None:
                choice = candidates[0] if candidates[0].score >= args.min_score else None
                if choice is None:
                    out(f"? {item.path.name}: skipped, the top result ({candidates[0].title}) scored {candidates[0].score}, below {args.min_score}.")
                    skipped(item, candidates[0])
            elif candidates[0].confidence in ("exact", "close") or args.accept_weak:
                choice = candidates[0]
            else:
                out(f"? {item.path.name}: skipped, the top result has a different title ({candidates[0].title}). Use --accept-weak to take it.")
                choice = None
            if choice != "search":
                break
            import questionary

            item.query = ask(questionary.text("Title to search for:", default=item.query)).strip() or item.query
        if choice is None:
            continue
        orders, kind = appsettings.episode_orders(settings), args.episode_order or appsettings.episode_order_kind(settings)
        try:
            if asking:
                result = fetch_candidate(clients[choice.source], item, choice, tvmaze, orders, kind)
            else:
                # Taken on its own, the top result gives way to the next with the same title if it lacks the episode.
                choice, result = fetch_first(clients, item, candidates, tvmaze, orders, kind)
        except Exception as error:
            out(f"✗ {item.path.name}: {clients[choice.source].redact(error)}")
            continue
        use_candidate_identity(item, choice)
        item.match_source = choice.source
        set_match(item, result, naming)
        if result[7]:
            out(f"⚠ {item.path.name}: {result[7]}")
        item.match_confidence, item.match_score = choice.confidence, choice.score
        item.match_reasons = choice.reasons
        read_details(item, naming)
        matched.append(item)
    return matched


def apply_options(settings, args):
    destination = settings.value("output/directory", "", type=str)
    moving = bool(destination) and settings.value("output/move_files", True, type=bool) and not args.here
    return {"sidecar": args.sidecar, "subtitles": settings.value("subtitles/rename", True, type=bool),
            "subtitle_options": appsettings.subtitle_options(settings), "destination": destination if moving else "",
            "layout": appsettings.folder_layout(settings) if moving else None,
            "nfo": appsettings.writes_nfo(settings), "replace": args.replace,
            "fast_start": appsettings.keep_fast_start(settings), "embed": appsettings.embeds(settings),
            "strip": appsettings.strips_embedded(settings)}


def preview(items, peers, options, out, verbose):
    """Print what applying will do to each file. Returns [(item, plan or None, error)]."""
    rows, listings, claimed = [], {}, set()
    for item in items:
        try:
            plan = plan_apply(item, options["sidecar"], options["subtitles"], options["subtitle_options"], peers,
                              options["destination"], options["layout"], listings, replace=options["replace"],
                              fast_start=options["fast_start"], embed=options.get("embed", True), strip=options.get("strip", False))
            # Two files going to one place would otherwise have the second replace the first.
            keys = {path_key(path) for path in [plan.target, *(new for _, new in plan.subtitle_moves)]}
            if keys & claimed:
                raise FileExistsError(f"Another file goes to the same place: {plan.target.name}")
            claimed |= keys
        except (OSError, ValueError) as error:
            rows.append((item, None, str(error)))
            out(f"✗ {item.path.name}\n    {error}")
            continue
        steps = apply_steps(item, plan, options["nfo"])
        rows.append((item, plan, ""))
        out(f"✓ {item.path.name}\n    → {plan.target.name if plan.target.parent == item.path.parent else plan.target}\n    {change_summary(steps)}"
            + "".join(f"\n    ⚠ PERMANENTLY DELETES {path} (cannot be undone)" for path in plan.replaces))
        if verbose:
            out("".join(f"      - {text}\n" for _, text, _ in steps).rstrip("\n"))
    return rows


def pick_files(rows, message):
    """The files to go ahead with: all of them, or the ones left ticked in a checklist."""
    import questionary

    return ask(questionary.checkbox(message, choices=[questionary.Choice(f"{item.path.name} → {plan.target.name}", value=item, checked=True)
                                                      for item, plan, _ in rows], instruction="(Space to tick or untick, Enter to confirm)"))


def history(settings):
    return History(appsettings.state_root() / "history", appsettings.undo_retention(settings), appsettings.keep_fast_start(settings))


def command_scan(args):
    items, problems = load_items(args.paths)
    if args.json:
        print(json.dumps([{"file": str(item.path), "kind": item.kind, "title": item.query, "season": item.season,
                           "episode": item.episode} for item in items], ensure_ascii=False, indent=1))
    else:
        for item in items:
            print(f"{item.path.name}\n    {search_text(item)}")
        print(plural(len(items), "{v0} file", "{v0} files").format(v0=len(items)))
    for problem in problems:
        print("Could not read " + problem, file=sys.stderr)
    return 1 if problems else 0


def command_match(args):
    settings = appsettings.open_settings()
    metadata_cache.configure(settings)
    out = (lambda text: print(text, file=sys.stderr)) if args.json else print
    items, problems = load_items(args.paths)
    for problem in problems:
        out("Could not read " + problem)
    matched = match_items(items, settings, args, out)
    if not matched:
        out("Nothing was matched.")
        return 1
    for item in matched:
        item.collection = args.collection or item.collection
    options = apply_options(settings, args)
    peers = [replace(item, values=item.values.copy()) for item in items]
    out("")
    rows = preview(matched, peers, options, out, args.verbose)
    ready = [row for row in rows if row[1] is not None]
    failed = len(rows) - len(ready)
    chosen = []
    if args.dry_run or not ready:
        out("Nothing was changed.")
    elif args.yes:
        chosen = [item for item, _, _ in ready]
    elif interactive() and not args.json:
        chosen = pick_files(ready, "Apply which files?")
        picked = {id(item) for item in chosen}
        deleting = [path for item, plan, _ in ready if id(item) in picked for path in plan.replaces]
        if deleting:
            import questionary

            prompt = plural(len(deleting), "Permanently delete {v0} existing file at the destination? This cannot be undone.",
                            "Permanently delete {v0} existing files at the destination? This cannot be undone.").format(v0=len(deleting))
            if not ask(questionary.confirm(prompt, default=False)):
                chosen = []
                out("Nothing was changed.")
    else:
        out("Nothing was changed. Use --yes to apply without asking.")
    results, logs = [], []
    backup = appsettings.state_root() / "recovery" if settings.value("output/write_in_place", True, type=bool) else None
    plans = {id(item): plan for item, plan, _ in ready}
    for item in chosen:
        try:
            subtitle_paths = [old for old, _ in plans[id(item)].subtitle_moves] + ([item.path] if item.path.suffix.lower() == ".srt" else [])
            warnings = apply_item(item, options["sidecar"], options["subtitles"], options["subtitle_options"], peers,
                                  options["destination"], options["layout"], options["nfo"], backup, plans[id(item)].replaces,
                                  fast_start=options["fast_start"], embed=options.get("embed", True), strip=options.get("strip", False))
            if options["subtitles"] and appsettings.clean_on_apply(settings):
                warnings += clean_applied(item.undo_log, subtitle_paths, appsettings.cleanup_fixes(settings), appsettings.cleanup_options(settings))
            out(f"{'⚠' if warnings else '✓'} {Path(item.undo_log['original']).name} → {item.path.name}" + "".join(f"\n    {warning}" for warning in warnings))
            results.append((item, "done", warnings))
            logs.append(item.undo_log)
        except Exception as error:
            out(f"✗ {item.path.name}: {error_text(error)}")
            results.append((item, "failed", [error_text(error)]))
    if logs:
        history(settings).record(plural(len(logs), "Applied {v0} file", "Applied {v0} files").format(v0=len(logs)), logs)
    if args.json:
        done = {id(item): (status, notes) for item, status, notes in results}
        print(json.dumps([{"file": str(item.path), "new_name": plan.target.name if plan else None, "target": str(plan.target) if plan else None,
                           "match_score": item.match_score, "error": error or None, "result": done.get(id(item), ("not applied", []))[0],
                           "warnings": done.get(id(item), ("", []))[1]} for item, plan, error in rows], ensure_ascii=False, indent=1))
    return 1 if failed or any(status == "failed" for _, status, _ in results) else 0


def command_rename(args):
    settings = appsettings.open_settings()
    metadata_cache.configure(settings)
    items, problems = load_items(args.paths)
    for problem in problems:
        print("Could not read " + problem, file=sys.stderr)
    if not items:
        raise Stop("No files to rename.")
    subtitles = settings.value("subtitles/rename", True, type=bool) and not args.no_subtitles
    try:
        plan = rename_plan(items, args.pattern, args.step, subtitles, appsettings.subtitle_options(settings), items, not args.separate_numbers)
    except (OSError, ValueError) as error:
        raise Stop(str(error)) from None
    for entry in plan:
        print(f"{entry.item.path.name}\n    → {entry.target.name}" + "".join(f"\n    subtitle {old.name} → {new.name}" for old, new in entry.subtitles))
    if args.dry_run:
        print("Nothing was changed.")
        return 0
    if not args.yes:
        if not interactive():
            print("Nothing was changed. Use --yes to rename without asking.")
            return 0
        import questionary

        if not ask(questionary.confirm(plural(len(plan), "Rename {v0} file?", "Rename {v0} files?").format(v0=len(plan)), default=False)):
            print("Nothing was changed.")
            return 0
    logs, failed = [], False
    for entry in plan:
        old = entry.item.path
        try:
            warnings = rename_entry(entry)
        except OSError as error:
            print(f"✗ {old.name}: {error}. Stopped; the files after it were not renamed.", file=sys.stderr)
            failed = True
            break
        print(f"{'⚠' if warnings else '✓'} {old.name} → {entry.target.name}" + "".join(f"\n    {warning}" for warning in warnings))
        logs.append({"original": str(old), "current": str(entry.target), "created": [], "tags": None, "had_artwork": False, "artwork": None,
                     "renames": [(str(old), str(entry.target)), *((str(a), str(b)) for a, b in entry.subtitles)]})
    if logs:
        history(settings).record(plural(len(logs), "Renamed {v0} file", "Renamed {v0} files").format(v0=len(logs)), logs)
    return 1 if failed else 0


def subtitle_files(paths):
    """The SRT files in `paths`: files as given, and folders searched with their subfolders, in name order."""
    found = []
    for path in map(Path, paths):
        if path.is_dir():
            found += sorted(candidate for candidate in path.rglob("*") if candidate.suffix.lower() == ".srt" and candidate.is_file()
                            and not candidate.name.startswith(".mediaflo-"))
        elif path.suffix.lower() == ".srt" and path.is_file():
            found.append(path)
    return list(dict.fromkeys(found))


def frame_rates(text):
    """(from, to) from "25:23.976"."""
    try:
        first, second = (float(part) for part in text.split(":"))
    except ValueError:
        raise argparse.ArgumentTypeError("use FROM:TO, such as 25:23.976") from None
    return first, second


def command_clean_subtitles(args):
    settings = appsettings.open_settings()
    metadata_cache.configure(settings)
    files = subtitle_files(args.paths)
    if not files:
        raise Stop("No SRT subtitles found.")
    fixes = {key for value in args.fix or [] for key in value.split(",") if key} or appsettings.cleanup_fixes(settings)
    unknown = fixes - set(FIXES)
    if unknown:
        raise Stop(f"Unknown fix: {', '.join(sorted(unknown))}. Choose from {', '.join(FIXES)}.")
    options = appsettings.cleanup_options(settings)
    if args.shift or args.frame_rates:
        fixes.add("timing")
        options.update(shift_ms=round((args.shift or 0) * 1000), frame_rates=args.frame_rates)
    changed = []
    for path in files:
        try:
            data = path.read_bytes()
        except OSError as error:
            print(f"✗ {path.name}: {error}", file=sys.stderr)
            continue
        cleaned = clean(data, fixes, name_language(path), options=options)
        if not cleaned.changes:
            continue
        changed.append((path, data, cleaned))
        print(f"{path}\n    " + plural(len(cleaned.changes), "{v0} change", "{v0} changes").format(v0=len(cleaned.changes)))
        if args.verbose:
            for change in cleaned.changes:
                where = "file" if change.cue == 0 else f"#{change.cue}"
                print(f"      - {where} {FIXES[change.fix][0]}: {change.before!r} → {change.after!r}")
    if not changed:
        print("Nothing to change.")
        return 0
    if args.dry_run:
        print("Nothing was changed.")
        return 0
    if not args.yes:
        if not interactive():
            print("Nothing was changed. Use --yes to clean up without asking.")
            return 0
        import questionary

        if not ask(questionary.confirm(plural(len(changed), "Clean up {v0} subtitle file?", "Clean up {v0} subtitle files?").format(v0=len(changed)), default=False)):
            print("Nothing was changed.")
            return 0
    logs = []
    for path, data, cleaned in changed:
        try:
            temp = path.with_name(f".mediaflo-{path.name}")
            temp.write_bytes(encoded(cleaned, data))
            os.replace(temp, path)
        except OSError as error:
            print(f"✗ {path.name}: {error}", file=sys.stderr)
            continue
        print(f"✓ {path.name}")
        logs.append({"original": str(path), "current": str(path), "renames": [], "created": [],
                     "replaced": [{"path": str(path), "data": data}], "tags": None, "had_artwork": False, "artwork": None})
    if logs:
        history(settings).record(plural(len(logs), "Cleaned up {v0} subtitle file", "Cleaned up {v0} subtitle files").format(v0=len(logs)), logs)
    return 0 if len(logs) == len(changed) else 1


def command_fast_start(args):
    """Write the MP4s in the given files and folders that are not fast start again with their index first, with no
    match and nothing else changed."""
    from .inplace import DoesNotFit, NoRoom, fast_start, make_fast_start
    from .queue_flyout import size_words

    missing = [str(path) for path in args.paths if not Path(path).exists()]
    if missing:
        raise Stop("Not found: " + ", ".join(missing))
    videos = collect(args.paths)
    waiting = [path for path in videos if fast_start(path) is False]
    already = sum(1 for path in videos if fast_start(path))
    if not waiting:
        print(plural(already, "{v0} MP4 is fast start already.", "Every one of the {v0} MP4s is fast start already.").format(v0=already))
        return 0
    if args.dry_run:
        for path in waiting:
            print(path)
        print(plural(len(waiting), "{v0} file would be made fast start.", "{v0} files would be made fast start.").format(v0=len(waiting))
              + (" " + plural(already, "{v0} is fast start already.", "{v0} are fast start already.").format(v0=already) if already else ""))
        return 0
    failed = 0
    for path in waiting:
        try:
            make_fast_start(path)
            print(f"✓ {path}")
        except NoRoom as error:
            failed += 1
            print(f"✗ {path}: not enough free space: it needs {size_words(error.args[0])}, and {size_words(error.args[1])} is free", file=sys.stderr)
        except DoesNotFit:
            failed += 1
            print(f"✗ {path}: its layout cannot be changed, as for a fragmented MP4", file=sys.stderr)
        except OSError as error:
            failed += 1
            print(f"✗ {path}: {error}", file=sys.stderr)
    done = len(waiting) - failed
    print(plural(done, "Made {v0} file fast start.", "Made {v0} files fast start.").format(v0=done))
    return 1 if failed else 0


def command_watch(args):
    """Automatic mode without the window: look through the watched folders, apply what can be applied with confidence,
    and with no --once, wait and look again."""
    import time
    from dataclasses import replace as with_changes

    from .automation import Owner, options, run_pass

    settings = appsettings.open_settings()
    metadata_cache.configure(settings)
    owner = Owner()
    if not owner.claim():
        raise Stop("Automation is already running in another MediaFlo, in its window or another mediaflo-cli watch.")
    chosen = options(settings)
    if args.paths:
        chosen = with_changes(chosen, folders=tuple(str(Path(path).absolute()) for path in args.paths))
    if args.settle is not None:
        chosen = with_changes(chosen, settle=args.settle)
    interval = args.interval or chosen.interval
    while True:
        result = run_pass(settings, out=print, chosen=chosen)
        if result.problem:
            raise Stop(result.problem)
        for path, why in result.left:
            print(f"? {path.name}: left for you to check, {why}")
        print(result.summary())
        if args.once:
            return 1 if result.failed else 0
        try:
            time.sleep(interval * 60)
        except KeyboardInterrupt:
            raise Stop("Stopped watching.", 130) from None


def command_undo(args):
    settings = appsettings.open_settings()
    metadata_cache.configure(settings)
    store = history(settings)
    batches = store.batches()
    if not batches:
        print("There is nothing to undo.")
        return 0
    newest_first = list(reversed(batches))
    if args.list or not (args.last or args.change or interactive()):
        for batch in newest_first:
            names = ", ".join(Path(entry["original"]).name for entry in batch["entries"][:3]) + ("…" if len(batch["entries"]) > 3 else "")
            print(f"{batch['id'][:8]}  {batch['time'].replace('T', ' ')}  {batch['description']}  ({names})")
        return 0
    if args.last:
        batch = newest_first[0]
    elif args.change:
        found = [batch for batch in batches if batch["id"].startswith(args.change)]
        if len(found) != 1:
            raise Stop(f"No single change starts with {args.change}. See mediaflo-cli undo --list.")
        batch = found[0]
    else:
        import questionary

        batch = ask(questionary.select("Undo which change?", choices=[
            questionary.Choice(f"{batch['time'].replace('T', ' ')}  {batch['description']}", value=batch) for batch in newest_first],
            instruction="(↑/↓ to move, Enter to pick)"))
    blocker = blocked_by(batches).get(batch["id"])
    if blocker:
        raise Stop(f"Undo “{blocker['description']}” from {blocker['time'].replace('T', ' ')} first; it changed some of the same files.")
    print(f"{batch['description']} · {batch['time'].replace('T', ' ')}")
    for entry in batch["entries"]:
        print(f"  {Path(entry.get('current') or entry['original']).name}")
        for text, problem in undo_steps(entry):
            print(f"    {'⚠ ' if problem else '- '}{text}")
    if not args.yes:
        if not interactive():
            print("Nothing was changed. Use --yes to undo without asking.")
            return 0
        import questionary

        if not ask(questionary.confirm("Undo this change?", default=False)):
            print("Nothing was changed.")
            return 0
    description, problems = store.undo(batch["id"])
    for problem in problems:
        print("⚠ " + problem, file=sys.stderr)
    print(f"Undid “{description}”.")
    return 1 if problems else 0


def score_value(text):
    score = int(text) if text.strip().isdigit() else -1
    if not 0 <= score <= 100:
        raise argparse.ArgumentTypeError("give a whole number from 0 to 100")
    return score


class VersionAction(argparse.Action):
    """MediaFlo's version on the first line, which build checks read, then the Python and Qt it runs on."""

    def __init__(self, option_strings, dest=argparse.SUPPRESS, default=argparse.SUPPRESS, help="show MediaFlo's version and what it runs on"):
        super().__init__(option_strings, dest=dest, default=default, nargs=0, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        from . import runtime
        print(f"MediaFlo {__version__}\n{runtime.summary()}")
        parser.exit()


def parser():
    main = argparse.ArgumentParser(prog="mediaflo-cli", description="Match, rename, and tag movies and TV episodes with MediaFlo's settings.")
    main.add_argument("--version", action=VersionAction)
    commands = main.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="list the files MediaFlo finds and how it reads their names")
    scan.add_argument("paths", nargs="+", help="files or folders; folders are searched with their subfolders")
    scan.add_argument("--json", action="store_true", help="print the list as JSON")
    scan.set_defaults(run=command_scan)
    match = commands.add_parser("match", help="match files, preview the changes, and apply them")
    match.add_argument("paths", nargs="+", help="files or folders; folders are searched with their subfolders")
    match.add_argument("--auto", action="store_true", help="take each file's top result instead of asking")
    match.add_argument("--accept-weak", action="store_true", help="with --auto, also take a top result whose title differs")
    match.add_argument("--min-score", type=score_value, metavar="0-100",
                       help="with --auto, take a top result only when its match score is at least this, whatever its title; see Settings → Automation")
    match.add_argument("--source", help="search only this source: tmdb, tvdb, tvmaze, or a metadata plugin's ID")
    match.add_argument("--dry-run", action="store_true", help="only show what would change")
    match.add_argument("--yes", action="store_true", help="apply every file that can be applied, without asking")
    match.add_argument("--here", action="store_true", help="keep files in their folders instead of moving them to the save location")
    match.add_argument("--replace", action="store_true",
                       help="permanently delete files already at the destination and put the new ones in their place; this cannot be undone")
    match.add_argument("--episode-order", choices=["aired", "dvd", "absolute"],
                       help="the kind of episode order TV files are numbered in (default: Settings → Matching & metadata); a show with an order chosen in MediaFlo keeps it")
    match.add_argument("--collection", help="the collection to move the files into, such as Main, Kids, or Anime (see Settings → Saving files)")
    match.add_argument("--sidecar", action="store_true", help="also save the artwork as an image beside each file")
    match.add_argument("--verbose", "-v", action="store_true", help="list every change for each file")
    match.add_argument("--json", action="store_true", help="print the results as JSON; implies --auto")
    match.set_defaults(run=command_match)
    rename = commands.add_parser("rename", help="rename files with a pattern, as Batch rename does")
    rename.add_argument("paths", nargs="+", help="files or folders, numbered in name order")
    rename.add_argument("--pattern", required=True, help='new name without the extension, such as "Show - S01E<Inc Nr:01>"; <Original> is the old name')
    rename.add_argument("--step", type=int, default=1, help="how much the counter goes up per file (default 1)")
    rename.add_argument("--no-subtitles", action="store_true", help="leave linked subtitles alone")
    rename.add_argument("--separate-numbers", action="store_true", help="number each subtitle language on its own")
    rename.add_argument("--dry-run", action="store_true", help="only show the new names")
    rename.add_argument("--yes", action="store_true", help="rename without asking")
    rename.set_defaults(run=command_rename)
    cleanup = commands.add_parser("clean-subtitles", help="fix common errors in SRT subtitles, as Clean up subtitles does")
    cleanup.add_argument("paths", nargs="+", help="SRT files or folders; folders are searched with their subfolders")
    cleanup.add_argument("--fix", action="append", metavar="FIX",
                         help=f"a fix to run, or several separated by commas (default: the ones last used in Fix common errors). One of: {', '.join(FIXES)}")
    cleanup.add_argument("--shift", type=float, metavar="SECONDS", help="move every subtitle later, or earlier if negative")
    cleanup.add_argument("--frame-rates", type=frame_rates, metavar="FROM:TO", help="convert times between frame rates, such as 25:23.976")
    cleanup.add_argument("--dry-run", action="store_true", help="only show what would change")
    cleanup.add_argument("--yes", action="store_true", help="clean up without asking")
    cleanup.add_argument("--verbose", "-v", action="store_true", help="list every change")
    cleanup.set_defaults(run=command_clean_subtitles)
    faststart = commands.add_parser("fast-start", help="write MP4s again with their index first, so they play while they download; no match needed")
    faststart.add_argument("paths", nargs="+", help="files and folders; folders are looked through with their subfolders")
    faststart.add_argument("--dry-run", action="store_true", help="only list the files that would be written again")
    faststart.set_defaults(run=command_fast_start)

    watch = commands.add_parser("watch", help="apply new files in the watched folders on their own, as automation in the window does")
    watch.add_argument("paths", nargs="*", help="folders to watch instead of the ones in Settings → Automation")
    watch.add_argument("--once", action="store_true", help="look once and stop, for a scheduled task")
    watch.add_argument("--interval", type=int, metavar="MINUTES", help="minutes between looks (default: Settings → Automation)")
    watch.add_argument("--settle", type=int, metavar="MINUTES", help="leave files changed in the last this many minutes")
    watch.set_defaults(run=command_watch)

    undo = commands.add_parser("undo", help="undo a change made in MediaFlo or here")
    undo.add_argument("change", nargs="?", help="the start of a change's ID, from --list")
    undo.add_argument("--list", action="store_true", help="list the changes that can be undone, newest first")
    undo.add_argument("--last", action="store_true", help="undo the most recent change")
    undo.add_argument("--yes", action="store_true", help="undo without asking")
    undo.set_defaults(run=command_undo)
    return main


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        # A console that cannot show ✓ or → shows a placeholder instead of stopping the command.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parser().parse_args(argv)
    if getattr(args, "json", False):
        args.auto = True
    appsettings.identify_app()
    try:
        return args.run(args)
    except Stop as stop:
        print(stop, file=sys.stderr)
        return stop.code


if __name__ == "__main__":
    sys.exit(main())

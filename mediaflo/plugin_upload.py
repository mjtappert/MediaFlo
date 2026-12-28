"""Hand the files Apply and Automation just wrote to a plugin's upload adapter, which copies them somewhere else, such
as to a server. Undo changes only the files on this computer; uploaded copies stay where the plugin put them."""

import concurrent.futures
import importlib.util
import os
import re
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from . import appsettings, keystore
from .i18n import tr

SETTING = "plugins/upload"
TARGET_SETTING = "plugins/uploadTarget"
# What each upload plugin keeps while MediaFlo runs, such as servers trusted for this session only.
_MEMORY = {}
# What each upload plugin is doing in the background, by identifier: (name, text), set with UploadHost.activity().
_ACTIVITY = {}
# How far along that work is, from 0 to 1, by identifier, for plugins that say.
_PROGRESS = {}


class ActivityHub(QObject):
    """Tells the main window, on its own thread, when a plugin's background work starts, changes, or ends."""

    changed = Signal()


_HUB = []


def activity_hub():
    """The one ActivityHub; first asked for on the main thread, by the main window."""
    if not _HUB:
        _HUB.append(ActivityHub())
    return _HUB[0]


def background_activity():
    """{identifier: (plugin name, what it is doing)} for each plugin working in the background now."""
    return dict(_ACTIVITY)


def background_progress():
    """{identifier: fraction from 0 to 1} for the background work whose plugin said how far along it is."""
    return dict(_PROGRESS)


def progress_fraction(value):
    """A plugin's progress as a fraction from 0 to 1, rounded to a thousandth, or None when it is not a number from 0
    to 1, which means not known."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        return None
    return round(float(value), 3)


def load_upload(plugin):
    """The plugin's upload module, which must define upload() and may define action()."""
    if plugin.upload is None:
        raise ValueError(tr("{v0} does not upload files.").format(v0=plugin.name))
    module = _load_module(plugin, plugin.upload, "upload")
    if not callable(getattr(module, "upload", None)):
        raise ValueError(tr("The upload adapter for {v0} must define upload().").format(v0=plugin.name))
    return module


def _load_module(plugin, path, kind):
    name = f"mediaflo_{kind}_{re.sub(r'[^a-zA-Z0-9_]', '_', plugin.identifier)}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(tr("Could not load the upload adapter for {v0}.").format(v0=plugin.name))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as error:
        sys.modules.pop(name, None)
        raise ValueError(tr("Could not start the upload adapter for {v0}: {v1}").format(v0=plugin.name, v1=error)) from error
    return module


def action_path(plugin):
    """The Python file whose action(), query(), and resume() the plugin window can run: its upload adapter or its
    worker, or None when it has neither."""
    return plugin.upload if plugin.upload is not None else getattr(plugin, "worker", None)


def load_actions(plugin):
    """The module behind action_path(): the upload adapter, or the worker, which needs no upload()."""
    if plugin.upload is not None:
        return load_upload(plugin)
    if action_path(plugin) is None:
        raise ValueError(tr("{v0} has no actions.").format(v0=plugin.name))
    return _load_module(plugin, plugin.worker, "worker")


_LOADED = {}


def cached_upload(plugin):
    """load_actions(), loaded again only when the adapter file changes, for the quick questions the window asks often."""
    path = action_path(plugin)
    stamp = path.stat().st_mtime_ns if path is not None else 0
    key = (plugin.identifier, str(path))
    if key not in _LOADED or _LOADED[key][0] != stamp:
        _LOADED[key] = (stamp, load_actions(plugin))
    return _LOADED[key][1]


def describe(plugin, options):
    """{"kind": short type such as "SFTP", "label": where files go, such as "me@host:/media", "ready": bool} from the
    adapter's optional target(options). "ready" is False until the plugin is set up."""
    kind, label, ready = tr("Remote"), plugin.name, True
    try:
        target = getattr(cached_upload(plugin), "target", None)
        found = target(dict(options)) if callable(target) else {}
    except Exception:
        found = None
    if not isinstance(found, dict):
        return {"kind": kind, "label": tr("{v0} is not set up").format(v0=plugin.name), "ready": False}
    kind = str(found.get("kind") or kind).strip()[:12]
    label = str(found.get("label") or label).strip()[:200]
    return {"kind": kind, "label": label, "ready": bool(found.get("ready", True))}


def staging_folder():
    """Where files bound only for an upload are written first, when no save location is set. They are removed once
    uploaded; any that fail stay here."""
    return appsettings.state_root() / "upload-staging"


def selected_plugin(settings, plugins):
    """The plugin chosen in Settings → Saving files to upload applied files, if it is installed and can."""
    identifier = settings.value(SETTING, "", type=str)
    return next((plugin for plugin in plugins or [] if plugin.identifier == identifier and plugin.upload is not None), None)


def plugin_options(settings, plugin):
    options = settings.value(f"plugins/{plugin.identifier}/settings", {})
    return dict(options) if isinstance(options, dict) else {}


def target_options(plugin, options):
    """Named destinations keyed by stable ID; legacy adapters have just the empty ID."""
    targets = getattr(cached_upload(plugin), "targets", None)
    if not callable(targets):
        return {"": options}
    found = targets(dict(options))
    if not isinstance(found, dict) or any(not isinstance(key, str) or not isinstance(value, dict)
                                          for key, value in found.items()):
        raise ValueError(tr("{v0} returned invalid upload destinations.").format(v0=plugin.name))
    return found


def selected_options(settings, plugin):
    selected = settings.value(TARGET_SETTING, "", type=str)
    options = target_options(plugin, plugin_options(settings, plugin))
    if selected not in options:
        raise ValueError(tr("Choose an available upload destination beside Move to."))
    return options[selected]


class Prompts(QObject):
    """Asks the user something for a plugin working on another thread, and waits for the answer. Created on the main
    thread; an upload running unattended, as in Automation, has none."""

    requested = Signal(object)

    def __init__(self, parent_widget=None):
        super().__init__()
        self.parent_widget = parent_widget
        self.requested.connect(self._answer, Qt.ConnectionType.BlockingQueuedConnection)

    def run(self, question):
        request = {"question": question, "answer": None}
        if QThread.currentThread() is self.thread():
            self._answer(request)
        else:
            self.requested.emit(request)
        return request["answer"]

    @Slot(object)
    def _answer(self, request):
        from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

        question = request["question"]
        if question["kind"] == "ask":
            echo = QLineEdit.EchoMode.Password if question["secret"] else QLineEdit.EchoMode.Normal
            text, accepted = QInputDialog.getText(self.parent_widget, question["title"], question["text"], echo)
            request["answer"] = text if accepted else None
            return
        box = QMessageBox(QMessageBox.Icon.Question, question["title"], question["text"], parent=self.parent_widget)
        buttons = [box.addButton(choice, QMessageBox.ButtonRole.AcceptRole) for choice in question["choices"]]
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        request["answer"] = buttons.index(clicked) if clicked in buttons else None


def subtitle_settings(settings):
    """The subtitle settings plugins can read, from MediaFlo's settings."""
    options = appsettings.subtitle_options(settings)
    return {"defaultLanguage": options.default_language, "renameStandard": options.rename_standard,
            "renameCaptions": options.rename_captions}


# Plugins' query() calls run here, away from the window, and are given this many seconds to answer.
QUERIES = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="plugin-query")
QUERY_TIMEOUT = 2.0


class UploadHost:
    """What an upload adapter can ask of MediaFlo: progress, its saved secrets, questions for the user, a folder for its
    own files, and the cancel request."""

    def __init__(self, plugin, report=None, cancelled=None, prompts=None, background=False):
        self.name = plugin.name
        self.identifier = plugin.identifier
        self._plugin = plugin
        self.cancelled = cancelled or threading.Event()
        self.memory = _MEMORY.setdefault(plugin.identifier, {})
        self._report = report
        self._prompts = prompts
        self._background = bool(background)

    @property
    def background(self):
        """Whether MediaFlo keeps running after this call, so the plugin may queue files and send them from its own
        threads. False for a one-off run, such as automation from the command line."""
        return self._background

    def activity(self, text, progress=None):
        """What the plugin is doing in the background, such as "Uploading 3 files · 42 MB/s", or "" when it is done,
        and how far along it is, from 0 to 1, or None when not known. Safe from any thread. While set, the plugin's
        button shows it is working, MediaFlo's status line and taskbar button show its progress, and quitting MediaFlo
        asks first."""
        text = text.strip()[:200] if isinstance(text, str) else ""
        progress = progress_fraction(progress) if text else None
        if (_ACTIVITY.get(self.identifier) or ("", ""))[1] == text and _PROGRESS.get(self.identifier) == progress:
            return
        if text:
            _ACTIVITY[self.identifier] = (self.name, text)
        else:
            _ACTIVITY.pop(self.identifier, None)
        if progress is None:
            _PROGRESS.pop(self.identifier, None)
        else:
            _PROGRESS[self.identifier] = progress
        if _HUB:
            _HUB[0].changed.emit()

    def tool(self, name):
        """The path of the FFmpeg or FFprobe MediaFlo uses, its own copy or an installed one, or "" when there is
        none."""
        if name not in ("ffmpeg", "ffprobe"):
            return ""
        from .tools import bundled_or_installed
        return bundled_or_installed(name) or ""

    def subtitle_settings(self):
        """MediaFlo's subtitle settings: {"defaultLanguage", "renameStandard", "renameCaptions"}."""
        return subtitle_settings(appsettings.open_settings())

    def subtitle_kind(self, path="", name=""):
        """Whether a subtitle is CC/SDH and forced, as MediaFlo tells: from `name`, such as a file name or a track
        title like "English SDH", or else from the text of the subtitle file at `path`. Returns {"captions",
        "forced", "guessed"}, where guessed is true when the flags came from the text."""
        from .core import subtitle_flags, subtitle_name_words
        words = subtitle_name_words(re.sub(r"\.srt$", "", name or "", flags=re.IGNORECASE))
        words += [first + second for first, second in zip(words, words[1:])]
        captions, forced, guessed = subtitle_flags(words, path or None)
        return {"captions": captions, "forced": forced, "guessed": bool(guessed)}

    def subtitle_suffix(self, language, captions=False, forced=False):
        """The end MediaFlo gives a subtitle's name, such as ".en.cc.forced.srt", with the language as MediaFlo
        writes it, or "" when the language is not one it knows."""
        from .core import subtitle_language, subtitle_suffix
        code = subtitle_language(language or "")
        return subtitle_suffix(code, captions, forced) if code and code != "und" else ""

    def tr(self, text, count=None):
        """`text` in MediaFlo's interface language, from the plugin's locale/<language>.po, or `text` itself. With
        `count`, a plural entry gives the form for it, and %n in it becomes the count. Format the result afterwards,
        as in host.tr("Reading {name}…").format(name=title)."""
        from . import plugin_i18n
        return plugin_i18n.translate(self._plugin, text, count)

    def library_titles(self, offset=0, limit=500, kind=""):
        """MediaFlo's own index of the shows and movies in the save location, so a plugin need not scan it. Returns
        {"ready", "saveLocation", "total", "offset", "titles": [{"kind": "movie" or "show", "title", "year", "folder",
        "collection"}]}, sorted by title and `limit` (at most 500) at a time from `offset`; `kind` keeps "movie" or
        "show". It reads the library the first time MediaFlo has no index of it, so call it from a worker thread."""
        return library_titles(offset, limit, kind, wait=True)

    def libraries(self):
        """Where the user's library is, for plugins that look over it: MediaFlo's save location and collections, and
        the libraries the media server chosen in Settings → Saving files reports, with their folders as this computer
        names them. Asks the server, so call it from a worker thread. Returns {"saveLocation", "collections",
        "server": {"kind", "name", "libraries": [{"name", "kind", "paths"}], "error"}}; kind is "movies", "shows", or
        "other", and server's kind is "" when none is chosen."""
        from . import mediaserver
        settings = appsettings.open_settings()
        collections = list(appsettings.folder_layout(settings).collections)
        server, error = mediaserver.libraries(mediaserver.load_settings(settings))
        return {"saveLocation": settings.value("output/directory", "", type=str).strip(), "collections": collections,
                "server": {**server, "error": error}}

    @property
    def interactive(self):
        """Whether someone can answer ask() and choose(). Automation uploads unattended."""
        return self._prompts is not None

    @property
    def data_folder(self):
        folder = appsettings.state_root() / "plugin-data" / self.identifier
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def report(self, status, fraction=None, speed=""):
        if not isinstance(status, str) or not 1 <= len(status.strip()) <= 300:
            raise ValueError("Upload status must be non-empty text of at most 300 characters.")
        if fraction is not None and (isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not 0 <= fraction <= 1):
            raise ValueError("Upload progress must be a fraction from 0 to 1.")
        if not isinstance(speed, str) or len(speed) > 80:
            raise ValueError("Upload speed must be text of at most 80 characters.")
        if self._report is not None:
            self._report(status.strip(), fraction, speed)

    def secret(self, name):
        return keystore.load_secret(self.identifier, name)

    def ask(self, title, text, secret=False):
        """Text the user types, such as a one-time code, or None when no one can answer or they cancel."""
        if self._prompts is None:
            return None
        return self._prompts.run({"kind": "ask", "title": f"{self.name}: {title}", "text": text, "secret": bool(secret)})

    def choose(self, title, text, choices):
        """The index of the button the user picks, or None when no one can answer or they cancel."""
        if self._prompts is None or not choices:
            return None
        return self._prompts.run({"kind": "choose", "title": f"{self.name}: {title}", "text": text, "choices": [str(choice) for choice in choices]})


def entry_files(log):
    """The files on disk an applied file's change left: the file itself, its renamed subtitles, and the artwork, NFO,
    and other files written or replaced beside it."""
    paths, seen = [], set()
    for path in [log["current"], *(new for _old, new in log.get("renames", [])), *log.get("created", []),
                 *(old["path"] for old in log.get("replaced", []))]:
        path = Path(path)
        key = os.path.normcase(os.path.abspath(path))
        if key in seen or path.is_symlink() or not path.is_file():
            continue
        seen.add(key)
        paths.append(path)
    return paths


def entry_sources(log):
    """{file on disk: where it was before the change} for the files the change moved or renamed: the applied file and
    its renamed subtitles. Files it wrote are not listed."""
    sources = {os.path.normcase(os.path.abspath(log["current"])): str(log.get("original") or "")}
    for old, new in log.get("renames", []):
        sources.setdefault(os.path.normcase(os.path.abspath(new)), str(old))
    return {key: value for key, value in sources.items() if value}


def remote_name(path, root):
    """Where a file goes under the plugin's remote folder: the same folders it has under the save location, or just
    its name for a file kept in its own folder."""
    if root:
        try:
            return Path(os.path.abspath(path)).relative_to(os.path.abspath(root)).as_posix()
        except ValueError:
            pass
    return Path(path).name


def remove_local(paths, root):
    """Delete local copies after they were uploaded, and then any folders under the save location left empty."""
    problems = []
    for path in paths:
        try:
            path.unlink()
        except OSError as error:
            problems.append(tr("The upload worked, but the local copy could not be removed: {v0}: {v1}").format(v0=path.name, v1=error))
    if root:
        top = Path(os.path.abspath(root))
        for folder in sorted({Path(os.path.abspath(path)).parent for path in paths}, key=lambda folder: len(folder.parts), reverse=True):
            while folder != top and top in folder.parents:
                try:
                    folder.rmdir()
                except OSError:
                    break
                folder = folder.parent
    return problems


def upload_applied(plugin, module, options, logs, root, host, always_remove=False):
    """Upload the files of each applied change in `logs` (their undo logs). Each file is given with "source", where it
    was before the change, or "" for one the change wrote; "root", the save location it is under; and "staged", true
    for a copy made only to be uploaded, which is deleted once it is. Each log of a change whose files all uploaded is
    marked with "uploaded", and also "local_removed" when the plugin asked for the local copies to be deleted:
    "removeLocal" true for every change, or a list of uploaded paths for the changes holding them.

    A plugin whose host is `background` may instead return the paths it will send later as "queued". Those count as
    uploaded, but MediaFlo never deletes them, even staged ones: the plugin removes them once they are sent, as
    "staged" and its own settings say. Returns a list with each change's warnings, in the order of `logs`."""
    groups = [entry_files(log) for log in logs]
    sources = [entry_sources(log) for log in logs]
    files = [{"path": str(path), "relative": remote_name(path, root), "group": index,
              "source": sources[index].get(os.path.normcase(os.path.abspath(path)), ""),
              "root": str(root or ""), "staged": bool(always_remove)}
             for index, paths in enumerate(groups) for path in paths]
    warnings = [[] for _ in logs]
    if not files:
        return warnings
    try:
        result = module.upload(files, dict(options), host)
        if result is None:
            result = {"uploaded": [entry["path"] for entry in files]}
        if not isinstance(result, dict):
            raise ValueError("upload() must return a dict or None.")
        queued = {str(path) for path in result.get("queued") or []} if host.background else set()
        uploaded = {str(path) for path in result.get("uploaded", [])} | queued
        errors = {str(path): str(error) for path, error in dict(result.get("errors") or {}).items()}
        asked = result.get("removeLocal")
        listed = isinstance(asked, (list, tuple, set))
        removing = {str(path) for path in asked} if listed else set()
        remove = always_remove or (bool(asked) and not listed)
    except Exception as error:
        message = tr("Not uploaded to {v0}: {v1}").format(v0=plugin.name, v1=error)
        return [[message] if paths else [] for paths in groups]
    for index, (log, paths) in enumerate(zip(logs, groups)):
        missing = [path for path in paths if str(path) not in uploaded]
        for path in missing:
            why = errors.get(str(path)) or (tr("cancelled") if host.cancelled.is_set() else tr("it was not uploaded"))
            warnings[index].append(tr("Not uploaded to {v0}: {v1}: {v2}").format(v0=plugin.name, v1=path.name, v2=why))
        if not paths or missing:
            continue
        log["uploaded"] = plugin.name
        if any(str(path) in queued for path in paths):
            continue
        if remove or any(str(path) in removing for path in paths):
            problems = remove_local(paths, root)
            warnings[index].extend(problems)
            if not problems:
                log["local_removed"] = True
    return warnings


def resume_uploads(plugins, settings, prompts=None):
    """Let each upload plugin that defines resume(options, host) carry on with work it saved, such as transfers left
    unfinished when MediaFlo last quit. Called once at start, off the main thread; resume() should return quickly and
    do the work on its own threads."""
    for plugin in plugins:
        if action_path(plugin) is None:
            continue
        try:
            resume = getattr(load_actions(plugin), "resume", None)
            if callable(resume):
                resume(plugin_options(settings, plugin), UploadHost(plugin, prompts=prompts, background=True))
        except Exception as error:
            print(f"{plugin.name} could not resume its work: {error}", file=sys.stderr)


def library_titles(offset=0, limit=500, kind="", wait=False):
    """The shows and movies of the save location from MediaFlo's index (see library.titles), with "ready" and the
    "saveLocation". Without `wait`, an index MediaFlo does not have yet is read in the background and the answer is
    not ready: {"ready": False, "total": 0, "titles": []}. Not ready too when the save location is not there."""
    from . import library
    from .core import save_location_problem

    settings = appsettings.open_settings()
    root = settings.value("output/directory", "", type=str).strip()
    answer = {"ready": False, "saveLocation": root, "total": 0, "offset": 0, "titles": []}
    if not root or save_location_problem(Path(root)):
        return answer
    index = library.index_for(root) if wait else library.peek(root)
    if index is None:
        return answer
    try:
        kind = kind if kind in ("movie", "show") else ""
        found = library.titles(index, appsettings.folder_layout(settings).collections, offset, limit, kind)
    except (TypeError, ValueError):
        found = library.titles(index, appsettings.folder_layout(settings).collections)
    return {**answer, **found, "ready": True}

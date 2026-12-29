"""A hidden diagnostic: what keeps MediaFlo's main thread busy while it looks idle.

Run MediaFlo with MEDIAFLO_PROFILE=1 (or MEDIAFLO_PROFILE=<seconds> for the report interval; 1 means the default, 60).
Every interval, and once more on quit, it writes a plain-text report to stderr and appends it to profile.log in
MediaFlo's app data folder. With the variable unset nothing here is imported or started.

The report has four parts:
- Python time on the main thread, from a sampler thread that looks at the main thread's stack every few milliseconds.
  It cannot see work done only in C++, such as QML rendering; the frame counts and the event counts show that side.
- Qt wakeups: events delivered, by type and receiver (a QTimer's timeouts are its Timer events), and frames rendered
  per second by each QML window, with the QML animations and Timers that are running.
- Process CPU and memory, and the CPU of each thread where the system tells it (Linux).
- Every window and dialog, with the plugin it belongs to and whether that is busy.

The sampler and the event filter are cheap, and every part is wrapped so a fault in it never reaches the app."""

import json
import linecache
import os
import sys
import threading
import time
import weakref
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlExpression, qmlContext
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QApplication

VARIABLE = "MEDIAFLO_PROFILE"
DEFAULT_INTERVAL = 60.0
SAMPLE_SECONDS = 0.005
STACK_FRAMES = 12
TOP = 15
THREAD_NAME = "mediaflo-profile-sampler"
TIMER_NAME = "mediaflo-profile-report"

# Run inside a QML item's scope: its running animations and Timers, with the owners above each, as JSON.
WALK_SCRIPT = """(function (root) {
  var found = [], seen = [], count = 0;
  function kind(o) { return String(o).replace(/\\(0x.*$/, "").replace(/_QML(TYPE)?_\\d+$/, ""); }
  function walk(o, path) {
    if (!o || count++ > 5000 || seen.indexOf(o) >= 0) return;
    seen.push(o);
    var name = kind(o);
    if (/Animation|Timer/.test(name) && o.running === true) found.push([name, o.objectName || "", path.slice(-4).join(" < ")]);
    var next = path.concat([name + (o.objectName ? "#" + o.objectName : "")]);
    var lists = [o.data, o.children, o.resources, o.animations];
    for (var i = 0; i < lists.length; i++) {
      var list = lists[i];
      if (list) for (var j = 0; j < list.length; j++) walk(list[j], next);
    }
  }
  walk(root, []);
  return JSON.stringify(found);
})(this)"""

active = None


def interval_from(value):
    """The report interval in seconds that `value` of MEDIAFLO_PROFILE asks for, or None when it is off. 1 (or yes,
    true, on) is the default interval; any other positive number is the number of seconds."""
    text = (value or "").strip().lower()
    if text in ("", "0", "no", "false", "off"):
        return None
    if text in ("1", "yes", "true", "on"):
        return DEFAULT_INTERVAL
    try:
        seconds = float(text)
    except ValueError:
        return DEFAULT_INTERVAL
    return max(seconds, 1.0) if seconds > 0 else None


def log_path():
    from .appsettings import state_root
    return state_root() / "profile.log"


def start(app=None, environment=None):
    """Start profiling when MEDIAFLO_PROFILE asks for it. Returns the Profiler, or None when it is off or could not
    start. Never raises."""
    global active
    try:
        interval = interval_from((os.environ if environment is None else environment).get(VARIABLE))
        if interval is None:
            return None
        if active is not None:
            return active
        active = Profiler(app or QApplication.instance(), interval)
        active.start()
        return active
    except Exception as error:
        print(f"MediaFlo profile: could not start: {error}", file=sys.stderr)
        active = None
        return None


def short_path(filename):
    """The part of a file's path worth showing: from mediaflo/ on, or the last two parts for a plugin or other file."""
    path = filename.replace("\\", "/")
    index = path.rfind("/mediaflo/")
    if index >= 0:
        return path[index + 1:]
    parts = path.split("/")
    return "/".join(parts[-2:])


def relevant(filename):
    path = filename.replace("\\", "/")
    return "/mediaflo/" in path or "/plugins/" in path


def describe(code, line):
    return f"{short_path(code.co_filename)}:{line}:{code.co_name}"


class Frames:
    """Frames drawn by one QML window, counted from its afterRendering signal."""

    def __init__(self, target, window):
        self.target = weakref.ref(target)
        self.window = window
        self.count = 0
        self.mark = 0

    def tick(self):
        self.count += 1


class EventCounter(QObject):
    """Counts events delivered to every object in the app, by type and receiver; also finds QML windows as they appear."""

    def __init__(self, profiler):
        super().__init__()
        self.profiler = profiler
        self.counts = Counter()
        self.names = {}
        self.ignore = None

    def eventFilter(self, obj, event):
        try:
            if obj is self.ignore:
                return False
            kind = event.type()
            name = self.names.get(kind)
            if name is None:
                name = self.names[kind] = getattr(kind, "name", None) or str(kind)
            label = type(obj).__name__
            if label == "QTimer":
                label = f"QTimer({obj.interval()} ms{', once' if obj.isSingleShot() else ''}, in {type(obj.parent()).__name__})"
            self.counts[(name, label, obj.objectName())] += 1
            if isinstance(obj, (QQuickWidget, QQuickWindow)):
                self.profiler.watch(obj)
        except Exception:
            pass
        return False


class Profiler:
    def __init__(self, app, interval=DEFAULT_INTERVAL):
        self.app = app
        self.interval = float(interval)
        self.main_id = threading.get_ident()
        self.stacks = Counter()
        self.samples = 0
        self.sampling = True
        self.quit = threading.Event()
        self.thread = None
        self.filter = None
        self.timer = None
        self.frames = {}
        self.reports = 0
        self.mark_time = time.monotonic()
        self.mark_cpu = time.process_time()
        self.mark_threads = self.thread_times()
        self.idle_lines = {}

    # ----- starting and stopping

    def start(self):
        self.thread = threading.Thread(target=self.sample, name=THREAD_NAME, daemon=True)
        self.thread.start()
        self.filter = EventCounter(self)
        self.app.installEventFilter(self.filter)
        self.timer = QTimer()
        self.timer.setObjectName(TIMER_NAME)
        self.filter.ignore = self.timer
        self.timer.setInterval(int(self.interval * 1000))
        self.timer.timeout.connect(self.report)
        self.timer.start()
        self.app.aboutToQuit.connect(self.finish)
        self.discover()
        self.mark_time = time.monotonic()
        self.mark_cpu = time.process_time()
        self.mark_threads = self.thread_times()
        print(f"MediaFlo profile: on, a report every {self.interval:g} s, also in {self.log_name()}", file=sys.stderr)

    def log_name(self):
        try:
            return str(log_path())
        except Exception:
            return "profile.log"

    def finish(self):
        try:
            self.report(final=True)
        finally:
            self.stop()

    def stop(self):
        global active
        self.quit.set()
        try:
            if self.thread is not None:
                self.thread.join(1)
            if self.filter is not None:
                self.app.removeEventFilter(self.filter)
            if self.timer is not None:
                self.timer.stop()
            for record in list(self.frames.values()):
                try:
                    record.window.afterRendering.disconnect(record.tick)
                except Exception:
                    pass
        except Exception:
            pass
        self.frames.clear()
        if active is self:
            active = None

    # ----- Python sampler

    def sample(self):
        main_id = self.main_id
        counts = self.stacks
        wait = self.quit.wait
        current = sys._current_frames
        while not wait(SAMPLE_SECONDS):
            try:
                if not self.sampling:
                    continue
                frame = current().get(main_id)
                if frame is None:
                    continue
                innermost = (frame.f_code, frame.f_lineno)
                kept = [innermost]
                depth = 0
                frame = frame.f_back
                while frame is not None and len(kept) < STACK_FRAMES and depth < 80:
                    code = frame.f_code
                    if relevant(code.co_filename):
                        kept.append((code, frame.f_lineno))
                    frame = frame.f_back
                    depth += 1
                counts[tuple(kept)] += 1
            except Exception:
                pass

    def is_idle(self, entry):
        """Whether the innermost frame is sitting in Qt's event loop: its line calls exec or processEvents."""
        known = self.idle_lines.get(entry)
        if known is None:
            code, line = entry
            try:
                text = linecache.getline(code.co_filename, line)
            except Exception:
                text = ""
            known = self.idle_lines[entry] = any(word in text for word in (".exec(", ".exec_(", "processEvents", "exec()"))
        return known

    # ----- QML windows

    def discover(self):
        for widget in QApplication.allWidgets():
            if isinstance(widget, QQuickWidget):
                self.watch(widget)
        for window in QGuiApplication.allWindows():
            if isinstance(window, QQuickWindow):
                self.watch(window)

    def watch(self, target):
        key = id(target)
        if key in self.frames:
            return
        try:
            window = target.quickWindow() if isinstance(target, QQuickWidget) else target
            record = Frames(target, window)
            window.afterRendering.connect(record.tick)
            self.frames[key] = record
        except Exception:
            pass

    def running_items(self, widget):
        """The QML animations and Timers running under the root item of `widget` (a QQuickWidget) or of the
        QQuickWindow `widget`, as (class, objectName, path of owners) tuples. They are found by a small script run in the
        QML engine, since asking Python for every QObject under a QML item can abort the process (PySide asserts on
        some of Qt Quick's internal types, and no try/except catches that). An animation set on a property with `on`, as in
        `NumberAnimation on x`, is not listed in any of the lists the script can read, so only its window's frame rate shows it."""
        if isinstance(widget, QQuickWidget):
            root, engine = widget.rootObject(), widget.engine()
        else:
            root, engine = widget.contentItem(), None
        if root is None:
            return []
        context = qmlContext(root) or (engine.rootContext() if engine is not None else None)
        if context is None:
            return []
        expression = QQmlExpression(context, root, WALK_SCRIPT)
        value = expression.evaluate()
        # PySide hands back (value, whether it was undefined).
        if isinstance(value, tuple):
            value = value[0]
        if expression.hasError() or not isinstance(value, str):
            return []
        return [tuple(entry) for entry in json.loads(value or "[]")]

    # ----- numbers about the process

    def thread_times(self):
        """{thread id: (name, CPU seconds)} from /proc on Linux; empty elsewhere."""
        times = {}
        try:
            ticks = os.sysconf("SC_CLK_TCK")
            for entry in os.listdir("/proc/self/task"):
                with open(f"/proc/self/task/{entry}/stat") as handle:
                    text = handle.read()
                name = text[text.index("(") + 1:text.rindex(")")]
                fields = text[text.rindex(")") + 2:].split()
                times[int(entry)] = (name, (int(fields[11]) + int(fields[12])) / ticks)
        except Exception:
            return {}
        return times

    def memory_mb(self):
        try:
            if sys.platform.startswith("linux"):
                with open("/proc/self/statm") as handle:
                    return int(handle.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
            if sys.platform == "win32":
                import ctypes
                from ctypes import wintypes

                class Counters(ctypes.Structure):
                    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
                               [(name, ctypes.c_size_t) for name in (
                                   "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                                   "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

                counters = Counters()
                counters.cb = ctypes.sizeof(counters)
                kernel = ctypes.windll.kernel32
                kernel.GetCurrentProcess.restype = wintypes.HANDLE
                if ctypes.windll.psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                    return counters.WorkingSetSize / 1048576
                return None
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return peak / 1048576 if sys.platform == "darwin" else peak / 1024  # the peak, not the current size
        except Exception:
            return None

    # ----- the report

    def report(self, final=False):
        try:
            self.sampling = False
            text = self.build(final)
        except Exception as error:
            text = f"MediaFlo profile: the report failed: {error!r}"
        finally:
            self.sampling = True
        try:
            print(text, file=sys.stderr, flush=True)
        except Exception:
            pass
        try:
            path = Path(log_path())
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(text + "\n\n")
        except Exception as error:
            try:
                print(f"MediaFlo profile: could not write the log: {error}", file=sys.stderr)
            except Exception:
                pass
        return text

    def build(self, final):
        now, cpu = time.monotonic(), time.process_time()
        seconds = max(now - self.mark_time, 1e-6)
        cpu_percent = 100 * (cpu - self.mark_cpu) / seconds
        memory = self.memory_mb()
        stacks, self.stacks = self.stacks, Counter()
        counts, self.filter.counts = self.filter.counts, Counter()
        threads = self.thread_times()
        before, self.mark_threads = self.mark_threads, threads
        self.mark_time, self.mark_cpu = now, cpu
        self.discover()
        self.reports += 1
        length = f"{seconds:.1f}" if seconds < 10 else f"{seconds:.0f}"
        size = f"{memory:.0f} MB" if memory is not None else "unknown"
        lines = [f"MediaFlo profile, interval {length} s, CPU {cpu_percent:.1f}%, RSS {size}",
                 f"{time.strftime('%Y-%m-%d %H:%M:%S')}  report {self.reports}{' (final, on quit)' if final else ''}  pid {os.getpid()}",
                 "Counting events sends each one through Python, so CPU here is higher than without MEDIAFLO_PROFILE; "
                 "compare the event and frame rates rather than this number.", ""]
        lines += self.python_section(stacks, seconds)
        lines += self.events_section(counts, seconds)
        lines += self.qml_section(seconds)
        lines += self.process_section(threads, before, seconds)
        lines += self.windows_section()
        return "\n".join(lines)

    def python_section(self, stacks, seconds):
        total = sum(stacks.values())
        idle = sum(count for stack, count in stacks.items() if self.is_idle(stack[0]))
        out = ["== Main thread, Python (sampled every ~5 ms; C++-only work such as QML rendering is not seen) =="]
        if not total:
            return out + ["no samples", ""]
        out.append(f"{total} samples ({total / seconds:.0f}/s). In Qt's event loop wait (idle): {idle} = {100 * idle / total:.1f}%. "
                   f"Running Python: {total - idle} = {100 * (total - idle) / total:.1f}%")
        busy = [(stack, count) for stack, count in stacks.items() if not self.is_idle(stack[0])]
        out.append("Top stacks (innermost first; % of all samples):")
        for stack, count in sorted(stacks.items(), key=lambda pair: -pair[1])[:TOP]:
            mark = " [idle]" if self.is_idle(stack[0]) else ""
            out.append(f"  {100 * count / total:5.1f}%  {count:5d}{mark}  " + "  <  ".join(describe(code, line) for code, line in stack))
        functions = Counter()
        for stack, count in busy:
            functions[f"{short_path(stack[0][0].co_filename)}:{stack[0][0].co_name}"] += count
        out.append("Busiest innermost functions (not idle):")
        for name, count in functions.most_common(10):
            out.append(f"  {100 * count / total:5.1f}%  {count:5d}  {name}")
        if not functions:
            out.append("  none")
        return out + [""]

    def events_section(self, counts, seconds):
        total = sum(counts.values())
        out = [f"== Qt events delivered: {total} ({total / seconds:.0f}/s) =="]
        for (kind, label, name), count in counts.most_common(TOP):
            out.append(f"  {count / seconds:7.1f}/s  {count:6d}  {kind:<24} {label}{' #' + name if name else ''}")
        timers = sum(count for (kind, label, name), count in counts.items() if kind == "Timer")
        out.append(f"  Timer events in all: {timers / seconds:.1f}/s")
        return out + [""]

    def qml_section(self, seconds):
        out = ["== QML windows: frames rendered =="]
        rows, running = [], []
        for key, record in list(self.frames.items()):
            target = record.target()
            if target is None:
                self.frames.pop(key, None)
                continue
            try:
                frames, record.mark = record.count - record.mark, record.count
                widget = isinstance(target, QQuickWidget)
                owner = target.window() if widget else target
                title = owner.windowTitle() if widget else owner.title()
                visible = target.isVisible() if widget else target.isVisible()
                rows.append((frames, f"{type(target).__name__:<14} {title or '-':<32.32} visible={visible}"))
                if True:
                    for kind, name, path in self.running_items(target):
                        running.append(f"  {kind}{' #' + name if name else ''} in {path or '-'}  "
                                       f"[window: {title or '-'}, visible={visible}]")
            except Exception:
                pass
        for frames, text in sorted(rows, key=lambda row: -row[0])[:TOP]:
            out.append(f"  {frames / seconds:6.1f} fps  {frames:6d}  {text}")
        if not rows:
            out.append("  none")
        out.append("Running QML animations and Timers:")
        out += sorted(set(running))[:50] or ["  none"]
        return out + [""]

    def process_section(self, threads, before, seconds):
        out = ["== Threads =="]
        if not threads:
            return out + ["  per-thread CPU is not available on this system", ""]
        rows = []
        for tid, (name, used) in threads.items():
            delta = used - before.get(tid, (name, 0.0))[1]
            main = " (main thread)" if tid == os.getpid() else ""
            sampler = " (this profiler's sampler)" if name.startswith("mediaflo-profile") or name == THREAD_NAME[:15] else ""
            rows.append((100 * delta / seconds, f"{name}{main}{sampler} [{tid}]"))
        for percent, text in sorted(rows, reverse=True)[:8]:
            out.append(f"  {percent:5.1f}%  {text}")
        return out + [""]

    def windows_section(self):
        out = ["== Windows =="]
        try:
            for widget in QApplication.topLevelWidgets():
                try:
                    plugin = getattr(widget, "plugin", None)
                    extra = ""
                    if plugin is not None and hasattr(widget, "state"):
                        extra = f"  plugin={getattr(plugin, 'identifier', '?')} busy={bool(widget.state.get('busy'))}"
                    out.append(f"  widget  {type(widget).__name__:<22} {widget.windowTitle() or '-':<32.32} visible={widget.isVisible()}{extra}")
                except Exception:
                    pass
            for window in QGuiApplication.allWindows():
                try:
                    out.append(f"  window  {type(window).__name__:<22} {window.title() or '-':<32.32} visible={window.isVisible()}")
                except Exception:
                    pass
        except Exception as error:
            out.append(f"  failed: {error!r}")
        return out

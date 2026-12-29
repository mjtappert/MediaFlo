from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import tempfile
import threading
import time
from io import StringIO
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QApplication

from mediaflo import profiling

QML = b"""import QtQuick
Rectangle { width: 100; height: 100; color: "black"
  Rectangle { id: box; width: 20; height: 20; color: "red"
  }
  NumberAnimation { objectName: "spinner"; target: box; property: "x"; from: 0; to: 80; duration: 500; loops: Animation.Infinite; running: true } }
"""


def sampler_threads():
    return [thread for thread in threading.enumerate() if thread.name == profiling.THREAD_NAME]


class ProfilingTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.log = Path(directory.name) / "profile.log"
        patcher = patch.object(profiling, "log_path", return_value=self.log)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.stop)
        quiet = patch("sys.stderr", new_callable=StringIO)
        quiet.start()
        self.addCleanup(quiet.stop)

    def stop(self):
        if profiling.active is not None:
            profiling.active.stop()

    def spin(self, milliseconds, until=None, limit=15):
        """Handle events for `milliseconds`, and then, with `until`, for as long as `until()` is false, up to `limit`
        seconds. Events are handled by hand rather than in a QEventLoop: once a test before this one has asked the app
        to quit, every QEventLoop.exec() returns at once. The wait is generous because each report looks at every QML
        engine, and after the rest of the suite there are dozens of hidden ones."""
        start = time.monotonic()
        while time.monotonic() - start < milliseconds / 1000 or (until is not None and not until() and time.monotonic() - start < limit):
            self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            time.sleep(0.002)

    def test_interval_from_the_variable(self):
        for value, expected in ((None, None), ("", None), ("0", None), ("off", None), ("1", 60.0), ("true", 60.0),
                                ("5", 5.0), ("2.5", 2.5), ("0.2", 1.0), ("junk", 60.0)):
            self.assertEqual(profiling.interval_from(value), expected, value)

    def test_off_by_default(self):
        before = self.app.property("x")
        self.assertIsNone(profiling.start(self.app, environment={}))
        self.assertIsNone(profiling.start(self.app, environment={"MEDIAFLO_PROFILE": "0"}))
        self.assertIsNone(profiling.active)
        self.assertEqual(sampler_threads(), [])
        self.assertEqual(before, self.app.property("x"))
        self.assertFalse(self.log.exists())

    def test_a_timer_and_a_running_animation_are_reported(self):
        profiler = profiling.start(self.app, environment={"MEDIAFLO_PROFILE": "30"})
        self.assertIsNotNone(profiler)
        self.assertEqual(len(sampler_threads()), 1)
        ticks = []
        timer = QTimer()
        timer.setObjectName("test-ticker")
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(10)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Spin.qml"
            path.write_bytes(QML)
            widget = QQuickWidget()
            widget.setWindowTitle("Spinning test window")
            widget.setSource(QUrl.fromLocalFile(str(path)))
            widget.show()
            self.spin(600, until=lambda: len(ticks) > 10)
            text = profiler.report()
            widget.close()
            timer.stop()
        self.assertGreater(len(ticks), 10)
        self.assertTrue(text.startswith("MediaFlo profile, interval "), text[:80])
        self.assertRegex(text.splitlines()[0], r"CPU [\d.]+%, RSS \d+ MB")
        self.assertRegex(text, r"Timer\s+QTimer\(10 ms, in NoneType\) #test-ticker")
        self.assertIn("Spinning test window", text)
        self.assertRegex(text, r"[\d.]+ fps\s+\d+\s+QQuickWidget\s+Spinning test window\s+visible=True")
        frames = [line for line in text.splitlines() if "Spinning test window" in line and "fps" in line]
        self.assertTrue(frames and not frames[0].strip().startswith("0.0 fps"), frames)
        self.assertIn("Running QML animations and Timers:", text)
        self.assertRegex(text, r"QQuickNumberAnimation #spinner in .*\[window: Spinning test window, visible=True\]")
        self.assertIn("Top stacks", text)
        self.assertIn("== Windows ==", text)

    def test_report_goes_to_the_log_and_stderr(self):
        profiler = profiling.start(self.app, environment={"MEDIAFLO_PROFILE": "30"})
        with patch("sys.stderr") as stderr:
            text = profiler.report()
        self.assertTrue(stderr.write.called)
        profiler.report(final=True)
        logged = self.log.read_text(encoding="utf-8")
        self.assertIn(text, logged)
        self.assertEqual(logged.count("MediaFlo profile, interval"), 2)
        self.assertIn("(final, on quit)", logged)

    def test_the_interval_timer_writes_reports_and_quitting_writes_the_last(self):
        profiler = profiling.start(self.app, environment={"MEDIAFLO_PROFILE": "1"})
        profiler.timer.setInterval(100)
        self.spin(450, until=lambda: self.log.exists() and self.log.read_text(encoding="utf-8").count("MediaFlo profile, interval") >= 2)
        self.assertGreaterEqual(self.log.read_text(encoding="utf-8").count("MediaFlo profile, interval"), 2)
        profiler.finish()
        self.assertIn("(final, on quit)", self.log.read_text(encoding="utf-8"))
        self.assertIsNone(profiling.active)
        self.assertEqual(sampler_threads(), [])

    def test_python_time_is_counted_as_busy_and_the_wait_as_idle(self):
        profiler = profiling.start(self.app, environment={"MEDIAFLO_PROFILE": "30"})

        def busy():
            end = __import__("time").monotonic() + 0.3
            while __import__("time").monotonic() < end:
                pass

        QTimer.singleShot(100, busy)
        self.spin(700)
        text = profiler.report()
        self.assertIn("test_profiling.py", text)
        self.assertRegex(text, r"\d+:busy")
        self.assertRegex(text, r"idle\): \d+ = \d")

    def test_it_never_raises(self):
        profiler = profiling.start(self.app, environment={"MEDIAFLO_PROFILE": "30"})
        with patch.object(profiling.Profiler, "build", side_effect=RuntimeError("boom")):
            text = profiler.report()
        self.assertIn("the report failed", text)
        with patch.object(profiling, "log_path", side_effect=OSError("no folder")):
            profiler.report()
        with patch.object(profiling.Profiler, "start", side_effect=RuntimeError("no start")):
            self.stop()
            self.assertIsNone(profiling.start(self.app, environment={"MEDIAFLO_PROFILE": "1"}))
        self.assertIsNone(profiling.active)


if __name__ == "__main__":
    unittest.main()

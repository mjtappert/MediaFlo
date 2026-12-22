from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import threading
import time
import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QThreadPool
from PySide6.QtGui import QEnterEvent
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo.core import Item
from mediaflo.jobs import JobQueue
from mediaflo.queue_table import PILL_ROLE


def wait_until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    return condition()


class JobQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.queue = JobQueue(QThreadPool.globalInstance())
        self.addCleanup(QThreadPool.globalInstance().waitForDone)

    def test_jobs_run_one_at_a_time_in_order_and_lock_their_files(self):
        first, second = Item(Path("a.mp4")), Item(Path("b.mp4"))
        release = threading.Event()
        order, finished = [], []

        def run(name):
            def work(control):
                order.append(name)
                if name == "first":
                    release.wait(5)
                return name
            return work

        self.queue.add("First", [first], run("first"), lambda result, cancelled: finished.append((result, cancelled)))
        self.queue.add("Second", [second], run("second"), lambda result, cancelled: finished.append((result, cancelled)))
        self.assertTrue(wait_until(lambda: order == ["first"]))
        self.assertEqual((self.queue.state(first), self.queue.state(second), self.queue.state(Item(Path("c.mp4")))),
                         ("running", "queued", ""))
        release.set()
        self.assertTrue(wait_until(lambda: not self.queue.active))
        self.assertEqual(order, ["first", "second"])
        self.assertEqual(finished, [("first", False), ("second", False)])
        self.assertFalse(self.queue.locked(first))

    def test_files_in_the_running_job_are_written_one_at_a_time(self):
        files = [Item(Path(f"e0{number}.mp4")) for number in (1, 2, 3)]
        release = threading.Event()
        self.addCleanup(release.set)

        def work(control):
            control.describe(file="e02.mp4", index=1, count=3)
            release.wait(5)

        self.queue.add("Apply 3 files", files, work, lambda result, cancelled: None)
        self.assertTrue(wait_until(lambda: self.queue.current is not None and self.queue.current.detail))
        self.assertEqual([self.queue.state(item) for item in files], ["written", "running", "queued"])

    def test_cancelling_drops_a_waiting_job_and_stops_the_running_one_between_files(self):
        release = threading.Event()
        finished, steps = [], []

        def work(control):
            for step in range(3):
                if control.cancelled:
                    break
                steps.append(step)
                release.wait(5)
            return len(steps)

        running = self.queue.add("Running", [Item(Path("a.mp4"))], work, lambda result, cancelled: finished.append((result, cancelled)))
        waiting = self.queue.add("Waiting", [Item(Path("b.mp4"))], lambda control: "never", lambda result, cancelled: finished.append(result))
        self.assertTrue(wait_until(lambda: steps == [0]))
        self.queue.cancel(waiting)
        self.queue.cancel(running)
        release.set()
        self.assertTrue(wait_until(lambda: not self.queue.active))
        self.assertEqual(finished, [(1, True)])

    def test_a_job_that_raises_is_reported_and_the_next_one_still_runs(self):
        failures, finished = [], []
        self.queue.failed.connect(lambda job, error: failures.append((job.description, error)))
        self.queue.add("Broken", [], lambda control: 1 / 0, lambda result, cancelled: None)
        self.queue.add("Fine", [], lambda control: "ok", lambda result, cancelled: finished.append(result))
        self.assertTrue(wait_until(lambda: not self.queue.active))
        self.assertEqual(failures, [("Broken", "division by zero")])
        self.assertEqual(finished, ["ok"])

    def test_time_left_is_estimated_from_progress(self):
        release = threading.Event()
        job = self.queue.add("Copy", [], lambda control: release.wait(5), lambda result, cancelled: None)
        self.addCleanup(release.set)
        job.started = time.monotonic() - 60
        job.progress = (25, 100)
        elapsed, left = self.queue.remaining(job)
        self.assertAlmostEqual(elapsed, 60, delta=1)
        self.assertAlmostEqual(left, 180, delta=3)
        job.progress = (0, 100)
        self.assertIsNone(self.queue.remaining(job)[1])


class FlyoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_times_are_said_the_way_people_say_them(self):
        from mediaflo.queue_flyout import duration_words
        self.assertEqual([duration_words(seconds) for seconds in (45, 754, 3900)], ["45 s", "12 min", "1 h 05 min"])

    def test_a_copy_to_another_drive_shows_how_much_is_copied_and_how_fast(self):
        from mediaflo.queue_flyout import size_words, transfer_words
        self.assertEqual([size_words(count) for count in (512, 850_000_000, 4_500_000_000)], ["512 bytes", "850 MB", "4.5 GB"])
        self.assertEqual(transfer_words({"copied": 1_200_000_000, "size": 4_500_000_000, "speed": 85_000_000}),
                         "1.2 GB of 4.5 GB · 85 MB/s · 38 s left")
        self.assertEqual(transfer_words({"copied": 0, "size": 4_500_000_000, "speed": None}), "0 bytes of 4.5 GB")

    def test_copy_progress_is_reported_a_few_times_a_second(self):
        from unittest.mock import Mock
        from mediaflo.ui_apply import transfer_reporter
        control = Mock()
        with patch("mediaflo.ui_apply.time.monotonic", side_effect=[100.0, 100.0, 100.1, 102.0, 102.05, 104.0]):
            report = transfer_reporter(control, file="Dune.mkv", index=0, count=1)
            for copied in (0, 10, 200, 210, 400):
                report(copied, 400)
        details = [call.kwargs for call in control.describe.call_args_list]
        # 10 bytes in at 0.1 s is too soon to show again, and so is 210 at 2.05 s; the end is always shown.
        self.assertEqual([detail["copied"] for detail in details], [0, 200, 400])
        self.assertEqual([detail["speed"] for detail in details], [None, 100.0, 100.0])
        self.assertEqual(details[-1], {"file": "Dune.mkv", "index": 0, "count": 1, "percent": 100, "copied": 400, "size": 400, "speed": 100.0})

    def test_waiting_jobs_are_listed_and_a_long_queue_is_shortened(self):
        from mediaflo.queue_flyout import QueueFlyout
        from PySide6.QtWidgets import QWidget
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        flyout = QueueFlyout(parent)
        queue = JobQueue(QThreadPool.globalInstance())
        release = threading.Event()
        self.addCleanup(QThreadPool.globalInstance().waitForDone)
        self.addCleanup(release.set)
        queue.add("Apply 20 files", [], lambda control: release.wait(5), lambda result, cancelled: None)
        for number in range(7):
            queue.add(f"Rename {number + 1} files", [], lambda control: None, lambda result, cancelled: None)
        self.assertTrue(wait_until(lambda: queue.current is not None))
        queue.current.started = time.monotonic() - 754
        queue.current.progress = (5, 20)
        queue.current.worker.cancel()
        flyout.show_queue(queue)
        state = flyout.bridge.state
        self.assertEqual(state["waiting"].splitlines(), [f"Rename {number} files" for number in range(1, 6)] + ["and 2 more jobs"])
        self.assertTrue(flyout.root.findChild(QQuickItem, "flyoutWaitingTitle").property("visible"))
        self.assertEqual(state["left"], "About 37 min left")
        self.assertTrue(state["stopping"])
        # Without a file name yet, the file lines stay hidden.
        self.assertFalse(state["fileVisible"])
        for job in list(queue.jobs)[1:]:
            queue.cancel(job)


class WindowQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        from mediaflo.ui import MainWindow
        state = patch.object(MainWindow, "state_root", return_value=self.folder / "state")
        state.start()
        self.addCleanup(state.stop)
        self.window = MainWindow()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(QThreadPool.globalInstance().waitForDone)
        self.window.items = [Item(self.folder / name, filename=name) for name in ("e01.mp4", "e02.mp4")]
        for item in self.window.items:
            self.window.item_baselines[id(item)] = self.window.item_state(item)
        self.window.refresh()

    def select(self, row):
        self.window.table.clearSelection()
        self.window.table.selectRow(row)
        self.app.processEvents()

    def test_the_window_stays_usable_while_a_file_is_written(self):
        release = threading.Event()
        self.addCleanup(release.set)
        written = self.window.items[0]

        def work(control):
            control.report(1, 4)
            control.describe(file="e01.mp4", index=0, count=2, percent=40)
            release.wait(5)
            return "done"

        results = []
        self.window.show()
        self.select(0)
        self.window.run_job("Remove audio tracks from 1 file", [written], work, lambda result, cancelled: results.append(result))
        self.assertTrue(wait_until(lambda: self.window.jobs.current is not None and self.window.jobs.current.detail))
        self.assertFalse(self.window.busy)
        self.assertTrue(self.window.centralWidget().isEnabled())
        self.assertFalse(self.window.details.isEnabled())
        self.assertEqual(self.window.review_bridge.state["lock"]["headline"], "Being written")
        self.assertEqual(self.window.target_items(), [])
        self.assertEqual(self.window.table.item(0, 4).data(PILL_ROLE), ("rename", "Writing…"))
        flyout = self.window.jobs_flyout
        bridge = self.window.footer_view.bridge
        bridge.sync()
        self.assertTrue(bridge.state["jobs"]["visible"] and bridge.state["jobsProgress"]["visible"])
        bridge.hoverJobs(True, 600, 40, 120, 22)
        self.assertTrue(flyout.isVisible())
        state = flyout.bridge.state
        self.assertEqual((state["title"], state["file"]), ("Remove audio tracks from 1 file", "e01.mp4"))
        self.assertEqual((state["fileCount"], state["fileState"], state["fileProgress"]), ("File 1 of 2", "40% copied", 0.4))
        self.assertEqual((state["jobPercent"], state["jobProgress"]), ("25%", 0.25))
        self.assertTrue(state["elapsed"].startswith("Running for"))
        self.assertFalse(state["waitingVisible"])
        bridge.hoverJobs(False, 600, 40, 120, 22)
        enter = QEnterEvent(QPointF(5, 3), QPointF(5, 3), QPointF(605, 43))
        flyout.enterEvent(enter)
        self.assertFalse(flyout.hide_timer.isActive())
        self.assertTrue(flyout.isVisible(), "the card stays open while the pointer is over it")
        flyout.leaveEvent(QEvent(QEvent.Type.Leave))
        self.assertTrue(flyout.hide_timer.isActive())
        started = time.monotonic()
        self.assertTrue(wait_until(lambda: not flyout.isVisible()))
        self.assertGreaterEqual(time.monotonic() - started, 0.35)
        with patch.object(self.window.jobs_menu, "popup") as popup:
            bridge.openJobs(600, 40, 120, 22)
            QTest.mouseClick(flyout, Qt.MouseButton.LeftButton, pos=QPoint(5, 3))
        self.assertEqual(popup.call_count, 2)
        self.assertIn("Remove audio tracks from 1 file", self.window.jobs_button.text())

        self.select(1)
        self.assertTrue(self.window.details.isEnabled())
        self.window.filename.setText("Edited.mp4")
        self.window.save_current()
        self.assertEqual(self.window.items[1].filename, "Edited.mp4")
        self.assertEqual(self.window.target_items(), [self.window.items[1]])

        release.set()
        self.assertTrue(wait_until(lambda: not self.window.jobs.active))
        self.assertEqual(results, ["done"])
        self.assertFalse(self.window.jobs_button.isVisible())
        self.window.footer_view.bridge.sync()
        self.assertFalse(self.window.footer_view.bridge.state["jobs"]["visible"])
        self.assertEqual(self.window.items[1].filename, "Edited.mp4")
        self.select(0)
        self.assertTrue(self.window.details.isEnabled())
        self.assertEqual(self.window.review_bridge.state["lock"]["headline"], "")

    def test_files_being_written_stay_in_the_list_and_undo_waits(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.window.run_job("Apply 1 file", [self.window.items[0]], lambda control: release.wait(5), lambda result, cancelled: None)
        self.window.table.selectAll()
        self.window.remove_selected()
        self.assertEqual([item.path.name for item in self.window.items], ["e01.mp4"])
        with patch.object(QMessageBox, "information") as information:
            self.window.undo_changes()
        self.assertIn("write queue", information.call_args.args[2])

    def test_closing_waits_for_the_current_file(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.window.show()
        self.window.run_job("Apply 2 files", list(self.window.items), lambda control: release.wait(5), lambda result, cancelled: None)
        self.window.run_job("Rename 1 file", [], lambda control: None, lambda result, cancelled: None)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.assertFalse(self.window.close())
        self.assertTrue(self.window.isVisible())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(type(self.window), "restores_queue", return_value=False):
            self.assertFalse(self.window.close())
            self.assertEqual(len(self.window.jobs.jobs), 1)
            release.set()
            self.assertTrue(wait_until(lambda: not self.window.isVisible()))


if __name__ == "__main__":
    unittest.main()

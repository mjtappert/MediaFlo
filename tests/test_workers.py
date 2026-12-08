from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Slot
from PySide6.QtWidgets import QApplication

from mediaflo.workers import Worker, _registry


class Collector(QObject):
    def __init__(self):
        super().__init__()
        self.values = []

    @Slot(object)
    def received(self, value):
        self.values.append(value)


class WorkerLifetimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_until(self, condition, seconds=5):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        return condition()

    def test_results_arrive_after_the_caller_drops_every_reference(self):
        collector = Collector()
        for number in range(200):
            worker = Worker(lambda number=number: number)
            worker.signals.finished.connect(collector.received)
            worker.start()
            del worker
        self.assertTrue(self.wait_until(lambda: len(collector.values) == 200))
        self.assertEqual(sorted(collector.values), list(range(200)))
        self.assertTrue(self.wait_until(lambda: not _registry.active))

    def test_failures_are_reported_and_released(self):
        collector = Collector()
        worker = Worker(lambda: 1 / 0)
        worker.signals.failed.connect(collector.received)
        worker.start()
        del worker
        self.assertTrue(self.wait_until(lambda: len(collector.values) == 1))
        self.assertIn("division", collector.values[0])
        self.assertTrue(self.wait_until(lambda: not _registry.active))


if __name__ == "__main__":
    unittest.main()

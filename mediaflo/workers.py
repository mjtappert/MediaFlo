import threading

from PySide6.QtCore import QObject, QRunnable, Signal, Slot, QThreadPool


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)
    detail = Signal(object)
    done = Signal(object)


class TaskControl:
    """Lets a background task report progress and notice a cancel request between steps."""

    def __init__(self, signals):
        self.signals = signals
        self.cancel_event = threading.Event()

    def report(self, done, total):
        self.signals.progress.emit(done, total)

    def describe(self, **detail):
        """Say what the task is doing now, such as the file it is on and how far through that file it is."""
        self.signals.detail.emit(detail)

    @property
    def cancelled(self):
        return self.cancel_event.is_set()


class Worker(QRunnable):
    def __init__(self, function, secret="", reports_progress=False):
        super().__init__()
        self.setAutoDelete(False)
        self.function = function
        self.secret = secret
        self.reports_progress = reports_progress
        self.signals = WorkerSignals()
        self.control = TaskControl(self.signals)

    def cancel(self):
        self.control.cancel_event.set()

    def start(self, pool=None):
        """Run on the thread pool, keeping this worker alive until its results have been delivered."""
        _registry.keep(self)
        (pool or QThreadPool.globalInstance()).start(self)

    def run(self):
        try:
            try:
                result = self.function(self.control) if self.reports_progress else self.function()
                self.signals.finished.emit(result)
            except Exception as error:
                message = str(error)
                if self.secret:
                    message = message.replace(self.secret, "[redacted]")
                self.signals.failed.emit(message)
            finally:
                self.signals.done.emit(self)
        except RuntimeError:
            # The app is shutting down and Qt has already deleted the signal object.
            pass


class _Registry(QObject):
    """Holds running workers so Python cannot free them before their queued results are delivered."""

    def __init__(self):
        super().__init__()
        self.active = set()

    def keep(self, worker):
        self.active.add(worker)
        worker.signals.done.connect(self.release)

    @Slot(object)
    def release(self, worker):
        self.active.discard(worker)


_registry = _Registry()

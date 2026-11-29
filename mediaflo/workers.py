import threading

from PySide6.QtCore import QObject, QRunnable, Signal


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)


class TaskControl:
    """Lets a background task report progress and notice a cancel request between steps."""

    def __init__(self, signals):
        self.signals = signals
        self.cancel_event = threading.Event()

    def report(self, done, total):
        self.signals.progress.emit(done, total)

    @property
    def cancelled(self):
        return self.cancel_event.is_set()


class Worker(QRunnable):
    def __init__(self, function, secret="", reports_progress=False):
        super().__init__()
        self.function = function
        self.secret = secret
        self.reports_progress = reports_progress
        self.signals = WorkerSignals()
        self.control = TaskControl(self.signals)

    def cancel(self):
        self.control.cancel_event.set()

    def run(self):
        try:
            result = self.function(self.control) if self.reports_progress else self.function()
            self.signals.finished.emit(result)
        except Exception as error:
            message = str(error)
            if self.secret:
                message = message.replace(self.secret, "[redacted]")
            self.signals.failed.emit(message)

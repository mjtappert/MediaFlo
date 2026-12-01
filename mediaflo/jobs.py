"""Runs the jobs that write files, such as Apply, Batch rename, and Remove audio tracks, one at a time and in order,
while the window stays usable. The files in a job are locked from when it is added until it finishes, so nothing edits
a file that is being written."""

import itertools
import time

from PySide6.QtCore import QObject, Signal

from .workers import Worker

_numbers = itertools.count(1)


class Job:
    """One queued write. `run(control)` does the work in the background and returns its result; `finished(result,
    cancelled)` then runs in the window. `items` are the files it locks."""

    def __init__(self, description, items, run, finished):
        self.number = next(_numbers)
        self.description = description
        self.items = list(items)
        self.run = run
        self.finished = finished
        self.worker = None
        self.progress = (0, 0)
        # What the job is doing now, from TaskControl.describe(): the file, its number, how many, and its percent.
        self.detail = {}
        self.started = None

    @property
    def running(self):
        return self.worker is not None


class JobQueue(QObject):
    """Write jobs waiting their turn and the one running now. `changed` is emitted when a job is added, starts, or
    ends; `progressed` when the running job reports progress; `failed` with a job's error message."""

    changed = Signal()
    progressed = Signal()
    failed = Signal(object, str)

    def __init__(self, pool, parent=None):
        super().__init__(parent)
        self.pool = pool
        self.jobs = []

    def add(self, description, items, run, finished):
        job = Job(description, items, run, finished)
        self.jobs.append(job)
        self.start_next()
        self.changed.emit()
        return job

    @property
    def active(self):
        return bool(self.jobs)

    @property
    def current(self):
        return self.jobs[0] if self.jobs and self.jobs[0].running else None

    def state(self, item):
        """"running" for the file being written now, "written" for one its job has finished with, "queued" for one
        waiting its turn, or "" for a file that is free to change. A job's files are written in the order it was
        given them, and it says which one it is on with TaskControl.describe(index=...)."""
        for job in self.jobs:
            for position, locked in enumerate(job.items):
                if locked is not item:
                    continue
                if not job.running:
                    return "queued"
                index = job.detail.get("index")
                if index is None:
                    return "running"
                return "written" if position < index else "running" if position == index else "queued"
        return ""

    def locked(self, item):
        return bool(self.state(item))

    def start_next(self):
        if not self.jobs or self.jobs[0].running:
            return
        job = self.jobs[0]
        job.worker = Worker(job.run, reports_progress=True)
        job.worker.signals.finished.connect(lambda result, job=job: self.job_ended(job, result))
        job.worker.signals.failed.connect(lambda error, job=job: self.job_failed(job, error))
        job.worker.signals.progress.connect(lambda done, total, job=job: self.job_progressed(job, done, total))
        job.worker.signals.detail.connect(lambda detail, job=job: self.job_described(job, detail))
        job.started = time.monotonic()
        job.worker.start(self.pool)

    def job_progressed(self, job, done, total):
        job.progress = (done, total)
        self.progressed.emit()

    def job_described(self, job, detail):
        moved_on = detail.get("index") != job.detail.get("index")
        job.detail = detail
        self.progressed.emit()
        if moved_on:
            self.changed.emit()

    def job_ended(self, job, result):
        cancelled = job.worker.control.cancelled
        self.remove(job)
        try:
            job.finished(result, cancelled)
        finally:
            self.start_next()
            self.changed.emit()

    def job_failed(self, job, error):
        self.remove(job)
        self.failed.emit(job, error)
        self.start_next()
        self.changed.emit()

    def remaining(self, job):
        """(seconds the job has run, seconds it probably still needs or None), from how far it has got so far."""
        elapsed = time.monotonic() - job.started if job.started else 0.0
        done, total = job.progress
        fraction = done / total if total else 0.0
        if fraction < 0.02 or elapsed < 5:
            return elapsed, None
        return elapsed, elapsed * (1 - fraction) / fraction

    def remove(self, job):
        self.jobs = [queued for queued in self.jobs if queued is not job]

    def cancel(self, job):
        """Take a waiting job out of the queue, or stop the running one after the file it is on."""
        if job.running:
            job.worker.cancel()
        else:
            self.remove(job)
        self.changed.emit()

    def cancel_all(self):
        for job in list(self.jobs):
            self.cancel(job)

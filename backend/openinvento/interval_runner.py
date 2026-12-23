import logging
import threading

from django.db import close_old_connections

logger = logging.getLogger(__name__)


class IntervalRunner:
    """Runs each job in a thread of its own, with a fixed pause between two runs."""

    def __init__(self, jobs):
        self.jobs = tuple(jobs)
        self._stop = threading.Event()
        self._threads = []

    def start(self):
        for job in self.jobs:
            # Daemon threads: they must not keep the scheduler process alive when it is stopped.
            thread = threading.Thread(target=self._run, args=(job,), name=f"interval: {job.name}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self, timeout=None):
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout)

    def _run(self, job):
        while not self._stop.is_set():
            close_old_connections()
            try:
                job.job()
            except Exception:
                logger.exception("Interval job failed: %s", job.name)
            finally:
                close_old_connections()
            self._stop.wait(job.seconds)

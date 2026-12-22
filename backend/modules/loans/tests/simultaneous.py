"""Requests that really run at the same time. The database of the tests is in memory, where all threads share a connection."""

import sqlite3
import tempfile
from pathlib import Path
from threading import Barrier, Thread

from django.db import connection, connections


def run_simultaneously(*calls, afterwards):
    """Run the calls at the same time, each in a thread with its own connection to a copy of the test database.

    Returns their results and the result of ``afterwards``, which sees what they left in the copy. The test database itself
    doesn't change.
    """
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "copy.sqlite3"
        connection.ensure_connection()
        copy = sqlite3.connect(path)
        # Not backup(): it waits for the end of the test's transaction.
        copy.executescript("\n".join(connection.connection.iterdump()))
        copy.close()
        barrier = Barrier(len(calls))
        results = _in_threads([lambda call=call: (barrier.wait(timeout=10), call())[1] for call in calls], path)
        return results, _in_threads([afterwards], path)[0]


def _in_threads(calls, path):
    results = [None] * len(calls)

    def work(index, call):
        # Connections belong to a thread, so this changes only its own one.
        own = connections["default"]
        own.settings_dict = {**own.settings_dict, "NAME": str(path)}
        try:
            results[index] = call()
        except Exception as error:
            results[index] = error
        finally:
            own.close()

    threads = [Thread(target=work, args=item) for item in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results

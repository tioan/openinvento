"""Brings labels to a printer over the network. Runs in threads that don't touch the database."""

import socket
import time
from dataclasses import dataclass, field

from inventory.labels import LabelContent, LabelError, render_label

from . import brother_pt, problems, snmp
from .addresses import resolve
from .problems import PrintProblem

# The raw port of nearly every network printer. Not configurable, so nobody can talk to other services with it.
PORT = 9100
CONNECT_SECONDS = 5
# The printer takes no data while its memory is full and it prints or cools down.
STALL_SECONDS = 120
# The whole job, so a slow receiver can't hold the queue: a label takes about a second.
JOB_SECONDS = 120
SECONDS_PER_LABEL = 5
CHUNK = 16384
# After the last byte, to notice a connection that is refused after all. The printer itself says nothing.
GOODBYE_SECONDS = 2
# How long to look at the printer after a job.
WATCH_SECONDS = 60
WATCH_AT_LEAST_SECONDS = 4
WATCH_PAUSE = 2


@dataclass
class Work:
    """All a thread needs to know about a job. sent is read by the queue while the thread is at work."""

    host: str
    media: str
    layout: str
    half_cut: bool
    labels: list
    sent: int = 0
    tells_state: bool | None = None
    address: str = field(default="", repr=False)


def read_status(address):
    return brother_pt.read_status(snmp.ask(address))


def send(work):
    """Print the labels. Raises PrintProblem, whose started tells whether something may have been printed."""
    pages = _pages(work)
    work.address = resolve(work.host)
    status = read_status(work.address)
    work.tells_state = status is not None
    if status and (problem := brother_pt.find_problem(status, work.media)):
        raise problem
    try:
        connection = socket.create_connection((work.address, PORT), timeout=CONNECT_SECONDS)
    except OSError:
        raise PrintProblem(problems.NO_ANSWER) from None
    until = time.monotonic() + JOB_SECONDS + SECONDS_PER_LABEL * len(pages)
    with connection:
        try:
            _send_all(connection, brother_pt.START, until)
            for data in pages:
                _send_all(connection, data, until)
                work.sent += 1
            _say_goodbye(connection)
        except OSError:
            raise PrintProblem(problems.INTERRUPTED, started=True) from None


def _pages(work):
    """The commands for each label. All of them before the first one is sent, so a mistake prints nothing."""
    try:
        images = [render_label(content(label), work.layout, work.media).image for label in work.labels]
        return [
            brother_pt.page(image, work.media, index, len(images), half_cut=work.half_cut)
            for index, image in enumerate(images)
        ]
    except (LabelError, KeyError, TypeError, ValueError):
        raise PrintProblem(problems.NOT_DRAWABLE) from None


def content(label):
    # Jobs from before labels could list the contents of a box have no lines.
    return LabelContent(
        label["value"], label["identifier"], label["name"], label["label_code"],
        tuple(label.get("lines", ())), label.get("more", 0),
    )


def _send_all(connection, data, until):
    for start in range(0, len(data), CHUNK):
        left = until - time.monotonic()
        if left <= 0:
            raise TimeoutError("The time for this job is over.")
        connection.settimeout(min(left, STALL_SECONDS))
        connection.sendall(data[start:start + CHUNK])


def _say_goodbye(connection):
    """Wait a moment for the other side to close. If it breaks the connection instead, labels may be missing."""
    connection.shutdown(socket.SHUT_WR)
    until = time.monotonic() + GOODBYE_SECONDS
    while (left := until - time.monotonic()) > 0:
        connection.settimeout(left)
        try:
            if not connection.recv(1024):
                return
        except TimeoutError:
            return


def watch(address):
    """What went wrong while the labels came out, or None. Only for printers that tell their state."""
    start = time.monotonic()
    while True:
        status = read_status(address)
        if status is None:
            return None
        if status.error:
            return PrintProblem(status.error, started=True)
        spent = time.monotonic() - start
        if spent >= WATCH_SECONDS or (not status.printing and spent >= WATCH_AT_LEAST_SECONDS):
            return None
        time.sleep(WATCH_PAUSE)


def look(host, media):
    """For the administration: whether the printer answers and what is in it. Prints nothing."""
    try:
        address = resolve(host)
    except PrintProblem as problem:
        return {"reachable": False, "tells_state": None, "width_mm": None, "problem": problem}
    try:
        socket.create_connection((address, PORT), timeout=CONNECT_SECONDS).close()
        reachable = True
    except OSError:
        reachable = False
    status = read_status(address)
    if not reachable:
        problem = PrintProblem(problems.NO_ANSWER)
    else:
        problem = status and brother_pt.find_problem(status, media)
    return {
        "reachable": reachable, "tells_state": status is not None,
        "width_mm": status.width_mm if status else None, "problem": problem or None,
    }

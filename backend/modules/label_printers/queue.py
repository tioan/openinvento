"""The queue of print jobs, worked on in the scheduler process.

What must never happen is that labels come out twice. So a job is claimed with a conditional update, only one is
sent to a printer at a time, and it is only tried again on its own as long as nothing was sent. The threads that
talk to the printers don't touch the database, as in modules/notifications/sending.py.
"""

import logging
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from account_auth.models import InstanceSettings
from account_auth.roles import may
from inventory.models import InventoryEntry

from . import problems
from .models import LabelPrinter, PrintJob
from .problems import PrintProblem
from .sending import Work, send, watch

logger = logging.getLogger(__name__)

State = PrintJob.State

THREADS = 4
RETRY_PAUSE = timedelta(seconds=10)
RETRY_FOR = timedelta(minutes=5)
# A label that somebody wanted hours ago would come as a surprise.
EXPIRE_AFTER = timedelta(hours=1)
RENEW_SECONDS = 10
# A job that nobody renewed for this long belongs to a process that was stopped.
STALE_AFTER = timedelta(seconds=90)
KEEP_FOR = timedelta(days=7)

ALIVE_KEY = "label-printers:worker-alive"
ALIVE_SECONDS = 120


def module_enabled():
    return "label_printers" in InstanceSettings.get_solo().enabled_modules


def worker_running():
    """Whether the process that prints is running, or None if this can't be told."""
    if settings.USE_LOCAL_CACHE:
        # Every process has its own cache then, so the sign from the scheduler doesn't arrive here.
        return None
    return cache.get(ALIVE_KEY) is not None


def _sign_of_life():
    now = timezone.now().timestamp()
    last = cache.get(ALIVE_KEY)
    if last is None or now - last > ALIVE_SECONDS / 4:
        cache.set(ALIVE_KEY, now, ALIVE_SECONDS)


@dataclass
class Task:
    """A job in a thread: first it is sent, then the printer is watched for a moment."""

    job: PrintJob
    work: Work
    watching: bool = False
    renewed: float = 0
    noted: int = 0


def print_due_jobs():
    """Send what is waiting, to several printers side by side. Runs every few seconds."""
    _sign_of_life()
    if not module_enabled():
        return
    _tidy_up()
    running = {}
    with ThreadPoolExecutor(THREADS, thread_name_prefix="label-printers") as pool:
        while True:
            busy = {task.job.printer_id for task in running.values()}
            while len(running) < THREADS and (job := _claim_next(busy)) is not None:
                busy.add(job.printer_id)
                printer = job.printer
                work = Work(printer.host, job.media, job.layout, printer.half_cut, job.labels)
                running[pool.submit(send, work)] = Task(job, work, renewed=time.monotonic())
            if not running:
                return
            finished, _ = wait(running, timeout=1, return_when=FIRST_COMPLETED)
            for future in finished:
                task = running.pop(future)
                if task.watching:
                    _watched(task, future)
                elif _sent(task, future) and task.work.tells_state:
                    task.watching = True
                    running[pool.submit(watch, task.work.address)] = task
            _renew(running.values())
            _sign_of_life()


def _tidy_up():
    now = timezone.now()
    # Looks before it writes, because an update takes the write lock of SQLite even if nothing matches.
    stale = PrintJob.objects.filter(state=State.SENDING, claimed_at__lt=now - STALE_AFTER)
    if stale.exists():
        stale.update(state=State.UNCLEAR, error=problems.STOPPED, error_params={}, finished_at=now)
    expired = PrintJob.objects.filter(state=State.QUEUED, created_at__lt=now - EXPIRE_AFTER)
    if expired.exists():
        expired.update(state=State.FAILED, error=problems.EXPIRED, error_params={}, finished_at=now)


def _claim_next(busy):
    """Mark the next job as being sent and return it. Each printer gets its jobs in their order."""
    now = timezone.now()
    seen = set(busy)
    seen.update(PrintJob.objects.filter(state=State.SENDING).values_list("printer_id", flat=True))
    waiting = (
        PrintJob.objects.filter(state=State.QUEUED).select_related("printer").defer("labels").order_by("created_at", "pk")
    )
    for job in waiting:
        if job.printer_id in seen:
            continue
        labels = _labels_to_print(job)
        if problem := _why_not(job) or (None if labels else problems.DELETED):
            _fail(PrintJob.objects.filter(pk=job.pk), problem)
            continue
        seen.add(job.printer_id)
        if job.next_attempt_at and job.next_attempt_at > now:
            continue
        job.first_attempt_at = job.first_attempt_at or now
        try:
            with transaction.atomic():
                claimed = PrintJob.objects.filter(pk=job.pk, state=State.QUEUED).update(
                    state=State.SENDING, claimed_at=now, first_attempt_at=job.first_attempt_at, labels=labels,
                )
        except IntegrityError:
            # Another process was faster with another job for this printer.
            continue
        if claimed:
            job.labels = labels
            return job
    return None


def _labels_to_print(job):
    """The labels of a job without those of entries that were deleted in the meantime."""
    entries = {label["entry"] for label in job.labels if label.get("entry")}
    deleted = InventoryEntry.everything.filter(pk__in=entries, trashed_at__isnull=False).values_list("pk", flat=True)
    deleted = {str(pk) for pk in deleted}
    return [label for label in job.labels if str(label.get("entry")) not in deleted] if deleted else job.labels


def _why_not(job):
    """Between the request and printing, somebody can take away the printer, or the role of the person.

    Returns the code of the problem, or None.
    """
    if job.origin == PrintJob.Origin.TEST:
        return None
    if not job.printer.enabled or not job.printer.assignments.filter(inventory=job.inventory_id).exists():
        return problems.NOT_AVAILABLE
    return None if may(job.created_by_id, job.inventory_id, "edit") else problems.NOT_ALLOWED


def _fail(jobs, code, params=None):
    return jobs.filter(state=State.QUEUED).update(
        state=State.FAILED, error=code, error_params=params or {}, finished_at=timezone.now(),
    )


def _problem(future, task):
    """What went wrong in the thread, or None. A mistake of ours is logged and counts as a problem as well."""
    error = future.exception()
    if error is None:
        return None
    if isinstance(error, PrintProblem):
        return error
    logger.error("Printing the job %s failed.", task.job.pk, exc_info=error)
    # Nobody knows how far it came.
    return PrintProblem(problems.INTERRUPTED, started=True)


def _sent(task, future):
    """Store how sending ended. Returns whether everything went to the printer."""
    job, problem = task.job, _problem(future, task)
    now = timezone.now()
    # Only while it is still ours: a job that wasn't renewed in time is unclear already and stays so.
    mine = PrintJob.objects.filter(pk=job.pk, state=State.SENDING)
    printer = LabelPrinter.objects.filter(pk=job.printer_id)
    if problem is None:
        mine.update(
            state=State.SENT, sent_count=task.work.sent, error="", error_params={}, finished_at=now,
        )
        printer.update(last_success_at=now, last_error="", tells_state=task.work.tells_state)
        return True

    result = {"error": problem.code, "error_params": problem.params, "sent_count": task.work.sent}
    if problem.started:
        mine.update(state=State.UNCLEAR, finished_at=now, **result)
    elif problem.code in problems.TEMPORARY and now - job.first_attempt_at < RETRY_FOR:
        mine.update(state=State.QUEUED, next_attempt_at=now + RETRY_PAUSE, **result)
    else:
        mine.update(state=State.FAILED, finished_at=now, **result)
        if problem.code in problems.TEMPORARY:
            # Those behind it have waited as long. Otherwise each of them would hold up the next for as long again.
            _fail(PrintJob.objects.filter(printer=job.printer_id, created_at__lt=now - RETRY_FOR), problem.code)
    known = {} if task.work.tells_state is None else {"tells_state": task.work.tells_state}
    printer.update(last_error=problem.code, **known)
    return False


def _watched(task, future):
    """After the job, the printer said that something went wrong, for example that the tape is at its end."""
    problem = _problem(future, task) if future.exception() else future.result()
    if problem is None:
        return
    PrintJob.objects.filter(pk=task.job.pk, state=State.SENT).update(
        state=State.UNCLEAR, error=problem.code, error_params=problem.params,
    )
    LabelPrinter.objects.filter(pk=task.job.printer_id).update(last_error=problem.code)


def _renew(tasks):
    """Show that the jobs are still being worked on, and how far they are."""
    for task in tasks:
        if task.watching:
            continue
        moment, sent = time.monotonic(), task.work.sent
        if moment - task.renewed >= RENEW_SECONDS or sent != task.noted:
            task.renewed, task.noted = moment, sent
            PrintJob.objects.filter(pk=task.job.pk, state=State.SENDING).update(
                claimed_at=timezone.now(), sent_count=sent,
            )


def delete_old_jobs():
    # The names of entries are in there, so they don't stay for longer than somebody needs them.
    PrintJob.objects.filter(created_at__lt=timezone.now() - KEEP_FOR).exclude(state=State.SENDING).delete()

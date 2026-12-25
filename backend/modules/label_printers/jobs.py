"""Creating print jobs."""

from django.db import IntegrityError, transaction

from inventory.label_contents import label_error
from inventory.labels import MAX_LABELS, MEDIA, LabelContent, LabelError, check_label
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .models import PrintJob
from .queue import worker_running
from .sending import content

MAX_WAITING = 20
MAX_COPIES = 5


def find_repeated(uuid, user):
    """The job of a request that was sent again, for example because its answer got lost on the way."""
    job = PrintJob.objects.filter(pk=uuid).first()
    if job is not None and job.created_by_id != user.pk:
        raise invalid_parameter("uuid")
    return job


def label_data(entry, label):
    return {
        "entry": entry and str(entry.pk), "value": label.value, "identifier": label.identifier, "name": label.name,
        "label_code": label.label_code, "lines": list(label.lines), "more": label.more,
    }


def check_ready(printer):
    """Refuse a job that couldn't be printed soon."""
    if worker_running() is False:
        raise api_error(ApiError.PRINTING_NOT_RUNNING)
    if printer.jobs.filter(state=PrintJob.State.QUEUED).count() >= MAX_WAITING:
        raise api_error(ApiError.PRINTER_QUEUE_FULL)


def create_job(printer, user, labels, layout, *, uuid, inventory=None, origin=PrintJob.Origin.PERSON):
    """Put labels into the queue. A second call with the same uuid gives the job of the first one."""
    if len(labels) > MAX_LABELS:
        raise invalid_parameter("copies", max_items=MAX_LABELS)
    if layout not in MEDIA[printer.media].layouts:
        # The printer got another label size since the job that is repeated.
        layout = MEDIA[printer.media].layouts[0]
    try:
        for label in {content(label) for label in labels}:
            check_label(label, layout, printer.media)
    except LabelError as error:
        raise label_error(error) from error
    try:
        with transaction.atomic():
            return PrintJob.objects.create(
                uuid=uuid, printer=printer, inventory=inventory, created_by=user, origin=origin, labels=labels,
                media=printer.media, layout=layout,
            )
    except IntegrityError:
        job = find_repeated(uuid, user)
        if job is None:
            raise
        return job


def test_label(printer):
    """What the test of an administrator prints. Its code belongs to nothing, so a scan finds no entry."""
    return label_data(None, LabelContent("OPENINVENTO-TEST", "TEST", f"OpenInvento {printer.size.width_mm} mm"))

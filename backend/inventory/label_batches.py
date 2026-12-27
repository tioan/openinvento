"""Label codes that are printed in advance, before they belong to an entry.

A batch has codes for the things of one inventory. The first scan says what such a code is on, and from then on it is
the label of that entry like any other (see label_codes.py). All codes are in one table, so none can exist twice.

Whoever may not see an inventory must not find out which free codes it has. So the views get a label from
find_label(), which gives the same answer for the codes of others as for unknown ones.
"""

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from openinvento.api_errors import ApiError, api_error

from .entry_events import track_entry_changes
from .label_codes import MAX_ATTEMPTS, generate_label_code, normalize_label_code
from .models import Label, LabelBatch

MAX_BATCH = 500
# In all batches of an inventory together.
MAX_UNASSIGNED = 2000


def create_batch(inventory, count, user=None, note=""):
    """Create a batch with ``count`` new codes."""
    with transaction.atomic():
        batch = LabelBatch.objects.create(inventory=inventory, created_by=user, count=count, note=note)
        unassigned = Label.objects.filter(batch__inventory=inventory, entry__isnull=True).count()
        if unassigned + count > MAX_UNASSIGNED:
            raise api_error(ApiError.TOO_MANY_LABELS, params={"max": MAX_UNASSIGNED, "unassigned": unassigned})
        for _ in range(MAX_ATTEMPTS):
            codes = {generate_label_code() for _ in range(count)}
            while len(codes) < count:
                codes.add(generate_label_code())
            try:
                with transaction.atomic():
                    Label.objects.bulk_create(Label(batch=batch, code=code) for code in codes)
            except IntegrityError:
                # One of them is taken.
                continue
            return batch
        raise RuntimeError("Could not find enough free label codes.")


def free_labels(batch, after=None, limit=None):
    """The free labels of a batch in the order they were made, at most ``limit``, and where the next part starts.

    That is the ``after`` for the next call, or None if nothing is left. Unlike an offset, it skips nothing if somebody
    assigns a label between two parts.
    """
    labels = batch.labels.filter(entry__isnull=True).order_by("pk")
    if after is not None:
        labels = labels.filter(pk__gt=after)
    if limit is None:
        return list(labels), None
    found = list(labels[:limit + 1])
    return found[:limit], found[limit - 1].pk if len(found) > limit else None


def still_free(codes, inventory_id):
    """Which of these codes are still free in a batch of this inventory."""
    return set(
        Label.objects.filter(code__in=codes, entry__isnull=True, batch__inventory=inventory_id).values_list("code", flat=True)
    )


def find_unassigned(value, inventories):
    """The free label with this scanned or typed code in a batch of one of these inventories, or None."""
    return _find(value, Q(entry__isnull=True, batch__inventory__in=inventories))


def find_label(value, inventories):
    """The label with this scanned or typed code, free or not. A 404 if it isn't in one of these inventories."""
    label = _find(
        value, Q(entry__inventory__in=inventories) | Q(entry__isnull=True, batch__inventory__in=inventories),
    )
    if label is None:
        raise api_error(ApiError.CODE_NOT_FOUND)
    return label


def _find(value, where):
    code = normalize_label_code(value)
    if code is None:
        return None
    return Label.objects.filter(where, code=code).select_related("entry__inventory", "batch__inventory").first()


def assign_label(label, entry):
    """Give an entry a free label. The caller has checked the role for the entry."""
    with track_entry_changes(entry, ["label_code"]):
        take_label(label, entry)


def take_label(label, entry):
    """assign_label() for an entry that is just being created, whose history starts with that."""
    if label.entry_id is not None:
        raise api_error(ApiError.LABEL_ALREADY_USED)
    if label.batch.inventory_id != entry.inventory_id:
        raise api_error(ApiError.LABEL_BATCH_ELSEWHERE)
    now = timezone.now()
    try:
        with transaction.atomic():
            taken = Label.objects.filter(pk=label.pk, entry__isnull=True).update(entry=entry, assigned_at=now)
    except IntegrityError:
        raise api_error(ApiError.ENTRY_HAS_LABEL) from None
    if not taken:
        raise api_error(ApiError.LABEL_ALREADY_USED)
    # Also sets entry.label.
    label.entry, label.assigned_at = entry, now


def unassign_label(label):
    """Take a label off its entry, so that it is free in its batch again. One that is free already stays that way."""
    entry = label.entry
    if entry is None:
        return
    if label.batch is None:
        raise api_error(ApiError.LABEL_NOT_FROM_BATCH)
    if label.batch.inventory_id != entry.inventory_id:
        raise api_error(ApiError.LABEL_BATCH_ELSEWHERE)
    with track_entry_changes(entry, ["label_code"]):
        Label.objects.filter(pk=label.pk, entry=entry).update(entry=None, assigned_at=None)

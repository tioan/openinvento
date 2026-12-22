"""How much of an entry is lent out or reserved on which days.

Everything is counted in whole days, both ends included. An article has as many pieces as its quantity
says, a box is one piece.

- An open loan takes its pieces until its due date. Without a due date nobody knows when they come back,
  so it takes them for good. An overdue loan takes them until today.
- An open reservation takes its pieces from its first to its last day.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from inventory.models import InventoryEntry
from openinvento.api_errors import ApiError, api_error

from .models import Loan, Reservation

# The server counts its days in one time zone (UTC). For a member it may already be the next day or still
# the day before, so checks against today allow this much in either direction.
DAY_TOLERANCE = timedelta(days=1)


@dataclass(frozen=True)
class Usage:
    """Pieces of an entry that are taken from start to end. Without an end they are taken for good."""

    start: date
    end: date | None
    quantity: int
    reserved: bool

    def covers(self, day):
        return self.start <= day and (self.end is None or day <= self.end)


@dataclass(frozen=True)
class Line:
    """Pieces of an entry that are lent out or reserved together with other lines. Without an end there is no due date."""

    entry: InventoryEntry
    start: date
    end: date | None
    quantity: int


def today():
    return timezone.localdate()


def due_day(loan):
    return timezone.localdate(loan.due_at) if loan.due_at else None


def capacity(entry):
    return max(entry.quantity, 0) if entry.type == "article" else 1


@contextmanager
def locked_entries(entry_ids):
    """Check and write the loans and reservations of entries without another request in between.

    The update changes nothing, it takes the write lock before the first read. Without it, two requests
    could both see a free entry and both reserve it. SQLite locks the database, PostgreSQL the rows.
    """
    with transaction.atomic():
        InventoryEntry.objects.filter(pk__in=entry_ids).update(quantity=F("quantity"))
        yield {entry.pk: entry for entry in InventoryEntry.objects.filter(pk__in=entry_ids)}


def usages(entry, *, without_loan=None, without_reservations=()):
    """Everything that takes pieces of the entry today or later."""
    result = []
    loans = Loan.objects.filter(entry=entry, returned_at__isnull=True).exclude(pk=without_loan)
    for loan in loans:
        due = due_day(loan)
        result.append(Usage(
            start=timezone.localdate(loan.lent_at),
            end=max(due, today()) if due else None,
            quantity=loan.quantity,
            reserved=False,
        ))
    reservations = Reservation.objects.open().filter(entry=entry, ends_on__gte=today() - DAY_TOLERANCE)
    result += [
        Usage(start=item.starts_on, end=item.ends_on, quantity=item.quantity, reserved=True)
        for item in reservations.exclude(pk__in=without_reservations)
    ]
    return result


def _peak_days(items, start, end):
    """The days on which the taken quantity can be highest: the first day, and each day something starts."""
    return {start} | {item.start for item in items if item.start > start and (end is None or item.start <= end)}


def available(entry, start, end, items):
    """The pieces that are free on every day from start to end (without an end: from start on)."""
    taken = max(
        sum(item.quantity for item in items if item.covers(day)) for day in _peak_days(items, start, end)
    )
    return max(capacity(entry) - taken, 0)


def require_available(entry, start, end, quantity, **without):
    """Refuse a reservation, or the loan it becomes, when the entry doesn't have enough free pieces."""
    free = available(entry, start, end, usages(entry, **without))
    if quantity > free:
        raise api_error(ApiError.ENTRY_NOT_AVAILABLE, params={"available": free})


def unavailable_lines(lines, **without):
    """The lines that can't be booked together, as pairs of their index and the pieces that are free for them.

    Lines of the same entry are counted together on the days they share. The lines are taken in their order, and one that
    doesn't fit takes nothing from the later ones, so all the others can be booked without it.
    """
    taken = {}
    result = []
    for index, line in enumerate(lines):
        if line.entry.pk not in taken:
            taken[line.entry.pk] = usages(line.entry, **without)
        items = taken[line.entry.pk]
        free = available(line.entry, line.start, line.end, items)
        if line.quantity > free:
            result.append((index, free))
        else:
            items.append(Usage(start=line.start, end=line.end, quantity=line.quantity, reserved=False))
    return result


def require_all_available(lines, **without):
    """Refuse all lines if one of them doesn't have enough free pieces, and name each that doesn't."""
    missing = unavailable_lines(lines, **without)
    if missing:
        raise api_error(ApiError.ENTRIES_NOT_AVAILABLE, params={"items": [
            {"index": index, "name": lines[index].entry.name, "available": free} for index, free in missing
        ]})


def require_unreserved(entry, end, quantity, *, without_loan=None):
    """Refuse a loan from today on when it would take pieces that a reservation needs.

    Days without a reservation aren't checked: loans that only overlap other loans were always possible.
    """
    start = today()
    items = usages(entry, without_loan=without_loan)
    # A due date in the past still takes the pieces today.
    end = max(end, start) if end else None
    for day in _peak_days(items, start, end):
        on_day = [item for item in items if item.covers(day)]
        free = capacity(entry) - sum(item.quantity for item in on_day)
        if quantity > free and any(item.reserved for item in on_day):
            first = min(item.start for item in on_day if item.reserved)
            raise api_error(ApiError.ENTRY_RESERVED, params={"from": first.isoformat()})

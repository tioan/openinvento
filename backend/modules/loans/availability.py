"""How much of an entry is lent out or reserved on which days.

Everything is counted in whole days, both ends included. An article has as many pieces as its quantity
says, a box is one piece.

- An open loan takes its pieces until its due date. Without a due date nobody knows when they come back,
  so it takes them for good. An overdue loan takes them until today.
- An open reservation takes its pieces from its first to its last day.
- A loan that came back with a problem that blocks lending keeps its pieces until the problem is resolved.
  Nobody knows when, so it takes them for good, like a loan without a due date.
- Pieces that another module holds for buyers are taken for good as well, see modules/holds.py.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date

from django.db import transaction
from django.db.models import F

from inventory.days import UNKNOWN_DAY_TOLERANCE, day_of, today
from inventory.models import InventoryEntry
from modules.holds import held_for_buyers
from openinvento.api_errors import ApiError, api_error

from .models import Loan, LoanCheck, Reservation


@dataclass(frozen=True)
class Usage:
    """Pieces of an entry that are taken from start to end. Without an end they are taken for good."""

    start: date
    end: date | None
    quantity: int
    reserved: bool
    # Back, but with an open problem.
    held: bool = False
    for_buyer: bool = False

    def covers(self, day):
        return self.start <= day and (self.end is None or day <= self.end)


@dataclass(frozen=True)
class Line:
    """Pieces of an entry that are lent out or reserved together with other lines. Without an end there is no due date."""

    entry: InventoryEntry
    start: date
    end: date | None
    quantity: int


def from_today(starts_on, ends_on, inventory):
    """The part of the period that is left. Where the day isn't known, the last day can be yesterday here."""
    return min(max(starts_on, today(inventory)), ends_on), ends_on


def same_days(start, end):
    """The same first and last day for every entry."""
    return lambda entry: (start, end)


def loan_period(due):
    """The first and last day of a loan made now that is due on ``due``, for an entry. Without one, no last day."""

    def period(entry):
        start = today(entry.inventory)
        # A due date in the past still takes the pieces today.
        return start, max(due, start) if due else None

    return period


def due_day(loan):
    # The chosen day is written as midnight UTC, so it is the same day wherever the member is.
    return loan.due_at.astimezone(UTC).date() if loan.due_at else None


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
        yield {entry.pk: entry for entry in InventoryEntry.objects.filter(pk__in=entry_ids).select_related("inventory")}


def held_loans(entry_ids):
    """Returned loans whose pieces can't be lent out until a problem is resolved."""
    return Loan.objects.filter(entry__in=entry_ids, returned_at__isnull=False, pk__in=(
        LoanCheck.objects.open_problems().filter(blocks_lending=True, loan__entry__in=entry_ids).values("loan")
    ))


def usages(entry, *, without_loan=None, without_reservations=()):
    """Everything that takes pieces of the entry today or later."""
    return usages_by_entry([entry.pk], without_loan=without_loan, without_reservations=without_reservations)[entry.pk]


def usages_by_entry(entry_ids, *, without_loan=None, without_reservations=()):
    """{entry id: what usages() returns}. The number of queries doesn't depend on the number of entries."""
    result = {pk: [] for pk in entry_ids}
    loans = Loan.objects.filter(entry__in=entry_ids, returned_at__isnull=True).exclude(pk=without_loan)
    for loan in loans.select_related("entry__inventory"):
        due, inventory = due_day(loan), loan.entry.inventory
        result[loan.entry_id].append(Usage(
            start=day_of(loan.lent_at, inventory),
            end=max(due, today(inventory)) if due else None,
            quantity=loan.quantity,
            reserved=False,
        ))
    # From the earliest day that it can be in any time zone. available() looks at the days that are asked for.
    reservations = Reservation.objects.open().filter(entry__in=entry_ids, ends_on__gte=today() - UNKNOWN_DAY_TOLERANCE)
    for item in reservations.exclude(pk__in=without_reservations):
        result[item.entry_id].append(
            Usage(start=item.starts_on, end=item.ends_on, quantity=item.quantity, reserved=True),
        )
    for loan in held_loans(entry_ids):
        result[loan.entry_id].append(
            Usage(start=date.min, end=None, quantity=loan.quantity, reserved=False, held=True),
        )
    for pk, pieces in held_for_buyers(entry_ids).items():
        result[pk].append(Usage(start=date.min, end=None, quantity=pieces, reserved=False, for_buyer=True))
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


def unreserved(entry, items):
    """The pieces that can be promised to someone for good without taking any from a reservation.

    Pieces that are only lent out count, because they come back. On the days of a reservation they are missing.
    """
    start = today(entry.inventory)
    taken = 0
    for day in _peak_days(items, start, None):
        on_day = [item for item in items if item.covers(day)]
        reserved = any(item.reserved for item in on_day)
        taken = max(taken, sum(item.quantity for item in on_day if reserved or item.for_buyer))
    return max(capacity(entry) - taken, 0)


def require_available(entry, start, end, quantity, **without):
    """Refuse a reservation, or the loan it becomes, when the entry doesn't have enough free pieces."""
    items = usages(entry, **without)
    free = available(entry, start, end, items)
    if quantity > free:
        if quantity <= available(entry, start, end, [item for item in items if not item.held]):
            raise api_error(ApiError.ENTRY_HELD, params={"available": free})
        if quantity <= available(entry, start, end, [item for item in items if not item.for_buyer]):
            raise api_error(ApiError.ENTRY_HELD_FOR_BUYER, params={"available": free})
        raise api_error(ApiError.ENTRY_NOT_AVAILABLE, params={"available": free})


def unavailable_groups(groups, known=None, **without):
    """The groups of lines that can't be booked together with the others, like a kit with its items.

    Returns pairs of the index of a group and its lines that don't fit, as pairs of their index and the pieces that are
    free for them. Lines of the same entry are counted together on the days they share. The groups are taken in their
    order, and one that doesn't fit takes nothing from the later ones, so all the others can be booked without it.
    ``known`` is what usages_by_entry() returned for all these entries, if a caller asks for many groups.
    """
    taken = {pk: list(items) for pk, items in (known or {}).items()}
    result = []
    for group_index, lines in enumerate(groups):
        missing = []
        added = []
        for index, line in enumerate(lines):
            if line.entry.pk not in taken:
                taken[line.entry.pk] = usages(line.entry, **without)
            items = taken[line.entry.pk]
            free = available(line.entry, line.start, line.end, items)
            if line.quantity > free:
                missing.append((index, free))
            else:
                items.append(Usage(start=line.start, end=line.end, quantity=line.quantity, reserved=False))
                added.append(items)
        if missing:
            for items in reversed(added):
                items.pop()
            result.append((group_index, missing))
    return result


def unavailable_lines(lines, **without):
    """The same for lines that don't depend on each other, as pairs of their index and the pieces that are free for them."""
    return [(index, missing[0][1]) for index, missing in unavailable_groups([[line] for line in lines], **without)]


def require_all_available(lines, kits=(), **without):
    """Refuse everything if a line or a kit doesn't have enough free pieces, and name each that doesn't.

    Kits are pairs of a kit and its lines. They come after the other lines, and one missing item stops a whole kit.
    """
    missing = unavailable_groups([[line] for line in lines] + [kit_lines for _, kit_lines in kits], **without)
    if missing:
        raise api_error(ApiError.ENTRIES_NOT_AVAILABLE, params={
            "items": [
                {"index": group, "name": lines[group].entry.name, "available": found[0][1]}
                for group, found in missing if group < len(lines)
            ],
            "kits": [
                {
                    "index": group - len(lines), "name": kits[group - len(lines)][0].name,
                    "item": kits[group - len(lines)][1][index].entry.name, "available": free,
                }
                for group, found in missing if group >= len(lines) for index, free in found
            ],
        })


def require_unreserved(entry, end, quantity, *, without_loan=None):
    """Refuse a loan from today on when it would take pieces that a reservation needs or that are held.

    Other days aren't checked: loans that only overlap other loans were always possible.
    """
    start = today(entry.inventory)
    items = usages(entry, without_loan=without_loan)
    # A due date in the past still takes the pieces today.
    end = max(end, start) if end else None
    for day in _peak_days(items, start, end):
        on_day = [item for item in items if item.covers(day)]
        free = capacity(entry) - sum(item.quantity for item in on_day)
        if quantity > free and any(item.held for item in on_day):
            raise api_error(ApiError.ENTRY_HELD, params={"available": max(free, 0)})
        if quantity > free and any(item.for_buyer for item in on_day):
            raise api_error(ApiError.ENTRY_HELD_FOR_BUYER, params={"available": max(free, 0)})
        if quantity > free and any(item.reserved for item in on_day):
            first = min(item.start for item in on_day if item.reserved)
            raise api_error(ApiError.ENTRY_RESERVED, params={"from": first.isoformat()})

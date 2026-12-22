"""Lets other modules reserve entries, see modules/lending.py."""

from dataclasses import replace
from datetime import timedelta

from inventory.models import InventoryEntry
from modules.lending import BookingState
from openinvento.api_errors import ApiError, api_error

from .availability import (
    DAY_TOLERANCE,
    Line,
    available,
    locked_entries,
    require_all_available,
    require_available,
    today,
    usages,
)
from .availability import unavailable_lines as find_unavailable
from .models import Reservation


def _from_today(starts_on, ends_on):
    """The part of the period that is left. The last day can be yesterday here while it is still today for the user."""
    return min(max(starts_on, today()), ends_on), ends_on


def free_pieces(entry, starts_on, ends_on):
    return available(entry, *_from_today(starts_on, ends_on), usages(entry))


def busy_periods(entry, starts_on, ends_on):
    items = usages(entry)
    # The number of free pieces only changes on the first day of a usage and on the day after its last one.
    changes = {starts_on} | {item.start for item in items}
    changes |= {item.end + timedelta(days=1) for item in items if item.end is not None}
    days = sorted(day for day in changes if starts_on <= day <= ends_on)
    periods = []
    for day, next_day in zip(days, [*days[1:], ends_on + timedelta(days=1)], strict=True):
        if available(entry, day, day, items) > 0:
            continue
        last_day = next_day - timedelta(days=1)
        if periods and periods[-1][1] == day - timedelta(days=1):
            periods[-1] = (periods[-1][0], last_day)
        else:
            periods.append((day, last_day))
    return periods


def book(entry, user, starts_on, ends_on, quantity, notes):
    with locked_entries([entry.pk]) as entries:
        if entry.pk not in entries:
            raise api_error(ApiError.ENTRY_NOT_AVAILABLE, params={"available": 0})
        starts_on, ends_on = _from_today(starts_on, ends_on)
        require_available(entries[entry.pk], starts_on, ends_on, quantity)
        reservation = Reservation.objects.create(
            entry=entries[entry.pk], reserved_by=user, quantity=quantity, starts_on=starts_on, ends_on=ends_on,
            notes=notes,
        )
    return str(reservation.pk)


def _availability_lines(lines):
    return [Line(line.entry, *_from_today(line.starts_on, line.ends_on), line.quantity) for line in lines]


def unavailable_lines(lines):
    return find_unavailable(_availability_lines(lines))


def book_several(user, lines, notes):
    with locked_entries([line.entry.pk for line in lines]) as entries:
        # An entry that was deleted a moment ago has no pieces left.
        current = [
            replace(line, entry=entries.get(line.entry.pk) or InventoryEntry(
                pk=line.entry.pk, name=line.entry.name, type="article", quantity=0,
            ))
            for line in _availability_lines(lines)
        ]
        require_all_available(current)
        reservations = [
            Reservation.objects.create(
                entry=line.entry, reserved_by=user, quantity=line.quantity, starts_on=line.start, ends_on=line.end,
                notes=notes,
            )
            for line in current
        ]
    return [str(reservation.pk) for reservation in reservations]


def booking_states(references):
    found = {
        str(reservation.pk): _state(reservation)
        for reservation in Reservation.objects.filter(pk__in=references).select_related("loan")
    }
    return {reference: found.get(reference, BookingState.GONE) for reference in references}


def _state(reservation):
    if reservation.loan is not None:
        return BookingState.RETURNED if reservation.loan.is_returned else BookingState.LENT
    if reservation.cancelled_at is not None:
        return BookingState.CANCELLED
    if reservation.ends_on < today() - DAY_TOLERANCE:
        return BookingState.EXPIRED
    return BookingState.RESERVED

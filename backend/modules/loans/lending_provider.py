"""Lets other modules reserve entries, see modules/lending.py."""

from dataclasses import replace
from datetime import timedelta

from django.db.models import Q, Sum, prefetch_related_objects

from inventory.days import today, tolerance
from inventory.models import InventoryEntry
from modules.availability import Availability
from modules.holds import held_for_buyers
from modules.lending import BookableKit, BookingState, KitLine
from openinvento.api_errors import ApiError, api_error

from .availability import (
    Line,
    available,
    capacity,
    from_today,
    held_loans,
    locked_entries,
    require_available,
    unavailable_groups,
    unreserved,
    usages,
    usages_by_entry,
)
from .locks import locked_ids, require_lendable
from .models import Kit, KitLoan, Loan, Reservation


def free_pieces(entry, starts_on, ends_on):
    return available(entry, *from_today(starts_on, ends_on, entry.inventory), usages(entry))


def free_pieces_by_entry(entries, starts_on, ends_on):
    taken = usages_by_entry([entry.pk for entry in entries])
    prefetch_related_objects(entries, "inventory")
    return {
        entry.pk: available(entry, *from_today(starts_on, ends_on, entry.inventory), taken[entry.pk])
        for entry in entries
    }


def unreserved_pieces(entry):
    return unreserved(entry, usages(entry))


def busy_periods(entry, starts_on, ends_on):
    return _busy_periods([(entry, 1)], starts_on, ends_on)


def kit_busy_periods(kit, starts_on, ends_on):
    return _busy_periods(kit.items, starts_on, ends_on)


def _busy_periods(needed, starts_on, ends_on):
    """The days on which one of the entries doesn't have as many free pieces as needed."""
    taken = [(entry, quantity, usages(entry)) for entry, quantity in needed]
    # The number of free pieces only changes on the first day of a usage and on the day after its last one.
    changes = {starts_on}
    for _, _, items in taken:
        changes |= {item.start for item in items}
        changes |= {item.end + timedelta(days=1) for item in items if item.end is not None}
    days = sorted(day for day in changes if starts_on <= day <= ends_on)
    periods = []
    for day, next_day in zip(days, [*days[1:], ends_on + timedelta(days=1)], strict=True):
        if all(available(entry, day, day, items) >= quantity for entry, quantity, items in taken):
            continue
        last_day = next_day - timedelta(days=1)
        if periods and periods[-1][1] == day - timedelta(days=1):
            periods[-1] = (periods[-1][0], last_day)
        else:
            periods.append((day, last_day))
    return periods


def kits(pks, inventory):
    found = Kit.objects.prefetch_related("items__entry")
    if pks is not None:
        found = found.filter(pk__in=pks)
    if inventory is not None:
        found = found.filter(inventory=inventory)
    contents = {kit: kit.current_items() for kit in found}
    entries = {item.entry_id for items in contents.values() for item in items}

    def pieces(loans):
        return dict(loans.order_by().values_list("entry").annotate(Sum("quantity")))

    lent = pieces(Loan.objects.filter(entry__in=entries, returned_at__isnull=True))
    held = pieces(held_loans(entries))
    locked = locked_ids(entries)
    for pk, count in held_for_buyers(entries).items():
        held[pk] = held.get(pk, 0) + count

    def availability(items):
        left = {item: capacity(item.entry) - lent.get(item.entry_id, 0) - item.quantity for item in items}
        if any(item.entry_id in lent and pieces_left < 0 for item, pieces_left in left.items()):
            return Availability.LENT_OUT
        # Pieces with an open problem or for a buyer are there, but can't be lent out.
        if any(item.entry_id in held and pieces_left < held[item.entry_id] for item, pieces_left in left.items()):
            return Availability.UNAVAILABLE
        return Availability.AVAILABLE

    return [
        BookableKit(
            pk=kit.pk, inventory_id=kit.inventory_id, name=kit.name,
            items=tuple((item.entry, item.quantity) for item in items),
            availability=availability(items),
            lendable=all(item.entry_id not in locked for item in items),
        )
        for kit, items in contents.items() if items
    ]


def unlendable(entry_ids):
    return locked_ids(entry_ids)


def book(entry, user, starts_on, ends_on, quantity, notes):
    with locked_entries([entry.pk]) as entries:
        if entry.pk not in entries:
            raise api_error(ApiError.ENTRY_NOT_AVAILABLE, params={"available": 0})
        require_lendable([entries[entry.pk]])
        starts_on, ends_on = from_today(starts_on, ends_on, entries[entry.pk].inventory)
        require_available(entries[entry.pk], starts_on, ends_on, quantity)
        reservation = Reservation.objects.create(
            entry=entries[entry.pk], reserved_by=user, quantity=quantity, starts_on=starts_on, ends_on=ends_on,
            notes=notes,
        )
    return str(reservation.pk)


def _groups(lines):
    """The pieces each line needs. Those of a kit belong together."""
    needed = [line.kit.items if isinstance(line, KitLine) else [(line.entry, line.quantity)] for line in lines]
    prefetch_related_objects([entry for items in needed for entry, _ in items], "inventory")
    return [
        [Line(entry, *from_today(line.starts_on, line.ends_on, entry.inventory), quantity) for entry, quantity in items]
        for line, items in zip(lines, needed, strict=True)
    ]


def _unavailable(lines, groups):
    locked = locked_ids({item.entry.pk for group in groups for item in group})
    refused = {index for index, group in enumerate(groups) if any(item.entry.pk in locked for item in group)}
    # What isn't lendable takes no pieces from the others.
    found = dict(unavailable_groups([[] if index in refused else group for index, group in enumerate(groups)]))
    return [
        (index, 0 if index in refused or isinstance(lines[index], KitLine) else found[index][0][1])
        for index in sorted(refused | found.keys())
    ]


def unavailable_lines(lines):
    return _unavailable(lines, _groups(lines))


def book_several(user, lines, notes):
    groups = _groups(lines)
    with locked_entries({item.entry.pk for group in groups for item in group}) as entries:
        # An entry that was deleted a moment ago has no pieces left.
        groups = [
            [
                replace(item, entry=entries.get(item.entry.pk) or InventoryEntry(
                    pk=item.entry.pk, name=item.entry.name, type="article", quantity=0,
                ))
                for item in group
            ]
            for group in groups
        ]
        require_lendable(item.entry for group in groups for item in group)
        missing = _unavailable(lines, groups)
        if missing:
            raise api_error(ApiError.ENTRIES_NOT_AVAILABLE, params={"items": [
                {"index": index, "name": _name(lines[index]), "available": free} for index, free in missing
            ]})
        return [_reserve(line, group, reserved_by=user, notes=notes) for line, group in zip(lines, groups, strict=True)]


def _name(line):
    return line.kit.name if isinstance(line, KitLine) else line.entry.name


def _reserve(line, group, **common):
    """Reserve what a line needs, and return its reference."""
    kit_loan = KitLoan.objects.create(kit_id=line.kit.pk, name=line.kit.name) if isinstance(line, KitLine) else None
    reservations = [
        Reservation.objects.create(
            entry=item.entry, quantity=item.quantity, starts_on=item.start, ends_on=item.end, kit_loan=kit_loan, **common,
        )
        for item in group
    ]
    return f"{KIT_PREFIX}{kit_loan.pk}" if kit_loan else str(reservations[0].pk)


# The references of kits name their KitLoan, all others a reservation.
KIT_PREFIX = "kit-"
# A kit has the first of these states that one of its reservations has.
KIT_STATES = (
    BookingState.LENT, BookingState.RESERVED, BookingState.RETURNED, BookingState.EXPIRED, BookingState.CANCELLED,
)


def booking_states(references):
    kit_loans = [reference.removeprefix(KIT_PREFIX) for reference in references if reference.startswith(KIT_PREFIX)]
    single = [reference for reference in references if not reference.startswith(KIT_PREFIX)]
    found = {}
    for reservation in Reservation.objects.filter(
        Q(pk__in=single) | Q(kit_loan__in=kit_loans),
    ).select_related("loan", "entry__inventory"):
        state = booking_state(reservation)
        found.setdefault(str(reservation.pk), set()).add(state)
        found.setdefault(f"{KIT_PREFIX}{reservation.kit_loan_id}", set()).add(state)
    return {
        reference: state_of_several(found.get(reference, ()))
        for reference in references
    }


def state_of_several(states):
    """The state of a booking whose reservations have these states."""
    return next((state for state in KIT_STATES if state in states), BookingState.GONE)


def booking_state(reservation):
    if reservation.loan is not None:
        return BookingState.RETURNED if reservation.loan.is_returned else BookingState.LENT
    if reservation.cancelled_at is not None:
        return BookingState.CANCELLED
    inventory = reservation.entry.inventory
    if reservation.ends_on < today(inventory) - tolerance(inventory):
        return BookingState.EXPIRED
    return BookingState.RESERVED

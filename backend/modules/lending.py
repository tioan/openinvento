"""Extension point: book entries for a period, for modules that want to lend something out.

The module that does the lending registers a provider in the ready() of its AppConfig, and other modules
use the functions below, so neither has to import the other. All days are whole days, both included.

Access isn't checked: a caller only passes entries and users that belong together, and only shows
the answers to people who may see them. How many pieces are free on which days tells until when
something is lent out.
"""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from django.db import models

from account_auth.models import InstanceSettings
from inventory.models import InventoryEntry
from modules.availability import Availability


class BookingState(models.TextChoices):
    RESERVED = "reserved", "Reserved"
    LENT = "lent", "Lent out"
    RETURNED = "returned", "Returned"
    CANCELLED = "cancelled", "Cancelled"
    # The period passed without the entry being lent out.
    EXPIRED = "expired", "Expired"
    # The booking doesn't exist any more, for example because the entry was deleted.
    GONE = "gone", "Gone"


@dataclass(frozen=True)
class BookingLine:
    """Pieces of an entry that are booked together with other lines, each for its own period."""

    entry: InventoryEntry
    starts_on: date
    ends_on: date
    quantity: int = 1


@dataclass(frozen=True)
class BookableKit:
    """Entries that can only be booked together, with the pieces needed of each."""

    pk: int
    inventory_id: UUID
    name: str
    items: tuple[tuple[InventoryEntry, int], ...]
    # AVAILABLE as long as there are enough pieces of all its entries.
    availability: Availability
    # False if one of its entries must not be lent out. It can still be sold.
    lendable: bool = True


@dataclass(frozen=True)
class KitLine:
    """A whole kit for a period, next to other lines."""

    kit: BookableKit
    starts_on: date
    ends_on: date


class LendingDisabled(RuntimeError):
    """No enabled module can lend. Ask can_book() first."""


# (module name, provider), or None as long as no module has registered one.
_registered = None


def register_lending_provider(module_name, provider):
    """Let a module answer the functions below. There can be only one such module.

    provider has the methods free_pieces, free_pieces_by_entry, unreserved_pieces, busy_periods, kits, kit_busy_periods,
    unlendable, unavailable_lines, book, book_several and booking_states, with the arguments and answers of the functions here. They are only called while the module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't lend, module {_registered[0]!r} already does.")
    _registered = (module_name, provider)


def can_book():
    """Whether the module that lends is there and enabled."""
    return _registered is not None and _registered[0] in InstanceSettings.get_solo().enabled_modules


def _provider():
    if not can_book():
        raise LendingDisabled("No enabled module can lend.")
    return _registered[1]


def free_pieces(entry, starts_on, ends_on):
    """How many pieces of the entry are free on every day of the period."""
    return _provider().free_pieces(entry, starts_on, ends_on)


def free_pieces_by_entry(entries, starts_on, ends_on):
    """{entry id: what free_pieces() returns}. The number of queries doesn't depend on the number of entries."""
    return _provider().free_pieces_by_entry(entries, starts_on, ends_on)


def unreserved_pieces(entry):
    """How many pieces can be given away for good without taking any from a reservation.

    Pieces that are only lent out count, because they come back. Those held for buyers don't, see modules/holds.py.
    """
    return _provider().unreserved_pieces(entry)


def busy_periods(entry, starts_on, ends_on):
    """The days of the period on which no piece of the entry is free, as a sorted list of (first day, last day)."""
    return _provider().busy_periods(entry, starts_on, ends_on)


def kits(*, pks=None, inventory=None):
    """The kits with these ids, or all of an inventory, sorted by name. Empty kits are left out.

    Empty while the module is disabled. The number of queries doesn't depend on the number of kits.
    """
    return _registered[1].kits(pks=pks, inventory=inventory) if can_book() else []


def kit_busy_periods(kit, starts_on, ends_on):
    """The days of the period on which the kit isn't complete, like busy_periods()."""
    return _provider().kit_busy_periods(kit, starts_on, ends_on)


def unlendable(entry_ids):
    """Which of the entries must not be lent out, reserved or asked for.

    Their pieces stay free for everything else, such as selling. Empty while the module is disabled.
    """
    return _registered[1].unlendable(entry_ids) if can_book() else set()


def unavailable_lines(lines):
    """Which of the lines can't be booked together, as pairs of their index and the pieces that are free for them.

    Lines are BookingLine or KitLine. A kit is free as a whole or not at all, so its number of free pieces is 0.
    Lines of the same entry are counted together on the days they share. They are taken in their order, and one that
    doesn't fit takes nothing from the later ones: all the others can be booked without it.
    """
    return _provider().unavailable_lines(lines)


def book(entry, user, starts_on, ends_on, quantity=1, notes=""):
    """Reserve pieces of the entry in the name of user, and return a reference to the booking.

    The reference is a short text that only booking_states() understands. A period that has already begun is
    booked from today on. Raises ApiError.ENTRY_NOT_LENDABLE for one that unlendable() names, and
    ApiError.ENTRY_NOT_AVAILABLE if there aren't enough free pieces. Checking and
    booking can't be interrupted by another booking, and a transaction around the call undoes the booking
    if it fails later.
    """
    return _provider().book(entry, user, starts_on, ends_on, quantity, notes)


def book_several(user, lines, notes=""):
    """Book all lines like book() does, or none of them, and return their references in the same order.

    A kit has one reference. It counts as reserved or lent out as long as one of its entries is.

    Raises ApiError.ENTRY_NOT_LENDABLE if one of the entries isn't lendable, otherwise
    ApiError.ENTRIES_NOT_AVAILABLE, which names every line that unavailable_lines() finds.
    """
    return _provider().book_several(user, lines, notes)


def booking_states(references):
    """Return {reference: BookingState} for references from book().

    Empty while the module is disabled: then nobody knows what became of the bookings. The number of
    queries doesn't depend on the number of references.
    """
    references = set(references)
    if not references or not can_book():
        return {}
    return _registered[1].booking_states(references)

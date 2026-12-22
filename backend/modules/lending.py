"""Extension point: book entries for a period, for modules that want to lend something out.

The module that does the lending registers a provider in the ready() of its AppConfig, and other modules
use the functions below, so neither has to import the other. All days are whole days, both included.

Access isn't checked: a caller only passes entries and users that belong together, and only shows
the answers to people who may see them. How many pieces are free on which days tells until when
something is lent out.
"""

from django.db import models

from account_auth.models import InstanceSettings


class BookingState(models.TextChoices):
    RESERVED = "reserved", "Reserved"
    LENT = "lent", "Lent out"
    RETURNED = "returned", "Returned"
    CANCELLED = "cancelled", "Cancelled"
    # The period passed without the entry being lent out.
    EXPIRED = "expired", "Expired"
    # The booking doesn't exist any more, for example because the entry was deleted.
    GONE = "gone", "Gone"


class LendingDisabled(RuntimeError):
    """No enabled module can lend. Ask can_book() first."""


# (module name, provider), or None as long as no module has registered one.
_registered = None


def register_lending_provider(module_name, provider):
    """Let a module answer the functions below. There can be only one such module.

    provider has the methods free_pieces, busy_periods, book and booking_states, with the arguments and answers of the
    functions here. They are only called while the module is enabled.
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


def busy_periods(entry, starts_on, ends_on):
    """The days of the period on which no piece of the entry is free, as a sorted list of (first day, last day)."""
    return _provider().busy_periods(entry, starts_on, ends_on)


def book(entry, user, starts_on, ends_on, quantity=1, notes=""):
    """Reserve pieces of the entry in the name of user, and return a reference to the booking.

    The reference is a short text that only booking_states() understands. A period that has already begun is
    booked from today on. Raises ApiError.ENTRY_NOT_AVAILABLE if there aren't enough free pieces. Checking and
    booking can't be interrupted by another booking, and a transaction around the call undoes the booking
    if it fails later.
    """
    return _provider().book(entry, user, starts_on, ends_on, quantity, notes)


def booking_states(references):
    """Return {reference: BookingState} for references from book().

    Empty while the module is disabled: then nobody knows what became of the bookings. The number of
    queries doesn't depend on the number of references.
    """
    references = set(references)
    if not references or not can_book():
        return {}
    return _registered[1].booking_states(references)

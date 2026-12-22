"""Tells other modules whether entries are lent out, see modules/availability.py."""

from django.db.models import Sum

from modules.availability import Availability

from .availability import capacity, held_loans
from .models import LENDABLE_TYPES, Loan


def loan_availability(entries):
    """Return {entry.pk: Availability} for the entries that can be lent, with two queries.

    An article has as many pieces as its quantity says, a box is one piece. An entry is lent out once
    the loans that aren't returned, no matter who recorded them, take all of its pieces. As long as
    one piece is left that no open problem holds, it is available.
    """
    pieces = {entry.pk: capacity(entry) for entry in entries if entry.type in LENDABLE_TYPES}
    if not pieces:
        return {}
    lent = _pieces_by_entry(Loan.objects.filter(entry__in=pieces, returned_at__isnull=True))
    held = _pieces_by_entry(held_loans(list(pieces)))

    def status(pk, count):
        # Only entries with an open loan are in lent, so an article with quantity 0 isn't lent out by itself.
        if pk in lent and lent[pk] >= count:
            return Availability.LENT_OUT
        if pk in held and lent.get(pk, 0) + held[pk] >= count:
            return Availability.UNAVAILABLE
        return Availability.AVAILABLE

    return {pk: status(pk, count) for pk, count in pieces.items()}


def _pieces_by_entry(loans):
    return dict(loans.order_by().values_list("entry_id").annotate(Sum("quantity")))

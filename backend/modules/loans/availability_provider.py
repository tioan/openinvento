"""Tells other modules whether entries are lent out, see modules/availability.py, and how many pieces, see modules/lent.py."""

from django.db.models import Q, Sum

from modules.availability import Availability
from modules.holds import held_for_buyers

from .availability import capacity, held_loans
from .models import LENDABLE_TYPES, Loan


def loan_availability(entries):
    """Return {entry.pk: Availability} for the entries that can be lent, with one query for the loans.

    An article has as many pieces as its quantity says, a box is one piece. An entry is lent out once
    the loans that aren't returned, no matter who recorded them, take all of its pieces. As long as
    one piece is left that isn't held by an open problem or for a buyer, it is available.
    """
    pieces = {entry.pk: capacity(entry) for entry in entries if entry.type in LENDABLE_TYPES}
    if not pieces:
        return {}
    # One query, so a loan that is returned meanwhile can't be counted as lent out and as held.
    taken = {
        pk: (lent, held)
        for pk, lent, held in Loan.objects.filter(entry__in=pieces).order_by().values_list("entry_id").annotate(
            lent=Sum("quantity", filter=Q(returned_at__isnull=True)),
            held=Sum("quantity", filter=Q(pk__in=held_loans(list(pieces)).values("pk"))),
        )
    }

    for_buyers = held_for_buyers(pieces)

    def status(pk, count):
        # Both are None without such a loan, so an article with quantity 0 isn't lent out by itself.
        lent, held = taken.get(pk, (None, None))
        if lent is not None and lent >= count:
            return Availability.LENT_OUT
        if pk in for_buyers:
            held = (held or 0) + for_buyers[pk]
        if held is not None and (lent or 0) + held >= count:
            return Availability.UNAVAILABLE
        return Availability.AVAILABLE

    return {pk: status(pk, count) for pk, count in pieces.items()}


def loaned_pieces(entry_ids):
    """Return {entry_id: pieces} of the loans that aren't returned, with one query."""
    loans = Loan.objects.filter(entry__in=entry_ids, returned_at__isnull=True).order_by()
    return dict(loans.values_list("entry_id").annotate(pieces=Sum("quantity")))

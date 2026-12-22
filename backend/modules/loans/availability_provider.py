"""Tells other modules whether entries are lent out, see modules/availability.py."""

from django.db.models import Sum

from modules.availability import Availability

from .models import Loan

# The types Loan.clean() accepts.
LENDABLE_TYPES = frozenset({"article", "box"})


def loan_availability(entries):
    """Return {entry.pk: Availability} for the entries that can be lent, with one query.

    An article has as many pieces as its quantity says, a box is one piece. An entry is lent out once
    the loans that aren't returned, no matter who recorded them, take all of its pieces. As long as
    one piece is left, it is available.
    """
    pieces = {
        entry.pk: entry.quantity if entry.type == "article" else 1
        for entry in entries if entry.type in LENDABLE_TYPES
    }
    if not pieces:
        return {}
    lent = dict(
        Loan.objects.filter(entry__in=pieces, returned_at__isnull=True)
        .order_by()
        .values_list("entry_id")
        .annotate(Sum("quantity"))
    )
    # Only entries with an open loan are in lent, so an article with quantity 0 isn't lent out by itself.
    return {
        pk: Availability.LENT_OUT if pk in lent and lent[pk] >= count else Availability.AVAILABLE
        for pk, count in pieces.items()
    }

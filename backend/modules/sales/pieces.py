"""How many pieces of articles are held for buyers and can be sold."""

from datetime import date

from django.db.models import F, Sum
from django.utils import timezone

from modules import lending

from .models import Hold, HoldItem, Offer


def held_for_buyers(entry_ids):
    """Answers modules/holds.py. In another inventory, neither the offer of an article nor what is held of it counts."""
    single = Hold.objects.filter(offer__in=Offer.objects.current().filter(entry__in=entry_ids))
    held = dict(single.order_by().values_list("offer").annotate(Sum("quantity")))
    in_kits = HoldItem.objects.filter(entry__in=entry_ids, hold__kit_offer__inventory=F("entry__inventory"))
    for pk, pieces in in_kits.order_by().values_list("entry").annotate(pieces=Sum(F("quantity") * F("hold__quantity"))):
        held[pk] = held.get(pk, 0) + pieces
    return {pk: pieces for pk, pieces in held.items() if pieces}


def holdable(entry, unheld):
    """How many of the pieces that aren't held can be held now: those that are lent out too, but not the reserved ones."""
    unheld = max(unheld, 0)
    if not unheld or not lending.can_book():
        return unheld
    return max(min(unheld, lending.unreserved_pieces(entry)), 0)


def free_now(entries):
    """{entry id: pieces that are here and not reserved for a loan later}. Empty while nothing can be lent, then all are.

    The number of queries doesn't depend on the number of entries.
    """
    entries = list(entries)
    if not entries or not lending.can_book():
        return {}
    return lending.free_pieces_by_entry(entries, timezone.localdate(), date.max)


def sellable(entry, unheld, free=None):
    """How many of the pieces that aren't held can be sold now. free is the answer of free_now(), if it is there already."""
    if free is None:
        free = free_now([entry])
    # The kept pieces can be the ones that are lent out. The held ones are missing in both numbers.
    unheld = max(unheld, 0)
    return min(unheld, free.get(entry.pk, unheld))

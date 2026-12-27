from django.db.models import F

from inventory.lifecycle import visible
from inventory.models import InventoryEntry
from modules.entry_filters import EntryFilter

from .kits import kits_by_entry, listed_kits
from .models import Hold, HoldItem, Offer


def _held(inventories):
    # Without what was moved to another inventory, where the hold doesn't count.
    own = Hold.objects.filter(visible("offer__entry__"), offer__entry__inventory__in=inventories, offer__inventory=F("offer__entry__inventory"))
    in_kits = HoldItem.objects.filter(visible("entry__"), entry__inventory__in=inventories, hold__kit_offer__inventory=F("entry__inventory"))
    return {*own.values_list("offer", flat=True), *in_kits.values_list("entry", flat=True)}


def _find(user, inventories, value):
    if value == "held":
        return _held(inventories)
    offers = Offer.objects.current().filter(inventory__in=inventories, ended_at=None)
    if value == "no_price":
        # An article that is only sold in kits has no price of its own.
        return set(offers.filter(price=None, only_in_kits=False).values_list("entry", flat=True))
    offered = set(offers.values_list("entry", flat=True))
    for inventory in inventories:
        offered |= set(kits_by_entry(kit for kit in listed_kits(inventory.pk) if kit.is_offered()))
    if value == "offered":
        return offered
    articles = InventoryEntry.with_archived.filter(inventory__in=inventories, type="article")
    return set(articles.values_list("pk", flat=True)) - offered


# Every member of an inventory sees its offers and what is held.
sale_filter = EntryFilter(
    name="sale",
    choices=lambda user, inventories: [
        ("offered", "For sale"), ("not_offered", "Not for sale"), ("no_price", "For sale without a price"), ("held", "Held for a buyer"),
    ],
    find=_find,
)

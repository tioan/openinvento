"""Kits that are for sale. They belong to the module that lends, and come from modules/lending.py."""

from dataclasses import dataclass

from inventory.models import InventoryEntry
from modules import lending
from modules.availability import Availability
from openinvento.api_errors import ApiError, api_error

from .models import KitOffer, Offer
from .pieces import free_now, held_for_buyers, sellable


@dataclass(frozen=True)
class KitLine:
    """An article of a kit with the pieces needed for each kit. Without an offer, its whole stock counts."""

    entry: InventoryEntry
    quantity: int
    offer: Offer | None
    held: int
    # See free_now().
    free: dict

    def for_sale(self):
        return max(self.offer.pieces_for_sale() if self.offer else self.entry.quantity, 0)

    def unheld(self):
        return max(self.for_sale() - self.held, 0)

    def sellable(self):
        return sellable(self.entry, self.unheld(), self.free)


@dataclass(frozen=True)
class KitStock:
    """Numbers of whole kits: for sale, not held for a buyer, and of those the ones that can be sold now."""

    for_sale: int = 0
    unheld: int = 0
    sellable: int = 0


def _all_kit_lines(kits):
    """Lists of KitLine for lists of (entry, pieces). The number of queries doesn't depend on their number."""
    entries = {entry.pk: entry for items in kits for entry, _ in items}
    pks = entries.keys()
    free = free_now(entries.values())
    held = held_for_buyers(pks) if pks else {}
    offers = {offer.pk: offer for offer in Offer.objects.current().filter(entry__in=pks).select_related("entry")}
    return [
        [
            KitLine(entry, quantity, offers.get(entry.pk), held.get(entry.pk, 0), free)
            for entry, quantity in items
        ]
        for items in kits
    ]


def kit_lines(items, entries):
    """The articles of one kit, as they are in entries, see locked_entries()."""
    if len(entries) < len(items):
        # Someone deleted one since the kit was read. Without it, it isn't the kit any more.
        raise api_error(ApiError.SALES_NOT_ENOUGH_PIECES, params={"available": 0})
    return _all_kit_lines([[(entries[entry.pk], quantity) for entry, quantity in items]])[0]


def kit_stock(offer, lines):
    """How many kits its articles allow."""
    if not lines or offer.ended_at or any(
        line.entry.type != "article" or line.entry.inventory_id != offer.inventory_id or not line.entry.is_present for line in lines
    ):
        return KitStock()
    return KitStock(
        for_sale=min(line.for_sale() // line.quantity for line in lines),
        unheld=min(line.unheld() // line.quantity for line in lines),
        sellable=min(line.sellable() // line.quantity for line in lines),
    )


@dataclass(frozen=True)
class ListedKit:
    """A kit of an inventory with its offer, if there is one."""

    pk: int
    name: str
    # False if it was deleted or can't be lent out any more, but some are still held for a buyer.
    exists: bool
    lines: list[KitLine]
    # With its KitStock as offer.stock.
    offer: KitOffer | None
    availability: Availability = Availability.UNAVAILABLE

    def has_box(self):
        return any(line.entry.type != "article" for line in self.lines)

    def is_offered(self):
        return self.exists and self.offer is not None and self.offer.ended_at is None and not self.has_box()

    def short(self):
        """The articles of which there aren't enough pieces for a single kit."""
        return [line.entry.name for line in self.lines if line.for_sale() < line.quantity]


def listed_kits(inventory_id, pks=None):
    """The kits of an inventory, or the ones with these ids, sorted by name.

    While the module that lends is disabled there are none, except for those that are held for a buyer.
    """
    kits = lending.kits(pks=pks, inventory=inventory_id)
    offers = KitOffer.objects.filter(inventory=inventory_id).prefetch_related("holds__created_by", "holds__request_item")
    if pks is not None:
        offers = offers.filter(pk__in=pks)
    offers = {offer.pk: offer for offer in offers}
    found = []
    for kit, lines in zip(kits, _all_kit_lines([kit.items for kit in kits]), strict=True):
        offer = offers.pop(kit.pk, None)
        if offer:
            offer.stock = kit_stock(offer, lines)
        found.append(ListedKit(kit.pk, kit.name, True, lines, offer, kit.availability))
    for offer in offers.values():
        if offer.holds.all():
            offer.stock = KitStock()
            found.append(ListedKit(offer.pk, offer.name, False, [], offer))
    return sorted(found, key=lambda kit: (kit.name, kit.pk))


def kits_by_entry(kits):
    """{entry id: the kits it is in}, for ListedKit objects."""
    found = {}
    for kit in kits:
        for line in kit.lines:
            found.setdefault(line.entry.pk, []).append(kit)
    return found

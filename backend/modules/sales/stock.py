"""Selling pieces and kits, holding them, and undoing a sale.

Every step changes the quantity of the articles together with the offers and the sale, or nothing at all.
"""

from contextlib import contextmanager

from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.utils import timezone

from inventory.models import InventoryEntry
from modules import lending
from openinvento.api_errors import ApiError, api_error

from .kits import KitStock, kit_lines, kit_stock
from .models import (
    Hold,
    HoldItem,
    KitOffer,
    Offer,
    PurchaseRequestItem,
    Sale,
    SaleItem,
    SalesSettings,
    StockMode,
)
from .pieces import held_for_buyers, sellable


def currency_of(inventory_id):
    return SalesSettings.objects.filter(inventory=inventory_id).values_list("currency", flat=True).first() or ""


def settings_of(inventory):
    """The settings of an inventory; not saved yet if there are none."""
    return SalesSettings.objects.filter(inventory=inventory).first() or SalesSettings(inventory=inventory)


def require_currency(inventory_id, price):
    """The currency for a price, or an error if the inventory has none. Giving something away needs none."""
    currency = currency_of(inventory_id)
    if price and not currency:
        raise api_error(ApiError.SALES_CURRENCY_REQUIRED)
    return currency if price else ""


@contextmanager
def locked_entries(entry_ids):
    """The articles as they are now, by their id, without another request changing them in between.

    The update changes nothing, it takes the write lock before the first read. SQLite locks the database,
    PostgreSQL the rows.
    """
    with transaction.atomic():
        InventoryEntry.objects.filter(pk__in=entry_ids).update(quantity=F("quantity"))
        yield {entry.pk: entry for entry in InventoryEntry.objects.filter(pk__in=entry_ids)}


@contextmanager
def locked_kit_offer(kit_id):
    """The same for the offer of a kit, or None. What is in the kit is read afterwards, so its articles are locked later."""
    with transaction.atomic():
        KitOffer.objects.filter(pk=kit_id).update(name=F("name"))
        yield KitOffer.objects.filter(pk=kit_id).first()


def _change_quantity(entry, pieces):
    # Only these columns: saving the whole entry could undo what someone else changes at the same moment.
    entry.quantity += pieces
    InventoryEntry.objects.filter(pk=entry.pk).update(quantity=entry.quantity, updated_at=timezone.now())


def _require(quantity, available, error):
    if quantity > available:
        raise api_error(error, params={"available": max(available, 0)})


def _offered(entry_id, inventory_id):
    offer = Offer.objects.current().select_related("entry").filter(entry=entry_id, inventory=inventory_id).first()
    if offer is None:
        raise api_error(ApiError.SALES_NOT_OFFERED)
    return offer


def _unheld(offer):
    return offer.pieces_for_sale() - held_for_buyers([offer.pk]).get(offer.pk, 0)


def hold(entry_id, inventory_id, user, quantity, note=""):
    """Keep pieces for a buyer. They can still be lent out at the moment, but not be reserved for a loan."""
    with locked_entries([entry_id]):
        offer = _offered(entry_id, inventory_id)
        if offer.only_in_kits:
            raise api_error(ApiError.SALES_ONLY_IN_KITS)
        unheld = _unheld(offer)
        _require(quantity, offer.pieces_for_sale(), ApiError.SALES_NOT_ENOUGH_PIECES)
        _require(quantity, unheld, ApiError.SALES_PIECES_HELD)
        if lending.can_book():
            _require(quantity, min(unheld, lending.unreserved_pieces(offer.entry)), ApiError.SALES_PIECES_LENT_OUT)
        return Hold.objects.create(offer=offer, quantity=quantity, note=note, created_by=user)


def hold_kit(kit_id, inventory_id, user, quantity, note=""):
    """Keep whole kits for a buyer, with what is in them now."""
    with locked_kit_offer(kit_id) as offer:
        items = _kit_items(kit_id, offer, inventory_id)
        with locked_entries([entry.pk for entry, _ in items]) as entries:
            lines = kit_lines(items, entries)
            stock = kit_stock(offer, lines)
            _require_kits(quantity, stock)
            if lending.can_book():
                unreserved = min(lending.unreserved_pieces(line.entry) // line.quantity for line in lines)
                _require(quantity, min(stock.unheld, unreserved), ApiError.SALES_PIECES_LENT_OUT)
            held = Hold.objects.create(kit_offer=offer, quantity=quantity, note=note, created_by=user)
            HoldItem.objects.bulk_create(
                HoldItem(hold=held, entry=line.entry, quantity=line.quantity) for line in lines
            )
            return held


def _kit_items(kit_id, offer, inventory_id):
    """What is in an offered kit now, as pairs of article and pieces."""
    kits = lending.kits(pks=[kit_id], inventory=inventory_id)
    if offer is None or offer.inventory_id != inventory_id or not kits:
        raise api_error(ApiError.SALES_NOT_OFFERED)
    return kits[0].items


def _require_kits(quantity, stock: KitStock):
    _require(quantity, stock.for_sale, ApiError.SALES_NOT_ENOUGH_PIECES)
    _require(quantity, stock.unheld, ApiError.SALES_PIECES_HELD)


def _open_hold(held, quantity):
    """Free everything in a hold for the checks of its sale, and return how much stays held afterwards.

    What stays can be the pieces that are lent out, so they don't stand in the way of the others.
    """
    if held is None:
        raise Http404  # Someone else sold or released it.
    _require(quantity, held.quantity, ApiError.SALES_NOT_ENOUGH_PIECES)
    Hold.objects.filter(pk=held.pk).update(quantity=0)
    return held.quantity - quantity


def _close_hold(held, rest):
    # Before the hold is gone: only it knows which request it belongs to.
    PurchaseRequestItem.objects.filter(hold=held.pk).update(sold_quantity=F("sold_quantity") + held.quantity - rest)
    if rest:
        Hold.objects.filter(pk=held.pk).update(quantity=rest)
    else:
        Hold.objects.filter(pk=held.pk).delete()


def _take(entry, offer, pieces):
    """Take sold pieces out of the stock and the offer. Returns what undoing it has to give back to the offer."""
    _change_quantity(entry, -pieces)
    if offer is None:
        return {}
    fixed = offer.stock_mode == StockMode.FIXED
    if fixed:
        offer.stock_number -= pieces
    ended = entry.quantity == 0 or (fixed and offer.stock_number == 0)
    if ended:
        offer.ended_at = timezone.now()
    offer.save(update_fields=("stock_number", "ended_at", "updated_at"))
    return {"reduced_fixed_number": fixed, "ended_offer": ended}


def _put_back(entry, sold):
    """The opposite of _take(), for a Sale or SaleItem."""
    _change_quantity(entry, sold.quantity)
    offer = Offer.objects.current().filter(entry=entry).first()
    if offer is None:
        return
    if sold.reduced_fixed_number and offer.stock_mode == StockMode.FIXED:
        offer.stock_number += sold.quantity
    if sold.ended_offer:
        offer.ended_at = None
    offer.save(update_fields=("stock_number", "ended_at", "updated_at"))


def sell(entry_id, inventory_id, user, quantity, price, hold_id=None):
    """Take sold pieces out of the stock and record the sale. With a hold, they are the ones held there."""
    with locked_entries([entry_id]) as entries:
        held = Hold.objects.filter(pk=hold_id, offer=entry_id).first() if hold_id is not None else None
        stay_held = _open_hold(held, quantity) if hold_id is not None else 0
        offer = _offered(entry_id, inventory_id)
        # What was held before the setting changed is still sold to its buyer.
        if offer.only_in_kits and hold_id is None:
            raise api_error(ApiError.SALES_ONLY_IN_KITS)
        entry = entries[entry_id]
        for_sale, unheld = offer.pieces_for_sale(), _unheld(offer)
        _require(quantity, for_sale, ApiError.SALES_NOT_ENOUGH_PIECES)
        _require(quantity, unheld, ApiError.SALES_PIECES_HELD)
        _require(quantity, sellable(entry, unheld), ApiError.SALES_PIECES_LENT_OUT)
        currency = require_currency(inventory_id, price)
        if held:
            _close_hold(held, stay_held)
        taken = _take(entry, offer, quantity)
        return Sale.objects.create(
            inventory_id=inventory_id, entry=entry, entry_name=entry.name, quantity=quantity, price=price,
            currency=currency, sold_by=user, **taken,
        )


def sell_kit(kit_id, inventory_id, user, quantity, price, hold_id=None):
    """Take all articles of sold kits out of the stock and record one sale. With a hold, they are the ones held there."""
    with locked_kit_offer(kit_id) as offer:
        held = None
        if hold_id is None:
            items = _kit_items(kit_id, offer, inventory_id)
        else:
            held = Hold.objects.filter(pk=hold_id, kit_offer=kit_id, kit_offer__inventory=inventory_id).first()
            items = [(item.entry, item.quantity) for item in held.items.select_related("entry")] if held else []
        with locked_entries([entry.pk for entry, _ in items]) as entries:
            stay_held = _open_hold(held, quantity) if hold_id is not None else 0
            lines = kit_lines(items, entries)
            stock = kit_stock(offer, lines)
            _require_kits(quantity, stock)
            _require(quantity, stock.sellable, ApiError.SALES_PIECES_LENT_OUT)
            currency = require_currency(inventory_id, price)
            if held:
                _close_hold(held, stay_held)
            sold = [
                SaleItem(
                    entry=line.entry, entry_name=line.entry.name, quantity=quantity * line.quantity,
                    **_take(line.entry, line.offer, quantity * line.quantity),
                )
                for line in lines
            ]
            # Like an article: once there isn't a whole kit left, restocking alone doesn't offer it again.
            ended = any(item.ended_offer or item.entry.quantity < line.quantity for item, line in zip(sold, lines, strict=True))
            if ended:
                KitOffer.objects.filter(pk=kit_id).update(ended_at=timezone.now())
            sale = Sale.objects.create(
                inventory_id=inventory_id, kit_id=kit_id, entry_name=offer.name, quantity=quantity, price=price,
                currency=currency, sold_by=user, ended_offer=ended,
            )
            for item in sold:
                item.sale = sale
            SaleItem.objects.bulk_create(sold)
            return sale


def undo(sale):
    """Delete a sale and put its pieces back, as far as the articles are still there."""
    if sale.kit_id is None:
        with locked_entries([sale.entry_id]) as entries:
            _undo(sale, [sale], entries)
        return
    # The offer first, like sell_kit().
    with locked_kit_offer(sale.kit_id):
        items = list(sale.items.all())
        with locked_entries([item.entry_id for item in items]) as entries:
            _undo(sale, items, entries)
        if sale.ended_offer:
            KitOffer.objects.filter(pk=sale.kit_id).update(ended_at=None)


def _undo(sale, items, entries):
    if not Sale.objects.filter(pk=sale.pk).delete()[0]:
        raise Http404  # Someone else was faster.
    for item in items:
        entry = entries.get(item.entry_id)
        if entry is not None and entry.inventory_id == sale.inventory_id:
            _put_back(entry, item)

"""Selling pieces and undoing it. Both change the quantity of the article together with the offer and the sale."""

from contextlib import contextmanager

from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.utils import timezone

from inventory.models import InventoryEntry
from openinvento.api_errors import ApiError, api_error

from .models import Offer, Sale, SalesSettings, StockMode


def currency_of(inventory_id):
    return SalesSettings.objects.filter(inventory=inventory_id).values_list("currency", flat=True).first() or ""


def require_currency(inventory_id, price):
    """The currency for a price, or an error if the inventory has none. Giving something away needs none."""
    currency = currency_of(inventory_id)
    if price and not currency:
        raise api_error(ApiError.SALES_CURRENCY_REQUIRED)
    return currency if price else ""


@contextmanager
def locked_entry(entry_id):
    """The article as it is now, without another request changing it in between.

    The update changes nothing, it takes the write lock before the first read. SQLite locks the database,
    PostgreSQL the row.
    """
    with transaction.atomic():
        InventoryEntry.objects.filter(pk=entry_id).update(quantity=F("quantity"))
        yield InventoryEntry.objects.filter(pk=entry_id).first()


def _change_quantity(entry, pieces):
    # Only these columns: saving the whole entry could undo what someone else changes at the same moment.
    entry.quantity += pieces
    InventoryEntry.objects.filter(pk=entry.pk).update(quantity=entry.quantity, updated_at=timezone.now())


def sell(entry_id, inventory_id, user, quantity, price):
    """Take sold pieces out of the stock and record the sale."""
    with locked_entry(entry_id) as entry:
        offer = Offer.objects.current().select_related("entry").filter(entry=entry_id, inventory=inventory_id).first()
        if entry is None or offer is None:
            raise api_error(ApiError.SALES_NOT_OFFERED)
        available = offer.pieces_for_sale()
        if quantity > available:
            raise api_error(ApiError.SALES_NOT_ENOUGH_PIECES, params={"available": available})
        currency = require_currency(inventory_id, price)
        _change_quantity(entry, -quantity)
        fixed = offer.stock_mode == StockMode.FIXED
        if fixed:
            offer.stock_number -= quantity
        ended = entry.quantity == 0 or (fixed and offer.stock_number == 0)
        if ended:
            offer.ended_at = timezone.now()
        offer.save(update_fields=("stock_number", "ended_at", "updated_at"))
        return Sale.objects.create(
            inventory_id=inventory_id, entry=entry, entry_name=entry.name, quantity=quantity, price=price,
            currency=currency, sold_by=user, reduced_fixed_number=fixed, ended_offer=ended,
        )


def undo(sale):
    """Delete a sale and put its pieces back, as far as the article is still there."""
    with locked_entry(sale.entry_id) as entry:
        if not Sale.objects.filter(pk=sale.pk).delete()[0]:
            raise Http404  # Someone else was faster.
        if entry is None or entry.inventory_id != sale.inventory_id:
            return
        _change_quantity(entry, sale.quantity)
        offer = Offer.objects.current().filter(entry=entry).first()
        if offer is None:
            return
        if sale.reduced_fixed_number and offer.stock_mode == StockMode.FIXED:
            offer.stock_number += sale.quantity
        if sale.ended_offer:
            offer.ended_at = None
        offer.save(update_fields=("stock_number", "ended_at", "updated_at"))

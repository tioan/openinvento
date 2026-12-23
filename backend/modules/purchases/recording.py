"""Recording purchases, changing them and undoing them.

Every step changes the quantity of the articles together with the purchase, or nothing at all.
"""

from contextlib import contextmanager
from datetime import date

from django.db import transaction
from django.db.models import F, Max, Sum
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from inventory.models import InventoryEntry
from inventory.serializers import InventoryEntrySerializer
from modules import lending
from modules.holds import held_for_buyers
from openinvento.api_errors import ApiError, api_error

from .costs import total
from .models import Purchase, PurchaseLine, PurchaseReturn, PurchaseSettings


@contextmanager
def locked(inventory_id):
    """No other request changes purchases of this inventory in between.

    The update changes nothing, it takes the write lock before the first read. SQLite locks the database,
    PostgreSQL the row.
    """
    with transaction.atomic():
        PurchaseSettings.objects.filter(pk=inventory_id).update(currency=F("currency"))
        yield


@contextmanager
def locked_purchase(purchase):
    """The purchase as it is now, or a 404 if someone else was faster and deleted it."""
    with locked(purchase.inventory_id):
        current = Purchase.objects.filter(pk=purchase.pk).first()
        if current is None:
            raise Http404
        yield current


def _lock_articles(inventory_id, entry_ids):
    """The articles as they are now, by their id. Sales and loans change them without the lock above."""
    articles = InventoryEntry.objects.filter(pk__in=entry_ids, inventory=inventory_id, type="article")
    articles.update(quantity=F("quantity"))
    return {entry.pk: entry for entry in articles}


def _change_quantity(entry, pieces):
    # Only these columns: saving the whole entry could undo what someone else changes at the same moment.
    entry.quantity += pieces
    InventoryEntry.objects.filter(pk=entry.pk).update(quantity=entry.quantity, updated_at=timezone.now())


def check_total(purchase):
    """Discount and refunds can't be higher than what they are taken from. With an unknown price, nobody can tell."""
    whole = total(list(purchase.lines.values_list("amount", flat=True)), purchase.postage, purchase.discount)
    if whole is None:
        return
    if whole < 0:
        raise api_error(ApiError.PURCHASES_DISCOUNT_TOO_HIGH)
    refunds = PurchaseReturn.objects.filter(line__purchase=purchase).aggregate(sum=Sum("refund"))["sum"] or 0
    if refunds > whole:
        raise api_error(ApiError.PURCHASES_REFUND_TOO_HIGH)


def _create_article(inventory_id, article, quantity, request):
    """A new article, checked by the same rules as one from the article form."""
    serializer = InventoryEntrySerializer(
        data={
            "inventory": inventory_id, "type": "article", "quantity": quantity, "name": article["name"],
            "parent": article["parent"], "category": article["category"],
        },
        context={"request": request},
    )
    serializer.is_valid(raise_exception=True)
    return serializer.save()


def _add_lines(purchase, lines, request):
    entries = _lock_articles(purchase.inventory_id, [line["entry"] for line in lines if line["kind"] != "new"])
    last = purchase.lines.aggregate(last=Max("position"))["last"]
    position = 0 if last is None else last + 1
    for index, line in enumerate(lines):
        kind, quantity = line["kind"], line["quantity"]
        if kind == "new":
            try:
                entry = _create_article(purchase.inventory_id, line["article"], quantity, request)
            except ValidationError as error:
                # Say which line it was; the others get an empty object.
                raise ValidationError({"lines": [{}] * index + [{"article": [error.detail]}]}) from error
        else:
            entry = entries.get(line["entry"])
            if entry is None:
                raise api_error(ApiError.PURCHASES_ARTICLE_UNAVAILABLE, params={"line": index + 1})
            if kind == "stock":
                _change_quantity(entry, quantity)
        PurchaseLine.objects.create(
            purchase=purchase, entry=entry, entry_name=entry.name, quantity=quantity, amount=line["amount"],
            stock_added=0 if kind == "document" else quantity, entry_created=kind == "new", position=position + index,
        )


def record(inventory_id, fields, lines, request):
    """Save a purchase with its lines."""
    with locked(inventory_id):
        purchase = Purchase.objects.create(inventory_id=inventory_id, created_by=request.user, **fields)
        _add_lines(purchase, lines, request)
        check_total(purchase)
        return purchase


def change(purchase, fields, amounts):
    """Change what is on the receipt. amounts holds the new price of lines by their id."""
    with locked_purchase(purchase) as current:
        for name, value in fields.items():
            setattr(current, name, value)
        current.save()
        lines = {line.pk: line for line in current.lines.filter(pk__in=amounts)}
        if len(lines) != len(amounts):
            raise Http404
        for pk, amount in amounts.items():
            lines[pk].amount = amount
            lines[pk].save(update_fields=("amount",))
        check_total(current)
        return current


def add_line(purchase, line, request):
    """Add a line to a saved purchase."""
    with locked_purchase(purchase) as current:
        _add_lines(current, [line], request)
        check_total(current)
        current.save(update_fields=("updated_at",))
        return current


def free_pieces(entries):
    """{entry id: pieces that are here and neither lent out, reserved nor held for a buyer}.

    The number of queries doesn't depend on the number of entries.
    """
    entries = list(entries)
    if entries and lending.can_book():
        # Pieces that are held for buyers are missing here too.
        return lending.free_pieces_by_entry(entries, timezone.localdate(), date.max)
    held = held_for_buyers([entry.pk for entry in entries])
    return {entry.pk: max(entry.quantity - held.get(entry.pk, 0), 0) for entry in entries}


def _take_out_of_stock(purchase, lines):
    """Take the pieces out again that these lines had added, as far as they are still there and free.

    Pieces that went back to the shop have already left the stock.
    """
    entries = _lock_articles(purchase.inventory_id, [line.entry_id for line in lines if line.entry_id])
    free = free_pieces(entries.values())
    for line in lines:
        entry = entries.get(line.entry_id)
        if entry is not None:
            returned = sum(line.returns.values_list("stock_removed", flat=True))
            pieces = min(max(line.stock_added - returned, 0), free[entry.pk])
            if pieces:
                free[entry.pk] -= pieces
                _change_quantity(entry, -pieces)


def remove_line(line, remove_stock):
    """Remove a line, and with remove_stock also its pieces. The article itself always stays."""
    with locked_purchase(line.purchase) as current:
        now = current.lines.filter(pk=line.pk).first()
        if now is None:
            raise Http404
        if remove_stock:
            _take_out_of_stock(current, [now])
        now.delete()
        check_total(current)
        current.save(update_fields=("updated_at",))
        return current


def undo(purchase, remove_stock):
    """Delete a purchase with its receipts, and with remove_stock also its pieces. The articles always stay."""
    with locked_purchase(purchase) as current:
        if remove_stock:
            _take_out_of_stock(current, list(current.lines.all()))
        current.delete()


def return_pieces(line, fields, remove_stock):
    """Pieces go back to the shop. With remove_stock they leave the stock, as far as they are counted there."""
    with locked_purchase(line.purchase) as current:
        now = current.lines.filter(pk=line.pk).first()
        if now is None:
            raise Http404
        left = now.quantity - sum(now.returns.values_list("quantity", flat=True))
        if fields["quantity"] > left:
            raise api_error(ApiError.PURCHASES_RETURN_TOO_MANY, params={"left": left})
        entry = _lock_articles(current.inventory_id, [now.entry_id]).get(now.entry_id) if remove_stock else None
        pieces = min(fields["quantity"], max(entry.quantity, 0)) if entry else 0
        if pieces:
            free = free_pieces([entry])[entry.pk]
            if pieces > free:
                raise api_error(ApiError.PURCHASES_PIECES_TAKEN, params={"available": free})
            _change_quantity(entry, -pieces)
        PurchaseReturn.objects.create(line=now, stock_removed=pieces, **fields)
        check_total(current)
        current.save(update_fields=("updated_at",))
        return current


def delete_return(returned):
    """The return was a mistake: its pieces are back in the stock."""
    with locked_purchase(returned.line.purchase) as current:
        now = PurchaseReturn.objects.select_related("line").filter(pk=returned.pk).first()
        if now is None:
            raise Http404
        entry = _lock_articles(current.inventory_id, [now.line.entry_id]).get(now.line.entry_id)
        if entry is not None and now.stock_removed:
            _change_quantity(entry, now.stock_removed)
        now.delete()
        current.save(update_fields=("updated_at",))
        return current

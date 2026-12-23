"""Recording purchases, changing them and undoing them.

Every step changes the quantity of the articles together with the purchase, or nothing at all.
"""

from contextlib import contextmanager

from django.db import transaction
from django.db.models import F, Max
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from inventory.models import InventoryEntry
from inventory.serializers import InventoryEntrySerializer
from openinvento.api_errors import ApiError, api_error

from .models import Purchase, PurchaseLine, PurchaseSettings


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


def check_discount(purchase):
    """A discount can't be higher than what it is taken from. With an unknown price, nobody can tell."""
    amounts = list(purchase.lines.values_list("amount", flat=True))
    if amounts and None not in amounts and purchase.discount > sum(amounts) + purchase.postage:
        raise api_error(ApiError.PURCHASES_DISCOUNT_TOO_HIGH)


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
        check_discount(purchase)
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
        check_discount(current)
        return current


def add_line(purchase, line, request):
    """Add a line to a saved purchase."""
    with locked_purchase(purchase) as current:
        _add_lines(current, [line], request)
        check_discount(current)
        current.save(update_fields=("updated_at",))
        return current


def _take_out_of_stock(purchase, lines):
    """Take the pieces out again that these lines had added, as far as they are still there."""
    entries = _lock_articles(purchase.inventory_id, [line.entry_id for line in lines if line.entry_id])
    for line in lines:
        entry = entries.get(line.entry_id)
        if entry is not None:
            pieces = min(line.stock_added, max(entry.quantity, 0))
            if pieces:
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
        check_discount(current)
        current.save(update_fields=("updated_at",))
        return current


def undo(purchase, remove_stock):
    """Delete a purchase with its receipts, and with remove_stock also its pieces. The articles always stay."""
    with locked_purchase(purchase) as current:
        if remove_stock:
            _take_out_of_stock(current, list(current.lines.all()))
        current.delete()

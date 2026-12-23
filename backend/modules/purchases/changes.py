"""The recorded changes of commercial purchases: who changed what and when, with the values before and after.

They come from comparing the whole purchase before and after each step. So a new field or a new kind of change is
in them without any code of its own, as long as snapshot() knows it.
"""

from contextlib import contextmanager
from decimal import Decimal

from django.http import Http404

from openinvento.api_errors import ApiError, api_error

from .locks import locked
from .models import (
    COMMERCIAL_FIELDS,
    COMMERCIAL_LINE_FIELDS,
    ChangeAction,
    InventoryKind,
    Purchase,
    PurchaseChange,
    PurchaseSettings,
)

_PURCHASE = (
    "shop", "purchased_on", "order_number", "currency", "postage", "discount", "note", *COMMERCIAL_FIELDS,
    "cancel_reason",
)
_LINE = ("quantity", "amount", "stock_added", "warranty_until", *COMMERCIAL_LINE_FIELDS)
_RETURN = ("quantity", "refund", "returned_on", "stock_removed", "note")
_PIECE = ("serial_number", "note", "warranty_until")


def is_commercial(inventory_id):
    return PurchaseSettings.objects.filter(pk=inventory_id, kind=InventoryKind.COMMERCIAL).exists()


def keeps_changes(inventory_id):
    """Once an inventory was commercial, its changes are recorded for good, also after it is private again.

    Otherwise switching back and forth would hide what happened in between.
    """
    return is_commercial(inventory_id) or PurchaseChange.objects.filter(inventory=inventory_id).exists()


def _text(value):
    """None for everything that is empty, but not for 0: a free article isn't one without a price."""
    if value is None or value == "":
        return None
    return f"{value:.2f}" if isinstance(value, Decimal) else str(value)


def _texts(row, names):
    return {name: _text(getattr(row, name)) for name in names}


def snapshot(purchase):
    """{(part, id): (name, {field: text})} of everything on a purchase. Nothing if it was just deleted."""
    if purchase.pk is None:
        return {}
    result = {("purchase", ""): ("", _texts(purchase, _PURCHASE))}
    for line in purchase.lines.prefetch_related("returns", "pieces"):
        # The name from when it was recorded. What it is called in another inventory is none of the members' business.
        name = line.entry_name
        result["line", line.pk] = (name, _texts(line, _LINE))
        for returned in line.returns.all():
            result["return", returned.pk] = (name, _texts(returned, _RETURN))
        for piece in line.pieces.all():
            result["piece", piece.pk] = (name, _texts(piece, _PIECE))
    for receipt in purchase.receipts.all():
        # Of a file only that it is one: its name isn't stored either.
        values = {"link": _text(receipt.link), "file": str(receipt.pk)[:8] if receipt.file else None}
        result["receipt", receipt.pk] = ("", {**values, "replaced": "yes" if receipt.replaced_at else None})
    return result


def _differences(before, after):
    rows = []
    for key in {**before, **after}:
        old_name, old = before.get(key, ("", {}))
        new_name, new = after.get(key, ("", {}))
        rows += [
            {
                "part": key[0], "id": str(key[1]), "name": new_name or old_name, "field": field,
                "before": old.get(field), "after": new.get(field),
            }
            for field in {**old, **new} if old.get(field) != new.get(field)
        ]
    return rows


def _write(inventory_id, user, action, values, purchase=None, shop="", purchased_on=None):
    PurchaseChange.objects.create(
        inventory_id=inventory_id, purchase=purchase, shop=shop, purchased_on=purchased_on, action=action,
        user=user, user_name=user.name or user.username, values=values,
    )


def write_recorded(purchase, user):
    """The start of a purchase. Its values aren't repeated: the next change has those it replaces."""
    if keeps_changes(purchase.inventory_id):
        _write(purchase.inventory_id, user, ChangeAction.RECORDED, [], purchase, purchase.shop, purchase.purchased_on)


def write_kind(settings, user, before):
    """The switch between private and commercial. Only inside locked()."""
    values = [{"part": "settings", "id": "", "name": "", "field": "kind", "before": before, "after": settings.kind}]
    _write(settings.inventory_id, user, ChangeAction.KIND, values)


@contextmanager
def changing(purchase, user, action, cancelled=False):
    """The purchase as it is now, or a 404 if someone else was faster and deleted it. What changes is recorded.

    A cancelled purchase stays as it is, except for steps that say cancelled=True.
    """
    inventory_id = purchase.inventory_id
    with locked(inventory_id):
        current = Purchase.objects.filter(pk=purchase.pk).first()
        if current is None:
            raise Http404
        if current.cancelled_at is not None and not cancelled:
            raise api_error(ApiError.PURCHASES_CANCELLED)
        shop, purchased_on = current.shop, current.purchased_on
        before = snapshot(current) if keeps_changes(inventory_id) else None
        yield current
        if before is None:
            return
        if values := _differences(before, snapshot(current)):
            deleted = current.pk is None
            _write(inventory_id, user, action, values, None if deleted else current, shop, purchased_on)

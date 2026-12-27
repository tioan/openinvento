"""Recording purchases, changing them and undoing them.

Every step changes the quantity of the articles together with the purchase, or nothing at all.
"""

from datetime import date

from django.db.models import Max, Sum
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from inventory.entry_events import track_entry_changes
from inventory.models import Piece
from inventory.pieces import add_pieces, change_stock, locked_entries
from inventory.serializers import InventoryEntrySerializer
from modules import lending
from modules.holds import held_for_buyers
from modules.member_day import today
from openinvento.api_errors import ApiError, ApiException, api_error

from .changes import changing, is_commercial, write_recorded
from .costs import total
from .locks import locked
from .models import (
    COMMERCIAL_LINE_FIELDS,
    ChangeAction,
    Purchase,
    PurchasedPiece,
    PurchaseLine,
    PurchaseReturn,
)


def lock_articles(inventory_id, entry_ids):
    """The articles as they are now, by their id. Sales and loans change them without the lock above.

    Only inside locked(): its transaction keeps the lock on the articles until everything is saved.
    """
    with locked_entries(entry_ids) as entries:
        return {
            pk: entry for pk, entry in entries.items()
            if entry.inventory_id == inventory_id and entry.type == "article"
        }


def _require_room(line, added):
    """A line has no more pieces with a name than it bought."""
    if line.pieces.count() + added > line.quantity:
        raise api_error(ApiError.PURCHASES_TOO_MANY_PIECES, params={"count": line.quantity})


def _record_new_pieces(entry, pieces, bought, take_field):
    """Record serial numbers the article doesn't have yet, given as dicts.

    Bought pieces are in the stock already, so they always have room there. If more pieces were recorded than there
    are in stock before, that stays as it is, and the card of the article asks which one is gone.
    """
    before = entry.quantity
    # One change for the history: the stock is the same as before in the end.
    with track_entry_changes(entry, ["pieces", "field_values"]):
        created = add_pieces(entry, pieces, raise_stock=bought, take_field=take_field)
        if entry.quantity != before:
            change_stock(entry, before - entry.quantity)
    # A number from the field of the article comes first. It isn't one of these pieces.
    return created[-len(pieces):]


def _link_pieces(line, entry, pieces, bought=False, take_field=False):
    """Say which pieces were bought with a line: recorded ones by their id, or new ones with a number or a note."""
    if not pieces:
        return
    _require_room(line, len(pieces))
    known = {piece.pk: piece for piece in entry.pieces.filter(pk__in=[row["piece"] for row in pieces if "piece" in row])}
    new = [{"serial_number": row["serial_number"], "note": row["note"]} for row in pieces if "piece" not in row]
    if len(known) + len(new) != len(pieces):
        raise api_error(ApiError.PIECE_NOT_FOUND)
    if PurchasedPiece.objects.filter(line__purchase=line.purchase_id, piece__in=known).exists():
        raise api_error(ApiError.PURCHASES_PIECE_LISTED)
    created = iter(_record_new_pieces(entry, new, bought, take_field) if new else ())
    for row in pieces:
        piece = known[row["piece"]] if "piece" in row else next(created)
        warranty = row["warranty_until"]
        PurchasedPiece.objects.create(
            line=line, piece=piece, serial_number=piece.serial_number, note=piece.note,
            warranty_until=None if warranty == line.warranty_until else warranty,
        )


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
    entries = lock_articles(purchase.inventory_id, [line["entry"] for line in lines if line["kind"] != "new"])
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
        saved = PurchaseLine.objects.create(
            purchase=purchase, entry=entry, entry_name=entry.name, quantity=quantity, amount=line["amount"],
            stock_added=0 if kind == "document" else quantity, entry_created=kind == "new", position=position + index,
            warranty_until=line["warranty_until"],
            **{name: line[name] for name in COMMERCIAL_LINE_FIELDS if name in line},
        )
        try:
            if kind == "stock":
                # Recorded pieces that are bought again were gone until now.
                change_stock(entry, quantity, back=[row["piece"] for row in line["pieces"] if "piece" in row])
            _link_pieces(saved, entry, line["pieces"], bought=kind != "document", take_field=line["take_field"])
        except ApiException as error:
            error.params = {**(error.params or {}), "line": index + 1}
            raise


def record(inventory_id, fields, lines, request):
    """Save a purchase with its lines."""
    with locked(inventory_id):
        purchase = Purchase.objects.create(inventory_id=inventory_id, created_by=request.user, **fields)
        _add_lines(purchase, lines, request)
        check_total(purchase)
        write_recorded(purchase, request.user)
        return purchase


def change(purchase, fields, changed_lines, user):
    """Change what is on the receipt. changed_lines holds what is new in lines by their id."""
    with changing(purchase, user, ChangeAction.CHANGED) as current:
        for name, value in fields.items():
            setattr(current, name, value)
        current.save()
        lines = {line.pk: line for line in current.lines.filter(pk__in=changed_lines)}
        if len(lines) != len(changed_lines):
            raise Http404
        for pk, values in changed_lines.items():
            for name, value in values.items():
                setattr(lines[pk], name, value)
            lines[pk].save(update_fields=tuple(values))
        check_total(current)
        return current


def add_line(purchase, line, request):
    """Add a line to a saved purchase."""
    with changing(purchase, request.user, ChangeAction.LINE_ADDED) as current:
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
        return lending.free_pieces_by_entry(entries, today(), date.max)
    held = held_for_buyers([entry.pk for entry in entries])
    return {entry.pk: max(entry.quantity - held.get(entry.pk, 0), 0) for entry in entries}


def _by_article(entries, piece_ids):
    """The ids of the pieces by the id of their article, which has to be one of these."""
    found = Piece.objects.filter(pk__in=piece_ids, entry__in=entries).values_list("pk", "entry")
    if len(found) != len(set(piece_ids)):
        raise api_error(ApiError.PIECE_NOT_FOUND)
    result = {}
    for piece, entry in found:
        result.setdefault(entry, []).append(piece)
    return result


def _take_out_of_stock(purchase, lines, piece_ids):
    """Take the pieces out again that these lines had added, as far as they are still there and free.

    Pieces that went back to the shop have already left the stock. piece_ids says which recorded ones go. The others
    aren't recorded, or the card of the article asks for them.
    """
    entries = lock_articles(purchase.inventory_id, [line.entry_id for line in lines if line.entry_id])
    free = free_pieces(entries.values())
    leaving = dict.fromkeys(entries, 0)
    for line in lines:
        entry = entries.get(line.entry_id)
        if entry is not None:
            returned = sum(line.returns.values_list("stock_removed", flat=True))
            available = free[entry.pk] - leaving[entry.pk]
            leaving[entry.pk] += min(max(line.stock_added - returned, 0), available)
    gone = _by_article(entries, piece_ids)
    for pk, count in leaving.items():
        if len(gone.get(pk, ())) > count:
            raise api_error(ApiError.PURCHASES_TOO_MANY_PIECES, params={"count": count})
        if count:
            change_stock(entries[pk], -count, gone=gone.get(pk, ()))


def remove_line(line, user, remove_stock, piece_ids=()):
    """Remove a line, and with remove_stock also its pieces. The article itself always stays."""
    with changing(line.purchase, user, ChangeAction.LINE_REMOVED) as current:
        now = current.lines.filter(pk=line.pk).first()
        if now is None:
            raise Http404
        if remove_stock:
            _take_out_of_stock(current, [now], piece_ids)
        now.delete()
        check_total(current)
        current.save(update_fields=("updated_at",))
        return current


def undo(purchase, user, remove_stock, piece_ids=()):
    """Delete a purchase with its receipts, and with remove_stock also its pieces. The articles always stay.

    Commercial ones are only cancelled. If the inventory is private again, a cancelled one can be deleted too, but
    its pieces were a matter of cancelling it.
    """
    with changing(purchase, user, ChangeAction.DELETED, cancelled=True) as current:
        if is_commercial(current.inventory_id):
            raise api_error(ApiError.PURCHASES_CANCEL_INSTEAD)
        if remove_stock and current.cancelled_at is None:
            _take_out_of_stock(current, list(current.lines.all()), piece_ids)
        current.delete()


def cancel(purchase, user, reason, remove_stock, piece_ids=()):
    """The commercial counterpart of undo(): the purchase stays with its lines and receipts, but counts nowhere."""
    with changing(purchase, user, ChangeAction.CANCELLED) as current:
        if not is_commercial(current.inventory_id):
            raise api_error(ApiError.PURCHASES_NOT_COMMERCIAL)
        if remove_stock:
            _take_out_of_stock(current, list(current.lines.all()), piece_ids)
        current.cancelled_at = timezone.now()
        current.cancel_reason = reason
        current.save(update_fields=("cancelled_at", "cancel_reason", "updated_at"))
        return current


def add_receipt(purchase, user, serializer):
    """Also for a cancelled purchase, because the shop may send a credit note."""
    with changing(purchase, user, ChangeAction.RECEIPT_ADDED, cancelled=True) as current:
        return serializer.save(purchase=current)


def mark_receipt(receipt, user, replaced):
    """Say that another receipt replaces this one, or that it counts after all."""
    with changing(receipt.purchase, user, ChangeAction.RECEIPT_MARKED, cancelled=True) as current:
        if not is_commercial(current.inventory_id):
            raise api_error(ApiError.PURCHASES_NOT_COMMERCIAL)
        now = _current_receipt(current, receipt)
        if replaced != (now.replaced_at is not None):
            now.replaced_at = timezone.now() if replaced else None
            now.save(update_fields=("replaced_at",))
        return now


def delete_receipt(receipt, user):
    with changing(receipt.purchase, user, ChangeAction.RECEIPT_DELETED, cancelled=True) as current:
        if is_commercial(current.inventory_id):
            raise api_error(ApiError.PURCHASES_RECEIPT_KEPT)
        _current_receipt(current, receipt).delete()


def _current_receipt(purchase, receipt):
    now = purchase.receipts.filter(pk=receipt.pk).first()
    if now is None:
        raise Http404
    return now


def return_pieces(line, user, fields, remove_stock, piece_ids=()):
    """Pieces go back to the shop. With remove_stock they leave the stock, as far as they are counted there.

    piece_ids says which recorded ones go. Without remove_stock they are only marked as gone.
    """
    with changing(line.purchase, user, ChangeAction.RETURNED) as current:
        now = current.lines.filter(pk=line.pk).first()
        if now is None:
            raise Http404
        left = now.quantity - sum(now.returns.values_list("quantity", flat=True))
        if fields["quantity"] > left:
            raise api_error(ApiError.PURCHASES_RETURN_TOO_MANY, params={"left": left})
        if len(piece_ids) > fields["quantity"]:
            raise api_error(ApiError.PURCHASES_TOO_MANY_PIECES, params={"count": fields["quantity"]})
        entries = lock_articles(current.inventory_id, [now.entry_id])
        entry = entries.get(now.entry_id)
        _by_article(entries, piece_ids)
        pieces = min(fields["quantity"], max(entry.quantity, 0)) if entry and remove_stock else 0
        if pieces:
            free = free_pieces([entry])[entry.pk]
            if pieces > free:
                raise api_error(ApiError.PURCHASES_PIECES_TAKEN, params={"available": free})
        if entry is not None:
            change_stock(entry, -pieces, gone=piece_ids)
        returned = PurchaseReturn.objects.create(line=now, stock_removed=pieces, **fields)
        linked = set(now.pieces.filter(piece__in=piece_ids).values_list("piece", flat=True))
        # Whoever returns a piece that wasn't linked to the line says that it was bought with it.
        _link_pieces(now, entry, [{"piece": pk, "warranty_until": None} for pk in piece_ids if pk not in linked])
        now.pieces.filter(piece__in=piece_ids).update(returned=returned)
        check_total(current)
        current.save(update_fields=("updated_at",))
        return current


def delete_return(returned, user):
    """The return was a mistake: its pieces are back in the stock."""
    with changing(returned.line.purchase, user, ChangeAction.RETURN_DELETED) as current:
        now = PurchaseReturn.objects.select_related("line").filter(pk=returned.pk).first()
        if now is None:
            raise Http404
        entry = lock_articles(current.inventory_id, [now.line.entry_id]).get(now.line.entry_id)
        if entry is not None:
            taken = now.pieces.filter(piece__isnull=False)
            # One that came back in another way in the meantime is counted already, also if it left the stock again:
            # then it is gone since a later time than the return.
            back = list(taken.filter(piece__gone_at__lte=now.created_at).values_list("piece", flat=True))
            change_stock(entry, max(now.stock_removed - (taken.count() - len(back)), 0), back=back)
        now.delete()
        current.save(update_fields=("updated_at",))
        return current


def link_pieces(line, user, pieces, take_field):
    """Say later which pieces were bought with a line. The stock doesn't change, so new ones need room in it."""
    with changing(line.purchase, user, ChangeAction.CHANGED) as current:
        now = current.lines.filter(pk=line.pk).first()
        if now is None:
            raise Http404
        entry = lock_articles(current.inventory_id, [now.entry_id]).get(now.entry_id)
        if entry is None:
            raise api_error(ApiError.PURCHASES_ARTICLE_UNAVAILABLE, params={"line": now.position + 1})
        _link_pieces(now, entry, pieces, take_field=take_field)
        current.save(update_fields=("updated_at",))
        return current


def change_warranty(purchased, user, warranty_until):
    """The warranty of one piece. None or the date of its line mean that it has the one of the line."""
    with changing(purchased.line.purchase, user, ChangeAction.CHANGED) as current:
        now = PurchasedPiece.objects.select_related("line").filter(pk=purchased.pk).first()
        if now is None:
            raise Http404
        now.warranty_until = None if warranty_until == now.line.warranty_until else warranty_until
        now.save(update_fields=("warranty_until",))
        return current


def unlink_piece(purchased, user):
    """The piece wasn't bought with this line after all. It stays with the article, and the stock doesn't change."""
    with changing(purchased.line.purchase, user, ChangeAction.CHANGED) as current:
        now = PurchasedPiece.objects.filter(pk=purchased.pk).first()
        if now is None:
            raise Http404
        if now.returned_id is not None:
            # Deleting the return couldn't bring it back any more.
            raise api_error(ApiError.PURCHASES_PIECE_RETURNED)
        now.delete()
        return current

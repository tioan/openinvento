"""Pieces that were given away, broke, got lost or were stolen, and what they were worth.

The value is calculated when a disposal is recorded and stays with it, because the articles and prices of later say
something else. Selling belongs to the sales module, returning to the shop to the purchase.
"""

from django.db.models import F
from django.http import Http404

from inventory.pieces import change_stock
from inventory.present import require_present
from modules.sold import sold_pieces
from openinvento.api_errors import ApiError, api_error

from .locks import locked
from .models import Disposal, DisposedPiece, PurchasedPiece, ReplacementValue
from .prices import ArticlePrices, article_prices, cost_of
from .recording import lock_articles
from .values import notes_of


def _set_value(disposal, piece_ids, currency):
    """What the pieces are worth with the prices that are known now."""
    entry = disposal.entry
    prices = article_prices(disposal.inventory_id, {entry.pk}).get(entry.pk, ArticlePrices())
    cost = cost_of(prices, disposal.quantity, piece_ids, currency)
    replacement = ReplacementValue.objects.filter(inventory=disposal.inventory_id, entry=entry).first()
    disposal.amounts = {code: f"{amount:.2f}" for code, amount in sorted(cost.amounts.items())}
    disposal.notes = sorted(notes_of(cost))
    disposal.replacement = None if replacement is None else replacement.amount * disposal.quantity
    disposal.replacement_currency = "" if replacement is None else replacement.currency


def _place(entry):
    """The area an article is in or None, and the names of everything it is in, from the outside in."""
    area, names = None, []
    while entry.parent is not None:
        entry = entry.parent
        names.append(entry.name)
        if entry.type == "area":
            area = entry
    return area, names[::-1]


def returned_pieces(piece_ids):
    """The ids of those that are gone because they went back to the shop.

    A piece leaves the stock just before its return is saved. If it is gone since a later time, it had come back.
    """
    return set(PurchasedPiece.objects.filter(
        piece__in=piece_ids, piece__gone_at__lte=F("returned__created_at"),
        line__purchase__inventory=F("piece__entry__inventory"), line__purchase__cancelled_at=None,
    ).values_list("piece", flat=True))


def _chosen_pieces(entry, piece_ids, quantity):
    """The recorded pieces of the article that go, or are gone already without anything here that says why."""
    if len(piece_ids) > quantity:
        raise api_error(ApiError.PURCHASES_TOO_MANY_PIECES, params={"count": quantity})
    pieces = list(entry.pieces.filter(pk__in=piece_ids))
    if len(pieces) != len(piece_ids):
        raise api_error(ApiError.PIECE_NOT_FOUND)
    # One that is in stock again could be disposed of again.
    gone = [piece.pk for piece in pieces if piece.gone_at is not None]
    if DisposedPiece.objects.filter(piece__in=gone).exists():
        raise api_error(ApiError.PURCHASES_PIECE_DISPOSED)
    if returned_pieces(gone):
        raise api_error(ApiError.PURCHASES_PIECE_RETURNED)
    if sold_pieces(gone):
        raise api_error(ApiError.PURCHASES_PIECE_SOLD)
    return pieces


def dispose(settings, entry_id, fields, remove_stock, piece_ids, user):
    """Record a disposal. With remove_stock, its pieces leave the stock as far as they are counted there.

    piece_ids says which recorded ones they are. Some can be marked as gone already, those have left the stock before.
    """
    piece_ids = set(piece_ids)
    with locked(settings.inventory_id):
        entry = lock_articles(settings.inventory_id, [entry_id]).get(entry_id)
        if entry is None:
            raise api_error(ApiError.PURCHASES_ARTICLE_GONE)
        require_present(entry)
        pieces = _chosen_pieces(entry, piece_ids, fields["quantity"])
        going = [piece.pk for piece in pieces if piece.gone_at is None]
        leaving = fields["quantity"] - (len(pieces) - len(going)) if remove_stock else 0
        removed = min(leaving, max(entry.quantity, 0))
        area, place = _place(entry)
        disposal = Disposal(
            inventory_id=settings.inventory_id, entry=entry, entry_name=entry.name, area=area, place=place,
            stock_removed=removed, created_by=user, **fields,
        )
        _set_value(disposal, piece_ids, settings.currency)
        disposal.save()
        change_stock(entry, -removed, gone=going)
        gone_at = dict(entry.pieces.filter(pk__in=going).values_list("pk", "gone_at"))
        DisposedPiece.objects.bulk_create(
            DisposedPiece(
                disposal=disposal, piece=piece, serial_number=piece.serial_number, note=piece.note,
                gone_at=gone_at.get(piece.pk),
            )
            for piece in pieces
        )
        return disposal


def _current(disposal):
    """The disposal as it is now. Only inside locked()."""
    now = Disposal.objects.select_related("entry", "inventory").filter(pk=disposal.pk).first()
    if now is None:
        raise Http404
    return now


def change_disposal(disposal, fields):
    """Change what was entered, for example when the insurer has paid. Pieces and value stay."""
    with locked(disposal.inventory_id):
        now = _current(disposal)
        for name, value in fields.items():
            setattr(now, name, value)
        now.save(update_fields=tuple(fields))
        return now


def value_again(disposal, currency):
    """Calculate the value again, for example after the purchase was recorded later."""
    with locked(disposal.inventory_id):
        now = _current(disposal)
        if now.current_entry is None:
            raise api_error(ApiError.PURCHASES_ARTICLE_GONE)
        pieces = now.pieces.filter(piece__isnull=False).values_list("piece", flat=True)
        _set_value(now, set(pieces), currency)
        now.save(update_fields=("amounts", "notes", "replacement", "replacement_currency"))
        return now


def undo_disposal(disposal):
    """The disposal was a mistake: its pieces are back in the stock if the article is still there."""
    with locked(disposal.inventory_id):
        now = _current(disposal)
        entry = lock_articles(now.inventory_id, [now.entry_id]).get(now.entry_id)
        if entry is not None:
            taken = now.pieces.filter(gone_at__isnull=False, piece__isnull=False)
            # One that came back in another way in the meantime is counted already, also if it left the stock again:
            # then it is gone since another time.
            back = list(taken.filter(piece__gone_at=F("gone_at")).values_list("piece", flat=True))
            change_stock(entry, max(now.stock_removed - (taken.count() - len(back)), 0), back=back)
        now.delete()

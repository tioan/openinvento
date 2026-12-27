"""Pieces: single items of an article with their own serial number, and the stock they are part of.

The quantity of the article is the truth. Pieces only say which items are known, so there can be fewer of them than
the quantity, and after a change by a client that doesn't know pieces also more. Nothing is guessed then.

Whoever changes the quantity and knows which pieces are affected calls ``change_stock`` inside ``locked_entries``.
Modules do that too instead of writing the quantity themselves.
"""

import json
import re
from contextlib import contextmanager

from django.db import transaction
from django.db.models import F, Q, TextField
from django.db.models.functions import Cast
from django.utils import timezone

from openinvento.api_errors import ApiError, api_error, field_error

from .entry_events import track_entry_changes
from .lifecycle import not_deleted, visible
from .models import (
    SERIAL_NUMBER_MAX_LENGTH,
    ArticleFieldValue,
    InventoryEntry,
    Piece,
    serial_number_key,
)

# The category field that holds the serial number of an article without pieces.
SERIAL_NUMBER_KEY = "serial_number"
MAX_PIECES_PER_REQUEST = 200


@contextmanager
def locked_entries(entry_ids):
    """The entries as they are now, by their id, without another request changing them in between.

    The update changes nothing, it takes the write lock before the first read.
    """
    with transaction.atomic():
        InventoryEntry.with_archived.filter(pk__in=entry_ids).update(quantity=F("quantity"))
        yield {entry.pk: entry for entry in InventoryEntry.with_archived.filter(pk__in=entry_ids)}


def change_stock(entry, change=0, gone=(), back=()):
    """Change the quantity of an article by ``change`` and mark pieces as gone or back in stock, all together.

    ``entry`` comes from ``locked_entries``. ``gone`` and ``back`` are ids of its pieces. The caller decides how they
    relate to ``change``: selling three of which one is recorded is a change of -3 with one piece gone. An unknown
    piece, one that is gone already or one that is back already is an error, and nothing is changed then.
    """
    gone, back = set(gone), set(back)
    pieces = {piece.pk: piece for piece in entry.pieces.filter(pk__in=gone | back)}
    if len(pieces) != len(gone | back):
        raise api_error(ApiError.PIECE_NOT_FOUND)
    if any(pieces[pk].gone_at is not None for pk in gone):
        raise api_error(ApiError.PIECE_ALREADY_GONE)
    if any(pieces[pk].gone_at is None for pk in back):
        raise api_error(ApiError.PIECE_ALREADY_IN_STOCK)
    if not (change or pieces):
        return
    now = timezone.now()
    with track_entry_changes(entry, ["pieces"] if pieces else []):
        entry.pieces.filter(pk__in=gone).update(gone_at=now)
        entry.pieces.filter(pk__in=back).update(gone_at=None)
        if change:
            # Only these columns: saving the whole entry could undo what someone else changes at the same moment.
            entry.quantity += change
            InventoryEntry.with_archived.filter(pk=entry.pk).update(quantity=entry.quantity, updated_at=now)


def mark_gone(entry, piece_id, lower_stock=True):
    """A piece is no longer there. The stock never falls below 0, however wrong it was before."""
    change_stock(entry, -1 if lower_stock and entry.quantity > 0 else 0, gone=[piece_id])


def mark_back(entry, piece_id, raise_stock=True):
    """A piece is there again. Without raising the stock it has to fit into it."""
    change = 1 - min(entry.quantity, 0) if raise_stock else 0
    if not raise_stock:
        _require_room(entry, 1)
    change_stock(entry, change, back=[piece_id])


def pieces_in_stock(entry):
    return entry.pieces.filter(gone_at=None).count()


def _missing_stock(entry, added):
    """How many of the added pieces have no room in the stock. More recorded pieces than stock stay as they are."""
    return min(max(pieces_in_stock(entry) + added - max(entry.quantity, 0), 0), added)


def _require_room(entry, added):
    if _missing_stock(entry, added):
        raise api_error(
            ApiError.MORE_PIECES_THAN_STOCK,
            params={"quantity": entry.quantity, "recorded": pieces_in_stock(entry)},
        )


def add_pieces(entry, pieces, raise_stock=False, take_field=False):
    """Record pieces, given as dicts with ``serial_number`` and ``note``, and return them.

    ``raise_stock`` raises the quantity by the pieces that are more than the stock; without it they are refused.
    ``take_field`` moves the serial number from the category field to a piece. An article never has both, so the first
    pieces of an article with a value there are refused without it.
    """
    if entry.type != "article":
        raise api_error(ApiError.PIECES_ONLY_FOR_ARTICLES)
    pieces = [{"serial_number": piece.get("serial_number", ""), "note": piece.get("note", "")} for piece in pieces]
    field_values = [] if entry.pieces.exists() else field_serial_numbers(entry)
    if field_values and not take_field:
        raise api_error(ApiError.SERIAL_NUMBER_IN_FIELD, params={"serial_number": field_values[0].serial_number})
    given = {serial_number_key(piece["serial_number"]) for piece in pieces}
    taken = {serial_number_key(value.serial_number): value.serial_number for value in field_values}
    pieces = [{"serial_number": number, "note": ""} for key, number in taken.items() if key not in given] + pieces

    if any(len(number) > SERIAL_NUMBER_MAX_LENGTH for number in taken.values()):
        # The field has no limit. Shortening the number here would make it a different one.
        raise api_error(ApiError.SERIAL_NUMBER_TOO_LONG, params={"max_length": SERIAL_NUMBER_MAX_LENGTH})

    known = {piece.serial_number_key: piece for piece in entry.pieces.exclude(serial_number_key="")}
    for piece in pieces:
        number = piece["serial_number"]
        if number and serial_number_key(number) in known:
            raise serial_number_exists(number, known[serial_number_key(number)])
        if number:
            known[serial_number_key(number)] = None

    missing = _missing_stock(entry, len(pieces))
    if missing and not raise_stock:
        _require_room(entry, len(pieces))
    with track_entry_changes(entry, ["pieces", "field_values"] if field_values else ["pieces"]):
        created = [Piece.objects.create(entry=entry, **piece) for piece in pieces]
        ArticleFieldValue.objects.filter(pk__in=[value.pk for value in field_values]).delete()
        if missing:
            change_stock(entry, missing - min(entry.quantity, 0))
    return created


def edit_piece(piece, serial_number, note):
    """Change the serial number and the note of a piece whose entry is locked."""
    if serial_number:
        others = piece.entry.pieces.exclude(pk=piece.pk)
        existing = others.filter(serial_number_key=serial_number_key(serial_number)).first()
        if existing is not None:
            raise serial_number_exists(serial_number, existing)
    piece.serial_number = serial_number
    piece.note = note
    with track_entry_changes(piece.entry, ["pieces"]):
        piece.save(update_fields=("serial_number", "note"))


def delete_piece(piece):
    """Delete the record of a piece for good. The stock doesn't change."""
    with track_entry_changes(piece.entry, ["pieces"]):
        piece.delete()


def serial_number_exists(serial_number, piece):
    """The error for a number the article already has. ``piece`` is None if it is twice in the same request."""
    params = {"serial_number": serial_number}
    if piece is not None:
        params |= {"piece": str(piece.pk), "gone": piece.gone_at is not None}
    return api_error(
        ApiError.SERIAL_NUMBER_EXISTS,
        params=params,
        fields={"serial_number": field_error(ApiError.SERIAL_NUMBER_EXISTS)},
    )


# region Finding serial numbers

def _visible_field_values():
    """Values of the serial number field that count. One left over from another category isn't shown anywhere.

    Usually an article with pieces has none, because its first pieces take the value over. It can get one back when
    its category changes back to one whose value was left over.
    """
    return ArticleFieldValue.objects.filter(
        Q(field__category=None) | Q(field__category=F("entry__category")),
        field__key=SERIAL_NUMBER_KEY,
        value__isnull=False,
    )


def _with_serial_number(field_values):
    """Only the field values that hold a number, each with it as ``serial_number``. The values are JSON of any type."""
    found = []
    for field_value in field_values:
        if isinstance(field_value.value, (str, int, float)) and not isinstance(field_value.value, bool):
            field_value.serial_number = str(field_value.value).strip()
            if field_value.serial_number:
                found.append(field_value)
    return found


def field_serial_numbers(entry):
    """The serial number field values of an article. Usually one, or none."""
    return _with_serial_number(_visible_field_values().filter(entry=entry).order_by("pk"))


def _match(serial_number, piece=None):
    return {
        "serial_number": serial_number,
        "piece": str(piece.pk) if piece else None,
        "gone": bool(piece and piece.gone_at),
    }


def find_serial_numbers(inventories, text, exact=True):
    """Entries with a serial number that is, or without ``exact`` contains, ``text``.

    Returns the matches by the id of the entry: the number and, unless it's in the category field, its piece. Pieces
    that are gone are found too.
    """
    key = serial_number_key(text)
    if not key:
        return {}
    lookup = "exact" if exact else "contains"
    matches = {}
    pieces = Piece.objects.filter(not_deleted("entry__"), entry__inventory__in=inventories, **{f"serial_number_key__{lookup}": key})
    for piece in pieces.order_by(F("gone_at").asc(nulls_first=True), "created_at"):
        matches.setdefault(piece.entry_id, []).append(_match(piece.serial_number, piece))
    # The column holds JSON, which writes other letters than ASCII as codes that differ between "ä" and "Ä". So the
    # database looks for the longest part without them as it is written there, and the value itself decides.
    part = max(re.split(r"[^\x00-\x7f]+", text.strip()), key=len)
    field_values = (
        _visible_field_values()
        .filter(not_deleted("entry__"), entry__inventory__in=inventories)
        .annotate(json=Cast("value", TextField()))
        .filter(json__icontains=json.dumps(part)[1:-1])
    )
    for field_value in _with_serial_number(field_values):
        found = serial_number_key(field_value.serial_number)
        if key == found if exact else key in found:
            matches.setdefault(field_value.entry_id, []).append(_match(field_value.serial_number))
    return matches


def serial_numbers_of(entries):
    """All serial numbers of these entries (a queryset or ids), by the id of the entry, like find_serial_numbers."""
    numbers = {}
    pieces = Piece.objects.filter(entry__in=entries).exclude(serial_number="")
    for piece in pieces.order_by(F("gone_at").asc(nulls_first=True), "created_at"):
        numbers.setdefault(piece.entry_id, []).append(_match(piece.serial_number, piece))
    for field_value in _with_serial_number(_visible_field_values().filter(entry__in=entries)):
        numbers.setdefault(field_value.entry_id, []).append(_match(field_value.serial_number))
    return numbers


def same_numbers_elsewhere(entry, pieces):
    """Other entries of the inventory with a serial number of these pieces, in pieces or in the field, by its key.

    That is allowed, because numbers are only unique per manufacturer, but usually a mistake.
    """
    keys = {piece.serial_number_key for piece in pieces if piece.serial_number_key}
    if not keys:
        return {}
    others = (
        Piece.objects.filter(not_deleted("entry__"), serial_number_key__in=keys, entry__inventory=entry.inventory_id)
        .exclude(entry=entry)
        .select_related("entry")
        .order_by("entry__name", "entry_id")
    )
    in_fields = _with_serial_number(
        _visible_field_values()
        .filter(not_deleted("entry__"), entry__inventory=entry.inventory_id)
        .exclude(entry=entry)
        .select_related("entry")
        .order_by("entry__name", "entry_id")
    )
    found = [(other.serial_number_key, other.entry) for other in others]
    found += [(serial_number_key(other.serial_number), other.entry) for other in in_fields]
    elsewhere = {}
    for key, other in found:
        if key in keys:
            # By the id, so an entry that has the number in both places is there once.
            elsewhere.setdefault(key, {})[other.pk] = {"uuid": str(other.pk), "name": other.name, "type": other.type}
    return {key: list(entries.values()) for key, entries in elsewhere.items()}


def serial_numbers_in_stock(inventory):
    """The serial numbers of all articles that have one, by the id of the article: of pieces in stock or in the field."""
    pieces = Piece.objects.filter(visible("entry__"), entry__inventory=inventory)
    numbers, with_pieces = {}, set()
    for entry_id, number, gone_at in pieces.order_by("created_at", "pk").values_list("entry_id", "serial_number", "gone_at"):
        with_pieces.add(entry_id)
        if number and gone_at is None:
            numbers.setdefault(entry_id, []).append(number)
    for value in _with_serial_number(_visible_field_values().filter(visible("entry__"), entry__inventory=inventory)):
        # As soon as an article has pieces, only they count.
        if value.entry_id not in with_pieces:
            numbers.setdefault(value.entry_id, []).append(value.serial_number)
    return numbers

# endregion Finding serial numbers

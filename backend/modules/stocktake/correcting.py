"""Putting right what a stocktake shows: moving an entry to where it was seen, and counting an article.

Both take effect at once and can be undone as long as the stocktake is running. Whoever moves or counts something has
seen it, so it is ticked off with it. What nobody has seen is in missing.py.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from inventory.models import InventoryEntry
from inventory.pieces import change_stock, locked_entries, mark_back, pieces_in_stock
from inventory.quick_changes import ANYWHERE, adjust_stock, move_entry
from modules.lent import lent_pieces
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .checking import new_line, running
from .models import CHECKED_TYPES, Line
from .tree import Tree


@dataclass
class Correction:
    line: Line
    # Locked, and part of the tree, so the tree also knows what is changed.
    entry: InventoryEntry
    tree: Tree
    now: datetime


@contextmanager
def _correcting(stocktake, entry_id, user, tick=True):
    """An entry of a running stocktake and its line, without another change in between. The line is stored at the end."""
    with running(stocktake) as now, locked_entries([entry_id]) as locked:
        entry = locked.get(entry_id)
        if (
            entry is None or entry.inventory_id != stocktake.inventory_id
            or entry.type not in CHECKED_TYPES or entry.pk == stocktake.place_id
        ):
            raise api_error(ApiError.STOCKTAKE_ENTRY_NOT_FOUND)
        tree = Tree(stocktake.inventory_id)
        tree.entries[entry.pk] = entry
        line = stocktake.lines.select_related(*Line.PEOPLE).filter(entry_uuid=entry.pk).first()
        if line is None and not tick:
            raise api_error(ApiError.STOCKTAKE_ENTRY_NOT_FOUND)
        if line is None:
            line = new_line(stocktake, entry, tree, now, expected=False)
        if tick and line.found_at is None:
            line.found_at, line.found_by, line.found_how = now, user, Line.How.HAND.value
        yield Correction(line, entry, tree, now)
        line.updated_at = now
        line.save()


def move(stocktake, entry_id, parent_id, user, expected_parent=ANYWHERE):
    """Move an entry with everything in it. The line keeps where it was before the stocktake moved it.

    Moving it back there is how a move is undone. Moving it to where it is already changes nothing, so it can be sent
    again after a lost connection.
    """
    with _correcting(stocktake, entry_id, user) as this:
        line, entry, before = this.line, this.entry, this.entry.parent_id
        if before == parent_id:
            return this
        move_line(line, entry, find_parent(this.tree, parent_id), expected_parent, this.tree, user, this.now)
        if line.moved_at is not None:
            # It was seen there, wherever somebody else saw it before.
            line.seen_in, line.seen_in_name = line.moved_to, line.moved_to_name
    return this


def find_parent(tree, parent_id):
    """The place to move something to, or None for no place."""
    parent = tree.get(parent_id) if parent_id else None
    if parent_id and parent is None:
        raise invalid_parameter("parent")
    return parent


def move_line(line, entry, parent, expected_parent, tree, user, now):
    """Move a locked entry, and note in its line where it was before the stocktake moved it. The line isn't stored yet."""
    before = entry.parent_id
    if not move_entry(entry, parent, expected_parent):
        return
    # Somebody could have moved it outside of the stocktake since the last move.
    if line.moved_at is None or before != line.moved_to:
        origin = tree.get(before)
        line.moved_from, line.moved_from_name = before, origin.name if origin else ""
    if entry.parent_id == line.moved_from:
        line.clear_move()
    else:
        line.moved_to, line.moved_to_name = entry.parent_id, parent.name if parent else ""
        line.moved_by, line.moved_at = user, now


def _marked_gone(line, entry):
    """The recorded pieces that the stocktake marked as gone, without those that are back by now."""
    return set(entry.pieces.filter(pk__in=line.gone_pieces, gone_at__isnull=False).values_list("pk", flat=True))


def take_back_stock(line, entry):
    """Take back what a count or a loss changed. What was sold or added since then stays."""
    # A piece that came back in another way is part of the stock already.
    returned = entry.pieces.filter(pk__in=line.gone_pieces, gone_at=None).count()
    change = -line.quantity_change - returned
    if change:
        adjust_stock(entry, change, back=_marked_gone(line, entry))
    line.clear_stock_change()


def count(stocktake, entry_id, counted, user, previous=None, expected=None, gone=()):
    """Set how many pieces of an article are here. What is lent out is part of the stock, so it is added.

    The change is worked out from the stock of this moment. previous is the count that the person knows of, if any, and
    expected how many pieces should be here as far as they know. If either isn't true any more, nothing changes.
    A second count replaces the first one, also the pieces that it marked as gone.
    """
    with _correcting(stocktake, entry_id, user) as this:
        line, entry = this.line, this.entry
        if entry.type != "article":
            raise api_error(ApiError.STOCK_ONLY_FOR_ARTICLES)
        if line.lost_at is not None:
            raise api_error(ApiError.STOCKTAKE_UNDO_FIRST)
        # Sent again after a lost connection, or somebody else came to the same number.
        if line.counted == counted != previous:
            return this
        if line.counted is not None and line.counted != previous:
            raise api_error(ApiError.STOCKTAKE_COUNTED_MEANWHILE, params={
                "counted": line.counted, "name": (line.counted_by.name or line.counted_by.username) if line.counted_by else None,
            })
        lent = lent_pieces([entry.pk]).get(entry.pk, 0)
        here = max(entry.quantity - lent, 0)
        if expected is not None and expected != here:
            raise api_error(ApiError.STOCKTAKE_STOCK_CHANGED, params={"expected": here})
        before, change = entry.quantity, counted + lent - entry.quantity
        total = line.quantity_change + change
        gone, earlier = set(gone), _marked_gone(line, entry)
        if len(gone) > max(-total, 0):
            raise invalid_parameter("gone")
        change_stock(entry, change, gone=gone - earlier, back=earlier - gone)
        if line.counted is None:
            line.quantity_before = before
        line.lent, line.counted, line.quantity_change = lent, counted, total
        line.gone_pieces = sorted(str(pk) for pk in gone)
        line.counted_by, line.counted_at = user, this.now
    return this


def undo_count(stocktake, entry_id, user):
    with _correcting(stocktake, entry_id, user, tick=False) as this:
        if this.line.counted is not None:
            take_back_stock(this.line, this.entry)
    return this


def piece_back(stocktake, entry_id, piece_id, user):
    """A recorded piece that is marked as gone was seen. If it is in stock already, nothing changes.

    It raises the stock, and a count with it. Only if the article was counted and has more pieces than recorded ones, this
    piece was one of those counted.
    """
    with _correcting(stocktake, entry_id, user) as this:
        line, entry = this.line, this.entry
        piece = entry.pieces.filter(pk=piece_id).first()
        if piece is None:
            raise api_error(ApiError.PIECE_NOT_FOUND)
        if piece.gone_at is None:
            return this
        before = entry.quantity
        mark_back(entry, piece.pk, raise_stock=line.counted is None or pieces_in_stock(entry) >= entry.quantity)
        if line.counted is not None:
            line.counted += entry.quantity - before
        if line.counted is not None or line.lost_at is not None:
            line.quantity_change += entry.quantity - before
            line.gone_pieces = [pk for pk in line.gone_pieces if pk != str(piece.pk)]
    return this

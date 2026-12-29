"""What to do with what nobody has found: moving it, or giving it up as lost.

Neither ticks it off. Both take effect at once, and can be taken back as long as the stocktake is running. Without either,
an entry is simply missing at the end.
"""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from inventory.pieces import change_stock, locked_entries
from inventory.quick_changes import ANYWHERE
from modules.lent import lent_pieces
from modules.losses import recording_losses
from openinvento.api_errors import ApiError, api_error

from .checking import OPEN, running, states
from .correcting import find_parent, move_line, take_back_stock
from .models import Line
from .tree import Tree


@dataclass
class Missing:
    # Those that can still be changed, stored at the end, and those that somebody found, changed or deleted in the meantime.
    lines: list[Line]
    skipped: list[Line]
    tree: Tree
    now: datetime
    # What records losses, if there is something and the person may use it (modules/losses.py).
    recorder: Any


@contextmanager
def _missing(stocktake, entry_ids, state, losses=None):
    """The lines of these entries that are in one of the given states now, without another change in between."""
    # The other module locks its own records before the entries, so this has to do the same.
    with running(stocktake) as now, losses or nullcontext() as recorder, locked_entries(entry_ids) as locked:
        tree = Tree(stocktake.inventory_id)
        tree.entries.update({pk: entry for pk, entry in locked.items() if pk in tree.entries})
        # All of them, because a line can depend on where the stocktake moved another one.
        lines = list(stocktake.lines.select_related(*Line.PEOPLE))
        now_there = states(stocktake, lines, tree)
        wanted = set(entry_ids)
        lines = [line for line in lines if line.entry_uuid in wanted]
        if not lines:
            raise api_error(ApiError.STOCKTAKE_ENTRY_NOT_FOUND)
        # What was lost stays so after it was deleted or moved to another inventory, but there is nothing left to change.
        changeable = [line for line in lines if now_there.get(line.pk) in state and tree.get(line.entry_id)]
        this = Missing(changeable, [line for line in lines if line not in changeable], tree, now, recorder)
        yield this
        for line in this.lines:
            line.updated_at = now
        Line.objects.bulk_update(this.lines, (
            "moved_from", "moved_from_name", "moved_to", "moved_to_name", "moved_by", "moved_at",
            "quantity_before", "quantity_change", "lent", "gone_pieces", "lost_by", "lost_at", "loss_record", "updated_at",
        ), batch_size=100)


def move_missing(stocktake, entry_ids, parent_id, user, expected_parent=ANYWHERE):
    """Move entries that nobody found, for example into a box for them. Moving one back to moved_from undoes it."""
    with _missing(stocktake, entry_ids, (OPEN, Line.Outcome.LOST)) as this:
        parent = find_parent(this.tree, parent_id)
        for line in this.lines:
            # The box for them can be among all that is missing.
            if line.entry_id != parent_id:
                move_line(line, this.tree.get(line.entry_id), parent, expected_parent, this.tree, user, this.now)
    return this


def mark_lost(stocktake, entry_ids, user):
    """Give articles up: their stock falls to what is lent out. The articles stay, and can be found later."""
    with _missing(stocktake, entry_ids, (OPEN, Line.Outcome.LOST), recording_losses(user, stocktake.inventory_id)) as this:
        if any(line.type != "article" for line in this.lines):
            raise api_error(ApiError.STOCK_ONLY_FOR_ARTICLES)
        # Sent again after a lost connection, nothing is lost twice.
        lines = [line for line in this.lines if line.lost_at is None]
        all_lent = lent_pieces([line.entry_id for line in lines])
        for line in lines:
            entry = this.tree.get(line.entry_id)
            lent, before = all_lent.get(entry.pk, 0), entry.quantity
            quantity = max(before - lent, 0)
            # Which of the recorded pieces are lent out isn't known here. More of them than pieces means a wrong stock.
            pieces = [] if lent else list(entry.pieces.filter(gone_at=None).values_list("pk", flat=True))
            if len(pieces) > quantity:
                pieces = []
            if quantity and this.recorder is not None:
                line.loss_record = this.recorder.record(entry.pk, quantity, pieces)
                entry.refresh_from_db(fields=("quantity", "updated_at"))
            elif quantity:
                change_stock(entry, -quantity, gone=pieces)
            line.quantity_before, line.quantity_change, line.lent = before, -quantity, lent
            line.gone_pieces = sorted(str(pk) for pk in pieces)
            line.lost_by, line.lost_at = user, this.now
    return this


def undo_lost(stocktake, entry_id, user):
    """The article isn't lost: its pieces are back in the stock. Also after it was found."""
    with _missing(stocktake, [entry_id], (Line.Outcome.LOST, None), recording_losses(user, stocktake.inventory_id)) as this:
        if any(line.lost_at for line in this.skipped):
            raise api_error(ApiError.STOCKTAKE_ENTRY_NOT_FOUND)
        for line in this.lines:
            entry = this.tree.get(line.entry_id)
            if line.lost_at is None:
                continue
            if not line.loss_record:
                take_back_stock(line, entry)
            elif this.recorder is None:
                raise api_error(ApiError.STOCKTAKE_LOSS_RECORDED)
            else:
                this.recorder.undo(line.loss_record)
                entry.refresh_from_db(fields=("quantity", "updated_at"))
                line.clear_stock_change()
    return this

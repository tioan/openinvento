"""Small changes to one entry that don't send the whole entry: taking and adding stock, and moving it.

They are for actions right after a scan. Each one runs in locked_entries(), so two people doing it at the same moment
both count, and each only writes what it changes.
"""

from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone

from account_auth.roles import may, require
from openinvento.api_errors import ApiError, api_error, field_error, invalid_parameter

from .entry_events import track_entry_changes
from .models import InventoryEntry, StockTaken
from .pieces import change_stock

MAX_CHANGE = 1_000_000
# What the database of any backend can store in the column.
MAX_QUANTITY = 2_147_483_647

# For move_entry() without a check where the entry is now. None is a place too: an article can have no parent.
ANYWHERE = object()

# How long somebody who may take pieces but not add any can give back what they took.
GIVE_BACK_FOR = timedelta(hours=1)


def adjust_stock_as(user, entry, change, gone=(), back=()):
    """adjust_stock() as far as the role of the user allows it.

    An inventory can let members take pieces who may not edit. They add none, but can give back what they just took. The
    recorded pieces of an article stay with Editors: whoever takes one has to say which one it was.
    """
    require(user, entry.inventory, "take_stock")
    if may(user, entry.inventory, "edit"):
        adjust_stock(entry, change, gone=gone, back=back)
        return
    since = timezone.now() - GIVE_BACK_FOR
    taken = StockTaken.objects.filter(user=user, entry=entry, taken_at__gte=since).first()
    in_hand = taken.quantity if taken else 0
    recorded = entry.pieces.filter(gone_at__isnull=True).count()
    takes_recorded = recorded and change < 0 <= entry.quantity + change < recorded
    if gone or back or change > in_hand or takes_recorded:
        # Refuses it, and says which role it needs.
        require(user, entry.inventory, "edit")
    adjust_stock(entry, change)
    StockTaken.objects.update_or_create(
        user=user, entry=entry, defaults={"quantity": in_hand - change, "taken_at": timezone.now()},
    )


def adjust_stock(entry, change, gone=(), back=()):
    """Take (a negative change) or add pieces of a locked article.

    Unlike change_stock() it refuses to take more than there is. gone and back name recorded pieces among those taken
    or added. They can be fewer: whoever doesn't know which ones are gone leaves them out.
    """
    if entry.type != "article":
        raise api_error(ApiError.STOCK_ONLY_FOR_ARTICLES)
    if not change or abs(change) > MAX_CHANGE or entry.quantity + change > MAX_QUANTITY:
        raise invalid_parameter("change")
    if len(set(gone)) > max(-change, 0):
        raise invalid_parameter("gone")
    if len(set(back)) > max(change, 0):
        raise invalid_parameter("back")
    if change < 0 and entry.quantity + change < 0:
        raise api_error(ApiError.NOT_ENOUGH_STOCK, params={"quantity": entry.quantity})
    change_stock(entry, change, gone=gone, back=back)


def move_entry(entry, parent, expected_parent=ANYWHERE):
    """Move a locked entry below parent, or to no parent. Returns whether it wasn't there already.

    expected_parent is the id of the place the entry should be in now. Undoing a move passes it, so that it doesn't
    move an entry that somebody else has moved on since.
    """
    if expected_parent is not ANYWHERE and entry.parent_id != expected_parent:
        raise api_error(ApiError.ENTRY_MOVED_MEANWHILE)
    if entry.parent_id == (parent and parent.pk):
        return False
    with track_entry_changes(entry):
        entry.parent = parent
        try:
            entry.clean()
        except DjangoValidationError as exc:
            # Something else that isn't valid, like its category, is no reason to leave it where it is.
            if "parent" not in exc.message_dict:
                return _store_parent(entry)
            raise api_error(
                ApiError.PARENT_NOT_ALLOWED,
                fields={"parent": field_error(ApiError.PARENT_NOT_ALLOWED)},
            ) from exc
        return _store_parent(entry)


def _store_parent(entry):
    # Only these columns: saving the whole entry could undo what someone else changes at the same moment.
    InventoryEntry.with_archived.filter(pk=entry.pk).update(parent=entry.parent, updated_at=timezone.now())
    return True

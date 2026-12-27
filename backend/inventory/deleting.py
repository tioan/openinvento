"""Deleting entries and inventories, and what modules still need them for (modules/entry_uses.py).

A deleted entry goes to the trash (trash.py) and keeps everything that belongs to it: photos, tags, loans, offers. So
whoever restores it gets it back as it was. Loans, reservations, open problems and what is held for buyers pause until
then, and are deleted with the entry once it is removed for good. So whoever deletes one that is in use gets the names
first (ENTRIES_IN_USE) and has to confirm it with ``include_busy``. An entry in use can't move to another inventory at
all, because all of that stays with the members of the old one.

Code that deletes entries calls ``delete_entries()``, for one entry as well as for many.
"""

from collections import defaultdict
from contextlib import contextmanager

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from modules.entry_uses import EntryUse, entry_uses
from openinvento.api_errors import ApiError, api_error

from .entry_events import current_author, publish_entries_deleted
from .models import Inventory, InventoryEntry

# How many names an error lists for each use. The count is always the full one.
MAX_NAMES = 20
_USE_TEXTS = {"lent": "lent out", "reserved": "reserved", "problem": "returned with an open problem", "held": "held for buyers"}


def with_contents(entry_ids):
    """The ids of the entries and of everything in them, each once. One query for each level."""
    found = set(entry_ids)
    level = found
    while level:
        level = set(InventoryEntry.with_archived.filter(parent__in=level).values_list("pk", flat=True)) - found
        found |= level
    return found


def uses_by_name(entry_ids, only=EntryUse):
    """{use: {"count", "entries": [{"uuid", "name"}]}} of these entries, without their contents. Empty if none is in use.

    ``only`` has the uses that count. The number of queries doesn't depend on the number of entries.
    """
    uses = {use: found for use, found in entry_uses(entry_ids).items() if use in only}
    if not uses:
        return {}
    ids = set().union(*uses.values())
    names = list(InventoryEntry.everything.filter(pk__in=ids).order_by("name", "pk").values_list("pk", "name"))
    return {
        str(use): {
            "count": len(used),
            "entries": [{"uuid": str(pk), "name": name} for pk, name in names if pk in used][:MAX_NAMES],
        }
        for use, used in uses.items()
    }


def _refusal(error, uses, params):
    # The names are in the text as well, because the AI chat and MCP clients only get that.
    parts = []
    for use, found in uses.items():
        names = ", ".join(entry["name"] for entry in found["entries"])
        more = found["count"] - len(found["entries"])
        parts.append(f"{_USE_TEXTS[use]}: {names}" + (f" and {more} more" if more else ""))
    return api_error(error, f"{error.value[1]} {'; '.join(parts)}.", params={"uses": uses, **params})


def require_unused(entry_ids, error=ApiError.ENTRIES_IN_USE, only=EntryUse, **params):
    """Refuse if one of these entries is in use. Call it with the entries locked, and with_contents() if they go too.

    ``only`` has the uses that count. The error has params next to the uses.
    """
    uses = uses_by_name(entry_ids, only)
    if uses:
        raise _refusal(error, uses, params)


@contextmanager
def _locked(entries):
    """Nobody lends, reserves or holds one of the entries between the check and what follows."""
    with transaction.atomic():
        # Changes nothing, but takes the write lock before the first read (see pieces.locked_entries).
        entries.update(quantity=F("quantity"))
        yield


def leave_deleted_behind(entry_ids):
    """After entries have moved to another inventory. What is in the trash stays in the old one, without its place."""
    InventoryEntry.everything.filter(parent__in=entry_ids, trashed_at__isnull=False).update(parent=None)


def move_deleted_up(place_id, parent_id):
    """Before a place is removed at once that keeps its contents: what of them is in the trash stays there."""
    InventoryEntry.everything.filter(parent=place_id, trashed_at__isnull=False).update(parent=parent_id)


@contextmanager
def locked_with_contents(entry_ids):
    """The ids of the entries and of everything in them, while nobody else can change those entries."""
    entry_ids = list(entry_ids)
    with _locked(InventoryEntry.everything.filter(pk__in=entry_ids)):
        found = with_contents(entry_ids)
        InventoryEntry.everything.filter(pk__in=found).update(quantity=F("quantity"))
        yield found


def delete_entries(entry_ids, include_busy=False, permanently=False):
    """Move entries to the trash with everything in them, or remove them at once with ``permanently``.

    Refuses if one is in use, unless ``include_busy`` confirms that. Whoever wants to keep the contents moves them out
    first, in the same transaction. Returns the number of entries. What was in the trash before isn't counted: it keeps
    its own time there, or is removed with its place.
    """
    with locked_with_contents(entry_ids) as found:
        if not include_busy:
            require_unused(found)
        if permanently:
            # A queryset, so that all of them publish their deletion (see entry_events.publish_entry_deleted).
            InventoryEntry.everything.filter(pk__in=found).delete()
        else:
            _move_to_trash(found)
    return len(found)


def _move_to_trash(entry_ids):
    parents = dict(InventoryEntry.with_archived.filter(pk__in=entry_ids).order_by().values_list("pk", "parent"))
    together = defaultdict(list)
    for pk in parents:
        root = pk
        while parents[root] in parents:
            root = parents[root]
        together[root].append(pk)
    now, user = timezone.now(), current_author().user
    for root, some in together.items():
        # Without updated_at: an entry that was changed after it was deleted is never removed by itself.
        InventoryEntry.with_archived.filter(pk__in=some).update(trashed_at=now, trashed_by=user, trash_root=root)
    publish_entries_deleted(parents)


def delete_inventory(inventory, include_busy=False):
    """Delete an inventory with all its entries. Refuses like delete_entries()."""
    with _locked(InventoryEntry.everything.filter(inventory=inventory)):
        if not include_busy:
            require_unused(InventoryEntry.everything.filter(inventory=inventory).values_list("pk", flat=True))
        # The instance and not a queryset, because its entries publish nothing then.
        Inventory.objects.get(pk=inventory.pk).delete()

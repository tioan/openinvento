"""Deleting entries and inventories, and what modules still need them for (modules/entry_uses.py).

Loans, reservations, open problems and what is held for buyers are deleted with the entry. So whoever deletes one that
is in use gets the names first (ENTRIES_IN_USE) and has to confirm it with ``include_busy``. An entry in use can't move
to another inventory at all, because all of that stays with the members of the old one.

Code that deletes entries calls ``delete_entries()``, for one entry as well as for many.
"""

from contextlib import contextmanager

from django.db import transaction
from django.db.models import F

from modules.entry_uses import EntryUse, entry_uses
from openinvento.api_errors import ApiError, api_error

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


@contextmanager
def locked_with_contents(entry_ids):
    """The ids of the entries and of everything in them, while nobody else can change those entries."""
    entry_ids = list(entry_ids)
    with _locked(InventoryEntry.everything.filter(pk__in=entry_ids)):
        found = with_contents(entry_ids)
        InventoryEntry.everything.filter(pk__in=found).update(quantity=F("quantity"))
        yield found


def delete_entries(entry_ids, include_busy=False):
    """Delete entries with everything in them. Refuses if one is in use, unless ``include_busy`` confirms that.

    Whoever wants to keep the contents moves them out first, in the same transaction. Returns the number of entries.
    """
    with locked_with_contents(entry_ids) as found:
        if not include_busy:
            require_unused(found)
        # A queryset, so that all of them publish their deletion (see entry_events.publish_entry_deleted).
        InventoryEntry.everything.filter(pk__in=found).delete()
    return len(found)


def delete_inventory(inventory, include_busy=False):
    """Delete an inventory with all its entries. Refuses like delete_entries()."""
    with _locked(InventoryEntry.everything.filter(inventory=inventory)):
        if not include_busy:
            require_unused(InventoryEntry.everything.filter(inventory=inventory).values_list("pk", flat=True))
        # The instance and not a queryset, because its entries publish nothing then.
        Inventory.objects.get(pk=inventory.pk).delete()

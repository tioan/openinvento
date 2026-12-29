"""An entry that moves to another inventory leaves the collections of the old one.

CollectionEntryQuerySet.current() already leaves its rows out. If they stayed, the entry would be back in its old
collections, without anybody adding it, once it returns.
"""

from django.db.models import F

from inventory.entry_events import MOVED
from inventory.models import InventoryEntry

from .models import Collection, CollectionEntry
from .rules import add_matching


def on_entry_event(event):
    on_entry_events([event])


def on_entry_events(events):
    moved = {event.entry.pk for event in events if event.kind == MOVED and event.moved_from is not None}
    if not moved:
        return
    CollectionEntry.objects.filter(entry__in=moved).exclude(collection__inventory=F("entry__inventory")).delete()
    # Moved on its own, an entry keeps its tags. Where they match a rule again, it comes in like a newly tagged one.
    inventories = InventoryEntry.objects.filter(pk__in=moved).values("inventory")
    add_matching(Collection.objects.filter(inventory__in=inventories), moved)

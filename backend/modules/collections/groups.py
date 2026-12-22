"""The public collections of an inventory, for the public pages of other modules, see modules/public_groups.py."""

from collections import defaultdict

from modules.public_groups import PublicGroup

from .models import Collection, CollectionEntry, CollectionKit


def public_collections(inventory_id):
    """The number of queries doesn't depend on how many entries the collections have."""
    collections = [
        collection
        for collection in Collection.objects.filter(inventory=inventory_id, is_public=True).select_related("inventory")
        if collection.is_publicly_visible()
    ]
    if not collections:
        return []
    entries, kits = defaultdict(set), defaultdict(set)
    # The same entries as in Collection.public_items().
    shown = CollectionEntry.objects.filter(collection__in=collections, hidden=False, entry__inventory=inventory_id)
    for collection_id, entry_id in shown.order_by().values_list("collection_id", "entry_id"):
        entries[collection_id].add(entry_id)
    for collection_id, kit_id in CollectionKit.objects.filter(
        collection__in=collections, hidden=False,
    ).values_list("collection_id", "kit_id"):
        kits[collection_id].add(kit_id)
    return [
        PublicGroup(
            id=str(collection.public_id),
            name=collection.name,
            entry_ids=frozenset(entries[collection.pk]),
            kit_ids=frozenset(kits[collection.pk]),
        )
        for collection in collections
    ]

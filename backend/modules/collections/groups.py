"""The public collections of an inventory, for the public pages of other modules, see modules/public_groups.py."""

from modules.public_groups import PublicGroup

from .models import Collection
from .tree import CollectionTree


def public_collections(inventory_id):
    """Each with what its visitors see, also from public collections below it.

    The number of queries doesn't depend on how many entries the collections have.
    """
    collections = list(Collection.objects.filter(inventory=inventory_id).publicly_visible())
    if not collections:
        return []
    tree = CollectionTree([inventory_id], public=True)
    return [
        PublicGroup(
            id=str(collection.public_id),
            name=collection.name,
            entry_ids=frozenset(tree.shown_entries(collection.pk)),
            kit_ids=frozenset(tree.shown_kits(collection.pk)),
        )
        for collection in collections
    ]

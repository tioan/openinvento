"""The kits of a collection. They belong to the module that lends, and come from modules/lending.py."""

from modules import lending

from .models import CollectionKit


def collection_kits(collection, tree):
    """Pairs of CollectionKit and lending.BookableKit, sorted by name, also of the collections below, each kit once.

    The tree decides who looks: collection.public_tree() for visitors. Kits that were deleted or are empty are left out,
    and all of them while no enabled module lends.
    """
    rows = {row.kit_id: row for row in CollectionKit.objects.filter(pk__in=tree.kits(collection.pk))}
    if not rows:
        return []
    return [(rows[kit.pk], kit) for kit in lending.kits(pks=rows.keys(), inventory=collection.inventory_id)]


def kit_contents(kit):
    return [{"name": entry.name, "quantity": quantity} for entry, quantity in kit.items]

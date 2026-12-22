"""The kits of a collection. They belong to the module that lends, and come from modules/lending.py."""

from modules import lending


def collection_kits(collection, *, public=False):
    """Pairs of CollectionKit and lending.BookableKit, sorted by name.

    Kits that were deleted or are empty are left out, and all of them while no enabled module lends.
    """
    rows = collection.kit_items.filter(hidden=False) if public else collection.kit_items.all()
    rows = {row.kit_id: row for row in rows}
    if not rows:
        return []
    return [(rows[kit.pk], kit) for kit in lending.kits(pks=rows.keys(), inventory=collection.inventory_id)]


def kit_contents(kit):
    return [{"name": entry.name, "quantity": quantity} for entry, quantity in kit.items]

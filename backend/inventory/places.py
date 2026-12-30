"""Where an entry is: the names of the places around it."""

from inventory.models import InventoryEntry


def places_of(inventory_id):
    """{id: (name, parent id)} of everything that has something in it, to say where an entry is without a query per level.

    An article has None as its name. It is no place itself: another one inside it is where it is.
    """
    values = InventoryEntry.objects.filter(inventory_id=inventory_id, children__isnull=False).distinct()
    return {
        pk: (None if entry_type == "article" else name, parent_id)
        for pk, name, entry_type, parent_id in values.values_list("pk", "name", "type", "parent_id")
    }


def location_of(entry, places):
    """The names of the places around the entry, the outermost first. places comes from places_of()."""
    location = []
    parent_id = entry.parent_id
    seen = set()
    while parent_id in places and parent_id not in seen:
        seen.add(parent_id)
        name, parent_id = places[parent_id]
        if name is not None:
            location.insert(0, name)
    return location

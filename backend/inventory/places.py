"""Where an entry is: the names of the places around it."""

from inventory.models import InventoryEntry


def places_of(inventory_id):
    """{id: (name, parent id)} of what can hold entries, to say where an entry is without a query per level."""
    values = InventoryEntry.objects.filter(inventory_id=inventory_id).exclude(type="article")
    return {pk: (name, parent_id) for pk, name, parent_id in values.values_list("pk", "name", "parent_id")}


def location_of(entry, places):
    """The names of the places around the entry, the outermost first. places comes from places_of()."""
    location = []
    parent_id = entry.parent_id
    while parent_id in places and len(location) < 50:
        name, parent_id = places[parent_id]
        location.insert(0, name)
    return location

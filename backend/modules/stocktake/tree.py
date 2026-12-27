"""The entries of an inventory with what is in what, read once for a whole request."""

from inventory.models import InventoryEntry


class Tree:
    """With archived entries, because a stocktake can have archived them itself. It expects only the others."""

    def __init__(self, inventory_id):
        rows = InventoryEntry.everything.filter(inventory=inventory_id).order_by("name", "pk").only(
            "name", "type", "identifier", "parent_id", "quantity", "stock_tracking", "inventory_id",
            "created_at", "updated_at", "status", "trashed_at",
        )
        self.entries, self.trashed = {}, set()
        for entry in rows:
            if entry.trashed_at is None:
                self.entries[entry.pk] = entry
            else:
                self.trashed.add(entry.pk)

    def get(self, pk):
        return self.entries.get(pk)

    def around(self, pk):
        """The entries that this one is in, from the inside out."""
        found, seen = [], {pk}
        entry = self.entries.get(pk)
        while entry is not None and entry.parent_id not in seen:
            seen.add(entry.parent_id)
            entry = self.entries.get(entry.parent_id)
            if entry is not None:
                found.append(entry)
        return found

    def is_in(self, pk, place):
        """Whether an entry is in a place, at any level. Nothing is in itself."""
        return any(entry.pk == place for entry in self.around(pk))

    def path(self, pk):
        """The names of what the entry is in, from the outside in."""
        return [entry.name for entry in reversed(self.around(pk))]

    def inside(self, place):
        """Everything in a place, or in the whole inventory for None."""
        if place is None:
            return list(self.entries.values())
        return [entry for entry in self.entries.values() if self.is_in(entry.pk, place)]

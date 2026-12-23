"""Nested collections: a collection also shows the entries of the ones below it.

Everything is loaded with two queries, no matter how many collections there are.
"""

from collections import defaultdict
from functools import cached_property

from .models import Collection, CollectionEntry

# Levels of collections, the top one included.
MAX_LEVELS = 5


class CollectionTree:
    """The collections of some inventories, as members see them.

    With public_from, the id of a collection, it is what visitors of that one see. Below it only public collections
    count: a private one ends its branch, so visitors see nothing from it or from what is below it.
    """

    def __init__(self, inventory_ids, *, public_from=None):
        self.public = public_from is not None
        collections = Collection.objects.filter(inventory__in=inventory_ids)
        if self.public:
            collections = collections.publicly_visible() | collections.filter(pk=public_from)
        collections = collections.order_by("name", "uuid")
        # By id: the parent, and what the pages show.
        self.nodes = {pk: (name, parent) for pk, name, parent in collections.values_list("pk", "name", "parent_id")}
        self.children = defaultdict(list)
        for pk, (_, parent) in self.nodes.items():
            if parent is not None:
                self.children[parent].append(pk)

    @cached_property
    def _rows(self):
        """{collection id: [(id of the CollectionEntry, entry id, hidden)]}"""
        rows = defaultdict(list)
        items = CollectionEntry.objects.current().filter(collection__in=self.nodes)
        for pk, collection, entry, hidden in items.order_by().values_list("pk", "collection_id", "entry_id", "hidden"):
            rows[collection].append((pk, entry, hidden))
        return rows

    def descendants(self, pk):
        """The ids of all collections below this one. Never loops, even if the data did."""
        found = []
        waiting = list(self.children[pk])
        while waiting:
            child = waiting.pop(0)
            if child != pk and child not in found:
                found.append(child)
                waiting += self.children[child]
        return found

    def path(self, pk):
        """The ids of the collections above this one, the top one first."""
        above = []
        parent = self.nodes[pk][1]
        while parent in self.nodes and parent not in above:
            above.insert(0, parent)
            parent = self.nodes[parent][1]
        return above

    def levels(self, pk):
        """How many levels this collection and the ones below it take."""
        return 1 + max((self.levels(child) for child in self.children[pk]), default=0)

    def items(self, pk):
        """The ids of the CollectionEntry rows it shows, one per entry. Its own one comes first, then the nearest.

        For visitors, an entry that is hidden in a collection is hidden there also when a collection below shows it.
        """
        return list(self._items(pk, set()).values())

    def _items(self, pk, seen):
        if pk in seen:
            return {}
        seen.add(pk)
        rows = self._rows[pk]
        shown = {entry: row for row, entry, hidden in rows if not (self.public and hidden)}
        hidden_here = {entry for _, entry, hidden in rows if self.public and hidden}
        for child in self.children[pk]:
            for entry, row in self._items(child, seen).items():
                if entry not in hidden_here:
                    shown.setdefault(entry, row)
        return shown

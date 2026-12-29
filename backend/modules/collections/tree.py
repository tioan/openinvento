"""Nested collections: a collection also shows the entries and kits of the ones below it.

The collections, the entries and the kits are loaded with one query each, no matter how many collections there are.
"""

from collections import defaultdict
from functools import cached_property

from .models import Collection, CollectionEntry, CollectionKit

# Levels of collections, the top one included.
MAX_LEVELS = 5


class CollectionTree:
    """The collections of some inventories, as members see them.

    With public, it is what visitors see. Only public collections count: a private one ends its branch, so visitors see
    nothing from it or from what is below it. public_from is the id of a collection that counts in any case, for its page.
    """

    def __init__(self, inventory_ids, *, public=False, public_from=None):
        self.public = public or public_from is not None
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
    def _entry_rows(self):
        return self._by_collection(CollectionEntry.objects.current(), "entry_id")

    @cached_property
    def _kit_rows(self):
        return self._by_collection(CollectionKit.objects.all(), "kit_id")

    def _by_collection(self, queryset, target):
        """{collection id: [(id of the row, id of the entry or kit, hidden)]}"""
        rows = defaultdict(list)
        queryset = queryset.filter(collection__in=self.nodes).order_by()
        for pk, collection, shown, hidden in queryset.values_list("pk", "collection_id", target, "hidden"):
            rows[collection].append((pk, shown, hidden))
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
        """The ids of the CollectionEntry rows it shows, one per entry."""
        return list(self.shown_entries(pk).values())

    def kits(self, pk):
        """The ids of the CollectionKit rows it shows, one per kit. Whether the kit still exists isn't checked."""
        return list(self.shown_kits(pk).values())

    def shown_entries(self, pk):
        """{entry id: id of its CollectionEntry}. Its own one comes first, then the nearest.

        For visitors, an entry that is hidden in a collection is hidden there also when a collection below shows it.
        """
        return self._shown(self._entry_rows, pk, set())

    def shown_kits(self, pk):
        """{kit id: id of its CollectionKit}, by the same rules."""
        return self._shown(self._kit_rows, pk, set())

    def _shown(self, all_rows, pk, seen):
        if pk in seen:
            return {}
        seen.add(pk)
        rows = all_rows[pk]
        shown = {target: row for row, target, hidden in rows if not (self.public and hidden)}
        hidden_here = {target for _, target, hidden in rows if self.public and hidden}
        for child in self.children[pk]:
            for target, row in self._shown(all_rows, child, seen).items():
                if target not in hidden_here:
                    shown.setdefault(target, row)
        return shown

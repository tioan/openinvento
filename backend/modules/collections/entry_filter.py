from inventory.models import InventoryEntry
from modules.entry_filters import EntryFilter

from .models import Collection, CollectionEntry
from .tree import CollectionTree


def _choices(user, inventories):
    # Collections of two inventories can have the same name, so the inventory is added where there are several.
    rows = list(Collection.objects.filter(inventory__in=inventories).values_list("pk", "name", "inventory", "inventory__name"))
    several = len({inventory for _, _, inventory, _ in rows}) > 1
    named = [(str(pk), f"{name} ({inventory_name})" if several else name) for pk, name, _, inventory_name in rows]
    # Without any collection, there is nothing to choose.
    return named and [("none", "In no collection"), *sorted(named, key=lambda choice: choice[1].casefold())]


def _find(user, inventories, value):
    if value == "none":
        # Also not by a rule, as long as that matches.
        items = CollectionEntry.objects.current().filter(entry__inventory__in=inventories)
        articles = InventoryEntry.objects.filter(inventory__in=inventories, type="article")
        return set(articles.values_list("pk", flat=True)) - set(items.values_list("entry", flat=True))
    collection = Collection.objects.get(pk=value)
    # As on its page, with the entries of the collections below it.
    return set(CollectionTree([collection.inventory_id]).shown_entries(collection.pk))


# Every member of the inventory sees its collections, also those that only the owner can edit.
collection_filter = EntryFilter(name="collection", choices=_choices, find=_find)

"""Changing many entries at once: all of them, or none.

Every function gets the entries locked, as {ID: entry} of one inventory (see bulk_views.py). It checks everything first
and then writes with update(), so the number of queries doesn't depend on the number of entries. An entry that already is
as wanted counts as unchanged, and its history gets no row.
"""

from django.utils import timezone

from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .entry_events import track_many
from .models import INVENTORY_ENTRY_TYPE_CONFIG, InventoryEntry, Tag

# More than that would hold up everybody else for too long.
MAX_ENTRIES = 500
# How many entries an error names. The count is always the full one.
MAX_NAMES = 20


def refusal(error, entries):
    """An error about some of the entries. Its params have the IDs of all and the first names."""
    entries = sorted(entries, key=lambda entry: (entry.name.casefold(), str(entry.pk)))
    names = [{"uuid": str(entry.pk), "name": entry.name} for entry in entries[:MAX_NAMES]]
    return api_error(error, params={
        "count": len(entries), "entries": names, "uuids": [str(entry.pk) for entry in entries],
    })


def _result(entries, changed, **more):
    return {"changed": len(changed), "unchanged": len(entries) - len(changed) - sum(more.values()), **more}


# region Moving

def _parents(inventory_id):
    """{ID: ID of the parent} of the whole inventory, with one query for any depth."""
    return dict(InventoryEntry.objects.filter(inventory=inventory_id).order_by().values_list("pk", "parent"))


def _places_above(pk, parents):
    """The IDs of everything the entry is in, from the inside out."""
    seen = {pk}
    while (pk := parents.get(pk)) is not None and pk not in seen:
        seen.add(pk)
        yield pk


def move(entries, parent):
    """Move entries below ``parent`` or, with None, to no place.

    An entry in a selected box moves along with the box and stays in it. Otherwise selecting everything in an area
    would empty its boxes.
    """
    inventory_id = next(iter(entries.values())).inventory_id
    if parent is not None and parent.inventory_id != inventory_id:
        raise invalid_parameter("parent")
    parents = _parents(inventory_id)
    moving = {pk: entry for pk, entry in entries.items() if entries.keys().isdisjoint(_places_above(pk, parents))}
    inside = set() if parent is None else {parent.pk, *_places_above(parent.pk, parents)}
    refused = [entry for pk, entry in moving.items() if pk in inside or not _allowed(entry, parent)]
    if refused:
        raise refusal(ApiError.ENTRIES_NOT_ALLOWED_THERE, refused)
    changed = [pk for pk, entry in moving.items() if entry.parent_id != (parent and parent.pk)]
    with track_many(changed):
        InventoryEntry.objects.filter(pk__in=changed).update(parent=parent, updated_at=timezone.now())
    return _result(entries, changed, carried=len(entries) - len(moving))


def _allowed(entry, parent):
    config = INVENTORY_ENTRY_TYPE_CONFIG[entry.type]
    if parent is None:
        return config["allow_root"]
    return (
        parent.type in config["allowed_parent_types"]
        and entry.type in INVENTORY_ENTRY_TYPE_CONFIG[parent.type]["allowed_child_types"]
    )

# endregion Moving


def change_tags(entries, add=(), remove=()):
    """add and remove are IDs of tags."""
    inventory_id = next(iter(entries.values())).inventory_id
    add, remove = set(add), set(remove)
    tags = Tag.objects.filter(inventory=inventory_id).in_bulk(add | remove)
    if not (add or remove) or not add <= tags.keys():
        raise invalid_parameter("add")
    if add & remove or not remove <= tags.keys():
        raise invalid_parameter("remove")
    links = InventoryEntry.tags.through.objects.filter(inventoryentry__in=entries, tag__in=tags)
    has = {pk: set() for pk in entries}
    for pk, tag_id in links.values_list("inventoryentry", "tag"):
        has[pk].add(tag_id)
    changed = [pk for pk, tag_ids in has.items() if not add <= tag_ids or tag_ids & remove]
    with track_many(changed, ["tags"]):
        # From the side of the tag and not on the rows, because modules follow these signals (m2m_changed).
        for tag_id in sorted(remove):
            if gone := [pk for pk in changed if tag_id in has[pk]]:
                tags[tag_id].entries.remove(*gone)
        for tag_id in sorted(add):
            if new := [pk for pk in changed if tag_id not in has[pk]]:
                tags[tag_id].entries.add(*new)
        InventoryEntry.objects.filter(pk__in=changed).update(updated_at=timezone.now())
    return _result(entries, changed)

"""Changing many entries at once: all of them, or none.

Every function gets the entries locked, as {ID: entry} of one inventory (see bulk_views.py). It checks everything first
and then writes with update(), so the number of queries doesn't depend on the number of entries. An entry that already is
as wanted counts as unchanged, and its history gets no row.
"""

import math
from collections import Counter
from datetime import date

from django.utils import timezone

from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .deleting import (
    delete_entries,
    locked_with_contents,
    move_deleted_up,
    uses_by_name,
    with_contents,
)
from .entry_events import track_many
from .lifecycle import ARCHIVED_STATUSES
from .models import (
    INVENTORY_ENTRY_TYPE_CONFIG,
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    InventoryEntry,
    Tag,
    allows_parent,
)
from .pieces import SERIAL_NUMBER_KEY
from .stock import MINIMUM_QUANTITY_KEY

# More than that would hold up everybody else for too long.
MAX_ENTRIES = 500
# How many entries an error names. The count is always the full one.
MAX_NAMES = 20


def refusal(error, entries, uuids=None):
    """An error about some of the entries. Its params have the first names and the IDs of all.

    uuids are what has to leave the selection, if that isn't the entries themselves.
    """
    entries = sorted(entries, key=lambda entry: (entry.name.casefold(), str(entry.pk)))
    names = [{"uuid": str(entry.pk), "name": entry.name} for entry in entries[:MAX_NAMES]]
    return api_error(error, params={
        "count": len(entries), "entries": names, "uuids": uuids or [str(entry.pk) for entry in entries],
    })


def _inventory_of(entries):
    return next(iter(entries.values())).inventory_id


def _result(entries, changed, **more):
    return {"changed": len(changed), "unchanged": len(entries) - len(changed) - sum(more.values()), **more}


# region Moving

def parents_of_all(inventory_id):
    """{ID: ID of the parent} of the whole inventory, with one query for any depth."""
    return dict(InventoryEntry.everything.filter(inventory=inventory_id).order_by().values_list("pk", "parent"))


def places_above(pk, parents):
    """The IDs of everything the entry is in, from the inside out."""
    seen = {pk}
    while (pk := parents.get(pk)) is not None and pk not in seen:
        seen.add(pk)
        yield pk


def outermost(entries, parents):
    """Without the entries that are in another one of them, which move along with it and stay in it."""
    return {pk: entry for pk, entry in entries.items() if entries.keys().isdisjoint(places_above(pk, parents))}


def move(entries, parent):
    """Move entries below ``parent`` or, with None, to no place.

    An entry in a selected box moves along with the box and stays in it. Otherwise selecting everything in an area
    would empty its boxes.
    """
    inventory_id = _inventory_of(entries)
    if parent is not None and parent.inventory_id != inventory_id:
        raise invalid_parameter("parent")
    parents = parents_of_all(inventory_id)
    moving = outermost(entries, parents)
    inside = set() if parent is None else {parent.pk, *places_above(parent.pk, parents)}
    refused = [entry for pk, entry in moving.items() if pk in inside or not fits_in(entry.type, parent)]
    if refused:
        raise refusal(ApiError.ENTRIES_NOT_ALLOWED_THERE, refused)
    changed = [pk for pk, entry in moving.items() if entry.parent_id != (parent and parent.pk)]
    with track_many(changed):
        InventoryEntry.with_archived.filter(pk__in=changed).update(parent=parent, updated_at=timezone.now())
    return _result(entries, changed, carried=len(entries) - len(moving))


def nearest_shown_place(entry):
    """What the entry is in, or the next one above that is neither archived nor in the trash. None if there is none."""
    place = entry.parent
    while place is not None and not place.is_present:
        place = place.parent
    return place


def fits_in(entry_type, parent):
    config = INVENTORY_ENTRY_TYPE_CONFIG[entry_type]
    if parent is None:
        return config["allow_root"]
    return (
        parent.type in config["allowed_parent_types"]
        and entry_type in INVENTORY_ENTRY_TYPE_CONFIG[parent.type]["allowed_child_types"]
    )

# endregion Moving


def change_tags(entries, add=(), remove=()):
    """add and remove are IDs of tags."""
    inventory_id = _inventory_of(entries)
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
                tags[tag_id].entries(manager="everything").remove(*gone)
        for tag_id in sorted(add):
            if new := [pk for pk in changed if tag_id not in has[pk]]:
                tags[tag_id].entries.add(*new)
        InventoryEntry.with_archived.filter(pk__in=changed).update(updated_at=timezone.now())
    return _result(entries, changed)


def change_category(entries, category_id):
    """Put entries into a category or, with None, into none. Their icons and identifiers stay, as with a single one."""
    if category_id and not ArticleCategory.objects.filter(pk=category_id, inventory=_inventory_of(entries)).exists():
        raise invalid_parameter("category")
    changed = [pk for pk, entry in entries.items() if entry.category_id != category_id]
    with track_many(changed):
        InventoryEntry.with_archived.filter(pk__in=changed).update(category=category_id, updated_at=timezone.now())
    return _result(entries, changed)


# region Field values

# Only articles have a stock, so the pages of other entries don't offer these.
STOCK_KEYS = {MINIMUM_QUANTITY_KEY, "stock_level"}


def _has_field(entry, field):
    if field.key in STOCK_KEYS and entry.type != "article":
        return False
    return field.category_id is None or field.category_id == entry.category_id


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


_IS_VALID = {
    "text": lambda value, field: isinstance(value, str) and value.strip() != "",
    "number": lambda value, field: _is_number(value),
    "boolean": lambda value, field: isinstance(value, bool),
    "date": lambda value, field: _is_day(value),
    "select": lambda value, field: isinstance(value, str) and value in field.options,
}


def _editable_field(inventory_id, field_id):
    """A field that can have the same value on many entries: neither a barcode nor a serial number."""
    field = CategoryField.objects.filter(pk=field_id, inventory=inventory_id).first()
    if field is None or field.field_type not in _IS_VALID or field.key == SERIAL_NUMBER_KEY:
        raise invalid_parameter("field")
    return field


def set_field(entries, field_id, value, notify_on_date=False):
    """Give entries the same value in one field. Unlike a single change, this checks the value against the field."""
    field = _editable_field(_inventory_of(entries), field_id)
    if not _IS_VALID[field.field_type](value, field):
        raise invalid_parameter("value")
    if notify_on_date and field.field_type != "date":
        raise invalid_parameter("notify_on_date")
    if refused := [entry for entry in entries.values() if not _has_field(entry, field)]:
        raise refusal(ApiError.ENTRIES_WITHOUT_FIELD, refused)
    stored = {
        pk: (old, notify)
        for pk, old, notify in ArticleFieldValue.objects.filter(entry__in=entries, field=field)
        .values_list("entry", "value", "notify_on_date")
    }
    changed = [pk for pk in entries if stored.get(pk) != (value, notify_on_date)]
    with track_many(changed, ["field_values"]):
        _store_values((pk, field.pk, value, notify_on_date) for pk in changed)
        InventoryEntry.with_archived.filter(pk__in=changed).update(updated_at=timezone.now())
    return _result(entries, changed)


def remove_field(entries, field_id):
    """Entries without a value count as unchanged, so nobody has to know which ones have the field."""
    field = _editable_field(_inventory_of(entries), field_id)
    values = ArticleFieldValue.objects.filter(entry__in=entries, field=field)
    changed = list(values.values_list("entry", flat=True))
    with track_many(changed, ["field_values"]):
        values.delete()
        InventoryEntry.with_archived.filter(pk__in=changed).update(updated_at=timezone.now())
    return _result(entries, changed)


def _store_values(rows):
    ArticleFieldValue.objects.bulk_create(
        [ArticleFieldValue(entry_id=pk, field_id=field, value=value, notify_on_date=notify) for pk, field, value, notify in rows],
        update_conflicts=True, unique_fields=("entry", "field"), update_fields=("value", "notify_on_date"),
    )

# endregion Field values


def change_stock_settings(entries, stock_tracking=None, **minimum):
    """Switch the stock tracking of articles on or off and set their minimum quantity, or remove it with None."""
    if refused := [entry for entry in entries.values() if entry.type != "article"]:
        raise refusal(ApiError.STOCK_ONLY_FOR_ARTICLES, refused)
    switched = {pk for pk, entry in entries.items() if stock_tracking not in (None, entry.stock_tracking)}
    stored, wanted = {}, {}
    if "minimum_quantity" in minimum:
        stored = _minimum_quantities(entries)
        if minimum["minimum_quantity"] is not None:
            wanted = _new_minimum_quantities(entries, stored, minimum["minimum_quantity"])
        else:
            wanted = {pk: {} for pk in stored}
    given = {pk for pk, values in wanted.items() if values != stored.get(pk, {})}
    changed = [pk for pk in entries if pk in switched or pk in given]
    with track_many(changed, ["field_values"]):
        ArticleFieldValue.objects.filter(
            entry__in=[pk for pk in given if not wanted[pk]], field__key=MINIMUM_QUANTITY_KEY,
        ).delete()
        _store_values((pk, field, value, False) for pk in given for field, value in wanted[pk].items())
        InventoryEntry.objects.filter(pk__in=switched).update(stock_tracking=stock_tracking)
        InventoryEntry.with_archived.filter(pk__in=changed).update(updated_at=timezone.now())
    return _result(entries, changed)


def _minimum_quantities(entries):
    """{ID of the entry: {ID of the field: value}}. A category can have a field of its own next to the global one."""
    stored = {}
    rows = ArticleFieldValue.objects.filter(entry__in=entries, field__key=MINIMUM_QUANTITY_KEY)
    for pk, field_id, value in rows.values_list("entry", "field", "value"):
        stored.setdefault(pk, {})[field_id] = value
    return stored


def _new_minimum_quantities(entries, stored, minimum):
    """Goes into the fields that have a value already, because any of them can count, or else into one that is shown."""
    fields = CategoryField.objects.filter(
        inventory=_inventory_of(entries), key=MINIMUM_QUANTITY_KEY, field_type="number",
    )
    by_category = {field.category_id: field.pk for field in fields}
    wanted, refused = {}, []
    for pk, entry in entries.items():
        field_id = by_category.get(entry.category_id) or by_category.get(None)
        if pk in stored:
            wanted[pk] = dict.fromkeys(stored[pk], minimum)
        elif field_id:
            wanted[pk] = {field_id: minimum}
        else:
            refused.append(entry)
    if refused:
        raise refusal(ApiError.ENTRIES_WITHOUT_FIELD, refused)
    return wanted


# region Deleting

def _keeping(keep_box_contents, keep_area_contents):
    """The types whose entries keep their contents."""
    return {entry_type for entry_type, keeps in (("box", keep_box_contents), ("area", keep_area_contents)) if keeps}


def _deleted_with(entries, keeping):
    """The IDs of everything that goes. Only areas and boxes can keep their contents, and not if the place they are in
    goes with what is in it.
    """
    if not keeping:
        return with_contents(entries)
    return with_contents(pk for pk, entry in entries.items() if entry.type not in keeping) | entries.keys()


def _moving_up(entries, going):
    """What stays although it is in something that goes, as {ID of the place it moves to: [(ID, type)]}."""
    parents = parents_of_all(_inventory_of(entries))
    staying = {}
    children = InventoryEntry.with_archived.filter(parent__in=going).exclude(pk__in=going)
    for pk, entry_type in children.values_list("pk", "type"):
        place = next((above for above in places_above(pk, parents) if above not in going), None)
        staying.setdefault(place, []).append((pk, entry_type))
    return staying


def _keep_deleted_contents(entries, going, keeping):
    """What is in the trash stays there if the place it was in keeps its contents, and isn't itself in one that doesn't."""
    parents = parents_of_all(_inventory_of(entries))
    with_all = with_contents(pk for pk, entry in entries.items() if entry.type not in keeping)
    for pk in entries.keys() - with_all:
        move_deleted_up(pk, next((above for above in places_above(pk, parents) if above not in going), None))


def _all_allowed(staying):
    """Whether everything that moves up can be where it ends up. At the top level only areas and articles can."""
    types = dict(InventoryEntry.with_archived.filter(pk__in=[place for place in staying if place]).values_list("pk", "type"))
    return all(
        allows_parent(entry_type, types.get(place)) for place, moving in staying.items() for _, entry_type in moving
    )


def check_deletion(entries, keep_box_contents=False, keep_area_contents=False):
    """What delete() would do, for the dialog that asks first."""
    going = _deleted_with(entries, _keeping(keep_box_contents, keep_area_contents))
    rows = list(InventoryEntry.with_archived.filter(pk__in=going).order_by().values_list("type", "status"))
    types = [entry_type for entry_type, _ in rows]
    result = {
        "count": len(going),
        "archived": sum(status in ARCHIVED_STATUSES for _, status in rows),
        "nested": len(going) - len(entries),
        "by_type": Counter(types),
        "uses": uses_by_name(going),
    }
    if any(entry.type == "area" for entry in entries.values()):
        # Whether the dialog can offer it, with this choice for the boxes.
        left = _deleted_with(entries, _keeping(keep_box_contents, True))
        result["can_keep_area_contents"] = _all_allowed(_moving_up(entries, left))
    return result


def delete(
    entries, expected_count, keep_box_contents=False, include_busy=False, keep_area_contents=False, permanently=False,
):
    """Delete entries with their contents. What is in an area or box that keeps its contents moves to the nearest place
    that stays. Refused if something can't be there.

    ``expected_count`` is the count that check_deletion() gave, so that nothing goes that nobody was asked about.
    """
    with locked_with_contents(entries):
        keeping = _keeping(keep_box_contents, keep_area_contents)
        going = _deleted_with(entries, keeping)
        if len(going) != expected_count:
            raise api_error(ApiError.ENTRIES_CHANGED_MEANWHILE, params={"count": len(going)})
        staying = _moving_up(entries, going) if keeping else {}
        if not _all_allowed(staying):
            raise api_error(ApiError.CONTENTS_CANNOT_BE_KEPT)
        moved = [pk for moving in staying.values() for pk, _ in moving]
        with track_many(moved):
            for place, moving in staying.items():
                pks = [pk for pk, _ in moving]
                InventoryEntry.with_archived.filter(pk__in=pks).update(parent=place, updated_at=timezone.now())
        if permanently and keeping:
            _keep_deleted_contents(entries, going, keeping)
        delete_entries(going, include_busy=include_busy, permanently=permanently)
    return {"changed": len(going), "unchanged": 0, "moved": len(moved)}

# endregion Deleting

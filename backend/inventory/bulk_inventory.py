"""Moving entries to another inventory, with everything in them.

A category, a field and a tag belong to one inventory, so an entry gets those of the same name there. Missing tags are
created. Categories and fields are not, because only Admins may do that: what an entry would lose has to be confirmed.

Loans, reservations and what is held for buyers stay with the members of the old inventory, so nothing that is in use
moves. Everything else that modules store about an entry only counts in its old inventory, and they see to that.
"""

from collections import Counter

from django.utils import timezone

from modules.entry_uses import entry_uses
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .bulk import fits_in, outermost, parents_of_all, places_above, refusal
from .deleting import leave_deleted_behind, locked_with_contents, require_unused
from .entry_events import track_many
from .models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    InventoryEntry,
    Tag,
)

# SQLite allows a limited number of values in a query, and each entry can have many values.
_CHUNK = 5000


def check_move_to_inventory(entries, inventory):
    """What move_to_inventory() would do, for the dialog that asks first. Refuses what can't move at all."""
    with locked_with_contents(entries) as going:
        top = outermost(entries, _require_movable(entries, going, inventory))
        matches = _Matches(going, inventory)
        return {
            "count": len(going), "nested": len(going) - len(entries),
            # What needs a place there. The rest stays in what it is in.
            "top_types": sorted({entry.type for entry in top.values()}),
            "new_tags": sorted(tag.name for tag in matches.missing_tags()), "lost": matches.lost,
        }


def move_to_inventory(entries, inventory, parent, drop_unmatched=False):
    """Move entries below ``parent`` in ``inventory`` or, with None, to no place there.

    As within an inventory, an entry in a selected box stays in it. ``drop_unmatched`` confirms what gets lost.
    """
    if parent is not None and parent.inventory_id != inventory.pk:
        raise invalid_parameter("parent")
    with locked_with_contents(entries) as going:
        top = outermost(entries, _require_movable(entries, going, inventory))
        if refused := [entry for entry in top.values() if not fits_in(entry.type, parent)]:
            raise refusal(ApiError.ENTRIES_NOT_ALLOWED_THERE, refused)
        matches = _Matches(going, inventory)
        if not drop_unmatched and any(matches.lost.values()):
            raise api_error(ApiError.ENTRIES_WOULD_LOSE_VALUES, params={"lost": matches.lost})
        with track_many(going, ["tags", "field_values"]):
            # Modules follow the tags. The old ones go while the entry is still in the old inventory, the new ones come
            # once it is in the new one.
            matches.remove_tags()
            moving = InventoryEntry.with_archived.filter(pk__in=going)
            moving.update(inventory=inventory, updated_at=timezone.now())
            moving.filter(pk__in=top).update(parent=parent)
            matches.change_categories()
            matches.change_values()
            matches.add_tags()
        leave_deleted_behind(going)
    return {"changed": len(going), "unchanged": 0}


def _require_movable(entries, going, inventory):
    """Refuse what is in use or has an identifier that is taken. Returns the place of every entry."""
    if inventory.pk == next(iter(entries.values())).inventory_id:
        raise invalid_parameter("inventory")
    parents = parents_of_all(next(iter(entries.values())).inventory_id)

    def selected_around(ids):
        """What has to leave the selection, so that these entries stay."""
        around = {above for pk in ids for above in (pk, *places_above(pk, parents))}
        return [str(pk) for pk in entries if pk in around]

    if used := set().union(*entry_uses(going).values()):
        require_unused(going, ApiError.ENTRY_IN_USE_CANT_MOVE, uuids=selected_around(used))
    there = InventoryEntry.everything.filter(inventory=inventory).values("identifier")
    if taken := InventoryEntry.with_archived.filter(pk__in=going, identifier__in=there).in_bulk():
        raise refusal(ApiError.ENTRIES_IDENTIFIER_TAKEN, taken.values(), selected_around(taken))
    return parents


def _name(text):
    return " ".join(text.split()).casefold()


def _by_name(queryset):
    """{name without capitals: row}. If there are several, the oldest."""
    found = {}
    for row in queryset.order_by("created_at", "pk"):
        found.setdefault(_name(row.name), row)
    return found


def _counted(names):
    return [{"name": name, "count": count} for name, count in sorted(names.items(), key=lambda item: _name(item[0]))]


class _Matches:
    """What the category, the tags and the field values of entries become in another inventory."""

    def __init__(self, entry_ids, inventory):
        self.entry_ids, self.inventory = entry_ids, inventory
        self._match_categories()
        self._match_tags()
        self._match_values()
        self.lost = {"categories": _counted(self._lost_categories), "fields": _counted(self._lost_fields)}

    # region Categories

    def _match_categories(self):
        entries = InventoryEntry.with_archived.filter(pk__in=self.entry_ids, category__isnull=False)
        self._category_of = dict(entries.order_by().values_list("pk", "category"))
        old = ArticleCategory.objects.filter(inventory__entries__in=self.entry_ids).distinct()
        there = _by_name(ArticleCategory.objects.filter(inventory=self.inventory))
        # {ID here: the one there or None}, also of categories that only have a value of an entry.
        self._categories = {category.pk: there.get(_name(category.name)) for category in old}
        names = {category.pk: category.name for category in old}
        self._lost_categories = Counter(
            names[category] for category in self._category_of.values() if self._categories[category] is None
        )

    def change_categories(self):
        entries = {}
        for pk, category in self._category_of.items():
            entries.setdefault(self._categories[category], []).append(pk)
        for category, pks in entries.items():
            InventoryEntry.with_archived.filter(pk__in=pks).update(category=category)

    # endregion Categories

    # region Tags

    def _match_tags(self):
        links = InventoryEntry.tags.through.objects.filter(inventoryentry__in=self.entry_ids)
        self._tagged = {}
        for tag, pk in links.values_list("tag", "inventoryentry"):
            self._tagged.setdefault(tag, []).append(pk)
        self._tags = Tag.objects.in_bulk(self._tagged)
        self._tags_there = _by_name(Tag.objects.filter(inventory=self.inventory))

    def missing_tags(self):
        missing = {_name(tag.name): tag for tag in self._tags.values()}
        return [tag for name, tag in missing.items() if name not in self._tags_there]

    def remove_tags(self):
        for tag, pks in self._tagged.items():
            # The default manager would leave out what is archived.
            self._tags[tag].entries(manager="everything").remove(*pks)

    def add_tags(self):
        for tag in self.missing_tags():
            self._tags_there[_name(tag.name)] = Tag.objects.create(inventory=self.inventory, name=tag.name, color=tag.color)
        for tag, pks in self._tagged.items():
            self._tags_there[_name(self._tags[tag].name)].entries.add(*pks)

    # endregion Tags

    # region Field values

    def _match_values(self):
        rows = list(ArticleFieldValue.objects.filter(entry__in=self.entry_ids).select_related("field"))
        there = {
            (field.category_id, field.key): field for field in CategoryField.objects.filter(inventory=self.inventory)
        }
        self._new_fields, self._dropped, self._lost_fields = {}, [], Counter()
        # A value goes into a field of the same category, or a general one into a general one. Only what is left looks
        # for another field that the entry shows there, so that it can't take the place of a value that fits better.
        filled, left = set(), []
        for row in rows:
            if not self._put(row, there, self._same_place(row), filled):
                left.append(row)
        for row in left:
            if self._put(row, there, self._other_place(row), filled):
                continue
            self._dropped.append(row.pk)
            if row.value not in (None, "", []):
                self._lost_fields[row.field.label] += 1

    # The places are categories, None for the general fields, and a list because there can be no place at all.

    def _same_place(self, row):
        if row.field.category_id is None:
            return [None]
        category = self._categories[row.field.category_id]
        return [category.pk] if category else []

    def _other_place(self, row):
        category = self._category_of.get(row.entry_id)
        if row.field.category_id is None:
            category = self._categories.get(category)
            return [category.pk] if category else []
        # A value of a category that the entry isn't in is not shown, and has to stay like that.
        return [None] if row.field.category_id == category else []

    def _put(self, row, there, places, filled):
        for place in places:
            field = there.get((place, row.field.key))
            if (
                field is not None and field.field_type == row.field.field_type and (row.entry_id, field.pk) not in filled
                and (field.field_type != "select" or row.value in field.options)
            ):
                filled.add((row.entry_id, field.pk))
                self._new_fields.setdefault(field.pk, []).append(row.pk)
                return True
        return False

    def change_values(self):
        for chunk in _chunks(self._dropped):
            ArticleFieldValue.objects.filter(pk__in=chunk).delete()
        for field, pks in self._new_fields.items():
            for chunk in _chunks(pks):
                ArticleFieldValue.objects.filter(pk__in=chunk).update(field=field)

    # endregion Field values


def _chunks(pks):
    return (pks[start:start + _CHUNK] for start in range(0, len(pks), _CHUNK))

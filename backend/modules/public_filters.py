"""Shared by modules with a public page that visitors can filter: by manufacturer, category and tags of the articles,
and by the area they are in (visitors read "room").

Names can be internal, so there are none until the owner of the page releases them: the manufacturers together, each
category, each tag and each area on its own.
"""

from collections import Counter, defaultdict

from django.db import models
from django.db.models import Count, F, Q
from django.utils.crypto import salted_hmac
from rest_framework import serializers

from inventory.models import ArticleCategory, ArticleFieldValue, InventoryEntry, Tag

# The key of the default field in inventory/category_defaults.py.
MANUFACTURER_FIELD = "manufacturer"


class PublicFilters(models.Model):
    """What the owner released, for a model with the field inventory. All of it is public, so nothing is at first."""

    show_manufacturer = models.BooleanField(default=False)
    public_categories = models.ManyToManyField("inventory.ArticleCategory", blank=True, related_name="+")
    public_tags = models.ManyToManyField("inventory.Tag", blank=True, related_name="+")
    public_areas = models.ManyToManyField(
        "inventory.InventoryEntry", blank=True, related_name="+", limit_choices_to={"type": "area"},
    )

    class Meta:
        abstract = True


class PublicFiltersValidationMixin:
    """For the serializer in which the owner changes the fields of PublicFilters."""

    def _of_inventory(self, components):
        if any(component.inventory_id != self.instance.inventory_id for component in components):
            raise serializers.ValidationError("Choose only from the same inventory.")
        return components

    validate_public_categories = validate_public_tags = _of_inventory

    def validate_public_areas(self, entries):
        if any(entry.type != "area" for entry in entries):
            raise serializers.ValidationError("Choose only areas.")
        return self._of_inventory(entries)


def manufacturers_of(entries):
    """{entry id: manufacturer} for the entries that have one. The field can be global or belong to the category.

    All of them, released or not: show a visitor only what released_values() returns.
    """
    values = ArticleFieldValue.objects.filter(
        Q(field__category=None) | Q(field__category=F("entry__category")),
        entry__in=entries, field__key=MANUFACTURER_FIELD,
    ).order_by(F("field__category").asc(nulls_first=True))
    found = {}
    for entry_id, value in values.values_list("entry", "value"):
        # The field may have been changed to another type.
        name = " ".join(value.split()) if isinstance(value, str) else ""
        if name:
            found[entry_id] = name
    return found


def _tags(entries, tags):
    """{entry id: [names]} with only these tags."""
    found = defaultdict(list)
    pairs = InventoryEntry.tags.through.objects.filter(inventoryentry__in=entries, tag__in=tags)
    for entry_id, name in pairs.order_by("tag__name").values_list("inventoryentry", "tag__name"):
        found[entry_id].append(name)
    return found


def all_values(inventory_id, entries):
    """The same as released_values(), but everything there is. For members only."""
    categories = dict(ArticleCategory.objects.filter(inventory=inventory_id).values_list("pk", "name"))
    return manufacturers_of(entries), categories, _tags(entries, Tag.objects.filter(inventory=inventory_id))


def _places(inventory_id):
    """{id: (id of the parent, type, name)} of all entries of the inventory, to walk up from one without more queries."""
    values = InventoryEntry.objects.filter(inventory_id=inventory_id).values_list("pk", "parent_id", "type", "name")
    return {pk: (parent_id, entry_type, name) for pk, parent_id, entry_type, name in values}


def _areas_above(parent_id, places):
    """The ids of the areas that hold the entry with this parent, the nearest one first."""
    seen = set()
    while parent_id in places and parent_id not in seen:
        seen.add(parent_id)
        above, entry_type, _ = places[parent_id]
        if entry_type == "area":
            yield parent_id
        parent_id = above


def _tree_order(parents, places):
    """The ids of {id: id of the parent or None}: parents before their children, siblings by name."""
    children = defaultdict(list)
    for pk, parent_id in parents.items():
        children[parent_id].append(pk)

    def below(parent_id):
        for pk in sorted(children[parent_id], key=lambda pk: (places[pk][2].casefold(), str(pk))):
            yield pk
            yield from below(pk)

    return below(None)


def _public_area_id(pk):
    # Not the uuid of the area, which is nothing for visitors. The same on every page and with every new link.
    return salted_hmac("modules.public_filters.area", str(pk)).hexdigest()[:16]


def released_areas(settings, entries):
    """The areas visitors may know, and which one each entry is in: ([{id, name, parent}], {entry id: area id}).

    settings has the fields of PublicFilters. entries is a queryset with exactly the entries on the page: only released
    areas with one of them below are named. An entry is in the nearest released area above it, and the parent of an
    area is the nearest released one above that. Areas that aren't released are skipped, and nothing is said of them.
    """
    released = set(
        settings.public_areas.filter(inventory=settings.inventory_id, type="area").values_list("pk", flat=True)
    )
    if not released:
        return [], {}
    places = _places(settings.inventory_id)
    parents, rooms = {}, {}
    for entry_id, parent_id in entries.order_by().values_list("pk", "parent_id"):
        above = [pk for pk in _areas_above(parent_id, places) if pk in released]
        if above:
            rooms[entry_id] = _public_area_id(above[0])
            parents.update(zip(above, [*above[1:], None], strict=True))
    areas = [
        {
            "id": _public_area_id(pk),
            "name": places[pk][2],
            "parent": _public_area_id(parents[pk]) if parents[pk] else None,
        }
        for pk in _tree_order(parents, places)
    ]
    return areas, rooms


def _area_choices(inventory_id, entries):
    """All areas of the inventory as a tree, each with the number of the entries anywhere below it."""
    places = _places(inventory_id)
    counts = Counter()
    for parent_id in InventoryEntry.objects.filter(pk__in=entries).values_list("parent_id", flat=True):
        counts.update(_areas_above(parent_id, places))
    parents = {
        pk: next(_areas_above(parent_id, places), None)
        for pk, (parent_id, entry_type, _) in places.items() if entry_type == "area"
    }
    return [
        {"uuid": pk, "name": places[pk][2], "parent": parents[pk], "count": counts[pk]}
        for pk in _tree_order(parents, places)
    ]


def released_values(settings, entries):
    """What visitors may know: ({entry id: manufacturer}, {category id: name}, {entry id: [names of tags]}).

    settings has the fields of PublicFilters. entries is a queryset with at least the entries on the page.
    """
    tags = _tags(entries, settings.public_tags.filter(inventory=settings.inventory_id))
    categories = dict(settings.public_categories.filter(inventory=settings.inventory_id).values_list("pk", "name"))
    return manufacturers_of(entries) if settings.show_manufacturer else {}, categories, tags


def filter_choices(inventory_id, entries):
    """What the owner can release, with the number of entries on the page that have it. entries is a queryset."""
    entries = entries.order_by().values("pk")
    return {
        "manufacturers": len(set(map(str.casefold, manufacturers_of(entries).values()))),
        "categories": list(
            ArticleCategory.objects.filter(inventory=inventory_id)
            .annotate(count=Count("inventoryentry", filter=Q(inventoryentry__in=entries))).order_by("name")
            .values("uuid", "name", "count")
        ),
        "tags": list(
            Tag.objects.filter(inventory=inventory_id)
            .annotate(count=Count("entries", filter=Q(entries__in=entries))).order_by("name")
            .values("uuid", "name", "count")
        ),
        "areas": _area_choices(inventory_id, entries),
    }

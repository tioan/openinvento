"""Shared by modules with a public page that visitors can filter: by manufacturer, category and tags of the articles.

Names can be internal, so there are none until the owner of the page releases them: the manufacturers together, each
category and each tag on its own.
"""

from collections import defaultdict

from django.db import models
from django.db.models import Count, F, Q
from rest_framework import serializers

from inventory.models import ArticleCategory, ArticleFieldValue, InventoryEntry, Tag

# The key of the default field in inventory/category_defaults.py.
MANUFACTURER_FIELD = "manufacturer"


class PublicFilters(models.Model):
    """What the owner released, for a model with the field inventory. All of it is public, so nothing is at first."""

    show_manufacturer = models.BooleanField(default=False)
    public_categories = models.ManyToManyField("inventory.ArticleCategory", blank=True, related_name="+")
    public_tags = models.ManyToManyField("inventory.Tag", blank=True, related_name="+")

    class Meta:
        abstract = True


class PublicFiltersValidationMixin:
    """For the serializer in which the owner changes the fields of PublicFilters."""

    def _of_inventory(self, components):
        if any(component.inventory_id != self.instance.inventory_id for component in components):
            raise serializers.ValidationError("Choose only from the same inventory.")
        return components

    validate_public_categories = validate_public_tags = _of_inventory


def _manufacturers(entries):
    """{entry id: manufacturer} for the entries that have one. The field can be global or belong to the category."""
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
    return _manufacturers(entries), categories, _tags(entries, Tag.objects.filter(inventory=inventory_id))


def released_values(settings, entries):
    """What visitors may know: ({entry id: manufacturer}, {category id: name}, {entry id: [names of tags]}).

    settings has the fields of PublicFilters. entries is a queryset with at least the entries on the page.
    """
    tags = _tags(entries, settings.public_tags.filter(inventory=settings.inventory_id))
    categories = dict(settings.public_categories.filter(inventory=settings.inventory_id).values_list("pk", "name"))
    return _manufacturers(entries) if settings.show_manufacturer else {}, categories, tags


def filter_choices(inventory_id, entries):
    """What the owner can release, with the number of entries on the page that have it. entries is a queryset."""
    entries = entries.order_by().values("pk")
    return {
        "manufacturers": len(set(map(str.casefold, _manufacturers(entries).values()))),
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
    }

"""What visitors can filter the sales page by: manufacturer, category and tags of the articles.

Names can be internal, so there are none until the owner of the page releases them: the manufacturers together, each
category and each tag on its own.
"""

from collections import defaultdict

from django.db.models import Count, F, Q

from inventory.models import ArticleCategory, ArticleFieldValue, InventoryEntry, Tag

from .models import Offer

# The key of the default field in inventory/category_defaults.py.
MANUFACTURER_FIELD = "manufacturer"


def _manufacturers(inventory_id):
    """{entry id: manufacturer} for the entries that have one. The field can be global or belong to the category."""
    values = ArticleFieldValue.objects.filter(
        Q(field__category=None) | Q(field__category=F("entry__category")),
        entry__inventory=inventory_id, entry__offer__ended_at=None, entry__offer__isnull=False, field__key=MANUFACTURER_FIELD,
    ).order_by(F("field__category").asc(nulls_first=True))
    found = {}
    for entry_id, value in values.values_list("entry", "value"):
        # The field may have been changed to another type.
        name = " ".join(value.split()) if isinstance(value, str) else ""
        if name:
            found[entry_id] = name
    return found


def released_values(sales):
    """What visitors may know: ({entry id: manufacturer}, {category id: name}, {entry id: [names of tags]})."""
    tags = defaultdict(list)
    pairs = InventoryEntry.tags.through.objects.filter(
        inventoryentry__inventory=sales.inventory_id, tag__in=sales.public_tags.filter(inventory=sales.inventory_id),
    )
    for entry_id, name in pairs.order_by("tag__name").values_list("inventoryentry", "tag__name"):
        tags[entry_id].append(name)
    categories = dict(sales.public_categories.filter(inventory=sales.inventory_id).values_list("pk", "name"))
    return _manufacturers(sales.inventory_id) if sales.show_manufacturer else {}, categories, tags


def filter_choices(inventory_id):
    """What the owner can release, with the number of articles that are for sale."""
    for_sale = Offer.objects.current().filter(inventory=inventory_id, ended_at=None).values("pk")
    return {
        "manufacturers": len(set(map(str.casefold, _manufacturers(inventory_id).values()))),
        "categories": list(
            ArticleCategory.objects.filter(inventory=inventory_id)
            .annotate(offers=Count("inventoryentry", filter=Q(inventoryentry__in=for_sale))).order_by("name")
            .values("uuid", "name", "offers")
        ),
        "tags": list(
            Tag.objects.filter(inventory=inventory_id)
            .annotate(offers=Count("entries", filter=Q(entries__in=for_sale))).order_by("name")
            .values("uuid", "name", "offers")
        ),
    }

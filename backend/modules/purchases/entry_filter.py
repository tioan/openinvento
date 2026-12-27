from django.db.models import F

from inventory.lifecycle import not_deleted
from inventory.models import InventoryEntry
from modules.entry_filters import EntryFilter

from .access import Level, level_of
from .models import PurchaseLine, PurchaseSettings


def _visible(user, inventories):
    """The inventories whose purchases the user may see."""
    found = PurchaseSettings.objects.filter(inventory__in=inventories).select_related("owner")
    return [settings.inventory_id for settings in found if level_of(user, settings) >= Level.SEE]


def _choices(user, inventories):
    # Others don't learn from the filter whether something was recorded.
    return [("recorded", "Recorded"), ("missing", "Not recorded")] if _visible(user, inventories) else []


def _find(user, inventories, value):
    visible = _visible(user, inventories)
    lines = PurchaseLine.objects.filter(
        not_deleted("entry__"), entry__inventory__in=visible, purchase__inventory=F("entry__inventory"), purchase__cancelled_at=None,
    )
    recorded = set(lines.values_list("entry", flat=True))
    if value == "recorded":
        return recorded
    articles = InventoryEntry.with_archived.filter(inventory__in=visible, type="article")
    return set(articles.values_list("pk", flat=True)) - recorded


purchase_filter = EntryFilter(name="purchase", choices=_choices, find=_find)

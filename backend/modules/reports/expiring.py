"""Dates that are about to come, such as a best before date: the ones that remind the members on their day."""

from datetime import timedelta

from django.utils import timezone

from inventory.models import InventoryEntry
from inventory.search import visible_field_values

DAYS = 30


def expiring_values(inventory):
    """[(date, id of the entry, key, label)] of the fields with a reminder for today or the next 30 days, by date."""
    first = timezone.localdate()
    last = first + timedelta(days=DAYS)
    values = visible_field_values(InventoryEntry.objects.filter(inventory=inventory)).filter(
        field__field_type="date", notify_on_date=True,
    ).order_by("entry__name", "field__label", "pk").values_list("value", "entry", "field__key", "field__label")
    # As texts, YYYY-MM-DD has the order of the dates.
    return sorted(
        (row for row in values if isinstance(row[0], str) and first.isoformat() <= row[0] <= last.isoformat()),
        key=lambda row: row[0],
    )

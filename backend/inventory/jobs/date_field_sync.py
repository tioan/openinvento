from django.utils import timezone

from account_auth.services import inventory_recipients, notify_users
from inventory.lifecycle import visible
from inventory.models import ArticleFieldValue

ENTRY_PAGES = {"area": "areas", "shelf": "shelves", "box": "boxes", "article": "articles"}


def sync_date_field_notifications():
    """Create reminders for enabled date fields due today."""
    today = timezone.localdate().isoformat()
    field_values = ArticleFieldValue.objects.filter(
        visible("entry__"),
        field__field_type="date",
        notify_on_date=True,
        value=today,
    ).select_related("entry__inventory", "entry__category", "field")

    recipients = {}
    for field_value in field_values:
        entry = field_value.entry
        field = field_value.field
        if field.category_id not in (None, entry.category_id):
            continue
        if entry.inventory_id not in recipients:
            recipients[entry.inventory_id] = list(inventory_recipients(entry.inventory))

        notify_users(
            recipients[entry.inventory_id],
            kind="date_reminder",
            title=f"Date reminder: {field.label}",
            message=f"{entry.inventory.name}: {entry.name} - {today}",
            link=f"/app/{ENTRY_PAGES[entry.type]}/{entry.uuid}",
            metadata={
                "article_name": entry.name,
                "inventory_name": entry.inventory.name,
                "inventory_uuid": str(entry.inventory_id),
                "field_key": field.key,
                "field_label": field.label,
                "date": today,
            },
            source_key=f"date-field:article:{entry.uuid}:field:{field.uuid}:{today}",
            inventory=entry.inventory,
            entry=entry,
        )

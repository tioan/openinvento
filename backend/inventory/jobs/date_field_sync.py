from django.utils import timezone

from account_auth.services import inventory_recipients, notify_users
from inventory.models import ArticleFieldValue


def sync_date_field_notifications():
    """Create reminders for enabled article date fields due today."""
    today = timezone.localdate().isoformat()
    field_values = ArticleFieldValue.objects.filter(
        field__field_type="date",
        notify_on_date=True,
        value=today,
    ).select_related("entry__inventory", "entry__category", "field")

    recipients = {}
    for field_value in field_values:
        article = field_value.entry
        field = field_value.field
        if field.category_id not in (None, article.category_id):
            continue
        if article.inventory_id not in recipients:
            recipients[article.inventory_id] = list(inventory_recipients(article.inventory))

        notify_users(
            recipients[article.inventory_id],
            kind="date_reminder",
            title=f"Date reminder: {field.label}",
            message=f"{article.inventory.name}: {article.name} - {today}",
            link=f"/app/articles/{article.uuid}",
            metadata={
                "article_name": article.name,
                "inventory_name": article.inventory.name,
                "inventory_uuid": str(article.inventory_id),
                "field_key": field.key,
                "field_label": field.label,
                "date": today,
            },
            source_key=f"date-field:article:{article.uuid}:field:{field.uuid}:{today}",
            inventory=article.inventory,
            entry=article,
        )

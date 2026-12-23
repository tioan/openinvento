from account_auth.models import Notification
from account_auth.services import inventory_recipients, notify_users
from inventory.models import InventoryEntry
from inventory.stock import is_low_stock, minimum_quantity

SOURCE_PREFIX = "low-stock:article:"
_DELETE_CHUNK = 500


def sync_low_stock_notifications():
    """Notify about every article whose stock is low, and remove the notifications that no longer apply."""
    articles = InventoryEntry.objects.filter(
        type="article",
        stock_tracking=True,
    ).select_related("inventory").prefetch_related("field_values__field")

    recipients = {}
    active = set()
    for article in articles:
        if not is_low_stock(article):
            continue
        minimum = minimum_quantity(article)
        if article.inventory_id not in recipients:
            recipients[article.inventory_id] = list(inventory_recipients(article.inventory))
        users = recipients[article.inventory_id]

        source_key = f"{SOURCE_PREFIX}{article.uuid}"
        active.update((user.pk, source_key) for user in users)
        notify_users(
            users,
            kind="low_stock",
            title=f"Low stock: {article.name}",
            message=f"{article.inventory.name}: {article.quantity} left (minimum {minimum})",
            link=f"/app/articles/{article.uuid}",
            metadata={
                "article_name": article.name,
                "inventory_name": article.inventory.name,
                "inventory_uuid": str(article.inventory_id),
                "quantity": article.quantity,
                "minimum_quantity": minimum,
            },
            source_key=source_key,
            inventory=article.inventory,
            entry=article,
        )

    existing = Notification.objects.filter(
        kind="low_stock", source_key__startswith=SOURCE_PREFIX,
    ).values_list("pk", "user_id", "source_key")
    stale = [pk for pk, user_id, source_key in existing if (user_id, source_key) not in active]
    for start in range(0, len(stale), _DELETE_CHUNK):
        Notification.objects.filter(pk__in=stale[start:start + _DELETE_CHUNK]).delete()

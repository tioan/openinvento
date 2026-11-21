"""Mark the displays that show an entry as stale when the entry changes.

Nothing here touches the network: the worker (``sync.py``) does the pushing. A display
shows its entry, and, with the contents layout, the entry's direct children, so a
change to an entry marks the displays of the entry and of its parent.
"""

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from inventory.models import InventoryEntry

from .models import EpaperDisplay


@receiver(
    [post_save, post_delete],
    sender=InventoryEntry,
    dispatch_uid="epaper_displays_mark_stale",
)
def mark_displays_stale(sender, instance, **kwargs):
    entry_ids = {instance.pk}
    if instance.parent_id:
        entry_ids.add(instance.parent_id)
    transaction.on_commit(
        lambda: EpaperDisplay.objects.filter(entry_id__in=entry_ids).update(
            needs_refresh=True
        )
    )

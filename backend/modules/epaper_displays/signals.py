"""Mark the displays that show an entry as stale when the entry changes.

Nothing here touches the network: the worker (``sync.py``) does the pushing. A display
shows its entry, and, with the contents layout, the entry's direct children, so a
change to an entry marks the displays of the entry and of its parent. When an entry is
moved, the parent it left is marked too, which is why its old parent is read before saving.
"""

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from inventory.models import InventoryEntry

from .models import EpaperDisplay


@receiver(
    pre_save, sender=InventoryEntry, dispatch_uid="epaper_displays_remember_parent"
)
def remember_previous_parent(sender, instance, update_fields=None, **kwargs):
    """Note the parent an existing entry had, if this save can change it."""
    instance._epaper_previous_parent_id = None
    if instance._state.adding or (
        update_fields is not None and not {"parent", "parent_id"} & set(update_fields)
    ):
        return
    previous = list(
        InventoryEntry.objects.filter(pk=instance.pk).values_list(
            "parent_id", flat=True
        )[:1]
    )
    if previous and previous[0] != instance.parent_id:
        instance._epaper_previous_parent_id = previous[0]


@receiver(
    [post_save, post_delete],
    sender=InventoryEntry,
    dispatch_uid="epaper_displays_mark_stale",
)
def mark_displays_stale(sender, instance, **kwargs):
    entry_ids = {
        instance.pk,
        instance.parent_id,
        getattr(instance, "_epaper_previous_parent_id", None),
    }
    entry_ids.discard(None)
    transaction.on_commit(
        lambda: EpaperDisplay.objects.filter(entry_id__in=entry_ids).update(
            needs_refresh=True
        )
    )

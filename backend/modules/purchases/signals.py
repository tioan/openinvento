from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete
from django.dispatch import receiver

from account_auth.models import CustomUser

from .models import PurchaseAccess, Receipt


@receiver(post_delete, sender=Receipt)
def delete_receipt_file(sender, instance, **kwargs):
    """Also runs when the purchase or the inventory is deleted. The file only goes once that is certain."""
    if instance.file:
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name))


@receiver(m2m_changed, sender=CustomUser.inventories.through)
def forget_access_of_former_members(sender, instance, action, reverse, pk_set, **kwargs):
    """Whoever is added to the inventory again later starts without access."""
    if action == "pre_clear":
        access = PurchaseAccess.objects.all()
    elif action == "post_remove":
        access = (
            PurchaseAccess.objects.filter(user__in=pk_set) if reverse
            else PurchaseAccess.objects.filter(settings__in=pk_set)
        )
    else:
        return
    # reverse: inventory.users was changed, otherwise user.inventories.
    (access.filter(settings=instance.pk) if reverse else access.filter(user=instance)).delete()

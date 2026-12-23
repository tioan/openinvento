from django.db import transaction
from django.db.models import F
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete
from django.dispatch import receiver

from account_auth.models import CustomUser
from inventory.models import InventoryEntry, Piece

from .models import DisposedPiece, PurchaseAccess, PurchasedPiece, Receipt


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


def _remember_names(**pieces):
    """Purchases and disposals keep what their pieces are called, but only while the article is in their inventory.

    What somebody writes on a piece in another inventory is none of the members' business here.
    """
    here = F("piece__entry__inventory")
    known = [
        *PurchasedPiece.objects.filter(line__purchase__inventory=here, **pieces).select_related("piece"),
        *DisposedPiece.objects.filter(disposal__inventory=here, **pieces).select_related("piece"),
    ]
    for row in known:
        piece = row.piece
        if (row.serial_number, row.note) != (piece.serial_number, piece.note):
            row.serial_number, row.note = piece.serial_number, piece.note
            row.save(update_fields=("serial_number", "note"))


@receiver(post_save, sender=Piece)
def remember_changed_piece(sender, instance, created, raw, **kwargs):
    if not created and not raw:
        _remember_names(piece=instance)


@receiver(pre_delete, sender=Piece)
def remember_deleted_piece(sender, instance, **kwargs):
    """Also runs when the article is deleted."""
    _remember_names(piece=instance)


@receiver(post_save, sender=InventoryEntry)
def remember_pieces_that_came_back(sender, instance, created, raw, **kwargs):
    """The article may have been in another inventory, where its pieces were changed. Now they count here again."""
    if instance.type == "article" and not created and not raw:
        _remember_names(piece__entry=instance)

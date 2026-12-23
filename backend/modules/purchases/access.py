"""Who may do what with the purchases of an inventory.

Nobody sees anything until a member sets purchases up. That member becomes the owner and decides about the others.
"""

from dataclasses import dataclass
from enum import IntEnum

from account_auth.models import CustomUser
from account_auth.permissions import is_instance_admin

from .models import MemberAccess, PurchaseAccess, PurchaseSettings


class Level(IntEnum):
    """Each level includes the ones before it."""

    NONE = 0
    SEE = 1
    RECORD = 2
    OWNER = 3


_LEVELS = {MemberAccess.NONE: Level.NONE, MemberAccess.SEE: Level.SEE, MemberAccess.RECORD: Level.RECORD}


def settings_of(inventory):
    """The purchase settings of an inventory, or None until a member has set purchases up."""
    return PurchaseSettings.objects.filter(inventory=inventory).select_related("owner").first()


def is_member(user, inventory_id):
    return user.is_active and user.inventories.filter(pk=inventory_id).exists()


def has_owner(settings):
    """Whether the owner is still there. Without one, the data stays closed for everybody who couldn't see it."""
    return settings.owner is not None and is_member(settings.owner, settings.inventory_id)


def level_of(user, settings):
    """What the user may do. Only members of the inventory have a level."""
    if settings is None or not is_member(user, settings.inventory_id):
        return Level.NONE
    if settings.owner_id == user.pk:
        return Level.OWNER
    own = PurchaseAccess.objects.filter(settings=settings, user=user).first()
    own_level = Level.NONE if own is None else Level.RECORD if own.can_record else Level.SEE
    return max(own_level, _LEVELS[settings.all_members])


def can_take_over(user, settings):
    """A member who may record becomes the owner if there is none. Others can't: it would show them the prices."""
    return settings is not None and level_of(user, settings) == Level.RECORD and not has_owner(settings)


def can_name_owner(user, settings):
    """An instance administrator names a new owner if there is none and nobody is left who can take over."""
    if settings is None or not is_instance_admin(user) or has_owner(settings):
        return False
    members = CustomUser.objects.filter(inventories=settings.inventory_id, is_active=True)
    if settings.all_members == MemberAccess.RECORD:
        return not members.exists()
    return not PurchaseAccess.objects.filter(settings=settings, can_record=True, user__in=members).exists()


@dataclass(frozen=True)
class MemberRow:
    user: CustomUser
    access: str


def member_rows(settings):
    """All members but the owner, with what the owner allowed each of them."""
    chosen = {
        access.user_id: MemberAccess.RECORD if access.can_record else MemberAccess.SEE
        for access in settings.access.all()
    }
    members = CustomUser.objects.filter(inventories=settings.inventory_id).exclude(pk=settings.owner_id)
    return [
        MemberRow(member, chosen.get(member.pk, MemberAccess.NONE)) for member in members.order_by("name", "username")
    ]

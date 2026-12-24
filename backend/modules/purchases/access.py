"""Who may do what with the purchases of an inventory.

Nobody sees anything until an Admin sets purchases up. They become the owner and decide about the others. The role in the
inventory sets the limit: whoever may not edit there can see purchases at most, whatever the owner chose.
"""

from dataclasses import dataclass
from enum import IntEnum

from account_auth.models import CustomUser
from account_auth.permissions import is_instance_admin
from account_auth.roles import may, members_who_may
from modules.member_things import MemberThing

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


def has_owner(settings):
    """Whether the owner is still there and may edit in the inventory.

    Without one, the data stays closed for everybody who couldn't see it.
    """
    owner = settings.owner
    return owner is not None and owner.is_active and may(owner, settings.inventory_id, "edit")


def level_of(user, settings):
    """What the user may do. Only members of the inventory have a level."""
    if settings is None or not user.is_active or not may(user, settings.inventory_id, "read"):
        return Level.NONE
    may_edit = may(user, settings.inventory_id, "edit")
    if settings.owner_id == user.pk and may_edit:
        return Level.OWNER
    own = PurchaseAccess.objects.filter(settings=settings, user=user).first()
    own_level = Level.NONE if own is None else Level.RECORD if own.can_record else Level.SEE
    return min(max(own_level, _LEVELS[settings.all_members]), Level.RECORD if may_edit else Level.SEE)


def can_take_over(user, settings):
    """A member who may record becomes the owner if there is none. Others can't: it would show them the prices."""
    return settings is not None and level_of(user, settings) == Level.RECORD and not has_owner(settings)


def can_name_owner(user, settings):
    """An instance administrator names a new owner if there is none and nobody is left who can take over."""
    if settings is None or not is_instance_admin(user) or has_owner(settings):
        return False
    members = members_who_may("edit", settings.inventory_id).filter(is_active=True)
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
    members = members_who_may("read", settings.inventory_id).exclude(pk=settings.owner_id)
    return [
        MemberRow(member, chosen.get(member.pk, MemberAccess.NONE)) for member in members.order_by("name", "username")
    ]


def owned_things(inventory_id):
    """The purchases with their owner, see modules/member_things.py."""
    settings = settings_of(inventory_id)
    return [MemberThing(settings.owner_id)] if settings and has_owner(settings) else []

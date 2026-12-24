"""Roles of the members of an inventory. The only place that knows what a role may do.

A member has one of four roles in a fixed order: Viewer < Borrower < Editor < Admin. Everything else asks for an
action, never for a role: ``read`` < ``borrow`` < ``edit`` < ``admin``, one for each role. The special actions stand for
one thing each that isn't simply one of these.

Somebody who isn't a member gets a 404, so nobody learns which inventories there are. A member whose role isn't enough
gets a 403 with the code ``role_insufficient``. An instance administrator has no role from that.
"""

from contextvars import ContextVar

from django.db.models import Exists, OuterRef
from django.http import Http404

from inventory.models import Inventory
from openinvento.api_errors import ApiError, api_error

from .models import CustomUser, InventoryRole, Membership

ROLE_NAMES = {role: role.name.lower() for role in InventoryRole}

# The role each action needs.
ACTIONS = {
    "read": InventoryRole.VIEWER,
    "borrow": InventoryRole.BORROWER,
    "edit": InventoryRole.EDITOR,
    "admin": InventoryRole.ADMIN,
}
SPECIAL_ACTIONS = {
    # Entries, also out of the inventory by moving them into another one.
    "delete": InventoryRole.ADMIN,
    # Pieces out of the stock of an article.
    "take_stock": InventoryRole.EDITOR,
    # Who changed an entry, and the same for all entries of the inventory.
    "history": InventoryRole.EDITOR,
    "inventory_history": InventoryRole.ADMIN,
    # Showing something to people without an account.
    "publish": InventoryRole.EDITOR,
}


# The highest role that was asked for in this request, to find views that forget it (see role_views.py).
_asked = ContextVar("asked_role", default=0)


def _needed_role(action):
    needed = ACTIONS.get(action) or SPECIAL_ACTIONS.get(action)
    if needed is None:
        raise ValueError(f"Unknown action {action!r}.")
    return needed


def forget_asked():
    _asked.set(0)


def note_asked(action):
    _asked.set(max(_asked.get(), _needed_role(action)))


def was_asked(action):
    """Whether this request asked for the role that the action needs. Reading only gets what a member may see."""
    return action == "read" or _asked.get() >= _needed_role(action)


def memberships_for(action):
    """The memberships whose role allows this."""
    return Membership.objects.filter(role__gte=_needed_role(action))


def inventories_for(user, action="read"):
    """The inventories in which the user may do this."""
    note_asked(action)
    memberships = memberships_for(action).filter(customuser=user)
    return Inventory.objects.filter(pk__in=memberships.values("inventory"))


def get_role(user, inventory):
    """The role of the user in the inventory, or None if they are no member."""
    role = Membership.objects.filter(customuser=user, inventory=inventory).values_list("role", flat=True).first()
    return None if role is None else InventoryRole(role)


def may(user, inventory, action):
    needed = _needed_role(action)
    role = get_role(user, inventory)
    return role is not None and role >= needed


def require(user, inventory, action):
    """Refuse the request unless the user may do this in the inventory. Returns their role."""
    needed = _needed_role(action)
    note_asked(action)
    role = get_role(user, inventory)
    if role is None:
        raise Http404
    if role < needed:
        raise api_error(
            ApiError.ROLE_INSUFFICIENT, params={"role": ROLE_NAMES[role], "required": ROLE_NAMES[needed]},
        )
    return role


def members_who_may(action, inventory):
    """The members who may do this, for example to notify them."""
    # One filter() for both, so that they mean the same membership.
    return CustomUser.objects.filter(memberships__inventory=inventory, memberships__role__gte=_needed_role(action))


def user_may(action, *, user="user", inventory="inventory"):
    """A condition for a query: the user a row names may do this in the inventory it names."""
    return Exists(memberships_for(action).filter(customuser=OuterRef(user), inventory=OuterRef(inventory)))


def access_of(user):
    """Role and allowed actions of the user in each of their inventories, for the frontend: {inventory pk: {...}}."""
    levels = {**ACTIONS, **SPECIAL_ACTIONS}
    return {
        inventory: {
            "role": ROLE_NAMES[InventoryRole(role)],
            "actions": [action for action, needed in levels.items() if role >= needed],
        }
        for inventory, role in Membership.objects.filter(customuser=user).values_list("inventory", "role")
    }


def add_member(inventory, user, role):
    """Make the user a member. Somebody who is one already keeps their role."""
    inventory.users.add(user, through_defaults={"role": role})


def remove_member(inventory, user):
    """Through the relation and not on the rows, because modules are asked first (m2m_changed)."""
    inventory.users.remove(user)

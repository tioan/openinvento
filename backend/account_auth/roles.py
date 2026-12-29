"""Roles of the members of an inventory. The only place that knows what a role may do.

A member has one of four roles in a fixed order: Viewer < Borrower < Editor < Admin. Everything else asks for an
action, never for a role: ``read`` < ``borrow`` < ``edit`` < ``admin``, one for each role. The special actions stand for
one thing each, and each inventory can change with a switch who may do it (InventoryRoleSettings).

Somebody who isn't a member gets a 404, so nobody learns which inventories there are. A member whose role isn't enough
gets a 403 with the code ``role_insufficient``. An instance administrator has no role from that.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.http import Http404

from inventory.models import Inventory
from openinvento.api_errors import ApiError, api_error

from .models import CustomUser, InventoryRole, Membership

ROLE_NAMES = {role: role.name.lower() for role in InventoryRole}
ROLES_BY_NAME = {name: role for role, name in ROLE_NAMES.items()}

# The role each action needs.
ACTIONS = {
    "read": InventoryRole.VIEWER,
    "borrow": InventoryRole.BORROWER,
    "edit": InventoryRole.EDITOR,
    "admin": InventoryRole.ADMIN,
}


@dataclass(frozen=True)
class SpecialAction:
    """An action that an inventory can open or restrict with a switch of InventoryRoleSettings."""

    # The role it needs without a change, and while the switch is on.
    role: InventoryRole
    switch: str
    switched: InventoryRole


SPECIAL_ACTIONS = {
    # Entries, also out of the inventory by moving them into another one.
    "delete": SpecialAction(InventoryRole.ADMIN, "editors_delete", InventoryRole.EDITOR),
    # Pieces out of the stock of an article.
    "take_stock": SpecialAction(InventoryRole.EDITOR, "borrowers_take_stock", InventoryRole.BORROWER),
    # Who changed an entry, and the same for all entries of the inventory.
    "history": SpecialAction(InventoryRole.EDITOR, "everybody_sees_history", InventoryRole.VIEWER),
    "inventory_history": SpecialAction(InventoryRole.ADMIN, "everybody_sees_history", InventoryRole.VIEWER),
    # Showing something to people without an account.
    "publish": SpecialAction(InventoryRole.EDITOR, "only_admins_publish", InventoryRole.ADMIN),
}
SWITCHES = tuple(dict.fromkeys(special.switch for special in SPECIAL_ACTIONS.values()))
# Where a query for memberships finds a switch.
_SWITCH = "inventory__role_settings__"

# The actions that were asked for in this request, to stop views that forget it (see role_views.py). None outside of one.
_asked = ContextVar("asked_actions", default=None)


def _possible_roles(action):
    """The lowest and the highest role the action can need, depending on the inventory."""
    if action in ACTIONS:
        return ACTIONS[action], ACTIONS[action]
    if action not in SPECIAL_ACTIONS:
        raise ValueError(f"Unknown action {action!r}.")
    special = SPECIAL_ACTIONS[action]
    return min(special.role, special.switched), max(special.role, special.switched)


def _needed_role(action, switches):
    """The role the action needs in an inventory. switches says which are on there: {switch: bool or None}."""
    if action in ACTIONS:
        return ACTIONS[action]
    special = SPECIAL_ACTIONS[action]
    return special.switched if switches.get(special.switch) else special.role


@contextmanager
def collect_asked():
    """The set of the actions that are asked for in this block, which handles one request. It fills up meanwhile."""
    asked = set()
    token = _asked.set(asked)
    try:
        yield asked
    finally:
        _asked.reset(token)


def note_asked(action):
    _possible_roles(action)
    asked = _asked.get()
    if asked is not None:
        asked.add(action)


def was_asked(action, asked):
    """Whether one of the actions in asked is this one, or one that never needs less.

    Reading only gets what a member may see, so nothing has to be asked.
    """
    needed = _possible_roles(action)[1]
    return action == "read" or action in asked or any(_possible_roles(other)[0] >= needed for other in asked)


def memberships_for(action):
    """The memberships whose role allows this."""
    lowest, highest = _possible_roles(action)
    if lowest == highest:
        return Membership.objects.filter(role__gte=lowest)
    special = SPECIAL_ACTIONS[action]
    is_on = Q(**{f"{_SWITCH}{special.switch}": True})
    return Membership.objects.filter(
        Q(role__gte=highest) | (Q(role__gte=lowest) & (is_on if special.switched < special.role else ~is_on))
    )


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
    return memberships_for(action).filter(customuser=user, inventory=inventory).exists()


def require(user, inventory, action):
    """Refuse the request unless the user may do this in the inventory. Returns their role."""
    note_asked(action)
    memberships = Membership.objects.filter(customuser=user, inventory=inventory)
    found = memberships.values("role", *(f"{_SWITCH}{switch}" for switch in SWITCHES)).first()
    if found is None:
        raise Http404
    role, needed = InventoryRole(found["role"]), _needed_role(action, _switches_in(found))
    if role < needed:
        raise api_error(
            ApiError.ROLE_INSUFFICIENT, params={"role": ROLE_NAMES[role], "required": ROLE_NAMES[needed]},
        )
    return role


def _switches_in(row):
    """The switches in a row of values() of memberships. None where the inventory has never changed one."""
    return {switch: row[f"{_SWITCH}{switch}"] for switch in SWITCHES}


def members_who_may(action, inventory):
    """The members who may do this, for example to notify them."""
    return CustomUser.objects.filter(pk__in=memberships_for(action).filter(inventory=inventory).values("customuser"))


def user_may(action, *, user="user", inventory="inventory"):
    """A condition for a query: the user a row names may do this in the inventory it names."""
    return Exists(memberships_for(action).filter(customuser=OuterRef(user), inventory=OuterRef(inventory)))


def access_of(user):
    """Role and allowed actions of the user in each of their inventories, for the frontend: {inventory pk: {...}}."""
    rows = Membership.objects.filter(customuser=user).values(
        "inventory", "role", *(f"{_SWITCH}{switch}" for switch in SWITCHES),
    )
    return {
        row["inventory"]: {
            "role": ROLE_NAMES[InventoryRole(row["role"])],
            "actions": [
                action for action in (*ACTIONS, *SPECIAL_ACTIONS)
                if row["role"] >= _needed_role(action, _switches_in(row))
            ],
        }
        for row in rows
    }


@contextmanager
def locked_members(inventory):
    """No other request changes the members and their roles in between. Look up their roles inside of it."""
    with transaction.atomic():
        # The update changes nothing, it takes the write lock before the first read.
        Inventory.objects.filter(pk=inventory.pk).update(name=F("name"))
        yield


def active_admins(inventory):
    """Those who can still manage the inventory. An account that can't sign in is none."""
    return members_who_may("admin", inventory).filter(is_active=True)


def require_other_admin(inventory, user):
    """Refuse to take the last active Admin away as long as there are other members. Call it in locked_members()."""
    admins = active_admins(inventory)
    others = inventory.memberships.exclude(customuser=user)
    if others.exists() and admins.filter(pk=user.pk).exists() and not admins.exclude(pk=user.pk).exists():
        raise api_error(ApiError.LAST_INVENTORY_ADMIN)


def sso_members(inventory):
    """The pks of the members who log in through single sign-on."""
    return set(
        inventory.memberships.filter(customuser__oidc_identities__isnull=False).values_list("customuser", flat=True)
    )


def require_role_by_hand(inventory, user):
    """Refuse to change a role that the single sign-on groups would set back at the next login."""
    if inventory.oidc_sets_roles and user.oidc_identities.exists():
        raise api_error(ApiError.MANAGED_ROLE_FORBIDDEN)


def change_role(inventory, user, role):
    """Change the role of a member. Whoever calls it has checked that an Admin stays."""
    Membership.objects.filter(inventory=inventory, customuser=user).update(role=role)


def add_member(inventory, user, role):
    """Make the user a member. Somebody who is one already keeps their role."""
    inventory.users.add(user, through_defaults={"role": role})


def remove_member(inventory, user):
    """Through the relation and not on the rows, because modules are asked first (m2m_changed)."""
    inventory.users.remove(user)

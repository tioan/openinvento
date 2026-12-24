"""How views ask for the role of the user (see roles.py).

A view with InventoryAccessMixin declares the action it needs in ``required_action``: one name for everything, or a
mapping from the action of a ViewSet or the HTTP method to a name, with ``"*"`` for all others. Without a declaration it
needs ``admin``.

The declaration alone doesn't refuse anybody, because the inventory is only known once the view has found what the
request is about. So the view calls get_inventory() or require_role(), and gets a mistake reported if it forgets that.
"""

import logging

from django.conf import settings
from django.shortcuts import get_object_or_404

from inventory.models import Inventory

from . import roles

logger = logging.getLogger(__name__)

READ_BORROW = {"GET": "read", "*": "borrow"}
READ_EDIT = {"GET": "read", "*": "edit"}
READ_ADMIN = {"GET": "read", "*": "admin"}


def declared_action(view, method, viewset_action=None):
    """What a request needs on ``view``, which can be a class."""
    declared = getattr(view, "required_action", None)
    if isinstance(declared, dict):
        if method == "OPTIONS":
            return "read"
        method = "GET" if method == "HEAD" else method
        declared = declared.get(viewset_action) or declared.get(method) or declared.get("*")
    return declared or "admin"


def publishing_action(data, not_public=()):
    """What changing the settings of a public page needs. Only switching things off is no publishing.

    not_public names the settings that visitors never notice.
    """
    switches_off = isinstance(data, dict) and all(
        value in (False, "none", []) for name, value in data.items() if name not in not_public
    )
    return "edit" if switches_off else "publish"


class InventoryAccessMixin:
    """Lets a view reach the inventories of the user as far as their role allows it."""

    required_action = None

    def initial(self, request, *args, **kwargs):
        roles.forget_asked()
        super().initial(request, *args, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        if response.status_code < 400 and not roles.was_asked(self.needed_action()):
            message = f"{type(self).__name__} answered {request.method} without asking for the role ({self.needed_action()})."
            if settings.ROLES_STRICT:
                raise AssertionError(message)
            logger.error(message)
        return response

    def needed_action(self):
        return declared_action(self, self.request.method, getattr(self, "action", None))

    def get_accessible_inventories(self, action="read"):
        """The inventories where the user may do this. To change something, call require_role() as well."""
        return roles.inventories_for(self.request.user, action)

    def require_role(self, found, action=None):
        """Refuse the request unless the user may do this with an inventory or something in one. Returns it.

        Without an action, it is the one the view declares.
        """
        inventory = found if isinstance(found, Inventory) else found.inventory
        roles.require(self.request.user, inventory, action or self.needed_action())
        return found

    def get_inventory(self, request, inventory_uuid, action=None):
        return self.require_role(get_object_or_404(self.get_accessible_inventories(), uuid=inventory_uuid), action)

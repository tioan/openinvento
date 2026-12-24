from rest_framework import permissions

from account_auth import roles
from account_auth.role_views import declared_action

from .models import Inventory


class IsInventoryMember(permissions.BasePermission):
    """Members only, and with an object only those whose role allows what the view declares (see role_views.py)."""

    message = "You do not have access to this inventory."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        inventory = obj if isinstance(obj, Inventory) else getattr(obj, "inventory", None)
        if inventory is None:
            return False

        roles.require(request.user, inventory, declared_action(view, request.method, getattr(view, "action", None)))
        return True

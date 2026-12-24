"""What the roles of an inventory may do there, and inventories that nobody manages any more."""

from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.models import CustomUser, InventoryRole, InventoryRoleSettings
from account_auth.permissions import IsInstanceAdmin
from account_auth.role_views import InventoryAccessMixin
from account_auth.roles import (
    ROLE_NAMES,
    ROLES_BY_NAME,
    active_admins,
    change_role,
    locked_members,
    members_who_may,
    memberships_for,
    require_role_by_hand,
    sso_members,
)
from modules.member_things import public_things
from openinvento.api_errors import ApiError, api_error

from .models import Inventory
from .permissions import IsInventoryMember

# So many public things are named. The number of all is always there.
MAX_PUBLIC_THINGS = 50


class RoleField(serializers.ChoiceField):
    """A role by its name."""

    def __init__(self, roles=tuple(InventoryRole), **kwargs):
        super().__init__(choices=[ROLE_NAMES[role] for role in roles], **kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid_choice", input=data)
        return ROLES_BY_NAME[super().to_internal_value(data)]

    def to_representation(self, value):
        return ROLE_NAMES[InventoryRole(value)]


class RoleSerializer(serializers.Serializer):
    role = RoleField()


def requested_role(request):
    serializer = RoleSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data["role"]


class RoleSettingsSerializer(serializers.ModelSerializer):
    new_member_role = RoleField(InventoryRoleSettings.NEW_MEMBER_ROLES)

    class Meta:
        model = InventoryRoleSettings
        fields = ("editors_delete", "borrowers_take_stock", "everybody_sees_history", "only_admins_publish", "new_member_role")


class InventoryRoleSettingsView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """The switches of an inventory for its roles.

    "public" is what somebody who is no Admin made public: turning on only_admins_publish doesn't close it.
    """

    api_key_scope = "admin"
    required_action = "admin"
    permission_classes = (IsAuthenticated, IsInventoryMember)

    def get(self, request, inventory_uuid):
        return self.answer(InventoryRoleSettings.of(self.get_inventory(request, inventory_uuid)))

    def patch(self, request, inventory_uuid):
        settings = InventoryRoleSettings.of(self.get_inventory(request, inventory_uuid))
        serializer = RoleSettingsSerializer(settings, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        # Only what the request names, so that two Admins don't undo each other's change.
        InventoryRoleSettings.objects.update_or_create(inventory=settings.inventory, defaults=serializer.validated_data)
        return self.answer(InventoryRoleSettings.of(settings.inventory))

    @staticmethod
    def answer(settings):
        admins = set(members_who_may("admin", settings.inventory).values_list("pk", flat=True))
        things = [(kind, thing) for kind, thing in public_things(settings.inventory.pk) if thing.user_id not in admins]
        names = CustomUser.objects.in_bulk({thing.user_id for _kind, thing in things if thing.user_id is not None})
        return Response({
            **RoleSettingsSerializer(settings).data,
            "public_count": len(things),
            "public": [
                {
                    "kind": kind, "name": thing.name, "path": thing.path,
                    "owner": (names[thing.user_id].name or names[thing.user_id].username) if thing.user_id else None,
                }
                for kind, thing in things[:MAX_PUBLIC_THINGS]
            ],
        })


class NewAdminSerializer(serializers.Serializer):
    user = serializers.UUIDField()


class InventoriesWithoutAdminView(APIView):
    """Inventories whose last active Admin is gone, for instance administrators.

    That can't always be refused: an account can be deleted or deactivated, and single sign-on can take the role away. An
    instance administrator sees the name and the members of such an inventory, none of its entries.
    """

    permission_classes = (IsInstanceAdmin,)

    def get(self, request):
        active = memberships_for("read").filter(inventory=OuterRef("pk"), customuser__is_active=True)
        admins = memberships_for("admin").filter(inventory=OuterRef("pk"), customuser__is_active=True)
        inventories = Inventory.objects.filter(Exists(active), ~Exists(admins)).order_by("name", "uuid")
        return Response({"inventories": [self.describe(inventory) for inventory in inventories]})

    def post(self, request, inventory_uuid):
        """{"user": <uuid>} makes an active member Admin, if there is no other."""
        inventory = get_object_or_404(Inventory, pk=inventory_uuid)
        serializer = NewAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with locked_members(inventory):
            if active_admins(inventory).exists():
                raise api_error(ApiError.INVENTORY_HAS_ADMIN)
            user = get_object_or_404(
                members_who_may("read", inventory).filter(is_active=True), uuid=serializer.validated_data["user"],
            )
            require_role_by_hand(inventory, user)
            change_role(inventory, user, InventoryRole.ADMIN)
        return Response(self.describe(inventory))

    @staticmethod
    def describe(inventory):
        members = (
            inventory.memberships.filter(customuser__is_active=True).select_related("customuser")
            .order_by("customuser__name", "customuser__username")
        )
        fixed = sso_members(inventory) if inventory.oidc_sets_roles else set()
        return {
            "uuid": str(inventory.pk),
            "name": inventory.name,
            "members": [
                {
                    "uuid": str(member.customuser.uuid), "username": member.customuser.username,
                    "name": member.customuser.name, "role": ROLE_NAMES[member.role],
                    "role_from_group": member.customuser_id in fixed,
                }
                for member in members
            ],
        }

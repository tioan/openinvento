"""Assigning an owner to any collection of the instance, for instance administrators.

Meant for collections whose owner is gone or can't be reached. An administrator who isn't a member of the inventory
gets to know the name, inventory, owner and public state of a collection, but none of its entries.
"""

from collections import defaultdict

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.permissions import IsInstanceAdmin
from account_auth.profile_images import ProfileImages
from account_auth.roles import members_who_may, memberships_for
from inventory.models import Inventory
from openinvento.api_errors import ApiError, api_error

from .models import RESET_FOR_NEW_OWNER, Collection


def describe_user(user, images):
    return {"uuid": str(user.uuid), "username": user.username, "name": user.name, "image": images.address(user.pk)}


def describe_collection(collection, member_ids, images):
    """What an administrator sees. An owner who left or may no longer edit doesn't count."""
    has_owner = collection.owner_id in member_ids
    return {
        "uuid": str(collection.uuid),
        "name": collection.name,
        "inventory": str(collection.inventory_id),
        "owner": describe_user(collection.owner, images) if has_owner else None,
        "is_public": bool(has_owner and collection.is_public and collection.public_token),
    }


class NewOwnerSerializer(serializers.Serializer):
    owner = serializers.UUIDField()


class CollectionAdministrationView(APIView):
    """All collections, those without an owner first, and the inventories they are in with their members."""

    permission_classes = (IsInstanceAdmin,)

    def get(self, request):
        images = ProfileImages(request)
        inventories = Inventory.objects.filter(collections__isnull=False).distinct().order_by("name", "uuid")
        members = defaultdict(list)
        # Only those who can own a collection.
        for membership in memberships_for("edit").filter(inventory__in=inventories).select_related("customuser"):
            members[membership.inventory_id].append(membership.customuser)
        for found in members.values():
            found.sort(key=lambda user: (user.name or user.username).casefold())
        collections = [
            describe_collection(collection, {user.pk for user in members.get(collection.inventory_id, ())}, images)
            for collection in Collection.objects.select_related("owner").order_by("name", "uuid")
        ]
        return Response({
            "collections": sorted(collections, key=lambda collection: collection["owner"] is not None),
            "inventories": [
                {"uuid": str(inventory.pk), "name": inventory.name, "members": [describe_user(user, images) for user in members[inventory.pk]]}
                for inventory in inventories
            ],
        })


class CollectionOwnerView(APIView):
    """{"owner": <user uuid>} makes a member of the inventory the owner, and the collection private.

    The public link stays, so it works again when the new owner makes the collection public. As with taking over, visitors
    can't send loan requests, see offers or filter either until the new owner allows it.
    """

    permission_classes = (IsInstanceAdmin,)

    def post(self, request, uuid):
        collection = get_object_or_404(Collection, pk=uuid)
        serializer = NewOwnerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_owner = members_who_may("edit", collection.inventory).filter(uuid=serializer.validated_data["owner"]).first()
        if new_owner is None:
            raise api_error(ApiError.COLLECTION_OWNER_NOT_MEMBER)
        # Nothing to assign, so a public collection stays public.
        if new_owner.pk != collection.owner_id:
            with transaction.atomic():
                Collection.objects.filter(pk=collection.pk).update(
                    owner=new_owner, is_public=False, updated_at=timezone.now(), **RESET_FOR_NEW_OWNER,
                )
                collection.public_categories.clear()
                collection.public_tags.clear()
            collection = get_object_or_404(Collection.objects.select_related("owner"), pk=collection.pk)
        return Response(describe_collection(collection, {new_owner.pk}, ProfileImages(request)))

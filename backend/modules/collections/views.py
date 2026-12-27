import uuid

from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q
from django.http import FileResponse, Http404
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.models import CustomUser
from inventory.models import InventoryEntry
from inventory.params import validate_inventory_uuid_param
from modules import lending
from modules.public_links import TakeOverSerializer, TransferSerializer
from openinvento.api_errors import ApiError, api_error

from .kits import kit_contents
from .loan_requests import LoanRequestActions, open_request_count
from .models import COLLECTABLE_TYPES, Collection, CollectionEntry, CollectionKit
from .serializers import (
    CollectionDetailSerializer,
    CollectionSerializer,
    CoverSerializer,
    FilterSettingsSerializer,
    ViewSettingsSerializer,
    collection_permissions,
)


class EntryListSerializer(serializers.Serializer):
    entries = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=500)


class KitListSerializer(serializers.Serializer):
    kits = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=100)


class HiddenSerializer(serializers.Serializer):
    hidden = serializers.BooleanField()


def parse_uuid(value, field):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError({field: ["Must be a valid UUID."]}) from None


class CollectionViewSet(LoanRequestActions, StandardOrAPIKeyAuthMixin, viewsets.ModelViewSet):
    """Collections of the inventories the user is a member of.

    ?inventory=<uuid> lists the collections of one inventory. ?entry=<uuid> lists the collections of
    that entry's inventory, each with has_entry.
    """

    permission_classes = (IsAuthenticated,)
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    def get_serializer_class(self):
        return CollectionDetailSerializer if self.action != "list" else CollectionSerializer

    def get_queryset(self):
        user = self.request.user
        memberships = CustomUser.inventories.through.objects.filter(
            inventory_id=OuterRef("inventory_id"), customuser_id=OuterRef("owner_id"),
        )
        queryset = (
            Collection.objects.filter(inventory__in=user.inventories.all())
            .select_related("owner", "inventory")
            .annotate(
                owner_is_member=Exists(memberships),
                entry_count=Count("items", filter=Q(items__entry__inventory_id=F("inventory_id")), distinct=True),
                open_requests=open_request_count(),
                open_requests_for_members=open_request_count(members_told=True),
            )
            # Meta.ordering doesn't apply to queries with an aggregate.
            .order_by("name", "uuid")
        )
        if self.action != "list":
            return queryset

        inventory_uuid = validate_inventory_uuid_param(self.request.query_params.get("inventory"))
        if inventory_uuid:
            queryset = queryset.filter(inventory_id=inventory_uuid)
        entry_param = self.request.query_params.get("entry")
        if entry_param:
            entry = InventoryEntry.objects.filter(
                pk=parse_uuid(entry_param, "entry"), inventory__in=user.inventories.all(),
            ).first()
            if entry is None:
                return queryset.none()
            queryset = queryset.filter(inventory_id=entry.inventory_id).annotate(
                has_entry=Exists(CollectionEntry.objects.filter(collection=OuterRef("pk"), entry=entry)),
            )
        return queryset

    def check_can_edit(self, collection):
        if not collection_permissions(collection, self.request.user)["can_edit"]:
            raise api_error(ApiError.COLLECTION_READ_ONLY)

    def check_is_owner(self, collection):
        if not collection_permissions(collection, self.request.user)["is_owner"]:
            raise api_error(ApiError.COLLECTION_OWNER_ONLY)

    def respond_with(self, collection, status_code=status.HTTP_200_OK):
        collection = self.get_queryset().get(pk=collection.pk)
        return Response(CollectionDetailSerializer(collection, context=self.get_serializer_context()).data, status=status_code)

    def create(self, request, *args, **kwargs):
        serializer = CollectionSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        collection = serializer.save(owner=request.user)
        return self.respond_with(collection, status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        collection = self.get_object()
        self.check_can_edit(collection)
        serializer = CollectionSerializer(
            collection, data=request.data, partial=kwargs.get("partial", False), context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        new_mode = serializer.validated_data.get("edit_mode", collection.edit_mode)
        if new_mode != collection.edit_mode:
            self.check_is_owner(collection)
        serializer.save()
        return self.respond_with(collection)

    def perform_destroy(self, collection):
        self.check_is_owner(collection)
        cover = collection.cover
        collection.delete()
        if cover:
            cover.delete(save=False)

    @action(detail=True, methods=("post",))
    def entries(self, request, pk=None):
        """Adds the entries in {"entries": [<uuid>, ...]}; entries already in the collection stay as they are."""
        collection = self.get_object()
        self.check_can_edit(collection)
        serializer = EntryListSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        wanted = set(serializer.validated_data["entries"])
        found = list(InventoryEntry.objects.filter(pk__in=wanted, inventory__in=request.user.inventories.all()))
        if len(found) != len(wanted):
            raise api_error(ApiError.COLLECTION_ENTRY_NOT_FOUND)
        for entry in found:
            if entry.inventory_id != collection.inventory_id:
                raise api_error(ApiError.COLLECTION_ENTRY_WRONG_INVENTORY)
            if entry.type not in COLLECTABLE_TYPES:
                raise api_error(ApiError.COLLECTION_ENTRY_TYPE)
        CollectionEntry.objects.bulk_create(
            [CollectionEntry(collection=collection, entry=entry, added_by=request.user) for entry in found],
            ignore_conflicts=True,
        )
        collection.save(update_fields=("updated_at",))
        return self.respond_with(collection)

    @action(detail=True, methods=("delete",), url_path=r"entries/(?P<entry_uuid>[^/.]+)")
    def remove_entry(self, request, pk=None, entry_uuid=None):
        collection = self.get_object()
        self.check_can_edit(collection)
        deleted, _ = collection.items.filter(entry_id=parse_uuid(entry_uuid, "entry")).delete()
        if not deleted:
            raise NotFound()
        collection.save(update_fields=("updated_at",))
        return Response(status=status.HTTP_204_NO_CONTENT)

    @remove_entry.mapping.patch
    def update_entry(self, request, pk=None, entry_uuid=None):
        """Leaves an entry out of the public view, or shows it again: {"hidden": true}."""
        collection = self.get_object()
        self.check_is_owner(collection)
        serializer = HiddenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = collection.visible_items().filter(entry_id=parse_uuid(entry_uuid, "entry")).update(
            hidden=serializer.validated_data["hidden"],
        )
        if not updated:
            raise NotFound()
        return self.respond_with(collection)

    @action(detail=True, methods=("post",))
    def kits(self, request, pk=None):
        """Adds the kits in {"kits": [<id>, ...]}, like entries()."""
        collection = self.get_object()
        self.check_can_edit(collection)
        serializer = KitListSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        wanted = set(serializer.validated_data["kits"])
        found = lending.kits(pks=wanted, inventory=collection.inventory_id)
        if len(found) != len(wanted):
            raise api_error(ApiError.COLLECTION_KIT_NOT_FOUND)
        CollectionKit.objects.bulk_create(
            [CollectionKit(collection=collection, kit_id=kit.pk, added_by=request.user) for kit in found],
            ignore_conflicts=True,
        )
        collection.save(update_fields=("updated_at",))
        return self.respond_with(collection)

    @action(detail=True, methods=("get",), url_path="kits/candidates")
    def kit_candidates(self, request, pk=None):
        """The kits of the inventory that can be added. Empty while no enabled module lends."""
        kits = lending.kits(inventory=self.get_object().inventory_id)
        return Response([{"id": kit.pk, "name": kit.name, "items": kit_contents(kit)} for kit in kits])

    @action(detail=True, methods=("delete",), url_path=r"kits/(?P<kit_id>\d+)")
    def remove_kit(self, request, pk=None, kit_id=None):
        collection = self.get_object()
        self.check_can_edit(collection)
        deleted, _ = collection.kit_items.filter(kit_id=kit_id).delete()
        if not deleted:
            raise NotFound()
        collection.save(update_fields=("updated_at",))
        return Response(status=status.HTTP_204_NO_CONTENT)

    @remove_kit.mapping.patch
    def update_kit(self, request, pk=None, kit_id=None):
        """Leaves a kit out of the public view, or shows it again: {"hidden": true}."""
        collection = self.get_object()
        self.check_is_owner(collection)
        serializer = HiddenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not collection.kit_items.filter(kit_id=kit_id).update(hidden=serializer.validated_data["hidden"]):
            raise NotFound()
        return self.respond_with(collection)

    @action(detail=True, methods=("put", "delete"))
    def public(self, request, pk=None):
        """PUT makes the collection public, DELETE private again. The link stays the same."""
        collection = self.get_object()
        self.check_is_owner(collection)
        collection.set_public(request.method == "PUT")
        return self.respond_with(collection)

    @action(detail=True, methods=("post",), url_path="public/new-link")
    def new_public_link(self, request, pk=None):
        """Replaces the public link; the old one stops working at once."""
        collection = self.get_object()
        self.check_is_owner(collection)
        collection.replace_link()
        return self.respond_with(collection)

    @action(detail=True, methods=("patch",), url_path="public/filters")
    def filter_settings(self, request, pk=None):
        """What visitors can filter by. Its names are public, so only the owner releases them."""
        collection = self.get_object()
        self.check_is_owner(collection)
        serializer = FilterSettingsSerializer(collection, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return self.respond_with(collection)

    @action(detail=True, methods=("patch",), url_path="public/view")
    def view_settings(self, request, pk=None):
        """How the public page starts: {"start_view": "cards" or "table"}."""
        collection = self.get_object()
        self.check_is_owner(collection)
        serializer = ViewSettingsSerializer(collection, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return self.respond_with(collection)

    @action(detail=True, methods=("post",))
    def transfer(self, request, pk=None):
        """Passes the collection on to another member of its inventory: {"owner": <user uuid>}."""
        collection = self.get_object()
        self.check_is_owner(collection)
        serializer = TransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not collection.transfer_to(serializer.validated_data["owner"]):
            raise api_error(ApiError.COLLECTION_OWNER_NOT_MEMBER)
        return self.respond_with(collection)

    @action(detail=True, methods=("post",), url_path="take-over")
    def take_over(self, request, pk=None):
        """Makes the user the owner of a collection whose owner is gone, and the collection private.

        Visitors can't send loan requests, see offers or filter either until the new owner allows it. {"keep_link": true}
        keeps the public link for when the new owner makes the collection public again. Otherwise the next one is new.
        """
        collection = self.get_object()
        serializer = TakeOverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        keep_link = serializer.validated_data["keep_link"]
        reset = {"requests_enabled": False, "show_offers": False, "show_manufacturer": False}
        with transaction.atomic():
            if not collection.take_over(request.user, keep_link, **reset):
                raise api_error(ApiError.COLLECTION_HAS_OWNER)
            collection.public_categories.clear()
            collection.public_tags.clear()
            collection.public_areas.clear()
        return self.respond_with(collection)

    @action(detail=True, methods=("get", "put", "delete"))
    def cover(self, request, pk=None):
        collection = self.get_object()
        if request.method == "GET":
            if not collection.cover:
                raise Http404
            try:
                return FileResponse(collection.cover.open("rb"))
            except FileNotFoundError:
                raise Http404 from None

        self.check_can_edit(collection)
        old_cover = collection.cover.name if collection.cover else None
        if request.method == "PUT":
            serializer = CoverSerializer(collection, data=request.data)
            serializer.is_valid(raise_exception=True)
            serializer.save()
        else:
            collection.cover = None
            collection.save(update_fields=("cover", "updated_at"))
        if old_cover and old_cover != collection.cover.name:
            collection.cover.storage.delete(old_cover)
        return self.respond_with(collection)

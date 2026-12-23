import uuid

from django.db import transaction
from django.db.models import Exists, F, OuterRef
from django.http import FileResponse, Http404
from django.utils import timezone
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
from openinvento.api_errors import ApiError, api_error

from .models import (
    COLLECTABLE_TYPES,
    Collection,
    CollectionEntry,
    generate_public_token,
)
from .rules import apply_rule, drop_unmatched
from .serializers import (
    CollectionDetailSerializer,
    CollectionSerializer,
    CoverSerializer,
    collection_permissions,
    has_current_owner,
)
from .tree import MAX_LEVELS, CollectionTree


class EntryListSerializer(serializers.Serializer):
    entries = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=500)


class TransferSerializer(serializers.Serializer):
    owner = serializers.UUIDField()


class TakeOverSerializer(serializers.Serializer):
    keep_link = serializers.BooleanField(default=False)


class HiddenSerializer(serializers.Serializer):
    hidden = serializers.BooleanField()


def parse_uuid(value, field):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError({field: ["Must be a valid UUID."]}) from None


class CollectionViewSet(StandardOrAPIKeyAuthMixin, viewsets.ModelViewSet):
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
            .prefetch_related("rule_tags")
            .annotate(owner_is_member=Exists(memberships))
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
            rows = CollectionEntry.objects.current().filter(collection=OuterRef("pk"), entry=entry)
            queryset = queryset.filter(inventory_id=entry.inventory_id).annotate(
                has_entry=Exists(rows), has_entry_by_rule=Exists(rows.filter(manual=False)),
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

    def list(self, request, *args, **kwargs):
        collections = list(self.filter_queryset(self.get_queryset()))
        context = {
            **self.get_serializer_context(), "tree": CollectionTree({collection.inventory_id for collection in collections}),
        }
        return Response(CollectionSerializer(collections, many=True, context=context).data)

    def check_parent(self, parent, inventory_id, collection=None):
        """Refuse a parent that doesn't fit. Only inside of a transaction, see lock_inventory()."""
        if parent.inventory_id != inventory_id:
            raise api_error(ApiError.COLLECTION_PARENT_WRONG_INVENTORY)
        if not collection_permissions(parent, self.request.user)["can_edit"]:
            raise api_error(ApiError.COLLECTION_PARENT_READ_ONLY)
        tree = CollectionTree([inventory_id])
        # Itself or below itself.
        if collection is not None and parent.pk in (collection.pk, *tree.descendants(collection.pk)):
            raise api_error(ApiError.COLLECTION_PARENT_LOOP)
        levels = 1 if collection is None else tree.levels(collection.pk)
        if len(tree.path(parent.pk)) + 1 + levels > MAX_LEVELS:
            raise api_error(ApiError.COLLECTION_TOO_DEEP)

    @staticmethod
    def check_rule_tags(serializer, inventory_id):
        if any(tag.inventory_id != inventory_id for tag in serializer.validated_data.get("rule_tags", ())):
            raise api_error(ApiError.COLLECTION_TAG_WRONG_INVENTORY)

    @staticmethod
    def lock_inventory(inventory_id):
        """Let changes to the nesting wait for each other: two at the same moment could make a loop.

        The update changes nothing, it takes the write lock before the first read.
        """
        Collection.objects.filter(inventory=inventory_id).update(parent=F("parent"))

    def create(self, request, *args, **kwargs):
        serializer = CollectionSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        parent = serializer.validated_data.get("parent")
        inventory_id = serializer.validated_data["inventory"].pk
        self.check_rule_tags(serializer, inventory_id)
        with transaction.atomic():
            if parent is not None:
                self.lock_inventory(inventory_id)
                self.check_parent(parent, inventory_id)
            collection = serializer.save(owner=request.user)
            apply_rule(collection)
        return self.respond_with(collection, status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        collection = self.get_object()
        serializer = CollectionSerializer(
            collection, data=request.data, partial=kwargs.get("partial", False), context=self.get_serializer_context(),
        )
        if not self.only_takes_out(collection):
            self.check_can_edit(collection)
        serializer.is_valid(raise_exception=True)
        self.check_rule_tags(serializer, collection.inventory_id)
        new_mode = serializer.validated_data.get("edit_mode", collection.edit_mode)
        if new_mode != collection.edit_mode:
            self.check_is_owner(collection)
        parent = serializer.validated_data.get("parent")
        with transaction.atomic():
            if parent is not None and parent.pk != collection.parent_id:
                self.lock_inventory(collection.inventory_id)
                self.check_parent(parent, collection.inventory_id, collection)
            serializer.save()
            if "rule_tags" in serializer.validated_data:
                apply_rule(collection)
        return self.respond_with(collection)

    def only_takes_out(self, collection):
        """Whoever can edit the collection above can also take this one out of it: {"parent": null}."""
        return (
            self.request.method == "PATCH" and dict(self.request.data) == {"parent": None}
            and collection.parent is not None
            and collection_permissions(collection.parent, self.request.user)["can_edit"]
        )

    def perform_destroy(self, collection):
        self.check_is_owner(collection)
        cover = collection.cover
        collection.delete()
        if cover:
            cover.delete(save=False)

    @action(detail=True, methods=("post",))
    def entries(self, request, pk=None):
        """Adds the entries in {"entries": [<uuid>, ...]}; entries already in the collection stay as they are.

        One that was only there by the rule then also stays without the tag.
        """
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
        rows = collection.items.filter(entry__in=found)
        with transaction.atomic():
            drop_unmatched(rows)
            rows.filter(manual=False).update(manual=True, added_by=request.user)
            CollectionEntry.objects.bulk_create(
                [CollectionEntry(collection=collection, entry=entry, added_by=request.user) for entry in found],
                ignore_conflicts=True,
            )
            collection.save(update_fields=("updated_at",))
        return self.respond_with(collection)

    @action(detail=True, methods=("delete",), url_path=r"entries/(?P<entry_uuid>[^/.]+)")
    def remove_entry(self, request, pk=None, entry_uuid=None):
        """Takes out an entry that was added by hand. If the rule matches it too, it stays by the rule."""
        collection = self.get_object()
        self.check_can_edit(collection)
        rows = collection.items.filter(entry_id=parse_uuid(entry_uuid, "entry"))
        if rows.current().filter(manual=False).exists():
            raise api_error(ApiError.COLLECTION_ENTRY_BY_RULE)
        with transaction.atomic():
            changed = rows.filter(manual=True).update(manual=False, added_by=None)
            drop_unmatched(rows)
        if not changed:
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

    @action(detail=True, methods=("put", "delete"))
    def public(self, request, pk=None):
        """PUT makes the collection public, DELETE private again. The link stays the same."""
        collection = self.get_object()
        self.check_is_owner(collection)
        collection.is_public = request.method == "PUT"
        if collection.is_public:
            # Set only where there is none, so that a link replaced in the meantime never comes back.
            Collection.objects.filter(pk=collection.pk, public_token=None).update(public_token=generate_public_token())
        collection.save(update_fields=("is_public", "updated_at"))
        return self.respond_with(collection)

    @action(detail=True, methods=("post",), url_path="public/new-link")
    def new_public_link(self, request, pk=None):
        """Replaces the public link; the old one stops working at once."""
        collection = self.get_object()
        self.check_is_owner(collection)
        collection.public_token = generate_public_token()
        collection.save(update_fields=("public_token", "updated_at"))
        return self.respond_with(collection)

    @action(detail=True, methods=("post",))
    def transfer(self, request, pk=None):
        """Passes the collection on to another member of its inventory: {"owner": <user uuid>}."""
        collection = self.get_object()
        self.check_is_owner(collection)
        serializer = TransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_owner = collection.inventory.users.filter(uuid=serializer.validated_data["owner"]).first()
        if new_owner is None:
            raise api_error(ApiError.COLLECTION_OWNER_NOT_MEMBER)
        collection.owner = new_owner
        collection.save(update_fields=("owner", "updated_at"))
        return self.respond_with(collection)

    @action(detail=True, methods=("post",), url_path="take-over")
    def take_over(self, request, pk=None):
        """Makes the user the owner of a collection whose owner is gone, and the collection private.

        {"keep_link": true} keeps the public link for when the new owner makes the collection public
        again. Otherwise the link is dropped and the next one is new.
        """
        collection = self.get_object()
        serializer = TakeOverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changes = {"owner": request.user, "is_public": False, "updated_at": timezone.now()}
        if not serializer.validated_data["keep_link"]:
            changes["public_token"] = None
        already_owned = api_error(ApiError.COLLECTION_HAS_OWNER)
        if has_current_owner(collection):
            raise already_owned
        # Only if nobody took it over in the meantime.
        taken = Collection.objects.filter(pk=collection.pk, owner_id=collection.owner_id).update(**changes)
        if not taken:
            raise already_owned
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

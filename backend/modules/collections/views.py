import uuid
from typing import ClassVar

from django.db import transaction
from django.db.models import Exists, F, OuterRef
from django.http import FileResponse, Http404
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import READ_EDIT, InventoryAccessMixin, publishing_action
from account_auth.roles import may, memberships_for, user_may
from inventory.bulk import refusal
from inventory.models import InventoryEntry
from inventory.params import validate_inventory_uuid_param
from inventory.permissions import IsInventoryMember
from modules import lending
from modules.module_settings import get_module_setting
from modules.public_links import TakeOverSerializer, TransferSerializer
from openinvento.api_errors import ApiError, api_error, required_parameter
from openinvento.changed_fields import save_changed

from .kits import kit_contents
from .loan_requests import LoanRequestActions, open_request_count
from .models import (
    COLLECTABLE_TYPES,
    RESET_FOR_NEW_OWNER,
    Collection,
    CollectionEntry,
    CollectionKit,
)
from .rules import apply_rule, drop_unmatched
from .serializers import (
    CollectionDetailSerializer,
    CollectionSerializer,
    CoverSerializer,
    FilterSettingsSerializer,
    ViewSettingsSerializer,
    collection_permissions,
)
from .tree import MAX_LEVELS, CollectionTree


class EntryListSerializer(serializers.Serializer):
    entries = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=500)


class KitListSerializer(serializers.Serializer):
    kits = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=100)


class RowSerializer(serializers.Serializer):
    """What the owner sets for the visitors about one entry or kit of the collection. At least one of them."""

    hidden = serializers.BooleanField(required=False)
    own_note = serializers.BooleanField(required=False)
    public_note = serializers.CharField(required=False, allow_blank=True, max_length=1000)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Name what to change.")
        return attrs


def parse_uuid(value, field):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError({field: ["Must be a valid UUID."]}) from None


class CollectionViewSet(LoanRequestActions, StandardOrAPIKeyAuthMixin, InventoryAccessMixin, viewsets.ModelViewSet):
    """Collections of the inventories the user is a member of.

    ?inventory=<uuid> lists the collections of one inventory. ?entry=<uuid> lists the collections of
    that entry's inventory, each with has_entry.
    """

    api_key_scope = READ_WRITE
    # The requests of visitors have their addresses.
    required_action: ClassVar[dict[str, str]] = {
        **READ_EDIT, "requests": "edit", "new_public_link": "publish",
    }
    permission_classes = (IsAuthenticated, IsInventoryMember)
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    def get_serializer_class(self):
        return CollectionDetailSerializer if self.action != "list" else CollectionSerializer

    def get_queryset(self):
        inventories = self.get_accessible_inventories()
        queryset = (
            Collection.objects.filter(inventory__in=inventories)
            .select_related("owner", "inventory")
            .prefetch_related("rule_tags")
            .annotate(
                owner_may_edit=user_may("edit", user="owner"),
                user_may_edit=Exists(memberships_for("edit").filter(
                    customuser=self.request.user, inventory=OuterRef("inventory"),
                )),
                open_requests=open_request_count(),
                open_requests_for_members=open_request_count(members_told=True),
            )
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
                pk=parse_uuid(entry_param, "entry"), inventory__in=inventories,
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
        collection = get_object_or_404(self.get_queryset(), pk=collection.pk)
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

    @action(detail=False)
    def defaults(self, request):
        """What a new collection of this person in ?inventory=<uuid> starts with. A public one shows at once."""
        inventory = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if inventory is None:
            raise required_parameter("inventory")
        return Response({"is_public": self.starts_public(self.get_inventory(request, inventory))})

    def starts_public(self, inventory):
        return bool(
            get_module_setting("collections", "public_default", inventory=inventory)
            and may(self.request.user, inventory, "publish")
        )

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
            if self.starts_public(collection.inventory):
                collection.set_public(True)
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
        if "edit_mode" in serializer.validated_data:
            if serializer.validated_data["edit_mode"] == collection.edit_mode:
                # Not written: it would undo a change the owner made since the collection was loaded.
                del serializer.validated_data["edit_mode"]
            else:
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
        found = list(InventoryEntry.objects.filter(pk__in=wanted, inventory__in=self.get_accessible_inventories()))
        if len(found) != len(wanted):
            raise api_error(ApiError.COLLECTION_ENTRY_NOT_FOUND)
        for entry in found:
            if entry.inventory_id != collection.inventory_id:
                raise api_error(ApiError.COLLECTION_ENTRY_WRONG_INVENTORY)
            if entry.type not in COLLECTABLE_TYPES:
                raise api_error(ApiError.COLLECTION_ENTRY_TYPE)
        rows = collection.items.filter(entry__in=found)
        with transaction.atomic():
            # First, because rows for a collection that was deleted in the meantime would be an error.
            save_changed(collection, ())
            drop_unmatched(rows)
            rows.filter(manual=False).update(manual=True, added_by=request.user)
            CollectionEntry.objects.bulk_create(
                [CollectionEntry(collection=collection, entry=entry, added_by=request.user) for entry in found],
                ignore_conflicts=True,
            )
        return self.respond_with(collection)

    @action(detail=True, methods=("post",), url_path="entries/remove")
    def remove_entries(self, request, pk=None):
        """Takes out the entries in {"entries": [<uuid>, ...]}, all or none. Those that aren't in it count as unchanged.

        Like remove_entry(): one that is only there by the rule can't be taken out by hand.
        """
        collection = self.get_object()
        self.check_can_edit(collection)
        serializer = EntryListSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        wanted = set(serializer.validated_data["entries"])
        rows = collection.items.filter(entry__in=wanted, entry__inventory__in=self.get_accessible_inventories())
        with transaction.atomic():
            if by_rule := list(rows.current().filter(manual=False).select_related("entry")):
                raise refusal(ApiError.COLLECTION_ENTRIES_BY_RULE, [row.entry for row in by_rule])
            changed = rows.filter(manual=True).update(manual=False, added_by=None)
            drop_unmatched(rows)
            if changed:
                save_changed(collection, ())
        return Response({"changed": changed, "unchanged": len(wanted) - changed})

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
        save_changed(collection, ())
        return Response(status=status.HTTP_204_NO_CONTENT)

    def update_row(self, collection, rows):
        """Change what visitors see of the one entry or kit in ``rows``. Showing them something new is publishing."""
        self.check_is_owner(collection)
        serializer = RowSerializer(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        row = rows.first()
        before = (row.own_note, row.public_note) if row else (False, "")
        own_note, public_note = changes.get("own_note", before[0]), changes.get("public_note", before[1])
        # An own note without a text only takes the general one away, like switching the own one off again.
        if changes.get("hidden") is False or (own_note and public_note and (own_note, public_note) != before):
            self.require_role(collection, "publish")
        if row is None or not rows.filter(pk=row.pk).update(**changes):
            raise NotFound()
        return self.respond_with(collection)

    @remove_entry.mapping.patch
    def update_entry(self, request, pk=None, entry_uuid=None):
        """Leaves an entry out of the public view or shows it again, {"hidden": true}, and sets what the collection
        says to visitors about borrowing it instead of the general note: {"own_note": true, "public_note": "..."}.
        """
        collection = self.get_object()
        return self.update_row(collection, collection.visible_items().filter(entry_id=parse_uuid(entry_uuid, "entry")))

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
        with transaction.atomic():
            save_changed(collection, ())
            CollectionKit.objects.bulk_create(
                [CollectionKit(collection=collection, kit_id=kit.pk, added_by=request.user) for kit in found],
                ignore_conflicts=True,
            )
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
        save_changed(collection, ())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @remove_kit.mapping.patch
    def update_kit(self, request, pk=None, kit_id=None):
        """Like update_entry(), for a kit."""
        collection = self.get_object()
        return self.update_row(collection, collection.kit_items.filter(kit_id=kit_id))

    @action(detail=True, methods=("put", "delete"))
    def public(self, request, pk=None):
        """PUT makes the collection public, DELETE private again. The link stays the same."""
        collection = self.get_object()
        self.check_is_owner(collection)
        if request.method == "PUT":
            self.require_role(collection, "publish")
        collection.set_public(request.method == "PUT")
        return self.respond_with(collection)

    @action(detail=True, methods=("post",), url_path="public/new-link")
    def new_public_link(self, request, pk=None):
        """Replaces the public link; the old one stops working at once."""
        collection = self.get_object()
        self.check_is_owner(collection)
        self.require_role(collection, "publish")
        collection.replace_link()
        return self.respond_with(collection)

    @action(detail=True, methods=("patch",), url_path="public/filters")
    def filter_settings(self, request, pk=None):
        """What visitors can filter by. Its names are public, so only the owner releases them."""
        collection = self.get_object()
        self.check_is_owner(collection)
        self.require_role(collection, publishing_action(request.data))
        serializer = FilterSettingsSerializer(collection, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return self.respond_with(collection)

    @action(detail=True, methods=("patch",), url_path="public/view")
    def view_settings(self, request, pk=None):
        """How the public page shows the entries: {"start_view": "cards" or "table", "group_identical": true}.

        Grouping makes identifiers and quantities public, see identical.py.
        """
        collection = self.get_object()
        self.check_is_owner(collection)
        self.require_role(collection, publishing_action(request.data, not_public=("start_view",)))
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
        with transaction.atomic():
            if not collection.take_over(request.user, keep_link, **RESET_FOR_NEW_OWNER):
                raise api_error(ApiError.COLLECTION_HAS_OWNER)
            collection.public_categories.clear()
            collection.public_tags.clear()
            collection.public_areas.clear()
        return self.respond_with(collection)

    @action(detail=True, methods=("get", "put", "delete"))
    def cover(self, request, pk=None):
        collection = self.get_object()
        # HEAD arrives here like GET and must not reach the branch that removes the cover.
        if request.method in SAFE_METHODS:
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
            save_changed(collection, ("cover",))
        if old_cover and old_cover != collection.cover.name:
            collection.cover.storage.delete(old_cover)
        return self.respond_with(collection)

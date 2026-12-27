import os
import tempfile
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import timedelta
from typing import ClassVar
from venv import logger

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Case, Count, Exists, Max, OuterRef, Prefetch, Q, When
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.functional import cached_property
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.fields import BooleanField, get_error_detail
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.models import (
    CustomUser,
    InstanceSettings,
    InventoryRole,
    InventoryRoleSettings,
    Membership,
)
from account_auth.permissions import is_instance_admin
from account_auth.profile_images import ProfileImages
from account_auth.role_views import READ_ADMIN, READ_EDIT, InventoryAccessMixin
from account_auth.roles import (
    ROLE_NAMES,
    access_of,
    add_member,
    change_role,
    locked_members,
    may,
    note_asked,
    remove_member,
    require_other_admin,
    require_role_by_hand,
    sso_members,
)
from account_auth.serializers import UserSerializer
from ai_features.object_detection.main import LUCIDE_ARTICLE_ICONS
from modules.member_things import things_of_members
from openinvento.api_errors import (
    ApiError,
    api_error,
    field_error,
    invalid_parameter,
    required_parameter,
)

from .barcode_lookup import ADAPTERS as BARCODE_LOOKUP_ADAPTERS
from .barcode_lookup import CatalogUnavailable
from .barcodes import BarcodeKind, normalize
from .code_utils import (
    CONTENT_LABEL_CODE,
    CONTENTS,
    generate_codes_pdf,
    scan_base_url,
)
from .contents_list import CONTAINER_TYPES, PAGE_SIZES, generate_contents_pdf
from .deleting import delete_entries, delete_inventory, move_deleted_up
from .duplicate import duplicate_entries, preview_copies
from .entry_columns import column_values, csv_response, is_column, sort_by_column
from .entry_events import (
    ENTRY_EVENT_KINDS,
    Source,
    entry_changes_by,
    track_entry_changes,
)
from .entry_filters import available_filters, filter_entries
from .export_utils import generate_inventory_csv_export
from .history import history_data, is_recording, people, summary, visible_history
from .importers import import_inventory
from .label_codes import (
    get_or_create_label,
    normalize_label_code,
)
from .label_contents import (
    label_error,
    make_labels,
    read_label_options,
    read_label_uuids,
)
from .labels import (
    DEFAULT_MEDIA,
    MAX_LABELS,
    MEDIA,
    LabelError,
    labels_zip,
    normalized_name,
    png,
    render_label,
    unprintable_characters,
)
from .lifecycle import ARCHIVED_STATUSES, EntryStatus, not_deleted, visible
from .member_views import requested_role
from .models import (
    ArticleAttachment,
    ArticleCategory,
    AttachmentKind,
    CategoryField,
    EntryPhoto,
    Inventory,
    InventoryEntry,
    InventoryEntryType,
    Label,
    LabelCodeGrouping,
    Piece,
    SavedFilter,
    Tag,
    allows_parent,
    clean_attachment_name,
)
from .params import validate_inventory_uuid_param
from .permissions import IsInventoryMember
from .pieces import (
    add_pieces,
    delete_piece,
    edit_piece,
    field_serial_numbers,
    find_serial_numbers,
    locked_entries,
    mark_back,
    mark_gone,
    same_numbers_elsewhere,
    serial_numbers_of,
)
from .present import require_present
from .quick_changes import ANYWHERE, adjust_stock_as, move_entry
from .search import FILTERS, Words, search_entries
from .serializers import (
    AddPiecesSerializer,
    ArticleAttachmentSerializer,
    ArticleCategorySerializer,
    CategoryFieldSerializer,
    DuplicateEntrySerializer,
    EntryPhotosChangeSerializer,
    EntryPhotoSerializer,
    InventoryCreateSerializer,
    InventoryEntrySerializer,
    InventorySerializer,
    MoveSerializer,
    PieceSerializer,
    SavedFilterSerializer,
    StockChangeSerializer,
    TagSerializer,
)

ARTICLE_LUCIDE_ICONS = frozenset(LUCIDE_ARTICLE_ICONS)


class InventoryViewSet(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, viewsets.ReadOnlyModelViewSet):
    """ Viewset for listing and retrieving inventories. """
    api_key_scope = READ_WRITE
    # Everybody can create an inventory, and is its Admin then.
    required_action = "read"
    serializer_class = InventorySerializer
    permission_classes = (IsAuthenticated, IsInventoryMember)
    http_method_names = ("get", "post", "head", "options")

    def create(self, request, *args, **kwargs):
        serializer = InventoryCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            inventory = serializer.save()
            add_member(inventory, request.user, InventoryRole.ADMIN)
        # With role and actions, like in the sidebar, so that the frontend can go on with it.
        return Response({**InventorySerializer(inventory).data, **access_of(request.user)[inventory.pk]}, status=201)

    def get_queryset(self):
        return self.get_accessible_inventories().order_by("name")


# region Base classses
class InventoryScopedViewSet(InventoryAccessMixin, viewsets.ModelViewSet):
    """ Base class for viewsets that are scoped to a specific inventory.  (Handle inventory + authentication)"""
    permission_classes = (IsAuthenticated, IsInventoryMember)
    select_related_fields = ("inventory",)
    prefetch_related_fields = ()
    ordering = ("name",)

    def get_base_queryset(self):
        return super().get_queryset()

    def get_queryset(self):
        """ Get the queryset for the viewset, filtered by accessible inventories and optional query parameters. """
        # Basic scoping for GET, PUT, PATCH, DELETE
        queryset = self.get_base_queryset().filter(inventory__in=self.get_accessible_inventories())
        inventory_uuid = validate_inventory_uuid_param(self.request.query_params.get("inventory"))
        if inventory_uuid:
            queryset = queryset.filter(inventory__uuid=inventory_uuid)

        if queryset.model is InventoryEntry:
            # For InventoryEntry, we support additional filtering by parent/ancestor and type.
            accessible_entries = self.get_shown_entries().filter(inventory__in=self.get_accessible_inventories())
            if inventory_uuid:
                accessible_entries = accessible_entries.filter(inventory__uuid=inventory_uuid)
            
            # If the payload includes a `within` parameter, we filter to only include entries that are descendants of the specified entry.
            if self.request.query_params.get("within"):
                try:
                    root_id = uuid.UUID(self.request.query_params["within"])
                except (ValueError, TypeError, AttributeError):
                    return queryset.none()
                if not accessible_entries.filter(pk=root_id).exists():
                    return queryset.none()
                descendant_ids = {root_id}
                frontier = {root_id}
                while frontier:
                    children = set(accessible_entries.filter(parent_id__in=frontier).values_list("pk", flat=True))
                    frontier = children - descendant_ids
                    descendant_ids.update(frontier)
                queryset = queryset.filter(pk__in=descendant_ids)

            # If the payload includes an `ids` parameter, we filter to only include entries with the specified IDs.
            if self.request.query_params.get("ids"):
                try:
                    entry_ids = [uuid.UUID(value) for value in self.request.query_params["ids"].split(",") if value]
                except (ValueError, TypeError, AttributeError):
                    return queryset.none()
                queryset = queryset.filter(pk__in=entry_ids)

            if getattr(self, "entry_type", None):
                queryset = queryset.filter(type=self.entry_type)
            # If the payload includes a `type` parameter, we filter to only include entries of the specified type.
            elif self.request.query_params.get("type"):
                queryset = queryset.filter(type=self.request.query_params["type"])

            # If the payload includes `root=true`, we only include entries without a parent.
            if self.request.query_params.get("root") == "true":
                queryset = queryset.filter(parent__isnull=True)

            # If the payload includes an `include_ancestors` parameter, we include all ancestor entries of the specified entries.
            if self.request.query_params.get("include_ancestors") == "true":
                result_ids = set(queryset.values_list("pk", flat=True))
                frontier = set(queryset.exclude(parent_id__isnull=True).values_list("parent_id", flat=True)) # frontier is the set of parent IDs of the current result set
                while frontier:
                    parents = list(
                        accessible_entries.filter(pk__in=frontier).values_list("pk", "parent_id")
                    )
                    next_frontier = set()
                    for parent_id, grandparent_id in parents:
                        result_ids.add(parent_id)
                        if grandparent_id and grandparent_id not in result_ids:
                            next_frontier.add(grandparent_id)
                    frontier = next_frontier
                queryset = accessible_entries.filter(pk__in=result_ids)
        
        if self.select_related_fields:
            queryset = queryset.select_related(*self.select_related_fields)
        if self.prefetch_related_fields:
            queryset = queryset.prefetch_related(*self.prefetch_related_fields)
                
        return queryset

    def perform_create(self, serializer):
        self.require_role(serializer.validated_data["inventory"])
        serializer.save()

    def perform_update(self, serializer):
        # The present inventory is checked with the object, this is the one it may move to.
        self.require_role(serializer.validated_data.get("inventory", serializer.instance.inventory))
        serializer.save()


class InventoryScopedAPIView(InventoryAccessMixin, APIView):
    """ Base class for API views that are scoped to a specific inventory.  (Handle inventory + authentication)"""
    """ Advanced filterings like entryType is handled in the specific APIViews"""
    permission_classes = (IsAuthenticated, IsInventoryMember)

# endregion Base classes

# region Inventory Settings/ Management Views
class InventoryMembersView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """ API view for managing members of a specific inventory."""
    api_key_scope = "admin"
    # Everybody can leave. Removing somebody else needs admin, see delete().
    required_action: ClassVar[dict[str, str]] = {"GET": "read", "DELETE": "read", "*": "admin"}
    permission_classes = (IsAuthenticated, IsInventoryMember)

    def get(self, request, inventory_uuid):
        """The members with their roles. Only Admins also get addresses, and the accounts that can be invited."""
        inventory = self.get_inventory(request, inventory_uuid)
        is_admin = may(request.user, inventory, "admin")
        # In a managed inventory the sync owns the members that log in through single sign-on.
        managed = sso_members(inventory) if inventory.oidc_managed else set()
        things = things_of_members(inventory.pk) if is_admin else {}
        available_users = (
            CustomUser.objects.exclude(inventories=inventory).order_by("name", "username")
            if settings.ALLOW_INVENTORY_USER_INVITES and is_admin
            else CustomUser.objects.none()
        )
        memberships = inventory.memberships.select_related("customuser").order_by("customuser__name", "customuser__username")
        context = {"request": request}
        return Response({
            "inventory": InventorySerializer(inventory).data,
            "members": [
                {
                    **self.describe(membership, context, for_admin=is_admin),
                    "removable": membership.customuser_id not in managed
                    and (is_admin or membership.customuser_id == request.user.pk),
                    # The groups of the provider set it again at the next login.
                    "role_from_group": inventory.oidc_sets_roles and membership.customuser_id in managed,
                    # What depends on this member, for the question before their role is lowered.
                    **({"things": things.get(membership.customuser_id, [])} if is_admin else {}),
                }
                for membership in memberships
            ],
            "available_users": UserSerializer(available_users, many=True, context=context).data,
            "can_invite": settings.ALLOW_INVENTORY_USER_INVITES and not inventory.oidc_managed and is_admin,
            "new_member_role": ROLE_NAMES[InventoryRoleSettings.of(inventory).new_member_role],
        })

    @staticmethod
    def describe(membership, context, for_admin):
        user = membership.customuser
        about = UserSerializer(user, context=context).data
        if not for_admin:
            about = {field: about[field] for field in ("uuid", "username", "name", "image")}
        return {**about, "role": ROLE_NAMES[membership.role]}

    def post(self, request, inventory_uuid):
        """{"user_uuid", "role"}. Without a role, it is the one the inventory has chosen for new members."""
        if not settings.ALLOW_INVENTORY_USER_INVITES:
            raise api_error(ApiError.INVITES_DISABLED)
        inventory = self.get_inventory(request, inventory_uuid)
        if inventory.oidc_managed:
            raise api_error(ApiError.MANAGED_MEMBERS_FORBIDDEN)
        role = requested_role(request) if "role" in request.data else InventoryRoleSettings.of(inventory).new_member_role
        user = get_object_or_404(CustomUser, uuid=request.data.get("user_uuid"))
        add_member(inventory, user, role)
        return Response(self.describe(inventory.memberships.get(customuser=user), {"request": request}, for_admin=True), status=201)

    def patch(self, request, inventory_uuid, user_uuid):
        """{"role"}: change the role of a member."""
        inventory = self.get_inventory(request, inventory_uuid)
        role = requested_role(request)
        with locked_members(inventory):
            # Somebody else can have changed the role of the user at the same moment.
            self.require_role(inventory)
            membership = get_object_or_404(inventory.memberships.select_related("customuser"), customuser__uuid=user_uuid)
            require_role_by_hand(inventory, membership.customuser)
            if role < InventoryRole.ADMIN:
                require_other_admin(inventory, membership.customuser)
            change_role(inventory, membership.customuser, role)
        membership.refresh_from_db()
        return Response(self.describe(membership, {"request": request}, for_admin=True))

    def delete(self, request, inventory_uuid, user_uuid):
        needed = "read" if user_uuid == request.user.uuid else "admin"
        inventory = self.get_inventory(request, inventory_uuid, needed)
        user = get_object_or_404(CustomUser, uuid=user_uuid)
        # The sync only handles accounts that log in through single sign-on, so members without an
        # OIDC identity (e.g. added before the group was mapped) can still be removed here.
        # Also covers leaving: the next login would add an OIDC member again.
        if inventory.oidc_managed and user.oidc_identities.exists():
            raise api_error(ApiError.MANAGED_MEMBERS_FORBIDDEN)
        with locked_members(inventory):
            self.require_role(inventory, needed)
            require_other_admin(inventory, user)
            remove_member(inventory, user)

            # A managed inventory keeps its data without members, like after the sync removed the last one.
            if not inventory.oidc_managed and not inventory.memberships.exists():
                delete_inventory(inventory, include_busy=query_flag(request, "include_busy"))
                return Response({"message": "Inventory deleted as it has no remaining members."}, status=204)
        return Response(status=204)


class InventoryManageView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    api_key_scope = "admin"
    required_action = READ_ADMIN
    permission_classes = (IsAuthenticated, IsInventoryMember)

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        return Response(InventorySerializer(inventory).data)

    def patch(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        # Only these can be changed here; the identifier is printed on labels and stays.
        data = {key: request.data[key] for key in ("name", "label_code_grouping", "trash_days") if key in request.data}
        serializer = InventorySerializer(
            inventory,
            data=data,
            partial=True,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, inventory_uuid):
        # Instance admins also reach managed inventories they are no member of, e.g. one left
        # without members after everybody left its group. They need no role there.
        inventory = Inventory.objects.filter(uuid=inventory_uuid).first() if is_instance_admin(request.user) else None
        if inventory is not None and inventory.oidc_managed:
            note_asked("admin")
        else:
            inventory = self.get_inventory(request, inventory_uuid)
        # Its members come and go with their groups, so none of them can delete it for all others.
        if inventory.oidc_managed and not is_instance_admin(request.user):
            raise api_error(ApiError.INSTANCE_ADMIN_REQUIRED, "Only instance administrators can delete an inventory managed by single sign-on.")
        delete_inventory(inventory, include_busy=query_flag(request, "include_busy"))
        return Response(status=204)

class ExportInventoryView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    api_key_scope = "read"
    required_action = "edit"
    permission_classes = (IsAuthenticated, IsInventoryMember)

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        # With an API key, nobody is there to look at what the file contains, so modules add nothing private to it,
        # and the history has no names unless the request asks for them. Names need the role for the whole history.
        by_hand = request.auth is None
        with_names = by_hand and may(request.user, inventory, "inventory_history")
        history_names = request.query_params.get("history_names", str(with_names)).lower()
        if history_names not in ("true", "false"):
            raise invalid_parameter("history_names")
        if history_names == "true":
            self.require_role(inventory, "inventory_history")
        archive_file = generate_inventory_csv_export(
            inventory, request.user if by_hand else None, history_names=history_names == "true",
        )
        archive_file.seek(0)
        response = FileResponse(archive_file, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="inventory-{inventory.uuid}-csv-export.zip"'
        return response


class ImportInventoryView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    api_key_scope = "write"
    required_action = "admin"
    permission_classes = (IsAuthenticated, IsInventoryMember)

    def post(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        source = request.data.get("source")
        if source != "homebox":
            raise ValidationError({"source": "Unsupported import source."})
        credentials = request.data.get("credentials", {})
        if not isinstance(credentials, dict):
            raise ValidationError({"credentials": "Expected an object of source-specific credentials."})
        try:
            with entry_changes_by(request.user, Source.IMPORT):
                result = import_inventory(source, inventory, credentials)
        except ValueError as exc:
            raise ValidationError({"import": str(exc)}) from exc
        return Response(result)

# endregion Inventory Settings/ Management Views


def query_flag(request, name, default=False):
    """An optional boolean in the address, off by default."""
    value = request.query_params.get(name)
    return default if value is None else value.lower() in ("true", "1", "on")


class DashboardView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    api_key_scope = "read"
    required_action = "read"

    def get(self, request, *args, **kwargs):
        inventories = self.get_accessible_inventories()
        inventory_uuid = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if inventory_uuid:
            inventories = inventories.filter(uuid=inventory_uuid)

        entries = InventoryEntry.objects.filter(inventory__in=inventories)
        articles = entries.filter(type="article")
        category_counts = (
            articles.values("category__name")
            .annotate(count=Count("uuid"))
            .order_by("-count", "category__name")
        )
        last_added = entries.order_by("-created_at").values("uuid", "name", "type", "parent_id", "created_at")[:4]

        return Response({
            "counts": {
                "areas": entries.filter(type="area").count(),
                "articles": articles.count(),
                "categories": ArticleCategory.objects.filter(inventory__in=inventories).count(),
                "added_last_7_days": entries.filter(created_at__gte=timezone.now() - timedelta(days=7)).count(),
            },
            # Name is null for articles without a category; the frontend translates that.
            "category_counts": [
                {"name": item["category__name"], "count": item["count"]}
                for item in category_counts
            ],
            "last_added": [
                {
                    "uuid": str(item["uuid"]),
                    "name": item["name"],
                    "type": item["type"],
                    "parent": str(item["parent_id"]) if item["parent_id"] else None,
                    "created_at": item["created_at"],
                }
                for item in last_added
            ],
        })


class InventoryEntryViewSet(StandardOrAPIKeyAuthMixin, InventoryScopedViewSet):
    api_key_scope = READ_WRITE
    required_action: ClassVar[dict[str, str]] = {**READ_EDIT, "destroy": "delete"}
    queryset = InventoryEntry.objects.all() # We use a base queryset here, but the actual queryset is filtered in get_queryset() based on accessible inventories and query parameters.
    serializer_class = InventoryEntrySerializer
    select_related_fields = ("inventory", "parent", "category", "label")
    prefetch_related_fields = (
        "field_values__field",
        "barcodes",
        "tags",
        Prefetch("inventory__categoryfield_set", queryset=CategoryField.objects.all(), to_attr="_category_fields"),
    )
    ordering = ("name",)

    def get_shown_entries(self):
        """Lists leave out archived entries, unless ``status`` (several are possible) or ``archived=include`` or
        ``archived=only`` asks for them. Whoever names an entry gets it anyway."""
        params = self.request.query_params
        asked = self.detail or any(params.get(name) for name in ("ids", "status", "archived"))
        return InventoryEntry.with_archived.all() if asked else InventoryEntry.objects.all()

    def get_base_queryset(self):
        entries = self.get_shown_entries()
        if self.detail:
            return entries
        params = self.request.query_params
        statuses, archived = list(filter(None, params.getlist("status"))), params.get("archived")
        if any(status not in EntryStatus.values for status in statuses):
            raise invalid_parameter("status")
        if archived and archived not in ("include", "only"):
            raise invalid_parameter("archived")
        if statuses:
            entries = entries.filter(status__in=statuses)
        return entries.filter(status__in=ARCHIVED_STATUSES) if archived == "only" else entries

    def perform_update(self, serializer):
        # Not serializer.instance.inventory: checking the data has already set the new one there.
        stored = get_object_or_404(Inventory, entries=serializer.instance.pk)
        if serializer.validated_data.get("inventory", stored) != stored:
            # The entry disappears for the members of the old inventory, as if it was deleted.
            self.require_role(stored, "delete")
        super().perform_update(serializer)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        """An area takes its contents with it, a box leaves them behind, unless ``delete_contents`` says otherwise.
        Those of shelves always go.

        It goes to the trash, or is removed at once with ``permanently``. If something of it is lent out, reserved or
        held, it takes ``include_busy`` as well (see deleting.py).
        """
        instance = self.get_object()
        if instance.type in ("area", "box") and not query_flag(request, "delete_contents", instance.type == "area"):
            self._move_contents_up(instance)
            if query_flag(request, "permanently"):
                move_deleted_up(instance.pk, instance.parent_id)
        with entry_changes_by(request.user):
            delete_entries(
                [instance.pk], include_busy=query_flag(request, "include_busy"), permanently=query_flag(request, "permanently"),
            )
        return Response(status=204)

    def _move_contents_up(self, entry):
        """Move what is directly in an entry to its parent, or refuse if not all of it may be there."""
        parent_type = entry.parent.type if entry.parent_id else None
        children = list(entry.children(manager="with_archived").select_related("inventory"))
        if not all(allows_parent(child.type, parent_type) for child in children):
            raise api_error(ApiError.CONTENTS_CANNOT_BE_KEPT)
        with entry_changes_by(self.request.user):
            for child in children:
                with track_entry_changes(child):
                    child.parent = entry.parent
                    # Not save(): it would check the entry, and one that isn't valid any more has to move too.
                    InventoryEntry.with_archived.filter(pk=child.pk).update(parent=entry.parent)

    @action(detail=True, methods=("post",))
    def duplicate(self, request, pk=None):
        """Create copies of an entry, or only tell what they would be. To undo it, delete the entries in ``copies``."""
        entry = self.get_object()
        serializer = DuplicateEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        options = serializer.validated_data
        if options.pop("check_only"):
            return Response(preview_copies(entry, **options))
        with entry_changes_by(request.user):
            copies = duplicate_entries(entry, **options)
        # The first copy with all details, as when there was only one.
        names = [{"uuid": copy.pk, "name": copy.name} for copy in copies]
        return Response({**self.get_serializer(copies[0]).data, "copies": names}, status=201)


class ArticleCategoryViewSet(StandardOrAPIKeyAuthMixin, InventoryScopedViewSet):
    api_key_scope = READ_WRITE
    required_action = READ_ADMIN
    queryset = ArticleCategory.objects.all()
    serializer_class = ArticleCategorySerializer


class CategoryFieldViewSet(StandardOrAPIKeyAuthMixin, InventoryScopedViewSet):
    api_key_scope = READ_WRITE
    required_action = READ_ADMIN
    queryset = CategoryField.objects.all()
    serializer_class = CategoryFieldSerializer
    select_related_fields = ("inventory", "category")


class TagViewSet(StandardOrAPIKeyAuthMixin, InventoryScopedViewSet):
    api_key_scope = READ_WRITE
    required_action: ClassVar[dict[str, str]] = {**READ_ADMIN, "create": "edit"}
    queryset = Tag.objects.all()
    serializer_class = TagSerializer


class SavedFilterViewSet(StandardOrAPIKeyAuthMixin, InventoryScopedViewSet):
    """Searches stored under a name: the user's own and those that others share with the members of the inventory.

    Only the person who created one can change or delete it. Once they have left the inventory, any member who may edit
    can delete it. Sharing one, and changing one that is shared, needs edit too.
    """
    api_key_scope = READ_WRITE
    required_action = "read"
    queryset = SavedFilter.objects.all()
    serializer_class = SavedFilterSerializer
    select_related_fields = ("inventory", "owner")

    def get_queryset(self):
        membership = Membership.objects.filter(inventory=OuterRef("inventory"), customuser=OuterRef("owner"))
        return super().get_queryset().filter(Q(owner=self.request.user) | Q(is_shared=True)).annotate(
            has_member_owner=Exists(membership),
        )

    def perform_create(self, serializer):
        if serializer.validated_data.get("is_shared"):
            self.require_role(serializer.validated_data["inventory"], "edit")
        saved = serializer.save(owner=self.request.user)
        saved.has_member_owner = True

    def perform_update(self, serializer):
        if serializer.instance.owner_id != self.request.user.pk:
            raise PermissionDenied("Only the person who created this filter can change it.")
        if serializer.validated_data.get("is_shared", serializer.instance.is_shared):
            self.require_role(serializer.instance, "edit")
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        if instance.owner_id != self.request.user.pk and instance.has_member_owner:
            raise PermissionDenied("Only the person who created this filter can delete it.")
        if instance.owner_id != self.request.user.pk:
            self.require_role(instance, "edit")
        super().perform_destroy(instance)


class ArticleAttachmentsView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """The attachments of an entry of any type: files, or links to other sites.

    POST takes either a file or a link with a name, and optionally a kind (AttachmentKind).
    An upload can carry a name for people to read. Without one, a document gets the name of its file, but an image
    stays without a name, because names like IMG_4770.jpeg say nothing and can still be personal. An empty name is
    kept empty. PATCH changes name and kind later.
    """
    api_key_scope = READ_WRITE
    required_action = READ_EDIT
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    def get_entry(self, request):
        entry_uuid = request.query_params.get("entry")
        if not entry_uuid:
            return None
        return self.require_role(get_object_or_404(
            InventoryEntry.with_archived.filter(inventory__in=self.get_accessible_inventories()), uuid=entry_uuid,
        ))

    def get(self, request):
        entry = self.get_entry(request)
        if entry is None:
            raise required_parameter("entry")
        items = entry.attachments.order_by("created_at")
        return Response(ArticleAttachmentSerializer(items, many=True, context={"request": request}).data)

    def post(self, request):
        entry = self.get_entry(request)
        if entry is None:
            raise required_parameter("entry")
        uploaded = request.FILES.get("file")
        link = str(request.data.get("link") or "").strip()
        if uploaded is None and not link:
            raise api_error(ApiError.FILE_REQUIRED, fields={"file": field_error(ApiError.FILE_REQUIRED)})
        if uploaded is not None and link:
            raise ValidationError({"link": "An attachment is either a file or a link."})
        attachment = ArticleAttachment(entry=entry, file=uploaded or "", link=link)
        attachment.kind = request.data.get("kind") or (AttachmentKind.PHOTO if attachment.is_image else AttachmentKind.OTHER)
        if "name" in request.data:
            attachment.name = clean_attachment_name(request.data["name"])
        elif uploaded is not None and not attachment.is_image:
            attachment.name = clean_attachment_name(uploaded.name)[:255]
        try:
            attachment.full_clean()
        except DjangoValidationError as error:
            raise ValidationError(get_error_detail(error)) from error
        with track_entry_changes(entry, ["attachments"]):
            attachment.save()
        return Response(ArticleAttachmentSerializer(attachment, context={"request": request}).data, status=201)

    def get_attachment(self, request):
        attachment_id = request.query_params.get("id")
        if not attachment_id:
            raise required_parameter("id")
        attachment = get_object_or_404(
            ArticleAttachment.objects.filter(not_deleted("entry__"), entry__inventory__in=self.get_accessible_inventories())
            .select_related("entry"),
            pk=attachment_id,
        )
        self.require_role(attachment.entry)
        return attachment

    def patch(self, request):
        attachment = self.get_attachment(request)
        serializer = ArticleAttachmentSerializer(
            attachment, data=request.data, partial=True, context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        with track_entry_changes(attachment.entry, ["attachments"]):
            serializer.save()
        return Response(serializer.data)

    def delete(self, request):
        attachment = self.get_attachment(request)
        with track_entry_changes(attachment.entry, ["attachments"]):
            attachment.delete()
        return Response(status=204)


class EntryPhotoBaseView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    api_key_scope = READ_WRITE
    required_action = READ_EDIT

    def get_entry(self, entry_uuid):
        return self.require_role(get_object_or_404(
            InventoryEntry.with_archived.filter(inventory__in=self.get_accessible_inventories()), uuid=entry_uuid,
        ))

    def photo_data(self, photos, many=False):
        return EntryPhotoSerializer(photos, many=many, context={"request": self.request}).data


class EntryPhotosView(EntryPhotoBaseView):
    """The further photos of an entry, after InventoryEntry.image."""
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    def get(self, request, entry_uuid):
        return Response(self.photo_data(self.get_entry(entry_uuid).photos.all(), many=True))

    def post(self, request, entry_uuid):
        entry = self.get_entry(entry_uuid)
        uploaded = request.FILES.get("image")
        if uploaded is None:
            raise api_error(ApiError.FILE_REQUIRED, fields={"image": field_error(ApiError.FILE_REQUIRED)})
        last = entry.photos.aggregate(last=Max("position"))["last"]
        photo = EntryPhoto(entry=entry, image=uploaded, position=0 if last is None else last + 1)
        try:
            # Before the transaction, since it takes a moment.
            photo.prepare()
            with track_entry_changes(entry, ["photos"]):
                photo.save()
        except DjangoValidationError as error:
            raise ValidationError(get_error_detail(error)) from error
        return Response(self.photo_data(photo), status=201)

    @transaction.atomic
    def patch(self, request, entry_uuid):
        """Sort the photos, or show or hide all of them at once."""
        entry = self.get_entry(entry_uuid)
        photos = {photo.pk: photo for photo in entry.photos.all()}
        serializer = EntryPhotosChangeSerializer(data=request.data, context={"photos": photos.values()})
        serializer.is_valid(raise_exception=True)
        if "order" in serializer.validated_data:
            for position, pk in enumerate(serializer.validated_data["order"]):
                photos[pk].position = position
            EntryPhoto.objects.bulk_update(photos.values(), ["position"])
        if "is_public" in serializer.validated_data:
            if serializer.validated_data["is_public"]:
                self.require_role(entry, "publish")
            with track_entry_changes(entry, ["photos"]):
                entry.photos.update(is_public=serializer.validated_data["is_public"])
        return Response(self.photo_data(entry.photos.all(), many=True))


class EntryPhotoView(EntryPhotoBaseView):
    """One further photo. The file itself can't be replaced."""

    def get_photo(self, entry_uuid, photo_uuid):
        return get_object_or_404(self.get_entry(entry_uuid).photos, pk=photo_uuid)

    def patch(self, request, entry_uuid, photo_uuid):
        photo = self.get_photo(entry_uuid, photo_uuid)
        serializer = EntryPhotoSerializer(photo, data=request.data, partial=True, context={"request": request})
        serializer.is_valid(raise_exception=True)
        # Not serializer.save(), which would also write the position it had when it was loaded.
        if serializer.validated_data.get("is_public"):
            self.require_role(photo.entry, "publish")
        photo.is_public = serializer.validated_data.get("is_public", photo.is_public)
        with track_entry_changes(photo.entry, ["photos"]):
            photo.save(update_fields=["is_public"])
        return Response(self.photo_data(photo))

    def delete(self, request, entry_uuid, photo_uuid):
        photo = self.get_photo(entry_uuid, photo_uuid)
        with track_entry_changes(photo.entry, ["photos"]):
            photo.delete()
        return Response(status=204)


class EntryMainPhotoView(EntryPhotoBaseView):
    """Make a further photo the image of the entry. The former image becomes a further photo that isn't public."""
    api_key_scope = "write"

    def post(self, request, entry_uuid, photo_uuid):
        entry = self.get_entry(entry_uuid)
        try:
            photo = get_object_or_404(entry.photos, pk=photo_uuid)
            with track_entry_changes(entry):
                photo.make_main()
        except (DjangoValidationError, OSError) as error:
            # The former image is missing or broken.
            raise api_error(ApiError.INVALID_IMAGE, fields={"image": field_error(ApiError.INVALID_IMAGE)}) from error
        entry.refresh_from_db()
        return Response({
            "image": InventoryEntrySerializer(entry, context={"request": request}).data["image"],
            "photos": self.photo_data(entry.photos.all(), many=True),
        })


# region History

class HistoryAPIView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Changes, newest first. limit says how many (up to 100), before continues after the ID of the last one."""
    api_key_scope = "read"
    required_action = "history"
    MAX_LIMIT = 100

    @cached_property
    def images(self):
        return ProfileImages(self.request)

    def number(self, name, default, highest=None):
        value = self.request.query_params.get(name, default)
        if value is None:
            return None
        try:
            number = int(value)
        except ValueError:
            raise invalid_parameter(name) from None
        if number < 1 or number >= 2**63 or (highest and number > highest):
            raise invalid_parameter(name)
        return number

    def page(self, rows):
        limit, before = self.number("limit", 20, self.MAX_LIMIT), self.number("before", None)
        found = history_data((rows.filter(pk__lt=before) if before else rows)[:limit + 1], self.images)
        return {"results": found[:limit], "more": len(found) > limit, "is_recording": is_recording()}


class EntryHistoryView(HistoryAPIView):
    """The history of one entry, with who created it and who changed it last."""

    def get(self, request, entry_uuid):
        entries = InventoryEntry.with_archived.filter(inventory__in=self.get_accessible_inventories())
        self.require_role(get_object_or_404(entries, uuid=entry_uuid))
        # It can have been in other inventories before.
        rows = visible_history(self.get_accessible_inventories("history")).filter(entry_uuid=entry_uuid)
        return Response({**self.page(rows), **summary(rows, self.images)})


class InventoryHistoryView(HistoryAPIView):
    """The history of all entries of an inventory, also of deleted ones. kind and user (a UUID) filter it."""
    required_action = "inventory_history"

    def get(self, request, inventory_uuid):
        rows = visible_history([self.get_inventory(request, inventory_uuid)])
        everybody = people(rows)
        if kind := request.query_params.get("kind"):
            if kind not in ENTRY_EVENT_KINDS:
                raise invalid_parameter("kind")
            rows = rows.filter(kind=kind)
        if user := validate_inventory_uuid_param(request.query_params.get("user"), "user"):
            rows = rows.filter(user__uuid=user)
        page = self.page(rows)
        # Which of these entries still have a page, and where a shelf is shown.
        found = InventoryEntry.with_archived.filter(pk__in={row["entry"] for row in page["results"]}, inventory=inventory_uuid)
        existing = {str(pk): str(parent) if parent else None for pk, parent in found.values_list("pk", "parent")}
        for row in page["results"]:
            row["exists"] = row["entry"] in existing
            row["parent"] = existing.get(row["entry"])
        return Response({**page, "people": everybody})

# endregion History


# region Pieces

class PiecesAPIView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Pieces with their own serial number. Everyone who can access the article sees them, changing them needs edit.

    Every answer except that of a DELETE is the state of the whole article, because most changes also change its stock:
    {"quantity", "field_serial_number", "pieces": [{uuid, entry, serial_number, note, gone_at, created_at,
    other_entries: [{uuid, name, type}]}]}. field_serial_number is the value of the category field, which the first
    pieces take over. other_entries are entries of the inventory with the same serial number.
    """
    api_key_scope = READ_WRITE
    required_action = READ_EDIT

    def get_entry_id(self, entry_uuid):
        entries = InventoryEntry.with_archived.filter(inventory__in=self.get_accessible_inventories(), type="article")
        return self.require_role(get_object_or_404(entries, uuid=entry_uuid)).pk

    def get_piece(self, piece_uuid):
        piece = get_object_or_404(
            Piece, not_deleted("entry__"), uuid=piece_uuid, entry__inventory__in=self.get_accessible_inventories(),
        )
        self.require_role(piece.entry)
        return piece

    @contextmanager
    def locked_entry(self, entry_id):
        """The article, locked. Someone else can have moved it to another inventory since its id was looked up."""
        with locked_entries([entry_id]) as entries:
            entry = entries.get(entry_id)
            if entry is None:
                raise Http404
            yield self.require_role(entry)

    @staticmethod
    def state(entry, status=200):
        pieces = list(entry.pieces.all())
        elsewhere = same_numbers_elsewhere(entry, pieces)
        field_values = field_serial_numbers(entry)
        return Response({
            "quantity": entry.quantity,
            "field_serial_number": field_values[0].serial_number if field_values else None,
            "pieces": [
                {**PieceSerializer(piece).data, "other_entries": elsewhere.get(piece.serial_number_key, [])}
                for piece in pieces
            ],
        }, status=status)

    def flag(self, name):
        """An optional boolean of the request body that is on by default."""
        if not isinstance(self.request.data, Mapping):
            raise invalid_parameter(name)
        try:
            return BooleanField().run_validation(self.request.data.get(name, True))
        except ValidationError:
            raise invalid_parameter(name) from None


class EntryPiecesView(PiecesAPIView):
    def get(self, request, entry_uuid):
        return self.state(InventoryEntry.with_archived.get(pk=self.get_entry_id(entry_uuid)))

    def post(self, request, entry_uuid):
        entry_id = self.get_entry_id(entry_uuid)
        serializer = AddPiecesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with self.locked_entry(entry_id) as entry:
            add_pieces(entry, **serializer.validated_data)
            return self.state(entry, status=201)


class PieceView(PiecesAPIView):
    def patch(self, request, piece_uuid):
        entry_id = self.get_piece(piece_uuid).entry_id
        with self.locked_entry(entry_id) as entry:
            piece = self.get_piece(piece_uuid)
            serializer = PieceSerializer(piece, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            values = {"serial_number": piece.serial_number, "note": piece.note, **serializer.validated_data}
            edit_piece(piece, **values)
            return self.state(entry)

    def delete(self, request, piece_uuid):
        """Delete the record of a piece for good. The stock doesn't change."""
        delete_piece(self.get_piece(piece_uuid))
        return Response(status=204)


class PieceGoneView(PiecesAPIView):
    def post(self, request, piece_uuid):
        change = self.flag("change_stock")
        entry_id = self.get_piece(piece_uuid).entry_id
        with self.locked_entry(entry_id) as entry:
            require_present(entry)
            mark_gone(entry, piece_uuid, lower_stock=change)
            return self.state(entry)


class PieceBackView(PiecesAPIView):
    def post(self, request, piece_uuid):
        change = self.flag("change_stock")
        entry_id = self.get_piece(piece_uuid).entry_id
        with self.locked_entry(entry_id) as entry:
            require_present(entry)
            mark_back(entry, piece_uuid, raise_stock=change)
            return self.state(entry)

# endregion Pieces


class EntryStockView(PiecesAPIView):
    """Take or add pieces of an article: {"change": -2, "gone": [<piece uuid>], "back": []}.

    The change is relative, so two people who take one at the same moment take two. gone names recorded pieces among
    those taken, back recorded pieces among those added; both are optional. Taking more than there is changes nothing
    and answers 409 with the current quantity. The answer is the state of the article, see PiecesAPIView.
    """
    # Adding, and naming recorded pieces, needs edit, see adjust_stock_as().
    required_action = "take_stock"

    def post(self, request, entry_uuid):
        entry_id = self.get_entry_id(entry_uuid)
        serializer = StockChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with entry_changes_by(request.user), self.locked_entry(entry_id) as entry:
            require_present(entry)
            adjust_stock_as(request.user, entry, **serializer.validated_data)
            return self.state(entry)


class EntryMoveView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Move an entry with everything in it: {"parent": <uuid or null>, "expected_parent": <uuid or null>}.

    With expected_parent, which is optional, the entry only moves if it is there now; otherwise the answer is a 409.
    Moving it to where it is already changes nothing. The answer is {"uuid", "parent", "previous_parent"}.
    """
    api_key_scope = READ_WRITE
    required_action = "edit"

    def post(self, request, entry_uuid):
        serializer = MoveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data["parent"]
        entries = InventoryEntry.with_archived.filter(inventory__in=self.get_accessible_inventories())
        # Before the lock, which writes, and again behind it, because the entry can be in another inventory by then.
        self.require_role(get_object_or_404(entries, pk=entry_uuid))
        with entry_changes_by(request.user), locked_entries([entry_uuid]):
            entry = self.require_role(get_object_or_404(entries, pk=entry_uuid))
            require_present(entry)
            parent = InventoryEntry.objects.filter(pk=target, inventory__in=self.get_accessible_inventories()).first() if target else None
            if target and parent is None:
                raise invalid_parameter("parent")
            previous = entry.parent_id
            move_entry(entry, parent, serializer.validated_data.get("expected_parent", ANYWHERE))
        return Response({"uuid": entry.pk, "parent": target, "previous_parent": previous})


class SearchView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """
    Search for entries of all types.

    - inventory: the UUID of an inventory, or "all" for every inventory of the user. Required.
    - q: words that all have to be in the name, description, identifier, label code, a barcode, a serial number or a
      text field of an entry, in any order. Capitals and umlauts don't matter. Required without a filter and without limit.
    - manufacturer, category, tag: names to filter by. Each can be there several times: more manufacturers or
      categories widen the choice, more tags narrow it. An empty name stands for entries without one.
    - type: area, shelf, box or article. More types widen the choice.
    - status: active, broken, lost, sold, given_away or disposed. More statuses widen the choice. Without one, archived
      entries are left out, and with limit the answer counts those that match as ``archived``.
    - within: the UUID of an entry. Finds it and everything below it.
    - place: articles that are in no box (no_box), directly in an area (direct) or nowhere (none).
    - stock: low, zero, tracked, untracked or unnumbered, with more in stock than there are serial numbers.
    - quantity.from, quantity.to: the quantity of articles, included.
    - created.from, created.to, updated.from, updated.to: days, included. created.days, updated.days: the last days.
    - image, attachment: true or false.
    - field.<key>.from, field.<key>.to: a date or number, included. field.<key>.days: dates from today to this many
      days from now. field.<key>.is: true, false or an option of a select field; more options widen the choice.
      field.<key>.empty: true finds articles that have this field but no value.
    - The filters of enabled modules, see modules/entry_filters.py.
    - sort: a column to sort by, or -column for the other direction. See entry_columns.py for the columns. Without it,
      entries with all words in their name come first, then it goes by name.
    - columns: columns to add to each result as {"columns": {column: value}}. Can be there several times.
    - limit (up to 100) and offset: answer with {"count", "results", "filters"} instead of a list. filters has the
      choices for each filter as [{key, name, count}], where count is the number of entries it leaves.

    Each result has serial_numbers: those with one of the words, as {serial_number, piece, gone}. piece is null for a
    number in the category field. The list is empty if only other texts match.
    """
    api_key_scope = "read"
    required_action = "read"
    MAX_LIMIT = 100
    PARAMETERS = frozenset(("inventory", "q", "limit", "offset", "sort", "columns", *FILTERS))
    MAX_COLUMNS = 100

    def get(self, request, *args, **kwargs):
        paged = "limit" in request.query_params
        entries, found, choices, archived = self.find(paged)
        if not paged:
            return Response(self.serialize(entries, found))
        limit = self.get_number("limit", 1, self.MAX_LIMIT)
        offset = self.get_number("offset", 0)
        return Response({
            "count": len(found), "results": self.serialize(entries, found[offset:offset + limit]), "filters": choices,
            "archived": archived,
        })

    def find(self, paged):
        """The queryset that was searched, the ids of what was found, the choices of the filters and how many archived
        entries match that are left out."""
        params = self.request.query_params
        text = params.get("q", "").strip()
        filters = {name: params.getlist(name) for name in FILTERS}
        for name, known in (("type", InventoryEntryType.values), ("status", EntryStatus.values)):
            if any(value not in known for value in filters[name]):
                raise invalid_parameter(name)
        sort = params.get("sort", "")
        if sort and not is_column(sort.removeprefix("-")):
            raise invalid_parameter("sort")
        inventories = self.get_searched_inventories()
        entries = InventoryEntry.with_archived.filter(inventory__in=inventories)
        only, used = filter_entries(self.request.user, inventories, entries, params)
        for name in params:
            # Without the filter of a disabled module, for example, there would be more results than asked for.
            if name not in self.PARAMETERS and name not in used and any(params.getlist(name)):
                raise invalid_parameter(name)
        if not text and not paged and only is None and not any(filters.values()):
            raise required_parameter("q")
        found, choices, archived = search_entries(entries, text, filters, with_choices=paged, only=only)
        if sort:
            found = sort_by_column(entries, found, sort.removeprefix("-"), descending=sort.startswith("-"))
        return entries, found, choices, archived

    def get_columns(self):
        columns = list(dict.fromkeys(self.request.query_params.getlist("columns")))
        if len(columns) > self.MAX_COLUMNS or not all(map(is_column, columns)):
            raise invalid_parameter("columns")
        return columns

    def get_searched_inventories(self):
        inventory = self.request.query_params.get("inventory")
        if inventory == "all":
            return self.get_accessible_inventories()
        inventory = validate_inventory_uuid_param(inventory)
        if not inventory:
            raise required_parameter("inventory")
        return self.get_accessible_inventories().filter(uuid=inventory)

    def get_number(self, name, minimum, maximum=None):
        value = self.request.query_params.get(name, str(minimum))
        # isdecimal() also accepts digits of other scripts, which int() can read. Long numbers are no use here.
        if not value.isdecimal() or len(value) > 9 or int(value) < minimum or (maximum and int(value) > maximum):
            raise invalid_parameter(name, minimum=minimum, **({"maximum": maximum} if maximum else {}))
        return int(value)

    def serialize(self, searched, ids):
        viewset = InventoryEntryViewSet
        columns = self.get_columns()
        words = Words(self.request.query_params.get("q", ""))
        entries = {}
        serial_numbers = {}
        # SQLite allows a limited number of values in a query.
        for start in range(0, len(ids), 500):
            entries.update(
                InventoryEntry.with_archived.filter(pk__in=ids[start:start + 500])
                .select_related(*viewset.select_related_fields).prefetch_related(*viewset.prefetch_related_fields)
                .in_bulk()
            )
            if words:
                serial_numbers.update(serial_numbers_of(ids[start:start + 500]))
        # An entry may have been deleted since the search.
        found = [entries[pk] for pk in ids if pk in entries]
        results = InventoryEntrySerializer(found, many=True, context={"request": self.request}).data
        for entry, result in zip(found, results, strict=True):
            result["serial_numbers"] = [
                match for match in serial_numbers.get(entry.pk, []) if words.any_in(match["serial_number"])
            ]
        if columns:
            values = column_values(searched, columns)
            for entry, result in zip(found, results, strict=True):
                result["columns"] = {column: values[column].get(entry.pk) for column in columns}
        return results


class SearchExportView(SearchView):
    """All results of a search as CSV. Takes the parameters of the search; columns has at least one column."""

    def get(self, request, *args, **kwargs):
        columns = self.get_columns()
        if not columns:
            raise required_parameter("columns")
        entries, found, *_ = self.find(paged=False)
        return csv_response(entries, found, columns)


class SearchFiltersView(SearchView):
    """What the search can filter by besides names: areas, fields and the filters of modules. inventory as there."""

    def get(self, request, *args, **kwargs):
        return Response(available_filters(request.user, self.get_searched_inventories()))


# region QR/ BARCODE VIEWS

class CodeLookupView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Find the entries for a scanned code: a label code, an entry identifier, a product barcode or a serial number.

    POST body:
    - label_code: for a label code scan URL (/i/<label_code>). Only label codes are searched; separators,
      lowercase and the letters Crockford reads as digits are accepted. Not combined with identifier.
    - identifier: the scanned code. Required without label_code. A valid label code (correct check character)
      is looked up as one first, then as an identifier, then as a barcode and a serial number.
    - inventory_identifier: for a scan URL (/i/<inventory_identifier>/<identifier>), which names
      its inventory. Only this inventory's identifiers are searched. An unknown inventory and one the user
      is not a member of get the same 404, which does not reveal whether it exists.
    - inventory or inventory_uuid: for a bare code, which does not name its inventory. It's searched first,
      then all other inventories the user can access.

    Response: {"matches": [{uuid, identifier, name, type, inventory: {uuid, name}, status, status_on, archived, matched_by}]}, where
    matched_by is "label_code", "identifier", "barcode" or "serial_number". A label code and an identifier are
    unique, so they come back alone. A barcode and a serial number can be on several entries, and one number can be
    both, so all of them come back: archived entries last, barcodes before serial numbers, and within each kind
    those of the given inventory first. A match by serial number also has serial_number: {serial_number, piece, gone},
    where piece is null for a number in the category field. No match is a 404, with the code entry_in_trash and the entry
    in its params if the label is of something that was deleted.
    """
    api_key_scope = "read"
    required_action = "read"

    MAX_MATCHES = 50

    def post(self, request, *args, **kwargs):
        accessible_inventories = self.get_accessible_inventories()
        label_code = str(request.data.get("label_code", "")).strip()
        if label_code:
            item = self.find_by_label_code(label_code, accessible_inventories)
            if item is None:
                raise self.nothing_found(label_code, accessible_inventories)
            return Response({"matches": [self.serialize_match(item, "label_code")]})

        code = str(request.data.get("identifier", "")).strip()
        if not code:
            raise required_parameter("identifier")

        inventory_identifier = str(request.data.get("inventory_identifier", "")).strip()
        label_match = None if inventory_identifier else self.find_by_label_code(code, accessible_inventories)

        if label_match is not None:
            matches = [(label_match, "label_code")]
        elif inventory_identifier:
            item = self.find_by_inventory_and_identifier(code, inventory_identifier, accessible_inventories)
            matches = [(item, "identifier")] if item else []
        else:
            preferred_inventory = self.preferred_inventory(request)
            item = self.find_by_bare_identifier(code, accessible_inventories, preferred_inventory)
            if item is None:
                found = [
                    self.serialize_match(entry, "barcode")
                    for entry in self.find_by_barcode(code, accessible_inventories, preferred_inventory)
                ] + self.find_by_serial_number(code, accessible_inventories, preferred_inventory)
                if not found:
                    raise self.nothing_found(code, accessible_inventories)
                return Response({"matches": sorted(found, key=lambda match: match["archived"])})
            matches = [(item, "identifier")]

        if not matches:
            raise self.nothing_found(code, accessible_inventories, inventory_identifier)
        return Response({"matches": [self.serialize_match(entry, matched_by) for entry, matched_by in matches]})

    def nothing_found(self, code, accessible_inventories, inventory_identifier=""):
        """The error for a code that no entry has. Members hear if they deleted the entry, everybody else doesn't."""
        deleted = InventoryEntry.everything.filter(inventory__in=accessible_inventories, trashed_at__isnull=False)
        if inventory_identifier:
            with_code = Q(identifier__iexact=code, inventory__identifier__iexact=inventory_identifier)
        else:
            with_code = Q(label__code=normalize_label_code(code) or "-") | Q(identifier__iexact=code)
        entry = deleted.filter(with_code).select_related("inventory").first()
        if entry is None:
            return api_error(ApiError.CODE_NOT_FOUND)
        return api_error(ApiError.ENTRY_IN_TRASH, params={
            "uuid": str(entry.pk), "name": entry.name,
            "inventory": {"uuid": str(entry.inventory_id), "name": entry.inventory.name},
            "can_restore": may(self.request.user, entry.inventory, "delete"),
        })

    @staticmethod
    def preferred_inventory(request):
        value = request.data.get("inventory") or request.data.get("inventory_uuid")
        try:
            return uuid.UUID(str(value)) if value else None
        except ValueError:
            return None

    # Identifiers are case-sensitive, so an exact match always wins. Without one, a case-insensitive match
    # is used if it's the only one, so labels printed before `manage.py uppercase_identifiers` keep working.

    @staticmethod
    def only_match(queryset):
        matches = list(queryset[:2])
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def find_by_label_code(value, accessible_inventories):
        """The entry with this label code, or None. A code that fails its check is never looked up."""
        code = normalize_label_code(value)
        if code is None:
            return None
        label = (
            Label.objects.filter(not_deleted("entry__"), code=code, entry__inventory__in=accessible_inventories)
            .select_related("entry__inventory")
            .first()
        )
        return label.entry if label else None

    @classmethod
    def find_by_inventory_and_identifier(cls, code, inventory_identifier, accessible_inventories):
        entries = InventoryEntry.with_archived.filter(inventory__in=accessible_inventories).select_related("inventory")
        item = entries.filter(inventory__identifier=inventory_identifier, identifier=code).first()
        if item is not None:
            return item
        inventory = cls.only_match(accessible_inventories.filter(identifier__iexact=inventory_identifier))
        return cls.only_match(entries.filter(inventory=inventory, identifier__iexact=code)) if inventory else None

    @classmethod
    def find_by_bare_identifier(cls, code, accessible_inventories, preferred_inventory):
        entries = InventoryEntry.with_archived.filter(inventory__in=accessible_inventories).select_related("inventory")
        exact = entries.filter(identifier=code)
        loose = entries.filter(identifier__iexact=code)
        if preferred_inventory:
            item = exact.filter(inventory__uuid=preferred_inventory).first()
            if item is not None:
                return item
        item = exact.first()
        if item is not None:
            return item
        if preferred_inventory:
            item = cls.only_match(loose.filter(inventory__uuid=preferred_inventory))
            if item is not None:
                return item
        return cls.only_match(loose)

    @classmethod
    def find_by_barcode(cls, code, accessible_inventories, preferred_inventory):
        # Barcodes are stored normalized per type, so try every normalized form of the scanned code.
        candidates = {code} | {normalize(kind, code) for kind in BarcodeKind.values}
        entries = InventoryEntry.with_archived.filter(inventory__in=accessible_inventories, barcodes__value__in=candidates)
        return cls.preferred_first(entries.distinct(), preferred_inventory)

    @classmethod
    def find_by_serial_number(cls, code, accessible_inventories, preferred_inventory):
        found = find_serial_numbers(accessible_inventories, code)
        entries = cls.preferred_first(InventoryEntry.with_archived.filter(pk__in=found), preferred_inventory)
        return [
            {**cls.serialize_match(entry, "serial_number"), "serial_number": found[entry.pk][0]} for entry in entries
        ]

    @classmethod
    def preferred_first(cls, entries, preferred_inventory):
        return list(
            entries.select_related("inventory")
            .annotate(
                preferred=Case(When(inventory__uuid=preferred_inventory, then=0), default=1),
                # What is still there comes first.
                is_archived=Case(When(visible(), then=0), default=1),
            )
            .order_by("is_archived", "preferred", "name", "uuid")[:cls.MAX_MATCHES]
        )

    @staticmethod
    def serialize_match(entry, matched_by):
        return {
            "uuid": str(entry.uuid),
            "identifier": entry.identifier,
            "name": entry.name,
            "type": entry.type,
            "inventory": {"uuid": str(entry.inventory.uuid), "name": entry.inventory.name},
            "status": entry.status,
            "status_on": entry.status_on,
            "archived": entry.archived,
            "matched_by": matched_by,
        }

class QrCodeSettingsView(StandardOrAPIKeyAuthMixin, APIView):
    """Whether printed QR codes hold a URL, and which origin it points at.

    The code page shows it before printing: labels stop working if that address changes.
    """
    api_key_scope = "read"
    permission_classes = (IsAuthenticated,)

    def get(self, request, *args, **kwargs):
        base_url = scan_base_url()
        include_url = InstanceSettings.get_solo().qr_codes_include_url and bool(base_url)
        return Response({"include_url": include_url, "base_url": base_url if include_url else ""})


class SelectedEntriesMixin:
    """Resolve the entries selected on the code page, in the order given. The role has to allow it for each of them."""

    def selected_entries(self, item_uuids):
        accessible = self.get_accessible_inventories()
        entries = []
        invalid_uuids = []
        for raw_uuid in item_uuids:
            try:
                item_uuid = uuid.UUID(str(raw_uuid))
            except (ValueError, AttributeError):
                invalid_uuids.append(str(raw_uuid))
                continue

            match = InventoryEntry.with_archived.filter(
                uuid=item_uuid,
                inventory__in=accessible,
            ).select_related("inventory").first()
            if match is None:
                invalid_uuids.append(str(raw_uuid))
            else:
                entries.append(match)
        for inventory in {entry.inventory for entry in entries}:
            self.require_role(inventory)
        return entries, invalid_uuids


class CodePdfView(SelectedEntriesMixin, StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Code sheets as PDF.

    name: true (the default) prints the name shortened to the cell in the tape font, false prints
    none. A name with characters the font can't draw is left out of its label.
    check_only: true returns {"unprintable": [{uuid, name, characters}]}, the entries whose names are
    left out, and creates neither label codes nor a PDF.
    """

    api_key_scope = "read"
    required_action = "edit"
    page_sizes: ClassVar[dict[str, tuple[str, int, int]]] = {
        "a4": ("A4", 210, 297),
        "a5": ("A5", 148, 210),
        "letter": ("Letter", 216, 279),
    }
    code_types = ("qr", "barcode")
    layouts = ("horizontal", "vertical")
    error_corrections = ("M", "L")

    def post(self, request, *args, **kwargs):
        item_uuids = request.data.get("uuids")
        # Per print job, never stored. A label code is created for entries that don't have one yet.
        content = request.data.get("content", CONTENT_LABEL_CODE)
        # Overrides the inventory's default grouping for this print job only, e.g. to suit the label size.
        grouping = request.data.get("grouping") or None
        code_type = request.data.get("code_type", "qr")
        page_size_name = str(request.data.get("size", "a4")).lower()
        layout = request.data.get("layout", "vertical")
        error_correction = request.data.get("error_correction", "M")
        name = request.data.get("name", True)
        check_only = request.data.get("check_only", False)

        if not isinstance(item_uuids, list) or not item_uuids:
            raise invalid_parameter("uuids")
        for option, value in (("name", name), ("check_only", check_only)):
            if not isinstance(value, bool):
                raise invalid_parameter(option)
        if code_type not in self.code_types:
            raise invalid_parameter("code_type", allowed=list(self.code_types))
        if page_size_name not in self.page_sizes:
            raise invalid_parameter("size", allowed=list(self.page_sizes))
        if layout not in self.layouts:
            raise invalid_parameter("layout", allowed=list(self.layouts))
        if error_correction not in self.error_corrections:
            raise invalid_parameter("error_correction", allowed=list(self.error_corrections))
        if content not in CONTENTS:
            raise invalid_parameter("content", allowed=list(CONTENTS))
        if grouping is not None and grouping not in LabelCodeGrouping.values:
            raise invalid_parameter("grouping", allowed=list(LabelCodeGrouping.values))

        entries, invalid_uuids = self.selected_entries(item_uuids)
        if invalid_uuids:
            raise api_error(ApiError.INACCESSIBLE_ITEMS, params={"uuids": invalid_uuids})
        if check_only:
            seen: set[uuid.UUID] = set()
            unprintable = []
            for entry in entries:
                if entry.uuid in seen:
                    continue
                seen.add(entry.uuid)
                characters = unprintable_characters(normalized_name(entry.name))
                if characters:
                    unprintable.append({"uuid": str(entry.uuid), "name": entry.name, "characters": characters})
            return Response({"unprintable": unprintable})

        if content == CONTENT_LABEL_CODE:
            for entry in entries:
                get_or_create_label(entry)

        pdf_buffer = generate_codes_pdf(
            [(entry, entry.type) for entry in entries],
            code_type,
            page_size_name,
            layout,
            error_correction=error_correction,
            use_urls=InstanceSettings.get_solo().qr_codes_include_url,
            content=content,
            grouping=grouping,
            name=name,
        )
        response = FileResponse(pdf_buffer, content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="openinvento-codes.pdf"'
        return response


class ContentsPdfView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """The contents of a box, shelf or area as PDF, with the label code of the container as QR code.

    Creates the container's label code on first use, like printing its label. Entries in the list never get one.
    lang sets the language of the fixed texts. Without it, or with an unknown one, they are English.
    """
    # Like the code sheets: it only prints, although the container gets its label code on the way.
    api_key_scope = "read"
    required_action = "edit"

    def post(self, request, entry_uuid, *args, **kwargs):
        if not isinstance(request.data, Mapping):
            raise api_error(ApiError.VALIDATION_ERROR)
        size = str(request.data.get("size", "a4")).lower()
        first_level_only = request.data.get("first_level_only", False)
        if size not in PAGE_SIZES:
            raise invalid_parameter("size", allowed=list(PAGE_SIZES))
        if not isinstance(first_level_only, bool):
            raise invalid_parameter("first_level_only")
        images = request.data.get("images", False)
        if not isinstance(images, bool):
            raise invalid_parameter("images")

        container = get_object_or_404(
            InventoryEntry.with_archived.select_related("inventory"),
            uuid=entry_uuid,
            type__in=CONTAINER_TYPES,
            inventory__in=self.get_accessible_inventories(),
        )
        self.require_role(container)
        get_or_create_label(container)
        pdf_buffer = generate_contents_pdf(
            container,
            size,
            first_level_only=first_level_only,
            images=images,
            language=str(request.data.get("lang", "")).lower(),
            use_urls=InstanceSettings.get_solo().qr_codes_include_url,
        )
        response = FileResponse(pdf_buffer, content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="openinvento-contents.pdf"'
        return response


class LabelPrinterOptionsView(StandardOrAPIKeyAuthMixin, APIView):
    """The tapes that labels can be rendered for, each with the layouts that fit on it."""

    api_key_scope = "read"

    def get(self, request, *args, **kwargs):
        return Response({
            "default_media": DEFAULT_MEDIA,
            "max_labels": MAX_LABELS,
            "media": [
                {
                    "id": media_id,
                    "system": media.system,
                    "width_mm": media.width_mm,
                    "dpi": media.dpi,
                    "layouts": list(media.layouts),
                }
                for media_id, media in MEDIA.items()
            ],
        })


class LabelPrinterView(SelectedEntriesMixin, StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Labels for label printers as PNG images in printer dots: one entry gives a PNG, several a ZIP.

    The image can be printed through the operating system's printer driver, and later label
    printer drivers can send it straight to the printer. Each label gets the highest error
    correction that fits; a single PNG names it in the X-Label-Error-Correction header.

    content and grouping work as for the PDF: by default the label holds the entry's label code,
    created on first print. With preview, nothing is created: an entry without a label code gets a
    sample code, which has the same length, so the preview has the real size.

    contents adds the names of what is in a box, shelf or area, as many as fit.
    """
    api_key_scope = "read"
    required_action = "edit"

    def post(self, request, *args, **kwargs):
        # A JSON body can also be a list or a plain value, which has no fields to read.
        if not isinstance(request.data, Mapping):
            raise api_error(ApiError.VALIDATION_ERROR)
        options = read_label_options(request.data)
        preview = request.data.get("preview", False)
        item_uuids = read_label_uuids(request.data)
        if not isinstance(preview, bool):
            raise invalid_parameter("preview")

        entries, invalid_uuids = self.selected_entries(item_uuids)
        if invalid_uuids:
            raise api_error(ApiError.INACCESSIBLE_ITEMS, params={"uuids": invalid_uuids})

        layout, media = options.layout, options.media
        try:
            contents = make_labels(
                entries, options, InstanceSettings.get_solo().qr_codes_include_url, preview=preview,
            )
            if len(contents) == 1:
                label = render_label(contents[0], layout, media)
                response = HttpResponse(png(label, media), content_type="image/png")
                response["Content-Disposition"] = 'attachment; filename="openinvento-label.png"'
                response["X-Label-Error-Correction"] = label.error_correction
            else:
                response = HttpResponse(labels_zip(contents, layout, media), content_type="application/zip")
                response["Content-Disposition"] = 'attachment; filename="openinvento-labels.zip"'
        except LabelError as error:
            raise label_error(error) from error
        return response


# endregion QR/ BARCODE VIEWS

# region Magic inventoy import/ barcode lookup

class BarcodeProductLookupView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Look up a scanned product through the inventory's configured catalog provider."""
    api_key_scope = "read"
    required_action = "edit"

    def post(self, request):
        barcode = str(request.data.get("barcode", "")).strip()
        inventory_uuid = request.data.get("inventory")
        if not barcode or len(barcode) > 80:
            raise invalid_parameter("barcode")
        try:
            uuid.UUID(str(inventory_uuid))
        except (ValueError, TypeError, AttributeError):
            inventory_uuid = None
        inventory = self.get_accessible_inventories().filter(uuid=inventory_uuid).first() if inventory_uuid else None
        if inventory is None:
            raise api_error(ApiError.INVENTORY_NOT_ACCESSIBLE)
        self.require_role(inventory)
        from third_party_providers.models import ThirdPartyProvider
        provider_uuid = request.data.get("provider")
        try:
            provider_uuid = uuid.UUID(str(provider_uuid)) if provider_uuid else None
        except (ValueError, TypeError, AttributeError):
            provider_uuid = None
        configured_provider = ThirdPartyProvider.objects.filter(
            uuid=provider_uuid, inventory__uuid=inventory_uuid, type="barcode_lookup", provider__in=BARCODE_LOOKUP_ADAPTERS
        ).first() if provider_uuid else None
        if configured_provider is None:
            raise api_error(ApiError.PROVIDER_NOT_CONFIGURED, params={"type": "barcode_lookup"})
        try:
            product = BARCODE_LOOKUP_ADAPTERS[configured_provider.provider](barcode)
        except CatalogUnavailable as error:
            raise api_error(
                ApiError.UPSTREAM_UNREACHABLE, str(error), params={"service": configured_provider.provider}
            ) from None
        if product is None:
            raise api_error(ApiError.PRODUCT_NOT_FOUND)
        return Response({"barcode": barcode, **product})

class MagicArticleImportView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """Analyze an uploaded image and return article-shaped drafts for review."""
    api_key_scope = "write"
    required_action = "edit"
    parser_classes = (MultiPartParser, FormParser)

    def post(self, request):
        image = request.FILES.get("image")
        if image is None:
            raise required_parameter("image")
        if image.content_type not in {"image/jpeg", "image/png"}:
            raise api_error(ApiError.INVALID_IMAGE, fields={"image": field_error(ApiError.INVALID_IMAGE)})

        from PIL import Image, UnidentifiedImageError
        try:
            with Image.open(image) as probe:
                probe.verify()
                if probe.format not in {"JPEG", "PNG"}:
                    raise UnidentifiedImageError
            image.seek(0)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
            raise api_error(ApiError.INVALID_IMAGE, fields={"image": field_error(ApiError.INVALID_IMAGE)})
            
        
        if image.size > settings.MAX_FILE_SIZE:
            raise api_error(ApiError.FILE_TOO_LARGE, fields={"image": field_error(ApiError.FILE_TOO_LARGE)})
        try:
            inventory_uuid = validate_inventory_uuid_param(request.data.get("inventory"))
        except ValidationError:
            inventory_uuid = None
        inventory = self.get_accessible_inventories().filter(uuid=inventory_uuid).first() if inventory_uuid else None
        if inventory is None:
            raise api_error(ApiError.INVENTORY_NOT_ACCESSIBLE, fields={"inventory": field_error(ApiError.INVENTORY_NOT_ACCESSIBLE)})
        self.require_role(inventory)

        from third_party_providers.models import ThirdPartyProvider
        provider_uuid = request.data.get("provider")
        try:
            provider_uuid = uuid.UUID(str(provider_uuid)) if provider_uuid else None
        except (ValueError, TypeError, AttributeError):
            provider_uuid = None
        configured_provider = ThirdPartyProvider.objects.filter(
            uuid=provider_uuid, inventory__uuid=inventory_uuid, type="object_detection_llm"
        ).first() if provider_uuid else None
        if configured_provider is None:
            raise api_error(ApiError.PROVIDER_NOT_CONFIGURED, params={"type": "object_detection_llm"})

        provider, api_key = configured_provider.provider, configured_provider.api_key
        if provider == "gemini" and not api_key:
            raise api_error(ApiError.PROVIDER_API_KEY_MISSING, params={"provider": "gemini"})

        suffix = ".png" if image.content_type == "image/png" else ".jpg"
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temporary_image:
                temporary_path = temporary_image.name
                for chunk in image.chunks():
                    temporary_image.write(chunk)

            from ai_features.object_detection.main import analyze_image_to_json_objects
            result = analyze_image_to_json_objects(
                provider,
                temporary_path,
                api_key=api_key,
                model=configured_provider.model_name or None,
            )

            if not isinstance(result, dict) or not isinstance(result.get("objects"), list):
                raise ValueError("Image analysis returned an invalid response.")
            articles = []
            for item in result.get("objects", []):
                try:
                    quantity = max(1, int(item.get("quantity", 1)))
                except (TypeError, ValueError):
                    quantity = 1
                detected_icon = item.get("icon")
                articles.append({
                    "name": str(item.get("name", "")).strip()[:100],
                    "description": str(item.get("description", "")).strip()[:750],
                    "quantity": quantity,
                    "icon": detected_icon if isinstance(detected_icon, str) and detected_icon in ARTICLE_LUCIDE_ICONS else "Package",
                    "area": None,
                    "shelf": None,
                    "box": None,
                    "category": None,
                    "stock_tracking": False,
                })
            return Response({"articles": [article for article in articles if article["name"]]})
        except Exception:
            logger.exception("Error during magic article import")
            raise api_error(ApiError.IMAGE_ANALYSIS_FAILED) from None
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.unlink(temporary_path)

# endregion Magic inventoy import

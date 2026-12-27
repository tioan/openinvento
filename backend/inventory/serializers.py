import re
import uuid
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.fields import get_error_detail
from rest_framework.reverse import reverse

from account_auth.role_views import declared_action
from account_auth.roles import inventories_for, require
from openinvento.api_errors import ApiError, api_error, field_error
from openinvento.changed_fields import ChangedFieldsMixin, save_changed

from .barcodes import BarcodeKind, detect_kind, is_valid, normalize
from .deleting import leave_deleted_behind, require_unused
from .duplicate import CONTENTS_CHOICES, MAX_COPIES, NO_CONTENTS
from .entry_events import (
    entry_changes_by,
    publish_entry_created,
    track_entry_changes,
)
from .lifecycle import EntryStatus
from .models import (
    CATEGORY_PREFIX_MAX_LENGTH,
    CODE_CHARACTERS,
    ArticleAttachment,
    ArticleCategory,
    ArticleFieldValue,
    Barcode,
    CategoryField,
    EntryPhoto,
    EntryTemplate,
    Inventory,
    InventoryEntry,
    InventoryEntryType,
    Piece,
    SavedFilter,
    Tag,
    clean_attachment_name,
    prepare_image,
)
from .pieces import (
    MAX_PIECES_PER_REQUEST,
    SERIAL_NUMBER_KEY,
    change_stock,
    locked_entries,
)
from .stock import is_low_stock
from .stored_files import copy_main_photo, files_deleted_on_error
from .templates import fill_in


def trusted_media_url(request, media_path):
    configured_origins = set(getattr(settings, "APP_URLS", []))
    if getattr(settings, "APP_URL", ""):
        configured_origins.add(settings.APP_URL)
    origin = request.headers.get("Origin") if request is not None else None
    if origin and origin in configured_origins:
        parsed_origin = urlsplit(origin)
        return f"{parsed_origin.scheme}://{parsed_origin.netloc}{media_path}"
    return media_path


class InventoryField(serializers.PrimaryKeyRelatedField):
    """The inventory something is created in or moves to. The role of the user has to allow what the view declares.

    Without a view, as in the tools of the AI chat, it has to allow editing.
    """

    def __init__(self, **kwargs):
        super().__init__(queryset=Inventory.objects.none(), **kwargs)

    def get_queryset(self):
        request = self.context.get("request")
        return inventories_for(request.user) if request and request.user.is_authenticated else Inventory.objects.none()

    def to_internal_value(self, data):
        inventory = super().to_internal_value(data)
        view, request = self.context.get("view"), self.context["request"]
        require(
            request.user, inventory,
            declared_action(view, request.method, getattr(view, "action", None)) if view else "edit",
        )
        return inventory


class InventorySerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    # Members come from the OpenID provider; the members page shows a hint instead of invite/remove.
    oidc_managed = serializers.BooleanField(read_only=True)

    class Meta:
        model = Inventory
        fields = ("uuid", "name", "identifier", "label_code_grouping", "trash_days", "updated_at", "oidc_managed")
        read_only_fields = ("uuid", "identifier", "updated_at")


class InventoryCreateSerializer(serializers.ModelSerializer):
    """Accept only the user supplied inventory name; ownership is assigned by the view."""

    identifier = serializers.CharField(read_only=True)

    def to_internal_value(self, data):
        allowed = {"name", "label_code_grouping"}
        if hasattr(data, "keys"):
            unexpected = set(data.keys()) - allowed
            if unexpected:
                raise serializers.ValidationError({key: "This field is not allowed." for key in unexpected})
        return super().to_internal_value(data)

    class Meta:
        model = Inventory
        fields = ("uuid", "name", "identifier", "label_code_grouping", "updated_at", "oidc_managed")
        read_only_fields = ("uuid", "identifier", "updated_at", "oidc_managed")

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("This field may not be blank.")
        return value


class ProtectedImageField(serializers.ImageField):
    """ Custom ImageField that returns a full URL for the image """
    """Expand this later for adding support for nginx or S3 storage buckets """
    def to_representation(self, value):
        if not value:
            return None
        media_path = reverse("media", kwargs={"path": value.name})
        return trusted_media_url(self.context.get("request"), media_path)


class PlaceField(serializers.PrimaryKeyRelatedField):
    """The parent of an entry. An archived entry can stay in an archived place, which nobody can choose any more."""

    def to_internal_value(self, data):
        place = getattr(getattr(self.parent, "instance", None), "parent", None)
        return place if place is not None and str(data).lower() == str(place.pk) else super().to_internal_value(data)


class InventoryEntrySerializer(serializers.ModelSerializer):
    """ Serializer for InventoryEntry model, including validation for parent-child relationships and field values. """
    inventory = InventoryField()
    type = serializers.ChoiceField(choices=InventoryEntryType.choices)
    parent = PlaceField(queryset=InventoryEntry.objects.none(), required=False, allow_null=True)
    category = serializers.PrimaryKeyRelatedField(queryset=ArticleCategory.objects.none(), required=False, allow_null=True)
    tags = serializers.JSONField(required=False, write_only=True)
    tag_details = serializers.SerializerMethodField()
    image = ProtectedImageField(required=False, allow_null=True)
    field_values = serializers.SerializerMethodField()
    category_fields = serializers.SerializerMethodField()
    field_values_input = serializers.JSONField(required=False, write_only=True, source="_field_values")
    field_values_remove_input = serializers.JSONField(required=False, write_only=True, source="_field_values_remove")
    barcodes = serializers.SerializerMethodField()
    # Replaces all barcodes of the entry: [{"kind": "ean" | "isbn" | "pzn" | "other" | "", "value": "..."}].
    # An empty kind is detected from the value.
    barcodes_input = serializers.JSONField(required=False, write_only=True, source="_barcodes")
    # Pieces that are gone with this change of the quantity, as a list of their UUIDs. Both are saved together.
    gone_pieces = serializers.JSONField(required=False, write_only=True, source="_gone_pieces")
    # Only for a new entry: whatever the request doesn't send comes from this template (templates.py).
    template = serializers.PrimaryKeyRelatedField(
        queryset=EntryTemplate.objects.none(), required=False, allow_null=True, write_only=True,
    )
    # The fixed code on printed labels, or null until the entry is first printed with it.
    label_code = serializers.SerializerMethodField()
    # Follows from the status, which has a route of its own (statuses.py).
    archived = serializers.BooleanField(read_only=True)
    # Whether an article with stock tracking has no more than its minimum quantity left. Read only.
    low_stock = serializers.SerializerMethodField()

    class Meta:
        model = InventoryEntry
        fields = ("uuid", "identifier", "label_code", "low_stock", "inventory", "created_at", "updated_at", "name", "type", "parent",
                  "description", "quantity", "stock_tracking", "image", "icon", "category", "field_values", "field_values_input",
                  "category_fields", "barcodes", "barcodes_input", "field_values_remove_input", "gone_pieces", "tags", "tag_details", "template",
                  "status", "status_on", "status_note", "archived")
        read_only_fields = ("uuid", "created_at", "updated_at", "status", "status_on", "status_note")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        inventories = inventories_for(request.user) if request and request.user.is_authenticated else Inventory.objects.none()
        self.fields["parent"].queryset = InventoryEntry.objects.filter(inventory__in=inventories)
        self.fields["category"].queryset = ArticleCategory.objects.filter(inventory__in=inventories)
        self.fields["template"].queryset = EntryTemplate.objects.filter(inventory__in=inventories)

    def get_unique_together_validators(self):
        validators = super().get_unique_together_validators()
        for validator in validators:
            # Archived and deleted entries keep their identifiers.
            validator.queryset = InventoryEntry.with_archived.all()
        return validators

    def to_internal_value(self, data):
        if self.instance is None and isinstance(data, Mapping):
            self.fields["name"].required = not data.get("template")
        if isinstance(data, Mapping):
            stored = getattr(self.instance, "status", EntryStatus.ACTIVE)
            if data.get("status", stored) != stored:
                raise serializers.ValidationError({"status": "Change the status with /api/entries/<uuid>/status/."})
        attrs = super().to_internal_value(data)
        template = attrs.pop("template", None)
        if template is not None:
            if self.instance is not None:
                raise serializers.ValidationError({"template": "Only a new entry can start with a template."})
            fill_in(attrs, template, data)
        return attrs

    def _refuse_identifier_in_trash(self, attrs, inventory):
        """Name the deleted entry, because nobody would find it in the inventory."""
        identifier = attrs.get("identifier", getattr(self.instance, "identifier", ""))
        if not identifier or not {"identifier", "inventory"} & attrs.keys():
            return
        deleted = InventoryEntry.everything.filter(inventory=inventory, identifier=identifier, trashed_at__isnull=False).first()
        if deleted is not None:
            raise api_error(ApiError.IDENTIFIER_IN_TRASH, params={"uuid": str(deleted.pk), "name": deleted.name})

    def validate(self, attrs):
        """Validate the inventory entry, ensuring that the parent and type are consistent with the inventory and that field values are valid."""
        if self.instance is not None: # self.instance is the current db object
            if "type" in attrs and attrs["type"] != self.instance.type:
                raise serializers.ValidationError({"type": "The entry type cannot be changed."})
            # Remembered for update(), because the candidate below is the instance itself.
            self._checked_inventory_id = self.instance.inventory_id
            self._require_movable(self.instance, attrs)
        inventory = attrs.get("inventory", getattr(self.instance, "inventory", None))
        if inventory is None:
            raise serializers.ValidationError({"inventory": "Inventory is required."})
        
        if "tags" in attrs:
            tag_ids = attrs["tags"]
            if not isinstance(tag_ids, list):
                raise serializers.ValidationError({"tags": "Expected a JSON list of tag UUIDs."})
            try:
                tag_ids = [uuid.UUID(str(tag_id)) for tag_id in tag_ids]
            except (ValueError, TypeError, AttributeError) as exc:
                raise serializers.ValidationError({"tags": "Each tag must be a valid UUID."}) from exc
            if len(set(tag_ids)) != len(tag_ids):
                raise serializers.ValidationError({"tags": "Duplicate tags are not allowed."})
            
            tags_by_id = {
                tag.pk: tag
                for tag in Tag.objects.filter(inventory=inventory, pk__in=tag_ids)
            }
            if len(tags_by_id) != len(tag_ids):
                raise serializers.ValidationError({"tags": "One or more tags are invalid."})
            attrs["tags"] = [tags_by_id[tag_id] for tag_id in tag_ids]
        
        tags = attrs.get("tags")
        if tags is not None and any(tag.inventory_id != inventory.pk for tag in tags):
            raise serializers.ValidationError({"tags": "Tags must belong to the same inventory."})
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        entry_type = attrs.get("type", getattr(self.instance, "type", None))
        entry_type_key = entry_type
        candidate = self.instance or InventoryEntry()
        candidate.inventory = inventory
        candidate.parent = parent
        candidate.type = entry_type_key
        candidate.category = attrs.get("category", getattr(self.instance, "category", None))
        if self.instance:
            candidate.pk = self.instance.pk
        try:
            candidate.full_clean(exclude=["image", "name"], validate_unique=False)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        
        self._refuse_identifier_in_trash(attrs, inventory)

        values = attrs.get("_field_values")
        fields_to_remove = attrs.get("_field_values_remove")
        if values is not None or fields_to_remove is not None:
            if values is not None and not isinstance(values, list):
                raise serializers.ValidationError({"field_values_input": "Expected a JSON list."})
            if fields_to_remove is not None and not isinstance(fields_to_remove, list):
                raise serializers.ValidationError({"field_values_remove_input": "Expected a JSON list."})
            fields = {str(field.pk): field for field in CategoryField.objects.filter(inventory=inventory)}
            seen_fields = set()
            for value in values or []:
                if not isinstance(value, dict):
                    raise serializers.ValidationError({"field_values_input": "Each item must be an object."})
                field_id = str(value.get("field", ""))
                field = fields.get(field_id)
                if field is None or field_id in seen_fields:
                    raise serializers.ValidationError({"field_values_input": "Invalid or duplicate field."})
                notify = value.get("notify_on_date", False)
                if not isinstance(notify, bool) or (notify and field.field_type != "date"):
                    raise serializers.ValidationError({"field_values_input": "Invalid date notification setting."})
                seen_fields.add(field_id)
                self._refuse_serial_number_next_to_pieces(field, value.get("value"))
            for field_id in fields_to_remove or []:
                field_id = str(field_id)
                if field_id not in fields or field_id in seen_fields:
                    raise serializers.ValidationError({"field_values_remove_input": "Invalid or duplicate field."})
                seen_fields.add(field_id)

        if attrs.get("_barcodes") is not None:
            attrs["_barcodes"] = self._clean_barcodes(attrs["_barcodes"])
        if "_gone_pieces" in attrs:
            attrs["_gone_pieces"] = self._clean_gone_pieces(attrs["_gone_pieces"])

        return attrs

    @staticmethod
    def _require_movable(entry, attrs):
        if "inventory" not in attrs or attrs["inventory"].pk == entry.inventory_id:
            return
        if entry.children(manager="with_archived").exists():
            raise serializers.ValidationError({"inventory": "Entries with children cannot change inventory."})
        if entry.field_values.exists():
            raise serializers.ValidationError({"inventory": "Entries with field values cannot change inventory."})

    def _clean_gone_pieces(self, values):
        if self.instance is None:
            raise serializers.ValidationError({"gone_pieces": "A new article has no pieces yet."})
        if not isinstance(values, list):
            raise serializers.ValidationError({"gone_pieces": "Expected a JSON list of piece UUIDs."})
        try:
            return [uuid.UUID(str(value)) for value in values]
        except ValueError as exc:
            raise serializers.ValidationError({"gone_pieces": "Each piece must be a valid UUID."}) from exc

    def _refuse_serial_number_next_to_pieces(self, field, value):
        """An article with pieces has its serial numbers there. A value that is stored already is no new one."""
        if field.key != SERIAL_NUMBER_KEY or value in (None, "") or self.instance is None:
            return
        if not self.instance.pieces.exists() or self.instance.field_values.filter(field=field, value=value).exists():
            return
        raise api_error(
            ApiError.SERIAL_NUMBER_IN_PIECES,
            fields={"field_values_input": field_error(ApiError.SERIAL_NUMBER_IN_PIECES)},
        )

    @staticmethod
    def _clean_barcodes(values):
        """Normalize the barcodes and check them against their type's check digit."""
        if not isinstance(values, list):
            raise serializers.ValidationError({"barcodes_input": "Expected a JSON list."})
        cleaned = {}
        for item in values:
            if not isinstance(item, dict) or not isinstance(item.get("value"), str):
                raise serializers.ValidationError({"barcodes_input": "Each barcode must be an object with a value."})
            kind = item.get("kind") or detect_kind(item["value"])
            if kind not in BarcodeKind.values:
                raise serializers.ValidationError({"barcodes_input": f"Unknown barcode type: {kind}."})
            value = normalize(kind, item["value"])
            if not value or len(value) > 80:
                raise serializers.ValidationError({"barcodes_input": "A barcode needs 1 to 80 characters."})
            if not is_valid(kind, value):
                raise serializers.ValidationError(
                    {"barcodes_input": f"{value} is not a valid {BarcodeKind(kind).label} barcode. Check the number, or save it as Other."}
                )
            if value in cleaned:
                raise serializers.ValidationError({"barcodes_input": f"{value} is listed twice."})
            cleaned[value] = kind
        return [(kind, value) for value, kind in cleaned.items()]

    def get_label_code(self, obj):
        try:
            return obj.label.code
        except ObjectDoesNotExist:
            return None

    def get_low_stock(self, obj):
        return is_low_stock(obj)

    def get_barcodes(self, obj):
        return [{"kind": barcode.kind, "value": barcode.value} for barcode in obj.barcodes.all()]

    def get_tag_details(self, obj):
        return TagSerializer(obj.tags.all(), many=True, context=self.context).data

    def get_field_values(self, obj):
        return [{"field": str(row.field_id), "key": row.field.key, "value": row.value,
                 "notify_on_date": row.notify_on_date}
                for row in obj.field_values.all()]

    def get_category_fields(self, obj):
        fields = getattr(obj.inventory, "_category_fields", None)
        if fields is None:
            fields = CategoryField.objects.filter(inventory=obj.inventory)
        fields = (
            [field for field in fields if field.category_id is None or field.category_id == obj.category_id]
            if obj.category_id
            else [field for field in fields if field.category_id is None]
        )
        return CategoryFieldSerializer(fields, many=True).data

    def create(self, validated_data):
        """Save field values for an entry. This method is called during create operations."""
        values = validated_data.pop("_field_values", None)
        fields_to_remove = validated_data.pop("_field_values_remove", None)
        barcodes = validated_data.pop("_barcodes", None)
        tags = validated_data.pop("tags", None)
        photo_of = validated_data.pop("_photo_of", None)
        self._prepare_image(validated_data)
        with files_deleted_on_error() as stored_files, transaction.atomic(), entry_changes_by(self._user()):
            entry = super().create(validated_data)
            self._save_related(entry, tags, values, fields_to_remove, barcodes)
            if photo_of is not None:
                copy_main_photo(photo_of, entry, stored_files)
            publish_entry_created(entry)
        return entry

    def update(self, instance, validated_data):
        """Write what was submitted, and nothing else, to the entry as it is stored now.

        The instance was loaded before the lock, so something can have changed since, like the stock by a sale. If two
        requests change the same field, the later one wins. That goes for the quantity too: it is what somebody has
        counted, so it isn't added to a sale at the same moment, and the history shows both changes. A change by some
        pieces goes through quick_changes.py. Tags and barcodes are lists that are replaced as a whole, field values
        are changed one by one.
        """
        values = validated_data.pop("_field_values", None)
        fields_to_remove = validated_data.pop("_field_values_remove", None)
        barcodes = validated_data.pop("_barcodes", None)
        tags = validated_data.pop("tags", None)
        gone_pieces = validated_data.pop("_gone_pieces", None)
        compared = {
            "tags": tags is not None,
            "barcodes": barcodes is not None,
            "field_values": values is not None or fields_to_remove is not None,
            "pieces": bool(gone_pieces),
        }
        self._prepare_image(validated_data)
        with entry_changes_by(self._user()), locked_entries([instance.pk]) as locked:
            entry = locked.get(instance.pk)
            if entry is None:
                raise NotFound
            if entry.inventory_id != self._checked_inventory_id:
                # The role, the tags and the fields were checked for the inventory it was in before.
                raise api_error(ApiError.ENTRY_MOVED_MEANWHILE)
            self._require_movable(entry, validated_data)
            if validated_data.get("inventory", entry.inventory) != entry.inventory:
                require_unused([entry.pk], ApiError.ENTRY_IN_USE_CANT_MOVE)
            with track_entry_changes(entry, [name for name, given in compared.items() if given]):
                if gone_pieces:
                    change_stock(entry, gone=gone_pieces)
                self._save_columns(entry, validated_data)
                self._save_related(entry, tags, values, fields_to_remove, barcodes)
            if entry.inventory_id != self._checked_inventory_id:
                leave_deleted_behind([entry.pk])
        return entry

    def _save_columns(self, entry, values):
        for name, value in values.items():
            field = entry._meta.get_field(name)
            if field.is_relation and value is not None and value.pk != getattr(entry, field.attname):
                # Read again as well: the new parent can have moved or be gone since it was checked.
                pk, value = value.pk, field.related_model.objects.filter(pk=value.pk).first()
                if value is None:
                    message = self.fields[name].error_messages["does_not_exist"].format(pk_value=pk)
                    raise serializers.ValidationError({name: message})
            setattr(entry, name, value)
        try:
            # save() makes an identifier for an entry without one.
            save_changed(entry, values if entry.identifier else {*values, "identifier"})
        except DjangoValidationError as exc:
            raise serializers.ValidationError(get_error_detail(exc)) from exc

    def _user(self):
        return getattr(self.context.get("request"), "user", None)

    @staticmethod
    def _prepare_image(validated_data):
        """Before the transaction, so that nobody waits for the database while a photo is scaled down."""
        if validated_data.get("image"):
            validated_data["image"] = prepare_image(validated_data["image"])

    def _save_related(self, entry, tags, values, fields_to_remove, barcodes):
        if tags is not None:
            entry.tags.set(tags)
        self._save_field_values(entry, values)
        self._remove_field_values(entry, fields_to_remove)
        self._save_barcodes(entry, barcodes)

    @staticmethod
    def _save_barcodes(entry, barcodes):
        if barcodes is None:
            return
        entry.barcodes.all().delete()
        Barcode.objects.bulk_create(Barcode(entry=entry, kind=kind, value=value) for kind, value in barcodes)

    def _save_field_values(self, entry, values):
        """Save field values for an entry. This method is called during create and update operations."""
        if values is None:
            return
        allowed = {str(field.uuid): field for field in CategoryField.objects.filter(inventory=entry.inventory)}
        seen = set()
        for item in values:
            field_id = str(item.get("field", ""))
            field = allowed.get(field_id)
            if field is None or field_id in seen:
                raise serializers.ValidationError({"field_values_input": "Invalid or duplicate field."})
            seen.add(field_id)
            notify = item.get("notify_on_date", False)
            if not isinstance(notify, bool) or (notify and field.field_type != "date"):
                raise serializers.ValidationError({"field_values_input": "Invalid date notification setting."})
            ArticleFieldValue.objects.update_or_create(
                entry=entry, field=field,
                defaults={"value": item.get("value"), "notify_on_date": notify},
            )

    @staticmethod
    def _remove_field_values(entry, fields_to_remove):
        if fields_to_remove is None:
            return
        ArticleFieldValue.objects.filter(entry=entry, field_id__in=fields_to_remove).delete()


class InventoryScopedSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    """ Base serializer for models that are scoped to a specific inventory.  (Handle inventory + authentication) """
    inventory = InventoryField()

    def _accessible_inventories(self):
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return Inventory.objects.none()
        return inventories_for(request.user)

    def _inventory_queryset(self, model):
        return model.objects.filter(inventory__in=self._accessible_inventories())

    def _validate_inventory_belongs_to_user(self, inventory):
        if not self._accessible_inventories().filter(pk=inventory.pk).exists():
            raise serializers.ValidationError({"inventory": "You do not have access to this inventory."})
        return inventory

    def validate(self, attrs):
        """Validate access and ownership for submitted and existing relations."""
        inventory = attrs.get("inventory") or getattr(self.instance, "inventory", None)
        if inventory is None:
            raise serializers.ValidationError({"inventory": "Inventory is required."})
        self._validate_inventory_belongs_to_user(inventory)

        for model_field in self.Meta.model._meta.get_fields():
            if not model_field.is_relation or model_field.auto_created or model_field.name == "inventory":
                continue
            field_name = model_field.name
            related_obj = attrs.get(field_name, getattr(self.instance, field_name, None))
            if related_obj is None:
                continue
            related_inventory = getattr(related_obj, "inventory", None)
            if related_inventory is not None and related_inventory.pk != inventory.pk:
                raise serializers.ValidationError(
                    {field_name: "This object must belong to the same inventory."}
                )
        return attrs


class PieceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Piece
        fields = ("uuid", "entry", "serial_number", "note", "gone_at", "created_at")
        read_only_fields = ("uuid", "entry", "gone_at", "created_at")

    def validate(self, attrs):
        values = [attrs.get(name, getattr(self.instance, name, "")) for name in ("serial_number", "note")]
        if not any(values):
            raise api_error(ApiError.PIECE_INCOMPLETE)
        return attrs


class AddPiecesSerializer(serializers.Serializer):
    pieces = PieceSerializer(many=True, max_length=MAX_PIECES_PER_REQUEST, default=list)
    raise_stock = serializers.BooleanField(default=False)
    take_field = serializers.BooleanField(default=False)

    def validate(self, attrs):
        if not attrs["pieces"] and not attrs["take_field"]:
            raise api_error(ApiError.PARAMETER_REQUIRED, params={"parameter": "pieces"})
        return attrs


class StockChangeSerializer(serializers.Serializer):
    change = serializers.IntegerField()
    gone = serializers.ListField(child=serializers.UUIDField(), max_length=MAX_PIECES_PER_REQUEST, default=list)
    back = serializers.ListField(child=serializers.UUIDField(), max_length=MAX_PIECES_PER_REQUEST, default=list)


class MoveSerializer(serializers.Serializer):
    parent = serializers.UUIDField(allow_null=True)
    expected_parent = serializers.UUIDField(allow_null=True, required=False)


class DuplicateEntrySerializer(serializers.Serializer):
    # The name of the copy, or the one that several copies count on from. Without it, " (copy)" is added to the name of
    # the original, unless it ends in a number.
    name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    count = serializers.IntegerField(min_value=1, max_value=MAX_COPIES, default=1)
    contents = serializers.ChoiceField(choices=CONTENTS_CHOICES, default=NO_CONTENTS)
    # Whether the copies get the further photos too. The image always comes along.
    photos = serializers.BooleanField(default=False)
    # Answers what would be created, and creates nothing.
    check_only = serializers.BooleanField(default=False)


class ArticleCategorySerializer(InventoryScopedSerializer):
    category_fields = serializers.SerializerMethodField()
    # Declared here so lowercase input is accepted and stored in uppercase (validate_prefix).
    prefix = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = ArticleCategory
        fields = ("uuid", "identifier", "inventory", "created_at", "updated_at", "name", "prefix", "icon", "category_fields")
        read_only_fields = ("uuid", "identifier", "created_at", "updated_at")

    def validate_prefix(self, value):
        prefix = value.upper()
        # isascii: "ß".upper() is "SS", which would otherwise pass.
        if not value.isascii() or any(character not in CODE_CHARACTERS for character in prefix):
            raise serializers.ValidationError("Use only the characters 0-9 and A-Z without I, L, O and U.")
        if len(prefix) > CATEGORY_PREFIX_MAX_LENGTH:
            raise serializers.ValidationError(f"Use at most {CATEGORY_PREFIX_MAX_LENGTH} characters.")
        return prefix

    def get_category_fields(self, obj):
        fields = CategoryField.objects.filter(inventory=obj.inventory, category=obj)
        return CategoryFieldSerializer(fields, many=True).data


class TagSerializer(InventoryScopedSerializer):
    class Meta:
        model = Tag
        fields = ("uuid", "identifier", "inventory", "created_at", "updated_at", "name", "color")
        read_only_fields = ("uuid", "identifier", "created_at", "updated_at")

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("This field may not be blank.")
        return value

    def validate_color(self, value):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise serializers.ValidationError("Enter a six digit hex color.")
        return value.lower()


class EntryPhotoSerializer(serializers.ModelSerializer):
    image = ProtectedImageField(read_only=True)
    image_small = ProtectedImageField(read_only=True)

    class Meta:
        model = EntryPhoto
        fields = ("uuid", "entry", "image", "image_small", "position", "is_public", "created_at")
        read_only_fields = ("uuid", "entry", "position", "created_at")


class EntryPhotosChangeSerializer(serializers.Serializer):
    """A change to all further photos of an entry: their order, and whether visitors may see them."""
    order = serializers.ListField(child=serializers.UUIDField(), required=False)
    is_public = serializers.BooleanField(required=False)

    def validate_order(self, order):
        if sorted(order) != sorted(photo.pk for photo in self.context["photos"]):
            raise serializers.ValidationError("List every photo of the entry once.")
        return order


class SavedFilterSerializer(InventoryScopedSerializer):
    is_own = serializers.SerializerMethodField()
    owner_name = serializers.CharField(source="owner.username", read_only=True)
    # Shared, but the person who created it is no longer a member, so any member may delete it.
    is_orphaned = serializers.SerializerMethodField()

    class Meta:
        model = SavedFilter
        fields = ("uuid", "inventory", "name", "query", "is_shared", "is_own", "owner_name", "is_orphaned", "created_at")
        read_only_fields = ("uuid", "created_at")

    def get_is_own(self, obj):
        return obj.owner_id == self.context["request"].user.pk

    def get_is_orphaned(self, obj):
        return not obj.has_member_owner

    def validate_query(self, value):
        try:
            parameters = parse_qsl(value.removeprefix("?"), keep_blank_values=True, strict_parsing=True, max_num_fields=200)
        except ValueError:
            raise serializers.ValidationError("Not the parameters of an address.") from None
        return urlencode(parameters)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is not None and attrs.get("inventory", self.instance.inventory) != self.instance.inventory:
            raise serializers.ValidationError({"inventory": "The inventory cannot be changed."})
        # The owner isn't a field of the request, so DRF doesn't check the constraint.
        same = SavedFilter.objects.filter(
            inventory=attrs.get("inventory") or self.instance.inventory,
            owner=self.instance.owner if self.instance else self.context["request"].user,
            name=attrs.get("name") or self.instance.name,
        )
        if same.exclude(pk=self.instance.pk if self.instance else None).exists():
            raise serializers.ValidationError({"name": "You already have a filter with this name."})
        return attrs


class ArticleAttachmentSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    url = serializers.SerializerMethodField()
    size = serializers.SerializerMethodField()
    # The former name of the field, for clients that still read it.
    original_name = serializers.CharField(source="name", read_only=True)

    class Meta:
        model = ArticleAttachment
        fields = ("id", "name", "original_name", "kind", "link", "url", "size", "extension", "is_image", "created_at")
        # Another link is another attachment, like another file.
        read_only_fields = ("id", "link", "extension", "is_image", "created_at")

    def validate_name(self, value):
        name = clean_attachment_name(value)
        if not name and self.instance is not None and self.instance.link:
            raise serializers.ValidationError("A link needs a name.")
        return name

    def get_size(self, obj):
        try:
            return obj.file.size if obj.file else None
        except FileNotFoundError:
            # One file that is gone must not hide the others.
            return None

    def get_url(self, obj):
        """Where to open the attachment: the file on this server, or the link."""
        if obj.link:
            return obj.link
        media_path = reverse("media", kwargs={"path": obj.file.name})
        return trusted_media_url(self.context.get("request"), media_path)


class CategoryFieldSerializer(InventoryScopedSerializer):
    category = serializers.PrimaryKeyRelatedField(
        queryset=ArticleCategory.objects.none(), required=False, allow_null=True
    )

    class Meta:
        model = CategoryField
        fields = (
            "uuid", "identifier", "inventory", "created_at", "updated_at",
            "key", "label", "field_type", "category",
            "options",
        )
        read_only_fields = ("uuid", "identifier", "created_at", "updated_at", "key")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = self._inventory_queryset(ArticleCategory)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        return attrs

    def update(self, instance, validated_data):
        if validated_data.keys() & {"inventory", "category"}:
            # save() makes another key if the new category has this one already.
            validated_data["key"] = instance.key
        return super().update(instance, validated_data)

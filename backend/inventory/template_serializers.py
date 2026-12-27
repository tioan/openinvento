import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from openinvento.api_errors import ApiError, api_error, field_error

from .models import (
    ArticleCategory,
    CategoryField,
    EntryTemplate,
    EntryTemplateValue,
    InventoryEntry,
    Tag,
    prepare_image,
)
from .serializers import (
    InventoryScopedSerializer,
    ProtectedImageField,
    TagSerializer,
)
from .templates import can_preset, fits_category, is_empty


def _refuse_taken_name(inventory, name, template=None):
    if EntryTemplate.objects.filter(inventory=inventory, name=name).exclude(pk=template and template.pk).exists():
        raise api_error(ApiError.TEMPLATE_NAME_TAKEN, fields={"name": field_error(ApiError.TEMPLATE_NAME_TAKEN)})


class EntryTemplateSerializer(InventoryScopedSerializer):
    """The same names as in InventoryEntrySerializer, with entry_name for the name of the entry.

    tags and field_values_input are JSON, because a request with a photo is a form. Both replace what is stored.
    """
    category = serializers.PrimaryKeyRelatedField(
        queryset=ArticleCategory.objects.none(), required=False, allow_null=True,
    )
    image = ProtectedImageField(required=False, allow_null=True)
    image_small = ProtectedImageField(read_only=True)
    # A list of UUIDs
    tags = serializers.JSONField(required=False, write_only=True)
    tag_details = serializers.SerializerMethodField()
    # [{"field": UUID, "value": ...}]
    field_values_input = serializers.JSONField(required=False, write_only=True)
    field_values = serializers.SerializerMethodField()

    class Meta:
        model = EntryTemplate
        fields = ("uuid", "inventory", "name", "type", "entry_name", "description", "quantity", "stock_tracking", "icon",
                  "category", "image", "image_small", "tags", "tag_details", "field_values", "field_values_input",
                  "created_at", "updated_at")
        read_only_fields = ("uuid", "created_at", "updated_at")
        # The check of the constraint can't say which field is wrong, _refuse_taken_name() can.
        validators = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = self._inventory_queryset(ArticleCategory)

    def get_tag_details(self, obj):
        return TagSerializer(obj.tags.all(), many=True, context=self.context).data

    def get_field_values(self, obj):
        return [
            {"field": str(preset.field_id), "key": preset.field.key, "value": preset.value}
            for preset in obj.values.all()
        ]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        for name in ("inventory", "type"):
            if self.instance is not None and attrs.get(name, getattr(self.instance, name)) != getattr(self.instance, name):
                raise serializers.ValidationError({name: "This can't be changed."})
        inventory = attrs.get("inventory") or self.instance.inventory
        if "name" in attrs:
            _refuse_taken_name(inventory, attrs["name"], self.instance)
        if "tags" in attrs:
            attrs["tags"] = self._tags(inventory, attrs["tags"])
        if "field_values_input" in attrs:
            category = attrs.get("category", getattr(self.instance, "category", None))
            attrs["field_values_input"] = self._field_values(inventory, category, attrs["field_values_input"])
        return attrs

    @staticmethod
    def _tags(inventory, tag_ids):
        if not isinstance(tag_ids, list):
            raise serializers.ValidationError({"tags": "Expected a JSON list of tag UUIDs."})
        try:
            tag_ids = {uuid.UUID(str(tag_id)) for tag_id in tag_ids}
        except ValueError as error:
            raise serializers.ValidationError({"tags": "Each tag must be a valid UUID."}) from error
        tags = list(Tag.objects.filter(inventory=inventory, pk__in=tag_ids))
        if len(tags) != len(tag_ids):
            raise serializers.ValidationError({"tags": "One or more tags are invalid."})
        return tags

    @staticmethod
    def _field_values(inventory, category, values):
        """The values by their field, without the empty ones."""
        if not isinstance(values, list) or not all(isinstance(value, dict) for value in values):
            raise serializers.ValidationError({"field_values_input": "Expected a JSON list of objects."})
        fields = {str(field.pk): field for field in CategoryField.objects.filter(inventory=inventory)}
        found = {}
        for value in values:
            field = fields.get(str(value.get("field", "")))
            if field is None or field in found or not fits_category(field, category.pk if category else None):
                raise serializers.ValidationError({"field_values_input": "Invalid or duplicate field."})
            if not can_preset(field):
                raise serializers.ValidationError(
                    {"field_values_input": f"A template can't have a value for the field {field.label}."}
                )
            found[field] = value.get("value")
        return {field: value for field, value in found.items() if not is_empty(value)}

    def create(self, validated_data):
        return self._save(super().create, validated_data)

    def update(self, instance, validated_data):
        return self._save(lambda data: super(EntryTemplateSerializer, self).update(instance, data), validated_data)

    def _save(self, save, validated_data):
        # Before the transaction, so that nobody waits for the database while a photo is scaled down.
        if validated_data.get("image"):
            validated_data["image"] = prepare_image(validated_data["image"])
        with transaction.atomic():
            return self._save_prepared(save, validated_data)

    def _save_prepared(self, save, validated_data):
        tags = validated_data.pop("tags", None)
        values = validated_data.pop("field_values_input", None)
        try:
            template = save(validated_data)
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.message_dict) from error
        if tags is not None:
            template.tags.set(tags)
        if values is not None:
            template.values.all().delete()
            EntryTemplateValue.objects.bulk_create(
                EntryTemplateValue(template=template, field=field, value=value) for field, value in values.items()
            )
        elif "category" in validated_data:
            # The fields of the former category
            template.values.exclude(field__category=None).exclude(field__category=template.category_id).delete()
        # Loaded before the change, if at all
        template._prefetched_objects_cache = {}
        return template


class SaveAsTemplateSerializer(serializers.Serializer):
    from_entry = serializers.PrimaryKeyRelatedField(queryset=InventoryEntry.objects.none())
    name = serializers.CharField(max_length=EntryTemplate._meta.get_field("name").max_length)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["from_entry"].queryset = InventoryEntry.with_archived.filter(
            inventory__in=self.context["view"].get_accessible_inventories(),
        ).select_related("inventory", "category")

    def validate(self, attrs):
        # First the role: the names of templates are not for everybody who can guess one.
        self.context["view"].require_role(attrs["from_entry"])
        _refuse_taken_name(attrs["from_entry"].inventory, attrs["name"])
        return attrs

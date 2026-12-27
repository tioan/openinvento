from django.db import transaction
from rest_framework import serializers

from inventory.models import Inventory, InventoryEntry
from inventory.serializers import ProtectedImageField
from modules import lending
from modules.public_filters import PublicFiltersValidationMixin, filter_choices
from modules.public_offers import has_public_offers

from .kits import collection_kits, kit_contents
from .models import Collection, EditMode


def has_current_owner(collection):
    """Whether the collection's owner is set and still a member of its inventory."""
    owner_is_member = getattr(collection, "owner_is_member", None)
    if owner_is_member is None:
        return collection.current_owner_id() is not None
    return bool(collection.owner_id and owner_is_member)


def collection_permissions(collection, user):
    is_owner = has_current_owner(collection) and collection.owner_id == user.pk
    return {
        "is_owner": is_owner,
        "can_edit": collection.edit_mode == EditMode.SHARED or is_owner,
        "can_take_over": not has_current_owner(collection),
        "can_decide": is_owner or (collection.members_decide and has_current_owner(collection)),
    }


class ChangedFieldsMixin:
    """Saves only the fields that were sent.

    A full save would write back values read earlier, and could so undo an owner switching the public
    view off at the same moment.
    """

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save(update_fields=(*validated_data, "updated_at"))
        return instance


class CollectionSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    inventory = serializers.PrimaryKeyRelatedField(queryset=Inventory.objects.none())
    owner = serializers.SerializerMethodField()
    cover = serializers.SerializerMethodField()
    entry_count = serializers.IntegerField(read_only=True, default=0)
    permissions = serializers.SerializerMethodField()
    is_public = serializers.SerializerMethodField()
    public_token = serializers.SerializerMethodField()
    has_public_link = serializers.SerializerMethodField()
    open_request_count = serializers.SerializerMethodField()

    class Meta:
        model = Collection
        fields = (
            "uuid", "inventory", "name", "description", "cover", "owner", "edit_mode", "entry_count",
            "permissions", "is_public", "public_token", "has_public_link", "open_request_count",
            "created_at", "updated_at",
        )
        read_only_fields = ("uuid", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            self.fields["inventory"].queryset = request.user.inventories.all()
        if self.instance is not None and not isinstance(self.instance, (list, tuple)) and hasattr(self.instance, "pk"):
            # A collection stays in the inventory it was created in.
            self.fields["inventory"].read_only = True

    def get_owner(self, collection):
        if not has_current_owner(collection):
            return None
        owner = collection.owner
        return {"uuid": str(owner.uuid), "username": owner.username, "name": owner.name}

    def get_cover(self, collection):
        if not collection.cover:
            return None
        # The version makes browsers load a replaced cover instead of the cached one.
        return f"/api/collections/{collection.uuid}/cover/?v={int(collection.updated_at.timestamp())}"

    def get_permissions(self, collection):
        return collection_permissions(collection, self.context["request"].user)

    def get_is_public(self, collection):
        return bool(collection.is_public and collection.public_token and has_current_owner(collection))

    def get_public_token(self, collection):
        """The token of the public link: for every member while it works, otherwise only for the owner."""
        if self.get_is_public(collection) or self.get_permissions(collection)["is_owner"]:
            return collection.public_token
        return None

    def get_has_public_link(self, collection):
        """Whether there is a link, working or not; whoever takes the collection over can keep it."""
        return bool(collection.public_token)

    def get_open_request_count(self, collection):
        """The open loan requests the user can decide on."""
        permissions = self.get_permissions(collection)
        if not permissions["can_decide"]:
            return 0
        name = "open_requests" if permissions["is_owner"] else "open_requests_for_members"
        return getattr(collection, name, 0)

    def to_representation(self, collection):
        data = super().to_representation(collection)
        if hasattr(collection, "has_entry"):
            data["has_entry"] = collection.has_entry
        return data


class CollectionDetailSerializer(CollectionSerializer):
    entries = serializers.SerializerMethodField()
    kits = serializers.SerializerMethodField()
    request_settings = serializers.SerializerMethodField()
    filter_settings = serializers.SerializerMethodField()
    start_view = serializers.CharField(read_only=True)

    class Meta(CollectionSerializer.Meta):
        fields = CollectionSerializer.Meta.fields + (
            "entries", "kits", "request_settings", "filter_settings", "start_view",
        )

    def get_kits(self, collection):
        return [
            {"id": kit.pk, "name": kit.name, "items": kit_contents(kit), "added_at": row.added_at, "hidden": row.hidden}
            for row, kit in collection_kits(collection)
        ]

    def get_request_settings(self, collection):
        return {
            "requests_enabled": collection.requests_enabled,
            "members_decide": collection.members_decide,
            "period_info": collection.period_info,
            "request_retention_days": collection.request_retention_days,
            "show_offers": collection.show_offers,
            # Without a module that has offers, the switch isn't shown.
            "can_show_offers": has_public_offers(),
            # Requests need a module that lends; without one the form isn't shown.
            "can_lend": lending.can_book(),
        }

    def get_filter_settings(self, collection):
        """What visitors can filter by, and what the owner can release. Nobody else needs it."""
        if not self.get_permissions(collection)["is_owner"]:
            return None
        settings = FilterSettingsSerializer(collection).data
        shown = InventoryEntry.objects.filter(collection_items__in=collection.public_items().order_by())
        choices = filter_choices(collection.inventory_id, shown)
        # A collection often holds a small part of the inventory, so only what its entries have, or what is released.
        for key in ("categories", "tags", "areas"):
            released = settings[f"public_{key}"]
            choices[key] = [choice for choice in choices[key] if choice["count"] or choice["uuid"] in released]
        return {**settings, "choices": choices}

    def get_entries(self, collection):
        items = list(collection.visible_items().select_related("entry"))
        # Names of the places, to show where each entry is without a query per level.
        places = {
            pk: (name, parent_id)
            for pk, name, parent_id in InventoryEntry.objects.filter(inventory_id=collection.inventory_id)
            .exclude(type="article").values_list("pk", "name", "parent_id")
        }
        image_field = ProtectedImageField()
        image_field.bind("image", self)
        result = []
        for item in items:
            entry = item.entry
            location = []
            parent_id = entry.parent_id
            while parent_id in places and len(location) < 50:
                name, parent_id = places[parent_id]
                location.insert(0, name)
            result.append({
                "uuid": str(entry.uuid),
                "name": entry.name,
                "type": entry.type,
                "identifier": entry.identifier,
                "image": image_field.to_representation(entry.image),
                "location": location,
                "added_at": item.added_at,
                "hidden": item.hidden,
            })
        return result


class CoverSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    # A declared field doesn't get the model field's validators, so pass them on: JPEG and PNG only,
    # the size limit and no data appended to the image.
    cover = serializers.ImageField(validators=Collection._meta.get_field("cover").validators)

    class Meta:
        model = Collection
        fields = ("cover",)


class RequestSettingsSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = Collection
        fields = ("requests_enabled", "members_decide", "period_info", "request_retention_days", "show_offers")


class ViewSettingsSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = Collection
        fields = ("start_view",)


class FilterSettingsSerializer(PublicFiltersValidationMixin, ChangedFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = Collection
        fields = ("show_manufacturer", "public_categories", "public_tags", "public_areas")

    @transaction.atomic
    def update(self, instance, validated_data):
        for field in ("public_categories", "public_tags", "public_areas"):
            if field in validated_data:
                getattr(instance, field).set(validated_data.pop(field))
        return super().update(instance, validated_data)

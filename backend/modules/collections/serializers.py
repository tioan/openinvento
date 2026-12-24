from collections import defaultdict

from django.db import transaction
from rest_framework import serializers

from account_auth.profile_images import images_in
from account_auth.roles import inventories_for, may
from inventory.models import InventoryEntry, Tag
from inventory.serializers import InventoryField, ProtectedImageField
from modules import lending
from modules.public_filters import PublicFiltersValidationMixin, filter_choices
from modules.public_offers import has_public_offers

from .administration import describe_user
from .kits import collection_kits, kit_contents
from .models import Collection, CollectionEntry, EditMode
from .tree import CollectionTree


def has_current_owner(collection):
    """Whether the collection's owner is set and still a member of its inventory who may edit it."""
    owner_may_edit = getattr(collection, "owner_may_edit", None)
    if owner_may_edit is None:
        return collection.current_owner_id() is not None
    return bool(collection.owner_id and owner_may_edit)


def collection_permissions(collection, user):
    """What the user can do with it. Everything needs a role that may edit, which an owner always has."""
    may_edit = getattr(collection, "user_may_edit", None)
    if may_edit is None:
        may_edit = may(user, collection.inventory, "edit")
    is_owner = has_current_owner(collection) and collection.owner_id == user.pk
    return {
        "is_owner": is_owner,
        "can_edit": may_edit and (collection.edit_mode == EditMode.SHARED or is_owner),
        "can_take_over": may_edit and not has_current_owner(collection),
        "can_decide": is_owner or (may_edit and collection.members_decide and has_current_owner(collection)),
    }


class ChangedFieldsMixin:
    """Saves only the fields that were sent.

    A full save would write back values read earlier, and could so undo an owner switching the public
    view off at the same moment.
    """

    def update(self, instance, validated_data):
        many_to_many = {field.name for field in instance._meta.many_to_many}
        for field, value in validated_data.items():
            if field in many_to_many:
                getattr(instance, field).set(value)
            else:
                setattr(instance, field, value)
        validated_data = [field for field in validated_data if field not in many_to_many]
        instance.save(update_fields=(*validated_data, "updated_at"))
        return instance


class CollectionSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    inventory = InventoryField()
    # Checked in the view, where other changes are locked out.
    parent = serializers.PrimaryKeyRelatedField(queryset=Collection.objects.none(), required=False, allow_null=True)
    # Whoever tags an article or box with one of these puts it into the collection. Checked in the view as well.
    rule_tags = serializers.PrimaryKeyRelatedField(queryset=Tag.objects.none(), many=True, required=False)
    owner = serializers.SerializerMethodField()
    cover = serializers.SerializerMethodField()
    entry_count = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()
    is_public = serializers.SerializerMethodField()
    public_token = serializers.SerializerMethodField()
    has_public_link = serializers.SerializerMethodField()
    open_request_count = serializers.SerializerMethodField()

    class Meta:
        model = Collection
        fields = (
            "uuid", "inventory", "parent", "name", "description", "cover", "owner", "edit_mode", "rule_tags", "entry_count",
            "permissions", "is_public", "public_token", "has_public_link", "open_request_count",
            "created_at", "updated_at",
        )
        read_only_fields = ("uuid", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            inventories = inventories_for(request.user)
            self.fields["rule_tags"].child_relation.queryset = Tag.objects.filter(inventory__in=inventories)
            self.fields["parent"].queryset = Collection.objects.filter(inventory__in=inventories)
        if self.instance is not None and not isinstance(self.instance, (list, tuple)) and hasattr(self.instance, "pk"):
            # A collection stays in the inventory it was created in.
            self.fields["inventory"].read_only = True

    def get_tree(self, collection):
        """For a list, the view loads the tree once for all collections."""
        if "tree" not in self.context:
            self.context["tree"] = CollectionTree([collection.inventory_id])
        return self.context["tree"]

    def get_entry_count(self, collection):
        """With the entries of the collections below it, each entry once."""
        return len(self.get_tree(collection).items(collection.pk))

    def get_owner(self, collection):
        if not has_current_owner(collection):
            return None
        owner = collection.owner
        return describe_user(owner, images_in(self.context))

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
            data["has_entry_by_rule"] = collection.has_entry_by_rule
        return data


class CollectionDetailSerializer(CollectionSerializer):
    entries = serializers.SerializerMethodField()
    kits = serializers.SerializerMethodField()
    request_settings = serializers.SerializerMethodField()
    filter_settings = serializers.SerializerMethodField()
    # The collections above it, the top one first.
    path = serializers.SerializerMethodField()
    rule_tag_details = serializers.SerializerMethodField()

    class Meta(CollectionSerializer.Meta):
        fields = CollectionSerializer.Meta.fields + (
            "entries", "kits", "path", "rule_tag_details", "request_settings", "filter_settings",
        )

    def get_kits(self, collection):
        """Its own kits and those of the collections below it, like the entries."""
        return [
            {
                "id": kit.pk, "name": kit.name, "items": kit_contents(kit), "added_at": row.added_at, "hidden": row.hidden,
                "from_collection": self.from_collection(collection, row),
            }
            for row, kit in collection_kits(collection, self.get_tree(collection))
        ]

    def from_collection(self, collection, row):
        """The collection below that an entry or kit comes from, where it can be removed or hidden. Null for its own."""
        if row.collection_id == collection.pk:
            return None
        return {"uuid": str(row.collection_id), "name": self.get_tree(collection).nodes[row.collection_id][0]}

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
        for key in ("categories", "tags"):
            released = settings[f"public_{key}"]
            choices[key] = [choice for choice in choices[key] if choice["count"] or choice["uuid"] in released]
        return {**settings, "choices": choices}

    def get_rule_tag_details(self, collection):
        return [{"uuid": str(tag.pk), "name": tag.name, "color": tag.color} for tag in collection.rule_tags.all()]

    def get_path(self, collection):
        tree = self.get_tree(collection)
        return [{"uuid": str(pk), "name": tree.nodes[pk][0]} for pk in tree.path(collection.pk)]

    def get_entries(self, collection):
        """Its own entries and those of the collections below it, which are named with them."""
        tree = self.get_tree(collection)
        items = list(CollectionEntry.objects.filter(pk__in=tree.items(collection.pk)).select_related("entry"))
        # By entry: the names of its tags that are in the rule of this collection.
        through_tags = defaultdict(list)
        for entry_id, name in InventoryEntry.tags.through.objects.filter(
            inventoryentry__collection_items__collection=collection, tag__rule_collections=collection,
        ).order_by("tag__name").values_list("inventoryentry_id", "tag__name"):
            through_tags[entry_id].append(name)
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
                # Not manual: only there by the rule, so it can't be removed here. Tags of the rule it has now.
                "manual": item.manual,
                "through_tags": through_tags[entry.pk] if item.collection_id == collection.pk else [],
                "from_collection": self.from_collection(collection, item),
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


class FilterSettingsSerializer(PublicFiltersValidationMixin, ChangedFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = Collection
        fields = ("show_manufacturer", "public_categories", "public_tags")

    @transaction.atomic
    def update(self, instance, validated_data):
        for field in ("public_categories", "public_tags"):
            if field in validated_data:
                getattr(instance, field).set(validated_data.pop(field))
        return super().update(instance, validated_data)

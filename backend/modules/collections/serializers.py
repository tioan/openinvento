from rest_framework import serializers

from inventory.models import Inventory, InventoryEntry
from inventory.serializers import ProtectedImageField

from .models import Collection, CollectionEntry, EditMode
from .tree import CollectionTree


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
    # Checked in the view, where other changes are locked out.
    parent = serializers.PrimaryKeyRelatedField(queryset=Collection.objects.none(), required=False, allow_null=True)
    owner = serializers.SerializerMethodField()
    cover = serializers.SerializerMethodField()
    entry_count = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()
    is_public = serializers.SerializerMethodField()
    public_token = serializers.SerializerMethodField()
    has_public_link = serializers.SerializerMethodField()

    class Meta:
        model = Collection
        fields = (
            "uuid", "inventory", "parent", "name", "description", "cover", "owner", "edit_mode", "entry_count",
            "permissions", "is_public", "public_token", "has_public_link", "created_at", "updated_at",
        )
        read_only_fields = ("uuid", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            self.fields["inventory"].queryset = request.user.inventories.all()
            self.fields["parent"].queryset = Collection.objects.filter(inventory__in=request.user.inventories.all())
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

    def to_representation(self, collection):
        data = super().to_representation(collection)
        if hasattr(collection, "has_entry"):
            data["has_entry"] = collection.has_entry
        return data


class CollectionDetailSerializer(CollectionSerializer):
    entries = serializers.SerializerMethodField()
    # The collections above it, the top one first.
    path = serializers.SerializerMethodField()

    class Meta(CollectionSerializer.Meta):
        fields = CollectionSerializer.Meta.fields + ("entries", "path")

    def get_path(self, collection):
        tree = self.get_tree(collection)
        return [{"uuid": str(pk), "name": tree.nodes[pk][0]} for pk in tree.path(collection.pk)]

    def get_entries(self, collection):
        """Its own entries and those of the collections below it, which are named with them."""
        tree = self.get_tree(collection)
        items = list(CollectionEntry.objects.filter(pk__in=tree.items(collection.pk)).select_related("entry"))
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
                # Null for its own entries. The others can only be removed or hidden there.
                "from_collection": None if item.collection_id == collection.pk else {
                    "uuid": str(item.collection_id), "name": tree.nodes[item.collection_id][0],
                },
            })
        return result


class CoverSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    # A declared field doesn't get the model field's validators, so pass them on: JPEG and PNG only,
    # the size limit and no data appended to the image.
    cover = serializers.ImageField(validators=Collection._meta.get_field("cover").validators)

    class Meta:
        model = Collection
        fields = ("cover",)

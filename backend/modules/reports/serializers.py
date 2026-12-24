from rest_framework import serializers

from inventory.models import InventoryEntry
from inventory.serializers import ProtectedImageField


class IncompleteEntrySerializer(serializers.ModelSerializer):
    """An entry with what it lacks. Needs `places` in the context: {uuid: (name, parent uuid)}."""

    image = ProtectedImageField(read_only=True)
    location = serializers.SerializerMethodField()
    missing = serializers.SerializerMethodField()

    class Meta:
        model = InventoryEntry
        fields = ("uuid", "name", "type", "icon", "image", "location", "missing")
        read_only_fields = fields

    def get_location(self, entry):
        """The names of the places around the entry, from the outermost to the innermost."""
        names = []
        parent_id = entry.parent_id
        while parent_id is not None:
            name, parent_id = self.context["places"][parent_id]
            names.append(name)
        return names[::-1]

    def get_missing(self, entry):
        missing = [] if entry.image else ["image"]
        if entry.type == "article":
            if entry.category_id is None:
                missing.append("category")
            if entry.parent_id is None:
                missing.append("location")
        return missing

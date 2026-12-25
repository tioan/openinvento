from rest_framework import serializers

from inventory.models import InventoryEntry

from .models import Note


class NoteSerializer(serializers.ModelSerializer):
    entry = serializers.PrimaryKeyRelatedField(queryset=InventoryEntry.objects.none())
    entry_name = serializers.CharField(source="entry.name", read_only=True)
    entry_type = serializers.CharField(source="entry.type", read_only=True)

    class Meta:
        model = Note
        fields = ("id", "entry", "entry_name", "entry_type", "text", "created_at")

    def get_fields(self):
        fields = super().get_fields()
        # Only entries of inventories the user is a member of.
        fields["entry"].queryset = InventoryEntry.objects.filter(inventory__users=self.context["request"].user)
        return fields

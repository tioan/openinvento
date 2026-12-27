"""Refusing archived entries where something is only possible with those that are still there (see lifecycle.py)."""

from rest_framework import serializers

from openinvento.api_errors import ApiError, api_error

from .models import InventoryEntry

# How many entries an error names. The count is always the full one.
MAX_NAMES = 20


def require_present(*entries):
    """Refuse if one of these entries is archived. The names are for the message, the IDs for a selection."""
    if archived := [entry for entry in entries if entry.archived]:
        archived.sort(key=lambda entry: (entry.name.casefold(), str(entry.pk)))
        raise api_error(ApiError.ENTRY_ARCHIVED, params={
            "count": len(archived),
            "entries": [{"uuid": str(entry.pk), "name": entry.name} for entry in archived[:MAX_NAMES]],
            "uuids": [str(entry.pk) for entry in archived],
        })


class RecordedEntryField(serializers.Field):
    """The ID of the entry that a record is about, or None as soon as it is in the trash, as after deleting it for good."""

    def __init__(self, **kwargs):
        super().__init__(read_only=True, **kwargs)

    def to_representation(self, entry):
        return entry.pk if entry.trashed_at is None else None


class PresentEntryField(serializers.PrimaryKeyRelatedField):
    """An entry for something new. An archived one is refused by name, unless the record has it already.

    Give it a queryset of ``InventoryEntry.with_archived``, otherwise archived entries look as if they didn't exist.
    """

    def __init__(self, **kwargs):
        super().__init__(**{"queryset": InventoryEntry.with_archived.none(), **kwargs})

    def to_internal_value(self, data):
        entry = super().to_internal_value(data)
        if entry.pk != getattr(getattr(self.parent, "instance", None), "entry_id", None):
            require_present(entry)
        return entry

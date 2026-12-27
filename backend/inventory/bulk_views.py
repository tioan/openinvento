"""Changing many entries with one request: {"entries": [<uuid>, ...], ...}.

A route for each action, because each view asks for one role. The entries have to be in one inventory, 500 at most. If one
of them can't be changed, nothing changes, and params.entries of the error names those it is about.
The answer is {"changed", "unchanged"}, where an entry that already was as wanted counts as unchanged.
"""

import uuid

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from . import bulk
from .bulk_inventory import check_move_to_inventory, move_to_inventory
from .entry_columns import csv_response, is_column
from .entry_events import entry_batch, entry_changes_by
from .lifecycle import EntryStatus, visible
from .models import InventoryEntry
from .pieces import locked_entries
from .present import require_present
from .quick_changes import MAX_QUANTITY
from .serializers import InventoryEntrySerializer
from .statuses import CONTENTS_CHOICES, MOVE_UP, change_status, check_status
from .views import InventoryEntryViewSet, InventoryScopedAPIView


class BulkView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """What all actions have in common. A subclass has a serializer for the rest of the request, and change()."""
    api_key_scope = READ_WRITE
    required_action = "edit"
    serializer_class = serializers.Serializer
    # Whether it makes sense for entries that are archived.
    for_archived = True

    def post(self, request):
        entry_ids, data = self.requested_ids(request.data), self.requested_data(request.data)
        # Asks for the role before the lock, which writes, and again behind it, because the entries can be in another
        # inventory by then.
        self.find(entry_ids)
        with entry_changes_by(request.user), entry_batch(), locked_entries(entry_ids):
            return Response(self.change(self.find(entry_ids), **data))

    def requested_data(self, data):
        serializer = self.serializer_class(data=data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    @staticmethod
    def requested_ids(data):
        values = data.get("entries") if isinstance(data, dict) else None
        try:
            entry_ids = list(dict.fromkeys(uuid.UUID(value) for value in values))
        except (TypeError, ValueError, AttributeError):
            entry_ids = []
        if not entry_ids or not isinstance(values, list) or len(entry_ids) > bulk.MAX_ENTRIES:
            raise invalid_parameter("entries", max_items=bulk.MAX_ENTRIES)
        return entry_ids

    def accessible_entries(self):
        return InventoryEntry.with_archived.filter(inventory__in=self.get_accessible_inventories())

    def find(self, entry_ids):
        """{ID: entry} in the order of the request. The role has to allow the action in their inventory."""
        found = self.accessible_entries().select_related("inventory").in_bulk(entry_ids)
        if missing := [str(pk) for pk in entry_ids if pk not in found]:
            raise api_error(ApiError.INACCESSIBLE_ITEMS, params={"uuids": missing})
        inventories = {entry.inventory_id: entry for entry in found.values()}
        if len(inventories) > 1:
            raise api_error(ApiError.ENTRIES_OF_SEVERAL_INVENTORIES)
        self.require_role(next(iter(inventories.values())))
        if not self.for_archived:
            require_present(*found.values())
        return {pk: found[pk] for pk in entry_ids}

    def change(self, entries, **data):
        raise NotImplementedError


class PlaceSerializer(serializers.Serializer):
    parent = serializers.UUIDField(allow_null=True)


class BulkMoveView(BulkView):
    """Move entries: {"parent": <uuid or null>}. ``carried`` counts those that are in a selected box and stay in it."""
    serializer_class = PlaceSerializer
    for_archived = False

    def change(self, entries, parent):
        place = self.accessible_entries().filter(visible(), pk=parent).first() if parent else None
        if parent and place is None:
            raise invalid_parameter("parent")
        return bulk.move(entries, place)


class TagChangesSerializer(serializers.Serializer):
    add = serializers.ListField(child=serializers.UUIDField(), max_length=100, default=list)
    remove = serializers.ListField(child=serializers.UUIDField(), max_length=100, default=list)


class BulkTagsView(BulkView):
    """Add and remove tags: {"add": [<uuid of a tag>, ...], "remove": [...]}. The other tags of an entry stay."""
    serializer_class = TagChangesSerializer

    def change(self, entries, add, remove):
        return bulk.change_tags(entries, add, remove)


class CategorySerializer(serializers.Serializer):
    category = serializers.UUIDField(allow_null=True)


class BulkCategoryView(BulkView):
    """Change the category: {"category": <uuid or null>}."""
    serializer_class = CategorySerializer

    def change(self, entries, category):
        return bulk.change_category(entries, category)


class FieldValueSerializer(serializers.Serializer):
    field = serializers.UUIDField()
    value = serializers.JSONField(required=False, allow_null=True)
    notify_on_date = serializers.BooleanField(default=False)
    remove = serializers.BooleanField(default=False)


class BulkFieldView(BulkView):
    """Set one field: {"field": <uuid>, "value": ..., "notify_on_date": false}, or remove it: {"field", "remove": true}.

    The value has to fit the type of the field. Barcodes and serial numbers are different on each entry, so not here.
    """
    serializer_class = FieldValueSerializer

    def change(self, entries, field, notify_on_date, remove, **data):
        if remove == ("value" in data):
            raise invalid_parameter("value")
        if remove:
            return bulk.remove_field(entries, field)
        return bulk.set_field(entries, field, data["value"], notify_on_date)


class StockSettingsSerializer(serializers.Serializer):
    stock_tracking = serializers.BooleanField(required=False)
    minimum_quantity = serializers.FloatField(required=False, allow_null=True, min_value=0, max_value=MAX_QUANTITY)

    def validate_minimum_quantity(self, value):
        return int(value) if value is not None and value.is_integer() else value


class BulkStockView(BulkView):
    """Articles only: {"stock_tracking": true, "minimum_quantity": <number or null>}, one of them or both."""
    serializer_class = StockSettingsSerializer
    for_archived = False

    def change(self, entries, **data):
        if not data:
            raise invalid_parameter("stock_tracking")
        return bulk.change_stock_settings(entries, **data)


class BulkExportView(BulkView):
    """Entries as CSV: {"columns": ["name", ...]}, see entry_columns.py. The rows have the order of the request."""
    api_key_scope = "read"
    required_action = "read"
    MAX_COLUMNS = 100

    def post(self, request):
        entry_ids, columns = self.requested_ids(request.data), self.requested_columns(request.data)
        entry = next(iter(self.find(entry_ids).values()))
        # All of the inventory, because the location has the names of the places.
        return csv_response(InventoryEntry.with_archived.filter(inventory=entry.inventory_id), entry_ids, columns)

    def requested_columns(self, data):
        columns = data.get("columns")
        if (
            not isinstance(columns, list) or not 0 < len(columns) <= self.MAX_COLUMNS
            or not all(isinstance(column, str) and is_column(column) for column in columns)
        ):
            raise invalid_parameter("columns")
        return list(dict.fromkeys(columns))


class StatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=EntryStatus.choices)
    date = serializers.DateField(allow_null=True, default=None)
    note = serializers.CharField(allow_blank=True, default="", max_length=InventoryEntry._meta.get_field("status_note").max_length)
    contents = serializers.ChoiceField(choices=CONTENTS_CHOICES, default=MOVE_UP)
    include_busy = serializers.BooleanField(default=False)
    parent = serializers.UUIDField(allow_null=True, default=None)
    check_only = serializers.BooleanField(default=False)


class BulkStatusView(BulkView):
    """Change the status: {"status": "sold", "date": "2026-12-03", "note": "eBay, 40 €"}, see statuses.py.

    ``contents`` says what happens to what is in a place that gets archived: with "move_up" it moves to where the place
    is, with "along" it gets the same status. Going back to active, "along" takes back what was archived together with
    the place, and ``parent`` is for entries whose place is archived or deleted. If something is lent out or came back
    with a problem, it takes ``include_busy``. The answer also counts what went ``along`` and what ``moved``.

    {"check_only": true} changes nothing and answers with ``inside``, ``can_move_up``, ``uses``, ``promises`` and
    ``need_place``.
    """
    serializer_class = StatusSerializer

    def change(self, entries, status, contents, check_only, **data):
        if check_only:
            return check_status(entries, status, contents)
        return change_status(entries, status, contents=contents, **data)


class EntryStatusView(BulkStatusView):
    """The same for one entry, without ``entries``. The answer is the entry."""

    def post(self, request, entry_uuid):
        data = self.requested_data(request.data)
        entries = self.accessible_entries().select_related("inventory")
        # Asks for the role before the lock and again behind it, as BulkView does.
        self.require_role(get_object_or_404(entries, pk=entry_uuid))
        with entry_changes_by(request.user), entry_batch(), locked_entries([entry_uuid]):
            result = self.change({entry_uuid: self.require_role(get_object_or_404(entries, pk=entry_uuid))}, **data)
        if data["check_only"]:
            return Response(result)
        entry = InventoryEntry.with_archived.select_related(*InventoryEntryViewSet.select_related_fields).get(pk=entry_uuid)
        return Response(InventoryEntrySerializer(entry, context={"request": request}).data)


class DeletionSerializer(serializers.Serializer):
    keep_box_contents = serializers.BooleanField(default=False)
    keep_area_contents = serializers.BooleanField(default=False)
    check_only = serializers.BooleanField(default=False)
    expected_count = serializers.IntegerField(required=False)
    include_busy = serializers.BooleanField(default=False)
    permanently = serializers.BooleanField(default=False)


class BulkDeleteView(BulkView):
    """Move entries to the trash with everything in them, or remove them at once with ``permanently``.

    {"check_only": true} deletes nothing and answers with ``count``, ``nested`` (how many of them are only contents),
    ``by_type`` and ``uses`` (see deleting.py). To delete, repeat the count as ``expected_count``. If something is in use,
    it takes ``include_busy`` as well. With ``keep_box_contents``, the contents of the selected boxes move up, with
    ``keep_area_contents`` those of the selected areas. If areas are selected, the check also has
    ``can_keep_area_contents``: whether everything directly in them may be where it would move to.
    """
    required_action = "delete"
    serializer_class = DeletionSerializer

    def change(
        self, entries, keep_box_contents, keep_area_contents, check_only, include_busy, permanently, expected_count=None,
    ):
        if check_only:
            return bulk.check_deletion(entries, keep_box_contents, keep_area_contents)
        if expected_count is None:
            raise invalid_parameter("expected_count")
        return bulk.delete(entries, expected_count, keep_box_contents, include_busy, keep_area_contents, permanently)


class NewInventorySerializer(serializers.Serializer):
    parent = serializers.UUIDField(allow_null=True, default=None)
    inventory = serializers.UUIDField()
    drop_unmatched = serializers.BooleanField(default=False)
    check_only = serializers.BooleanField(default=False)


class BulkInventoryView(BulkView):
    """Move entries to another inventory with everything in them: {"inventory": <uuid>, "parent": <uuid or null>}.

    It takes the right to delete in the old inventory and to edit in the new one. With {"check_only": true} nothing
    moves, and the answer is ``count``, ``nested`` (how many of them are only contents), ``top_types`` (the types of what
    needs a place), ``new_tags`` and ``lost``: the categories and fields that the new inventory doesn't have, with the
    number of entries. If there are any, it takes ``drop_unmatched`` to move.
    """
    required_action = "delete"
    serializer_class = NewInventorySerializer
    for_archived = False

    def change(self, entries, inventory, parent, drop_unmatched, check_only):
        target = self.get_accessible_inventories().filter(pk=inventory).first()
        if target is None:
            raise invalid_parameter("inventory")
        self.require_role(target, "edit")
        if check_only:
            return check_move_to_inventory(entries, target)
        place = self.accessible_entries().filter(visible(), pk=parent).first() if parent else None
        if parent and place is None:
            raise invalid_parameter("parent")
        return move_to_inventory(entries, target, place, drop_unmatched)

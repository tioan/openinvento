"""The trash of an inventory: what is in it, restoring, and removing for good (see trash.py). All of it takes the right to
delete. How long something stays there is ``trash_days`` of the inventory, which Admins change with its other settings.
"""

from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from openinvento.api_errors import invalid_parameter

from . import trash
from .bulk import parents_of_all, places_above
from .bulk_views import BulkView
from .history import person_name
from .models import InventoryEntry
from .views import InventoryScopedAPIView


def _number(request, name, default, lowest, highest):
    try:
        number = int(request.query_params.get(name, default))
    except ValueError:
        raise invalid_parameter(name) from None
    if not lowest <= number <= highest:
        raise invalid_parameter(name)
    return number


class TrashView(StandardOrAPIKeyAuthMixin, InventoryScopedAPIView):
    """What was deleted, newest first: one row for each entry that was deleted, with the number of those ``inside`` it.

    ``place`` has the names of what it was in, from the outside in. ``removed_on`` is None if something of it was changed
    after it was deleted, because then it stays until somebody decides.

    - q: only entries with this in their name or identifier, or with something in them that has it
    - limit (up to 100) and offset
    - days: only answers how many entries would be ``overdue`` with this number of days
    """
    api_key_scope = "read"
    required_action = "delete"
    MAX_DAYS = 365

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        found = trash.deleted_in(inventory.pk)
        if "days" in request.query_params:
            late = trash.overdue(found, _number(request, "days", 0, 1, self.MAX_DAYS))
            return Response({"overdue": len({pk for deleted in late for pk in deleted.inside})})
        limit, offset = _number(request, "limit", 50, 1, 100), _number(request, "offset", 0, 0, 10**9)
        chosen = list(found.values())
        if query := request.query_params.get("q", "").strip().casefold():
            texts = InventoryEntry.everything.filter(inventory=inventory, trashed_at__isnull=False)
            matching = {
                pk for pk, *values in texts.order_by().values_list("pk", "name", "identifier")
                if any(query in value.casefold() for value in values)
            }
            chosen = [deleted for deleted in chosen if not deleted.members.isdisjoint(matching)]
        chosen.sort(key=lambda deleted: (deleted.trashed_at, str(deleted.root)), reverse=True)
        return Response({
            "count": len(chosen),
            "entries": len({pk for deleted in found.values() for pk in deleted.inside}),
            "days": inventory.trash_days,
            "results": self.rows(inventory, chosen[offset:offset + limit]),
        })

    @staticmethod
    def rows(inventory, some):
        parents = parents_of_all(inventory.pk) if some else {}
        above = {deleted.root: list(places_above(deleted.root, parents)) for deleted in some}
        names = InventoryEntry.everything.filter(pk__in={pk for places in above.values() for pk in places})
        names = dict(names.order_by().values_list("pk", "name"))
        entries = InventoryEntry.everything.select_related("trashed_by").in_bulk([deleted.root for deleted in some])
        for deleted in some:
            entry = entries[deleted.root]
            yield {
                "uuid": entry.pk, "name": entry.name, "identifier": entry.identifier, "type": entry.type,
                "icon": entry.icon, "quantity": entry.quantity, "status": entry.status,
                "place": [names[pk] for pk in reversed(above[deleted.root])],
                "inside": len(deleted.inside) - 1,
                "deleted_at": entry.trashed_at,
                "deleted_by": person_name(entry.trashed_by) if entry.trashed_by else None,
                "removed_on": None if deleted.in_use_again else timezone.localdate(
                    entry.trashed_at + timedelta(days=inventory.trash_days),
                ),
            }


class TrashActionView(BulkView):
    """For entries that are in the trash. One that was deleted together with others stands for all of them."""
    required_action = "delete"
    api_key_scope = READ_WRITE

    def accessible_entries(self):
        return InventoryEntry.everything.filter(inventory__in=self.get_accessible_inventories(), trashed_at__isnull=False)


class RestoreSerializer(serializers.Serializer):
    parent = serializers.UUIDField(allow_null=True, default=None)


class TrashRestoreView(TrashActionView):
    """Restore entries: {"entries": [<uuid>, ...], "parent": <uuid>}, with everything that was deleted with them.

    Each goes to where it was or, if that is hidden, to the nearest place above that is there. ``parent`` is for those that
    can't be in that one. The answer is {"restored", "moved"}.
    """
    serializer_class = RestoreSerializer

    def change(self, entries, parent):
        return trash.restore(entries, parent)


class RemovalSerializer(serializers.Serializer):
    check_only = serializers.BooleanField(default=False)
    expected_count = serializers.IntegerField(required=False)


class TrashRemoveView(TrashActionView):
    """Remove entries for good: {"entries": [<uuid>, ...]}, or {"inventory": <uuid>} to empty its trash.

    {"check_only": true} removes nothing and answers with ``count``, everything in them included, and ``uses``. To remove
    them, repeat the count as ``expected_count``.
    """
    serializer_class = RemovalSerializer

    def requested_ids(self, data):
        if isinstance(data, dict) and "inventory" in data and "entries" not in data:
            field = serializers.PrimaryKeyRelatedField(queryset=self.get_accessible_inventories())
            try:
                inventory = field.run_validation(data["inventory"])
            except serializers.ValidationError:
                raise invalid_parameter("inventory") from None
            self.require_role(inventory)
            return list(trash.deleted_in(inventory.pk))
        return super().requested_ids(data)

    def find(self, entry_ids):
        return super().find(entry_ids) if entry_ids else {}

    def change(self, entries, check_only, expected_count=None):
        if check_only:
            return trash.check_removal(entries) if entries else {"count": 0, "uses": {}}
        if expected_count is None:
            raise invalid_parameter("expected_count")
        return trash.remove(entries, expected_count) if entries else {"removed": 0}

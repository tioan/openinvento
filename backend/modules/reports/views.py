from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import InventoryAccessMixin
from inventory.models import InventoryEntry, Label
from inventory.params import validate_inventory_uuid_param
from openinvento.api_errors import invalid_parameter, required_parameter

from .duplicates import find_duplicates
from .expiring import expiring_values
from .serializers import IncompleteEntrySerializer, ReportEntrySerializer
from .unused import MONTHS, months_before, unused_since


class ReportView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """A report on an inventory (?inventory=<uuid>). A subclass has report()."""
    permission_classes = (IsAuthenticated,)
    api_key_scope = "read"
    required_action = "read"

    def get(self, request):
        inventory_uuid = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if inventory_uuid is None:
            raise required_parameter("inventory")
        return Response(self.report(self.get_inventory(request, inventory_uuid)))

    def report(self, inventory):
        raise NotImplementedError

    def serialize(self, inventory, entries, serializer=ReportEntrySerializer):
        # The names of all places at once, to show where each entry is without a query per level.
        places = {
            pk: (name, parent_id)
            for pk, name, parent_id in InventoryEntry.objects.filter(inventory=inventory, children__isnull=False)
            .distinct().values_list("pk", "name", "parent_id")
        }
        return serializer(entries, many=True, context={"request": self.request, "places": places}).data

    def by_id(self, inventory, ids):
        """{id: what the lists show of the entry}."""
        entries = list(InventoryEntry.objects.filter(inventory=inventory).in_bulk(ids).values())
        return {entry.pk: data for entry, data in zip(entries, self.serialize(inventory, entries), strict=True)}


class IncompleteEntriesView(ReportView):
    """The entries of an inventory (?inventory=<uuid>) that lack basic information.

    `missing` of each entry lists what it lacks: "image" (articles and boxes), "category" and "location" (articles
    only) and "label_code". Entries that lack nothing are left out.
    """

    def report(self, inventory):
        without_image = Q(image__isnull=True) | Q(image="")
        incomplete = InventoryEntry.objects.filter(inventory=inventory).annotate(
            has_label=Exists(Label.objects.filter(entry=OuterRef("pk"))),
        ).filter(
            Q(has_label=False)
            | Q(type="box") & without_image
            | Q(type="article") & (without_image | Q(category__isnull=True) | Q(parent__isnull=True))
        ).order_by("name", "pk")
        return self.serialize(inventory, incomplete, IncompleteEntrySerializer)


class UnusedEntriesView(ReportView):
    """Articles that nobody has used for some months (?months=3, 6, 12 or 24), the longest unused first.

    `last_used` is when the article was last created, changed, moved, lent out or returned, or when its quantity last
    changed. Changes of tags don't count. What is lent out at the moment is in use. See unused.py.
    """

    def report(self, inventory):
        months = self.request.query_params.get("months", "")
        if months not in map(str, MONTHS):
            raise invalid_parameter("months", allowed=list(MONTHS))
        found = unused_since(inventory, months_before(timezone.now(), int(months)))
        entries = self.by_id(inventory, list(found))
        return [
            {**entries[pk], "last_used": last}
            for pk, last in sorted(found.items(), key=lambda item: (item[1], entries[item[0]]["name"]))
        ]


class DuplicateEntriesView(ReportView):
    """Groups of articles that may be the same: [{"reason": "barcode" or "name", "code", "entries"}].

    `code` is the product barcode they have in common, or null for names that are very similar. See duplicates.py.
    """

    def report(self, inventory):
        groups = find_duplicates(inventory)
        entries = self.by_id(inventory, {pk for _, _, ids in groups for pk in ids})
        return [{"reason": reason, "code": code, "entries": [entries[pk] for pk in ids]} for reason, code, ids in groups]


class ExpiringEntriesView(ReportView):
    """Entries with a date field that has a reminder for today or the next 30 days, by `date`.

    `field` is {"key", "label"}. An entry with several such dates is there once for each.
    """

    def report(self, inventory):
        values = expiring_values(inventory)
        entries = self.by_id(inventory, {pk for _, pk, _, _ in values})
        return [{**entries[pk], "date": day, "field": {"key": key, "label": label}} for day, pk, key, label in values]

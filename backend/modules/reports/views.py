from django.db.models import Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import InventoryAccessMixin
from inventory.models import InventoryEntry
from inventory.params import validate_inventory_uuid_param
from openinvento.api_errors import required_parameter

from .serializers import IncompleteEntrySerializer


class IncompleteEntriesView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """The entries of an inventory (?inventory=<uuid>) that lack basic information.

    `missing` of each entry lists what it lacks: "image" (articles and boxes), "category" and "location"
    (articles only). Areas and shelves are left out, and so are entries that lack nothing.
    """
    permission_classes = (IsAuthenticated,)
    api_key_scope = "read"
    required_action = "read"

    def get(self, request):
        inventory_uuid = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if inventory_uuid is None:
            raise required_parameter("inventory")
        inventory = self.get_inventory(request, inventory_uuid)

        entries = InventoryEntry.objects.filter(inventory=inventory)
        without_image = Q(image__isnull=True) | Q(image="")
        incomplete = entries.filter(
            Q(type="box") & without_image
            | Q(type="article") & (without_image | Q(category__isnull=True) | Q(parent__isnull=True))
        ).order_by("name", "pk")

        # The names of all places at once, to show where each entry is without a query per level.
        places = {
            pk: (name, parent_id)
            for pk, name, parent_id in entries.filter(children__isnull=False).distinct().values_list("pk", "name", "parent_id")
        }
        serializer = IncompleteEntrySerializer(incomplete, many=True, context={"request": request, "places": places})
        return Response(serializer.data)

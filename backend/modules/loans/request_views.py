"""The requests of members, see member_requests.py."""

from typing import ClassVar

from django.shortcuts import get_object_or_404
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from inventory.params import validate_inventory_uuid_param
from modules.visitor_requests import RequestState, withdraw_request
from openinvento.api_errors import ApiError, api_error

from .availability import locked_entries
from .member_requests import (
    MAX_OPEN_REQUESTS,
    NewReservationRequestSerializer,
    ReservationRequestSerializer,
    load_decisions,
    load_states,
    open_requests,
    visible_requests,
)
from .models import ReservationRequest, ReservationRequestItem
from .views import LoanAccessMixin, all_lines, entry_ids


class ReservationRequestViewSet(StandardOrAPIKeyAuthMixin, LoanAccessMixin, viewsets.GenericViewSet):
    """The requests of the user, and those of all members for whoever decides on them."""

    api_key_scope = READ_WRITE
    required_action: ClassVar[dict[str, str]] = {"*": "read"}
    serializer_class = ReservationRequestSerializer
    permission_classes = (IsAuthenticated,)
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        requests = visible_requests(self.request.user)
        inventory = validate_inventory_uuid_param(self.request.query_params.get("inventory"))
        return requests.filter(inventory=inventory) if inventory else requests

    def data_of(self, requests):
        requests = load_decisions(load_states(requests), self.access)
        # The open ones first, and of these the one that starts next.
        waiting = sorted(
            (found for found in requests if found.state == RequestState.OPEN),
            key=lambda found: (found.starts_on, found.created_at),
        )
        others = [found for found in requests if found.state != RequestState.OPEN]
        return ReservationRequestSerializer(waiting + others, many=True, context={"access": self.access}).data

    def list(self, request):
        # One without items was withdrawn while the list was loaded.
        return Response([found for found in self.data_of(self.get_queryset()) if found["items"]])

    def create(self, request):
        """Ask for entries and kits. Refused like a reservation if something isn't free, but it takes no pieces."""
        serializer = NewReservationRequestSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        items, kits, inventory = fields.pop("items"), fields.pop("kits"), fields["inventory"]
        if not self.access.members_can_ask(inventory):
            raise api_error(ApiError.LOAN_REQUESTS_DISABLED)
        with locked_entries(entry_ids(items, kits)) as entries:
            all_lines(items, kits, entries, fields["starts_on"], fields["ends_on"])
            created = ReservationRequest.objects.create(requested_by=request.user, **fields)
            ReservationRequestItem.objects.bulk_create([
                *(ReservationRequestItem(
                    request=created, entry=item["entry"], name=item["entry"].name, quantity=item["quantity"],
                ) for item in items),
                *(ReservationRequestItem(request=created, kit=kit, name=kit.name) for kit in kits),
            ])
            # Counted after saving: the write makes simultaneous requests wait for each other. The error undoes it.
            if open_requests(request.user, inventory).count() > MAX_OPEN_REQUESTS:
                raise api_error(ApiError.LOAN_REQUESTS_FULL, params={"max": MAX_OPEN_REQUESTS})
        return Response(self.data_of([created])[0], status=201)

    def destroy(self, request, pk=None):
        """Withdraw an own open request, or take a finished one off the list. One that still has effects stays."""
        found = get_object_or_404(self.get_queryset().filter(requested_by=request.user), pk=pk)
        if load_states([found])[0].state in RequestState.FINISHED:
            found.delete()
        else:
            withdraw_request(found, ApiError.LOAN_REQUEST_CLOSED)
        return Response(status=204)

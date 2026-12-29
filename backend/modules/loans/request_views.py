"""The requests of members, see member_requests.py."""

from typing import ClassVar

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from inventory.params import validate_inventory_uuid_param
from modules.visitor_requests import (
    AcceptSerializer,
    RequestState,
    chosen_items,
    deciding,
    withdraw_request,
)
from openinvento.api_errors import ApiError, api_error

from .availability import from_today, locked_entries, same_days
from .member_requests import (
    MAX_OPEN_REQUESTS,
    NewReservationRequestSerializer,
    ReservationRequestSerializer,
    load_decisions,
    load_states,
    needed_pieces,
    open_requests,
    visible_requests,
)
from .models import ReservationRequest, ReservationRequestItem
from .notices import tell_deciders, tell_requester
from .views import LoanAccessMixin, all_lines, create_reservations, entry_ids


class ReservationRequestViewSet(StandardOrAPIKeyAuthMixin, LoanAccessMixin, viewsets.GenericViewSet):
    """The requests of the user, and those of all members for whoever decides on them."""

    api_key_scope = READ_WRITE
    required_action: ClassVar[dict[str, str]] = {"*": "read", "accept": "edit", "decline": "edit"}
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
        return ReservationRequestSerializer(waiting + others, many=True, context={"request": self.request, "access": self.access}).data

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
            all_lines(items, kits, entries, same_days(fields["starts_on"], fields["ends_on"]))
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
            tell_deciders(created, self.access)
        return Response(self.data_of([created])[0], status=201)

    def destroy(self, request, pk=None):
        """Withdraw an own open request, or take a finished one off the list. One that still has effects stays."""
        found = get_object_or_404(self.get_queryset().filter(requested_by=request.user), pk=pk)
        if load_states([found])[0].state in RequestState.FINISHED:
            found.delete()
        else:
            withdraw_request(found, ApiError.LOAN_REQUEST_CLOSED)
        return Response(status=204)

    def deciding(self, pk, status, **changes):
        """Close an open request, see modules/visitor_requests.py. The switch of the inventory says who may."""
        found = get_object_or_404(
            ReservationRequest.objects.filter(inventory__in=self.get_accessible_inventories()).select_related("inventory"),
            pk=pk,
        )
        self.require_role(found, self.access.deciding_action(found))
        return deciding(
            visible_requests(self.request.user), pk, self.request.user, self.request.data, status,
            ApiError.LOAN_REQUEST_CLOSED, **changes,
        )

    @action(detail=True, methods=("post",))
    def accept(self, request, pk=None):
        """Reserve it in the name of the member: {"answer": "...", "items": [<id>, ...]}.

        The items that aren't named are declined; without ``items``, everything is accepted.
        """
        serializer = AcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with self.deciding(pk, ReservationRequest.Status.ACCEPTED) as found:
            items = list(found.items.select_related("entry", "kit").prefetch_related("kit__items__entry"))
            chosen = chosen_items(items, serializer.validated_data.get("items"))
            if found.needs_everything and len(chosen) < len(items):
                raise api_error(ApiError.LOAN_REQUEST_ALL_OR_NOTHING)
            self.reserve(found, chosen)
            tell_requester(found, self.access)
        return self.respond_with(found)

    @staticmethod
    def reserve(found, chosen):
        """Reserve all of the chosen items, or refuse it. What was asked for days that are over counts from today on."""
        start, end = from_today(found.starts_on, found.ends_on, found.inventory)
        single = [{"entry": item.entry, "quantity": item.quantity, "item": item} for item in chosen if item.kit is None]
        of_kits = [item for item in chosen if item.kit is not None]
        if not all(needed_pieces(found, item) for item in chosen):
            raise api_error(ApiError.LOAN_REQUEST_NOT_BOOKABLE)
        with locked_entries(entry_ids(single, [item.kit for item in of_kits])) as entries:
            # Deleted a moment ago.
            if any(wanted["entry"].pk not in entries for wanted in single):
                raise api_error(ApiError.LOAN_REQUEST_NOT_BOOKABLE)
            lines, kits = all_lines(single, [item.kit for item in of_kits], entries, same_days(start, end))
            common = {"reserved_by": found.requested_by, "starts_on": start, "ends_on": end}
            for wanted, line in zip(single, lines, strict=True):
                create_reservations([line], (), request_item=wanted["item"], **common)
            for item, kit in zip(of_kits, kits, strict=True):
                create_reservations((), [kit], request_item=item, **common)
        ReservationRequestItem.objects.filter(pk__in=[item.pk for item in chosen]).update(accepted=True)

    @action(detail=True, methods=("post",))
    def decline(self, request, pk=None):
        """{"answer": "..."} is shown to the member."""
        with self.deciding(pk, ReservationRequest.Status.DECLINED, closed_at=timezone.now()) as found:
            tell_requester(found, self.access)
        return self.respond_with(found)

    def respond_with(self, found):
        return Response(self.data_of([ReservationRequest.objects.select_related("inventory", "requested_by").get(pk=found.pk)])[0])

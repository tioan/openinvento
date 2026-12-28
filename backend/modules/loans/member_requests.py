"""Members ask for entries and kits that they may not lend themselves, and others decide on it.

An open request takes no pieces. Accepting it makes ordinary reservations in the name of the member, and from there on
only LoanAccess.can_lend() treats them differently. What became of an accepted item is read from its reservations.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Q, prefetch_related_objects
from django.utils import timezone
from rest_framework import serializers

from account_auth.profile_images import images_in
from account_auth.roles import inventories_for, user_may
from inventory.days import today, tolerance
from inventory.models import InventoryEntry
from inventory.serializers import InventoryField
from modules.visitor_requests import RequestState

from .access import decided_inventories
from .availability import (
    Line,
    available,
    from_today,
    unavailable_groups,
    usages_by_entry,
)
from .calendar import REQUEST, CalendarItem
from .lending_provider import booking_state, state_of_several
from .locks import locked_ids
from .models import (
    LENDABLE_TYPES,
    ReservationRequest,
    ReservationRequestItem,
)
from .serializers import PeriodMixin, SeveralSerializer

# Of one member in one inventory. Each request notifies everybody who decides.
MAX_OPEN_REQUESTS = 20
# How long finished requests are kept. What was reserved and lent stays.
RETENTION = timedelta(days=90)


def visible_requests(user):
    """The own requests, and those the user decides on. Open ones of somebody who has left are hidden."""
    return ReservationRequest.objects.filter(
        Q(requested_by=user) | Q(inventory__in=decided_inventories(user)),
        ~Q(status=ReservationRequest.Status.OPEN) | Q(user_may("read", user="requested_by")),
        inventory__in=inventories_for(user),
    ).select_related("inventory", "requested_by")


def open_requests(user, inventory):
    """Those of the user that still wait for a decision."""
    return ReservationRequest.objects.filter(
        requested_by=user, inventory=inventory, status=ReservationRequest.Status.OPEN,
        ends_on__gte=today(inventory) - tolerance(inventory),
    )


@dataclass(frozen=True)
class RequestedEntry:
    """An entry that a member asks for, alone or as part of a kit."""

    request: ReservationRequest
    item: ReservationRequestItem
    entry: InventoryEntry
    quantity: int


def requested_entries(user, inventory, **period):
    """What the requests that still wait for a decision ask for, as far as the user sees them."""
    waiting = visible_requests(user).filter(
        inventory=inventory, status=ReservationRequest.Status.OPEN,
        ends_on__gte=today(inventory) - tolerance(inventory),
    ).filter(**period).order_by("starts_on", "pk").prefetch_related(
        "items__entry__inventory", "items__kit__items__entry__inventory",
    )
    return [
        RequestedEntry(request, item, entry, quantity)
        for request in waiting for item in request.items.all() for entry, quantity in needed_pieces(request, item)
    ]


def requested_items(user, inventory, first, last):
    """The requests for the calendar page. They take no pieces, so others don't learn of them, and neither does the feed."""
    return [
        CalendarItem(
            kind=REQUEST, pk=found.item.pk, entry=found.entry, user=found.request.requested_by, quantity=found.quantity,
            start=found.request.starts_on, end=found.request.ends_on, returned=False, notes="",
        )
        for found in requested_entries(user, inventory, starts_on__lte=last, ends_on__gte=first)
    ]


def load_states(requests):
    """Set ``state`` on the requests and on their items, and return the requests as a list."""
    requests = list(requests)
    prefetch_related_objects(
        requests, "items__entry", "items__kit__items__entry", "items__reservations__loan",
        "items__reservations__entry__inventory",
    )
    for request in requests:
        for item in request.items.all():
            item.state = _item_state(request, item)
        request.state = RequestState.of_request({item.state for item in request.items.all()})
    return requests


def _item_state(request, item):
    if request.status == ReservationRequest.Status.OPEN:
        return RequestState.EXPIRED if request.is_over() else RequestState.OPEN
    if not item.accepted:
        return RequestState.DECLINED
    return RequestState.of_booking(state_of_several({booking_state(found) for found in item.reservations.all()}))


def needed_pieces(request, item):
    """What an item needs, as pairs of an entry and a quantity. Empty if it is gone, or in another inventory now."""
    if item.kit is not None:
        return [(found.entry, found.quantity) for found in item.kit.current_items()]
    entry = item.entry
    if entry is None or entry.inventory_id != request.inventory_id or entry.type not in LENDABLE_TYPES:
        return []
    return [(entry, item.quantity)]


def load_decisions(requests, access):
    """Set what the user of ``access`` can do on requests from load_states().

    ``can_accept`` of an item doesn't say that it is free. That is in ``free_pieces``: the pieces of an entry that are
    free on every day, next to the items before it. A kit is one piece.
    """
    waiting = []
    for request in requests:
        request.can_decide = request.state == RequestState.OPEN and access.can_decide(request)
        for item in request.items.all():
            item.needed = needed_pieces(request, item) if request.can_decide else []
            item.can_accept, item.free_pieces, item.lendable = bool(item.needed), None, True
        if request.can_decide:
            waiting.append(request)
    # Once for all of them, so the number of queries doesn't depend on how many are waiting.
    needed = {entry.pk for request in waiting for item in request.items.all() for entry, _ in item.needed}
    known, locked = usages_by_entry(needed), locked_ids(needed)
    for request in requests:
        for item in request.items.all():
            if any(entry.pk in locked for entry, _ in item.needed):
                item.can_accept = item.lendable = False
        can_accept = [item.can_accept for item in request.items.all()]
        request.can_accept = all(can_accept) if request.needs_everything else any(can_accept)
    for request in waiting:
        items = [item for item in request.items.all() if item.can_accept]
        start, end = from_today(request.starts_on, request.ends_on, request.inventory)
        lines = [[Line(entry, start, end, quantity) for entry, quantity in item.needed] for item in items]
        missing = dict(unavailable_groups(lines, known))
        for index, item in enumerate(items):
            if item.kit is not None:
                item.free_pieces = 0 if index in missing else 1
            elif index in missing:
                item.free_pieces = missing[index][0][1]
            else:
                item.free_pieces = available(item.entry, start, end, known[item.entry.pk])
    return requests


class NewReservationRequestSerializer(PeriodMixin, SeveralSerializer):
    """What a member asks for, all of one inventory and for the same days."""

    inventory = InventoryField()

    class Meta:
        model = ReservationRequest
        fields = ("inventory", "items", "kits", "starts_on", "ends_on", "message", "needs_everything")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        chosen = [item["entry"] for item in attrs["items"]] + attrs["kits"]
        if any(found.inventory_id != attrs["inventory"].pk for found in chosen):
            raise serializers.ValidationError("Everything must belong to the inventory of the request.")
        return attrs


class ReservationRequestItemSerializer(serializers.ModelSerializer):
    entry = serializers.SerializerMethodField()
    state = serializers.CharField()
    can_accept = serializers.BooleanField()
    free_pieces = serializers.IntegerField()
    # False if it must not be lent out any more.
    lendable = serializers.BooleanField()
    # Once accepted, and several for a kit.
    reservations = serializers.PrimaryKeyRelatedField(many=True, read_only=True)

    class Meta:
        model = ReservationRequestItem
        fields = ("id", "entry", "kit", "name", "quantity", "state", "can_accept", "free_pieces", "lendable", "reservations")
        read_only_fields = fields

    def get_entry(self, item):
        """Not for an entry that is in another inventory now."""
        is_here = item.entry is not None and item.entry.inventory_id == item.request.inventory_id
        return item.entry_id if is_here else None


class ReservationRequestSerializer(serializers.ModelSerializer):
    """For the member who asks and for those who decide, nobody else. Needs a request from load_decisions().

    Whoever decides has to know who asks, so the name doesn't depend on the loan settings.
    """

    items = ReservationRequestItemSerializer(many=True)
    state = serializers.CharField()
    is_own = serializers.SerializerMethodField()
    can_decide = serializers.BooleanField()
    can_accept = serializers.BooleanField()
    requested_by_name = serializers.SerializerMethodField()
    requested_by_image = serializers.SerializerMethodField()

    class Meta:
        model = ReservationRequest
        fields = (
            "id", "inventory", "items", "starts_on", "ends_on", "message", "needs_everything", "state", "answer",
            "created_at", "decided_at", "is_own", "can_decide", "can_accept", "requested_by_name",
            "requested_by_image",
        )
        read_only_fields = fields

    def get_is_own(self, request):
        return self.context["access"].is_own(request.requested_by_id)

    def get_requested_by_name(self, request):
        return request.requested_by.name or request.requested_by.username

    def get_requested_by_image(self, request):
        return images_in(self.context).address(request.requested_by_id)


class RequestedEntrySerializer(serializers.Serializer):
    """What a scan shows of a request. Only for the member who asks and for those who decide."""

    id = serializers.IntegerField(source="request.pk")
    quantity = serializers.IntegerField()
    # Set when it is asked for as part of a kit.
    kit_name = serializers.SerializerMethodField()
    starts_on = serializers.DateField(source="request.starts_on")
    ends_on = serializers.DateField(source="request.ends_on")
    is_own = serializers.SerializerMethodField()
    requested_by_name = serializers.SerializerMethodField()
    requested_by_image = serializers.SerializerMethodField()

    def get_kit_name(self, found):
        return found.item.name if found.item.kit is not None else None

    def get_is_own(self, found):
        return self.context["access"].is_own(found.request.requested_by_id)

    def get_requested_by_name(self, found):
        return found.request.requested_by.name or found.request.requested_by.username

    def get_requested_by_image(self, found):
        return images_in(self.context).address(found.request.requested_by_id)


def delete_old_requests():
    """Delete finished requests after a while. Runs once a day, also while the module is disabled."""
    now = timezone.now()
    finished = [
        request.pk for request in load_states(ReservationRequest.objects.filter(closed_at__isnull=True))
        if request.state in RequestState.FINISHED
    ]
    ReservationRequest.objects.filter(pk__in=finished).update(closed_at=now)
    ReservationRequest.objects.filter(closed_at__lte=now - RETENTION).delete()

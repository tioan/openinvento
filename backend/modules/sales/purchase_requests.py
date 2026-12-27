"""Visitors of a sales page ask for something, and the owner or the members decide.

Accepting holds the pieces, see stock.py. From then on the hold says what became of an item: it goes away when
everything in it is sold or released, wherever that is done.
"""

from dataclasses import dataclass

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.role_views import InventoryAccessMixin
from account_auth.roles import members_who_may
from account_auth.services import notify_users
from inventory.models import InventoryEntry
from inventory.present import RecordedEntryField
from modules import lending, visitor_requests
from modules.visitor_requests import (
    AcceptSerializer,
    NewVisitorRequestSerializer,
    chosen_items,
    deciding,
    delete_after_retention,
    generate_request_token,
    get_request_by_token,
    withdraw_request,
)
from openinvento.api_errors import ApiError, ApiException, api_error

from .kits import listed_kits
from .models import (
    PRICE,
    KitOffer,
    Offer,
    PurchaseRequest,
    PurchaseRequestItem,
    SalesSettings,
)
from .pieces import held_for_buyers, holdable
from .public import (
    PublicSalesView,
    PublicView,
    shown_pieces,
    visible_kits,
    visible_offers,
)
from .stock import hold, hold_kit, settings_of

# Articles and kits in one request.
MAX_ITEMS = 20
# Bounds what a flood of requests from many addresses can do.
MAX_OPEN_REQUESTS = 100

Decision = PurchaseRequestItem.Decision


class RequestState:
    OPEN = "open"
    HELD = "held"
    SOLD = "sold"
    # It was held, but the sale didn't happen.
    RELEASED = "released"
    # Nobody answered in time.
    EXPIRED = "expired"
    DECLINED = "declined"

    FINISHED = frozenset({SOLD, RELEASED, EXPIRED, DECLINED})
    # The state of a request is the first one that one of its items has. It is finished once all of them are.
    BY_PRIORITY = (OPEN, HELD, SOLD, RELEASED, EXPIRED, DECLINED)


def load_states(purchase_requests):
    """Set ``state`` on the requests of this queryset and on their items, and return them as a list."""
    items = PurchaseRequestItem.objects.select_related("entry", "hold__offer__entry", "hold__kit_offer")
    purchase_requests = list(purchase_requests.prefetch_related(Prefetch("items", queryset=items)))
    for purchase_request in purchase_requests:
        states = set()
        for item in purchase_request.items.all():
            item.state = _item_state(purchase_request, item)
            states.add(item.state)
        purchase_request.state = next(state for state in RequestState.BY_PRIORITY if state in states)
    return purchase_requests


def _item_state(purchase_request, item):
    if PurchaseRequest.Status.DECLINED == purchase_request.status or item.decision == Decision.DECLINED:
        return RequestState.DECLINED
    if purchase_request.status == PurchaseRequest.Status.OPEN:
        return RequestState.EXPIRED if purchase_request.is_over() else RequestState.OPEN
    if item.decision != Decision.ACCEPTED:
        return RequestState.DECLINED
    if item.hold and _hold_counts(item.hold, purchase_request.inventory_id):
        return RequestState.HELD
    return RequestState.SOLD if item.sold_quantity else RequestState.RELEASED


def _hold_counts(held, inventory_id):
    """Not after its article was moved to another inventory."""
    if held.offer:
        return inventory_id == held.offer.inventory_id and held.offer.entry.is_in(inventory_id)
    return held.kit_offer.inventory_id == inventory_id


# For visitors


class NewItemSerializer(serializers.Serializer):
    # The public id of an article or of a kit.
    offer = serializers.UUIDField(required=False)
    kit = serializers.UUIDField(required=False)
    quantity = serializers.IntegerField(min_value=1, max_value=999_999, default=1)
    # For each piece or kit. Without it, the visitor pays the asking price.
    amount = serializers.DecimalField(
        PRICE["max_digits"], PRICE["decimal_places"], min_value=0, required=False, allow_null=True, default=None,
    )

    def validate(self, attrs):
        if ("offer" in attrs) == ("kit" in attrs):
            raise serializers.ValidationError("Send either an offer or a kit.")
        return attrs


class NewRequestSerializer(NewVisitorRequestSerializer):
    items = NewItemSerializer(many=True, allow_empty=False, max_length=MAX_ITEMS)

    class Meta(NewVisitorRequestSerializer.Meta):
        model = PurchaseRequest
        fields = (*NewVisitorRequestSerializer.Meta.fields, "needs_everything", "items")

    def validate_items(self, items):
        wanted = [item.get("offer") or item.get("kit") for item in items]
        if len(set(wanted)) < len(wanted):
            raise serializers.ValidationError("Name each article and kit only once.")
        return items


@dataclass(frozen=True)
class Buyable:
    """What a visitor can ask for, with the number of pieces or kits the page shows."""

    offer: Offer | KitOffer
    name: str
    pieces: int


def _buyable(sales):
    """What can be asked for on this page, by its public id. An article that is only sold in a kit can't."""
    kits = visible_kits(sales.inventory_id)
    offers = [offer for offer in visible_offers(sales.inventory_id, kits) if not offer.only_in_kits]
    held = held_for_buyers([offer.pk for offer in offers])
    found = {}
    for offer in offers:
        for_sale = offer.pieces_for_sale()
        found[offer.public_id] = Buyable(offer, offer.entry.name, shown_pieces(for_sale, for_sale - held.get(offer.pk, 0)))
    for kit in kits:
        stock = kit.offer.stock
        found[kit.offer.public_id] = Buyable(kit.offer, kit.name, shown_pieces(stock.for_sale, stock.unheld))
    return found


def _refuse(error, places):
    """The error names the items by their place in the request."""
    if places:
        raise api_error(error, params={"items": [{"index": index, **details} for index, details in places]})


def create_request(sales, data):
    """Save a visitor's request, tell the people who decide, and return the token of the visitor's private link."""
    serializer = NewRequestSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    fields = serializer.validated_data
    wanted = fields.pop("items")
    buyable = _buyable(sales)
    found = [buyable.get(item.get("offer") or item.get("kit")) for item in wanted]
    # Sold or taken off the page since the visitor opened it.
    _refuse(ApiError.SALES_REQUEST_OFFER_GONE, [(index, {}) for index, target in enumerate(found) if target is None])
    pairs = list(enumerate(zip(found, wanted, strict=True)))
    _refuse(ApiError.SALES_NOT_ENOUGH_PIECES, [
        (index, {"available": target.pieces}) for index, (target, item) in pairs if item["quantity"] > target.pieces
    ])
    _refuse(ApiError.SALES_AMOUNT_REQUIRED, [
        (index, {}) for index, (target, item) in pairs if target.offer.price is None and item["amount"] is None
    ])
    items = [_new_item(target, item, sales.currency) for _, (target, item) in pairs]
    token = generate_request_token()
    with transaction.atomic():
        # Changes nothing, but simultaneous requests for the same page then wait for each other, so the limit holds.
        SalesSettings.objects.filter(pk=sales.pk).update(currency=F("currency"))
        purchase_request = PurchaseRequest.objects.create(
            inventory_id=sales.inventory_id, token_hash=PurchaseRequest.hash_token(token),
            members_told=sales.members_decide, retention_days=sales.request_retention_days, **fields,
        )
        for item in items:
            item.request = purchase_request
        PurchaseRequestItem.objects.bulk_create(items)
        # Counted after saving, the error undoes it.
        if PurchaseRequest.objects.waiting().filter(inventory=sales.inventory_id).count() > MAX_OPEN_REQUESTS:
            raise api_error(ApiError.SALES_REQUESTS_FULL)
        single = len(items) == 1
        notify_users(
            members_who_may("edit", sales.inventory) if sales.members_decide else [sales.owner],
            kind="purchase_request",
            title=f"New request for {items[0].entry_name if single else f'{len(items)} items'}"[:160],
            # No contact data: a notification stays after the request is deleted.
            message=f"Someone wants to buy something from the inventory {sales.inventory.name}.",
            link="/app/sales",
            metadata={"inventory_uuid": str(sales.inventory_id)},
            # If only the owner decides, the other members and their webhooks don't hear about it.
            inventory=sales.inventory if sales.members_decide else None,
            entry=items[0].entry if single and sales.members_decide else None,
        )
    return token


def _new_item(target, fields, currency):
    offer = target.offer
    is_kit = isinstance(offer, KitOffer)
    # Something to give away has no amount.
    amount = None if offer.price == 0 else fields["amount"]
    return PurchaseRequestItem(
        entry=None if is_kit else offer.entry, kit_id=offer.pk if is_kit else None, entry_name=target.name,
        quantity=fields["quantity"], asking_price=offer.price, was_negotiable=offer.negotiable,
        amount=amount, currency=currency if offer.price or amount else "",
    )


class RequestThrottle(visitor_requests.RequestThrottle):
    scope = "sales_purchase_request"


class AskView(PublicSalesView):
    """A visitor asks for articles and kits. The answer holds the token of their private link, only this once."""

    http_method_names = ("post", "options")
    throttle_classes = (RequestThrottle,)

    def post(self, request, token):
        sales = self.get_sales(token)
        if not sales.requests_enabled:
            raise Http404
        return Response({"token": create_request(sales, request.data)}, status=201)


class RequestStatusItemSerializer(serializers.ModelSerializer):
    state = serializers.CharField()

    class Meta:
        model = PurchaseRequestItem
        fields = ("entry_name", "quantity", "asking_price", "amount", "currency", "state")
        read_only_fields = fields


class RequestStatusSerializer(serializers.ModelSerializer):
    """What the visitor's private link shows. No contact data, because links get passed on, and nobody's name."""

    state = serializers.CharField()
    items = RequestStatusItemSerializer(many=True)

    class Meta:
        model = PurchaseRequest
        fields = ("items", "needs_everything", "state", "answer", "created_at", "retention_days")
        read_only_fields = fields


class RequestStatusView(PublicView):
    """The visitor's private link: GET shows what became of the request, DELETE withdraws it while it is open.

    It works while the inventory exists, whether the page is public or not.
    """

    def get(self, request, token):
        found = get_request_by_token(PurchaseRequest, token)
        [found] = load_states(PurchaseRequest.objects.filter(pk=found.pk)) or [None]
        if found is None:
            raise Http404
        return Response(RequestStatusSerializer(found).data)

    def delete(self, request, token):
        withdraw_request(get_request_by_token(PurchaseRequest, token), ApiError.SALES_REQUEST_CLOSED)
        return Response(status=204)


# For the people who decide


def require_can_decide(inventory, user):
    if not settings_of(inventory).permissions(user)["can_decide"]:
        raise api_error(ApiError.SALES_DECIDERS_ONLY)


def visible_requests(inventory, user):
    """The requests to an inventory this user decides on."""
    require_can_decide(inventory, user)
    # Before members_decide was switched on, visitors were told that only the owner sees their request.
    visible = Q() if settings_of(inventory).permissions(user)["is_owner"] else Q(members_told=True)
    return PurchaseRequest.objects.filter(visible, inventory=inventory)


def load_numbers(inventory_id, items):
    """Set ``for_sale`` and ``available`` on items: how many are for sale, and how many can be held now.

    Both are null for items that don't wait for a decision, and for those that aren't offered any more.
    """
    waiting = [item for item in items if item.state == RequestState.OPEN]
    for item in items:
        item.for_sale = item.available = None
    entry_ids = {item.entry_id for item in waiting if item.entry_id}
    numbers = {}
    if entry_ids:
        held = held_for_buyers(entry_ids)
        offers = Offer.objects.current().filter(inventory=inventory_id, entry__in=entry_ids, ended_at=None)
        for offer in offers.select_related("entry"):
            for_sale = offer.pieces_for_sale()
            unheld = 0 if offer.only_in_kits else for_sale - held.get(offer.pk, 0)
            numbers["entry", offer.pk] = for_sale, holdable(offer.entry, unheld)
    kit_ids = {item.kit_id for item in waiting if item.kit_id is not None}
    for kit in listed_kits(inventory_id, kit_ids) if kit_ids else []:
        if kit.is_offered():
            stock = kit.offer.stock
            available = min(holdable(line.entry, line.unheld()) // line.quantity for line in kit.lines)
            numbers["kit", kit.pk] = stock.for_sale, min(available, stock.unheld)
    for item in waiting:
        key = ("entry", item.entry_id) if item.kit_id is None else ("kit", item.kit_id)
        item.for_sale, item.available = numbers.get(key, (None, None))


class PurchaseRequestItemSerializer(serializers.ModelSerializer):
    entry = RecordedEntryField()
    state = serializers.CharField()
    # The pieces that are still held, and since when.
    held_quantity = serializers.IntegerField(source="hold.quantity", default=None)
    held_at = serializers.DateTimeField(source="hold.created_at", default=None)
    agreed_price = serializers.DecimalField(PRICE["max_digits"], PRICE["decimal_places"])
    for_sale = serializers.IntegerField()
    available = serializers.IntegerField()

    class Meta:
        model = PurchaseRequestItem
        fields = (
            "id", "entry", "kit_id", "entry_name", "quantity", "asking_price", "was_negotiable", "amount", "agreed_price",
            "currency", "state", "hold", "held_quantity", "held_at", "sold_quantity", "for_sale", "available",
        )
        read_only_fields = fields


class PurchaseRequestSerializer(serializers.ModelSerializer):
    """A request with its contact data."""

    state = serializers.CharField()
    items = PurchaseRequestItemSerializer(many=True)

    class Meta:
        model = PurchaseRequest
        fields = (
            "uuid", "items", "needs_everything", "name", "email", "contact", "message", "created_at", "state", "answer",
            "decided_at",
        )
        read_only_fields = fields


def serialize_requests(inventory_id, purchase_requests):
    """With states from load_states()."""
    load_numbers(inventory_id, [item for found in purchase_requests for item in found.items.all()])
    return PurchaseRequestSerializer(purchase_requests, many=True).data


class DecidersView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    api_key_scope = READ_WRITE
    # Also to read them: they have the addresses of visitors.
    required_action = "edit"
    permission_classes = (IsAuthenticated,)

    def get_visible(self, request_uuid):
        """The inventory of a request and the requests to it the user decides on, among them this one."""
        found = self.require_role(
            get_object_or_404(PurchaseRequest, pk=request_uuid, inventory__in=self.get_accessible_inventories()),
        )
        visible = visible_requests(found.inventory, self.request.user)
        get_object_or_404(visible, pk=request_uuid)
        return found.inventory, visible

    def respond_with(self, inventory, purchase_request):
        found = load_states(PurchaseRequest.objects.filter(pk=purchase_request.pk))
        return Response(serialize_requests(inventory.pk, found)[0])


class RequestListView(DecidersView):
    """All requests to an inventory: the ones that wait for an answer first, the oldest of them at the top."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        found = load_states(visible_requests(inventory, request.user))
        # They come with the latest first.
        waiting = [each for each in reversed(found) if each.state == RequestState.OPEN]
        held = [each for each in found if each.state == RequestState.HELD]
        finished = [each for each in found if each.state in RequestState.FINISHED]
        return Response(serialize_requests(inventory.pk, waiting + held + finished))


class RequestView(DecidersView):
    """DELETE removes a finished request before its time. While something is held, the contact data is needed."""

    http_method_names = ("delete", "options")

    def delete(self, request, request_uuid):
        _, visible = self.get_visible(request_uuid)
        [found] = load_states(visible.filter(pk=request_uuid)) or [None]
        if found is None:
            raise Http404
        if found.state not in RequestState.FINISHED:
            raise api_error(ApiError.SALES_REQUEST_NOT_FINISHED)
        found.delete()
        return Response(status=204)


def _lock_stock(items):
    """Take all locks of the holds to come at once, in the order of stock.py: kits before articles."""
    kit_ids = [item.kit_id for item in items if item.kit_id is not None]
    entry_ids = [item.entry_id for item in items if item.entry_id]
    if kit_ids:
        KitOffer.objects.filter(pk__in=kit_ids).update(name=F("name"))
        entry_ids += [entry.pk for kit in lending.kits(pks=kit_ids) for entry, _ in kit.items]
    InventoryEntry.everything.filter(pk__in=entry_ids).update(quantity=F("quantity"))


def _hold_item(item, inventory_id, user):
    if item.kit_id is not None:
        return hold_kit(item.kit_id, inventory_id, user, item.quantity)
    if item.entry_id is None:
        raise api_error(ApiError.SALES_NOT_OFFERED)
    return hold(item.entry_id, inventory_id, user, item.quantity)


class AcceptView(DecidersView):
    """Hold items for the buyer: {"answer": "...", "items": [<id>, ...]}.

    The items that aren't named are declined; without ``items``, everything is accepted. The visitor sees the answer.
    """

    def post(self, request, request_uuid):
        inventory, visible = self.get_visible(request_uuid)
        serializer = AcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        accepted = PurchaseRequest.Status.ACCEPTED
        with deciding(
            visible, request_uuid, request.user, request.data, accepted, ApiError.SALES_REQUEST_CLOSED,
        ) as purchase_request:
            items = list(purchase_request.items.filter(decision=Decision.NONE))
            chosen = chosen_items(items, serializer.validated_data.get("items"))
            if purchase_request.needs_everything and len(chosen) < purchase_request.items.count():
                raise api_error(ApiError.SALES_REQUEST_ALL_OR_NOTHING)
            _lock_stock(chosen)
            missing = []
            for index, item in enumerate(chosen):
                try:
                    item.hold = _hold_item(item, inventory.pk, request.user)
                except ApiException as error:
                    missing.append((index, {"available": (error.params or {}).get("available", 0)}))
            # Undoes the others too.
            _refuse(ApiError.SALES_REQUEST_NOT_AVAILABLE, missing)
            for item in items:
                item.decision = Decision.ACCEPTED if item.hold else Decision.DECLINED
            PurchaseRequestItem.objects.bulk_update(items, ["decision", "hold"])
        return self.respond_with(inventory, purchase_request)


class DeclineView(DecidersView):
    """{"answer": "..."} is shown to the visitor."""

    def post(self, request, request_uuid):
        inventory, visible = self.get_visible(request_uuid)
        declined = PurchaseRequest.Status.DECLINED
        with deciding(
            visible, request_uuid, request.user, request.data, declined, ApiError.SALES_REQUEST_CLOSED,
            closed_at=timezone.now(),
        ) as purchase_request:
            pass
        return self.respond_with(inventory, purchase_request)


class DeclineItemSerializer(serializers.Serializer):
    entry = serializers.UUIDField(required=False)
    kit_id = serializers.IntegerField(required=False)

    def validate(self, attrs):
        if len(attrs) != 1:
            raise serializers.ValidationError("Send either an entry or a kit_id.")
        return attrs


class DeclineItemView(DecidersView):
    """Decline one article or kit in all requests that wait, for example once it is sold out: {"entry": <uuid>}.

    Whatever else is in a request stays open, unless the buyer needs everything together.
    """

    def post(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        visible = visible_requests(inventory, request.user)
        serializer = DeclineItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        undecided = PurchaseRequestItem.objects.filter(decision=Decision.NONE)
        asked = Exists(undecided.filter(request=OuterRef("pk"), **serializer.validated_data))
        with transaction.atomic():
            # Changes nothing, but someone who answers one of them at the same moment has to wait, or is done.
            visible.waiting().filter(asked).update(status=F("status"))
            pks = list(visible.waiting().filter(asked).values_list("pk", flat=True))
            undecided.filter(request__in=pks, **serializer.validated_data).update(decision=Decision.DECLINED)
            PurchaseRequest.objects.filter(
                Q(needs_everything=True) | ~Exists(undecided.filter(request=OuterRef("pk"))), pk__in=pks,
            ).update(
                status=PurchaseRequest.Status.DECLINED, decided_at=timezone.now(), decided_by=request.user,
                closed_at=timezone.now(),
            )
        return Response(status=204)


# Daily job


def delete_old_requests():
    """Delete finished requests once the time the visitor was told is over. Runs once a day.

    Also while the module is disabled, because the contact data is still there then.
    """
    finished = [
        found.pk for found in load_states(PurchaseRequest.objects.filter(closed_at=None))
        if found.state in RequestState.FINISHED
    ]
    PurchaseRequest.objects.filter(pk__in=finished).update(closed_at=timezone.now())
    delete_after_retention(PurchaseRequest)

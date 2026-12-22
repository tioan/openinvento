"""Visitors of a public collection ask to borrow entries, and the owner or the members decide.

The module that lends is reached through modules/lending.py. The contact data of visitors is only for the people who
decide: it is not copied into notifications, and delete_old_requests() deletes it.
"""

import secrets
from contextlib import contextmanager
from datetime import timedelta

from django.db import transaction
from django.db.models import (
    Count,
    Exists,
    OuterRef,
    Q,
    Subquery,
    prefetch_related_objects,
)
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from account_auth.services import create_notification
from modules import lending
from modules.lending import BookingState
from openinvento.api_errors import ApiError, api_error

from .kits import collection_kits
from .models import DAY_TOLERANCE, LoanRequest, LoanRequestItem, PeriodInfo
from .serializers import RequestSettingsSerializer, collection_permissions

# Longest period and how far ahead it may start.
MAX_DAYS = 90
MAX_DAYS_AHEAD = 365
# Entries in one request.
MAX_ITEMS = 20
# Bounds what a flood of requests from many addresses can do.
MAX_OPEN_REQUESTS = 50
# Requests are kept this long after their last day while no enabled module knows whether the entry is back.
UNKNOWN_BOOKING_RETENTION = timedelta(days=180)

REQUEST_UUID = r"requests/(?P<request_uuid>[0-9a-f-]{36})"


class RequestState:
    """What became of an item of a request: the decision, or once accepted what became of the booking."""

    OPEN = "open"
    DECLINED = "declined"
    # Accepted and not lent out yet, or nobody knows because lending is disabled.
    ACCEPTED = "accepted"
    LENT = "lent"
    RETURNED = "returned"
    CANCELLED = "cancelled"
    EXPIRED = "expired"

    FINISHED = frozenset({DECLINED, RETURNED, CANCELLED, EXPIRED})
    # The state of a request is the first one that one of its items has. It is finished once all of them are.
    BY_PRIORITY = (OPEN, LENT, ACCEPTED, RETURNED, EXPIRED, CANCELLED, DECLINED)


_BOOKING_STATES = {
    BookingState.LENT: RequestState.LENT,
    BookingState.RETURNED: RequestState.RETURNED,
    BookingState.CANCELLED: RequestState.CANCELLED,
    BookingState.GONE: RequestState.CANCELLED,
    BookingState.EXPIRED: RequestState.EXPIRED,
}


def load_states(loan_requests):
    """Set ``state`` on the requests and on their items, and return the requests as a list."""
    loan_requests = list(loan_requests)
    prefetch_related_objects(loan_requests, "items__entry")
    load_kits(item for loan_request in loan_requests for item in loan_request.items.all())
    bookings = lending.booking_states(
        item.booking_reference for loan_request in loan_requests for item in loan_request.items.all()
        if item.booking_reference
    )
    for loan_request in loan_requests:
        states = set()
        for item in loan_request.items.all():
            item.state = _item_state(loan_request.status, item, bookings)
            states.add(item.state)
        loan_request.state = next(state for state in RequestState.BY_PRIORITY if state in states)
    return loan_requests


def load_kits(items):
    """Set ``kit`` on items that ask for one: a lending.BookableKit, or None if it is gone."""
    items = [item for item in items if item.kit_id is not None]
    kits = {kit.pk: kit for kit in lending.kits(pks={item.kit_id for item in items})} if items else {}
    for item in items:
        item.kit = kits.get(item.kit_id)


def _item_state(status, item, bookings):
    if status == LoanRequest.Status.OPEN:
        return RequestState.EXPIRED if item.is_over() else RequestState.OPEN
    if status == LoanRequest.Status.DECLINED or not item.booking_reference:
        return RequestState.DECLINED
    return _BOOKING_STATES.get(bookings.get(item.booking_reference), RequestState.ACCEPTED)


def open_requests():
    """Requests that still wait for a decision."""
    return LoanRequest.objects.filter(Exists(LoanRequestItem.objects.filter(
        request=OuterRef("pk"), ends_on__gte=timezone.localdate() - DAY_TOLERANCE,
    )), status=LoanRequest.Status.OPEN)


def open_request_count(**filters):
    """Annotation for a queryset of collections. A subquery, so it doesn't multiply the rows of other counts."""
    counts = (
        open_requests().filter(collection=OuterRef("pk"), **filters)
        .order_by().values("collection").annotate(count=Count("pk")).values("count")
    )
    return Coalesce(Subquery(counts), 0)


# For visitors


def accepts_requests(collection):
    """Whether visitors of this public collection can ask to borrow its entries."""
    return collection.requests_enabled and lending.can_book()


class NewRequestSerializer(serializers.ModelSerializer):
    """Who asks. What they ask for is in NewItemSerializer."""

    # People don't see this field; whoever fills it in is a bot.
    homepage = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = LoanRequest
        fields = ("name", "email", "contact", "message", "homepage")

    def validate_homepage(self, value):
        if value:
            raise serializers.ValidationError("Leave this field empty.")
        return value

    def validate_name(self, value):
        return " ".join(value.split())

    def validate(self, attrs):
        attrs.pop("homepage", None)
        return attrs


class NewItemSerializer(serializers.ModelSerializer):
    quantity = serializers.IntegerField(min_value=1, max_value=9999, default=1)

    class Meta:
        model = LoanRequestItem
        fields = ("quantity", "starts_on", "ends_on")

    def validate_starts_on(self, value):
        today = timezone.localdate()
        if value < today - DAY_TOLERANCE:
            raise serializers.ValidationError("The first day can't be in the past.")
        if value > today + timedelta(days=MAX_DAYS_AHEAD) + DAY_TOLERANCE:
            raise serializers.ValidationError(f"The first day can be at most {MAX_DAYS_AHEAD} days ahead.")
        return value

    def validate(self, attrs):
        days = (attrs["ends_on"] - attrs["starts_on"]).days + 1
        if days < 1:
            raise serializers.ValidationError({"ends_on": "The last day must not be before the first day."})
        if days > MAX_DAYS:
            raise serializers.ValidationError({"ends_on": f"The period can be at most {MAX_DAYS} days long."})
        return attrs


class NewItemOfSeveralSerializer(NewItemSerializer):
    # The public id of an entry or of a kit in the collection.
    entry = serializers.UUIDField(required=False)
    kit = serializers.UUIDField(required=False)

    class Meta(NewItemSerializer.Meta):
        fields = ("entry", "kit", *NewItemSerializer.Meta.fields)

    def validate(self, attrs):
        if ("entry" in attrs) == ("kit" in attrs):
            raise serializers.ValidationError("Send either an entry or a kit.")
        return super().validate(attrs)


class NewRequestForSeveralSerializer(NewRequestSerializer):
    items = NewItemOfSeveralSerializer(many=True, allow_empty=False, max_length=MAX_ITEMS)

    class Meta(NewRequestSerializer.Meta):
        fields = (*NewRequestSerializer.Meta.fields, "needs_everything", "items")


def create_request(collection, entry, data):
    """Save a visitor's request for one entry and return the token of the visitor's private link."""
    item = NewItemSerializer(data=data)
    item.is_valid(raise_exception=True)
    serializer = NewRequestSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    items = [_new_item(entry, item.validated_data)]
    if _taken(collection, items):
        raise api_error(ApiError.COLLECTION_REQUEST_PERIOD_TAKEN)
    return _save_request(collection, serializer.validated_data, items)


def create_request_for_several(collection, data):
    """The same for several entries and kits, each with its own period. The errors name them by their place in ``items``."""
    serializer = NewRequestForSeveralSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    fields = serializer.validated_data
    wanted = fields.pop("items")
    entries = {
        item.public_id: item.entry for item in collection.public_items().filter(
            public_id__in=[item["entry"] for item in wanted if "entry" in item],
        ).select_related("entry")
    }
    asks_for_kits = any("kit" in item for item in wanted)
    kits = {row.public_id: kit for row, kit in collection_kits(collection, public=True)} if asks_for_kits else {}
    found = [entries.get(item.pop("entry")) if "entry" in item else kits.get(item.pop("kit")) for item in wanted]
    # Hidden or removed since the visitor opened the page.
    unknown = [{"index": index} for index, target in enumerate(found) if target is None]
    if unknown:
        raise api_error(ApiError.COLLECTION_ENTRY_NOT_FOUND, params={"items": unknown})
    items = [_new_item(target, fields) for target, fields in zip(found, wanted, strict=True)]
    taken = _taken(collection, items)
    if taken:
        raise api_error(ApiError.COLLECTION_REQUEST_PERIOD_TAKEN, params={
            "items": [{"index": index, "name": items[index].entry_name} for index in taken],
        })
    return _save_request(collection, fields, items)


def _new_item(target, fields):
    """target is an entry or a lending.BookableKit."""
    item = LoanRequestItem(entry_name=target.name, **fields)
    if isinstance(target, lending.BookableKit):
        item.kit_id, item.kit = target.pk, target
    else:
        item.entry = target
    # A box is one piece, and so is a kit.
    if item.entry is None or item.entry.type != "article":
        item.quantity = 1
    return item


def _taken(collection, items):
    """The places of the items that aren't free, if the owner lets visitors know that.

    Without a reason or a number: the owner only allowed to tell that much.
    """
    if collection.period_info == PeriodInfo.NONE:
        return []
    return [index for index, _ in lending.unavailable_lines([booking_line(item) for item in items])]


def booking_line(item):
    """What to book for an item. Its kit has to be loaded, see load_kits()."""
    if item.kit_id is not None:
        return lending.KitLine(item.kit, item.starts_on, item.ends_on)
    return lending.BookingLine(item.entry, item.starts_on, item.ends_on, item.quantity)


def _save_request(collection, fields, items):
    """Save the request, tell the people who decide once, and return the token."""
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        loan_request = LoanRequest.objects.create(
            collection=collection,
            token_hash=LoanRequest.hash_token(token),
            members_told=collection.members_decide,
            retention_days=collection.request_retention_days,
            **fields,
        )
        for item in items:
            item.request = loan_request
        LoanRequestItem.objects.bulk_create(items)
        # Counted after saving: the write makes simultaneous requests wait for each other. The error undoes it.
        if open_requests().filter(collection=collection).count() > MAX_OPEN_REQUESTS:
            raise api_error(ApiError.COLLECTION_REQUESTS_FULL)
        single = len(items) == 1
        for user in collection.inventory.users.all() if collection.members_decide else [collection.owner]:
            create_notification(
                user,
                kind="loan_request",
                title=f"New request for {items[0].entry_name if single else f'{len(items)} items'}"[:160],
                # No contact data: a notification stays after the request is deleted.
                message=f"Someone asks to borrow {'it' if single else 'them'} through the collection {collection.name}.",
                link=f"/app/collections/{collection.uuid}",
                metadata={"collection_uuid": str(collection.uuid)},
            )
    return token


def busy_days(entry):
    """The periods in which no piece is free, for the days a visitor can ask for."""
    return _busy_days(lending.busy_periods, entry)


def kit_busy_days(kit):
    return _busy_days(lending.kit_busy_periods, kit)


def _busy_days(busy_periods, target):
    today = timezone.localdate()
    periods = busy_periods(target, today, today + timedelta(days=MAX_DAYS_AHEAD + MAX_DAYS))
    return [{"starts_on": first, "ends_on": last} for first, last in periods]


class SingleItemMixin:
    """Adds the fields of the item to the request, for clients that only know requests for one entry. Null for several."""

    ITEM_FIELDS = ("entry_name", "quantity", "starts_on", "ends_on")

    def to_representation(self, loan_request):
        data = super().to_representation(loan_request)
        items = data["items"]
        return data | {name: items[0][name] if len(items) == 1 else None for name in self.ITEM_FIELDS}


class VisitorStateField(serializers.CharField):
    """"accepted" also while it is lent out."""

    def to_representation(self, state):
        return RequestState.ACCEPTED if state == RequestState.LENT else state


class RequestStatusItemSerializer(serializers.ModelSerializer):
    state = VisitorStateField()

    class Meta:
        model = LoanRequestItem
        fields = ("entry_name", "quantity", "starts_on", "ends_on", "state")
        read_only_fields = fields


class RequestStatusSerializer(SingleItemMixin, serializers.ModelSerializer):
    """What the visitor's private link shows. No contact data, because links get passed on, and nobody's name.

    Needs a request from load_states().
    """

    state = VisitorStateField()
    items = RequestStatusItemSerializer(many=True)

    class Meta:
        model = LoanRequest
        fields = ("items", "needs_everything", "state", "answer", "created_at", "retention_days")
        read_only_fields = fields


def get_request_by_token(token):
    """The request behind a visitor's private link, or 404. It works while the collection exists, public or not."""
    return get_object_or_404(LoanRequest, token_hash=LoanRequest.hash_token(token))


def withdraw_request(loan_request):
    """Delete an open request on the visitor's behalf; one that was just decided stays."""
    if loan_request.is_over() or not LoanRequest.objects.filter(
        pk=loan_request.pk, status=LoanRequest.Status.OPEN,
    ).delete()[0]:
        raise api_error(ApiError.COLLECTION_REQUEST_CLOSED)


# For the people who decide


class AnswerSerializer(serializers.Serializer):
    answer = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class AcceptSerializer(AnswerSerializer):
    items = serializers.ListField(child=serializers.IntegerField(), required=False, allow_empty=False, max_length=MAX_ITEMS)


class LoanRequestItemSerializer(serializers.ModelSerializer):
    state = serializers.CharField()
    can_accept = serializers.BooleanField()
    free_pieces = serializers.IntegerField()

    class Meta:
        model = LoanRequestItem
        fields = ("id", "entry", "kit_id", "entry_name", "quantity", "starts_on", "ends_on", "state", "can_accept", "free_pieces")
        read_only_fields = fields


class LoanRequestSerializer(SingleItemMixin, serializers.ModelSerializer):
    """A request with its contact data. Needs a request from load_states()."""

    ITEM_FIELDS = ("entry", *SingleItemMixin.ITEM_FIELDS, "free_pieces")

    state = serializers.CharField()
    items = LoanRequestItemSerializer(many=True)

    class Meta:
        model = LoanRequest
        fields = (
            "uuid", "items", "needs_everything", "name", "email", "contact", "message", "created_at", "state", "answer",
            "decided_at",
        )
        read_only_fields = fields

    def to_representation(self, loan_request):
        self.load_free_pieces(loan_request)
        data = super().to_representation(loan_request)
        can_accept = [item["can_accept"] for item in data["items"]]
        data["can_accept"] = all(can_accept) if loan_request.needs_everything else any(can_accept)
        return data

    @staticmethod
    def load_free_pieces(loan_request):
        """Set ``can_accept`` and ``free_pieces`` on the items.

        These are the pieces that are free on every day of an open item, next to the items before it, or null if it
        can't be accepted anyway.
        """
        items = loan_request.items.all()
        for item in items:
            item.can_accept = item.state == RequestState.OPEN and is_bookable(loan_request, item)
            if not item.can_accept:
                item.free_pieces = None
            elif item.kit_id is None:
                item.free_pieces = lending.free_pieces(item.entry, item.starts_on, item.ends_on)
            else:
                # A kit is one piece. Whether it is free is asked below.
                item.free_pieces = 1
        bookable = [item for item in items if item.can_accept]
        if len(bookable) > 1 or any(item.kit_id is not None for item in bookable):
            for index, free in lending.unavailable_lines([booking_line(item) for item in bookable]):
                bookable[index].free_pieces = free


def is_bookable(loan_request, item):
    """Whether the entry or kit is still in the collection's inventory, its period not over, and a module there that lends."""
    target = item.entry if item.kit_id is None else item.kit
    in_inventory = target is not None and target.inventory_id == loan_request.collection.inventory_id
    return in_inventory and not item.is_over() and lending.can_book()


class LoanRequestActions:
    """The part of CollectionViewSet for the requests of a collection."""

    @action(detail=True, methods=("patch",), url_path="public/requests")
    def request_settings(self, request, pk=None):
        """Whether visitors can ask, what they learn about taken days, who decides, and how long requests are kept."""
        collection = self.get_object()
        self.check_is_owner(collection)
        serializer = RequestSettingsSerializer(collection, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        switched_on = serializer.validated_data.get("requests_enabled") and not collection.requests_enabled
        if switched_on and not (collection.is_public and lending.can_book()):
            raise api_error(ApiError.COLLECTION_REQUESTS_UNAVAILABLE)
        serializer.save()
        return self.respond_with(collection)

    def visible_requests(self):
        """The requests of the collection the user can decide on."""
        collection = self.get_object()
        permissions = collection_permissions(collection, self.request.user)
        if not permissions["can_decide"]:
            raise api_error(ApiError.COLLECTION_DECIDERS_ONLY)
        # Before members_decide was switched on, visitors were told that only the owner sees their request.
        visible = Q() if permissions["is_owner"] else Q(members_told=True)
        return collection.loan_requests.filter(visible).select_related("collection")

    def respond_with_request(self, loan_request):
        loan_requests = load_states(self.visible_requests().filter(pk=loan_request.pk))
        return Response(LoanRequestSerializer(loan_requests[0]).data)

    @action(detail=True, methods=("get",))
    def requests(self, request, pk=None):
        """All requests, the open ones first and of these the one that starts next."""
        loan_requests = load_states(self.visible_requests())
        waiting = sorted(
            (loan_request for loan_request in loan_requests if loan_request.state == RequestState.OPEN),
            key=lambda loan_request: (
                min(item.starts_on for item in loan_request.items.all() if item.state == RequestState.OPEN),
                loan_request.created_at,
            ),
        )
        others = [loan_request for loan_request in loan_requests if loan_request.state != RequestState.OPEN]
        return Response(LoanRequestSerializer(waiting + others, many=True).data)

    @contextmanager
    def deciding(self, request, request_uuid, status, **changes):
        """Close an open request. An exception in the with block, or a request that isn't open, undoes it.

        Only one decision wins, also when two people answer at the same moment. The transaction starts with the
        update, not with a query: SQLite then makes the second one wait instead of failing.
        """
        serializer = AnswerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        visible = self.visible_requests()
        with transaction.atomic():
            updated = visible.filter(pk=request_uuid, status=LoanRequest.Status.OPEN).update(
                status=status, answer=serializer.validated_data["answer"], decided_at=timezone.now(),
                decided_by=request.user, **changes,
            )
            loan_request = get_object_or_404(visible, pk=request_uuid)
            if not updated or loan_request.is_over():
                raise api_error(ApiError.COLLECTION_REQUEST_CLOSED)
            yield loan_request

    @action(detail=True, methods=("post",), url_path=f"{REQUEST_UUID}/accept")
    def accept_request(self, request, pk=None, request_uuid=None):
        """Reserve entries in the name of the user: {"answer": "...", "items": [<id>, ...]}.

        The items that aren't named are declined; without ``items``, everything is accepted. The visitor sees the answer.
        """
        serializer = AcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = serializer.validated_data.get("items")
        with self.deciding(request, request_uuid, LoanRequest.Status.ACCEPTED) as loan_request:
            items = {item.pk: item for item in loan_request.items.select_related("entry")}
            if ids is None:
                ids = list(items)
            if len(set(ids)) != len(ids) or not items.keys() >= set(ids):
                raise serializers.ValidationError({"items": "Name items of this request, each only once."})
            if loan_request.needs_everything and len(ids) < len(items):
                raise api_error(ApiError.COLLECTION_REQUEST_ALL_OR_NOTHING)
            chosen = [items[pk] for pk in ids]
            load_kits(chosen)
            if not all(is_bookable(loan_request, item) for item in chosen):
                raise api_error(ApiError.COLLECTION_REQUEST_NOT_BOOKABLE)
            notes = f"Requested by {loan_request.name}"
            if len(chosen) == 1 and chosen[0].kit_id is None:
                [item] = chosen
                references = [
                    lending.book(item.entry, request.user, item.starts_on, item.ends_on, item.quantity, notes=notes),
                ]
            else:
                references = lending.book_several(request.user, [booking_line(item) for item in chosen], notes=notes)
            for item, reference in zip(chosen, references, strict=True):
                item.booking_reference = reference
            LoanRequestItem.objects.bulk_update(chosen, ["booking_reference"])
        return self.respond_with_request(loan_request)

    @action(detail=True, methods=("post",), url_path=f"{REQUEST_UUID}/decline")
    def decline_request(self, request, pk=None, request_uuid=None):
        """{"answer": "..."} is shown to the visitor."""
        with self.deciding(request, request_uuid, LoanRequest.Status.DECLINED, closed_at=timezone.now()) as loan_request:
            pass
        return self.respond_with_request(loan_request)

    @action(detail=True, methods=("delete",), url_path=REQUEST_UUID)
    def delete_request(self, request, pk=None, request_uuid=None):
        """Delete a finished request before its time. While an entry is out, the contact data is needed."""
        loan_request = get_object_or_404(self.visible_requests(), pk=request_uuid)
        if load_states([loan_request])[0].state not in RequestState.FINISHED:
            raise api_error(ApiError.COLLECTION_REQUEST_NOT_FINISHED)
        loan_request.delete()
        return Response(status=204)


# Daily job


def delete_old_requests():
    """Delete finished requests once the time the visitor was told is over. Runs once a day.

    Also while the module is disabled, because the contact data is still there then.
    """
    now = timezone.now()
    finished = [
        loan_request.pk for loan_request in load_states(LoanRequest.objects.filter(closed_at__isnull=True))
        if loan_request.state in RequestState.FINISHED
    ]
    LoanRequest.objects.filter(pk__in=finished).update(closed_at=now)

    for days in LoanRequest.objects.order_by().values_list("retention_days", flat=True).distinct():
        LoanRequest.objects.filter(retention_days=days, closed_at__lte=now - timedelta(days=days)).delete()

    if not lending.can_book():
        recent = LoanRequestItem.objects.filter(
            request=OuterRef("pk"), ends_on__gte=timezone.localdate() - UNKNOWN_BOOKING_RETENTION,
        ).exclude(booking_reference="")
        LoanRequest.objects.filter(
            ~Exists(recent), status=LoanRequest.Status.ACCEPTED, closed_at__isnull=True,
        ).delete()

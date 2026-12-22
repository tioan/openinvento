"""Visitors of a public collection ask to borrow an entry, and the owner or the members decide.

The module that lends is reached through modules/lending.py. The contact data of visitors is only for the people who
decide: it is not copied into notifications, and delete_old_requests() deletes it.
"""

import secrets
from contextlib import contextmanager
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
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

from .models import DAY_TOLERANCE, LoanRequest, PeriodInfo
from .serializers import RequestSettingsSerializer, collection_permissions

# Longest period and how far ahead it may start.
MAX_DAYS = 90
MAX_DAYS_AHEAD = 365
# Bounds what a flood of requests from many addresses can do.
MAX_OPEN_REQUESTS = 50
# Requests are kept this long after their last day while no enabled module knows whether the entry is back.
UNKNOWN_BOOKING_RETENTION = timedelta(days=180)

REQUEST_UUID = r"requests/(?P<request_uuid>[0-9a-f-]{36})"


class RequestState:
    """What became of a request: its status, or once accepted what became of the booking."""

    OPEN = "open"
    DECLINED = "declined"
    # Accepted and not lent out yet, or nobody knows because lending is disabled.
    ACCEPTED = "accepted"
    LENT = "lent"
    RETURNED = "returned"
    CANCELLED = "cancelled"
    EXPIRED = "expired"

    FINISHED = frozenset({DECLINED, RETURNED, CANCELLED, EXPIRED})


_BOOKING_STATES = {
    BookingState.LENT: RequestState.LENT,
    BookingState.RETURNED: RequestState.RETURNED,
    BookingState.CANCELLED: RequestState.CANCELLED,
    BookingState.GONE: RequestState.CANCELLED,
    BookingState.EXPIRED: RequestState.EXPIRED,
}


def request_states(loan_requests):
    """Return {request.pk: state} for LoanRequest objects."""
    loan_requests = list(loan_requests)
    bookings = lending.booking_states(item.booking_reference for item in loan_requests if item.booking_reference)

    def state(item):
        if item.status == LoanRequest.Status.OPEN:
            return RequestState.EXPIRED if item.is_over() else RequestState.OPEN
        if item.status == LoanRequest.Status.DECLINED:
            return RequestState.DECLINED
        return _BOOKING_STATES.get(bookings.get(item.booking_reference), RequestState.ACCEPTED)

    return {item.pk: state(item) for item in loan_requests}


def open_requests():
    """Requests that still wait for a decision."""
    return LoanRequest.objects.filter(
        status=LoanRequest.Status.OPEN, ends_on__gte=timezone.localdate() - DAY_TOLERANCE,
    )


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
    quantity = serializers.IntegerField(min_value=1, max_value=9999, default=1)
    # People don't see this field; whoever fills it in is a bot.
    homepage = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = LoanRequest
        fields = ("quantity", "starts_on", "ends_on", "name", "email", "contact", "message", "homepage")

    def validate_homepage(self, value):
        if value:
            raise serializers.ValidationError("Leave this field empty.")
        return value

    def validate_name(self, value):
        return " ".join(value.split())

    def validate_starts_on(self, value):
        today = timezone.localdate()
        if value < today - DAY_TOLERANCE:
            raise serializers.ValidationError("The first day can't be in the past.")
        if value > today + timedelta(days=MAX_DAYS_AHEAD) + DAY_TOLERANCE:
            raise serializers.ValidationError(f"The first day can be at most {MAX_DAYS_AHEAD} days ahead.")
        return value

    def validate(self, attrs):
        attrs.pop("homepage", None)
        days = (attrs["ends_on"] - attrs["starts_on"]).days + 1
        if days < 1:
            raise serializers.ValidationError({"ends_on": "The last day must not be before the first day."})
        if days > MAX_DAYS:
            raise serializers.ValidationError({"ends_on": f"The period can be at most {MAX_DAYS} days long."})
        return attrs


def create_request(collection, entry, data):
    """Save a visitor's request, tell the people who decide, and return the token of the visitor's private link."""
    serializer = NewRequestSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    if collection.period_info != PeriodInfo.NONE:
        period = serializer.validated_data["starts_on"], serializer.validated_data["ends_on"]
        quantity = serializer.validated_data["quantity"] if entry.type == "article" else 1
        # Without a reason or a number: the owner only allowed to tell that much.
        if lending.free_pieces(entry, *period) < quantity:
            raise api_error(ApiError.COLLECTION_REQUEST_PERIOD_TAKEN)
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        serializer.save(
            collection=collection,
            entry=entry,
            entry_name=entry.name,
            token_hash=LoanRequest.hash_token(token),
            members_told=collection.members_decide,
            retention_days=collection.request_retention_days,
            # A box is one piece.
            **({} if entry.type == "article" else {"quantity": 1}),
        )
        # Counted after saving: the write makes simultaneous requests wait for each other. The error undoes it.
        if open_requests().filter(collection=collection).count() > MAX_OPEN_REQUESTS:
            raise api_error(ApiError.COLLECTION_REQUESTS_FULL)
        for user in collection.inventory.users.all() if collection.members_decide else [collection.owner]:
            create_notification(
                user,
                kind="loan_request",
                title=f"New request for {entry.name}"[:160],
                # No contact data: a notification stays after the request is deleted.
                message=f"Someone asks to borrow it through the collection {collection.name}.",
                link=f"/app/collections/{collection.uuid}",
                metadata={"collection_uuid": str(collection.uuid)},
            )
    return token


def busy_days(entry):
    """The periods in which no piece is free, for the days a visitor can ask for."""
    today = timezone.localdate()
    periods = lending.busy_periods(entry, today, today + timedelta(days=MAX_DAYS_AHEAD + MAX_DAYS))
    return [{"starts_on": first, "ends_on": last} for first, last in periods]


class RequestStatusSerializer(serializers.ModelSerializer):
    """What the visitor's private link shows. No contact data, because links get passed on, and nobody's name."""

    # "accepted" also while it is lent out.
    state = serializers.SerializerMethodField()

    class Meta:
        model = LoanRequest
        fields = ("entry_name", "quantity", "starts_on", "ends_on", "state", "answer", "created_at", "retention_days")
        read_only_fields = fields

    def get_state(self, loan_request):
        state = request_states([loan_request])[loan_request.pk]
        return RequestState.ACCEPTED if state == RequestState.LENT else state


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


class LoanRequestSerializer(serializers.ModelSerializer):
    """A request with its contact data. Needs ``states`` in the context."""

    state = serializers.SerializerMethodField()
    can_accept = serializers.SerializerMethodField()
    # Pieces that are free on every day of an open request, or null if it can't be accepted anyway.
    free_pieces = serializers.SerializerMethodField()

    class Meta:
        model = LoanRequest
        fields = (
            "uuid", "entry", "entry_name", "quantity", "starts_on", "ends_on", "name", "email", "contact", "message",
            "created_at", "state", "answer", "decided_at", "can_accept", "free_pieces",
        )
        read_only_fields = fields

    def get_state(self, loan_request):
        return self.context["states"][loan_request.pk]

    def get_can_accept(self, loan_request):
        return self.get_state(loan_request) == RequestState.OPEN and is_bookable(loan_request)

    def get_free_pieces(self, loan_request):
        if not self.get_can_accept(loan_request):
            return None
        return lending.free_pieces(loan_request.entry, loan_request.starts_on, loan_request.ends_on)


def is_bookable(loan_request):
    """Whether the entry is still in the collection's inventory and there is a module that lends."""
    entry = loan_request.entry
    return entry is not None and entry.inventory_id == loan_request.collection.inventory_id and lending.can_book()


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
        return collection.loan_requests.filter(visible).select_related("entry", "collection")

    def respond_with_request(self, loan_request):
        loan_request = self.visible_requests().get(pk=loan_request.pk)
        return Response(LoanRequestSerializer(loan_request, context={"states": request_states([loan_request])}).data)

    @action(detail=True, methods=("get",))
    def requests(self, request, pk=None):
        """All requests, the open ones first and of these the one that starts next."""
        loan_requests = list(self.visible_requests())
        states = request_states(loan_requests)
        waiting = sorted(
            (item for item in loan_requests if states[item.pk] == RequestState.OPEN),
            key=lambda item: (item.starts_on, item.created_at),
        )
        others = [item for item in loan_requests if states[item.pk] != RequestState.OPEN]
        return Response(LoanRequestSerializer(waiting + others, many=True, context={"states": states}).data)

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
        """Reserve the entry in the name of the user: {"answer": "..."} is shown to the visitor."""
        with self.deciding(request, request_uuid, LoanRequest.Status.ACCEPTED) as loan_request:
            if not is_bookable(loan_request):
                raise api_error(ApiError.COLLECTION_REQUEST_NOT_BOOKABLE)
            loan_request.booking_reference = lending.book(
                loan_request.entry, request.user, loan_request.starts_on, loan_request.ends_on, loan_request.quantity,
                notes=f"Requested by {loan_request.name}",
            )
            loan_request.save(update_fields=("booking_reference",))
        return self.respond_with_request(loan_request)

    @action(detail=True, methods=("post",), url_path=f"{REQUEST_UUID}/decline")
    def decline_request(self, request, pk=None, request_uuid=None):
        """{"answer": "..."} is shown to the visitor."""
        with self.deciding(request, request_uuid, LoanRequest.Status.DECLINED, closed_at=timezone.now()) as loan_request:
            pass
        return self.respond_with_request(loan_request)

    @action(detail=True, methods=("delete",), url_path=REQUEST_UUID)
    def delete_request(self, request, pk=None, request_uuid=None):
        """Delete a finished request before its time. While the entry is out, the contact data is needed."""
        loan_request = get_object_or_404(self.visible_requests(), pk=request_uuid)
        if request_states([loan_request])[loan_request.pk] not in RequestState.FINISHED:
            raise api_error(ApiError.COLLECTION_REQUEST_NOT_FINISHED)
        loan_request.delete()
        return Response(status=204)


# Daily job


def delete_old_requests():
    """Delete finished requests once the time the visitor was told is over. Runs once a day.

    Also while the module is disabled, because the contact data is still there then.
    """
    now = timezone.now()
    unfinished = list(LoanRequest.objects.filter(closed_at__isnull=True))
    states = request_states(unfinished)
    finished = [item.pk for item in unfinished if states[item.pk] in RequestState.FINISHED]
    LoanRequest.objects.filter(pk__in=finished).update(closed_at=now)

    for days in LoanRequest.objects.order_by().values_list("retention_days", flat=True).distinct():
        LoanRequest.objects.filter(retention_days=days, closed_at__lte=now - timedelta(days=days)).delete()

    if not lending.can_book():
        LoanRequest.objects.filter(
            status=LoanRequest.Status.ACCEPTED, closed_at__isnull=True,
            ends_on__lt=timezone.localdate() - UNKNOWN_BOOKING_RETENTION,
        ).delete()

"""Shared by modules in which people without an account ask for something, and members decide on it.

A request holds contact data. So only the people who decide see it, it is not copied into notifications, and it is
deleted some time after it is finished. The visitor finds the answer through a private link.
"""

import hashlib
import secrets
import uuid
from contextlib import contextmanager
from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers

from openinvento.api_errors import api_error
from openinvento.throttling import AnonRateThrottle


class RequestRetention(models.IntegerChoices):
    """How many days a finished request is kept."""

    WEEK = 7, "7 days"
    MONTH = 30, "30 days"
    QUARTER = 90, "90 days"


class VisitorRequest(models.Model):
    """Who asks, and what became of it. Subclasses add what it belongs to and is_over()."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    # The visitor can't use only a part of it, so it is accepted as a whole or not at all.
    needs_everything = models.BooleanField(default=False)
    name = models.CharField(max_length=100)
    email = models.EmailField()
    # Phone number or messenger.
    contact = models.CharField(max_length=200, blank=True)
    message = models.TextField(max_length=1000, blank=True)
    # The visitor's private link. Only its hash is stored, so the link is shown once.
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    # What the form told the visitor: whether all members see the request, and how long it is kept. Changing
    # the settings later must not go beyond that.
    members_told = models.BooleanField(default=False)
    retention_days = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    # What the decider wrote to the visitor.
    answer = models.TextField(max_length=1000, blank=True)
    # When it was declined, or when the daily job found all its items finished. The time until its deletion counts from here.
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True
        ordering = ("-created_at",)

    @staticmethod
    def hash_token(token):
        # The token is long and random, so a plain hash is enough; it can't be guessed like a password.
        return hashlib.sha256(token.encode()).hexdigest()

    def is_over(self):
        """Whether it is too late to answer or withdraw it."""
        raise NotImplementedError


class RequestThrottle(AnonRateThrottle):
    """Subclasses set the scope."""

    # Every request notifies the people who decide. Failed attempts count too, and a longer form fails now and then.
    rate = "10/hour"


def generate_request_token():
    return secrets.token_urlsafe(32)


class NewVisitorRequestSerializer(serializers.ModelSerializer):
    """Who asks. Subclasses set the model, and add what they ask for."""

    # People don't see this field; whoever fills it in is a bot.
    homepage = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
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


class AnswerSerializer(serializers.Serializer):
    answer = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class AcceptSerializer(AnswerSerializer):
    # The ids of the items to accept.
    items = serializers.ListField(child=serializers.IntegerField(), required=False, allow_empty=False, max_length=20)


def chosen_items(items, ids):
    """The items with these ids, in this order, or all of them without ids."""
    if ids is None:
        return list(items)
    by_id = {item.pk: item for item in items}
    if len(set(ids)) != len(ids) or not by_id.keys() >= set(ids):
        raise serializers.ValidationError({"items": "Name items of this request, each only once."})
    return [by_id[pk] for pk in ids]


def get_request_by_token(model, token):
    """The request behind a visitor's private link, or 404."""
    return get_object_or_404(model, token_hash=model.hash_token(token))


def withdraw_request(visitor_request, closed_error):
    """Delete an open request on the visitor's behalf; one that was just decided stays."""
    model = type(visitor_request)
    with transaction.atomic():
        # Changes nothing, but a decision made at the same time then waits. delete() alone looks for the request first
        # and deletes it by its id, even if it was decided in between.
        is_open = model.objects.filter(pk=visitor_request.pk, status=model.Status.OPEN).update(status=model.Status.OPEN)
        if not is_open or visitor_request.is_over():
            raise api_error(closed_error)
        model.objects.filter(pk=visitor_request.pk).delete()


@contextmanager
def deciding(visible, request_uuid, user, data, status, closed_error, **changes):
    """Close an open request out of the visible ones. An exception in the with block, or a request that isn't open, undoes it.

    Only one decision wins, also when two people answer at the same moment. The transaction starts with the
    update, not with a query: SQLite then makes the second one wait instead of failing.
    """
    serializer = AnswerSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    with transaction.atomic():
        updated = visible.filter(pk=request_uuid, status=VisitorRequest.Status.OPEN).update(
            status=status, answer=serializer.validated_data["answer"], decided_at=timezone.now(), decided_by=user, **changes,
        )
        visitor_request = get_object_or_404(visible, pk=request_uuid)
        if not updated or visitor_request.is_over():
            raise api_error(closed_error)
        yield visitor_request


def delete_after_retention(model):
    """Delete closed requests once the time the visitor was told is over."""
    now = timezone.now()
    for days in model.objects.order_by().values_list("retention_days", flat=True).distinct():
        model.objects.filter(retention_days=days, closed_at__lte=now - timedelta(days=days)).delete()

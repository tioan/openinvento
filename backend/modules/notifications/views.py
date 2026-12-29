from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.role_views import InventoryAccessMixin
from inventory.entry_events import ENTRY_EVENT_KINDS
from openinvento.api_errors import ApiError, api_error

from .models import Channel, Delivery, Webhook
from .outbox import enqueue_test
from .sending import sender_running
from .serializers import (
    ChannelSerializer,
    DeliverySerializer,
    WebhookSerializer,
    available_kinds,
    email_problem,
    own_targets_allowed,
)

TESTS_PER_MINUTE = 5
AGAIN_PER_MINUTE = 20
LISTED_DELIVERIES = 20


class SessionOnlyView(APIView):
    """Only for people who are signed in, never with an API key: with a leaked key, somebody could
    have all notifications sent to an address of their own, also after the key is revoked."""

    authentication_classes = (SessionAuthentication,)
    permission_classes = (IsAuthenticated,)


class ChannelListView(SessionOnlyView):
    def get(self, request):
        problem = email_problem(request.user)
        channels = Channel.objects.filter(user=request.user)
        return Response({
            "channels": ChannelSerializer(channels, many=True).data,
            "kinds": [{"kind": kind.kind, "module": kind.module} for kind in available_kinds()],
            "email": {"address": request.user.email, "problem": problem.code if problem else None},
            "own_targets_allowed": own_targets_allowed(),
            # False: nothing is sent at the moment. None: unknown.
            "sender_running": sender_running(),
        })

    def post(self, request):
        serializer = ChannelSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=201)


class ChannelDetailView(SessionOnlyView):
    def patch(self, request, channel_id):
        channel = get_object_or_404(Channel, user=request.user, pk=channel_id)
        serializer = ChannelSerializer(channel, data=request.data, partial=True, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, channel_id):
        get_object_or_404(Channel, user=request.user, pk=channel_id).delete()
        return Response(status=204)


def send_test(target, recent):
    """Put a test message into the outbox. The page asks for its state until it is sent or has failed."""
    if sender_running() is False:
        raise api_error(ApiError.SENDER_NOT_RUNNING)
    if recent.filter(kind=Delivery.TEST, created_at__gt=timezone.now() - timedelta(minutes=1)).count() >= TESTS_PER_MINUTE:
        raise api_error(ApiError.TOO_MANY_TESTS)
    return Response(DeliverySerializer(enqueue_test(target)).data, status=201)


class ChannelTestView(SessionOnlyView):
    def post(self, request, channel_id):
        channel = get_object_or_404(Channel, user=request.user, pk=channel_id)
        return send_test(channel, Delivery.objects.filter(channel__user=request.user))


class ChannelDeliveryView(SessionOnlyView):
    def get(self, request, channel_id, delivery_uuid):
        delivery = get_object_or_404(
            Delivery, channel__user=request.user, channel_id=channel_id, uuid=delivery_uuid,
        )
        return Response(DeliverySerializer(delivery).data)


class InventoryView(InventoryAccessMixin, SessionOnlyView):
    """The webhooks of one inventory. Only Admins see and manage them: they send its data to another service."""

    required_action = "admin"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.inventory = self.get_inventory(request, kwargs["inventory_uuid"])

    def get_webhook(self, webhook_id):
        return get_object_or_404(Webhook, inventory=self.inventory, pk=webhook_id)


class WebhookListView(InventoryView):
    def get(self, request, inventory_uuid):
        webhooks = Webhook.objects.filter(inventory=self.inventory)
        return Response({
            "webhooks": WebhookSerializer(webhooks, many=True).data,
            "kinds": [{"kind": kind.kind, "module": kind.module} for kind in available_kinds(webhooks=True)]
            + [{"kind": kind, "module": None} for kind in ENTRY_EVENT_KINDS],
            "own_targets_allowed": own_targets_allowed(),
            "sender_running": sender_running(),
        })

    def post(self, request, inventory_uuid):
        serializer = WebhookSerializer(data=request.data, context={"inventory": self.inventory})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=201)


class WebhookDetailView(InventoryView):
    def patch(self, request, inventory_uuid, webhook_id):
        serializer = WebhookSerializer(self.get_webhook(webhook_id), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, inventory_uuid, webhook_id):
        self.get_webhook(webhook_id).delete()
        return Response(status=204)


class WebhookKeyView(InventoryView):
    """Replaces the signing key. The old one stops working at once."""

    def post(self, request, inventory_uuid, webhook_id):
        webhook = self.get_webhook(webhook_id)
        webhook.new_key = webhook.set_new_signing_key()
        webhook.save(update_fields=("signing_key",))
        return Response(WebhookSerializer(webhook).data)


class WebhookTestView(InventoryView):
    def post(self, request, inventory_uuid, webhook_id):
        return send_test(self.get_webhook(webhook_id), Delivery.objects.filter(webhook__inventory=self.inventory))


class WebhookDeliveryListView(InventoryView):
    def get(self, request, inventory_uuid, webhook_id):
        deliveries = self.get_webhook(webhook_id).deliveries.all()[:LISTED_DELIVERIES]
        return Response(DeliverySerializer(deliveries, many=True).data)


class WebhookDeliveryAgainView(InventoryView):
    """Sends a delivery again, as a new one with an ID of its own."""

    def post(self, request, inventory_uuid, webhook_id, delivery_uuid):
        webhook = self.get_webhook(webhook_id)
        old = get_object_or_404(webhook.deliveries, uuid=delivery_uuid, finished_at__isnull=False)
        if webhook.deliveries.filter(created_at__gt=timezone.now() - timedelta(minutes=1)).count() >= AGAIN_PER_MINUTE:
            raise api_error(ApiError.TOO_MANY_TESTS)
        new = Delivery.objects.create(
            webhook=webhook, inventory=old.inventory, kind=old.kind, payload=old.payload,
            next_attempt_at=timezone.now(),
        )
        return Response(DeliverySerializer(new).data, status=201)

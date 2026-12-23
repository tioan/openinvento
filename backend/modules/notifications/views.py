from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from openinvento.api_errors import ApiError, api_error

from .models import Channel, Delivery
from .sending import sender_running
from .serializers import (
    ChannelSerializer,
    DeliverySerializer,
    available_kinds,
    email_problem,
)

TESTS_PER_MINUTE = 5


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


class ChannelTestView(SessionOnlyView):
    """Puts a test message into the outbox. The page asks for its state until it is sent or has failed."""

    def post(self, request, channel_id):
        channel = get_object_or_404(Channel, user=request.user, pk=channel_id)
        if sender_running() is False:
            raise api_error(ApiError.SENDER_NOT_RUNNING)
        now = timezone.now()
        recent = Delivery.objects.filter(
            channel__user=request.user, kind=Delivery.TEST, created_at__gt=now - timedelta(minutes=1),
        )
        if recent.count() >= TESTS_PER_MINUTE:
            raise api_error(ApiError.TOO_MANY_TESTS)
        delivery = Delivery.objects.create(channel=channel, kind=Delivery.TEST, next_attempt_at=now, payload={
            "title": "Test from OpenInvento",
            "message": "This channel works. You will get your notifications here.",
            "link": "/app/dashboard",
        })
        return Response(DeliverySerializer(delivery).data, status=201)


class ChannelDeliveryView(SessionOnlyView):
    def get(self, request, channel_id, delivery_uuid):
        delivery = get_object_or_404(
            Delivery, channel__user=request.user, channel_id=channel_id, uuid=delivery_uuid,
        )
        return Response(DeliverySerializer(delivery).data)

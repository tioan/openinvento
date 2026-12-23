from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Channel
from .sending import sender_running
from .serializers import ChannelSerializer, available_kinds, email_problem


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

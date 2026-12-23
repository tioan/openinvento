from rest_framework import serializers

from modules.notify import get_notification_kinds
from openinvento.api_errors import ApiError, api_error

from .models import Channel, Delivery

MAX_CHANNELS = 10


def available_kinds():
    """The kinds of core and of the enabled modules."""
    from account_auth.models import InstanceSettings

    enabled = InstanceSettings.get_solo().enabled_modules
    return [kind for kind in get_notification_kinds() if kind.module is None or kind.module in enabled]


class DeliverySerializer(serializers.ModelSerializer):
    class Meta:
        model = Delivery
        fields = ("uuid", "kind", "state", "attempts", "status_code", "error", "created_at", "next_attempt_at", "finished_at")
        read_only_fields = fields


class ChannelSerializer(serializers.ModelSerializer):
    kinds = serializers.ListField(child=serializers.CharField(max_length=40), required=False)
    last_delivery = serializers.SerializerMethodField()

    class Meta:
        model = Channel
        fields = ("id", "name", "type", "kinds", "enabled", "last_delivery")

    def get_last_delivery(self, channel):
        # A row that still waits for its first attempt says nothing about the channel yet.
        delivery = channel.deliveries.filter(attempts__gt=0).first()
        return DeliverySerializer(delivery).data if delivery else None

    def validate_kinds(self, value):
        # Also the kinds of modules that are disabled at the moment, so a channel keeps them.
        known = {kind.kind for kind in get_notification_kinds()} | set(self.instance.kinds if self.instance else ())
        if set(value) - known:
            raise serializers.ValidationError("Unknown kind of notification.")
        return sorted(set(value))

    def validate_type(self, value):
        if self.instance and value != self.instance.type:
            raise serializers.ValidationError("The type of a channel can't be changed.")
        return value

    def create(self, validated_data):
        user = self.context["request"].user
        channels = Channel.objects.filter(user=user)
        if channels.count() >= MAX_CHANNELS:
            raise api_error(ApiError.TOO_MANY_CHANNELS, params={"limit": MAX_CHANNELS})
        if validated_data["type"] == Channel.Type.EMAIL:
            reason = email_problem(user)
            if reason:
                raise api_error(reason)
            if channels.filter(type=Channel.Type.EMAIL).exists():
                raise api_error(ApiError.CHANNEL_EXISTS)
        validated_data.setdefault("kinds", sorted(kind.kind for kind in available_kinds()))
        return Channel.objects.create(user=user, **validated_data)


def email_problem(user):
    """Why this person can't get emails, or None."""
    from django.conf import settings

    if not settings.EMAIL_CONFIGURED:
        return ApiError.EMAIL_NOT_CONFIGURED
    if not user.email:
        return ApiError.ACCOUNT_WITHOUT_EMAIL
    return None

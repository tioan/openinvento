from rest_framework import serializers

from inventory.entry_events import ENTRY_EVENT_KINDS
from modules.module_settings import get_module_setting
from modules.notify import get_notification_kinds
from openinvento.api_errors import ApiError, api_error, field_error, required_parameter
from openinvento.changed_fields import save_changed

from .models import Channel, Delivery, Webhook
from .services import UnknownServiceError
from .webhooks import InvalidURLError

MAX_CHANNELS = 10
MAX_WEBHOOKS = 10


def available_kinds(*, webhooks=False):
    """The kinds of core and of the enabled modules, for channels or for webhooks."""
    from account_auth.models import InstanceSettings

    enabled = InstanceSettings.get_solo().enabled_modules
    return [
        kind for kind in get_notification_kinds()
        if (kind.module is None or kind.module in enabled) and (kind.about_inventory or not webhooks)
    ]


def own_targets_allowed():
    """Whether people may have messages sent to addresses that they enter themselves."""
    return get_module_setting("notifications", "allow_own_targets")


class DeliverySerializer(serializers.ModelSerializer):
    class Meta:
        model = Delivery
        fields = ("uuid", "kind", "state", "attempts", "status_code", "error", "created_at", "next_attempt_at", "finished_at")
        read_only_fields = fields


class TargetSerializer(serializers.ModelSerializer):
    """What channels and webhooks have in common."""

    url = serializers.CharField(max_length=2000, write_only=True, required=False)
    needs_url = serializers.BooleanField(read_only=True)
    kinds = serializers.ListField(child=serializers.CharField(max_length=40), required=False)
    last_delivery = serializers.SerializerMethodField()
    # Besides the kinds of notifications.
    more_kinds = frozenset()

    def validate_url(self, value):
        # Also for a target that is there already: with a new URL it is another one.
        if not own_targets_allowed():
            raise api_error(ApiError.OWN_TARGETS_DISABLED)
        return value

    def get_last_delivery(self, target):
        # A row that still waits for its first attempt says nothing about the target yet.
        delivery = target.deliveries.filter(attempts__gt=0).first()
        return DeliverySerializer(delivery).data if delivery else None

    def validate_kinds(self, value):
        # Also the kinds of modules that are disabled at the moment, so a target keeps them.
        known = {kind.kind for kind in get_notification_kinds()} | set(self.instance.kinds if self.instance else ())
        known |= self.more_kinds
        if set(value) - known:
            raise serializers.ValidationError("Unknown kind of notification.")
        return sorted(set(value))


class ChannelSerializer(TargetSerializer):
    class Meta:
        model = Channel
        fields = (
            "id", "name", "type", "url", "service", "host", "needs_url", "kinds", "enabled", "last_delivery",
        )
        read_only_fields = ("service", "host")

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
        elif "url" not in validated_data:
            raise required_parameter("url")
        validated_data.setdefault("kinds", sorted(kind.kind for kind in available_kinds()))
        return self._save(Channel(user=user), validated_data)

    def update(self, channel, validated_data):
        return self._save(channel, validated_data)

    def _save(self, channel, validated_data):
        url = validated_data.pop("url", None)
        for name, value in validated_data.items():
            setattr(channel, name, value)
        if url is not None and channel.type == Channel.Type.APPRISE:
            try:
                channel.set_url(url)
            except UnknownServiceError:
                raise api_error(
                    ApiError.UNKNOWN_SERVICE, fields={"url": field_error(ApiError.UNKNOWN_SERVICE)},
                ) from None
        save_changed(channel, {*validated_data, *(() if url is None else ("url", "service", "host"))})
        return channel


class WebhookSerializer(TargetSerializer):
    # Only in the answer to the request that created the key.
    signing_key = serializers.SerializerMethodField()
    # Chosen by the user: they aren't in a new webhook, because an active inventory has many of them.
    more_kinds = frozenset(ENTRY_EVENT_KINDS)

    class Meta:
        model = Webhook
        fields = ("id", "name", "url", "host", "needs_url", "kinds", "enabled", "signing_key", "last_delivery")
        read_only_fields = ("host",)

    def get_signing_key(self, webhook):
        return getattr(webhook, "new_key", None)

    def create(self, validated_data):
        inventory = self.context["inventory"]
        if "url" not in validated_data:
            raise required_parameter("url")
        if Webhook.objects.filter(inventory=inventory).count() >= MAX_WEBHOOKS:
            raise api_error(ApiError.TOO_MANY_WEBHOOKS, params={"limit": MAX_WEBHOOKS})
        validated_data.setdefault("kinds", sorted(kind.kind for kind in available_kinds(webhooks=True)))
        return self.update(Webhook(inventory=inventory), validated_data)

    def update(self, webhook, validated_data):
        url = validated_data.pop("url", None)
        changed = set(validated_data)
        for name, value in validated_data.items():
            setattr(webhook, name, value)
        if url is not None:
            changed |= {"url", "host"}
            try:
                # A new webhook needs a key, and one whose key can't be read any more as well.
                if webhook.needs_url:
                    webhook.new_key = webhook.set_new_signing_key()
                    changed.add("signing_key")
                webhook.set_url(url)
            except InvalidURLError:
                raise api_error(
                    ApiError.INVALID_WEBHOOK_URL, fields={"url": field_error(ApiError.INVALID_WEBHOOK_URL)},
                ) from None
        save_changed(webhook, changed)
        return webhook


def email_problem(user):
    """Why this person can't get emails, or None."""
    from django.conf import settings

    if not settings.EMAIL_CONFIGURED:
        return ApiError.EMAIL_NOT_CONFIGURED
    if not user.email:
        return ApiError.ACCOUNT_WITHOUT_EMAIL
    return None

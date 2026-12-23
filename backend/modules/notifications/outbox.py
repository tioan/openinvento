"""Filling the outbox. Nothing here sends anything, see sending.py for that."""

from datetime import timedelta

from django.db.models import Count, F, Q
from django.utils import timezone

from account_auth.models import InstanceSettings

from .models import Channel, Delivery

# Messages to one channel within an hour. What comes on top is counted and summed up in one message.
MAX_PER_HOUR = 30
KEEP_DAYS = 7


def module_enabled():
    return "notifications" in InstanceSettings.get_solo().enabled_modules


def enqueue_event(event):
    """Handler of the `notify` extension point: one row for each channel that wants this kind."""
    if not event.created or not module_enabled():
        return
    now = timezone.now()
    channels = with_messages_last_hour(
        Channel.objects.filter(user__in=[notification.user_id for notification in event.created], enabled=True), now,
    )
    deliveries, too_many = [], []
    for channel in channels:
        if event.kind not in channel.kinds:
            continue
        if channel.last_hour >= MAX_PER_HOUR:
            too_many.append(channel.pk)
            continue
        deliveries.append(Delivery(
            channel=channel, inventory=event.inventory, kind=event.kind, next_attempt_at=now,
            payload={"title": event.title, "message": event.message, "link": event.link},
        ))
    Delivery.objects.bulk_create(deliveries)
    if too_many:
        Channel.objects.filter(pk__in=too_many).update(suppressed=F("suppressed") + 1)


def with_messages_last_hour(channels, now):
    return channels.annotate(
        last_hour=Count("deliveries", filter=Q(deliveries__created_at__gt=now - timedelta(hours=1))),
    )


def enqueue_summaries():
    """Tell the owners of channels that went over the limit how much they missed, once there is room again."""
    now = timezone.now()
    for channel in with_messages_last_hour(Channel.objects.filter(suppressed__gt=0), now):
        if channel.last_hour >= MAX_PER_HOUR:
            continue
        # Only subtract what the message names, because more may have come in since.
        Channel.objects.filter(pk=channel.pk).update(suppressed=F("suppressed") - channel.suppressed)
        if not channel.enabled:
            continue
        more = "1 more notification" if channel.suppressed == 1 else f"{channel.suppressed} more notifications"
        Delivery.objects.create(channel=channel, next_attempt_at=now, payload={
            "title": more,
            "message": f"There were too many notifications at once, so {more} only appeared in OpenInvento.",
            "link": "/app/dashboard",
        })


def delete_old_deliveries():
    Delivery.objects.filter(finished_at__lt=timezone.now() - timedelta(days=KEEP_DAYS)).delete()

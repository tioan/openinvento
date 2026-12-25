"""Filling the outbox. Nothing here sends anything, see sending.py for that."""

from datetime import timedelta

from django.db.models import Count, F, Q
from django.utils import timezone

from account_auth.models import InstanceSettings
from inventory.entry_events import DELETED
from inventory.models import Inventory
from modules.module_settings import get_module_setting

from .models import Channel, Delivery, Webhook
from .webhooks import event_payload

# Messages to one channel within an hour. What comes on top is counted and summed up in one message.
MAX_PER_HOUR = 30
# Programs cope with more than people.
MAX_PER_HOUR_WEBHOOK = 300


def module_enabled():
    return "notifications" in InstanceSettings.get_solo().enabled_modules


def enqueue_event(event):
    """Handler of the `notify` extension point: one row for each channel and webhook that wants this kind."""
    if not event.created or not module_enabled():
        return
    _enqueue(
        Channel.objects.filter(user__in=[notification.user_id for notification in event.created]), event.kind,
        {"title": event.title, "message": event.message, "link": event.link}, inventory=event.inventory,
    )
    # Not again for somebody who gets an old notification for the first time.
    if event.is_new and event.inventory:
        enqueue_webhooks(event.kind, event.inventory, link=event.link, entry=event.entry)


def enqueue_entry_event(event):
    """Handler for changes of entries. Only for webhooks: for people, that would be far too many messages."""
    enqueue_entry_events([event])


def enqueue_entry_events(events):
    """The same for many entries at once. Without a webhook, that is one query for any number of them."""
    if not module_enabled():
        return
    inventories = {event.entry.inventory_id for event in events}
    inventories |= {event.changes["inventory"][0]["id"] for event in events if "inventory" in event.changes}
    if not Webhook.objects.filter(inventory__in=inventories, enabled=True).exists():
        return
    for event in events:
        _enqueue_entry_event(event)


def _enqueue_entry_event(event):
    entry = event.entry
    link = "" if event.kind == DELETED else entry_link(entry)
    enqueue_webhooks(event.kind, entry.inventory, link=link, entry=entry)
    if "inventory" in event.changes:
        # The inventory it was in before hears that it left, but not where it is now.
        before, _ = event.changes["inventory"]
        for inventory in Inventory.objects.filter(pk=before["id"]):
            enqueue_webhooks(event.kind, inventory, entry=entry)


def entry_link(entry):
    """The page that shows an entry."""
    page = {"area": "areas", "shelf": "shelves", "box": "boxes"}.get(entry.type, "articles")
    return f"/app/{page}/{entry.pk}"


def enqueue_webhooks(kind, inventory, **details):
    """One row for each webhook of the inventory that wants this kind."""
    _enqueue(
        Webhook.objects.filter(inventory=inventory), kind, event_payload(kind, inventory=inventory, **details),
        inventory=inventory,
    )


def _enqueue(targets, kind, payload, *, inventory):
    now = timezone.now()
    deliveries, too_many = [], []
    for target in _with_messages_last_hour(targets.filter(enabled=True), now):
        if kind not in target.kinds:
            continue
        if target.last_hour >= _limit(target):
            too_many.append(target.pk)
            continue
        deliveries.append(_delivery(target, now, payload, kind=kind, inventory=inventory))
    Delivery.objects.bulk_create(deliveries)
    if too_many:
        targets.model.objects.filter(pk__in=too_many).update(suppressed=F("suppressed") + 1)


def _limit(target):
    return MAX_PER_HOUR_WEBHOOK if isinstance(target, Webhook) else MAX_PER_HOUR


def _delivery(target, now, payload, **values):
    field = "webhook" if isinstance(target, Webhook) else "channel"
    return Delivery(**{field: target}, next_attempt_at=now, payload=payload, **values)


def _with_messages_last_hour(targets, now):
    return targets.annotate(
        last_hour=Count("deliveries", filter=Q(deliveries__created_at__gt=now - timedelta(hours=1))),
    )


def enqueue_test(target):
    """Put a test message into the outbox and return its row."""
    now = timezone.now()
    if isinstance(target, Webhook):
        payload = event_payload(Delivery.TEST, inventory=target.inventory)
    else:
        payload = {
            "title": "Test from OpenInvento",
            "message": "This channel works. You will get your notifications here.",
            "link": "/app/dashboard",
        }
    delivery = _delivery(target, now, payload, kind=Delivery.TEST)
    delivery.save()
    return delivery


def enqueue_summaries():
    """Tell the owners of channels and webhooks that went over the limit how much they missed."""
    now = timezone.now()
    for model in (Channel, Webhook):
        for target in _with_messages_last_hour(model.objects.filter(suppressed__gt=0), now):
            # Waits until there is room again.
            if target.last_hour >= _limit(target):
                continue
            # Only subtract what the message names, because more may have come in since.
            model.objects.filter(pk=target.pk).update(suppressed=F("suppressed") - target.suppressed)
            if target.enabled:
                _delivery(target, now, _summary(target)).save()


def _summary(target):
    if isinstance(target, Webhook):
        return event_payload("events_left_out", inventory=target.inventory, count=target.suppressed)
    more = "1 more notification" if target.suppressed == 1 else f"{target.suppressed} more notifications"
    return {
        "title": more,
        "message": f"There were too many notifications at once, so {more} only appeared in OpenInvento.",
        "link": "/app/dashboard",
    }


def delete_old_deliveries():
    days = get_module_setting("notifications", "keep_days")
    Delivery.objects.filter(finished_at__lt=timezone.now() - timedelta(days=days)).delete()

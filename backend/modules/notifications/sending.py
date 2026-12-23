"""Sending the outbox, in the scheduler process.

The threads that send don't touch the database: this one reads what they need before and stores the
result afterwards. SQLite allows only one writer at a time, and a receiver that takes long must not
block it.
"""

import logging
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from . import results
from .mail import prepare_email
from .models import Channel, Delivery
from .outbox import enqueue_summaries, module_enabled
from .services import prepare_apprise
from .webhooks import prepare_webhook

logger = logging.getLogger(__name__)

THREADS = 4
RETRY_DELAYS = (
    timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2), timedelta(hours=12),
)
# Longer than any attempt can take. A row that is still being sent then belongs to a process that was stopped.
STALE_AFTER = timedelta(minutes=10)
# After a longer break, for example with the module disabled, old news isn't sent any more.
EXPIRE_AFTER = timedelta(days=1)

ALIVE_KEY = "notifications:sender-alive"
ALIVE_SECONDS = 120

_PREPARE = {Channel.Type.EMAIL: prepare_email, Channel.Type.APPRISE: prepare_apprise}


def sender_running():
    """Whether the process that sends is running, or None if this can't be told."""
    if settings.USE_LOCAL_CACHE:
        # Every process has its own cache then, so the sign from the scheduler doesn't arrive here.
        return None
    return cache.get(ALIVE_KEY) is not None


def _sign_of_life():
    # Kept in the cache and not renewed in every run, so an idle instance doesn't write all the time.
    now = timezone.now().timestamp()
    last = cache.get(ALIVE_KEY)
    if last is None or now - last > ALIVE_SECONDS / 4:
        cache.set(ALIVE_KEY, now, ALIVE_SECONDS)


def send_due_deliveries():
    """Send everything that is due, a few at a time. Runs every few seconds."""
    _sign_of_life()
    if not module_enabled():
        return
    _tidy_up()
    enqueue_summaries()

    running = {}
    with ThreadPoolExecutor(THREADS, thread_name_prefix="notifications") as pool:
        while True:
            # One at a time for each owner, so a slow receiver only holds up its own messages.
            busy = {delivery.owner for delivery in running.values()}
            while len(running) < THREADS and (delivery := _claim_next(busy)) is not None:
                busy.add(delivery.owner)
                running[pool.submit(_attempt, _prepare(delivery), delivery.pk)] = delivery
            if not running:
                return
            finished, _ = wait(running, timeout=1, return_when=FIRST_COMPLETED)
            for future in finished:
                _finish(running.pop(future), future.result())
            _sign_of_life()


def _tidy_up():
    now = timezone.now()
    # Looks before it writes, because an update takes the write lock of SQLite even if nothing matches.
    stale = Delivery.objects.filter(state=Delivery.State.SENDING, claimed_at__lt=now - STALE_AFTER)
    if stale.exists():
        stale.update(state=Delivery.State.PENDING)
    expired = Delivery.objects.filter(state=Delivery.State.PENDING, created_at__lt=now - EXPIRE_AFTER)
    if expired.exists():
        for delivery in expired:
            _finish(delivery, results.EXPIRED)


def _claim_next(busy):
    """Mark the next due row as being sent and return it. Rows that nobody may get any more are deleted."""
    while True:
        due = Delivery.objects.filter(state=Delivery.State.PENDING, next_attempt_at__lte=timezone.now())
        delivery = (
            due.exclude(channel__user__in=[pk for kind, pk in busy if kind == "user"])
            .exclude(webhook__inventory__in=[pk for kind, pk in busy if kind == "inventory"])
            .select_related("channel__user", "webhook").order_by("next_attempt_at", "pk").first()
        )
        if delivery is None:
            return None
        if not _still_wanted(delivery):
            delivery.delete()
            continue
        delivery.attempts += 1
        delivery.state = Delivery.State.SENDING
        delivery.claimed_at = timezone.now()
        claimed = Delivery.objects.filter(pk=delivery.pk, state=Delivery.State.PENDING).update(
            state=delivery.state, attempts=delivery.attempts, claimed_at=delivery.claimed_at,
        )
        if claimed:
            return delivery


def _still_wanted(delivery):
    """Between the notification and sending it, people can leave the inventory or switch a channel off."""
    if delivery.webhook_id:
        return delivery.webhook.enabled or delivery.kind == Delivery.TEST
    user = delivery.channel.user
    if not user.is_active:
        return False
    if delivery.kind == Delivery.TEST:
        return True
    if not delivery.channel.enabled:
        return False
    return (
        delivery.inventory_id is None or user.is_superuser
        or user.inventories.filter(pk=delivery.inventory_id).exists()
    )


def _prepare(delivery):
    try:
        if delivery.webhook_id:
            return prepare_webhook(delivery)
        return _PREPARE[delivery.channel.type](delivery)
    except Exception as error:
        _log_error(delivery.pk, error)
        return lambda: results.INTERNAL_ERROR


def _attempt(send, pk):
    try:
        return send()
    except Exception as error:
        _log_error(pk, error)
        return results.INTERNAL_ERROR


def _log_error(pk, error):
    # Only the type: the text of an exception can contain the address with its password.
    logger.error("Delivery %s failed with %s", pk, type(error).__name__)


def _finish(delivery, result):
    values = {"status_code": result.status_code, "error": result.error}
    # Somebody waits for the result of a test, so it isn't tried again.
    if result.retry and delivery.kind != Delivery.TEST and delivery.attempts <= len(RETRY_DELAYS):
        values |= {
            "state": Delivery.State.PENDING, "next_attempt_at": timezone.now() + RETRY_DELAYS[delivery.attempts - 1],
        }
    else:
        values |= {
            "state": Delivery.State.SENT if result.ok else Delivery.State.FAILED, "finished_at": timezone.now(),
        }
        if delivery.channel_id:
            values["payload"] = {}
    # The row is gone if somebody deleted the channel in the meantime.
    Delivery.objects.filter(pk=delivery.pk).update(**values)

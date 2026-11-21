"""Push the labels of stale displays to their access points.

Entry changes only mark displays (``needs_refresh``, see ``signals.py``). ``run_once``,
driven by the ``run_epaper_sync`` command, renders the marked displays and uploads the
result unless it is the label the tag already got (same content hash). Failures are
retried with a growing delay.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .drivers import OeplDriver, OeplError
from .layouts import build_payload, payload_hash
from .models import EpaperDisplay
from .rendering import render_payload, to_jpeg

logger = logging.getLogger(__name__)

PUSHED = "pushed"
UNCHANGED = "unchanged"
FAILED = "failed"
SKIPPED = "skipped"

BACKOFF_BASE_SECONDS = 60
BACKOFF_MAX_SECONDS = 3600
MAX_ERROR_LENGTH = 300


@dataclass
class SyncResult:
    pushed: int = 0
    unchanged: int = 0
    failed: int = 0


def backoff_seconds(failures):
    """60 s after the first failure, doubling, at most one hour."""
    return min(BACKOFF_BASE_SECONDS * 2 ** max(failures - 1, 0), BACKOFF_MAX_SECONDS)


def driver_for(access_point):
    return OeplDriver(access_point.base_url)


def due_displays(now=None):
    """Displays that are stale and not waiting for a retry, grouped by access point."""
    now = now or timezone.now()
    return (
        EpaperDisplay.objects.filter(needs_refresh=True)
        .filter(Q(retry_at__isnull=True) | Q(retry_at__lte=now))
        .select_related("entry", "entry__inventory", "access_point")
        .order_by("access_point_id", "id")
    )


def mark_all_stale():
    """Make every display re-render. Unchanged labels are not uploaded again, so this is cheap on the air."""
    return EpaperDisplay.objects.update(needs_refresh=True)


def refresh_display(display, driver, *, force=False, now=None):
    """Render and push one display. Returns PUSHED, UNCHANGED, FAILED or SKIPPED."""
    now = now or timezone.now()
    # Claim the flag before reading anything: a change that arrives from here on sets it again.
    claimed = EpaperDisplay.objects.filter(pk=display.pk, needs_refresh=True).update(
        needs_refresh=False
    )
    if not claimed and not force:
        return SKIPPED
    try:
        width, height = display.reading_size
        payload = build_payload(
            display.entry, display.layout, size=(width, height), show_qr=display.show_qr
        )
        content_hash = payload_hash(
            payload, display.width, display.height, display.rotate
        )
        if content_hash == display.content_hash and not force:
            EpaperDisplay.objects.filter(pk=display.pk).update(
                last_error="", failures=0, retry_at=None
            )
            return UNCHANGED
        image = render_payload(payload, width, height)
        driver.push_image(
            display.mac, to_jpeg(image, display.rotate), dither=display.dither
        )
    except Exception as exc:
        _record_failure(display, exc, now)
        return FAILED
    EpaperDisplay.objects.filter(pk=display.pk).update(
        content_hash=content_hash,
        last_pushed_at=now,
        last_error="",
        failures=0,
        retry_at=None,
    )
    return PUSHED


def refresh_status(display, driver, *, now=None):
    """Store what the access point reports about the tag. Best effort: a failure is only logged."""
    now = now or timezone.now()
    try:
        status = driver.get_status(display.mac)
    except OeplError as exc:
        logger.info("Status of e-paper display %s unavailable: %s", display.pk, exc)
        return
    EpaperDisplay.objects.filter(pk=display.pk).update(
        battery_mv=status.battery_mv or None, status_checked_at=now
    )


def run_once(*, now=None, driver_factory=driver_for):
    """Refresh every due display, one access point at a time. Returns the counts."""
    now = now or timezone.now()
    result = SyncResult()
    drivers = {}
    for display in due_displays(now):
        driver = drivers.setdefault(
            display.access_point_id, driver_factory(display.access_point)
        )
        outcome = refresh_display(display, driver, now=now)
        if outcome == PUSHED:
            result.pushed += 1
            refresh_status(display, driver, now=now)
        elif outcome == UNCHANGED:
            result.unchanged += 1
        elif outcome == FAILED:
            result.failed += 1
    return result


def _record_failure(display, exc, now):
    failures = display.failures + 1
    message = (
        str(exc) if isinstance(exc, OeplError) else f"{exc.__class__.__name__}: {exc}"
    )
    logger.warning(
        "E-paper display %s not updated (attempt %s): %s", display.pk, failures, message
    )
    EpaperDisplay.objects.filter(pk=display.pk).update(
        needs_refresh=True,
        failures=failures,
        retry_at=now + timedelta(seconds=backoff_seconds(failures)),
        last_error=message[:MAX_ERROR_LENGTH],
    )

"""Which calendar day it is, for an inventory or for the member whose request is being answered.

The server keeps its time in UTC. What counts whole days, like reservations, due dates, expiry dates or "the last
7 days", counts them in the time zone of the inventory (Inventory.time_zone), which then applies to everybody. As
long as an inventory has none, it is the member's day: the web app sends the time zone of the browser in the
X-Timezone header. Without that either, e.g. in daily jobs, it is the server's day.
"""

from contextvars import ContextVar
from datetime import timedelta
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from django.core.exceptions import ValidationError
from django.db.models import Case, DateField, Value, When
from django.utils import timezone

HEADER = "X-Timezone"
# How far a day that somebody names may be from today if we don't know which day they have.
UNKNOWN_DAY_TOLERANCE = timedelta(days=1)

_member_zone = ContextVar("member_time_zone", default=None)


@cache
def zone_names():
    return frozenset(available_timezones())


def validate_time_zone(value):
    if value and value not in zone_names():
        raise ValidationError("Unknown time zone.")


def _zone(name):
    return ZoneInfo(name) if name in zone_names() else None


def zone_of(inventory=None):
    """The time zone in which days are counted for this inventory. None is the server's."""
    return (_zone(inventory.time_zone) if inventory is not None else None) or _member_zone.get()


def day_of(moment, inventory=None):
    """The calendar day of a point in time.

    Not for Loan.due_at, which is a chosen day written as midnight UTC.
    """
    return timezone.localdate(moment, zone_of(inventory))


def today(inventory=None):
    return day_of(timezone.now(), inventory)


def tolerance(inventory):
    """How far from today() a day may be that somebody names. An inventory with a time zone knows its day."""
    return timedelta() if _zone(inventory.time_zone) else UNKNOWN_DAY_TOLERANCE


def zones_of(inventories):
    """{zone in which days are counted, None for the server's: ids of the inventories that use it}"""
    groups = {}
    for inventory in inventories:
        groups.setdefault(zone_of(inventory), []).append(inventory.pk)
    return groups


def today_of(inventory_path, leeway=timedelta()):
    """today() as an expression, for queries over several inventories: inventory_path leads to the inventory.

    leeway moves the day of inventories without a time zone back, like tolerance() does for one inventory.
    """
    from .models import Inventory

    names = Inventory.objects.exclude(time_zone="").order_by().values_list("time_zone", flat=True).distinct()
    now = timezone.now()
    cases = [
        When(**{f"{inventory_path}__time_zone": name}, then=Value(timezone.localdate(now, _zone(name))))
        for name in names if _zone(name)
    ]
    other = Value(today() - leeway, output_field=DateField())
    return Case(*cases, default=other, output_field=DateField()) if cases else other


def request_middleware(get_response):
    """Keep the time zone that the client names for this request. A name we don't know is ignored."""

    def middleware(request):
        token = _member_zone.set(_zone(request.headers.get(HEADER)))
        try:
            return get_response(request)
        finally:
            _member_zone.reset(token)

    return middleware

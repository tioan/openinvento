"""Which calendar day it is for the member whose request is being answered.

Reservations and due dates are whole days, and the server keeps its time in UTC: after midnight in Europe it is
still the day before there. The web app sends the time zone of the browser in the X-Timezone header, and what
depends on "today" is counted in it. Without the header, e.g. for the iCal feed, daily jobs and most API
clients, it is the server's day.
"""

from contextvars import ContextVar
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from django.utils import timezone

HEADER = "X-Timezone"

_zone = ContextVar("member_time_zone", default=None)


@cache
def _zone_names():
    return frozenset(available_timezones())


def day_of(moment):
    """The calendar day of a point in time, where the member is.

    Not for Loan.due_at, which is a chosen day written as midnight UTC.
    """
    return timezone.localdate(moment, _zone.get())


def today():
    return day_of(timezone.now())


def request_middleware(get_response):
    """Count the days of this request in the time zone that the client names. A name we don't know is ignored."""

    def middleware(request):
        name = request.headers.get(HEADER)
        token = _zone.set(ZoneInfo(name) if name in _zone_names() else None)
        try:
            return get_response(request)
        finally:
            _zone.reset(token)

    return middleware

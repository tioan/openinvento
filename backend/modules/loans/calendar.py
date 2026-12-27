"""The loans and reservations of an inventory as calendar items, for the calendar page and the iCal feed."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from inventory.days import day_of, today, tolerance
from inventory.models import InventoryEntry

from .availability import due_day
from .models import Loan, Reservation

LOAN = "loan"
RESERVATION = "reservation"
# Something a member asks for. Never part of calendar_items(), see requested_items() in member_requests.py.
REQUEST = "request"


@dataclass(frozen=True)
class CalendarItem:
    kind: str
    pk: int
    entry: InventoryEntry
    user: object
    quantity: int
    start: date
    # None for an open loan without a due date.
    end: date | None
    returned: bool
    notes: str

    @property
    def overdue(self):
        return self.kind == LOAN and not self.returned and self.end is not None and self.end < today(self.entry.inventory)

    @property
    def last_day(self):
        """The last day to show: an open loan that is overdue or has no due date runs until today."""
        if self.returned or self.kind != LOAN:
            return self.end
        now = today(self.entry.inventory)
        return max(self.start, now) if self.end is None else max(self.end, now)


def _loan_item(loan):
    inventory = loan.entry.inventory
    start = day_of(loan.lent_at, inventory)
    end = day_of(loan.returned_at, inventory) if loan.returned_at else due_day(loan)
    return CalendarItem(
        kind=LOAN, pk=loan.pk, entry=loan.entry, user=loan.lent_by, quantity=loan.quantity, start=start,
        # A due date before the day of the loan is a typo, it must not end the item before it starts.
        end=max(end, start) if end else None, returned=loan.returned_at is not None, notes=loan.notes,
    )


def calendar_items(inventory, first, last=None):
    """The loans and reservations from first to last (without last: from first on), in order. Also used for the iCal feed.

    Reservations that passed without being used are left out: nothing was lent on those days.
    """
    # A day more than asked for, because a day can begin before the one in UTC.
    since = datetime.combine(max(first, date(1, 1, 2)) - timedelta(days=1), time.min, tzinfo=UTC)
    loans = Loan.objects.filter(entry__inventory=inventory).select_related("entry__inventory", "lent_by").filter(
        Q(returned_at__isnull=True) | Q(returned_at__gte=since),
    )
    reservations = Reservation.objects.open().filter(
        entry__inventory=inventory, ends_on__gte=max(first, today(inventory) - tolerance(inventory)),
    ).select_related("entry__inventory", "reserved_by")
    items = [_loan_item(loan) for loan in loans] + [
        CalendarItem(
            kind=RESERVATION, pk=item.pk, entry=item.entry, user=item.reserved_by, quantity=item.quantity,
            start=item.starts_on, end=item.ends_on, returned=False, notes=item.notes,
        )
        for item in reservations
    ]
    return in_order(item for item in items if item.last_day >= first and (last is None or item.start <= last))


def in_order(items):
    return sorted(items, key=lambda item: (item.start, item.entry.name.casefold(), item.kind, item.pk))


def _escape(text):
    escaped = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return "\\n".join(escaped.splitlines())


def _fold(line):
    """Break a line after 75 bytes, never inside a character (RFC 5545, 3.1)."""
    parts, current, limit = [], "", 75
    for character in line:
        if len((current + character).encode()) > limit:
            parts.append(current)
            current, limit = "", 74  # The space that marks a continuation counts too.
        current += character
    return "\r\n ".join([*parts, current])


def render_ical(inventory, items):
    """The feed as text/calendar. It is opened without signing in, so it has no names of members and no notes."""
    stamp = timezone.now().astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//openinvento//loans//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(inventory.name)}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]
    for item in items:
        name = f"{item.entry.name} × {item.quantity}" if item.quantity > 1 else item.entry.name
        state = "reserved" if item.kind == RESERVATION else "returned" if item.returned else "overdue" if item.overdue else "lent out"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{item.kind}-{item.pk}-{inventory.pk}@openinvento",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{item.start:%Y%m%d}",
            # The end of an event of whole days is the day after its last one.
            f"DTEND;VALUE=DATE:{item.last_day + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(f'{name} ({state})')}",
            f"STATUS:{'TENTATIVE' if item.kind == RESERVATION else 'CONFIRMED'}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "".join(f"{_fold(line)}\r\n" for line in lines)

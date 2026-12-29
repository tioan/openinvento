"""Reminds members of their reservations and loans, as a daily job."""

import logging
import os
from datetime import datetime, time, timedelta

from django.utils.text import Truncator

from account_auth.models import InstanceSettings
from account_auth.roles import user_may
from account_auth.services import notify_users
from inventory.days import UNKNOWN_DAY_TOLERANCE, today

from .availability import due_day
from .models import Loan, LoanSettings, ReminderDays, Reservation

logger = logging.getLogger(__name__)

# The title of a notification holds 160 characters, the name of an entry can be longer.
MAX_NAME = 100

# The loans page with the list a notification is about, named as in the frontend (LISTS in LoansPage.tsx).
# The loans of the member are where the page starts. A list with nothing in it is not offered: the page then
# shows the start.
OWN_LOANS = "/app/loans"
OWN_REQUESTS = "/app/loans?view=own-requests"
REQUESTS = "/app/loans?view=requests"
RESERVATIONS = "/app/loans?view=reservations"


def reminder_time():
    """The time of day from LOAN_REMINDER_TIME, server time. Midnight if it is missing or wrong.

    Every process reads it when it starts, so an error here would stop more than the reminders.
    """
    value = os.environ.get("LOAN_REMINDER_TIME") or "00:00"
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError:
        logger.error("LOAN_REMINDER_TIME must use 24-hour HH:MM format, not %r. Reminders are sent at 00:00.", value)
        return time(0, 0)


def send_reminders():
    """Remind of what starts or is due in the next days, and tell once that a loan is overdue.

    It covers every day up to the one that the inventory chose, so days on which the scheduler was off are
    caught up. The source key names the day: running it again adds nothing, a new due date reminds again.
    """
    if "loans" not in InstanceSettings.get_solo().enabled_modules:
        return
    days = dict(LoanSettings.objects.values_list("inventory", "reminder_days"))
    # Every inventory has its own today, one of these days.
    earliest, latest = today() - UNKNOWN_DAY_TOLERANCE, today() + UNKNOWN_DAY_TOLERANCE
    last = latest + timedelta(days=max(ReminderDays.values))

    reservations = Reservation.objects.open().filter(starts_on__range=(earliest, last))
    _notify("reservation_start", "Reservation starts on {day}: {name}", [
        (item, item.starts_on) for item in _of_members(reservations, "reserved_by")
        if item.starts_on >= today(item.entry.inventory) and _remind(days, item, item.starts_on)
    ], "reserved_by", RESERVATIONS)

    loans = [
        (item, due_day(item)) for item in _of_members(
            Loan.objects.filter(returned_at__isnull=True, due_at__date__lte=last), "lent_by",
        )
    ]
    loans = [(item, day) for item, day in loans if _remind(days, item, day)]
    due = [(item, day) for item, day in loans if day >= today(item.entry.inventory)]
    _notify("loan_due", "Loan due on {day}: {name}", due, "lent_by", OWN_LOANS)
    overdue = [(item, day) for item, day in loans if day < today(item.entry.inventory)]
    _notify("loan_overdue", "Loan overdue since {day}: {name}", overdue, "lent_by", OWN_LOANS)


def _of_members(queryset, field):
    """Without those whose member has left the inventory or can't sign in any more."""
    return queryset.filter(
        user_may("read", user=field, inventory="entry__inventory"), **{f"{field}__is_active": True},
    ).select_related("entry__inventory", "kit_loan", field).order_by("entry__name", "pk")


def _remind(days, item, day):
    ahead = days.get(item.entry.inventory_id, ReminderDays.ONE)
    return ahead != ReminderDays.OFF and day <= today(item.entry.inventory) + timedelta(days=ahead)


def _notify(kind, title, rows, user_field, link):
    """One notification per reservation or loan. The items of a kit with the same day share one."""
    groups = {}
    for item, day in rows:
        source = ("kit", item.kit_loan_id) if item.kit_loan_id else ("item", item.pk)
        groups.setdefault((getattr(item, user_field), source, day), []).append(item)
    for (user, (source, pk), day), items in groups.items():
        inventory = items[0].entry.inventory
        name = items[0].kit_loan.name if source == "kit" else items[0].entry.name
        notify_users(
            [user],
            kind=kind,
            title=title.format(day=day.isoformat(), name=Truncator(name).chars(MAX_NAME)),
            message=f"{inventory.name}: {', '.join(with_quantity(item) for item in items)}",
            link=link,
            metadata={"inventory_name": inventory.name, "inventory_uuid": str(inventory.pk), "date": day.isoformat()},
            source_key=f"{kind}:{source}:{pk}:{day.isoformat()}",
            inventory=inventory,
            # A kit has several entries.
            entry=items[0].entry if source == "item" else None,
        )


def with_quantity(item):
    return f"{item.entry.name} × {item.quantity}" if item.quantity > 1 else item.entry.name

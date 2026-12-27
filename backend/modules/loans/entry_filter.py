from django.db.models import F

from inventory.days import today_of
from modules.entry_filters import EntryFilter

from .models import KitItem, Loan, Reservation


def _find(user, inventories, value):
    loans = Loan.objects.filter(entry__inventory__in=inventories, returned_at=None)
    if value == "overdue":
        # Until when something is lent out is only shown to the person who lent it.
        # Overdue from the day after the due date, see availability.due_day().
        loans = loans.filter(lent_by=user, due_at__date__lt=today_of("entry__inventory"))
    return set(loans.values_list("entry", flat=True))


loan_filter = EntryFilter(
    name="loan",
    choices=lambda user, inventories: [("lent", "On loan"), ("overdue", "Overdue (lent by you)")],
    find=_find,
)


def _find_reserved(user, inventories, value):
    reservations = Reservation.objects.open().filter(
        entry__inventory__in=inventories, ends_on__gte=today_of("entry__inventory"),
    )
    return set(reservations.values_list("entry", flat=True))


# Every member of the inventory sees its reservations and kits.
reservation_filter = EntryFilter(
    name="reservation", choices=lambda user, inventories: [("reserved", "Reserved")], find=_find_reserved,
)


def _find_in_kit(user, inventories, value):
    # An entry that was moved to another inventory dropped out of the kit.
    items = KitItem.objects.filter(entry__inventory__in=inventories, kit__inventory=F("entry__inventory"))
    return set(items.values_list("entry", flat=True))


kit_filter = EntryFilter(name="kit", choices=lambda user, inventories: [("any", "In a kit")], find=_find_in_kit)

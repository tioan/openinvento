from django.utils import timezone

from modules.entry_filters import EntryFilter

from .models import Loan


def _find(user, inventories, value):
    loans = Loan.objects.filter(entry__inventory__in=inventories, returned_at=None)
    if value == "overdue":
        # Until when something is lent out is only shown to the person who lent it.
        loans = loans.filter(lent_by=user, due_at__lt=timezone.now())
    return set(loans.values_list("entry", flat=True))


loan_filter = EntryFilter(
    name="loan",
    choices=lambda user, inventories: [("lent", "On loan"), ("overdue", "Overdue (lent by you)")],
    find=_find,
)

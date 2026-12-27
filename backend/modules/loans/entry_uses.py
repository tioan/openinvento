"""Answers modules/entry_uses.py: what is lent out, reserved or came back with a problem."""

from inventory.days import UNKNOWN_DAY_TOLERANCE, today_of
from modules.entry_uses import EntryUse

from .models import Loan, LoanCheck, Reservation


def uses(entry_ids):
    lent = Loan.objects.filter(entry__in=entry_ids, returned_at__isnull=True)
    reserved = Reservation.objects.open().filter(
        entry__in=entry_ids, ends_on__gte=today_of("entry__inventory", UNKNOWN_DAY_TOLERANCE),
    )
    # Also the ones that don't block lending: LoanViewSet doesn't delete a loan with one of those either.
    problems = LoanCheck.objects.open_problems().filter(loan__entry__in=entry_ids)
    return {
        EntryUse.LENT: set(lent.values_list("entry", flat=True)),
        EntryUse.RESERVED: set(reserved.values_list("entry", flat=True)),
        EntryUse.PROBLEM: set(problems.values_list("loan__entry", flat=True)),
    }

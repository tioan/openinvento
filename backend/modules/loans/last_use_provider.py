from django.db.models import Count, Max, Q
from django.utils import timezone

from .models import Loan


def last_loans(entries):
    """{entry_id: when it was last lent out or came back, or now while something is out}. With one query."""
    now = timezone.now()
    loans = Loan.objects.filter(entry__in=entries).order_by().values_list("entry").annotate(
        out=Count("pk", filter=Q(returned_at=None)), lent=Max("lent_at"), returned=Max("returned_at"),
    )
    return {pk: now if out else max(lent, returned) for pk, out, lent, returned in loans}

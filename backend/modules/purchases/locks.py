from contextlib import contextmanager

from django.db import transaction
from django.db.models import F

from .models import PurchaseSettings


@contextmanager
def locked(inventory_id):
    """No other request changes purchases of this inventory in between.

    The update changes nothing, it takes the write lock before the first read. SQLite locks the database,
    PostgreSQL the row.
    """
    with transaction.atomic():
        PurchaseSettings.objects.filter(pk=inventory_id).update(currency=F("currency"))
        yield

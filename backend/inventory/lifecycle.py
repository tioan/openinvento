"""Which entries are there: active and broken ones, archived ones, and those in the trash.

An entry is archived if its status says that it has left the inventory. It is in the trash if it was deleted and can
still be restored. The trash doesn't depend on the status: something sold can be in it, and comes back as sold. What is
active is never inside something archived or in the trash.

``InventoryEntry.objects`` leaves out both, so whoever doesn't think of them shows too little rather than something that
was sold or deleted. ``InventoryEntry.with_archived`` and ``InventoryEntry.everything`` have them, and every place that
uses one of the two is on the list in tests_hidden_entries.py with its reason.

A manager doesn't filter joins. A query that starts at another table, for example at loans, needs ``visible("entry__")``.
"""

from django.db import models
from django.db.models import Q


class EntryStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    BROKEN = "broken", "Broken"
    LOST = "lost", "Lost"
    SOLD = "sold", "Sold"
    GIVEN_AWAY = "given_away", "Given away"
    DISPOSED = "disposed", "Disposed"


PRESENT_STATUSES = (EntryStatus.ACTIVE, EntryStatus.BROKEN)
ARCHIVED_STATUSES = tuple(status for status in EntryStatus if status not in PRESENT_STATUSES)


def not_deleted(prefix=""):
    """The condition for entries that aren't in the trash, archived ones included."""
    return Q(**{f"{prefix}trashed_at__isnull": True})


def visible(prefix=""):
    """The condition for entries that are neither archived nor in the trash, for a query through a relation.

    The prefix is the way to the entry, for example "entry__" or "loan__entry__". If that way leads to several entries,
    the condition has to be in the same filter() as the others about them. Rows without an entry don't match.
    """
    return not_deleted(prefix) & Q(**{f"{prefix}status__in": PRESENT_STATUSES})


# A class for each, because Django makes the managers of relations (entry.children) from the class, without arguments.
class PresentEntries(models.Manager):
    """Active and broken entries."""

    def get_queryset(self):
        return super().get_queryset().filter(visible())


class EntriesWithArchived(models.Manager):
    """All entries that aren't in the trash."""

    def get_queryset(self):
        return super().get_queryset().filter(not_deleted())


class AllEntries(models.Manager):
    """Also those in the trash."""

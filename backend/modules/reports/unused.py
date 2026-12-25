"""When articles were last used, as far as anybody can tell.

That is the newest of: created, changed, moved, quantity changed, and what modules know, like a loan. Tags don't count,
because tagging what this report has found would empty it. The history of entries tells what a change was, but it can be
off, limited to some years, or younger than the entry. So ``updated_at`` counts unless the history says that it was only
about tags.
"""

import calendar
from datetime import timedelta

from django.db.models import Max

from inventory.models import EntryHistory, InventoryEntry
from modules.last_use import last_uses

MONTHS = (3, 6, 12, 24)
# The history is written right after the change. With many entries at once, that takes a moment.
_SAME_CHANGE = timedelta(seconds=15)


def months_before(moment, months):
    year, month = divmod(moment.year * 12 + moment.month - 1 - months, 12)
    return moment.replace(year=year, month=month + 1, day=min(moment.day, calendar.monthrange(year, month + 1)[1]))


def unused_since(inventory, limit):
    """{id: when it was last used} for the articles that nobody has used since ``limit``."""
    articles = InventoryEntry.objects.filter(inventory=inventory, type="article", created_at__lt=limit)
    history = EntryHistory.objects.filter(inventory=inventory, entry_type="article").order_by()
    changed = dict(
        history.exclude(changes__has_key="tags").values_list("entry_uuid").annotate(last=Max("created_at"))
    )
    tagged = {}
    for pk, changes, moment in history.filter(changes__has_key="tags").values_list("entry_uuid", "changes", "created_at"):
        found = tagged if len(changes) == 1 else changed
        found[pk] = max(moment, found.get(pk, moment))
    used = last_uses(articles)

    result = {}
    for pk, created, updated in articles.order_by().values_list("pk", "created_at", "updated_at"):
        only_tags = pk in tagged and abs(tagged[pk] - updated) < _SAME_CHANGE
        moments = (created, None if only_tags else updated, changed.get(pk), used.get(pk))
        last = max(moment for moment in moments if moment is not None)
        if last < limit:
            result[pk] = last
    return result

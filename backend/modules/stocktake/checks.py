"""When something was last checked: for the card on the page of an entry, the search filter and the reminders.

An entry counts as checked when somebody found it. For a place it means that a stocktake of all that is in it was finished.
Only stocktakes of the inventory that the entry is in now count. Who sees it there may not see the one it was in before.
"""

from collections import defaultdict
from datetime import timedelta

from django.db.models import F, Max
from django.utils import timezone

from inventory.lifecycle import not_deleted
from inventory.models import InventoryEntry
from modules.entry_filters import EntryFilter

from .models import CHECKED_TYPES, Line, Stocktake


def _own_lines(**wanted):
    return Line.objects.filter(not_deleted("entry__"), stocktake__inventory=F("entry__inventory"), **wanted)


# region One entry

def last_found(entry):
    """The line with which an entry was found last, or None."""
    lines = _own_lines(entry=entry, found_at__isnull=False).select_related("stocktake", "found_by")
    return lines.order_by("-found_at").first()


def last_missing(entry, since=None):
    """The line of the last finished stocktake that didn't find an entry, or None if it was checked after that."""
    lines = _own_lines(entry=entry, outcome__in=(Line.Outcome.MISSING, Line.Outcome.LOST)).select_related("stocktake")
    line = lines.order_by("-stocktake__finished_at").first()
    return line if line and (since is None or line.stocktake.finished_at > since) else None


class PlaceChecks:
    """The stocktakes of one inventory, to tell which of them checked everything in a place."""

    def __init__(self, inventory_id, tree):
        self.tree = tree
        self.children = defaultdict(list)
        for entry in tree.entries.values():
            self.children[entry.parent_id].append(entry)
        # None is the whole inventory. The newest one of each place, and the running ones.
        self.finished, self.running = {}, {}
        for stocktake in Stocktake.objects.filter(inventory=inventory_id).select_related("finished_by").order_by("started_at"):
            if stocktake.scope == Stocktake.Scope.PLACE and stocktake.place_id is None:
                continue
            if stocktake.finished_at is None:
                self.running[stocktake.place_id] = stocktake
                continue
            newest = self.finished.get(stocktake.place_id)
            if newest is None or newest.finished_at < stocktake.finished_at:
                self.finished[stocktake.place_id] = stocktake

    def _including(self, stocktakes, entry_id):
        places = (None, entry_id, *(entry.pk for entry in self.tree.around(entry_id)))
        return [stocktakes[place] for place in places if place in stocktakes]

    def running_for(self, entry_id):
        """A running stocktake that the entry belongs to, or None."""
        return next(iter(self._including(self.running, entry_id)), None)

    def has_content(self, entry_id):
        """Whether there is something in a place that a stocktake would look for."""
        return any(is_expected(child) or self.has_content(child.pk) for child in self.children[entry_id])

    def last(self, entry_id):
        """The last finished stocktake of everything in a place, or None.

        If a place only consists of areas and shelves that were checked one by one, it is the oldest of theirs.
        """
        found = self._including(self.finished, entry_id)
        parts = [child for child in self.children[entry_id] if is_expected(child) or self.has_content(child.pk)]
        if parts and all(part.type not in CHECKED_TYPES for part in parts):
            of_parts = [self.last(part.pk) for part in parts]
            if all(of_parts):
                found.append(min(of_parts, key=lambda stocktake: stocktake.finished_at))
        return max(found, key=lambda stocktake: stocktake.finished_at, default=None)


def is_expected(entry):
    return entry.is_present and (entry.type == "box" or (entry.type == "article" and entry.quantity > 0))

# endregion One entry


# region Search

_NOT_FOR = {"months_3": 91, "months_6": 182, "year_1": 365}


def _find(user, inventories, value):
    found = dict(
        _own_lines(entry__inventory__in=inventories, found_at__isnull=False).values_list("entry").annotate(Max("found_at")),
    )
    if value == "missing":
        missing = _own_lines(entry__inventory__in=inventories, outcome__in=(Line.Outcome.MISSING, Line.Outcome.LOST))
        last = missing.values_list("entry").annotate(Max("stocktake__finished_at"))
        return {entry for entry, at in last if entry not in found or found[entry] < at}
    # A stocktake of the box itself has looked into it.
    boxes = Stocktake.objects.filter(place__inventory__in=inventories, inventory=F("place__inventory"), place__type="box")
    for box, at in boxes.filter(finished_at__isnull=False).values_list("place", "finished_at"):
        found[box] = max(at, found.get(box, at))
    if value in _NOT_FOR:
        since = timezone.now() - timedelta(days=_NOT_FOR[value])
        found = {entry for entry, at in found.items() if at >= since}
    entries = InventoryEntry.with_archived.filter(inventory__in=inventories, type__in=CHECKED_TYPES)
    return {
        pk for pk, type_, quantity in entries.values_list("pk", "type", "quantity")
        if pk not in found and (type_ == "box" or quantity > 0)
    }


# Every member of an inventory sees its stocktakes.
check_filter = EntryFilter(
    name="stocktake",
    choices=lambda user, inventories: [
        ("never", "Never checked"), ("months_3", "Not checked for 3 months"), ("months_6", "Not checked for 6 months"),
        ("year_1", "Not checked for a year"), ("missing", "Missing in the last stocktake"),
    ],
    find=_find,
)

# endregion Search

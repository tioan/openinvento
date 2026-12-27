"""The trash: restoring what was deleted, and removing it for good, by hand or once its time is over.

delete_entries() (deleting.py) only sets three columns, so everything that belongs to an entry is still there. What was
deleted together has the same ``trash_root`` and comes back together. Something that was in the trash before its place was
deleted keeps its own row there and its own time.

An older version of OpenInvento doesn't know these columns. After going back to one and forward again, an entry in the
trash can have been changed, or something new can be in it. The first stays in the trash until somebody decides, the
second moves to the nearest place that is there (``free_from_hidden()``).
"""

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from account_auth.models import InstanceSettings
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .bulk import fits_in, nearest_shown_place, parents_of_all, places_above, refusal
from .deleting import locked_with_contents, uses_by_name
from .entry_events import entry_batch, publish_entries_restored, track_many
from .lifecycle import ARCHIVED_STATUSES, visible
from .models import Inventory, InventoryEntry

logger = logging.getLogger(__name__)

_CLEARED = {"trashed_at": None, "trashed_by": None, "trash_root": None}
# If the job didn't run for longer than this, the database may be a restored backup, and somebody should look first.
_PAUSE = timedelta(days=2)
# The job runs at midnight and whenever the server starts. Less than a day, because of daylight saving time.
_DAY = timedelta(hours=20)


@dataclass
class Deleted:
    """What was deleted together, by its outermost entry."""

    root: object
    trashed_at: object
    # The IDs of all entries that come back together, the root included.
    members: set = field(default_factory=set)
    # The IDs of everything that is removed with it, also what was deleted earlier on its own.
    inside: set = field(default_factory=set)
    # Something of it was changed after it was deleted, or something in it isn't in the trash.
    in_use_again: bool = False


def deleted_in(inventory_id):
    """{ID of the outermost entry: Deleted} of an inventory, with two queries for any number of entries."""
    fields = ("pk", "parent", "trash_root", "trashed_at", "updated_at")
    rows = {
        row[0]: row[1:]
        for row in InventoryEntry.everything.filter(inventory=inventory_id, trashed_at__isnull=False).order_by().values_list(*fields)
    }
    if not rows:
        return {}
    parents = parents_of_all(inventory_id)
    children = defaultdict(list)
    for pk, parent in parents.items():
        children[parent].append(pk)
    found = {}
    for pk, (_parent, root, trashed_at, _updated_at) in rows.items():
        # The outermost one can be missing after an older version.
        root = root if root in rows and rows[root][1] == root else pk
        found.setdefault(root, Deleted(root, rows[root][2] if root in rows else trashed_at)).members.add(pk)
    for deleted in found.values():
        waiting = list(deleted.members)
        while waiting:
            pk = waiting.pop()
            if pk not in rows:
                # Moves out before anything is removed, see free_from_hidden().
                deleted.in_use_again = True
            elif pk not in deleted.inside:
                deleted.inside.add(pk)
                waiting.extend(children[pk])
                deleted.in_use_again |= rows[pk][3] > rows[pk][2]
    return found


def _chosen(entries):
    """The groups that these entries, {ID: entry} of one inventory, belong to."""
    everything = deleted_in(next(iter(entries.values())).inventory_id)
    chosen = {root: deleted for root, deleted in everything.items() if not deleted.members.isdisjoint(entries)}
    missing = entries.keys() - {pk for deleted in chosen.values() for pk in deleted.members}
    if missing:
        raise api_error(ApiError.INACCESSIBLE_ITEMS, params={"uuids": sorted(map(str, missing))})
    return chosen


# region Restoring

def restore(entries, parent=None):
    """Bring entries, {ID: entry} of one inventory, back with everything that was deleted together with them.

    Each goes to its old place. If that is hidden, it goes to the nearest one above that is there, or to ``parent`` if it
    can't be in that one. Returns {"restored", "moved"}.
    """
    inventory_id = next(iter(entries.values())).inventory_id
    place = None
    if parent is not None:
        place = InventoryEntry.objects.filter(pk=parent, inventory=inventory_id).first()
        if place is None:
            raise invalid_parameter("parent")
    with locked_with_contents(entries):
        restored = {pk for deleted in _chosen(entries).values() for pk in deleted.members}
        moves = _places_for(restored, parents_of_all(inventory_id), place)
        moved = [pk for some in moves.values() for pk in some]
        with entry_batch():
            InventoryEntry.everything.filter(pk__in=restored).update(**_CLEARED)
            publish_entries_restored(list(restored))
            _move(moves)
    return {"restored": len(restored), "moved": len(moved)}


def _move(moves):
    with track_many([pk for some in moves.values() for pk in some]):
        for target, some in moves.items():
            InventoryEntry.everything.filter(pk__in=some).update(parent=target, updated_at=timezone.now())


def _places_for(restored, parents, place):
    """{ID of the new place or None: IDs} for all that can't be where they were."""
    above = {pk: list(places_above(pk, parents)) for pk in restored}
    entries = InventoryEntry.everything.in_bulk(restored.union(*above.values()))

    def there(pk, for_archived=False):
        entry = entries[pk]
        return (entry.trashed_at is None or pk in restored) and (for_archived or not entry.archived)

    moves, refused = defaultdict(list), []
    for pk in restored:
        entry, old = entries[pk], parents[pk]
        if old is not None and there(old, for_archived=entry.archived):
            continue
        target = next((other for other in above[pk] if there(other)), None)
        if not fits_in(entry.type, entries.get(target)):
            if place is None or not fits_in(entry.type, place):
                refused.append(entry)
                continue
            target = place.pk
        if target != old:
            moves[target].append(pk)
    if refused:
        raise refusal(ApiError.ENTRIES_NEED_PLACE, refused)
    return moves


def free_from_hidden(inventory_id=None):
    """Move what is in something hidden, although it isn't hidden itself, to the nearest place that is there.

    Only an older version puts something there. If it can't be in that place, the places it is in come back instead.
    """
    entries = InventoryEntry.with_archived.select_related("parent")
    if inventory_id is not None:
        entries = entries.filter(inventory=inventory_id)
    lost = list(entries.filter(parent__trashed_at__isnull=False))
    lost += entries.filter(visible(), parent__trashed_at__isnull=True, parent__status__in=ARCHIVED_STATUSES)
    for entry in lost:
        target = nearest_shown_place(entry)
        with transaction.atomic():
            if fits_in(entry.type, target):
                _move({target and target.pk: [entry.pk]})
                continue
            above, place = [], entry.parent
            while place is not None and place.trashed_at is not None:
                above.append(place.pk)
                place = place.parent
            if above:
                InventoryEntry.everything.filter(pk__in=above).update(**_CLEARED)
                publish_entries_restored(above)

# endregion Restoring


# region Removing for good

def check_removal(entries):
    """What remove() would do, for the dialog that asks first."""
    inside = {pk for deleted in _chosen(entries).values() for pk in deleted.inside}
    return {"count": len(inside), "uses": uses_by_name(inside)}


def remove(entries, expected_count):
    """Remove entries, {ID: entry} of one inventory, for good, with everything in them.

    ``expected_count`` is the count that check_removal() gave, so that nothing goes that nobody was asked about.
    """
    with locked_with_contents(entries), entry_batch():
        free_from_hidden(next(iter(entries.values())).inventory_id)
        return {"removed": _remove(_chosen(entries).values(), expected_count)}


def _remove(some, expected_count=None):
    inside = {pk for deleted in some for pk in deleted.inside}
    if expected_count is not None and len(inside) != expected_count:
        raise api_error(ApiError.ENTRIES_CHANGED_MEANWHILE, params={"count": len(inside)})
    # A queryset, so that all of them publish it (see entry_events.publish_entry_deleted).
    InventoryEntry.everything.filter(pk__in=inside).delete()
    return len(inside)


def overdue(found, days, now=None):
    """Those of deleted_in() whose time is over after this many days."""
    until = (now or timezone.now()) - timedelta(days=days)
    return [deleted for deleted in found.values() if deleted.trashed_at <= until and not deleted.in_use_again]


def remove_overdue():
    """Daily job. It also runs whenever the server starts, but removes something only once a day.

    After a longer pause, for example with a restored backup, it removes nothing for almost a day at least.
    """
    free_from_hidden()
    now, settings = timezone.now(), InstanceSettings.get_solo()
    last = settings.trash_checked_at
    if last is not None and now - last < _DAY:
        # Keeps the time, so that restarting the server again and again doesn't put it off for ever.
        return
    settings.trash_checked_at = now
    settings.save(update_fields=["trash_checked_at"])
    if last is None or now - last > _PAUSE:
        return
    inventories = Inventory.objects.filter(
        pk__in=InventoryEntry.everything.filter(trashed_at__isnull=False).order_by().values("inventory"),
    )
    for inventory in inventories:
        # One transaction for each, so that nobody else waits long, and one that fails doesn't stop the others.
        for deleted in overdue(deleted_in(inventory.pk), inventory.trash_days, now):
            try:
                _remove_overdue(inventory, deleted.root, now)
            except Exception:
                logger.exception("An entry could not be removed from the trash: %s", deleted.root)


def _remove_overdue(inventory, root, now):
    with locked_with_contents([root]), entry_batch():
        # Again behind the lock: somebody can have restored it.
        found = {pk: deleted for pk, deleted in deleted_in(inventory.pk).items() if pk == root}
        _remove(overdue(found, inventory.trash_days, now))

# endregion Removing for good

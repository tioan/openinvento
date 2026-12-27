"""Starting a stocktake, ticking off, and finishing. Every change of a stocktake goes through running()."""

from contextlib import contextmanager
from itertools import chain

from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.utils import timezone

from inventory.models import Inventory
from inventory.present import require_present
from modules.availability import Availability, get_availability
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .checks import is_expected
from .models import CHECKED_TYPES, Line, Stocktake
from .tree import Tree

# The state of a line that nobody has found yet, as long as the stocktake is running.
OPEN = "open"


@contextmanager
def running(stocktake):
    """Change a stocktake without another request in between. One that is finished isn't changed any more.

    The update takes the write lock before the first read.
    """
    now = timezone.now()
    with transaction.atomic():
        if not Stocktake.objects.filter(pk=stocktake.pk, finished_at=None).update(updated_at=now):
            if Stocktake.objects.filter(pk=stocktake.pk).exists():
                raise api_error(ApiError.STOCKTAKE_FINISHED)
            raise Http404
        # The place could have been deleted since the stocktake was loaded.
        stocktake.refresh_from_db()
        yield now


# region Start

def _overlapping(inventory, place, tree):
    """The running stocktakes that check the same place, a part of it, or something that it is part of."""
    found = Stocktake.objects.filter(inventory=inventory, finished_at=None)
    if place is None:
        return list(found)
    return [
        other for other in found
        if other.scope == Stocktake.Scope.INVENTORY
        or (other.place_id and (
            other.place_id == place.pk or tree.is_in(other.place_id, place.pk) or tree.is_in(place.pk, other.place_id)
        ))
    ]


def start(inventory, place_id, name, user, anyway=False):
    """Start a stocktake of a place, or of the whole inventory without one, and write down what should be there."""
    with transaction.atomic():
        # Changes nothing, but two people who start at the same time do it one after the other.
        Inventory.objects.filter(pk=inventory.pk).update(updated_at=F("updated_at"))
        tree = Tree(inventory.pk)
        place = tree.get(place_id) if place_id else None
        if place_id and (place is None or place.type == "article"):
            raise invalid_parameter("place")
        if place:
            require_present(place)
        overlapping = [] if anyway else _overlapping(inventory, place, tree)
        if overlapping:
            raise api_error(ApiError.STOCKTAKE_OVERLAPS, params={
                "stocktakes": [{"uuid": str(other.pk), "name": other.name} for other in overlapping],
            })
        now = timezone.now()
        stocktake = Stocktake.objects.create(
            inventory=inventory, place=place, place_name=place.name if place else "",
            scope=Stocktake.Scope.PLACE if place else Stocktake.Scope.INVENTORY,
            name=name or (place or inventory).name[:100], started_by=user, started_at=now, updated_at=now,
        )
        Line.objects.bulk_create((
            new_line(stocktake, entry, tree, now, expected=True)
            for entry in tree.inside(place and place.pk)
            # Nobody can find an article without any stock.
            if is_expected(entry)
        ), batch_size=500)
        return stocktake


def new_line(stocktake, entry, tree, now, expected):
    """A line that isn't stored yet."""
    return Line(
        stocktake=stocktake, entry_id=entry.pk, entry_uuid=entry.pk, name=entry.name, type=entry.type,
        identifier=entry.identifier, expected=expected, expected_in=entry.parent_id, expected_path=tree.path(entry.pk),
        updated_at=now,
    )

# endregion Start


# region How it is now

def states(stocktake, lines, tree):
    """What is known now about each line that nobody has found, by its ID: open, or why it can't be there."""
    result, possible = {}, {}
    moved = _moved_by_stocktake(lines, tree)
    for line in lines:
        if line.found_at is not None:
            continue
        entry = tree.get(line.entry_id)
        around = tree.around(line.entry_id) if entry else []
        if line.lost_at is not None:
            result[line.pk] = Line.Outcome.LOST.value
        elif line.entry_id is None or line.entry_id in tree.trashed:
            result[line.pk] = Line.Outcome.DELETED.value
        elif entry is None or (
            stocktake.scope == Stocktake.Scope.PLACE
            and not any(one.pk == stocktake.place_id for one in around)
            and not any(one.pk in moved for one in (entry, *around))
        ):
            result[line.pk] = Line.Outcome.MOVED_AWAY.value
        else:
            possible[line.pk] = [entry, *around]
    # What is in a box that is lent out isn't there either.
    entries = {entry.pk: entry for entry in chain.from_iterable(possible.values())}
    availability = get_availability(entries.values())
    for pk, (entry, *around) in possible.items():
        if any(availability.get(one.pk) == Availability.LENT_OUT for one in (entry, *around)):
            result[pk] = Line.Outcome.LENT_OUT.value
        elif entry.type == "article" and entry.quantity <= 0:
            result[pk] = Line.Outcome.OUT_OF_STOCK.value
        else:
            result[pk] = OPEN
    return result


def _moved_by_stocktake(lines, tree):
    """The entries that are still where the stocktake moved them. They stay part of it, wherever that is."""
    moved = ((line, tree.get(line.entry_id)) for line in lines if line.moved_at is not None)
    return {entry.pk for line, entry in moved if entry is not None and entry.parent_id == line.moved_to}


def is_elsewhere(entry_id, seen_in, tree):
    """Whether an entry doesn't belong to the place where it was seen, at any level."""
    return bool(
        seen_in and entry_id != seen_in and tree.get(entry_id) and tree.get(seen_in) and not tree.is_in(entry_id, seen_in)
    )

# endregion How it is now


# region Ticking off

def mark_found(stocktake, entry_ids, seen_in, how, user):
    """Tick entries off. Returns [(line, whether somebody has found it before)] and the tree.

    Something that isn't on the list gets a line of its own, except for the place of the stocktake: only what is in it is
    checked. What was found already stays as it is. Of several entries, those that aren't there any more are left out.
    """
    with running(stocktake) as now:
        tree = Tree(stocktake.inventory_id)
        place = tree.get(seen_in) if seen_in else None
        if seen_in and (place is None or place.type == "article"):
            raise invalid_parameter("seen_in")
        entries = [tree.get(pk) for pk in dict.fromkeys(entry_ids)]
        entries = [
            entry for entry in entries
            if entry is not None and entry.type in CHECKED_TYPES and entry.pk != stocktake.place_id
        ]
        if not entries:
            raise api_error(ApiError.STOCKTAKE_ENTRY_NOT_FOUND)
        lines = {line.entry_uuid: line for line in stocktake.lines.select_related(*Line.PEOPLE)}
        results, new, changed = [], [], []
        for entry in entries:
            line = lines.get(entry.pk)
            before = line is not None and line.found_at is not None
            if line is None:
                line = new_line(stocktake, entry, tree, now, expected=False)
                new.append(line)
            elif not before:
                changed.append(line)
            if not before:
                line.found_at, line.found_by, line.found_how, line.updated_at = now, user, how, now
                line.seen_in, line.seen_in_name = (place.pk, place.name) if place else (None, "")
            results.append((line, before))
        Line.objects.bulk_create(new, batch_size=500)
        Line.objects.bulk_update(
            changed, ("found_at", "found_by", "found_how", "seen_in", "seen_in_name", "updated_at"), batch_size=200,
        )
    return results, tree


def mark_not_found(stocktake, entry_id):
    """Take a tick back. An entry that wasn't on the list leaves it again, then there is no line any more.

    What was moved or counted was seen, so that has to be undone before. Otherwise the result wouldn't tell of it. A
    move from before that, when it was missing, stays.
    """
    with running(stocktake) as now:
        line = stocktake.lines.filter(entry_uuid=entry_id).first()
        if line is None:
            raise api_error(ApiError.STOCKTAKE_ENTRY_NOT_FOUND)
        if line.counted is not None or (line.moved_at and line.found_at and line.moved_at >= line.found_at):
            raise api_error(ApiError.STOCKTAKE_UNDO_FIRST)
        if not line.expected:
            line.delete()
            return None
        line.found_at = line.found_by = line.seen_in = None
        line.found_how = line.seen_in_name = ""
        line.updated_at = now
        line.save()
        return line

# endregion Ticking off


def finish(stocktake, user):
    """Close the stocktake and write down how it ended for each line."""
    with running(stocktake) as now:
        lines = list(stocktake.lines.all())
        tree = Tree(stocktake.inventory_id)
        now_there = states(stocktake, lines, tree)
        for line in lines:
            state = now_there.get(line.pk, Line.Outcome.FOUND.value)
            line.outcome = Line.Outcome.MISSING.value if state == OPEN else state
            line.elsewhere = is_elsewhere(line.entry_id, line.seen_in, tree)
        Line.objects.bulk_update(lines, ("outcome", "elsewhere"), batch_size=200)
        stocktake.finished_at, stocktake.finished_by = now, user
        stocktake.save(update_fields=("finished_at", "finished_by"))

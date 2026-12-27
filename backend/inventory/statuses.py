"""Changing the status of entries: broken, lost, sold and so on, and back to active. All of them, or none.

A status that archives an entry hides it, so nothing that is still there may stay in it: its contents move up to where
it is, or get the same status. What was promised to somebody, a reservation or something held for a buyer, refuses it,
because a person has to cancel that. What is lent, or came back with an open problem, needs a confirmation.

Going back to active, an entry can be in something that is hidden by now. Then it moves to the nearest place above that
is still there, or to one that the request names.
"""

from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from modules.entry_uses import EntryUse, entry_uses
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .bulk import fits_in, parents_of_all, places_above, refusal
from .deleting import locked_with_contents, require_unused, uses_by_name, with_contents
from .entry_events import track_many
from .lifecycle import ARCHIVED_STATUSES, EntryStatus
from .models import InventoryEntry

MOVE_UP, ALONG = "move_up", "along"
CONTENTS_CHOICES = (MOVE_UP, ALONG)
# Somebody has to cancel these first. About the other uses the user is only asked.
PROMISES = (EntryUse.RESERVED, EntryUse.HELD)


def _state(entry):
    return entry.status, entry.status_on, entry.status_note


class _Change:
    """What a new status does to some entries, given as {ID: entry} of one inventory, and to what is in them."""

    def __init__(self, entries, status, contents):
        self.entries, self.archives = entries, status in ARCHIVED_STATUSES
        self._parents = parents_of_all(next(iter(entries.values())).inventory_id)
        contained = with_contents(entries)
        above = {place for pk in contained for place in places_above(pk, self._parents)}
        self._all = {**InventoryEntry.with_archived.in_bulk(contained | above), **entries}
        self.inside = self._inside(contained)
        self.along = self.inside if contents == ALONG else set()
        self.changing = entries.keys() | self.along
        self.leaving = {pk for pk in self.changing if self.archives and not self._all[pk].archived}

    def _inside(self, contained):
        """What is in a place that gets archived, or was archived together with a place that gets another status."""
        children = defaultdict(list)
        for pk in contained:
            children[self._parents[pk]].append(self._all[pk])
        found, waiting = set(), list(self.entries.values())
        while waiting:
            place = waiting.pop()
            for entry in children[place.pk]:
                belongs = _state(entry) == _state(place) if place.archived else self.archives and not entry.archived
                if belongs and entry.pk not in self.entries and entry.pk not in found:
                    found.add(entry.pk)
                    waiting.append(entry)
        return found

    def _shown(self, pk):
        """Whether an entry is shown after the change."""
        return not self.archives if pk in self.changing else pk in self._all and self._all[pk].is_present

    def moves(self, place=None):
        """({ID of the new place or None: IDs}, entries that can't be there) for all that would be in something hidden.

        Those that can't be there move to ``place``, if there is one and they fit in.
        """
        moving, refused = defaultdict(list), []
        staying = {pk for pk in self.inside - self.along if not self._all[pk].archived}
        for pk in (staying if self.archives else self.changing):
            entry, parent = self._all[pk], self._parents[pk]
            if parent is None or self._shown(parent):
                continue
            target = next((above for above in places_above(pk, self._parents) if self._shown(above)), None)
            if not fits_in(entry.type, self._all.get(target)):
                if place is None or not fits_in(entry.type, place):
                    refused.append(entry)
                    continue
                target = place.pk
            moving[target].append(pk)
        return moving, refused

    def different_from(self, state):
        return [pk for pk in self.changing if _state(self._all[pk]) != state]

    def selected_around(self, ids):
        """What has to leave the selection, so that these entries stay as they are."""
        around = {above for pk in ids for above in (pk, *places_above(pk, self._parents))}
        return [str(pk) for pk in self.entries if pk in around]


def check_status(entries, status, contents=MOVE_UP):
    """What change_status() would do, for the dialog that asks first.

    ``inside`` counts the contents that ``contents`` decides about, ``uses`` needs a confirmation, ``promises`` refuses it.
    """
    change = _Change(entries, status, contents)
    promises = uses_by_name(change.leaving, only=PROMISES)
    return {
        "inside": len(change.inside),
        "uses": {use: about for use, about in uses_by_name(change.leaving).items() if use not in promises},
        "promises": promises,
        "can_move_up": not change.archives or not _Change(entries, status, MOVE_UP).moves()[1],
        "need_place": [] if change.archives else [
            {"uuid": str(entry.pk), "name": entry.name, "type": entry.type} for entry in change.moves()[1]
        ],
    }


def change_status(entries, status, date=None, note="", contents=MOVE_UP, include_busy=False, parent=None):
    """Give entries, {ID: entry} of one inventory, a status. Returns {"changed", "unchanged", "along", "moved"}.

    ``parent`` is for entries that become active again and can't be where they were.
    """
    if date is not None and date > timezone.localdate() + timedelta(days=1):
        # One more day, because it can be tomorrow already where the user is.
        raise invalid_parameter("date")
    if status == EntryStatus.ACTIVE:
        date, note = None, ""
    place = None
    if parent is not None:
        inventory = next(iter(entries.values())).inventory_id
        place = InventoryEntry.objects.filter(pk=parent, inventory=inventory).first()
        if place is None:
            raise invalid_parameter("parent")
    with locked_with_contents(entries):
        change = _Change(entries, status, contents)
        promised = {pk for use, found in entry_uses(change.leaving).items() if use in PROMISES for pk in found}
        if promised:
            require_unused(promised, ApiError.ENTRIES_PROMISED, only=PROMISES, uuids=change.selected_around(promised))
        if not include_busy:
            require_unused(change.leaving, ApiError.ENTRIES_IN_USE_CANT_ARCHIVE)
        moves, refused = change.moves(place)
        if refused and change.archives:
            raise api_error(ApiError.CONTENTS_CANNOT_BE_KEPT)
        if refused:
            raise refusal(ApiError.ENTRIES_NEED_PLACE, refused)
        changed = change.different_from((status, date, note))
        moved = [pk for some in moves.values() for pk in some]
        with track_many([*changed, *moved]):
            now = timezone.now()
            for target, some in moves.items():
                InventoryEntry.with_archived.filter(pk__in=some).update(parent=target, updated_at=now)
            InventoryEntry.with_archived.filter(pk__in=changed).update(
                status=status, status_on=date, status_note=note, updated_at=now,
            )
    selected = sum(pk in entries for pk in changed)
    return {
        "changed": selected, "unchanged": len(entries) - selected, "along": len(changed) - selected, "moved": len(moved),
    }

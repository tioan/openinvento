from rest_framework import serializers

from inventory.pieces import MAX_PIECES_PER_REQUEST
from inventory.serializers import MoveSerializer
from modules.lent import lent_pieces

from .checking import OPEN, is_elsewhere, states
from .models import Line
from .tree import Tree


class StartSerializer(serializers.Serializer):
    inventory = serializers.UUIDField()
    # Without a place, the whole inventory is checked.
    place = serializers.UUIDField(allow_null=True, default=None)
    name = serializers.CharField(max_length=100, allow_blank=True, default="")
    # Also if another stocktake is running for the same place.
    anyway = serializers.BooleanField(default=False)


class RenameSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)


class FoundSerializer(serializers.Serializer):
    entries = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=10_000)
    seen_in = serializers.UUIDField(allow_null=True, default=None)
    how = serializers.ChoiceField(choices=Line.How.choices, default=Line.How.SCAN)


class EntrySerializer(serializers.Serializer):
    entry = serializers.UUIDField()


class MoveEntrySerializer(EntrySerializer, MoveSerializer):
    pass


class EntriesSerializer(serializers.Serializer):
    entries = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=500)


class MoveMissingSerializer(EntriesSerializer, MoveSerializer):
    pass


class CountSerializer(EntrySerializer):
    counted = serializers.IntegerField(min_value=0, max_value=1_000_000)
    previous = serializers.IntegerField(allow_null=True, default=None)
    expected = serializers.IntegerField(allow_null=True, default=None)
    gone = serializers.ListField(child=serializers.UUIDField(), max_length=MAX_PIECES_PER_REQUEST, default=list)


class PieceSerializer(EntrySerializer):
    piece = serializers.UUIDField()


def person(user):
    return {"uuid": str(user.uuid), "name": user.name or user.username} if user else None


def stocktake_data(stocktake, counts, can_finish, images):
    def shown(user):
        return user and {**person(user), "image": images.address(user.pk)}

    return {
        "uuid": str(stocktake.pk),
        "inventory": str(stocktake.inventory_id),
        "name": stocktake.name,
        "scope": stocktake.scope,
        # Empty for the whole inventory, and after the place was deleted.
        "place": str(stocktake.place_id) if stocktake.place and stocktake.place.trashed_at is None else None,
        "place_name": stocktake.place_name,
        "started_at": stocktake.started_at,
        "started_by": shown(stocktake.started_by),
        "finished_at": stocktake.finished_at,
        "finished_by": shown(stocktake.finished_by),
        # expected: how many are on the list since the start; found: how many of these are ticked off. Of the others, some
        # are missing or lost, and some can't be there.
        "counts": counts,
        # Whether this person may finish it, which can be for Admins only.
        "can_finish": can_finish,
    }


class Overview:
    """The lines of one stocktake, together with what is known about their entries now."""

    def __init__(self, stocktake):
        self.stocktake = stocktake
        self.lines = list(stocktake.lines.select_related(*Line.PEOPLE))
        self.tree = None if stocktake.finished_at else Tree(stocktake.inventory_id)
        self.states = {} if stocktake.finished_at else states(stocktake, self.lines, self.tree)

    def counts(self):
        expected = [line for line in self.lines if line.expected]
        return {
            "expected": len(expected),
            "found": sum(line.found_at is not None for line in expected),
            "unexpected": len(self.lines) - len(expected),
            "missing": sum(self.states.get(line.pk, line.outcome) in (OPEN, Line.Outcome.MISSING) for line in expected),
            "lost": sum(line.found_at is None and line.lost_at is not None for line in expected),
        }

    def data(self, lines):
        return lines_data(lines, self.tree, self.states)


def lines_data(lines, tree=None, line_states=None):
    """Lines for the page. With a tree the stocktake is running, and the answer says how it is now."""
    entries = [tree.get(line.entry_id) for line in lines] if tree else [None] * len(lines)
    lent = lent_pieces([entry.pk for entry in entries if entry is not None and entry.type == "article"])
    return [_line_data(line, tree, entry, (line_states or {}).get(line.pk), lent) for line, entry in zip(lines, entries, strict=True)]


def _now(entry, tree, lent):
    """Where an entry is now and, for an article, how many pieces of it should be here."""
    data = {"parent": str(entry.parent_id) if entry.parent_id else None, "path": tree.path(entry.pk)}
    if entry.type == "article":
        lent = lent.get(entry.pk, 0)
        here = max(entry.quantity - lent, 0)
        # Nobody is asked for the number of something that is there once, unless its stock is tracked. No stock at all
        # can't be right for something that was seen.
        ask = here > 1 or entry.stock_tracking or entry.quantity <= 0
        data |= {"quantity": entry.quantity, "lent": lent, "here": here, "ask": ask}
    return data


def _line_data(line, tree, entry, state, lent):
    return {
        "id": line.pk,
        "entry": str(line.entry_uuid),
        "name": line.name,
        "type": line.type,
        "identifier": line.identifier,
        "expected": line.expected,
        "expected_in": str(line.expected_in) if line.expected_in else None,
        "expected_path": line.expected_path,
        "found_at": line.found_at,
        "found_by": person(line.found_by),
        "found_how": line.found_how,
        "seen_in": str(line.seen_in) if line.seen_in else None,
        "seen_in_name": line.seen_in_name,
        "state": line.outcome or state or Line.Outcome.FOUND.value,
        "elsewhere": is_elsewhere(line.entry_id, line.seen_in, tree) if tree else line.elsewhere,
        # What the stocktake changed itself. moved_from and moved_to are empty for no place.
        "moved": {
            "from": str(line.moved_from) if line.moved_from else None,
            "from_name": line.moved_from_name,
            "to": str(line.moved_to) if line.moved_to else None,
            "to_name": line.moved_to_name,
            "by": person(line.moved_by),
            "at": line.moved_at,
        } if line.moved_at else None,
        "count": {
            "counted": line.counted,
            "lent": line.lent,
            "before": line.quantity_before,
            "change": line.quantity_change,
            # The recorded pieces that it marked as gone.
            "gone": line.gone_pieces,
            "by": person(line.counted_by),
            "at": line.counted_at,
        } if line.counted is not None else None,
        # Given up, and how many pieces that were.
        "lost": {
            "pieces": -line.quantity_change,
            "before": line.quantity_before,
            "lent": line.lent,
            "by": person(line.lost_by),
            "at": line.lost_at,
        } if line.lost_at else None,
        # How it is now. Empty if it was deleted or is in another inventory, and after the end.
        "now": _now(entry, tree, lent) if entry else None,
    }

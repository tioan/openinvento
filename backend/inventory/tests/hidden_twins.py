"""Copies of the entries of a test, archived or in the trash, with copies of everything that belongs to them."""

import copy
import uuid
from itertools import count

from django.db import models

from inventory.lifecycle import EntryStatus
from inventory.models import InventoryEntry

ARCHIVED, TRASHED = "archived", "trashed"
# What gives a twin away in an answer. Occurs nowhere else.
NAMES = {ARCHIVED: "Archivedtwin", TRASHED: "Trashedtwin"}
_UUIDS = {ARCHIVED: "a5c41fed", TRASHED: "7ba54edd"}
# Pieces, photos and so on have others, because a record may still name the pieces it is about.
_UUIDS_OF_PARTS = {ARCHIVED: "a5c4ba57", TRASHED: "7ba54ba5"}
MARKS = {state: tuple(mark.encode() for mark in (NAMES[state], _UUIDS[state])) for state in NAMES}
_SERIALS = {ARCHIVED: "ARCHIVEDPIECE", TRASHED: "TRASHEDPIECE"}
MARKS_OF_PARTS = {state: tuple(mark.encode() for mark in (_SERIALS[state], _UUIDS_OF_PARTS[state])) for state in NAMES}
_numbers = count(1)


def _belonging_to(rows):
    """Everything that points at these rows, on any level, but no other entries."""
    found, waiting = dict.fromkeys(rows), list(rows)
    while waiting:
        row = waiting.pop(0)
        for relation in row._meta.get_fields(include_hidden=True):
            if not (relation.auto_created and not relation.concrete and (relation.one_to_many or relation.one_to_one)):
                continue
            if relation.related_model is InventoryEntry:
                continue
            for other in relation.related_model._base_manager.filter(**{relation.field.name: row}):
                if other not in found:
                    found[other] = None
                    waiting.append(other)
    return list(found)


def _new_pk(state, row, others):
    model, key = type(row), row._meta.pk
    if key.is_relation:
        return others[key.related_model, row.pk]
    if isinstance(key, models.UUIDField):
        start = (_UUIDS if model is InventoryEntry else _UUIDS_OF_PARTS)[state]
        return uuid.UUID(f"{start}{uuid.uuid4().hex[8:]}")
    return (model._base_manager.order_by("-pk").values_list("pk", flat=True).first() or 0) + 1000 + next(_numbers)


class Twins:
    """The twins of some entries: ``of(row)`` has the copy of the entry, of its loans and so on, or the row itself."""

    def __init__(self, state, entries, trashed_at=None):
        self.state = state
        rows = _belonging_to(entries)
        self._pks = {}
        for row in rows:
            self._pks[type(row), row.pk] = _new_pk(state, row, self._pks)
        self._copies = {}
        for row in rows:
            self._copies[type(row), row.pk] = self._copy(row, trashed_at)
        for row in rows:
            copied = self._copies[type(row), row.pk]
            type(row)._base_manager.bulk_create([copied])

    def _copy(self, row, trashed_at):
        copied = copy.copy(row)
        copied._state = copy.copy(row._state)
        copied._state.adding, copied._state.fields_cache = True, {}
        model = type(row)
        for field in row._meta.concrete_fields:
            value = getattr(row, field.attname)
            if field.is_relation:
                # Contents go into the twin of their place.
                value = self._pks.get((field.related_model, value), value)
            elif field.primary_key:
                value = self._pks[model, row.pk]
            elif isinstance(value, uuid.UUID) and (InventoryEntry, value) in self._pks:
                # A UUID that is stored without a relation, so that it stays when the entry is gone.
                value = self._pks[InventoryEntry, value]
            elif field.unique and isinstance(value, uuid.UUID):
                value = uuid.uuid4()
            elif field.unique and value is not None:
                value = f"{value}{next(_numbers)}"[-field.max_length:]
            elif field.name == "serial_number" and value:
                value = f"{_SERIALS[self.state]}-{value}"
            elif field.name == "serial_number_key" and value:
                value = f"{_SERIALS[self.state]}{value}".casefold()
            setattr(copied, field.attname, value)
        if model is InventoryEntry:
            copied.name = f"{NAMES[self.state]} {row.name}"
            copied.identifier = f"{NAMES[self.state]}{next(_numbers)}"
            if self.state == ARCHIVED:
                copied.status = EntryStatus.SOLD
            else:
                copied.trashed_at, copied.trash_root = trashed_at, copied.pk
        return copied

    def of(self, row):
        if isinstance(row, dict):
            return {key: self.of(value) for key, value in row.items()}
        return self._copies.get((type(row), getattr(row, "pk", None)), row)

    @property
    def entries(self):
        return [row for (model, _pk), row in self._copies.items() if model is InventoryEntry]


class TwinWorld:
    """The same as the world of tests_role_routes.py, with the twins in the place of the entries."""

    def __init__(self, world, twins):
        self._world, self._twins = world, twins

    def __getattr__(self, name):
        return self._twins.of(getattr(self._world, name))

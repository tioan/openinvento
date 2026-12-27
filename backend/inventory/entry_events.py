"""What happens to entries: created, updated, moved, quantity or status changed, deleted, restored, removed for good.

Every place that changes entries publishes its changes here, and modules listen with register_entry_event_handler().
The serializer does it for the API, the AI chat and the MCP tools. Code that changes entries without the serializer
wraps the change in track_entry_changes(), because queries with update() or bulk_create() call no code at all. For many
entries at once there are track_many() and entry_batch(), which take the same few queries for any number of them.

Who did it comes from the request, for a session as well as for an API key. entry_changes_by() is for what the request
doesn't know: that it is an import or the AI chat, and MCP, whose requests don't pass Django's middleware.

An entry is deleted when it goes to the trash. Taking it out of the database publishes itself, also for the contents of a
box and in the admin: as removed if it was in the trash, otherwise as deleted. A deleted inventory publishes nothing:
nobody is left to tell.
"""

import copy
import logging
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import QuerySet
from django.db.models.signals import post_delete

from modules.notify import call_handlers

logger = logging.getLogger(__name__)

CREATED = "entry_created"
UPDATED = "entry_updated"
MOVED = "entry_moved"
QUANTITY_CHANGED = "entry_quantity_changed"
STATUS_CHANGED = "entry_status_changed"
DELETED = "entry_deleted"
RESTORED = "entry_restored"
# For good, from the trash.
REMOVED = "entry_removed"
ENTRY_EVENT_KINDS = (CREATED, UPDATED, MOVED, QUANTITY_CHANGED, STATUS_CHANGED, DELETED, RESTORED, REMOVED)

# These changes have a kind of their own. All others are UPDATED.
_KIND_OF_FIELD = {
    "inventory": MOVED, "parent": MOVED, "quantity": QUANTITY_CHANGED,
    "status": STATUS_CHANGED, "status_on": STATUS_CHANGED, "status_note": STATUS_CHANGED,
}


class Source:
    """How a change was made."""

    APP = "app"
    API_KEY = "api_key"
    AI_CHAT = "ai_chat"
    MCP = "mcp"
    IMPORT = "import"
    # No request, for example a command.
    OTHER = "other"


@dataclass(frozen=True)
class Author:
    # None if nobody is known, for example for a job.
    user: object | None = None
    source: str = Source.OTHER
    # The name of the API key or MCP token.
    source_name: str = ""


@dataclass(frozen=True)
class EntryEvent:
    kind: str
    # As it is now, if the code that changed it keeps it up to date. Once it is removed, it still has its values, but is no longer in the database.
    entry: object
    # The values before and after by the name of the field, as plain data that can be stored as JSON.
    changes: dict[str, tuple] = field(default_factory=dict)
    # None if nobody is known, for example for a job.
    user: object | None = None
    source: str = Source.OTHER
    source_name: str = ""
    # The ID of the inventory the entry was in before, if the same change moved it to another one.
    moved_from: str | None = None
    # The same ID for everything that one request changed at once (entry_batch()), otherwise None.
    batch: str | None = None


_handlers: dict[str, Callable[[EntryEvent], object]] = {}
_many_handlers: dict[str, Callable[[list[EntryEvent]], object]] = {}
_author = ContextVar("entry_events_author", default=None)
_request = ContextVar("entry_events_request", default=None)
_tracked = ContextVar("entry_events_tracked", default=frozenset())
_batch = ContextVar("entry_events_batch", default=None)

# SQLite allows a limited number of values in a query.
_CHUNK = 500


def register_entry_event_handler(name, handler, many=None):
    """Call handler(event) for every EntryEvent. The name shows up in the log.

    A handler that can store many events with fewer queries than one by one also gives many(events). It is called
    instead when many entries change at once.

    As with notifications, the handler runs in the same transaction as the change, only stores what it has to do, and
    also runs while its module is disabled.
    """
    registered = _handlers.get(name)
    if registered is not None and registered is not handler:
        raise ValueError(f"There already is an entry event handler named {name!r}.")
    _handlers[name] = handler
    if many is not None:
        _many_handlers[name] = many


def _person(user):
    return user if getattr(user, "pk", None) else None


@contextmanager
def entry_changes_by(user, source=None, source_name=""):
    """Name the person behind the changes in this block, and how they are made if the request doesn't tell."""
    if source is None:
        around = current_author()
        source, source_name = around.source, around.source_name
    token = _author.set(Author(_person(user), source, source_name))
    try:
        yield
    finally:
        _author.reset(token)


def request_middleware(get_response):
    """Remember the request, so that every change made in it has an author without each view naming one."""

    def middleware(request):
        token = _request.set(request)
        try:
            return get_response(request)
        finally:
            _request.reset(token)

    return middleware


def current_author():
    """Who changes something right now. REST framework puts the user and the API key it found on Django's request."""
    author, request = _author.get(), _request.get()
    if author is not None:
        return author
    if request is None:
        return Author()
    from account_auth.models import UserAPIKey

    user, key = _person(getattr(request, "user", None)), getattr(request, "auth", None)
    if isinstance(key, UserAPIKey):
        return Author(user, Source.API_KEY, key.name)
    return Author(user, Source.APP)


@dataclass
class _Batch:
    id: str
    events: list


@contextmanager
def entry_batch():
    """What this block changes belongs together: its events have the same ID, and are published at its end."""
    if _batch.get() is not None:
        yield
        return
    batch = _Batch(str(uuid.uuid4()), [])
    with transaction.atomic():
        token = _batch.set(batch)
        try:
            yield
        finally:
            _batch.reset(token)
        _publish_many(batch.events)


def _publish(kind, entry, changes=None, moved_from=None):
    author, batch = current_author(), _batch.get()
    if batch is not None and kind in (DELETED, REMOVED):
        # Django takes the ID away from an instance once everything is deleted.
        entry = copy.copy(entry)
    event = EntryEvent(
        kind, entry, changes or {}, author.user, author.source, author.source_name, moved_from, batch and batch.id,
    )
    if batch is None:
        call_handlers(_handlers, event, logger)
    else:
        batch.events.append(event)


def _publish_many(events):
    if not events:
        return
    for name, handler in tuple(_handlers.items()):
        if name in _many_handlers:
            call_handlers({name: _many_handlers[name]}, events, logger)
            continue
        for event in events:
            call_handlers({name: handler}, event, logger)


def publish_entry_created(entry):
    """Call it once everything belonging to the new entry is stored, in the same transaction."""
    _publish(CREATED, entry)


@contextmanager
def track_entry_changes(entry, relations=()):
    """Publish what this block changes about an entry, one event for each kind of change.

    Compares what is stored, because validating a change already sets some values of the entry. Tags, barcodes, field
    values, attachments, further photos and pieces are only compared if they are named in relations, because that takes
    a query each. Inside of a block for the same entry, another one does nothing, so that each change is published once.
    """
    if entry.pk in _tracked.get():
        yield
        return
    with transaction.atomic():
        before = _stored_values([entry.pk], relations)[entry.pk]
        with _tracking({entry.pk}):
            yield
        _publish_changes(entry, before, _stored_values([entry.pk], relations)[entry.pk])


@contextmanager
def track_many(entry_ids, relations=()):
    """track_entry_changes() for many entries, with the same number of queries for ten and for hundreds.

    The events have the entries as they are after the block, freshly loaded.
    """
    from .models import InventoryEntry

    entry_ids = [pk for pk in dict.fromkeys(entry_ids) if pk not in _tracked.get()]
    with entry_batch():
        before = _stored_values(entry_ids, relations)
        with _tracking(entry_ids):
            yield
        after = _stored_values(entry_ids, relations)
        changed = [pk for pk in entry_ids if pk in before and pk in after and before[pk] != after[pk]]
        entries = {}
        for some in _chunks(changed):
            entries.update(InventoryEntry.everything.select_related("inventory", "parent", "category").in_bulk(some))
        for pk in changed:
            _publish_changes(entries[pk], before[pk], after[pk])


@contextmanager
def _tracking(entry_ids):
    token = _tracked.set(_tracked.get() | set(entry_ids))
    try:
        yield
    finally:
        _tracked.reset(token)


def _publish_changes(entry, before, after):
    by_kind = {}
    for name, value in after.items():
        if value != before[name]:
            values = (before[name], value)
            if name in _ITEMS:
                values = _differences(*values)
            by_kind.setdefault(_KIND_OF_FIELD.get(name, UPDATED), {})[name] = values
    if "pieces" in by_kind.get(UPDATED, {}) and QUANTITY_CHANGED in by_kind:
        # A piece that comes or goes with the stock is one change, not two.
        by_kind[QUANTITY_CHANGED]["pieces"] = by_kind[UPDATED].pop("pieces")
        if not by_kind[UPDATED]:
            del by_kind[UPDATED]
    moved = before["inventory"] != after["inventory"]
    for kind, changes in by_kind.items():
        _publish(kind, entry, changes, before["inventory"]["id"] if moved else None)


def _differences(before, after):
    """Only the items that are new, gone or different."""
    changed = [key for key in {**before, **after} if before.get(key) != after.get(key)]
    return tuple({key: values[key] for key in changed if key in values} for values in (before, after))


def _chunks(entry_ids):
    entry_ids = list(entry_ids)
    return (entry_ids[start:start + _CHUNK] for start in range(0, len(entry_ids), _CHUNK))


def _reference(related):
    return related and {"id": str(related.pk), "name": related.name}


# Each takes the related rows of some entries and gives (ID of the entry, key or None for a list, value).
_RELATIONS = {
    "tags": lambda entry, some: (
        (pk, None, name) for pk, name in entry.tags.through.objects.filter(inventoryentry__in=some)
        .order_by("tag__name").values_list("inventoryentry", "tag__name")
    ),
    "barcodes": lambda entry, some: (
        (pk, None, value) for pk, value in _rows(entry, "barcodes", some).order_by("value").values_list("entry", "value")
    ),
    # By ID, because a field for all categories and one of a category can have the same key.
    "field_values": lambda entry, some: (
        (pk, field_id, {"key": key, "value": value, "notify_on_date": notify})
        for pk, field_id, key, value, notify in _rows(entry, "field_values", some)
        .values_list("entry", "field", "field__key", "value", "notify_on_date")
    ),
    # The name can be personal, for example "Invoice Jane Doe". The history only keeps it if the instance settings say so.
    "attachments": lambda entry, some: (
        (attachment.entry_id, attachment.pk, {
            "kind": attachment.kind, "type": "link" if attachment.link else attachment.extension, "name": attachment.name,
        })
        for attachment in _rows(entry, "attachments", some).order_by("pk")
    ),
    # Without the position: sorting saves after each step and changes nothing about what is there.
    "photos": lambda entry, some: (
        (pk, photo_id, {"is_public": is_public})
        for pk, photo_id, is_public in _rows(entry, "photos", some).values_list("entry", "pk", "is_public")
    ),
    "pieces": lambda entry, some: (
        (piece.entry_id, piece.pk, {
            "serial_number": piece.serial_number, "note": piece.note, "in_stock": piece.gone_at is None,
        })
        for piece in _rows(entry, "pieces", some)
    ),
}
_LISTS = {"tags", "barcodes"}
# An entry can have many of these, so a change only names those it is about.
_ITEMS = {"attachments", "photos", "pieces"}


def _rows(model, relation, some):
    return model._meta.get_field(relation).related_model.objects.filter(entry__in=some)


def _stored_values(entry_ids, relations):
    """{ID: {field: value}} of the entries that exist. One query, and one for each relation."""
    from .models import InventoryEntry

    found = {}
    for some in _chunks(entry_ids):
        for entry in InventoryEntry.everything.filter(pk__in=some).select_related("inventory", "parent", "category"):
            found[entry.pk] = {
                "inventory": _reference(entry.inventory),
                "parent": _reference(entry.parent),
                "quantity": entry.quantity,
                "name": entry.name,
                "identifier": entry.identifier,
                "type": entry.type,
                "description": entry.description or "",
                "stock_tracking": entry.stock_tracking,
                "status": entry.status,
                "status_on": entry.status_on and entry.status_on.isoformat(),
                "status_note": entry.status_note,
                "image": entry.image.name or "",
                "icon": entry.icon or "",
                "category": _reference(entry.category),
                **{name: [] if name in _LISTS else {} for name in relations},
            }
        for name in relations:
            for pk, key, value in _RELATIONS[name](InventoryEntry, some):
                if name in _LISTS:
                    found[pk][name].append(value)
                else:
                    found[pk][name][str(key)] = value
    return found


def _publish_all(kind, entry_ids):
    from .models import InventoryEntry

    with entry_batch() if len(entry_ids) > 1 else transaction.atomic():
        for some in _chunks(entry_ids):
            entries = InventoryEntry.everything.select_related("inventory", "parent", "category").in_bulk(some)
            for pk in some:
                _publish(kind, entries[pk])


def publish_entries_deleted(entry_ids):
    """Call it once they are in the trash, in the same transaction."""
    _publish_all(DELETED, entry_ids)


def publish_entries_restored(entry_ids):
    """Call it once they are back, in the same transaction."""
    _publish_all(RESTORED, entry_ids)


def publish_entry_deleted(sender, instance, origin=None, **kwargs):
    """Signal handler. The origin is what was deleted by the code, the instance may just be a part of it."""
    model = origin.model if isinstance(origin, QuerySet) else type(origin)
    if model is sender:
        _publish(DELETED if instance.trashed_at is None else REMOVED, instance)


def connect():
    from .models import InventoryEntry

    post_delete.connect(publish_entry_deleted, sender=InventoryEntry, dispatch_uid="entry_events")

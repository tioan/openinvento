"""What happens to entries: created, updated, moved, quantity changed, deleted.

Every place that changes entries publishes its changes here, and modules listen with register_entry_event_handler().
The serializer does it for the API, the AI chat and the MCP tools. Code that changes entries without the serializer
wraps the change in track_entry_changes(), because queries with update() or bulk_create() call no code at all.

Who did it comes from the request, for a session as well as for an API key. entry_changes_by() is for what the request
doesn't know: that it is an import or the AI chat, and MCP, whose requests don't pass Django's middleware.

A deletion publishes itself, also for the contents of a deleted box and in the admin. A deleted inventory publishes
nothing: nobody is left to tell.
"""

import logging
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
DELETED = "entry_deleted"
ENTRY_EVENT_KINDS = (CREATED, UPDATED, MOVED, QUANTITY_CHANGED, DELETED)

# These changes have a kind of their own. All others are UPDATED.
_KIND_OF_FIELD = {"inventory": MOVED, "parent": MOVED, "quantity": QUANTITY_CHANGED}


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
    # As it is now, if the code that changed it keeps it up to date. After a deletion it still has its values, but is no longer in the database.
    entry: object
    # The values before and after by the name of the field, as plain data that can be stored as JSON.
    changes: dict[str, tuple] = field(default_factory=dict)
    # None if nobody is known, for example for a job.
    user: object | None = None
    source: str = Source.OTHER
    source_name: str = ""
    # The ID of the inventory the entry was in before, if the same change moved it to another one.
    moved_from: str | None = None


_handlers: dict[str, Callable[[EntryEvent], object]] = {}
_author = ContextVar("entry_events_author", default=None)
_request = ContextVar("entry_events_request", default=None)
_tracked = ContextVar("entry_events_tracked", default=frozenset())


def register_entry_event_handler(name, handler):
    """Call handler(event) for every EntryEvent. The name shows up in the log.

    As with notifications, the handler runs in the same transaction as the change, only stores what it has to do, and
    also runs while its module is disabled.
    """
    registered = _handlers.get(name)
    if registered is not None and registered is not handler:
        raise ValueError(f"There already is an entry event handler named {name!r}.")
    _handlers[name] = handler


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


def _publish(kind, entry, changes=None, moved_from=None):
    author = current_author()
    event = EntryEvent(kind, entry, changes or {}, author.user, author.source, author.source_name, moved_from)
    call_handlers(_handlers, event, logger)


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
        before = _stored_values(entry, relations)
        token = _tracked.set(_tracked.get() | {entry.pk})
        try:
            yield
        finally:
            _tracked.reset(token)
        after = _stored_values(entry, relations)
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


def _reference(related):
    return related and {"id": str(related.pk), "name": related.name}


_RELATIONS = {
    "tags": lambda entry: sorted(entry.tags.values_list("name", flat=True)),
    "barcodes": lambda entry: sorted(entry.barcodes.values_list("value", flat=True)),
    # By ID, because a field for all categories and one of a category can have the same key.
    "field_values": lambda entry: {
        str(field_id): {"key": key, "value": value, "notify_on_date": notify}
        for field_id, key, value, notify in entry.field_values.values_list("field", "field__key", "value", "notify_on_date")
    },
    # The name can be personal, for example "Invoice Jane Doe". The history only keeps it if the instance settings say so.
    "attachments": lambda entry: {
        str(attachment.pk): {
            "kind": attachment.kind, "type": "link" if attachment.link else attachment.extension, "name": attachment.name,
        }
        for attachment in entry.attachments.order_by("pk")
    },
    # Without the position: sorting saves after each step and changes nothing about what is there.
    "photos": lambda entry: {
        str(pk): {"is_public": is_public} for pk, is_public in entry.photos.values_list("pk", "is_public")
    },
    "pieces": lambda entry: {
        str(piece.pk): {
            "serial_number": piece.serial_number, "note": piece.note, "in_stock": piece.gone_at is None,
        }
        for piece in entry.pieces.all()
    },
}
# An entry can have many of these, so a change only names those it is about.
_ITEMS = {"attachments", "photos", "pieces"}


def _stored_values(entry, relations):
    entry = type(entry).objects.select_related("inventory", "parent", "category").get(pk=entry.pk)
    return {
        "inventory": _reference(entry.inventory),
        "parent": _reference(entry.parent),
        "quantity": entry.quantity,
        "name": entry.name,
        "identifier": entry.identifier,
        "type": entry.type,
        "description": entry.description or "",
        "stock_tracking": entry.stock_tracking,
        "image": entry.image.name or "",
        "icon": entry.icon or "",
        "category": _reference(entry.category),
        **{name: _RELATIONS[name](entry) for name in relations},
    }


def publish_entry_deleted(sender, instance, origin=None, **kwargs):
    """Signal handler. The origin is what was deleted by the code, the instance may just be a part of it."""
    model = origin.model if isinstance(origin, QuerySet) else type(origin)
    if model is sender:
        _publish(DELETED, instance)


def connect():
    from .models import InventoryEntry

    post_delete.connect(publish_entry_deleted, sender=InventoryEntry, dispatch_uid="entry_events")

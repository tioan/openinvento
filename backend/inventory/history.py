"""The history of entries: every EntryEvent is stored, so that members can see who changed what and when.

A row belongs to the inventory where it happened, and only members of that inventory see it. An entry that moves to
another inventory therefore writes one row in each, and neither says more about the other than that it exists.
"""

from datetime import timedelta

from django.db.models.signals import pre_delete
from django.utils import timezone

from account_auth.models import CustomUser, EntryHistoryKept, InstanceSettings

from .entry_events import (
    CREATED,
    MOVED,
    EntryEvent,
    register_entry_event_handler,
)
from .models import CategoryField, EntryHistory, Inventory

_DAYS = {EntryHistoryKept.ONE_YEAR: 365, EntryHistoryKept.TWO_YEARS: 730, EntryHistoryKept.FIVE_YEARS: 1826}
_DELETE_CHUNK = 500


def is_recording():
    return InstanceSettings.get_solo().entry_history != EntryHistoryKept.OFF


# region Writing

def record(event: EntryEvent):
    """Handler for changes of entries."""
    if not is_recording():
        return
    changes = {name: list(values) for name, values in event.changes.items()}
    if event.moved_from is None:
        _store(event, event.entry.inventory_id, changes)
        return
    # What the entry was in the other inventory, for example its category there, is not for the members of this one.
    arrived = {name: [None, after] for name, (_, after) in changes.items() if after not in (None, "", [], {})}
    if event.kind == MOVED:
        left = {name: [before, None] for name, (before, _) in changes.items()}
        # Whoever moves an entry is a member of both, but the other one can be deleted by now.
        if Inventory.objects.filter(pk=event.moved_from).exists():
            _store(event, event.moved_from, left)
    if arrived:
        _store(event, event.entry.inventory_id, arrived)


def _store(event, inventory_id, changes):
    EntryHistory.objects.create(
        inventory_id=inventory_id, entry_uuid=event.entry.pk, entry_name=event.entry.name, entry_type=event.entry.type,
        kind=event.kind, changes=changes, user=event.user, source=event.source, source_name=event.source_name,
    )


def delete_old_history():
    """Daily job."""
    days = _DAYS.get(InstanceSettings.get_solo().entry_history)
    if days is None:
        return
    old = EntryHistory.objects.filter(created_at__lt=timezone.now() - timedelta(days=days))
    # In small steps, so that nobody else waits long for the database.
    while pks := list(old.values_list("pk", flat=True)[:_DELETE_CHUNK]):
        EntryHistory.objects.filter(pk__in=pks).delete()


def _account_deleted(sender, instance, **kwargs):
    keep = InstanceSettings.get_solo().history_keeps_names
    EntryHistory.objects.filter(user=instance).update(user_deleted=True, user_name=person_name(instance) if keep else "")


def forget_names():
    """Remove the names of deleted accounts that were kept until now."""
    EntryHistory.objects.exclude(user_name="").update(user_name="")


def connect():
    register_entry_event_handler("history", record)
    pre_delete.connect(_account_deleted, sender=CustomUser, dispatch_uid="entry_history")

# endregion Writing


# region Reading

def person_name(user):
    return user.name or user.username


def visible_history(inventories):
    return EntryHistory.objects.filter(inventory__in=inventories).select_related("user")


def people(rows):
    """Everybody with an account who changed something, for the filter."""
    users = CustomUser.objects.filter(pk__in=rows.order_by().values("user")).order_by("name", "username")
    return [{"uuid": str(user.uuid), "name": person_name(user)} for user in users]


def summary(rows):
    """Who created the entry and who changed it last, as far as these rows go back."""
    created, last = rows.filter(kind=CREATED).last(), rows.first()
    return {"created": created and _author_data(created), "last_change": last and _author_data(last)}


def _author_data(row):
    return {
        "at": row.created_at,
        # None without a name: either nobody was known, or the account is deleted.
        "user": person_name(row.user) if row.user else row.user_name or None,
        "user_deleted": row.user_deleted,
        "source": row.source,
        "source_name": row.source_name,
    }


def history_data(rows):
    """The rows as plain data for the API and the export."""
    rows = list(rows)
    field_ids = {
        field_id for row in rows for values in row.changes.get("field_values", ()) for field_id in values or ()
    }
    fields = CategoryField.objects.filter(pk__in=field_ids).values_list("pk", "label")
    field_names = {str(pk): label for pk, label in fields}
    return [
        {
            "id": row.pk,
            "entry": str(row.entry_uuid),
            "entry_name": row.entry_name,
            "entry_type": row.entry_type,
            "kind": row.kind,
            "changes": list(_changes(row.changes, field_names)),
            **_author_data(row),
        }
        for row in rows
    ]


def _changes(changes, field_names):
    for name, (before, after) in changes.items():
        if name == "field_values":
            yield from _field_changes(before or {}, after or {}, field_names)
        elif name == "image":
            # Not the names of the files: nobody can open an old one, and they say nothing.
            yield {"field": name, "before": bool(before), "after": bool(after)}
        else:
            yield {"field": name, "before": _plain(before), "after": _plain(after)}


def _plain(value):
    return value["name"] if isinstance(value, dict) else value


def _field_changes(before, after, field_names):
    for field_id in {**before, **after}:
        old, new = before.get(field_id, {}), after.get(field_id, {})
        label = field_names.get(field_id) or new.get("key") or old.get("key")
        if old.get("value") != new.get("value"):
            yield {"field": "field_value", "label": label, "before": old.get("value"), "after": new.get("value")}
        if bool(old.get("notify_on_date")) != bool(new.get("notify_on_date")):
            yield {
                "field": "reminder", "label": label,
                "before": bool(old.get("notify_on_date")), "after": bool(new.get("notify_on_date")),
            }

# endregion Reading

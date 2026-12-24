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
from .models import ArticleAttachment, CategoryField, EntryHistory, Inventory

_DAYS = {EntryHistoryKept.ONE_YEAR: 365, EntryHistoryKept.TWO_YEARS: 730, EntryHistoryKept.FIVE_YEARS: 1826}
_CHUNK = 500


def is_recording():
    return InstanceSettings.get_solo().entry_history != EntryHistoryKept.OFF


# region Writing

def record(event: EntryEvent):
    """Handler for changes of entries."""
    if not is_recording():
        return
    changes = {name: list(values) for name, values in event.changes.items()}
    if "attachments" in changes and not InstanceSettings.get_solo().history_keeps_attachment_names:
        changes["attachments"] = _without_names(*changes["attachments"])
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


def _without_names(before, after):
    """Attachments without their names. What is left of a new name is that there was one."""
    before, after = before or {}, after or {}
    renamed = {pk for pk in before.keys() & after.keys() if before[pk].get("name") != after[pk].get("name")}
    old, new = (
        {pk: {key: value for key, value in item.items() if key != "name"} for pk, item in items.items()}
        for items in (before, after)
    )
    for pk in renamed:
        new[pk]["renamed"] = True
    return [old, new]


def delete_old_history():
    """Daily job."""
    days = _DAYS.get(InstanceSettings.get_solo().entry_history)
    if days is None:
        return
    old = EntryHistory.objects.filter(created_at__lt=timezone.now() - timedelta(days=days))
    # In small steps, so that nobody else waits long for the database.
    while pks := list(old.values_list("pk", flat=True)[:_CHUNK]):
        EntryHistory.objects.filter(pk__in=pks).delete()


def _account_deleted(sender, instance, **kwargs):
    keep = InstanceSettings.get_solo().history_keeps_names
    EntryHistory.objects.filter(user=instance).update(user_deleted=True, user_name=person_name(instance) if keep else "")


def forget_names():
    """Remove the names of deleted accounts that were kept until now."""
    EntryHistory.objects.exclude(user_name="").update(user_name="")


def forget_attachment_names():
    """Remove the names of attachments that were kept until now."""
    rows, last = EntryHistory.objects.filter(changes__has_key="attachments").order_by("pk"), 0
    while found := list(rows.filter(pk__gt=last)[:_CHUNK]):
        for row in found:
            row.changes["attachments"] = _without_names(*row.changes["attachments"])
        EntryHistory.objects.bulk_update(found, ["changes"])
        last = found[-1].pk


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


def summary(rows, images=None):
    """Who created the entry and who changed it last, as far as these rows go back. images as in history_data()."""
    created, last = rows.filter(kind=CREATED).last(), rows.first()
    return {"created": created and _author_data(created, images), "last_change": last and _author_data(last, images)}


def _author_data(row, images=None):
    data = {
        "at": row.created_at,
        # None without a name: either nobody was known, or the account is deleted.
        "user": person_name(row.user) if row.user else row.user_name or None,
        "user_deleted": row.user_deleted,
        "source": row.source,
        "source_name": row.source_name,
    }
    return data if images is None else {**data, "user_image": images.address(row.user_id)}


def history_data(rows, images=None):
    """The rows as plain data for the API and the export. images: the ProfileImages of a request, for the pictures."""
    rows = list(rows)
    field_ids = {
        field_id for row in rows for values in row.changes.get("field_values", ()) for field_id in values or ()
    }
    fields = CategoryField.objects.filter(pk__in=field_ids).values_list("pk", "label")
    field_names = {str(pk): label for pk, label in fields}
    attachment_names = _attachment_names(rows)
    return [
        {
            "id": row.pk,
            "entry": str(row.entry_uuid),
            "entry_name": row.entry_name,
            "entry_type": row.entry_type,
            "kind": row.kind,
            "changes": list(_changes(row.changes, field_names, attachment_names.get(row.inventory_id, {}))),
            **_author_data(row, images),
        }
        for row in rows
    ]


def _attachment_names(rows):
    """What the attachments are called now, by inventory: an entry that moved took them along, and its new name for them
    is not for the members of the old inventory."""
    pks = {pk for row in rows for items in row.changes.get("attachments", ()) for pk in items or ()}
    names = {}
    for pk, name, inventory in ArticleAttachment.objects.filter(pk__in=pks).values_list("pk", "name", "entry__inventory"):
        names.setdefault(inventory, {})[str(pk)] = name
    return names


def _changes(changes, field_names, attachment_names):
    for name, (before, after) in changes.items():
        if name == "field_values":
            yield from _field_changes(before or {}, after or {}, field_names)
        elif name == "attachments":
            yield from _attachment_changes(before or {}, after or {}, attachment_names)
        elif name == "photos":
            yield from _photo_changes(before or {}, after or {})
        elif name == "pieces":
            yield from _piece_changes(before or {}, after or {})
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


def _attachment_changes(before, after, names):
    for pk in {**before, **after}:
        old, new = before.get(pk), after.get(pk)
        item = new or old
        # The name it had then if it was kept, otherwise the one it has now. None if it has no name or is deleted.
        about = {"label": item.get("name", names.get(pk)) or None, "kind": item["kind"], "type": item["type"]}
        if old is None or new is None:
            yield {"field": "attachment", **about, "before": old is not None, "after": new is not None}
            continue
        if new.get("renamed") or old.get("name") != new.get("name"):
            yield {"field": "attachment_name", **about, "before": old.get("name"), "after": new.get("name")}
        if old["kind"] != new["kind"]:
            yield {"field": "attachment_kind", **about, "before": old["kind"], "after": new["kind"]}


def _photo_changes(before, after):
    """How many further photos came, went, and were shown on or hidden from public pages."""
    both = before.keys() & after.keys()
    shown = sum(after[pk]["is_public"] and not before[pk]["is_public"] for pk in both)
    hidden = sum(before[pk]["is_public"] and not after[pk]["is_public"] for pk in both)
    for field, count, now in (
        ("photo", len(after.keys() - both), True), ("photo", len(before.keys() - both), False),
        ("photo_public", shown, True), ("photo_public", hidden, False),
    ):
        if count:
            yield {"field": field, "count": count, "before": not now, "after": now}


def _piece_changes(before, after):
    for pk in {**before, **after}:
        old, new = before.get(pk), after.get(pk)
        item = new or old
        about = {"label": item["serial_number"] or item["note"]}
        if new is None or (old is None and new["in_stock"]):
            yield {"field": "piece", **about, "before": old is not None, "after": new is not None}
            continue
        if old is None:
            # It left the stock while the entry came from another inventory, which keeps the values before.
            old = {**new, "in_stock": True}
        for name in ("serial_number", "note", "in_stock"):
            if old[name] != new[name]:
                yield {"field": f"piece_{name}", **about, "before": old[name], "after": new[name]}

# endregion Reading

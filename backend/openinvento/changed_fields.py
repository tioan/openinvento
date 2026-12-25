"""Saving only what a request changes.

A full save() writes every column as it was when the instance was loaded. That would undo what somebody else has stored
since then, also in fields the request has nothing to do with.
"""

from django.db import transaction
from rest_framework.exceptions import NotFound


def save_changed(instance, names):
    """Save the fields in names and those that every save sets, like updated_at. Afterwards the instance is as stored.

    Columns that save() or a property derives from others have to be named too. Names that are no column are ignored.
    If somebody has deleted the instance meanwhile, the answer is 404, and it stays deleted.
    """
    if instance._state.adding:
        instance.save()
        return
    columns = [
        field.name for field in instance._meta.concrete_fields
        if not field.primary_key and (field.name in names or getattr(field, "auto_now", False))
    ]
    try:
        # Of its own, so that a transaction around it can go on after the 404.
        with transaction.atomic():
            instance.save(update_fields=columns)
        instance.refresh_from_db()
    except (type(instance).NotUpdated, type(instance).DoesNotExist) as error:
        raise NotFound from error


class ChangedFieldsMixin:
    """For a ModelSerializer: an update saves only the fields that were sent."""

    def update(self, instance, validated_data):
        many_to_many = {field.name for field in instance._meta.many_to_many}
        for name, value in validated_data.items():
            if name not in many_to_many:
                setattr(instance, name, value)
        save_changed(instance, validated_data)
        for name in many_to_many & validated_data.keys():
            getattr(instance, name).set(validated_data[name])
        return instance

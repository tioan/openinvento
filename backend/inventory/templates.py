"""Templates for new entries: made from an entry that exists, and taken over by a new one."""

from django.db import transaction
from rest_framework.exceptions import ValidationError

from .models import EntryTemplate, EntryTemplateValue
from .pieces import SERIAL_NUMBER_KEY
from .stored_files import copy_main_photo, files_deleted_on_error

# What an entry and a template call the same.
_SHARED = ("description", "quantity", "stock_tracking", "icon", "category")


def can_preset(field):
    """Whether a template can have a value for this field. A barcode or a serial number belongs to one piece."""
    return field.field_type != "barcode" and field.key != SERIAL_NUMBER_KEY


def fits_category(field, category_id):
    """Whether entries in this category have the field. One without a category is in all of them."""
    return field.category_id is None or field.category_id == category_id


def is_empty(value):
    return value is None or value == ""


def template_from_entry(entry, name):
    """Store what an entry has in common with others like it as a template."""
    with files_deleted_on_error() as stored_files, transaction.atomic():
        template = EntryTemplate.objects.create(
            inventory=entry.inventory,
            name=name,
            type=entry.type,
            entry_name=entry.name,
            description=entry.description or "",
            # A stock can be below zero, but nobody wants to start there.
            quantity=max(entry.quantity, 0),
            stock_tracking=entry.stock_tracking,
            icon=entry.icon or "",
            category=entry.category,
        )
        template.tags.set(entry.tags.all())
        EntryTemplateValue.objects.bulk_create(
            EntryTemplateValue(template=template, field=stored.field, value=stored.value)
            for stored in entry.field_values.select_related("field")
            if can_preset(stored.field)
            and fits_category(stored.field, entry.category_id)
            and not is_empty(stored.value)
        )
        if entry.image:
            copy_main_photo(entry, template, stored_files)
    return template


def fill_in(attrs, template, sent):
    """Add what the request (sent) leaves out to the validated data of a new entry (attrs of InventoryEntrySerializer).

    The names in sent count and not those in attrs, because a form that leaves out a switch means "off" there.
    """
    if template.inventory_id != attrs["inventory"].pk:
        raise ValidationError({"template": "The template must belong to the same inventory."})
    if template.type != attrs["type"]:
        raise ValidationError({"template": "This template is for another type of entry."})
    if "name" not in sent:
        if not template.entry_name:
            raise ValidationError({"name": "This template has no name for the entry."})
        attrs["name"] = template.entry_name
    for name in _SHARED:
        if name not in sent:
            attrs[name] = getattr(template, name)
    if "tags" not in sent:
        attrs["tags"] = [str(tag.pk) for tag in template.tags.all()]
    if "field_values_input" not in sent:
        category = attrs.get("category")
        attrs["_field_values"] = [
            {"field": str(preset.field_id), "value": preset.value}
            for preset in template.values.select_related("field")
            # The request can name another category than the template has.
            if fits_category(preset.field, category.pk if category else None)
        ]
    if "image" not in sent and template.image:
        attrs["_photo_of"] = template

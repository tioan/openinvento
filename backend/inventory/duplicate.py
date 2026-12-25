import logging
import re
from itertools import count as numbers_from

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework.exceptions import ValidationError

from openinvento.api_errors import ApiError, api_error

from .entry_events import publish_entry_created
from .models import (
    ArticleFieldValue,
    EntryPhoto,
    InventoryEntry,
    InventoryEntryType,
    article_image_upload_path,
    entry_photo_upload_path,
)
from .pieces import SERIAL_NUMBER_KEY

logger = logging.getLogger(__name__)

NAME_MAX_LENGTH = InventoryEntry._meta.get_field("name").max_length
COPY_SUFFIX = " (copy)"

MAX_COPIES = 50
# With everything in them. It all happens in one request and one transaction, which keeps others from saving.
MAX_NEW_ENTRIES = 200

# What of the contents comes along: nothing, only the shelves and boxes, or the articles too.
NO_CONTENTS = "none"
CONTAINERS = "containers"
ALL_CONTENTS = "all"
CONTENTS_CHOICES = (NO_CONTENTS, CONTAINERS, ALL_CONTENTS)

# "Drill (copy)" or "Drill (copy 2)", in any language, and "Box 09". More digits are no number to count with.
_COPY_NUMBER = re.compile(r"(.*?)( ?\([^\W\d_]+)(?: ([0-9]{1,18}))?\)", re.DOTALL)
_LAST_NUMBER = re.compile(r"(.*?)([0-9]{1,18})", re.DOTALL)


def duplicate_entries(entry, *, name="", count=1, contents=NO_CONTENTS, photos=False):
    """Create copies of an entry of any type at the same place and return them.

    A copy stands for another piece of the same thing. So it gets an identifier of its own, and everything that belongs
    to one piece is left out: label code, barcodes, serial numbers (recorded pieces, the serial number field and
    barcode fields), attachments and what modules know about the entry, like loans, purchases, sales and collections
    it was added to by hand. Further photos can show the piece or what it looks like in general, so they only come
    along if ``photos`` says so. The same is true for the contents that are copied with a container.
    """
    # The files can't be rolled back with the rows.
    stored_files = []
    try:
        with transaction.atomic():
            originals = _load(_with_contents(entry, contents), count)
            copies = [
                _copy_rows(originals, copy_name)
                for copy_name in copy_names(entry, name, count)
            ]
            for copied in copies:
                for original, copy in copied:
                    if original.image:
                        _copy_image(original, copy, stored_files)
                    if photos:
                        _copy_photos(original, copy, stored_files)
            for copied in copies:
                for _, copy in copied:
                    publish_entry_created(copy)
    except BaseException as error:
        for storage, file_name in stored_files:
            storage.delete(file_name)
        if isinstance(error, DjangoValidationError):
            # An entry from before a rule was added can break it, and then so does its copy.
            raise ValidationError(error.messages) from error
        raise
    return [copied[0][1] for copied in copies]


def preview_copies(entry, *, name="", count=1, contents=NO_CONTENTS, photos=False):
    """What duplicate_entries() would create, without creating it."""
    inside = _contents(entry)
    chosen = _with_contents(entry, contents, inside)
    return {
        "names": copy_names(entry, name, count),
        "entries": count * len(chosen),
        "max_entries": MAX_NEW_ENTRIES,
        # In one copy, for each choice.
        "contents": {
            CONTAINERS: sum(type != InventoryEntryType.ARTICLE for _, type in inside),
            ALL_CONTENTS: len(inside),
        },
        # The further photos of what is copied.
        "photos": EntryPhoto.objects.filter(entry__in=chosen).count(),
    }


def copy_names(entry, name="", count=1):
    """The names of the copies.

    A single copy gets exactly the given name. Several count on from it and leave out names that are taken at the same
    place. So the name of the original can be given too: next to "Box 3" and "Box 5", it leads to "Box 4" and "Box 6".
    """
    if not name:
        counts_on = count > 1 and _LAST_NUMBER.fullmatch(entry.name)
        name = entry.name if counts_on else entry.name[:NAME_MAX_LENGTH - len(COPY_SUFFIX)] + COPY_SUFFIX
    if count == 1:
        return [name]
    neighbours = InventoryEntry.objects.filter(inventory=entry.inventory_id, parent=entry.parent_id)
    taken = {neighbour.casefold() for neighbour in neighbours.values_list("name", flat=True)}
    names = []
    for candidate in _counting_on(name):
        if candidate.casefold() not in taken:
            names.append(candidate)
        if len(names) == count:
            return names


def _counting_on(name):
    """The name itself and the ones after it: "Box 09", "Box 10" or "Drill (copy)", "Drill (copy 2)"."""
    if match := _COPY_NUMBER.fullmatch(name):
        start, middle, number, end = match[1], f"{match[2]} ", match[3], ")"
    elif match := _LAST_NUMBER.fullmatch(name):
        start, middle, number, end = match[1], "", match[2], ""
    else:
        start, middle, number, end = name, " ", None, ""
    yield name
    for following in numbers_from(int(number or 1) + 1):
        rest = f"{middle}{str(following).zfill(len(number or ''))}{end}"
        yield start[:max(NAME_MAX_LENGTH - len(rest), 0)] + rest


def _contents(entry):
    """The IDs and types of everything in an entry on any level, the outer ones first."""
    found, level, seen = [], [entry.pk], {entry.pk}
    while level:
        inside = InventoryEntry.objects.filter(parent__in=level).order_by("name", "pk").values_list("pk", "type")
        inside = [(pk, type) for pk, type in inside if pk not in seen]
        level = [pk for pk, _ in inside]
        seen.update(level)
        found += inside
    return found


def _with_contents(entry, contents, inside=None):
    """The IDs of the entry and of what is copied with it."""
    if contents == NO_CONTENTS:
        return [entry.pk]
    inside = _contents(entry) if inside is None else inside
    return [entry.pk] + [pk for pk, type in inside if contents == ALL_CONTENTS or type != InventoryEntryType.ARTICLE]


def _load(uuids, count):
    entries = count * len(uuids)
    if entries > MAX_NEW_ENTRIES:
        raise api_error(ApiError.TOO_MANY_NEW_ENTRIES, params={"entries": entries, "max": MAX_NEW_ENTRIES})
    found = InventoryEntry.objects.select_related("inventory", "category").prefetch_related(
        "tags", "field_values__field", "photos",
    ).in_bulk(uuids)
    return [found[pk] for pk in uuids]


def _copy_rows(originals, name):
    """Copy the first of the entries under this name and the others into it. Returns pairs of original and copy."""
    copied = []
    copies = {}
    for original in originals:
        copy = InventoryEntry.objects.create(
            inventory=original.inventory,
            type=original.type,
            # Only the first one isn't in another copy.
            parent=copies.get(original.parent_id) or original.parent,
            name=original.name if copied else name,
            description=original.description,
            quantity=original.quantity,
            stock_tracking=original.stock_tracking,
            icon=original.icon,
            category=original.category,
        )
        copy.tags.set(original.tags.all())
        ArticleFieldValue.objects.bulk_create(
            ArticleFieldValue(entry=copy, field=value.field, value=value.value, notify_on_date=value.notify_on_date)
            for value in original.field_values.all()
            if value.field.field_type != "barcode" and value.field.key != SERIAL_NUMBER_KEY
        )
        copies[original.pk] = copy
        copied.append((original, copy))
    return copied


def _store(storage, path, file, stored_files):
    name = storage.save(path, file)
    stored_files.append((storage, name))
    return name


def _copy_image(original, copy, stored_files):
    """Give the copy image files of its own: deleting one of the two entries deletes its files."""
    storage = original.image.storage
    try:
        with storage.open(original.image.name) as image:
            if not (original.image_is_clean and original.image_small):
                # From before photos were cleaned when they are stored. Saving the entry does that.
                copy.image = image
                copy.save()
                stored_files += [(storage, copy.image.name), (storage, copy.image_small.name)]
                return
            with storage.open(original.image_small.name) as small:
                copy.image, copy.image_small = (
                    _store(storage, article_image_upload_path(copy, file.name), file, stored_files)
                    for file in (image, small)
                )
    except FileNotFoundError:
        logger.warning("The image of entry %s is missing, its copy gets none.", original.pk)
        return
    copy.image_is_clean = True
    # Not save(), which would take the file for a new upload, clean it again and make it worse.
    InventoryEntry.objects.filter(pk=copy.pk).update(
        image=copy.image.name, image_small=copy.image_small.name, image_is_clean=True,
    )


def _copy_photos(original, copy, stored_files):
    """Give the copy the further photos in the same order, as files of its own. None of them is public at first."""
    copies = []
    for photo in original.photos.all():
        storage = photo.image.storage
        try:
            with storage.open(photo.image.name) as image, storage.open(photo.image_small.name) as small:
                names = [
                    _store(storage, entry_photo_upload_path(photo, file.name), file, stored_files)
                    for file in (image, small)
                ]
        except FileNotFoundError:
            logger.warning("A photo of entry %s is missing, its copy doesn't get it.", original.pk)
            continue
        copies.append(EntryPhoto(entry=copy, image=names[0], image_small=names[1], position=len(copies)))
    # Not save(), which would clean the photos again and make them worse.
    EntryPhoto.objects.bulk_create(copies)

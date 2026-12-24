import logging

from django.db import transaction

from .entry_events import publish_entry_created
from .models import (
    ArticleFieldValue,
    EntryPhoto,
    InventoryEntry,
    article_image_upload_path,
    entry_photo_upload_path,
)
from .pieces import SERIAL_NUMBER_KEY

logger = logging.getLogger(__name__)

NAME_MAX_LENGTH = InventoryEntry._meta.get_field("name").max_length
COPY_SUFFIX = " (copy)"


@transaction.atomic
def duplicate_article(article, name="", photos=False):
    """Create a copy of an article at the same place and return it.

    The copy stands for another piece of the same thing. So it gets an identifier of its own, and everything
    that belongs to one piece is left out: label code, barcodes, serial numbers (recorded pieces, the serial number
    field and barcode fields), attachments and what modules know about the article, like loans, purchases, sales and
    collections it was added to by hand. Further photos can show the piece or what it looks like in general, so they
    only come along if ``photos`` says so.
    """
    copy = InventoryEntry.objects.create(
        inventory=article.inventory,
        type=article.type,
        parent=article.parent,
        name=name or article.name[:NAME_MAX_LENGTH - len(COPY_SUFFIX)] + COPY_SUFFIX,
        description=article.description,
        quantity=article.quantity,
        stock_tracking=article.stock_tracking,
        icon=article.icon,
        category=article.category,
    )
    copy.tags.set(article.tags.all())
    ArticleFieldValue.objects.bulk_create(
        ArticleFieldValue(entry=copy, field=value.field, value=value.value, notify_on_date=value.notify_on_date)
        for value in article.field_values.select_related("field")
        if value.field.field_type != "barcode" and value.field.key != SERIAL_NUMBER_KEY
    )
    # Last of what is stored, so that no file is left behind when something before it fails.
    if article.image:
        _copy_image(article, copy)
    if photos:
        _copy_photos(article, copy)
    publish_entry_created(copy)
    return copy


def _copy_image(article, copy):
    """Give the copy image files of its own: deleting one of the two articles deletes its files."""
    storage = article.image.storage
    try:
        with storage.open(article.image.name) as image:
            if not (article.image_is_clean and article.image_small):
                # From before photos were cleaned when they are stored. Saving the entry does that.
                copy.image.save(article.image.name, image)
                return
            with storage.open(article.image_small.name) as small:
                copy.image, copy.image_small = (
                    storage.save(article_image_upload_path(copy, file.name), file) for file in (image, small)
                )
    except FileNotFoundError:
        logger.warning("The image of entry %s is missing, its copy gets none.", article.pk)
        return
    copy.image_is_clean = True
    # Not save(), which would take the file for a new upload, clean it again and make it worse.
    InventoryEntry.objects.filter(pk=copy.pk).update(
        image=copy.image.name, image_small=copy.image_small.name, image_is_clean=True,
    )


def _copy_photos(article, copy):
    """Give the copy the further photos in the same order, as files of its own. None of them is public at first."""
    copies = []
    for photo in article.photos.all():
        storage = photo.image.storage
        try:
            with storage.open(photo.image.name) as image, storage.open(photo.image_small.name) as small:
                names = [storage.save(entry_photo_upload_path(photo, file.name), file) for file in (image, small)]
        except FileNotFoundError:
            logger.warning("A photo of entry %s is missing, its copy doesn't get it.", article.pk)
            continue
        copies.append(EntryPhoto(entry=copy, image=names[0], image_small=names[1], position=len(copies)))
    # Not save(), which would clean the photos again and make them worse.
    EntryPhoto.objects.bulk_create(copies)

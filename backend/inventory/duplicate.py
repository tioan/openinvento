import logging
import os

from django.core.files.base import ContentFile
from django.db import transaction

from .models import ArticleFieldValue, InventoryEntry

logger = logging.getLogger(__name__)

NAME_MAX_LENGTH = InventoryEntry._meta.get_field("name").max_length
COPY_SUFFIX = " (copy)"


@transaction.atomic
def duplicate_article(article, name=""):
    """Create a copy of an article at the same place and return it.

    The copy stands for another piece of the same thing. So it gets an identifier of its own, and everything
    that belongs to one piece is left out: label code, barcodes, values of barcode fields (like the serial
    number), attachments and loans.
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
        for value in article.field_values.exclude(field__field_type="barcode").select_related("field")
    )
    # Last, so that no file is left behind when something before it fails.
    if article.image:
        try:
            with article.image.storage.open(article.image.name) as file:
                content = file.read()
        except FileNotFoundError:
            logger.warning("The image of entry %s is missing, its copy gets none.", article.pk)
        else:
            # A file of its own: deleting one of the two articles deletes its image file.
            copy.image.save(os.path.basename(article.image.name), ContentFile(content))
    return copy

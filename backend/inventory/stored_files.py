"""Copies of photos that are stored already, for new entries and templates that get the photo of another one.

A copy always has files of its own, because deleting an entry or a template deletes its files.
"""

import logging
from contextlib import contextmanager

from .models import InventoryEntry

logger = logging.getLogger(__name__)


@contextmanager
def files_deleted_on_error():
    """A list for what the functions below store. If what is inside fails, these files are deleted.

    The database takes back its rows on its own, the storage doesn't. So this belongs around the transaction.
    """
    stored_files = []
    try:
        yield stored_files
    except BaseException:
        for storage, name in stored_files:
            storage.delete(name)
        raise


def copy_photo(owner, upload_path, stored_files):
    """Copy the photo of an entry, a template or a further photo with its small version. Both have to be clean already.

    Returns the names of the new files. Whoever gets them must not call save(), which would take the photo for a new
    upload, clean it again and make it worse.
    """
    storage = owner.image.storage
    names = []
    with storage.open(owner.image.name) as image, storage.open(owner.image_small.name) as small:
        for file in (image, small):
            names.append(storage.save(upload_path(owner, file.name), file))
            stored_files.append((storage, names[-1]))
    return names


def copy_main_photo(owner, target, stored_files):
    """Give an entry or a template the main photo of another one. Without the file, it gets none."""
    try:
        if not (owner.image_is_clean and owner.image_small):
            # From before photos were cleaned when they are stored. Saving the target does that.
            storage = owner.image.storage
            with storage.open(owner.image.name) as image:
                target.image = image
                target.save()
            stored_files += [(storage, target.image.name), (storage, target.image_small.name)]
            return
        image, small = copy_photo(owner, target._meta.get_field("image").upload_to, stored_files)
    except FileNotFoundError:
        logger.warning("The image of %s %s is missing, its copy gets none.", type(owner).__name__, owner.pk)
        return
    stored = {"image": image, "image_small": small}
    if isinstance(target, InventoryEntry):
        stored["image_is_clean"] = True
    type(target).objects.filter(pk=target.pk).update(**stored)
    for name, value in stored.items():
        setattr(target, name, value)

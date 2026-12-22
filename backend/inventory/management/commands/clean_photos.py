"""Clean photos that were stored before new ones were cleaned and scaled down on upload.

This replaces the stored files for good, so it is a command and not a migration: make a backup first.

Without --apply, the command only counts the photos.
"""

import os
import shutil
import tempfile

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from inventory.models import InventoryEntry, strip_image_metadata
from inventory.public_images import MAX_PUBLIC_IMAGE_SIZE


class Command(BaseCommand):
    help = "Remove the metadata from stored photos of entries and scale them down to the size of new ones."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="replace the stored files; make a backup first")

    def handle(self, *args, apply, **options):
        entries = InventoryEntry.objects.filter(image_is_clean=False).exclude(image="").exclude(image=None)
        if not apply:
            self.stdout.write(f"{entries.count()} photos would be cleaned. Make a backup, then run it with --apply.")
            return
        cleaned = before = after = failed = 0
        for entry in entries.only("name", "image").iterator():
            try:
                old, new = self.clean(entry)
            except (OSError, SyntaxError, ValueError, ValidationError) as error:
                failed += 1
                self.stderr.write(f"{entry.pk}: {error}")
                continue
            cleaned += 1
            before += old
            after += new
        self.stdout.write(f"{cleaned} photos cleaned, {before / 1e6:.1f} MB before, {after / 1e6:.1f} MB now.")
        if failed:
            raise CommandError(f"{failed} photos could not be cleaned. Visitors still get a copy without metadata.")

    def clean(self, entry):
        """Replace the file under its name, so an entry that is saved at the same moment doesn't lose its photo."""
        path = entry.image.path
        old_size = os.path.getsize(path)
        with entry.image.open("rb") as image_file:
            content = strip_image_metadata(image_file, MAX_PUBLIC_IMAGE_SIZE).read()
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path))
        try:
            with os.fdopen(handle, "wb") as output:
                output.write(content)
            shutil.copystat(path, temporary)
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise
        # Not save(): the entry itself doesn't change. Not if it got another photo meanwhile.
        InventoryEntry.objects.filter(pk=entry.pk, image=entry.image.name).update(image_is_clean=True)
        return old_size, len(content)

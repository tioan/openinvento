"""Photos are cleaned and scaled down once, when they are stored, and then sent to visitors as they are."""

import io
import os
import tempfile
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.http import Http404
from django.test import TestCase, override_settings
from PIL import Image, ImageCms

from inventory.models import Inventory, InventoryEntry, small_version
from inventory.public_images import (
    MAX_PUBLIC_IMAGE_SIZE,
    SMALL_IMAGE_SIZE,
    public_entry_image_response,
)

from .tests_public_images import encode, exif_data

RGB_PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


class CleanPhotosTests(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.inventory = Inventory.objects.create(name="Workshop")
        self.photo = encode(Image.new("RGB", (2400, 1200), "red"), "JPEG", exif=exif_data(orientation=6), icc_profile=RGB_PROFILE)

    def create(self, content=None, name="IMG_4770.jpg"):
        return InventoryEntry.objects.create(
            name="Drill", type="article", inventory=self.inventory, image=ContentFile(content or self.photo, name=name),
        )

    def create_old(self, content=None):
        """An entry whose photo was stored as it was, before photos were cleaned."""
        entry = self.create()
        with open(entry.image.path, "wb") as stored:
            stored.write(content or self.photo)
        InventoryEntry.objects.filter(pk=entry.pk).update(image_is_clean=False, image_small=None)
        entry.image_small.delete(save=False)
        entry.refresh_from_db()
        return entry

    def stored(self, entry):
        with open(entry.image.path, "rb") as stored:
            return stored.read()

    def run_command(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        call_command("clean_photos", *args, stdout=output, stderr=errors)
        return output.getvalue(), errors.getvalue()

    def assert_clean(self, content):
        self.assertNotIn(b"SECRET", content)
        with Image.open(io.BytesIO(content)) as image:
            self.assertEqual(dict(image.getexif()), {})
            # Turned the way the metadata said.
            self.assertEqual(image.size, (MAX_PUBLIC_IMAGE_SIZE // 2, MAX_PUBLIC_IMAGE_SIZE))
            self.assertEqual(image.info.get("icc_profile"), RGB_PROFILE)

    def test_new_photo_is_cleaned_scaled_down_and_loses_its_name(self):
        entry = self.create()

        self.assertTrue(entry.image_is_clean)
        self.assertNotIn("4770", entry.image.name)
        self.assert_clean(self.stored(entry))

    def test_small_photo_keeps_its_size(self):
        entry = self.create(encode(Image.new("RGB", (40, 20)), "PNG"), "a.png")

        with Image.open(entry.image.path) as image:
            self.assertEqual(image.size, (40, 20))

    def test_profile_that_does_not_fit_rgb_is_dropped(self):
        gray = RGB_PROFILE[:16] + b"GRAY" + RGB_PROFILE[20:]
        entry = self.create(encode(Image.new("L", (40, 20)), "JPEG", icc_profile=gray))

        with Image.open(entry.image.path) as image:
            self.assertNotIn("icc_profile", image.info)

    def test_flag_follows_the_photo(self):
        entry = self.create_old()
        entry.name = "Other name"
        entry.save()
        entry.refresh_from_db()
        self.assertFalse(entry.image_is_clean)

        entry.image = ContentFile(self.photo, name="new.jpg")
        entry.save(update_fields=["image"])
        entry.refresh_from_db()
        self.assertTrue(entry.image_is_clean)

        entry.image = None
        entry.save(update_fields=["image"])
        entry.refresh_from_db()
        self.assertFalse(entry.image_is_clean)

    def test_visitors_get_the_stored_file_without_its_name(self):
        entry = self.create()

        with patch("inventory.public_images.public_image_response") as copy:
            response = public_entry_image_response(entry)

        copy.assert_not_called()
        self.assertEqual(response.content, self.stored(entry))
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertNotIn("Content-Disposition", response)

    def test_visitors_get_a_copy_of_an_old_photo(self):
        entry = self.create_old()

        self.assert_clean(public_entry_image_response(entry).content)
        self.assertEqual(self.stored(entry), self.photo)

    def test_missing_file_is_a_404(self):
        entry = self.create()
        os.unlink(entry.image.path)

        with self.assertRaises(Http404):
            public_entry_image_response(entry)

    def test_command_only_counts_without_apply(self):
        entry = self.create_old()

        self.assertIn("1 photos would be cleaned", self.run_command()[0])
        self.assertEqual(self.stored(entry), self.photo)

    def test_command_cleans_old_photos_once(self):
        entry = self.create_old()
        name, updated_at = entry.image.name, entry.updated_at

        self.assertIn("1 photos cleaned", self.run_command("--apply")[0])

        entry.refresh_from_db()
        self.assertTrue(entry.image_is_clean)
        self.assertEqual((entry.image.name, entry.updated_at), (name, updated_at))
        self.assert_clean(self.stored(entry))
        self.assertCountEqual(
            os.listdir(os.path.dirname(entry.image.path)),
            [os.path.basename(name), os.path.basename(entry.image_small.name)],
        )
        self.assertIn("0 photos cleaned", self.run_command("--apply")[0])

    def test_command_adds_a_missing_small_version_and_keeps_the_photo(self):
        entry = self.create()
        stored = self.stored(entry)
        InventoryEntry.objects.update(image_small=None)

        self.assertIn("1 photos cleaned", self.run_command("--apply")[0])

        entry.refresh_from_db()
        self.assertTrue(entry.image_small)
        self.assertEqual(self.stored(entry), stored)

    def test_command_leaves_nothing_behind_if_the_photo_changes_meanwhile(self):
        entry = self.create_old()
        other = ContentFile(self.photo, name="new.jpg")

        def replace_photo(image_file):
            changed = InventoryEntry.objects.get(pk=entry.pk)
            changed.image = other
            changed.save()
            return small_version(image_file)

        with patch("inventory.management.commands.clean_photos.small_version", side_effect=replace_photo):
            self.run_command("--apply")

        old_name = entry.image.name
        entry.refresh_from_db()
        self.assertCountEqual(
            os.listdir(os.path.dirname(entry.image.path)),
            [os.path.basename(name) for name in (old_name, entry.image.name, entry.image_small.name)],
        )

    def test_two_commands_at_once_leave_one_small_version(self):
        entry = self.create_old()

        def clean_too(image_file):
            with patch("inventory.management.commands.clean_photos.small_version", small_version):
                self.run_command("--apply")
            return small_version(image_file)

        with patch("inventory.management.commands.clean_photos.small_version", side_effect=clean_too):
            self.run_command("--apply")

        entry.refresh_from_db()
        self.assertCountEqual(
            os.listdir(os.path.dirname(entry.image.path)),
            [os.path.basename(name) for name in (entry.image.name, entry.image_small.name)],
        )

    def test_visitors_get_a_copy_if_the_small_version_is_missing(self):
        entry = self.create()
        os.unlink(entry.image_small.path)

        with Image.open(io.BytesIO(public_entry_image_response(entry, small=True).content)) as image:
            self.assertEqual(max(image.size), SMALL_IMAGE_SIZE)

    def test_small_version_follows_the_photo(self):
        entry = self.create()
        first = entry.image_small.path
        with Image.open(first) as image:
            self.assertEqual(image.size, (SMALL_IMAGE_SIZE // 2, SMALL_IMAGE_SIZE))

        with self.captureOnCommitCallbacks(execute=True):
            entry.name = "Other name"
            entry.save()
        self.assertTrue(os.path.exists(first))

        with self.captureOnCommitCallbacks(execute=True):
            entry.image = ContentFile(self.photo, name="new.jpg")
            entry.save(update_fields=["image"])
        entry.refresh_from_db()
        second = entry.image_small.path
        self.assertFalse(os.path.exists(first))
        self.assertTrue(os.path.exists(second))

        with self.captureOnCommitCallbacks(execute=True):
            entry.image = None
            entry.save()
        self.assertFalse(entry.image_small)
        self.assertFalse(os.path.exists(second))

    def test_visitors_get_the_small_version(self):
        for entry in (self.create(), self.create_old()):
            with Image.open(io.BytesIO(public_entry_image_response(entry, small=True).content)) as image:
                self.assertEqual(max(image.size), SMALL_IMAGE_SIZE)

    def test_entry_loaded_before_the_command_keeps_the_photo_clean(self):
        entry = self.create_old()
        self.run_command("--apply")

        entry.name = "Other name"
        entry.save()

        entry.refresh_from_db()
        self.assertTrue(entry.image_is_clean)

    def test_command_goes_on_after_a_damaged_or_missing_photo(self):
        damaged, missing, good = self.create_old(b"no picture"), self.create_old(), self.create_old()
        os.unlink(missing.image.path)

        output = io.StringIO()
        with self.assertRaisesMessage(CommandError, "2 photos could not be cleaned"):
            call_command("clean_photos", "--apply", stdout=output, stderr=io.StringIO())

        self.assertIn("1 photos cleaned", output.getvalue())
        self.assertEqual(self.stored(damaged), b"no picture")
        for entry, clean in ((damaged, False), (missing, False), (good, True)):
            entry.refresh_from_db()
            self.assertEqual(entry.image_is_clean, clean)

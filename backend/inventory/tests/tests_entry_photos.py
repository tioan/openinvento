"""Further photos of an entry: storage, API, export, import and deletion."""

import csv
import io
import os
import tempfile
import zipfile
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser, UserAPIKey
from inventory.export_utils import generate_inventory_csv_export
from inventory.models import ArticleAttachment, EntryPhoto, Inventory, InventoryEntry
from inventory.public_images import (
    MAX_PUBLIC_IMAGE_SIZE,
    SMALL_IMAGE_SIZE,
    public_photo_response,
)
from test_support import CREDENTIAL

from .tests_homebox_import import HOMEBOX, _run_import
from .tests_public_images import encode, exif_data


def photo_file(name="IMG_4770.jpg", size=(2400, 1200), color="red"):
    content = encode(Image.new("RGB", size, color), "JPEG", exif=exif_data(orientation=6))
    return SimpleUploadedFile(name, content, content_type="image/jpeg")


class EntryPhotoTestCase(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media = media.name
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Workshop")
        self.inventory.users.add(self.user)
        self.article = InventoryEntry.objects.create(name="Drill", type="article", inventory=self.inventory)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.url = f"/api/entries/{self.article.pk}/photos/"

    def stored_files(self):
        return sorted(os.path.join(folder, name) for folder, _, names in os.walk(self.media) for name in names)

    def add(self, **fields):
        return EntryPhoto.objects.create(entry=self.article, image=photo_file(), **fields)

    def order(self):
        return [str(photo.pk) for photo in self.article.photos.all()]


class StoredPhotoTests(EntryPhotoTestCase):
    def test_photo_is_cleaned_and_scaled_and_gets_a_small_version(self):
        photo = self.add()

        for file, longest in ((photo.image, MAX_PUBLIC_IMAGE_SIZE), (photo.image_small, SMALL_IMAGE_SIZE)):
            with open(file.path, "rb") as stored:
                content = stored.read()
            self.assertNotIn(b"SECRET", content)
            with Image.open(io.BytesIO(content)) as image:
                # Turned the way the metadata said.
                self.assertEqual(image.size, (longest // 2, longest))
                self.assertEqual(dict(image.getexif()), {})

    def test_original_name_is_stored_nowhere(self):
        response = self.client.post(self.url, {"image": photo_file("IMG_4770 Smith.jpg")}, format="multipart")

        self.assertEqual(response.status_code, 201, response.content)
        row = str(EntryPhoto.objects.values().get())
        download = self.client.get(response.json()["image"])
        self.assertEqual(download.status_code, 200)
        for text in (row, str(self.stored_files()), response.content.decode(), str(download.headers)):
            self.assertNotIn("4770", text)
            self.assertNotIn("Smith", text)

    def test_other_files_are_rejected_and_nothing_is_stored(self):
        jpeg = photo_file().read()
        for name, content in (("a.jpg", b"no picture"), ("a.gif", jpeg), ("a.jpg", jpeg[:2000])):
            with self.subTest(name=name, size=len(content)), self.assertRaises(ValidationError):
                EntryPhoto.objects.create(entry=self.article, image=ContentFile(content, name=name))
        with override_settings(MAX_FILE_SIZE=100), self.assertRaises(ValidationError):
            self.add()

        self.assertEqual(self.stored_files(), [])

    def test_files_are_deleted_with_the_photo_the_article_and_the_inventory(self):
        for deleted in ("photo", "article", "inventory"):
            inventory = Inventory.objects.create(name="Cellar")
            article = InventoryEntry.objects.create(name="Saw", type="article", inventory=inventory)
            photo = EntryPhoto.objects.create(entry=article, image=photo_file())
            self.assertEqual(len(self.stored_files()), 2)
            with self.subTest(deleted=deleted), self.captureOnCommitCallbacks(execute=True):
                {"photo": photo, "article": article, "inventory": inventory}[deleted].delete()
            self.assertEqual(self.stored_files(), [])

    def test_public_response_needs_the_switch(self):
        photo = self.add()
        with self.assertRaises(Http404):
            public_photo_response(photo)

        photo.is_public = True
        for small, longest in ((False, MAX_PUBLIC_IMAGE_SIZE), (True, SMALL_IMAGE_SIZE)):
            response = public_photo_response(photo, small=small)
            self.assertNotIn("Content-Disposition", response)
            with Image.open(io.BytesIO(response.content)) as image:
                self.assertEqual(max(image.size), longest)


class EntryPhotoApiTests(EntryPhotoTestCase):
    def test_new_photos_are_added_at_the_end_and_are_not_public(self):
        for _ in range(3):
            self.assertEqual(self.client.post(self.url, {"image": photo_file()}, format="multipart").status_code, 201)

        photos = self.client.get(self.url).json()
        self.assertEqual([photo["position"] for photo in photos], [0, 1, 2])
        self.assertEqual({photo["is_public"] for photo in photos}, {False})
        self.assertEqual(self.client.get(photos[0]["image_small"]).status_code, 200)

    def test_error_for_a_missing_or_wrong_file(self):
        missing = self.client.post(self.url, {}, format="multipart")
        self.assertEqual((missing.status_code, missing.json()["code"]), (400, "file_required"))
        wrong = self.client.post(self.url, {"image": SimpleUploadedFile("a.jpg", b"no")}, format="multipart")
        self.assertEqual(wrong.status_code, 400)
        self.assertIn("image", wrong.json()["fields"])

    def test_sort(self):
        first, second, third = (str(self.add(position=position).pk) for position in range(3))

        response = self.client.patch(self.url, {"order": [third, first, second]}, format="json")

        self.assertEqual([photo["uuid"] for photo in response.json()], [third, first, second])
        self.assertEqual(self.order(), [third, first, second])

    def test_order_must_name_every_photo_once(self):
        first, second = (str(self.add(position=position).pk) for position in range(2))
        for order in ([first], [first, first], [first, second, str(self.article.pk)], []):
            with self.subTest(order=order):
                self.assertEqual(self.client.patch(self.url, {"order": order}, format="json").status_code, 400)
        self.assertEqual(self.order(), [first, second])

    def test_show_and_hide_one_or_all(self):
        first, second = (self.add(position=position) for position in range(2))

        response = self.client.patch(f"{self.url}{second.pk}/", {"is_public": True, "position": 7}, format="json")
        self.assertEqual((response.status_code, response.json()["is_public"], response.json()["position"]), (200, True, 1))
        self.assertEqual([photo.is_public for photo in self.article.photos.all()], [False, True])

        for value in (True, False):
            self.client.patch(self.url, {"is_public": value}, format="json")
            self.assertEqual({photo.is_public for photo in self.article.photos.all()}, {value})
        self.assertEqual(self.order(), [str(first.pk), str(second.pk)])

    def test_delete(self):
        photo = self.add()
        self.assertEqual(self.client.delete(f"{self.url}{photo.pk}/").status_code, 204)
        self.assertEqual(self.order(), [])

    def test_other_users_get_nothing(self):
        photo = self.add(is_public=True)
        path = self.client.get(self.url).json()[0]["image"]
        self.client.force_authenticate(CustomUser.objects.create_user(username="other", password=CREDENTIAL))

        for response in (
            self.client.get(self.url), self.client.post(self.url, {"image": photo_file()}, format="multipart"),
            self.client.patch(self.url, {"is_public": False}, format="json"), self.client.get(path),
            self.client.patch(f"{self.url}{photo.pk}/", {"is_public": False}, format="json"),
            self.client.delete(f"{self.url}{photo.pk}/"),
        ):
            self.assertEqual(response.status_code, 404)
        self.assertTrue(EntryPhoto.objects.get().is_public)

    def test_photo_is_only_found_below_its_own_article(self):
        photo = self.add()
        other = InventoryEntry.objects.create(name="Saw", type="article", inventory=self.inventory)
        self.assertEqual(self.client.delete(f"/api/entries/{other.pk}/photos/{photo.pk}/").status_code, 404)

    def test_places_have_further_photos_too(self):
        area = InventoryEntry.objects.create(name="Garage", type="area", inventory=self.inventory)
        shelf = InventoryEntry.objects.create(name="Shelf", type="shelf", parent=area, inventory=self.inventory)
        box = InventoryEntry.objects.create(name="Box", type="box", parent=shelf, inventory=self.inventory)
        for entry in (area, shelf, box):
            url = f"/api/entries/{entry.pk}/photos/"
            with self.subTest(type=entry.type):
                self.assertEqual(self.client.post(url, {"image": photo_file()}, format="multipart").status_code, 201)
                self.assertEqual(len(self.client.get(url).json()), 1)

    def test_api_key(self):
        _, secret = UserAPIKey.objects.create_key(name="photos", user=self.user)
        client = APIClient()
        self.assertEqual(client.get(self.url).status_code, 401)
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertEqual(client.post(self.url, {"image": photo_file()}, format="multipart").status_code, 201)
        self.assertEqual(client.patch(self.url, {"is_public": True}, format="json").status_code, 200)

    def test_photos_move_with_the_article(self):
        photo = self.add()
        target = Inventory.objects.create(name="Cellar")
        target.users.add(self.user)

        moved = self.client.patch(f"/api/entries/{self.article.pk}/", {"inventory": str(target.pk)}, format="json")

        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual([item["uuid"] for item in self.client.get(self.url).json()], [str(photo.pk)])


class MainPhotoTests(EntryPhotoTestCase):
    """A further photo and the image of the entry change places."""

    def make_main(self, photo):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"{self.url}{photo.pk}/main/")

    def content(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return b"".join(response.streaming_content)

    def test_the_photos_change_places_without_a_loss_of_quality(self):
        self.article.image = photo_file(color="blue")
        self.article.save()
        first, chosen, last = (self.add(position=position, is_public=True) for position in range(3))
        files = self.stored_files()
        former = self.article.image.name, self.article.image_small.name
        wanted = chosen.image.name, chosen.image_small.name

        response = self.make_main(chosen)

        self.assertEqual(response.status_code, 200, response.content)
        self.article.refresh_from_db()
        self.assertEqual((self.article.image.name, self.article.image_small.name), wanted)
        self.assertTrue(self.article.image_is_clean)
        photos = list(self.article.photos.all())
        self.assertEqual([photos[0].pk, photos[2].pk], [first.pk, last.pk])
        self.assertEqual((photos[1].image.name, photos[1].image_small.name), former)
        # It could have been hidden on purpose, so visitors don't get it by itself.
        self.assertEqual([photo.is_public for photo in photos], [True, False, True])
        self.assertEqual(self.stored_files(), files)
        data = response.json()
        self.assertEqual([photo["uuid"] for photo in data["photos"]], [str(photo.pk) for photo in photos])
        self.assertTrue(data["image"].endswith(wanted[0]))
        for url in (data["image"], data["photos"][1]["image"], data["photos"][1]["image_small"]):
            self.assertTrue(self.content(url))

    def test_the_first_main_photo_leaves_the_further_photos(self):
        photo = self.add()
        files = self.stored_files()

        self.assertEqual(self.make_main(photo).json()["photos"], [])

        self.article.refresh_from_db()
        self.assertTrue(self.article.image_small)
        self.assertEqual(self.stored_files(), files)
        # Saving the entry afterwards doesn't take the file for a new upload.
        self.client.patch(f"/api/entries/{self.article.pk}/", {"name": "Saw"}, format="json")
        self.assertEqual(self.stored_files(), files)

    def test_a_photo_from_before_the_cleaning_is_cleaned(self):
        self.article.image = photo_file()
        self.article.save()
        with open(self.article.image.path, "wb") as stored:
            stored.write(photo_file().read())
        InventoryEntry.objects.filter(pk=self.article.pk).update(image_is_clean=False, image_small=None)
        old = self.article.image.name

        self.assertEqual(self.make_main(self.add()).status_code, 200)

        former = self.article.photos.get()
        self.assertNotEqual(former.image.name, old)
        with former.image.open("rb") as stored:
            self.assertNotIn(b"SECRET", stored.read())
        self.assertFalse(os.path.exists(os.path.join(self.media, old)))

    def test_nothing_changes_if_the_former_photo_is_gone(self):
        InventoryEntry.objects.filter(pk=self.article.pk).update(image="articles/missing.jpg")
        photo = self.add()

        self.assertEqual(self.make_main(photo).status_code, 400)

        self.article.refresh_from_db()
        self.assertEqual(self.article.image.name, "articles/missing.jpg")
        self.assertEqual(self.order(), [str(photo.pk)])
        self.assertTrue(os.path.exists(photo.image.path))

    def test_photos_of_other_entries_and_inventories_are_not_found(self):
        photo = self.add()
        other = InventoryEntry.objects.create(name="Saw", type="article", inventory=self.inventory)
        self.assertEqual(self.client.post(f"/api/entries/{other.pk}/photos/{photo.pk}/main/").status_code, 404)
        self.client.force_authenticate(CustomUser.objects.create_user(username="other", password=CREDENTIAL))
        self.assertEqual(self.make_main(photo).status_code, 404)
        self.assertTrue(EntryPhoto.objects.filter(pk=photo.pk).exists())


class FileDeletionTests(EntryPhotoTestCase):
    """Files are deleted once the change is final, so an undone change doesn't lose them."""

    def setUp(self):
        super().setUp()
        self.article.image = photo_file()
        self.article.save()
        self.attachment = ArticleAttachment.objects.create(
            entry=self.article, name="Manual", file=SimpleUploadedFile("a.pdf", b"%PDF-1.4"),
        )

    def test_files_stay_until_the_change_is_final(self):
        files = self.stored_files()
        self.assertEqual(len(files), 3)
        with self.captureOnCommitCallbacks(execute=True):
            self.article.delete()
            self.assertEqual(self.stored_files(), files)
        self.assertEqual(self.stored_files(), [])

    def test_the_file_goes_with_its_attachment(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(f"/api/article-attachments/?id={self.attachment.pk}")
        self.assertEqual(response.status_code, 204, response.content)
        self.assertEqual(len(self.stored_files()), 2)

    def test_a_replaced_or_removed_image_is_deleted(self):
        for image, count in ((photo_file(color="blue"), 3), ("", 1)):
            with self.subTest(count=count), self.captureOnCommitCallbacks(execute=True):
                response = self.client.patch(f"/api/entries/{self.article.pk}/", {"image": image}, format="multipart")
                self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(len(self.stored_files()), count)


class PhotoExportAndImportTests(EntryPhotoTestCase):
    def test_export_has_the_photos_with_their_order(self):
        second, first = self.add(position=1), self.add(position=0, is_public=True)

        with generate_inventory_csv_export(self.inventory) as exported, zipfile.ZipFile(exported) as archive:
            rows = list(csv.DictReader(io.StringIO(archive.read("photos.csv").decode("utf-8-sig"))))
            names = archive.namelist()

        self.assertEqual([row["uuid"] for row in rows], [str(first.pk), str(second.pk)])
        self.assertEqual([row["is_public"] for row in rows], ["True", "False"])
        self.assertEqual({row["entry"] for row in rows}, {str(self.article.pk)})
        for row, photo in zip(rows, (first, second), strict=True):
            self.assertEqual(row["image_archive_file"], f"files/{photo.image.name}")
            self.assertIn(row["image_archive_file"], names)

    def test_homebox_photos_become_photos_and_other_pictures_stay_attachments(self):
        self.article.delete()
        attachments = [
            {"id": "a", "type": "photo", "title": "front.jpg", "primary": True},
            {"id": "b", "type": "photo", "title": "back.jpg"},
            {"id": "c", "type": "receipt", "title": "receipt.jpg"},
            {"id": "d", "type": "photo", "title": "side.jpg"},
        ]
        content = photo_file(size=(60, 40)).read()
        with patch(
            f"{HOMEBOX}._download_attachment",
            side_effect=lambda base_url, token, entity_id, attachment, limit: (attachment["title"], content),
        ):
            entry = _run_import(self.inventory, {"attachments": attachments})

        self.assertTrue(entry.image)
        self.assertEqual([(photo.position, photo.is_public) for photo in entry.photos.all()], [(0, False), (1, False)])
        self.assertEqual(list(ArticleAttachment.objects.values_list("name", "kind")), [("", "receipt")])

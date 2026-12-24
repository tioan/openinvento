"""Pictures of users: what is stored, who changes them and who sees them."""

import io
import os
import tempfile
import zipfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser, UserAPIKey
from account_auth.profile_images import PROFILE_IMAGE_SIZE
from inventory.models import Inventory
from inventory.tests.tests_public_images import encode, exif_data
from openinvento.backup import create_instance_backup
from test_support import CREDENTIAL

URL = "/api/me/image/"


def picture(size=(800, 400), color="red", image_format="JPEG", mode="RGB", name="me.jpg", **options):
    return SimpleUploadedFile(name, encode(Image.new(mode, size, color), image_format, **options))


class ProfileImageTestCase(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media = media.name
        changed = override_settings(MEDIA_ROOT=media.name)
        changed.enable()
        self.addCleanup(changed.disable)
        self.workshop = Inventory.objects.create(name="Workshop")
        self.anna = self.make_user("anna", self.workshop)
        self.ben = self.make_user("ben", self.workshop)
        self.carla = self.make_user("carla", Inventory.objects.create(name="Attic"))
        self.admin = self.make_user("admin", is_superuser=True)

    def make_user(self, username, *inventories, **fields):
        user = CustomUser.objects.create_user(username=username, name=username.title(), password=CREDENTIAL, **fields)
        user.inventories.add(*inventories)
        return user

    def as_user(self, user):
        client = APIClient()
        client.force_login(user)
        return client

    def upload(self, user, file=None):
        return self.as_user(user).put(URL, {"image": file or picture()}, format="multipart")

    def address_of(self, user):
        response = self.upload(user)
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["image"]

    def stored_files(self):
        return sorted(os.path.join(folder, name) for folder, _, names in os.walk(self.media) for name in names)

    def stored_image(self):
        [path] = self.stored_files()
        with Image.open(path) as image:
            image.load()
            return image


class UploadTests(ProfileImageTestCase):
    def assert_refused(self, file, code):
        response = self.upload(self.anna, file)
        self.assertEqual((response.status_code, response.data["code"]), (400, code))
        self.assertEqual(self.stored_files(), [])

    def test_becomes_a_small_square_jpeg(self):
        address = self.address_of(self.anna)

        image = self.stored_image()
        self.assertEqual((image.format, image.size), ("JPEG", (PROFILE_IMAGE_SIZE, PROFILE_IMAGE_SIZE)))
        self.assertRegex(address, r"^/media/profile_images/[0-9a-f-]{36}\.jpg$")
        self.assertNotIn(str(self.anna.uuid), address)

    def test_small_picture_is_not_enlarged(self):
        self.upload(self.anna, picture((100, 60)))
        self.assertEqual(self.stored_image().size, (60, 60))

    def test_metadata_is_removed(self):
        self.upload(self.anna, picture(exif=exif_data(orientation=6)))
        with open(self.stored_files()[0], "rb") as stored:
            content = stored.read()
        self.assertNotIn(b"SECRET", content)
        self.assertNotIn(b"Exif", content)

    def test_the_middle_is_used_after_turning(self):
        # Left third blue, middle green, right third red. Orientation 6 turns it by 90 degrees.
        wide = Image.new("RGB", (900, 300), "blue")
        wide.paste("green", (300, 0, 600, 300))
        wide.paste("red", (600, 0, 900, 300))
        self.upload(self.anna, SimpleUploadedFile("me.jpg", encode(wide, "JPEG", exif=exif_data(orientation=6))))

        image = self.stored_image()
        for corner in ((20, 20), (280, 20), (20, 280), (280, 280)):
            red, green, blue = image.getpixel(corner)
            self.assertTrue(green > 90 > max(red, blue), corner)

    def test_transparent_picture_gets_a_white_background(self):
        self.upload(self.anna, picture(image_format="PNG", mode="RGBA", color=(255, 0, 0, 0), name="me.png"))
        self.assertGreater(min(self.stored_image().getpixel((5, 5))), 250)

    def test_other_files_are_refused(self):
        self.assert_refused(picture(image_format="GIF", mode="P", color=1, name="me.jpg"), "invalid_image")
        self.assert_refused(picture(image_format="WEBP", name="me.jpg"), "invalid_image")
        self.assert_refused(SimpleUploadedFile("me.jpg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"), "invalid_image")
        self.assert_refused(SimpleUploadedFile("me.jpg", b"text"), "invalid_image")
        self.assert_refused(SimpleUploadedFile("me.jpg", picture().read()[:300]), "invalid_image")

    def test_too_large_files_are_refused(self):
        with override_settings(MAX_FILE_SIZE=100):
            self.assert_refused(picture(), "file_too_large")
        with patch("inventory.models.MAX_IMAGE_PIXELS", 1000):
            self.assert_refused(picture(), "invalid_image")

    def test_a_file_is_needed(self):
        response = self.as_user(self.anna).put(URL, {}, format="multipart")
        self.assertEqual((response.status_code, response.data["code"]), (400, "file_required"))
        response = self.as_user(self.anna).put(URL, {"image": "https://example.test/me.jpg"}, format="multipart")
        self.assertEqual((response.status_code, response.data["code"]), (400, "file_required"))


class StoredFileTests(ProfileImageTestCase):
    def test_new_picture_replaces_the_old_one(self):
        with self.captureOnCommitCallbacks(execute=True):
            first = self.address_of(self.anna)
        with self.captureOnCommitCallbacks(execute=True):
            second = self.address_of(self.anna)
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.stored_files()), 1)

    def test_refused_picture_keeps_the_old_one(self):
        address = self.address_of(self.anna)
        self.upload(self.anna, SimpleUploadedFile("me.jpg", b"text"))
        self.assertEqual(self.as_user(self.anna).get("/api/me/").data["user"]["image"], address)

    def test_failed_save_leaves_no_file(self):
        client = self.as_user(self.anna)
        client.raise_request_exception = False
        with patch.object(CustomUser, "save", side_effect=RuntimeError):
            self.assertEqual(client.put(URL, {"image": picture()}, format="multipart").status_code, 500)
        self.assertEqual(self.stored_files(), [])

    def test_removing(self):
        self.address_of(self.anna)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.as_user(self.anna).delete(URL)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.stored_files(), [])
        self.assertIsNone(self.as_user(self.anna).get("/api/me/").data["user"]["image"])
        # Again, without one.
        self.assertEqual(self.as_user(self.anna).delete(URL).status_code, 204)

    def test_deleted_account(self):
        self.address_of(self.anna)
        with self.captureOnCommitCallbacks(execute=True):
            self.as_user(self.admin).delete(f"/api/users/{self.anna.uuid}/")
        self.assertEqual(self.stored_files(), [])


class BackupTests(TransactionTestCase):
    """The backup reads the database through its own connection, so there must be no open transaction."""

    def test_backup_of_the_instance_has_them(self):
        user = CustomUser.objects.create_user(username="anna", password=CREDENTIAL)
        client = APIClient()
        client.force_login(user)
        with tempfile.TemporaryDirectory() as data, override_settings(DATA_DIR=data, MEDIA_ROOT=f"{data}/media"):
            address = client.put(URL, {"image": picture()}, format="multipart").data["image"]
            with create_instance_backup() as backup, zipfile.ZipFile(io.BytesIO(backup.read())) as archive:
                self.assertIn(address.lstrip("/"), archive.namelist())


class ChangeTests(ProfileImageTestCase):
    def test_needs_a_session(self):
        _, key = UserAPIKey.objects.create_key(name="all", user=self.anna, scope="admin")
        for client in (APIClient(), APIClient(HTTP_AUTHORIZATION=f"Api-Key {key}")):
            self.assertIn(client.put(URL, {"image": picture()}, format="multipart").status_code, (302, 401, 403))
            self.assertIn(client.delete(URL).status_code, (302, 401, 403))
        self.assertEqual(self.stored_files(), [])

    def test_only_administrators_remove_the_picture_of_somebody_else(self):
        self.address_of(self.anna)
        url = f"/api/users/{self.anna.uuid}/image/"
        self.assertEqual(self.as_user(self.ben).delete(url).status_code, 403)
        self.assertEqual(len(self.stored_files()), 1)
        self.assertEqual(self.as_user(self.admin).put(url, {"image": picture()}, format="multipart").status_code, 405)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.as_user(self.admin).delete(url).status_code, 204)
        self.assertEqual(self.stored_files(), [])


class AccessTests(ProfileImageTestCase):
    def status(self, user, address):
        return self.as_user(user).get(address).status_code

    def test_people_in_a_shared_inventory_and_administrators_see_it(self):
        address = self.address_of(self.anna)
        for user in (self.anna, self.ben, self.admin):
            self.assertEqual(self.status(user, address), 200, user)
        self.assertEqual(self.status(self.carla, address), 404)
        self.assertNotEqual(APIClient().get(address).status_code, 200)

    def test_is_sent_as_a_picture_that_only_the_browser_keeps(self):
        response = self.as_user(self.ben).get(self.address_of(self.anna))
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertTrue(response["Content-Disposition"].startswith("inline"))
        self.assertIn("private", response["Cache-Control"])

    def test_somebody_who_left_no_longer_sees_it(self):
        address = self.address_of(self.anna)
        self.ben.inventories.clear()
        self.assertEqual(self.status(self.ben, address), 404)

    def test_other_files_in_the_folder_are_not_sent(self):
        address = self.address_of(self.anna)
        with open(os.path.join(self.media, "profile_images", "left.jpg"), "wb") as file:
            file.write(b"left over")
        self.assertEqual(self.status(self.admin, "/media/profile_images/left.jpg"), 404)
        self.assertEqual(self.status(self.admin, address.replace("profile_images/", "profile_images/../profile_images/")), 404)

    def test_who_gets_the_address(self):
        address = self.address_of(self.anna)
        own = self.as_user(self.anna)
        self.assertEqual(own.get("/api/me/").data["user"]["image"], address)
        self.assertEqual(own.get("/api/sidebar/").data["user"]["image"], address)
        users = self.as_user(self.admin).get("/api/users/").data
        self.assertEqual({user["username"]: user["image"] for user in users}["anna"], address)

    @override_settings(ALLOW_INVENTORY_USER_INVITES=True)
    def test_members_page(self):
        anna, carla = self.address_of(self.anna), self.address_of(self.carla)
        data = self.as_user(self.ben).get(f"/api/inventories/{self.workshop.pk}/members/").data
        self.assertEqual({user["username"]: user["image"] for user in data["members"]}, {"anna": anna, "ben": None})
        # Ben may invite Carla, but shares no inventory with her yet.
        self.assertIsNone({user["username"]: user["image"] for user in data["available_users"]}["carla"])
        added = self.as_user(self.ben).post(f"/api/inventories/{self.workshop.pk}/members/", {"user_uuid": str(self.carla.uuid)})
        self.assertEqual(added.data["image"], carla)

    def test_member_list_asks_once(self):
        url = f"/api/inventories/{self.workshop.pk}/members/"
        client = self.as_user(self.ben)

        def queries():
            with CaptureQueriesContext(connection) as counted:
                client.get(url)
            return len(counted)

        self.address_of(self.anna)
        queries()  # the first one also reads settings that are remembered
        before = queries()
        for number in range(5):
            self.address_of(self.make_user(f"member{number}", self.workshop))
        self.assertEqual(queries(), before)


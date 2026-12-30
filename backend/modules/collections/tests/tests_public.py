import io
import tempfile
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings
from inventory.models import Inventory, InventoryEntry

from ..models import Collection, CollectionEntry, EditMode
from ..serializers import CollectionSerializer
from ..views import CollectionViewSet
from .tests import CollectionTestCase

NOT_FOUND_BODY = {"detail": "Not found.", "code": "not_found", "error": "Not found."}
GPS_IFD = 0x8825
ORIENTATION = 0x0112


def photo(name="photo.jpg", size=(40, 20), **options):
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format="PNG" if name.endswith(".png") else "JPEG", **options)
    return SimpleUploadedFile(name, buffer.getvalue())


def photo_with_location(size=(40, 20)):
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    exif[0x010E] = "SECRET garage"
    exif.get_ifd(GPS_IFD).update({1: "N", 2: (52.0, 30.0, 0.0), 3: "E", 4: (13.0, 24.0, 0.0)})
    return photo(size=size, exif=exif, comment=b"SECRET comment", xmp=b"<x>SECRET xmp</x>")


class PublicTestCase(CollectionTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()  # throttle counters
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)

        self.drill.image = photo()
        self.drill.save()
        self.collection = self.make_collection(description="Ask me", cover=photo("cover.png"))
        self.item = CollectionEntry.objects.create(collection=self.collection, entry=self.drill)
        CollectionEntry.objects.create(collection=self.collection, entry=self.box)
        self.visitor = APIClient()

    def publish(self):
        response = self.as_user(self.owner).put(self.url(self.collection, "public/"))
        self.assertEqual(response.status_code, 200, response.data)
        self.collection.refresh_from_db()
        return self.collection.public_token

    def view(self, token=None):
        return self.visitor.get(f"/api/collections/public/{token or self.collection.public_token}/")

    def assert_not_found(self, *urls):
        for url in urls:
            response = self.visitor.get(url)
            self.assertEqual(response.status_code, 404, url)
            self.assertEqual(response.json(), NOT_FOUND_BODY)

    def image_urls(self):
        """The view, the cover and the drill's photo, checked to work."""
        data = self.view().data
        urls = [f"/api/collections/public/{self.collection.public_token}/", data["cover"],
                next(entry["photos"][0] for entry in data["entries"] if entry["name"] == "Drill")]
        for url in urls:
            self.assertEqual(self.visitor.get(url).status_code, 200, url)
        return urls


class PublicViewTests(PublicTestCase):
    def test_off_by_default(self):
        data = self.as_user(self.owner).get(self.url(self.collection)).data
        self.assertEqual((data["is_public"], data["public_token"], data["has_public_link"]), (False, None, False))
        self.assert_not_found("/api/collections/public/None/", "/api/collections/public/unknown/")

    def test_shows_only_the_agreed_fields(self):
        token = self.publish()
        response = self.view()
        self.assertEqual(response.status_code, 200)
        ids = {item.entry.name: str(item.public_id) for item in self.collection.items.select_related("entry")}
        self.assertEqual(response.json(), {
            "name": "Power tools",
            "description": "Ask me",
            "cover": f"/api/collections/public/{token}/cover/",
            "entries": [
                {"id": ids["Bits"], "name": "Bits", "photos": [], "availability": None,
                 "can_choose_quantity": False, "offer": None, "manufacturer": None, "category": None, "tags": [], "area": None,
                 "quantity": None, "identifier": None, "group": None, "note": ""},
                {"id": ids["Drill"], "name": "Drill",
                 "photos": [f"/api/collections/public/{token}/entries/{ids['Drill']}/image/"],
                 "availability": None, "can_choose_quantity": False, "offer": None,
                 "manufacturer": None, "category": None, "tags": [], "area": None,
                 "quantity": None, "identifier": None, "group": None, "note": ""},
            ],
            "kits": [],
            "requests": None,
            "offers": None,
            "areas": [],
            "start_view": "cards",
        })
        body = response.content.decode()
        for private in (self.drill.uuid, self.drill.identifier, self.drill.image.name, self.inventory.uuid,
                        self.inventory.identifier, self.inventory.name, self.collection.uuid, self.owner.username,
                        self.owner.uuid, self.area.name, self.shelf.name):
            self.assertNotIn(str(private), body)

    def test_responses_are_not_stored_or_indexed(self):
        self.publish()
        for url in self.image_urls():
            response = self.visitor.get(url)
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertEqual(response["X-Robots-Tag"], "noindex")

    def test_visitors_cannot_write(self):
        token = self.publish()
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.visitor, method)(f"/api/collections/public/{token}/").status_code, 405)
        self.assertIn(self.visitor.get(self.url(self.collection)).status_code, (401, 403))
        self.assertIn(self.visitor.get(self.url(self.collection, "cover/")).status_code, (401, 403))

    def test_unpublishing_closes_the_view_and_the_images(self):
        self.publish()
        urls = self.image_urls()
        response = self.as_user(self.owner).delete(self.url(self.collection, "public/"))
        self.assertFalse(response.data["is_public"])
        self.assert_not_found(*urls)

    def test_publishing_again_keeps_the_link(self):
        token = self.publish()
        self.as_user(self.owner).delete(self.url(self.collection, "public/"))
        self.assertEqual(self.publish(), token)
        self.assertEqual(self.view(token).status_code, 200)

    def test_hidden_entry_and_its_photo_are_not_public(self):
        self.publish()
        photo_url = self.image_urls()[2]
        url = self.url(self.collection, f"entries/{self.drill.uuid}/")
        response = self.as_user(self.owner).patch(url, {"hidden": True}, format="json")
        self.assertEqual({entry["name"]: entry["hidden"] for entry in response.data["entries"]},
                         {"Drill": True, "Bits": False})
        self.assertEqual([entry["name"] for entry in self.view().data["entries"]], ["Bits"])
        self.assert_not_found(photo_url)
        # Members still see it.
        self.assertEqual(len(self.as_user(self.member).get(self.url(self.collection)).data["entries"]), 2)

        self.as_user(self.owner).patch(url, {"hidden": False}, format="json")
        self.assertEqual(self.visitor.get(photo_url).status_code, 200)

    def test_removed_entry_and_its_photo_are_not_public(self):
        self.publish()
        photo_url = self.image_urls()[2]
        self.as_user(self.member).delete(self.url(self.collection, f"entries/{self.drill.uuid}/"))
        self.assertEqual([entry["name"] for entry in self.view().data["entries"]], ["Bits"])
        self.assert_not_found(photo_url)

    def test_entry_moved_to_another_inventory_is_not_public(self):
        self.publish()
        photo_url = self.image_urls()[2]
        InventoryEntry.objects.filter(pk=self.drill.pk).update(inventory=self.other_inventory, parent=None)
        self.assertEqual([entry["name"] for entry in self.view().data["entries"]], ["Bits"])
        self.assert_not_found(photo_url)

    def test_photo_of_another_collection_is_not_reachable(self):
        self.publish()
        private = self.make_collection(name="Private")
        item = CollectionEntry.objects.create(collection=private, entry=self.drill)
        self.assert_not_found(
            f"/api/collections/public/{self.collection.public_token}/entries/{item.public_id}/image/",
            f"/api/collections/public/{self.collection.public_token}/entries/{self.drill.uuid}/image/",
        )

    def test_missing_images_are_404(self):
        token = self.publish()
        _, cover_url, photo_url = self.image_urls()
        self.drill.image.storage.delete(self.drill.image.name)
        self.as_user(self.owner).delete(self.url(self.collection, "cover/"))
        self.assertIsNone(self.view(token).data["cover"])
        self.assert_not_found(cover_url, photo_url)

    def test_disabled_module_is_404(self):
        self.publish()
        urls = self.image_urls()
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        for url in urls:
            self.assertEqual(self.visitor.get(url).status_code, 404)

    def test_more_photos_than_the_general_anonymous_rate(self):
        self.publish()
        photo_url = self.image_urls()[2]
        for _ in range(70):
            self.assertEqual(self.visitor.get(photo_url).status_code, 200)


class PublicImageTests(PublicTestCase):
    def open_image(self, url):
        response = self.visitor.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"SECRET", response.content)
        return response, Image.open(io.BytesIO(response.content))

    def test_photo_metadata_is_removed_and_the_orientation_kept(self):
        # Photos from before uploads were cleaned still have it. save() would remove it.
        image = photo_with_location()
        self.drill.image.save(image.name, image, save=False)
        type(self.drill).objects.filter(pk=self.drill.pk).update(
            image=self.drill.image.name, image_is_clean=False, image_small="",
        )
        with self.drill.image.open("rb") as stored:
            self.assertIn(b"SECRET garage", stored.read())  # Otherwise this test would prove nothing.
        self.publish()
        response, image = self.open_image(self.image_urls()[2])
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertEqual(dict(image.getexif()), {})
        self.assertEqual(image.size, (20, 40))

    def test_cover_metadata_is_removed(self):
        text = PngInfo()
        text.add_text("Comment", "SECRET text")
        self.collection.cover = photo("cover.png", pnginfo=text)
        self.collection.save()
        self.publish()
        response, image = self.open_image(self.image_urls()[1])
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(image.info, {})

    def test_large_photo_is_scaled_down(self):
        self.drill.image = photo(size=(4000, 2000))
        self.drill.save()
        self.publish()
        self.assertEqual(self.open_image(self.image_urls()[2])[1].size, (1600, 800))

    def test_other_color_modes(self):
        self.publish()
        photo_url = self.image_urls()[2]
        for mode, image_format in (("L", "JPEG"), ("CMYK", "JPEG"), ("RGBA", "PNG"), ("P", "PNG"), ("I;16", "PNG")):
            with self.subTest(mode=mode):
                buffer = io.BytesIO()
                Image.new(mode, (8, 8)).save(buffer, format=image_format)
                self.drill.image = SimpleUploadedFile(f"a.{image_format.lower()}", buffer.getvalue())
                self.drill.save()
                self.open_image(photo_url)


class PublicPermissionTests(PublicTestCase):
    def test_only_the_owner_in_both_modes(self):
        self.publish()
        client = self.as_user(self.member)
        for mode in (EditMode.SHARED, EditMode.OWNER):
            Collection.objects.filter(pk=self.collection.pk).update(edit_mode=mode)
            with self.subTest(mode=mode):
                for response in (
                    client.put(self.url(self.collection, "public/")),
                    client.delete(self.url(self.collection, "public/")),
                    client.post(self.url(self.collection, "public/new-link/")),
                    client.patch(self.url(self.collection, f"entries/{self.drill.uuid}/"), {"hidden": True},
                                 format="json"),
                ):
                    self.assert_code(response, 403, "collection_owner_only")
        self.assertEqual(self.as_user(self.stranger).put(self.url(self.collection, "public/")).status_code, 404)
        self.assertEqual(len(self.view().data["entries"]), 2)

    def test_patch_on_the_collection_does_not_publish(self):
        self.as_user(self.owner).patch(self.url(self.collection), {"is_public": True, "public_token": "x"},
                                       format="json")
        self.collection.refresh_from_db()
        self.assertEqual((self.collection.is_public, self.collection.public_token), (False, None))

    def test_new_link_replaces_the_old_one(self):
        old = self.publish()
        urls = self.image_urls()
        new = self.as_user(self.owner).post(self.url(self.collection, "public/new-link/")).data["public_token"]
        self.assertNotEqual(new, old)
        self.assert_not_found(*urls)
        self.assertEqual(self.view(new).status_code, 200)

    def test_publishing_does_not_bring_back_a_link_replaced_meanwhile(self):
        old = self.publish()
        check_is_owner = CollectionViewSet.check_is_owner

        def replace_link_first(view, collection):
            check_is_owner(view, collection)
            Collection.objects.filter(pk=collection.pk).update(public_token="replaced")

        with patch.object(CollectionViewSet, "check_is_owner", replace_link_first):
            response = self.as_user(self.owner).put(self.url(self.collection, "public/"))
        self.assertEqual(response.data["public_token"], "replaced")
        self.assert_not_found(f"/api/collections/public/{old}/")

    def test_members_see_the_link_only_while_it_works(self):
        token = self.publish()
        data = self.as_user(self.member).get(self.url(self.collection)).data
        self.assertEqual((data["is_public"], data["public_token"]), (True, token))
        self.as_user(self.owner).delete(self.url(self.collection, "public/"))
        self.assertEqual(self.as_user(self.owner).get(self.url(self.collection)).data["public_token"], token)
        data = self.as_user(self.member).get(self.url(self.collection)).data
        self.assertEqual((data["is_public"], data["public_token"], data["has_public_link"]), (False, None, True))

    def test_hiding_checks_its_input(self):
        client = self.as_user(self.owner)
        url = self.url(self.collection, f"entries/{self.drill.uuid}/")
        self.assertEqual(client.patch(url, {}, format="json").status_code, 400)
        self.assertEqual(client.patch(self.url(self.collection, f"entries/{self.foreign.uuid}/"), {"hidden": True},
                                      format="json").status_code, 404)

    def test_editing_does_not_undo_a_simultaneous_unpublish(self):
        self.publish()
        stale = Collection.objects.get(pk=self.collection.pk)
        self.as_user(self.owner).delete(self.url(self.collection, "public/"))
        CollectionSerializer().update(stale, {"name": "Renamed"})
        self.collection.refresh_from_db()
        self.assertEqual((self.collection.name, self.collection.is_public), ("Renamed", False))

    def test_stays_public_when_passed_on(self):
        self.publish()
        self.as_user(self.owner).post(self.url(self.collection, "transfer/"), {"owner": str(self.member.uuid)},
                                      format="json")
        self.assertEqual(self.view().status_code, 200)


class PublicWithoutOwnerTests(PublicTestCase):
    def take_over(self, **payload):
        response = self.as_user(self.member).post(self.url(self.collection, "take-over/"), payload, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_private_when_the_owner_leaves(self):
        self.publish()
        urls = self.image_urls()
        self.inventory.users.remove(self.owner)
        self.assert_not_found(*urls)
        data = self.as_user(self.member).get(self.url(self.collection)).data
        self.assertEqual((data["is_public"], data["public_token"], data["has_public_link"]), (False, None, True))

    def test_private_when_the_owner_is_deleted(self):
        self.publish()
        urls = self.image_urls()
        self.owner.delete()
        self.assert_not_found(*urls)

    def test_take_over_with_the_old_link(self):
        token = self.publish()
        self.inventory.users.remove(self.owner)
        data = self.take_over(keep_link=True)
        self.assertEqual((data["is_public"], data["public_token"]), (False, token))
        self.assertEqual(self.view(token).status_code, 404)
        self.as_user(self.member).put(self.url(self.collection, "public/"))
        self.assertEqual(self.view(token).status_code, 200)

    def test_take_over_loses_against_an_owner_who_comes_back_after_the_check(self):
        token = self.publish()
        # As if the owner had been gone when the request asked, and is back when it writes.
        with patch.object(Collection, "current_owner_id", return_value=None):
            response = self.as_user(self.member).post(self.url(self.collection, "take-over/"), {}, format="json")
        self.assert_code(response, 409, "collection_has_owner")
        self.collection.refresh_from_db()
        self.assertEqual((self.collection.owner, self.collection.is_public), (self.owner, True))
        self.assertEqual(self.view(token).status_code, 200)

    def test_take_over_drops_the_old_link_by_default(self):
        token = self.publish()
        self.inventory.users.remove(self.owner)
        data = self.take_over()
        self.assertEqual((data["is_public"], data["public_token"], data["has_public_link"]), (False, None, False))
        new = self.as_user(self.member).put(self.url(self.collection, "public/")).data["public_token"]
        self.assertNotEqual(new, token)
        self.assertEqual(self.view(token).status_code, 404)
        self.assertEqual(self.view(new).status_code, 200)


class PublicIdMigrationTests(TransactionTestCase):
    def test_existing_entries_get_different_ids(self):
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(
            MigrationExecutor(connection).loader.graph.leaf_nodes()))
        executor = MigrationExecutor(connection)
        executor.migrate([("collections", "0001_initial")])
        apps = executor.loader.project_state([("collections", "0001_initial")]).apps
        # The tables of the inventory stay as they are now, so its rows come from the current models.
        inventory = Inventory.objects.create(name="Old")
        collection = apps.get_model("collections", "Collection").objects.create(inventory_id=inventory.pk, name="Old")
        for number in range(3):
            entry = InventoryEntry.objects.create(name=f"Entry {number}", inventory=inventory, type="article")
            apps.get_model("collections", "CollectionEntry").objects.create(collection=collection, entry_id=entry.pk)

        executor = MigrationExecutor(connection)
        executor.migrate([("collections", "0002_public_view")])
        # The models as they were then, since later migrations add columns.
        apps = executor.loader.project_state([("collections", "0002_public_view")]).apps
        items = apps.get_model("collections", "CollectionEntry").objects.all()
        self.assertEqual(len({item.public_id for item in items}), 3)
        self.assertFalse(any(item.hidden for item in items))
        self.assertFalse(apps.get_model("collections", "Collection").objects.get().is_public)

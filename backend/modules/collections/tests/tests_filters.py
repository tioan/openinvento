"""Further photos, manufacturer, category and tags in the public view: nothing is public until members choose it."""

import io

from django.db import connection
from django.test.utils import CaptureQueriesContext
from PIL import Image

from account_auth.models import InstanceSettings
from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    EntryPhoto,
    InventoryEntry,
    Tag,
)
from modules.loans.models import Kit, KitItem

from ..models import CollectionEntry, CollectionKit
from .tests_public import NOT_FOUND_BODY, PublicTestCase, photo


class PhotoTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        self.publish()

    def add_photo(self, entry=None, **fields):
        return EntryPhoto.objects.create(entry=entry or self.drill, image=photo(size=(1200, 600)), **fields)

    def entry(self, name="Drill"):
        return next(entry for entry in self.view().json()["entries"] if entry["name"] == name)

    def address(self, item=None, photo_id=None):
        path = f"photos/{photo_id}/" if photo_id else "image/"
        return f"/api/collections/public/{self.collection.public_token}/entries/{(item or self.item).public_id}/{path}"

    def test_the_image_comes_first_and_then_the_public_ones_in_their_order(self):
        second = self.add_photo(position=1, is_public=True)
        first = self.add_photo(position=0, is_public=True)
        hidden = self.add_photo(position=2)

        photos = self.entry()["photos"]

        self.assertEqual(photos, [self.address(), self.address(photo_id=first.pk), self.address(photo_id=second.pk)])
        self.assertNotIn(str(hidden.pk), self.view().content.decode())
        for url in photos:
            response = self.visitor.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertNotIn("Content-Disposition", response)

    def test_further_photos_do_not_need_an_image(self):
        self.drill.image = None
        self.drill.save()
        shown = self.add_photo(is_public=True)
        self.assertEqual(self.entry()["photos"], [self.address(photo_id=shown.pk)])
        self.assertEqual(self.entry("Bits")["photos"], [])

    def test_small_versions(self):
        self.drill.image = photo(size=(1200, 600))
        self.drill.save()
        shown = self.add_photo(is_public=True)
        for url in (self.address(), self.address(photo_id=shown.pk)):
            for query, width in (("", 1200), ("?small=1", 480)):
                with Image.open(io.BytesIO(self.visitor.get(url + query).content)) as image:
                    self.assertEqual(image.width, width, url + query)

    def test_other_photos_get_the_same_404(self):
        other = CollectionEntry.objects.get(entry=self.box)
        hidden, shown = self.add_photo(), self.add_photo(is_public=True)
        for url in (self.address(photo_id=hidden.pk), self.address(photo_id=hidden.pk) + "?small=1",
                    self.address(other, shown.pk), self.address(photo_id=self.drill.pk)):
            with self.subTest(url=url):
                response = self.visitor.get(url)
                self.assertEqual((response.status_code, response.json()), (404, NOT_FOUND_BODY))
        url = self.address(photo_id=shown.pk)
        self.assertEqual(self.visitor.get(url).status_code, 200)
        CollectionEntry.objects.filter(pk=self.item.pk).update(hidden=True)
        self.assertEqual(self.visitor.get(url).status_code, 404)
        CollectionEntry.objects.filter(pk=self.item.pk).update(hidden=False)
        self.as_user(self.owner).delete(self.url(self.collection, "public/"))
        self.assertEqual(self.visitor.get(url).status_code, 404)


class FiltersTestCase(PublicTestCase):
    """The drill has everything, the saw is hidden. "Advertised" and "Attic finds" are internal."""

    def setUp(self):
        super().setUp()
        inventory = self.inventory
        self.tools = ArticleCategory.objects.create(inventory=inventory, name="Hand tools")
        self.attic = ArticleCategory.objects.create(inventory=inventory, name="Attic finds")
        self.boxed = Tag.objects.create(inventory=inventory, name="Original box")
        self.internal = Tag.objects.create(inventory=inventory, name="Advertised")
        self.field = CategoryField.objects.get(inventory=inventory, category=None, key="manufacturer")
        self.describe(self.drill, self.tools, " Bessey  Tools ", self.boxed, self.internal)
        self.saw = InventoryEntry.objects.create(name="Saw", inventory=inventory, type="article", identifier="SAW1")
        self.describe(self.saw, self.attic, "Unknown", self.internal)
        self.hidden = CollectionEntry.objects.create(collection=self.collection, entry=self.saw, hidden=True)
        self.publish()

    def describe(self, entry, category, manufacturer, *tags):
        entry.category = category
        entry.save()
        entry.tags.set(tags)
        ArticleFieldValue.objects.create(entry=entry, field=self.field, value=manufacturer)

    def change(self, status=200, user=None, **changes):
        response = self.as_user(user or self.owner).patch(self.url(self.collection, "public/filters/"), changes, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def values(self, name="Drill"):
        entry = next(entry for entry in self.view().json()["entries"] if entry["name"] == name)
        return entry["manufacturer"], entry["category"], entry["tags"]

    def settings(self, user=None):
        return self.as_user(user or self.owner).get(self.url(self.collection)).json()["filter_settings"]


class ReleaseTests(FiltersTestCase):
    def test_nothing_is_public_at_first(self):
        self.assertEqual(self.values(), (None, None, []))
        body = self.view().content.decode()
        for secret in ("Bessey", "Hand tools", "Attic", "Original box", "Advertised"):
            self.assertNotIn(secret, body)

    def test_each_one_is_released_on_its_own(self):
        self.change(show_manufacturer=True)
        self.assertEqual(self.values(), ("Bessey Tools", None, []))
        self.change(show_manufacturer=False, public_categories=[self.tools.pk])
        self.assertEqual(self.values(), (None, "Hand tools", []))
        self.change(public_categories=[], public_tags=[self.boxed.pk])
        self.assertEqual(self.values(), (None, None, ["Original box"]))
        self.assertEqual(self.values("Bits"), (None, None, []))

    def test_what_is_not_released_leaves_no_trace(self):
        CollectionEntry.objects.filter(pk=self.hidden.pk).update(hidden=False)
        self.change(public_categories=[self.tools.pk], public_tags=[self.boxed.pk])
        self.assertEqual(self.values("Saw"), (None, None, []))
        body = self.view().content.decode()
        for secret in ("Attic", "Advertised", "Unknown", self.attic.pk, self.internal.pk, self.tools.pk, self.boxed.pk):
            self.assertNotIn(str(secret), body)

    def test_a_hidden_entry_gives_away_nothing_in_a_kit_either(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["collections", "loans"]
        settings.save()
        kit = Kit.objects.create(inventory=self.inventory, name="Site kit")
        for entry in (self.drill, self.saw):
            KitItem.objects.create(kit=kit, entry=entry, quantity=1)
        CollectionKit.objects.create(collection=self.collection, kit_id=kit.pk)
        self.change(show_manufacturer=True, public_categories=[self.tools.pk, self.attic.pk], public_tags=[self.boxed.pk])

        response = self.view()

        self.assertEqual(response.json()["kits"][0]["items"], [
            {"name": "Drill", "quantity": 1, "entry": str(self.item.public_id)},
            {"name": "Saw", "quantity": 1, "entry": None},
        ])
        for secret in ("Attic", "Unknown", self.hidden.public_id, self.saw.pk):
            self.assertNotIn(str(secret), response.content.decode())

    def test_other_collections_keep_their_own_choice(self):
        other = self.make_collection(name="Other", is_public=True, public_token="other-token")
        CollectionEntry.objects.create(collection=other, entry=self.drill)
        self.change(show_manufacturer=True, public_categories=[self.tools.pk], public_tags=[self.boxed.pk])
        entry = self.view("other-token").json()["entries"][0]
        self.assertEqual((entry["manufacturer"], entry["category"], entry["tags"]), (None, None, []))

    def test_queries_do_not_grow_with_the_entries(self):
        self.change(show_manufacturer=True, public_categories=[self.tools.pk], public_tags=[self.boxed.pk])
        with CaptureQueriesContext(connection) as before:
            self.view()
        count = len(before)  # Later requests forget the queries.
        for number in range(3):
            entry = InventoryEntry.objects.create(name=f"New {number}", inventory=self.inventory, type="article")
            self.describe(entry, self.tools, "Ikea", self.boxed)
            EntryPhoto.objects.create(entry=entry, image=photo(), is_public=True)
            CollectionEntry.objects.create(collection=self.collection, entry=entry)
        with self.assertNumQueries(count):
            self.view()


class SettingsTests(FiltersTestCase):
    def test_the_owner_sees_what_the_visible_entries_have(self):
        settings = self.settings()
        self.assertEqual(settings, {
            "show_manufacturer": False,
            "public_categories": [],
            "public_tags": [],
            "public_areas": [],
            "choices": {
                "manufacturers": 1,
                "categories": [{"uuid": str(self.tools.pk), "name": "Hand tools", "count": 1}],
                "tags": [
                    {"uuid": str(self.internal.pk), "name": "Advertised", "count": 1},
                    {"uuid": str(self.boxed.pk), "name": "Original box", "count": 1},
                ],
                "areas": [{"uuid": str(self.area.pk), "name": "Garage", "parent": None, "count": 2}],
            },
        })

    def test_what_is_released_can_always_be_taken_back(self):
        self.change(public_categories=[self.attic.pk], public_tags=[self.boxed.pk])
        CollectionEntry.objects.filter(entry=self.drill).delete()
        choices = self.settings()["choices"]
        self.assertEqual([(choice["name"], choice["count"]) for choice in choices["categories"]], [("Attic finds", 0)])
        self.assertEqual([(choice["name"], choice["count"]) for choice in choices["tags"]], [("Original box", 0)])

    def test_only_the_owner_sees_and_changes_them(self):
        response = self.change(403, user=self.member, show_manufacturer=True)
        self.assertEqual(response["code"], "collection_owner_only")
        self.assertIsNone(self.settings(self.member))
        self.change(404, user=self.stranger, show_manufacturer=True)
        self.assertEqual(self.values(), (None, None, []))

    def test_nothing_of_another_inventory(self):
        category = ArticleCategory.objects.create(inventory=self.other_inventory, name="Theirs")
        tag = Tag.objects.create(inventory=self.other_inventory, name="Theirs")
        self.change(400, public_categories=[self.tools.pk, category.pk])
        self.change(400, public_tags=[tag.pk], show_manufacturer=True)
        settings = self.settings()
        self.assertEqual((settings["show_manufacturer"], settings["public_categories"], settings["public_tags"]), (False, [], []))

    def test_other_changes_keep_the_choice(self):
        self.change(public_tags=[self.boxed.pk], public_categories=[self.tools.pk])
        self.as_user(self.owner).patch(self.url(self.collection), {"name": "Renamed"}, format="json")
        self.change(show_manufacturer=True)
        self.assertEqual(self.values(), ("Bessey Tools", "Hand tools", ["Original box"]))

    def test_whoever_takes_the_collection_over_releases_again(self):
        self.change(show_manufacturer=True, public_tags=[self.boxed.pk], public_categories=[self.tools.pk])
        self.inventory.users.remove(self.owner)
        client = self.as_user(self.member)
        response = client.post(self.url(self.collection, "take-over/"), {"keep_link": True}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        client.put(self.url(self.collection, "public/"))
        self.assertEqual(self.values(), (None, None, []))

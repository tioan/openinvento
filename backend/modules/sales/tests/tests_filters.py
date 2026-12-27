"""Manufacturer, category and tags on the public sales page: nothing is public until the owner releases it."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    InventoryEntry,
    Tag,
)

from ..models import SalesSettings
from .tests_public import PublicTestCase


class FiltersTestCase(PublicTestCase):
    """The clamp has everything, the hammer nothing. "Advertised" and "Attic finds" are internal."""

    def setUp(self):
        super().setUp()
        inventory = self.inventory
        self.hammer = InventoryEntry.objects.create(name="Hammer", inventory=inventory, type="article")
        self.offer(entry=self.hammer, price="3")
        self.tools = ArticleCategory.objects.create(inventory=inventory, name="Tools")
        self.attic = ArticleCategory.objects.create(inventory=inventory, name="Attic finds")
        self.boxed = Tag.objects.create(inventory=inventory, name="Original box")
        self.internal = Tag.objects.create(inventory=inventory, name="Advertised")
        self.field = CategoryField.objects.get(inventory=inventory, category=None, key="manufacturer")
        self.article.category = self.tools
        self.article.save()
        self.article.tags.set([self.boxed, self.internal])
        self.make(self.article, " Bessey  Tools ")
        self.publish()

    def make(self, entry, manufacturer, field=None):
        ArticleFieldValue.objects.create(entry=entry, field=field or self.field, value=manufacturer)

    def change(self, status=200, **changes):
        response = self.client.patch(self.url(), changes, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def values(self, name="Clamp"):
        offer = next(offer for offer in self.seen()["offers"] if offer["name"] == name)
        return offer["manufacturer"], offer["category"], offer["tags"]


class ReleaseTests(FiltersTestCase):
    def test_nothing_is_public_at_first(self):
        self.assertEqual(self.values(), (None, None, []))
        body = self.view().content.decode()
        for secret in ("Bessey", "Tools", "Attic", "Original box", "Advertised"):
            self.assertNotIn(secret, body)

    def test_each_one_is_released_on_its_own(self):
        self.change(show_manufacturer=True)
        self.assertEqual(self.values(), ("Bessey Tools", None, []))
        self.change(show_manufacturer=False, public_categories=[self.tools.pk])
        self.assertEqual(self.values(), (None, "Tools", []))
        self.change(public_categories=[], public_tags=[self.boxed.pk])
        self.assertEqual(self.values(), (None, None, ["Original box"]))
        self.assertEqual(self.values("Hammer"), (None, None, []))

    def test_what_is_not_released_leaves_no_trace(self):
        self.hammer.category = self.attic
        self.hammer.save()
        self.hammer.tags.set([self.internal])
        self.make(self.hammer, "Unknown")
        self.change(public_categories=[self.tools.pk], public_tags=[self.boxed.pk])
        self.assertEqual(self.values("Hammer"), (None, None, []))
        body = self.view().content.decode()
        for secret in ("Attic", "Advertised", "Unknown", self.attic.pk, self.internal.pk, self.tools.pk, self.boxed.pk):
            self.assertNotIn(str(secret), body)

    def test_new_ones_stay_private_and_deleted_ones_disappear(self):
        self.change(public_categories=[self.tools.pk], public_tags=[self.boxed.pk])
        self.article.tags.add(Tag.objects.create(inventory=self.inventory, name="New one"))
        self.assertEqual(self.values()[2], ["Original box"])
        self.boxed.delete()
        self.tools.delete()
        self.assertEqual(self.values(), (None, None, []))

    def test_an_article_that_is_only_sold_in_a_kit_and_the_names_in_it(self):
        self.saw.category = self.attic
        self.saw.save()
        self.offer(price="5", only_in_kits=True)
        self.change(public_categories=[self.tools.pk, self.attic.pk])
        self.assertEqual(self.values()[1], "Tools")
        # The saw isn't on the page itself, so nothing but its name is.
        self.assertNotIn("Attic", self.view().content.decode())


class ManufacturerTests(FiltersTestCase):
    def setUp(self):
        super().setUp()
        self.change(show_manufacturer=True)

    def test_the_field_of_the_category_wins_and_others_do_not_count(self):
        own = CategoryField.objects.create(
            inventory=self.inventory, category=self.tools, key="manufacturer", label="Manufacturer",
        )
        other = CategoryField.objects.create(
            inventory=self.inventory, category=self.attic, key="manufacturer", label="Manufacturer",
        )
        self.make(self.article, "Left over", other)
        self.assertEqual(self.values()[0], "Bessey Tools")
        self.make(self.article, "Own", own)
        self.assertEqual(self.values()[0], "Own")

    def test_empty_and_other_types_count_as_none(self):
        for value in ("", "  ", None, 5, True, ["x"]):
            ArticleFieldValue.objects.filter(entry=self.article).update(value=value)
            self.assertIsNone(self.values()[0], value)

    def test_other_fields_are_never_public(self):
        serial = CategoryField.objects.create(inventory=self.inventory, key="serial_number", label="Serial number")
        self.make(self.article, "SN-12345", serial)
        self.assertNotIn("SN-12345", self.view().content.decode())


class SettingsTests(FiltersTestCase):
    def test_the_owner_sees_what_can_be_released(self):
        # The default ones, which are the same everywhere.
        ArticleCategory.objects.filter(inventory=self.inventory).exclude(name__in=("Tools", "Attic finds")).delete()
        data = self.client.get(self.url()).json()
        self.assertEqual((data["show_manufacturer"], data["public_categories"], data["public_tags"]), (False, [], []))
        self.assertEqual(data["filter_choices"], {
            "manufacturers": 1,
            "categories": [
                {"uuid": str(self.attic.pk), "name": "Attic finds", "count": 0},
                {"uuid": str(self.tools.pk), "name": "Tools", "count": 1},
            ],
            "tags": [
                {"uuid": str(self.internal.pk), "name": "Advertised", "count": 1},
                {"uuid": str(self.boxed.pk), "name": "Original box", "count": 1},
            ],
            "areas": [],
        })
        # Not what isn't for sale.
        self.client.delete(f"/api/sales/entries/{self.article.pk}/")
        choices = self.client.get(self.url()).json()["filter_choices"]
        self.assertEqual((choices["manufacturers"], choices["categories"][1]["count"], choices["tags"][1]["count"]), (0, 0, 0))

    def test_only_the_owner_changes_them(self):
        self.as_user(self.member)
        self.change(403, show_manufacturer=True)
        self.change(403, public_tags=[self.boxed.pk])
        self.assertIsNone(self.client.get(self.url()).json()["filter_choices"])
        self.assertEqual(self.values(), (None, None, []))

    def test_nothing_of_another_inventory(self):
        category = ArticleCategory.objects.create(inventory=self.other_inventory, name="Theirs")
        tag = Tag.objects.create(inventory=self.other_inventory, name="Theirs")
        self.change(400, public_categories=[self.tools.pk, category.pk])
        self.change(400, public_tags=[tag.pk], show_manufacturer=True)
        sales = SalesSettings.objects.get()
        self.assertEqual((sales.show_manufacturer, sales.public_categories.count(), sales.public_tags.count()), (False, 0, 0))

    def test_other_changes_keep_the_choice(self):
        self.change(public_tags=[self.boxed.pk], public_categories=[self.tools.pk])
        self.change(description="Pick up in the yard")
        self.assertEqual(self.values()[1:], ("Tools", ["Original box"]))


class MemberListTests(FiltersTestCase):
    """The list for members has everything, whatever is released."""

    def listed(self, user):
        self.as_user(user)
        offers = self.client.get(f"/api/sales/inventories/{self.inventory.pk}/offers/").json()
        return {offer["entry_name"]: (offer["manufacturer"], offer["category"], offer["tags"]) for offer in offers}

    def test_members_see_all_values(self):
        for user in (self.user, self.member):
            self.assertEqual(self.listed(user), {
                "Clamp": ("Bessey Tools", "Tools", ["Advertised", "Original box"]),
                "Hammer": (None, None, []),
            })
        # And visitors still none of them.
        self.assertEqual(self.values(), (None, None, []))

    def test_queries_do_not_grow_with_the_offers(self):
        with CaptureQueriesContext(connection) as before:
            self.listed(self.user)
        count = len(before)  # Later requests forget the queries.
        for number in range(3):
            entry = InventoryEntry.objects.create(name=f"New {number}", inventory=self.inventory, type="article", category=self.tools)
            entry.tags.set([self.boxed])
            self.make(entry, "Ikea")
            self.offer(entry=entry, price="1")
        with self.assertNumQueries(count):
            self.listed(self.user)

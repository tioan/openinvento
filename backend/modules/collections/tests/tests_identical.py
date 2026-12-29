"""Identical entries on the public view, see dev-docs/public-identical-entries.md."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    InventoryEntry,
)

from ..models import CollectionEntry
from .tests_public import PublicTestCase


class IdenticalTestCase(PublicTestCase):
    """Besides the drill and the bits, three spotlights, spelled differently, are on the public page."""

    def setUp(self):
        super().setUp()
        self.spots = [self.add("Spotlight"), self.add("spotlight "), self.add(" Spotlight", quantity=2)]
        self.publish()

    def add(self, name, type="article", hidden=False, **kwargs):
        entry = InventoryEntry.objects.create(name=name, inventory=self.inventory, type=type, parent=self.shelf, **kwargs)
        CollectionEntry.objects.create(collection=self.collection, entry=entry, hidden=hidden)
        return entry

    def group_identical(self, value=True, status=200, user=None):
        response = self.as_user(user or self.owner).patch(
            self.url(self.collection, "public/view/"), {"group_identical": value}, format="json",
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def public_entries(self):
        response = self.view()
        self.assertEqual(response.status_code, 200)
        return response.json()["entries"]

    def of(self, entry):
        """What visitors see of an entry: (group, identifier, quantity)."""
        item = self.collection.items.get(entry=entry)
        row = next(row for row in self.public_entries() if row["id"] == str(item.public_id))
        return row["group"], row["identifier"], row["quantity"]

    def groups(self):
        """The names in each group, tidied up and sorted; entries without a twin are left out."""
        found = {}
        for row in self.public_entries():
            if row["group"]:
                found.setdefault(row["group"], []).append(" ".join(row["name"].split()).capitalize())
        return sorted(sorted(names) for names in found.values())


class PublicIdenticalTests(IdenticalTestCase):
    def test_off_at_first(self):
        for row in self.public_entries():
            self.assertEqual((row["group"], row["identifier"], row["quantity"]), (None, None, None))
        body = self.view().content.decode()
        for spot in self.spots:
            self.assertNotIn(spot.identifier, body)

    def test_identical_entries_share_a_group_and_show_their_identifier(self):
        self.group_identical()
        rows = [self.of(spot) for spot in self.spots]
        self.assertEqual(len({group for group, _, _ in rows}), 1)
        self.assertIsNotNone(rows[0][0])
        self.assertEqual([code for _, code, _ in rows], [spot.identifier for spot in self.spots])
        self.assertEqual([quantity for _, _, quantity in rows], [1, 1, 2])

    def test_an_entry_without_a_twin_keeps_its_identifier_private(self):
        self.group_identical()
        self.assertEqual(self.of(self.drill), (None, None, 1))
        self.assertNotIn(self.drill.identifier, self.view().content.decode())

    def test_nothing_of_the_entry_itself_is_public(self):
        self.group_identical()
        body = self.view().content.decode()
        for spot in self.spots:
            self.assertNotIn(str(spot.pk), body)

    def test_type_and_name_tell_entries_apart(self):
        self.add("Spotlight", type="box")
        self.add("Spotlight XL")
        self.group_identical()
        self.assertEqual(self.groups(), [["Spotlight", "Spotlight", "Spotlight"]])

    def test_manufacturer_and_category_tell_entries_apart_released_or_not(self):
        lighting = ArticleCategory.objects.create(inventory=self.inventory, name="Lighting")
        field = CategoryField.objects.get(inventory=self.inventory, category=None, key="manufacturer")
        for entry, maker in ((self.add("Lamp"), "Osram"), (self.add("Lamp"), " OSRAM "), (self.add("Lamp"), "Philips")):
            ArticleFieldValue.objects.create(entry=entry, field=field, value=maker)
        self.add("Lamp")
        self.add("Fan")
        self.add("Fan", category=lighting)
        self.group_identical()
        self.assertEqual(self.groups(), [["Lamp", "Lamp"], ["Spotlight", "Spotlight", "Spotlight"]])
        for row in self.public_entries():
            self.assertEqual((row["manufacturer"], row["category"]), (None, None))

    def test_hidden_entries_do_not_count(self):
        shown = self.add("Cable")
        self.add("Cable", hidden=True)
        self.group_identical()
        self.assertEqual(self.of(shown), (None, None, 1))

    def test_kits_and_names_are_left_as_they_are(self):
        self.group_identical()
        self.assertEqual(
            [row["name"] for row in self.public_entries()],
            sorted(["Bits", "Drill", "Spotlight", "spotlight ", " Spotlight"]),
        )

    def test_switching_off_takes_the_codes_back(self):
        self.group_identical()
        self.group_identical(False)
        self.assertEqual(self.of(self.spots[0]), (None, None, None))

    def test_queries_do_not_grow_with_the_entries(self):
        with CaptureQueriesContext(connection) as before:
            self.view()
        off = len(before)  # Later requests forget the queries.
        self.group_identical()
        with CaptureQueriesContext(connection) as after:
            self.view()
        on = len(after)
        self.assertLessEqual(on, off + 1)
        for _ in range(3):
            self.add("Spotlight")
        with self.assertNumQueries(on):
            self.view()


class IdenticalSettingsTests(IdenticalTestCase):
    def test_the_owner_switches_and_members_see_it(self):
        self.assertFalse(self.as_user(self.owner).get(self.url(self.collection)).json()["group_identical"])
        self.assertTrue(self.group_identical()["group_identical"])
        self.assertTrue(self.as_user(self.member).get(self.url(self.collection)).json()["group_identical"])

    def test_only_the_owner(self):
        self.group_identical(status=403, user=self.member)
        self.group_identical(status=404, user=self.stranger)
        self.assertEqual(self.of(self.spots[0]), (None, None, None))

    def test_whoever_takes_the_collection_over_switches_it_on_again(self):
        self.group_identical()
        self.inventory.users.remove(self.owner)
        client = self.as_user(self.member)
        response = client.post(self.url(self.collection, "take-over/"), {"keep_link": True}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["group_identical"])
        client.put(self.url(self.collection, "public/"))
        self.assertEqual(self.of(self.spots[0]), (None, None, None))

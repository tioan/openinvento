"""Rooms and the start view of the public view, see dev-docs/public-rooms-and-table.md."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import InventoryEntry

from ..models import CollectionEntry
from .tests_public import PublicTestCase


class AreasTestCase(PublicTestCase):
    """The drill and the bits are on a rack in the Garage. A lathe is in a box and a cable inside a meter, both in the
    Studio, which is a room of the Building. A manual lies in the Building itself. "Attic" holds only a hidden entry.
    """

    def setUp(self):
        super().setUp()
        self.building = self.entry("Building", "area")
        self.studio = self.entry("Studio", "area", self.building)
        self.cupboard = self.entry("Cupboard", "box", self.studio)
        self.lathe = self.entry("Lathe", "article", self.cupboard)
        self.meter = self.entry("Meter", "article", self.studio)
        self.cable = self.entry("Cable", "article", self.meter)
        self.manual = self.entry("Manual", "article", self.building)
        self.attic = self.entry("Attic", "area")
        self.trunk = self.entry("Trunk", "article", self.attic)
        for entry in (self.lathe, self.cable, self.manual):
            CollectionEntry.objects.create(collection=self.collection, entry=entry)
        self.hidden = CollectionEntry.objects.create(collection=self.collection, entry=self.trunk, hidden=True)
        self.publish()

    def entry(self, name, type, parent=None):
        return InventoryEntry.objects.create(name=name, inventory=self.inventory, type=type, parent=parent)

    def release(self, *areas, status=200, user=None):
        response = self.as_user(user or self.owner).patch(
            self.url(self.collection, "public/filters/"), {"public_areas": [str(area.pk) for area in areas]},
            format="json",
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def page(self):
        response = self.view()
        self.assertEqual(response.status_code, 200)
        return response.json()

    def rooms(self):
        """{name of the entry: name of its room} and {name of an area: name of the area above it}, as visitors see them."""
        page = self.page()
        names = {area["id"]: area["name"] for area in page["areas"]}
        return (
            {entry["name"]: names.get(entry["area"]) for entry in page["entries"]},
            {area["name"]: names.get(area["parent"]) for area in page["areas"]},
        )

    def settings(self, user=None):
        return self.as_user(user or self.owner).get(self.url(self.collection)).json()["filter_settings"]


class PublicAreaTests(AreasTestCase):
    def test_nothing_is_public_at_first(self):
        page = self.page()
        self.assertEqual(page["areas"], [])
        self.assertEqual({entry["area"] for entry in page["entries"]}, {None})
        body = self.view().content.decode()
        for secret in ("Garage", "Studio", "Building", "Attic", self.studio.pk, self.building.pk, self.area.pk):
            self.assertNotIn(str(secret), body)

    def test_a_released_area_covers_everything_below_it(self):
        self.release(self.studio)
        rooms, areas = self.rooms()
        self.assertEqual(rooms, {
            "Bits": None, "Cable": "Studio", "Drill": None, "Lathe": "Studio", "Manual": None,
        })
        self.assertEqual(areas, {"Studio": None})
        body = self.view().content.decode()
        for secret in ("Building", "Garage", "Attic", self.building.pk, self.studio.pk):
            self.assertNotIn(str(secret), body)

    def test_the_nearest_released_area_wins_and_areas_are_nested(self):
        self.release(self.building, self.studio, self.area)
        rooms, areas = self.rooms()
        self.assertEqual(rooms, {
            "Bits": "Garage", "Cable": "Studio", "Drill": "Garage", "Lathe": "Studio", "Manual": "Building",
        })
        self.assertEqual(areas, {"Building": None, "Studio": "Building", "Garage": None})
        # Parents before their children, siblings by name.
        self.assertEqual([area["name"] for area in self.page()["areas"]], ["Building", "Studio", "Garage"])

    def test_an_area_inside_a_released_one_stays_private(self):
        self.release(self.building)
        rooms, areas = self.rooms()
        self.assertEqual((rooms["Cable"], rooms["Lathe"], areas), ("Building", "Building", {"Building": None}))
        self.assertNotIn("Studio", self.view().content.decode())

    def test_an_area_in_between_that_is_not_released_is_skipped(self):
        floor = self.entry("Floor", "area", self.building)
        lab = self.entry("Lab", "area", floor)
        scope = self.entry("Scope", "article", lab)
        CollectionEntry.objects.create(collection=self.collection, entry=scope)
        self.release(self.building, lab)
        rooms, areas = self.rooms()
        self.assertEqual((rooms["Scope"], areas["Lab"]), ("Lab", "Building"))
        self.assertNotIn("Floor", self.view().content.decode())

    def test_an_area_without_anything_on_the_page_is_not_named(self):
        empty = self.entry("Cellar", "area")
        self.release(empty, self.attic, self.studio)
        self.assertEqual([area["name"] for area in self.page()["areas"]], ["Studio"])
        body = self.view().content.decode()
        for secret in ("Cellar", "Attic", "Trunk"):
            self.assertNotIn(secret, body)

    def test_ids_are_stable_and_no_uuids(self):
        self.release(self.studio)
        first = self.page()["areas"][0]["id"]
        self.assertEqual(self.page()["areas"][0]["id"], first)
        self.assertNotEqual(first.replace("-", ""), self.studio.pk.hex)
        self.assertNotIn(first, self.studio.pk.hex)

    def test_queries_do_not_grow_with_the_entries(self):
        with CaptureQueriesContext(connection) as before:
            self.view()
        unreleased = len(before)  # Later requests forget the queries.
        self.release(self.building, self.studio, self.area)
        with CaptureQueriesContext(connection) as after:
            self.view()
        released = len(after)
        self.assertLessEqual(released, unreleased + 3)
        for number in range(3):
            CollectionEntry.objects.create(
                collection=self.collection, entry=self.entry(f"New {number}", "article", self.cupboard),
            )
        with self.assertNumQueries(released):
            self.view()


class AreaSettingsTests(AreasTestCase):
    def test_the_owner_sees_the_tree_with_counts(self):
        self.release(self.attic)
        settings = self.settings()
        self.assertEqual(settings["public_areas"], [str(self.attic.pk)])
        building, studio = str(self.building.pk), str(self.studio.pk)
        self.assertEqual(settings["choices"]["areas"], [
            # Released, but nothing visitors see is in it: listed, so that it can be taken back.
            {"uuid": str(self.attic.pk), "name": "Attic", "parent": None, "count": 0},
            {"uuid": building, "name": "Building", "parent": None, "count": 3},
            {"uuid": studio, "name": "Studio", "parent": building, "count": 2},
            {"uuid": str(self.area.pk), "name": "Garage", "parent": None, "count": 2},
        ])

    def test_only_areas_of_the_same_inventory(self):
        theirs = InventoryEntry.objects.create(name="Theirs", inventory=self.other_inventory, type="area")
        self.release(theirs, status=400)
        self.release(self.shelf, status=400)
        self.release(self.drill, status=400)
        self.assertEqual(self.settings()["public_areas"], [])

    def test_only_the_owner_releases(self):
        self.assertEqual(self.release(self.studio, status=403, user=self.member)["code"], "collection_owner_only")
        self.release(self.studio, status=404, user=self.stranger)
        self.assertEqual(self.page()["areas"], [])

    def test_a_deleted_or_moved_area_disappears(self):
        cellar = self.entry("Cellar", "area")
        self.release(self.studio, cellar)
        InventoryEntry.objects.filter(pk=self.studio.pk).update(inventory=self.other_inventory)
        self.assertEqual(self.page()["areas"], [])
        cellar.delete()
        self.assertNotIn(str(cellar.pk), [choice["uuid"] for choice in self.settings()["choices"]["areas"]])

    def test_whoever_takes_the_collection_over_releases_again(self):
        self.release(self.studio)
        self.inventory.users.remove(self.owner)
        client = self.as_user(self.member)
        response = client.post(self.url(self.collection, "take-over/"), {"keep_link": True}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        client.put(self.url(self.collection, "public/"))
        self.assertEqual(self.page()["areas"], [])


class StartViewTests(AreasTestCase):
    def choose(self, start_view, status=200, user=None):
        response = self.as_user(user or self.owner).patch(
            self.url(self.collection, "public/view/"), {"start_view": start_view}, format="json",
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_cards_at_first_and_the_owner_chooses(self):
        self.assertEqual(self.page()["start_view"], "cards")
        self.assertEqual(self.choose("table")["start_view"], "table")
        self.assertEqual(self.page()["start_view"], "table")
        self.assertEqual(self.as_user(self.member).get(self.url(self.collection)).json()["start_view"], "table")

    def test_only_the_owner_and_only_known_views(self):
        self.choose("table", status=403, user=self.member)
        self.choose("table", status=404, user=self.stranger)
        self.choose("gallery", status=400)
        self.assertEqual(self.page()["start_view"], "cards")

    def test_it_changes_nothing_else(self):
        self.release(self.studio)
        self.choose("table")
        self.assertEqual([area["name"] for area in self.page()["areas"]], ["Studio"])

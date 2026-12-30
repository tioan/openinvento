"""Which entry a reservation is for, see dev-docs/loan-request-entries.md."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import Inventory, InventoryEntry

from .tests_reservations import URL, ReservationTestCase


class ReservationPlaceTests(ReservationTestCase):
    def setUp(self):
        super().setUp()
        self.shelf = InventoryEntry.objects.create(
            name="Shelf", inventory=self.inventory, type="box", parent=self.area)
        self.lamp = self.add("Lamp", self.shelf)

    def add(self, name, parent, inventory=None):
        return InventoryEntry.objects.create(
            name=name, inventory=inventory or self.inventory, type="article", parent=parent)

    def places(self, client=None):
        response = (client or self.client).get(URL)
        self.assertEqual(response.status_code, 200, response.data)
        return [(item["identifier"], item["location"]) for item in response.data]

    def test_the_list_says_which_entry_and_where_it_is(self):
        self.make(self.lamp, 1, 3)
        self.make(self.projector, 2, 3)

        self.assertEqual(self.places(), [
            (self.lamp.identifier, ["Storage", "Shelf"]), (self.projector.identifier, []),
        ])

    def test_other_members_read_it_like_the_name(self):
        self.make(self.lamp, 1, 3)
        self.only_own_returns()

        self.assertEqual(self.places(self.client_of(self.other)), [(self.lamp.identifier, ["Storage", "Shelf"])])

    def test_the_place_is_that_of_today(self):
        self.make(self.lamp, 1, 3)
        self.lamp.parent = self.area
        self.lamp.save()

        self.assertEqual(self.places(), [(self.lamp.identifier, ["Storage"])])

    def test_an_article_inside_another_one_is_where_that_one_is(self):
        self.make(self.add("Bulb", self.lamp), 1, 3)
        self.make(self.add("Cable", self.projector), 2, 3)

        self.assertEqual([place for _, place in self.places()], [["Storage", "Shelf"], []])

    def test_the_answers_to_reserving_say_it_too(self):
        place = (self.lamp.identifier, ["Storage", "Shelf"])
        one = self.reserve(self.lamp, 1, 3)
        self.assertEqual(one.status_code, 201, one.data)
        self.assertEqual((one.data["identifier"], one.data["location"]), place)

        several = self.client.post(f"{URL}reserve/", {
            "items": [{"entry": str(self.lamp.pk)}],
            "starts_on": self.day(5).isoformat(), "ends_on": self.day(6).isoformat(),
        }, format="json")
        self.assertEqual(several.status_code, 201, several.data)
        self.assertEqual([(item["identifier"], item["location"]) for item in several.data], [place])

    def test_each_inventory_has_its_own_places(self):
        second = Inventory.objects.create(name="Second")
        second.users.add(self.user)
        attic = InventoryEntry.objects.create(name="Attic", inventory=second, type="area")
        self.make(self.lamp, 1, 3)
        self.make(self.add("Drill", attic, second), 2, 3)

        self.assertEqual([place for _, place in self.places()], [["Storage", "Shelf"], ["Attic"]])

    def test_queries_do_not_grow_with_the_reservations(self):
        self.make(self.lamp, 1, 1)
        with CaptureQueriesContext(connection) as before:
            self.client.get(URL)
        few = len(before)  # Later requests forget the queries.
        for day in range(2, 6):
            self.make(self.add(f"Lamp {day}", self.shelf), day, day)

        with self.assertNumQueries(few):
            self.client.get(URL)

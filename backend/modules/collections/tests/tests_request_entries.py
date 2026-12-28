"""Which entry a loan request is for, see dev-docs/loan-request-entries.md."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import InventoryEntry
from modules.loans.models import Kit, KitItem

from ..models import CollectionEntry, CollectionKit
from .tests_request_items import SeveralItemsTestCase


class RequestEntriesTestCase(SeveralItemsTestCase):
    """Besides the drill and the bits, two spotlights of the same name are on the public page, one of them in a Studio
    inside the Garage.
    """

    def setUp(self):
        super().setUp()
        self.studio = InventoryEntry.objects.create(
            name="Studio", inventory=self.inventory, type="area", parent=self.area)
        self.spot = self.add("Spotlight")
        self.studio_spot = self.add("Spotlight", parent=self.studio)

    def add(self, name, parent=None, **kwargs):
        entry = InventoryEntry.objects.create(
            name=name, inventory=self.inventory, type="article", parent=parent or self.shelf, **kwargs)
        CollectionEntry.objects.create(collection=self.collection, entry=entry)
        return entry

    def group_identical(self, value=True):
        response = self.as_user(self.owner).patch(
            self.url(self.collection, "public/view/"), {"group_identical": value}, format="json")
        self.assertEqual(response.status_code, 200, response.data)

    def release(self, *areas):
        response = self.as_user(self.owner).patch(
            self.url(self.collection, "public/filters/"), {"public_areas": [str(area.pk) for area in areas]},
            format="json")
        self.assertEqual(response.status_code, 200, response.data)

    def move_away(self, entry):
        elsewhere = InventoryEntry.objects.create(name="Vault", inventory=self.other_inventory, type="area")
        InventoryEntry.objects.filter(pk=entry.pk).update(inventory=self.other_inventory, parent=elsewhere)


class MembersTests(RequestEntriesTestCase):
    def items(self, user=None):
        response = self.list(user)
        self.assertEqual(response.status_code, 200, response.data)
        return [(item["identifier"], item["location"]) for request in response.data for item in request["items"]]

    def test_the_list_says_which_entry_and_where_it_is(self):
        self.asked_for(self.wanted(self.spot), self.wanted(self.studio_spot))

        # Neither has to be released or grouped for the people who decide.
        self.assertEqual(self.items(), [
            (self.spot.identifier, ["Garage", "Rack"]),
            (self.studio_spot.identifier, ["Garage", "Studio"]),
        ])

    def test_the_place_is_that_of_today(self):
        self.asked_for(self.wanted(self.spot))
        self.spot.parent = self.studio
        self.spot.save()

        self.assertEqual(self.items(), [(self.spot.identifier, ["Garage", "Studio"])])

    def test_the_answers_to_accept_and_decline_say_it_too(self):
        for action, entry, place in (
            ("accept", self.spot, ["Garage", "Rack"]), ("decline", self.studio_spot, ["Garage", "Studio"]),
        ):
            with self.subTest(action):
                loan_request, _ = self.asked_for(self.wanted(entry))
                response = self.decide(loan_request, action)
                self.assertEqual(response.status_code, 200, response.data)
                [item] = response.data["items"]
                self.assertEqual((item["identifier"], item["location"]), (entry.identifier, place))

    def test_nothing_for_an_entry_that_is_gone(self):
        self.asked_for(self.wanted(self.spot), self.wanted(self.studio_spot))
        self.spot.delete()
        # Nobody here may learn anything about the other inventory.
        self.move_away(self.studio_spot)

        self.assertEqual(self.items(), [(None, []), (None, [])])

    def test_nothing_for_a_kit(self):
        kit = Kit.objects.create(inventory=self.inventory, name="Stage kit")
        KitItem.objects.create(kit=kit, entry=self.spot, quantity=1)
        row = CollectionKit.objects.create(collection=self.collection, kit_id=kit.pk)
        wanted = self.wanted(self.spot)
        del wanted["entry"]
        _, token = self.asked_for({**wanted, "kit": str(row.public_id)})

        self.assertEqual(self.items(), [(None, [])])
        [item] = self.status(token).data["items"]
        self.assertEqual((item["identifier"], item["room"]), (None, []))

    def test_queries_do_not_grow_with_the_requests(self):
        def declined(entry):
            loan_request, _ = self.asked_for(self.wanted(entry))
            self.decide(loan_request, "decline")

        declined(self.spot)
        with CaptureQueriesContext(connection) as before:
            self.list()
        few = len(before)  # Later requests forget the queries.
        for entry in (self.studio_spot, self.drill, self.box):
            declined(entry)
        self.as_user(self.owner)
        with self.assertNumQueries(few):
            self.list()


class VisitorTests(RequestEntriesTestCase):
    def shown(self, token):
        response = self.status(token)
        self.assertEqual(response.status_code, 200, response.data)
        return [(item["identifier"], item["room"]) for item in response.data["items"]]

    def asked_for_both(self):
        _, token = self.asked_for(self.wanted(self.spot), self.wanted(self.studio_spot))
        return token

    def test_nothing_while_the_owner_publishes_neither(self):
        token = self.asked_for_both()

        self.assertEqual(self.shown(token), [(None, []), (None, [])])
        body = self.status(token).content.decode()
        for secret in (self.spot.identifier, self.studio_spot.identifier, "Garage", "Rack", "Studio"):
            self.assertNotIn(secret, body)

    def test_the_identifier_while_identical_entries_are_shown_together(self):
        token = self.asked_for_both()
        self.group_identical()

        self.assertEqual(self.shown(token), [(self.spot.identifier, []), (self.studio_spot.identifier, [])])
        self.group_identical(False)
        self.assertEqual(self.shown(token), [(None, []), (None, [])])

    def test_no_identifier_for_an_entry_without_a_twin(self):
        self.group_identical()
        _, token = self.asked_for(self.wanted(self.drill))

        self.assertEqual(self.shown(token), [(None, [])])
        self.assertNotIn(self.drill.identifier, self.status(token).content.decode())

    def test_the_released_rooms_around_the_entry(self):
        token = self.asked_for_both()

        self.release(self.area, self.studio)
        self.assertEqual(self.shown(token), [(None, ["Garage"]), (None, ["Garage", "Studio"])])
        self.release(self.studio)
        self.assertEqual(self.shown(token), [(None, []), (None, ["Studio"])])
        # The rack is no area, so it is never named.
        self.assertNotIn("Rack", self.status(token).content.decode())

    def test_it_says_what_the_public_page_says(self):
        self.group_identical()
        self.release(self.area, self.studio)
        _, token = self.asked_for(self.wanted(self.spot), self.wanted(self.studio_spot), self.wanted(self.drill))

        page = self.view().data
        areas = {area["id"]: area for area in page["areas"]}
        rows = {row["id"]: row for row in page["entries"]}

        def path(area_id):
            return [*path(areas[area_id]["parent"]), areas[area_id]["name"]] if area_id else []

        expected = []
        for entry in (self.spot, self.studio_spot, self.drill):
            row = rows[str(self.public_id(entry))]
            expected.append((row["identifier"], path(row["area"])))
        self.assertEqual(self.shown(token), expected)

    def test_gone_once_the_page_no_longer_shows_the_entry(self):
        token = self.asked_for_both()
        self.group_identical()
        self.release(self.area)
        nothing = (None, [])

        CollectionEntry.objects.filter(entry=self.spot).update(hidden=True)
        # The other one has no twin on the page any more.
        self.assertEqual(self.shown(token), [nothing, (None, ["Garage"])])
        CollectionEntry.objects.filter(entry=self.spot).update(hidden=False)
        self.assertEqual(self.shown(token), [(self.spot.identifier, ["Garage"]), (self.studio_spot.identifier, ["Garage"])])
        CollectionEntry.objects.filter(entry=self.spot).delete()
        self.assertEqual(self.shown(token), [nothing, (None, ["Garage"])])
        self.move_away(self.studio_spot)
        self.assertEqual(self.shown(token), [nothing, nothing])

    def test_nothing_while_the_collection_is_not_public(self):
        token = self.asked_for_both()
        self.group_identical()
        self.release(self.area)

        response = self.as_user(self.owner).delete(self.url(self.collection, "public/"))
        self.assertEqual(response.status_code, 200, response.data)

        self.assertEqual(self.shown(token), [(None, []), (None, [])])

    def test_queries_do_not_grow_with_the_entries(self):
        self.group_identical()
        self.release(self.area, self.studio)
        _, one = self.asked_for(self.wanted(self.spot))
        with CaptureQueriesContext(connection) as before:
            self.status(one)
        few = len(before)  # Later requests forget the queries.
        more = [self.add("Spotlight", parent=self.studio) for _ in range(3)]
        _, several = self.asked_for(self.wanted(self.spot), *(self.wanted(entry) for entry in more))
        for token in (one, several):
            with self.assertNumQueries(few):
                self.status(token)

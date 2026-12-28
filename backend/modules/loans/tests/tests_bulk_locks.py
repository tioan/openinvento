"""Making many articles and boxes lendable or not with one request, all of them or none."""

import uuid

from django.db import connection
from django.test.utils import CaptureQueriesContext

from account_auth.models import InventoryRole, Membership
from inventory.bulk import MAX_ENTRIES
from inventory.models import Inventory, InventoryEntry

from ..models import LendingLock
from .tests_reservations import ReservationTestCase

URL = "/api/loans/entries/lendable/"


class BulkLendableTests(ReservationTestCase):
    """The user is an Editor."""

    def setUp(self):
        super().setUp()
        Membership.objects.filter(customuser=self.user, inventory=self.inventory).update(role=InventoryRole.EDITOR)

    def send(self, entries, lendable=False, **data):
        ids = [str(getattr(entry, "pk", entry)) for entry in entries]
        return self.client.post(URL, {"entries": ids, "lendable": lendable, **data}, format="json")

    def locked(self):
        return set(LendingLock.objects.values_list("entry__name", flat=True))

    def assert_refused(self, response, status, code):
        self.assert_error(response, status, code)
        self.assertEqual(self.locked(), set())

    def test_switches_all_of_them_off_and_on_again(self):
        response = self.send([self.projector, self.box])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, {"changed": 2, "unchanged": 0})
        self.assertEqual(self.locked(), {"Projector", "Tent box"})

        response = self.send([self.projector, self.box], lendable=True)
        self.assertEqual(response.data, {"changed": 2, "unchanged": 0})
        self.assertEqual(self.locked(), set())

    def test_counts_what_already_was_so(self):
        self.send([self.projector])

        self.assertEqual(self.send([self.projector, self.chairs]).data, {"changed": 1, "unchanged": 1})
        # Named twice, it counts once.
        self.assertEqual(self.send([self.chairs, self.chairs]).data, {"changed": 0, "unchanged": 1})
        self.assertEqual(self.send([self.projector, self.box], lendable=True).data, {"changed": 1, "unchanged": 1})
        self.assertEqual(self.locked(), {"Chair"})

    def test_needs_the_right_to_edit(self):
        for role in (InventoryRole.VIEWER, InventoryRole.BORROWER):
            with self.subTest(role):
                Membership.objects.filter(customuser=self.user, inventory=self.inventory).update(role=role)
                self.assert_refused(self.send([self.projector]), 403, "role_insufficient")

    def test_nothing_changes_with_one_that_is_not_accessible(self):
        foreign = InventoryEntry.objects.create(
            name="Foreign", inventory=Inventory.objects.create(name="Elsewhere"), type="article",
        )
        for wrong in (foreign.pk, uuid.uuid4()):
            with self.subTest(wrong):
                response = self.send([self.projector, wrong])
                self.assert_refused(response, 400, "inaccessible_items")
                self.assertEqual(response.data["params"]["uuids"], [str(wrong)])

    def test_nothing_changes_across_inventories(self):
        other = Inventory.objects.create(name="Second")
        other.users.add(self.user)
        there = InventoryEntry.objects.create(name="There", inventory=other, type="article")

        self.assert_refused(self.send([self.projector, there]), 400, "entries_of_several_inventories")

    def test_only_articles_and_boxes(self):
        response = self.send([self.projector, self.area])

        self.assert_refused(response, 400, "loan_entry_type")
        self.assertEqual(response.data["params"]["uuids"], [str(self.area.pk)])
        self.assertEqual(response.data["params"]["entries"], [{"uuid": str(self.area.pk), "name": "Storage"}])

    def test_needs_entries_and_a_direction(self):
        for entries in ([], ["no-id"], [str(uuid.uuid4()) for _ in range(MAX_ENTRIES + 1)]):
            with self.subTest(len(entries)):
                self.assert_refused(self.send(entries), 400, "invalid_parameter")
        response = self.client.post(URL, {"entries": [str(self.projector.pk)]}, format="json")
        self.assert_refused(response, 400, "validation_error")

    def test_queries_do_not_grow_with_the_entries(self):
        def queries(count):
            entries = [
                InventoryEntry.objects.create(name=f"Lamp {count} {number}", inventory=self.inventory, type="article")
                for number in range(count)
            ]
            with CaptureQueriesContext(connection) as captured:
                self.assertEqual(self.send(entries).data, {"changed": count, "unchanged": 0})
            return len(captured)

        self.assertEqual(queries(2), queries(30))

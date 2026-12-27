from account_auth.models import InventoryRole, InventoryRoleSettings
from account_auth.roles import change_role
from inventory.models import EntryHistory, InventoryEntry
from modules.loans.models import Loan

from .tests_bulk import BulkTestCase
from .tests_deleting import DeletingTestCase


class BulkDeleteTests(BulkTestCase):
    """Garage: Shelf, Nails, Box with Screws and an inner Tin with Pins."""

    def setUp(self):
        super().setUp()
        self.tin = self.make("Tin", "box", self.box)
        self.pins = self.make("Pins", "article", self.tin)

    def check(self, *entries, **data):
        return self.bulk("delete", *entries, check_only=True, **data)

    def delete(self, *entries, count, **data):
        return self.bulk("delete", *entries, expected_count=count, **data)

    def names(self):
        return set(InventoryEntry.objects.values_list("name", flat=True))

    def test_the_check_counts_and_changes_nothing(self):
        before = self.state()
        self.assertEqual(self.check(self.box, self.nails), {
            "count": 5, "archived": 0, "nested": 3, "by_type": {"article": 3, "box": 2}, "uses": {},
        })
        # A nested one that is selected too counts once.
        self.assertEqual(self.check(self.box, self.tin, self.nails)["count"], 5)
        self.assertEqual(self.check(self.box, self.nails, keep_box_contents=True)["count"], 2)
        self.assertEqual(self.state(), before)

    def test_with_the_contents(self):
        self.assertEqual(self.delete(self.box, self.nails, count=5), {"changed": 5, "unchanged": 0, "moved": 0})
        self.assertEqual(self.names(), {"Garage", "Cellar", "Shelf"})
        rows = EntryHistory.objects.filter(kind="entry_deleted")
        self.assertEqual({row.entry_name for row in rows}, {"Box", "Tin", "Screws", "Pins", "Nails"})
        self.assertEqual((len({row.batch for row in rows}), {row.user for row in rows}), (1, {self.anna}))

    def test_contents_of_boxes_move_to_the_nearest_place_that_stays(self):
        self.assertEqual(self.delete(self.box, self.tin, count=2, keep_box_contents=True)["moved"], 2)
        self.assertEqual(self.place(self.screws, self.pins), [self.garage, self.garage])
        moved = EntryHistory.objects.filter(kind="entry_moved")
        self.assertEqual({row.entry_name for row in moved}, {"Screws", "Pins"})

    def test_a_box_that_is_not_selected_keeps_its_contents(self):
        self.delete(self.box, count=1, keep_box_contents=True)
        self.assertEqual(self.place(self.tin, self.pins, self.screws), [self.garage, self.tin, self.garage])

    def test_the_contents_of_areas_and_shelves_always_go(self):
        shelved = self.make("Crate", "box", self.shelf)
        self.make("Bolts", "article", shelved)
        self.assertEqual(self.check(self.shelf, shelved, keep_box_contents=True)["count"], 3)
        self.delete(self.shelf, shelved, count=3, keep_box_contents=True)
        self.assertEqual(self.check(self.garage, self.box, keep_box_contents=True)["count"], 6)
        self.delete(self.garage, self.box, count=6, keep_box_contents=True)
        self.assertEqual(self.names(), {"Cellar"})

    def test_the_count_has_to_be_the_one_of_the_check(self):
        self.refused("delete", self.box, code="invalid_parameter")
        self.make("Late", "article", self.box)
        before = self.state()
        body = self.bulk("delete", self.box, expected_count=4, status=409)
        self.assertEqual((body["code"], body["params"]), ("entries_changed_meanwhile", {"count": 5}))
        self.assertEqual(self.state(), before)

    def test_editors_only_if_the_inventory_lets_them(self):
        change_role(self.inventory, self.anna, InventoryRole.EDITOR)
        for data in ({"check_only": True}, {"expected_count": 1}):
            self.assertEqual(self.bulk("delete", self.nails, status=403, **data)["code"], "role_insufficient")
        InventoryRoleSettings.objects.update_or_create(inventory=self.inventory, defaults={"editors_delete": True})
        self.delete(self.nails, count=1)


class BulkDeleteInUseTests(DeletingTestCase):
    def bulk(self, *entries, status=200, **data):
        ids = [str(entry.pk) for entry in entries]
        response = self.client.post("/api/entries/bulk/delete/", {"entries": ids, **data}, format="json")
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def test_what_is_in_use_needs_a_confirmation(self):
        self.lend(self.drill)
        self.reserve(self.free)
        uses = self.bulk(self.box, check_only=True)["uses"]
        self.assertEqual({use: [entry["name"] for entry in found["entries"]] for use, found in uses.items()}, {
            "lent": ["Drill"], "reserved": ["Screw"],
        })
        body = self.bulk(self.box, expected_count=3, status=409)
        self.assertEqual((body["code"], body["params"]["uses"]), ("entries_in_use", uses))
        self.assertEqual(InventoryEntry.objects.count(), 4)
        self.bulk(self.box, expected_count=3, include_busy=True)
        self.assertEqual((InventoryEntry.objects.count(), Loan.objects.count()), (1, 1))

    def test_what_stays_is_not_asked_about_and_a_refusal_moves_nothing(self):
        self.lend(self.drill)
        self.assertEqual(self.bulk(self.box, check_only=True, keep_box_contents=True)["uses"], {})
        self.lend(self.box)
        self.bulk(self.box, expected_count=1, keep_box_contents=True, status=409)
        self.drill.refresh_from_db()
        self.assertEqual(self.drill.parent, self.box)

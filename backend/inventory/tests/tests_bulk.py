import uuid

from django.db import connection
from django.test.utils import CaptureQueriesContext

from account_auth.models import InventoryRole
from account_auth.roles import change_role
from inventory.models import EntryHistory, InventoryEntry, Tag

from .tests_history import HistoryTestCase


class BulkTestCase(HistoryTestCase):
    def setUp(self):
        super().setUp()
        self.shelf = self.make("Shelf", "shelf", self.garage)
        self.nails = self.make("Nails", "article", self.garage)

    def bulk(self, action, *entries, client=None, status=200, **data):
        ids = [str(getattr(entry, "pk", entry)) for entry in entries]
        response = (client or self.client).post(f"/api/entries/bulk/{action}/", {"entries": ids, **data}, format="json")
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def refused(self, action, *entries, code, status=400, **data):
        """The names in the error. Nothing may have changed."""
        before = self.state()
        body = self.bulk(action, *entries, status=status, **data)
        self.assertEqual(body["code"], code)
        self.assertEqual(self.state(), before)
        return [entry["name"] for entry in body.get("params", {}).get("entries", [])]

    @staticmethod
    def state():
        entries = InventoryEntry.objects.order_by("pk").values_list(
            "pk", "inventory", "parent", "category", "quantity", "stock_tracking", "updated_at",
        )
        return list(entries), sorted(InventoryEntry.tags.through.objects.values_list("inventoryentry", "tag"))

    def place(self, *entries):
        return [InventoryEntry.objects.get(pk=entry.pk).parent for entry in entries]


class CommonRulesTests(BulkTestCase):
    """The same for every action, here with moving."""

    def move(self, *entries, **data):
        return self.bulk("move", *entries, **{"parent": str(self.cellar.pk), **data})

    def test_the_list_of_entries(self):
        for wrong in (None, [], "x", ["x"], [None], {}):
            with self.subTest(wrong):
                response = self.client.post(
                    "/api/entries/bulk/move/", {"entries": wrong, "parent": str(self.cellar.pk)}, format="json",
                )
                self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid_parameter"))

    def test_at_most_500_different_entries(self):
        nuts = InventoryEntry.objects.bulk_create([
            InventoryEntry(inventory=self.inventory, name=f"Nut {n}", identifier=f"N{n}", type="article", parent=self.box)
            for n in range(501)
        ])
        body = self.move(*nuts, status=400)
        self.assertEqual(body["params"], {"parameter": "entries", "max_items": 500})
        # The same one twice counts once.
        self.assertEqual(self.move(*nuts[:500], nuts[0]), {"changed": 500, "unchanged": 0, "carried": 0})

    def test_unknown_and_inaccessible_ones_look_the_same(self):
        other = self.make_inventory("Secret", self.stranger)
        hidden, unknown = self.make("Hidden", "article", inventory=other), uuid.uuid4()
        body = self.move(self.screws, hidden, unknown, status=400)
        self.assertEqual(body["code"], "inaccessible_items")
        self.assertEqual(set(body["params"]["uuids"]), {str(hidden.pk), str(unknown)})
        self.assertEqual(self.place(self.screws), [self.box])

    def test_only_one_inventory_at_a_time(self):
        other = self.make_inventory("Other", self.anna)
        lamp = self.make("Lamp", "article", inventory=other)
        self.refused("move", self.screws, lamp, parent=str(self.cellar.pk), code="entries_of_several_inventories")

    def test_a_viewer_may_not(self):
        change_role(self.inventory, self.anna, InventoryRole.VIEWER)
        self.assertEqual(self.move(self.screws, status=403)["code"], "role_insufficient")
        change_role(self.inventory, self.anna, InventoryRole.EDITOR)
        self.move(self.screws)

    def test_the_history_has_one_row_for_each_changed_entry(self):
        lamp = self.make("Lamp", "article", self.cellar)
        self.move(self.screws, self.nails, lamp)
        rows = EntryHistory.objects.filter(kind="entry_moved")
        self.assertEqual({row.entry_name for row in rows}, {"Screws", "Nails"})
        self.assertEqual(len({row.batch for row in rows}), 1)
        self.assertEqual({(row.user, row.source) for row in rows}, {(self.anna, "app")})
        self.assertEqual(self.history()["results"][0]["together_with"], 1)

    def test_the_number_of_queries_is_fixed(self):
        tag = Tag.objects.create(inventory=self.inventory, name="Metal")
        for action, data in (("move", {"parent": str(self.cellar.pk)}), ("tags", {"add": [str(tag.pk)]})):
            counts = []
            for number in (1, 10, 100):
                nuts = [self.make(f"Nut {n}", "article", self.box) for n in range(number)]
                with CaptureQueriesContext(connection) as queries:
                    changed = self.bulk(action, *nuts, **data)["changed"]
                self.assertEqual(changed, number)
                counts.append(len(queries))
            with self.subTest(action):
                self.assertEqual(counts[1], counts[2])
                self.assertLess(counts[1], 40)


class MoveTests(BulkTestCase):
    def test_moves_and_says_what_was_there_already(self):
        lamp = self.make("Lamp", "article", self.cellar)
        body = self.bulk("move", self.screws, self.nails, lamp, parent=str(self.cellar.pk))
        self.assertEqual(body, {"changed": 2, "unchanged": 1, "carried": 0})
        self.assertEqual(self.place(self.screws, self.nails, lamp), [self.cellar] * 3)

    def test_the_contents_of_a_selected_box_stay_in_it(self):
        inner = self.make("Inner", "box", self.box)
        nuts = self.make("Nuts", "article", inner)
        body = self.bulk("move", self.box, self.screws, nuts, self.nails, parent=str(self.shelf.pk))
        self.assertEqual(body, {"changed": 2, "unchanged": 0, "carried": 2})
        self.assertEqual(self.place(self.box, self.nails, self.screws, nuts), [self.shelf, self.shelf, self.box, inner])

    def test_nowhere(self):
        self.bulk("move", self.screws, self.nails, parent=None)
        self.assertEqual(self.place(self.screws, self.nails), [None, None])
        self.assertEqual(self.refused("move", self.box, self.screws, parent=None, code="entries_not_allowed_there"), ["Box"])

    def test_not_into_itself_or_something_in_it(self):
        inner = self.make("Inner", "box", self.box)
        for target in (self.box, inner):
            names = self.refused("move", self.box, self.nails, parent=str(target.pk), code="entries_not_allowed_there")
            self.assertEqual(names, ["Box"])

    def test_not_where_the_type_does_not_belong(self):
        names = self.refused(
            "move", self.shelf, self.cellar, self.nails, parent=str(self.box.pk), code="entries_not_allowed_there",
        )
        self.assertEqual(names, ["Cellar", "Shelf"])

    def test_an_error_names_twenty_at_most(self):
        shelves = [self.make(f"Shelf {n:02}", "shelf", self.garage) for n in range(25)]
        params = self.bulk("move", *shelves, parent=str(self.box.pk), status=400)["params"]
        self.assertEqual((params["count"], len(params["entries"])), (25, 20))
        self.assertEqual(params["uuids"], [str(shelf.pk) for shelf in shelves])
        self.assertEqual(params["entries"][0], {"uuid": str(shelves[0].pk), "name": "Shelf 00"})

    def test_the_target_has_to_be_in_the_same_inventory(self):
        other = self.make_inventory("Other", self.anna)
        for target in (self.make("Attic", "area", inventory=other).pk, uuid.uuid4()):
            self.refused("move", self.screws, parent=str(target), code="invalid_parameter")
        self.assertEqual(self.bulk("move", self.screws, status=400)["code"], "validation_error")


class TagTests(BulkTestCase):
    def setUp(self):
        super().setUp()
        self.metal, self.old = (Tag.objects.create(inventory=self.inventory, name=name) for name in ("Metal", "Old"))

    def test_adds_and_removes(self):
        self.screws.tags.add(self.old)
        self.nails.tags.add(self.metal)
        body = self.bulk("tags", self.screws, self.nails, self.garage, add=[str(self.metal.pk)], remove=[str(self.old.pk)])
        self.assertEqual(body, {"changed": 2, "unchanged": 1})
        for entry in (self.screws, self.nails, self.garage):
            self.assertEqual(list(entry.tags.all()), [self.metal])
        self.assertEqual(self.rows()[0], ("updated", [{"field": "tags", "before": ["Old"], "after": ["Metal"]}]))
        self.assertEqual(EntryHistory.objects.exclude(batch=None).count(), 2)

    def test_what_is_no_choice(self):
        other = Tag.objects.create(inventory=self.make_inventory("Other", self.anna), name="Foreign")
        self.refused("tags", self.screws, code="invalid_parameter")
        self.refused("tags", self.screws, add=[str(other.pk)], code="invalid_parameter")
        self.refused("tags", self.screws, add=[str(self.old.pk)], remove=[str(self.old.pk)], code="invalid_parameter")
        self.refused("tags", self.screws, add=["x"], code="validation_error")

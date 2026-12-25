import uuid

from django.db import connection
from django.test.utils import CaptureQueriesContext

from account_auth.models import InventoryRole
from account_auth.roles import change_role
from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    EntryHistory,
    InventoryEntry,
    Tag,
)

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
        values = ArticleFieldValue.objects.order_by("pk").values_list("entry", "field", "value", "notify_on_date")
        return list(entries), sorted(InventoryEntry.tags.through.objects.values_list("inventoryentry", "tag")), list(values)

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
        category = ArticleCategory.objects.create(inventory=self.inventory, name="Hardware")
        field = CategoryField.objects.create(inventory=self.inventory, label="Colour", field_type="text")
        CategoryField.objects.get_or_create(
            inventory=self.inventory, category=None, key="minimum_quantity", defaults={"label": "Minimum", "field_type": "number"},
        )
        for action, data in (
            ("move", {"parent": str(self.cellar.pk)}), ("tags", {"add": [str(tag.pk)]}), ("category", {"category": str(category.pk)}),
            ("field", {"field": str(field.pk), "value": "red"}), ("stock", {"stock_tracking": True, "minimum_quantity": 3}),
        ):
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


class CategoryTests(BulkTestCase):
    def test_change_and_remove_it(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools", prefix="TOO", icon="Hammer")
        before = InventoryEntry.objects.get(pk=self.screws.pk)
        ids = (self.screws, self.box)
        self.assertEqual(self.bulk("category", *ids, category=str(tools.pk)), {"changed": 2, "unchanged": 0})
        after = InventoryEntry.objects.get(pk=self.screws.pk)
        self.assertEqual((after.category, after.icon, after.identifier), (tools, before.icon, before.identifier))
        self.assertGreater(after.updated_at, before.updated_at)
        self.assertEqual(self.history()["results"][0]["changes"][0]["after"], "Tools")
        self.assertEqual(self.bulk("category", *ids, category=str(tools.pk)), {"changed": 0, "unchanged": 2})
        self.assertEqual(self.bulk("category", *ids, category=None), {"changed": 2, "unchanged": 0})

    def test_one_of_another_inventory(self):
        other = ArticleCategory.objects.create(inventory=self.make_inventory("Other", self.anna), name="Tools")
        for wrong in (other.pk, uuid.uuid4()):
            self.refused("category", self.screws, category=str(wrong), code="invalid_parameter")


class FieldTests(BulkTestCase):
    def field(self, label, field_type="text", category=None, **values):
        return CategoryField.objects.create(
            inventory=self.inventory, label=label, field_type=field_type, category=category, **values,
        )

    def values(self, field):
        rows = ArticleFieldValue.objects.filter(field=field).order_by("entry__name")
        return [(row.entry.name, row.value, row.notify_on_date) for row in rows]

    def test_set_change_and_remove(self):
        colour = self.field("Colour")
        ArticleFieldValue.objects.create(entry=self.nails, field=colour, value="red")
        ids = (self.screws, self.nails, self.shelf)
        self.assertEqual(self.bulk("field", *ids, field=str(colour.pk), value="red"), {"changed": 2, "unchanged": 1})
        self.assertEqual(self.values(colour), [("Nails", "red", False), ("Screws", "red", False), ("Shelf", "red", False)])
        self.bulk("field", *ids, field=str(colour.pk), value="blue")
        self.assertEqual({value for _, value, _ in self.values(colour)}, {"blue"})
        self.assertEqual(self.history()["results"][0]["together_with"], 2)
        removed = self.bulk("field", self.screws, self.nails, self.cellar, field=str(colour.pk), remove=True)
        self.assertEqual(removed, {"changed": 2, "unchanged": 1})
        self.assertEqual(self.values(colour), [("Shelf", "blue", False)])

    def test_the_value_has_to_fit_the_type(self):
        right = {
            "text": ["x"], "number": [0, -1, 2.5], "boolean": [False, True], "date": ["2027-02-28"], "select": ["S"],
        }
        wrong = {
            "text": ["", "  ", 1, None, ["x"]], "number": ["1", True, None, {}], "boolean": [0, "true", None],
            "date": ["2027-02-29", "28.02.2027", "20270228", 1, None], "select": ["XL", "", None, ["S"]],
        }
        for field_type, values in right.items():
            field = self.field(f"A {field_type}", field_type, options=["S", "M"] if field_type == "select" else [])
            for value in wrong[field_type]:
                with self.subTest(field_type=field_type, wrong=value):
                    self.refused("field", self.screws, field=str(field.pk), value=value, code="invalid_parameter")
            for value in values:
                with self.subTest(field_type=field_type, right=value):
                    self.bulk("field", self.screws, field=str(field.pk), value=value)
                    self.assertEqual(self.values(field), [("Screws", value, False)])

    def test_a_reminder_only_for_a_date(self):
        until, colour = self.field("Until", "date"), self.field("Colour")
        self.bulk("field", self.screws, field=str(until.pk), value="2027-05-01", notify_on_date=True)
        self.assertEqual(self.values(until), [("Screws", "2027-05-01", True)])
        self.assertEqual(self.bulk("field", self.screws, field=str(until.pk), value="2027-05-01")["changed"], 1)
        self.refused("field", self.screws, field=str(colour.pk), value="x", notify_on_date=True, code="invalid_parameter")

    def test_only_entries_that_show_the_field(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        InventoryEntry.objects.filter(pk=self.screws.pk).update(category=tools)
        power = self.field("Power", "number", category=tools)
        names = self.refused("field", self.screws, self.nails, field=str(power.pk), value=5, code="entries_without_field")
        self.assertEqual(names, ["Nails"])
        self.bulk("field", self.screws, field=str(power.pk), value=5)
        minimum, _ = CategoryField.objects.get_or_create(
            inventory=self.inventory, category=None, key="minimum_quantity", defaults={"label": "Minimum", "field_type": "number"},
        )
        names = self.refused("field", self.nails, self.box, field=str(minimum.pk), value=5, code="entries_without_field")
        self.assertEqual(names, [self.box.name])

    def test_fields_that_are_different_on_each_entry(self):
        code = self.field("Code", "barcode")
        serial, _ = CategoryField.objects.get_or_create(
            inventory=self.inventory, category=None, key="serial_number", defaults={"label": "Serial number"},
        )
        elsewhere = CategoryField.objects.create(inventory=self.make_inventory("Other", self.anna), label="Colour")
        for field in (code, serial, elsewhere):
            for data in ({"value": "x"}, {"remove": True}):
                with self.subTest(field=field.key, **data):
                    self.refused("field", self.screws, field=str(field.pk), **data, code="invalid_parameter")

    def test_a_value_or_remove(self):
        colour = str(self.field("Colour").pk)
        self.refused("field", self.screws, field=colour, code="invalid_parameter")
        self.refused("field", self.screws, field=colour, value="x", remove=True, code="invalid_parameter")


class StockSettingsTests(BulkTestCase):
    def setUp(self):
        super().setUp()
        self.minimum, _ = CategoryField.objects.get_or_create(
            inventory=self.inventory, category=None, key="minimum_quantity", defaults={"label": "Minimum", "field_type": "number"},
        )
        InventoryEntry.objects.filter(pk=self.nails.pk).update(stock_tracking=True)
        InventoryEntry.objects.filter(pk=self.screws.pk).update(stock_tracking=False)

    def shown(self):
        entries = InventoryEntry.objects.filter(pk__in=(self.screws.pk, self.nails.pk)).order_by("name")
        return [
            (entry.stock_tracking, list(entry.field_values.filter(field__key="minimum_quantity").values_list("value", flat=True)))
            for entry in entries
        ]

    def test_tracking_and_minimum(self):
        ids = (self.nails, self.screws)
        self.assertEqual(self.bulk("stock", *ids, stock_tracking=True), {"changed": 1, "unchanged": 1})
        self.assertEqual(self.bulk("stock", *ids, minimum_quantity=5), {"changed": 2, "unchanged": 0})
        self.assertEqual(self.shown(), [(True, [5]), (True, [5])])
        self.assertEqual(self.bulk("stock", *ids, stock_tracking=True, minimum_quantity=5), {"changed": 0, "unchanged": 2})
        self.assertEqual(self.bulk("stock", self.nails, stock_tracking=False, minimum_quantity=2.5)["changed"], 1)
        self.assertEqual(self.shown(), [(False, [2.5]), (True, [5])])
        self.assertEqual(self.bulk("stock", *ids, minimum_quantity=None), {"changed": 2, "unchanged": 0})
        self.assertEqual(self.shown(), [(False, []), (True, [])])
        self.assertEqual(self.bulk("stock", *ids, minimum_quantity=None), {"changed": 0, "unchanged": 2})

    def test_the_field_of_the_category(self):
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        own = CategoryField.objects.create(
            inventory=self.inventory, category=tools, key="minimum_quantity", label="Minimum", field_type="number",
        )
        InventoryEntry.objects.filter(pk__in=(self.screws.pk, self.nails.pk)).update(category=tools)
        # The nails have a value in the global field already, which would go on counting.
        ArticleFieldValue.objects.create(entry=self.nails, field=self.minimum, value=1)
        self.bulk("stock", self.nails, self.screws, minimum_quantity=4)
        rows = ArticleFieldValue.objects.filter(field__key="minimum_quantity").order_by("entry__name")
        self.assertEqual([(row.entry.name, row.field, row.value) for row in rows], [("Nails", self.minimum, 4), ("Screws", own, 4)])

    def test_refused(self):
        names = self.refused("stock", self.box, self.shelf, self.nails, stock_tracking=True, code="stock_only_for_articles")
        self.assertEqual(names, sorted([self.box.name, "Shelf"], key=str.casefold))
        self.refused("stock", self.nails, code="invalid_parameter")
        for wrong in (-1, "many", 1e12):
            self.bulk("stock", self.nails, minimum_quantity=wrong, status=400)
        CategoryField.objects.filter(key="minimum_quantity").delete()
        self.assertEqual(self.refused("stock", self.nails, minimum_quantity=1, code="entries_without_field"), ["Nails"])

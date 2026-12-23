from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from account_auth.models import CustomUser

from ..label_codes import format_label_code, get_or_create_label
from ..models import (
    ArticleCategory,
    ArticleFieldValue,
    Barcode,
    CategoryField,
    Inventory,
    InventoryEntry,
    Tag,
)


class SearchTestCase(TestCase):
    def setUp(self):
        # The rate limit counts in the cache, together with all other tests of the process.
        cache.clear()
        self.user = CustomUser.objects.create_user(username="owner")
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.user)
        self.other_inventory = Inventory.objects.create(name="Club")
        self.other_inventory.users.add(self.user)
        self.foreign_inventory = Inventory.objects.create(name="Strangers")
        self.client = APIClient()
        self.client.force_login(self.user)
        self.area = self.add("Keller", type="area", inventory=self.inventory)

    def add(self, name, type="article", inventory=None, tags=(), manufacturer=None, **values):
        inventory = inventory or self.inventory
        if type != "area" and "parent" not in values and inventory == self.inventory:
            values["parent"] = self.area
        entry = InventoryEntry.objects.create(name=name, type=type, inventory=inventory, **values)
        entry.tags.set([Tag.objects.get_or_create(inventory=inventory, name=tag)[0] for tag in tags])
        if manufacturer is not None:
            self.set_value(entry, "manufacturer", manufacturer)
        return entry

    def set_value(self, entry, key, value, field_type="text", category=None):
        field, _ = CategoryField.objects.get_or_create(
            inventory=entry.inventory, key=key, category=category, defaults={"label": key, "field_type": field_type},
        )
        ArticleFieldValue.objects.create(entry=entry, field=field, value=value)

    def get(self, status=200, **params):
        params = {"inventory": str(self.inventory.pk), **params}
        response = self.client.get("/api/search/", {name: value for name, value in params.items() if value is not None})
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def names(self, text=None, **params):
        return [entry["name"] for entry in self.get(q=text, **params)]

    def choices(self, name, **params):
        return [(choice["name"], choice["count"]) for choice in self.get(limit=1, **params)["filters"][name]]


class SearchTextTests(SearchTestCase):
    def test_finds_all_types_of_entries(self):
        shelf = self.add("Holz shelf", type="shelf")
        self.add("Holz box", type="box", parent=shelf)
        self.add("Holz article")
        self.add("Holz area", type="area")
        self.assertEqual(self.names("holz"), ["Holz area", "Holz article", "Holz box", "Holz shelf"])

    def test_finds_all_words_in_any_order_and_place(self):
        self.add("Bosch cordless drill", description="Green, with two batteries")
        self.add("Bosch saw")
        self.assertEqual(self.names("drill bosch"), ["Bosch cordless drill"])
        self.assertEqual(self.names("  batteries   BOSCH "), ["Bosch cordless drill"])
        self.assertEqual(self.names("drill saw"), [])

    def test_finds_texts_of_the_entry(self):
        entry = self.add("Thing", description="Yellow", identifier="AB12CD")
        self.set_value(entry, "color_code", "RAL 1021")
        self.set_value(entry, "serial_number", "SN-77", field_type="barcode")
        Barcode.objects.create(entry=entry, kind="isbn", value="9783161484100")
        for text in ("thing", "yell", "ab12", "ral 1021", "sn-77", "97831614", "978-3-16-148410-0"):
            with self.subTest(text=text):
                self.assertEqual(self.names(text), ["Thing"])

    def test_finds_a_label_code_as_it_is_printed(self):
        entry = self.add("Thing")
        code = get_or_create_label(entry).code
        for text in (code, code.lower(), format_label_code(code, "4-4"), format_label_code(code, "2-2-2-2")):
            with self.subTest(text=text):
                self.assertEqual(self.names(text), ["Thing"])

    def test_capitals_and_umlauts_do_not_matter(self):
        self.add("Müller GRÖSSE")
        self.add("Mu\u0308ller decomposed")
        self.add("Mueller")
        self.add("Café Ærø")
        self.assertEqual(len(self.names("müller")), 3)
        self.assertEqual(len(self.names("MUELLER")), 3)
        self.assertEqual(self.names("muller größe"), ["Müller GRÖSSE"])
        self.assertEqual(self.names("groesse"), ["Müller GRÖSSE"])
        self.assertEqual(self.names("CAFE aero"), ["Café Ærø"])

    def test_special_characters_are_plain_text(self):
        self.add("100% cotton_1")
        self.add("100 cotton 1")
        self.assertEqual(self.names("100%"), ["100% cotton_1"])
        self.assertEqual(self.names("cotton_1"), ["100% cotton_1"])
        self.assertEqual(self.names("-"), [])

    def test_ignores_values_the_entry_does_not_show(self):
        old = ArticleCategory.objects.create(inventory=self.inventory, name="Old")
        new = ArticleCategory.objects.create(inventory=self.inventory, name="New")
        entry = self.add("Thing", category=old)
        self.set_value(entry, "note", "hidden", category=old)
        self.set_value(entry, "amount", 4711, field_type="number")
        self.assertEqual(self.names("hidden"), ["Thing"])
        InventoryEntry.objects.filter(pk=entry.pk).update(category=new)
        self.assertEqual(self.names("hidden"), [])
        self.assertEqual(self.names("4711"), [])

    def test_shows_matches_in_the_name_first(self):
        self.add("Adapter", description="For the drill")
        self.add("Zebra drill")
        self.add("Drill")
        self.assertEqual(self.names("drill"), ["Drill", "Zebra drill", "Adapter"])

    def test_searches_one_or_all_inventories_of_the_user_but_never_others(self):
        self.add("Drill home")
        club = self.add("Drill club", type="area", inventory=self.other_inventory)
        self.add("Drill strangers", type="area", inventory=self.foreign_inventory, tags=["secret"])
        self.assertEqual(self.names("drill"), ["Drill home"])
        found = self.get(q="drill", inventory="all")
        self.assertEqual([entry["name"] for entry in found], ["Drill club", "Drill home"])
        self.assertEqual(found[0]["inventory"], club.inventory_id)
        self.assertEqual(self.names("drill", inventory=str(self.foreign_inventory.pk)), [])
        page = self.get(inventory="all", limit=100)
        self.assertEqual((page["count"], page["filters"]["tag"]), (3, []))

    def test_needs_a_text_a_filter_or_a_limit(self):
        for text in (None, "", "  "):
            self.assertEqual(self.get(status=400, q=text)["params"], {"parameter": "q"})
        self.assertEqual(self.get(status=400, inventory=None, q="x")["params"], {"parameter": "inventory"})

    def test_answers_in_pages(self):
        for number in range(5):
            self.add(f"Drill {number}")
        page = self.get(q="drill", limit=2, offset=2)
        self.assertEqual((page["count"], [entry["name"] for entry in page["results"]]), (5, ["Drill 2", "Drill 3"]))
        self.assertEqual(self.get(q="drill", limit=2, offset=9)["results"], [])
        for name, value in (("limit", "0"), ("limit", "101"), ("limit", "x"), ("limit", ""), ("offset", "-1"), ("offset", "9" * 30)):
            with self.subTest(name=name, value=value):
                self.assertEqual(self.get(status=400, q="drill", **{"limit": 1, name: value})["params"]["parameter"], name)

    def test_number_of_queries_does_not_grow_with_the_results(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.get(q="drill", limit=100)
            return len(queries)

        category = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        self.add("Drill", tags=["a"], manufacturer="Bosch", category=category)
        count()  # The first request also creates the settings of the instance.
        few = count()
        for number in range(10):
            self.add(f"Drill {number}", tags=["a", "b"], manufacturer="Makita", category=category)
        self.assertEqual(count(), few)


class SearchFilterTests(SearchTestCase):
    def setUp(self):
        super().setUp()
        self.tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        self.toys = ArticleCategory.objects.create(inventory=self.inventory, name="Toys")
        self.add("Drill", category=self.tools, manufacturer="Bosch", tags=["garden", "loud"])
        self.add("Saw", category=self.tools, manufacturer="BOSCH ", tags=["loud"])
        self.add("Train", category=self.toys, manufacturer="Brio", tags=["loud"])
        self.add("Rope", tags=["garden"])

    def test_filters_without_a_text(self):
        self.assertEqual(self.names(category="tools"), ["Drill", "Saw"])
        self.assertEqual(self.names(category=["Tools", "Toys"]), ["Drill", "Saw", "Train"])
        self.assertEqual(self.names(tag=["loud", "garden"]), ["Drill"])
        self.assertEqual(self.names(tag=""), ["Keller"])
        self.assertEqual(self.names(tag=["", "loud"]), [])
        self.assertEqual(self.names(manufacturer="bosch"), ["Drill", "Saw"])
        self.assertEqual(self.names(manufacturer=["bosch", ""]), ["Drill", "Keller", "Rope", "Saw"])
        self.assertEqual(self.names(category="tools", tag="garden", manufacturer="bosch"), ["Drill"])
        self.assertEqual(self.names("saw", category="toys"), [])

    def test_counts_what_each_choice_leaves(self):
        self.assertEqual(self.choices("category"), [("Tools", 2), ("Toys", 1), ("", 2)])
        self.assertEqual(self.choices("tag"), [("loud", 3), ("garden", 2), ("", 1)])
        self.assertEqual(self.choices("manufacturer")[0][1], 2)
        # A second category would widen the choice, a second tag narrows it.
        self.assertEqual(self.choices("category", category="Tools"), [("Tools", 2), ("Toys", 1), ("", 2)])
        self.assertEqual(self.choices("tag", tag="garden"), [("garden", 2), ("loud", 1)])
        self.assertEqual(self.choices("tag", category="Toys"), [("loud", 1)])
        self.assertEqual(self.choices("category", q="saw"), [("Tools", 1)])

    def test_every_count_is_the_number_of_results(self):
        for chosen in ({}, {"tag": ["loud"]}, {"category": ["tools"], "manufacturer": ["bosch"]}):
            for name, choices in self.get(limit=1, **chosen)["filters"].items():
                for choice in choices:
                    before = chosen.get(name, []) if name == "tag" else []
                    params = {**chosen, name: [*before, choice["key"]]}
                    with self.subTest(params=params):
                        self.assertEqual(self.get(limit=1, **params)["count"], choice["count"])

    def test_keeps_a_choice_that_leaves_nothing(self):
        page = self.get(limit=10, category="Renamed")
        self.assertEqual(page["count"], 0)
        self.assertIn({"key": "renamed", "name": "renamed", "count": 0}, page["filters"]["category"])

    def test_has_no_choices_without_values(self):
        ArticleFieldValue.objects.all().delete()
        self.assertEqual(self.choices("manufacturer"), [])

    def test_the_field_of_the_category_wins(self):
        entry = self.add("Lamp", category=self.toys, manufacturer="Global")
        self.set_value(entry, "manufacturer", "Own", category=self.toys)
        self.assertEqual(self.names(manufacturer="own"), ["Lamp"])
        self.assertEqual(self.names(manufacturer="global"), [])

    def test_merges_the_same_names_of_all_inventories(self):
        category = ArticleCategory.objects.create(inventory=self.other_inventory, name="tools")
        self.add("Club area", type="area", inventory=self.other_inventory, category=category)
        self.assertEqual(self.choices("category", inventory="all")[0], ("Tools", 3))

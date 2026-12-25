import csv
import io

from ..models import ArticleCategory, Barcode, InventoryEntry
from .tests_search import SearchTestCase


class EntryColumnTests(SearchTestCase):
    def setUp(self):
        super().setUp()
        tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools")
        box = self.add("Box", type="box")
        self.drill = self.add("drill", parent=box, quantity=10, tags=["b", "a"], category=tools, manufacturer="Bosch")
        self.saw = self.add("Äxte", quantity=9, description='Two "sharp", ones')
        self.lamp = self.add("Zange", quantity=2)
        self.set_value(self.drill, "pages", 9, field_type="number")
        self.set_value(self.saw, "pages", 10.5, field_type="number")
        Barcode.objects.create(entry=self.drill, kind="other", value="X-1")

    def export(self, status=200, **params):
        response = self.client.get("/api/search/export/", {"inventory": str(self.inventory.pk), **params})
        self.assertEqual(response.status_code, status)
        if status != 200:
            return response.data
        self.assertRegex(response["Content-Disposition"], r'filename="entries-[-\d]+\.csv"')
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))

    def test_sorts_by_a_column(self):
        self.assertEqual(self.names(type="article", sort="name"), ["Äxte", "drill", "Zange"])
        self.assertEqual(self.names(type="article", sort="-name"), ["Zange", "drill", "Äxte"])
        self.assertEqual(self.names(type="article", sort="quantity"), ["Zange", "Äxte", "drill"])
        self.assertEqual(self.names(type="article", sort="location"), ["Äxte", "Zange", "drill"])
        self.assertEqual(self.names(type="article", sort="-created"), ["Zange", "Äxte", "drill"])

    def test_entries_without_a_value_come_last(self):
        self.assertEqual(self.names(type="article", sort="field.pages"), ["drill", "Äxte", "Zange"])
        self.assertEqual(self.names(type="article", sort="-field.pages"), ["Äxte", "drill", "Zange"])
        self.assertEqual(self.names(type="article", sort="tags"), ["drill", "Äxte", "Zange"])
        for name in ("sort", "columns"):
            self.assertEqual(self.get(status=400, q="x", **{name: "password"})["params"], {"parameter": name})

    def test_pages_keep_the_order(self):
        pages = [self.get(type="article", sort="-quantity", limit=1, offset=offset)["results"][0]["name"] for offset in range(3)]
        self.assertEqual(pages, ["drill", "Äxte", "Zange"])

    def test_adds_columns_to_the_results(self):
        found = self.get(q="drill", limit=1, columns=["location", "tags", "field.manufacturer", "field.missing", "category"])["results"][0]
        self.assertEqual(found["columns"], {
            "location": "Keller / Box", "tags": ["a", "b"], "field.manufacturer": "Bosch", "field.missing": None, "category": "Tools",
        })
        self.assertNotIn("columns", self.get(q="drill")[0])

    def test_exports_all_results(self):
        rows = self.export(type="article", sort="name", columns=["name", "quantity", "location", "tags", "barcodes", "description", "field.pages"])
        self.assertEqual(rows, [
            ["name", "quantity", "location", "tags", "barcodes", "description", "field.pages"],
            ["Äxte", "9", "Keller", "", "", 'Two "sharp", ones', "10.5"],
            ["drill", "10", "Keller / Box", "a, b", "X-1", "", "9"],
            ["Zange", "2", "Keller", "", "", "", ""],
        ])
        self.assertEqual(len(self.export(q="bosch", columns="name")), 2)

    def test_texts_that_look_like_formulas_are_defused(self):
        category = ArticleCategory.objects.create(inventory=self.inventory, name="+Tools")
        box = self.add("@Box", type="box", parent=self.add("=Shelf", type="area"))
        entry = self.add(
            "=1+1", parent=box, category=category, description="\t=2+2", identifier="-X1", tags=["=a", "b"], manufacturer="-5",
        )
        self.set_value(entry, "colors", ["=red", "blue"], field_type="multiselect")
        Barcode.objects.create(entry=entry, kind="other", value="+49")
        columns = ["name", "identifier", "category", "description", "location", "tags", "barcodes", "field.manufacturer", "field.colors"]
        rows = self.export(type="article", sort="-created", columns=columns)
        self.assertEqual(rows[:2], [columns, [
            "'=1+1", "'-X1", "'+Tools", "'\t=2+2", "'=Shelf / @Box", "'=a, b", "'+49", "'-5", "'=red, blue",
        ]])

    def test_numbers_booleans_and_dates_stay_as_they_are(self):
        entry = self.add("Thermometer", quantity=3)
        self.set_value(entry, "lowest", -5, field_type="number")
        self.set_value(entry, "offset", -0.5, field_type="number")
        self.set_value(entry, "digital", True, field_type="boolean")
        self.set_value(entry, "bought", "2024-05-01", field_type="date")
        fields = ["field.lowest", "field.offset", "field.digital", "field.bought"]
        self.assertEqual(self.export(q="Thermometer", columns=["quantity", *fields, "created"])[1], [
            "3", "-5", "-0.5", "true", "2024-05-01", entry.created_at.isoformat(),
        ])

    def test_a_column_cannot_be_a_formula(self):
        for column in ("=1+1", "-name", "=field.x", "field.x=1", "field.x\n=1", "\tname"):
            self.assertEqual(self.export(status=400, q="x", columns=column)["params"], {"parameter": "columns"})

    def test_the_export_needs_columns_and_access(self):
        self.assertEqual(self.export(status=400, q="x")["params"], {"parameter": "columns"})
        InventoryEntry.objects.create(name="Secret", type="area", inventory=self.foreign_inventory)
        self.assertEqual(self.export(q="secret", inventory=str(self.foreign_inventory.pk), columns="name"), [["name"]])
        self.assertEqual(self.export(q="secret", inventory="all", columns="name"), [["name"]])
        self.client.logout()
        self.assertIn(self.client.get("/api/search/export/", {"q": "x", "columns": "name"}).status_code, (401, 403))

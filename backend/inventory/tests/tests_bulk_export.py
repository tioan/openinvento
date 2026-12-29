import csv
import io

from account_auth.models import InventoryRole
from account_auth.roles import change_role
from inventory.models import ArticleFieldValue, CategoryField, Tag

from .tests_bulk import BulkTestCase


class BulkExportTests(BulkTestCase):
    def export(self, *entries, columns):
        response = self.client.post(
            "/api/entries/bulk/export/", {"entries": [str(entry.pk) for entry in entries], "columns": columns}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response, list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))

    def test_only_the_selected_entries_in_the_order_of_the_request(self):
        field = CategoryField.objects.create(inventory=self.inventory, label="Colour", key="colour", field_type="text")
        ArticleFieldValue.objects.create(entry=self.nails, field=field, value="blue")
        self.screws.tags.add(Tag.objects.create(inventory=self.inventory, name="Metal"))
        response, rows = self.export(self.screws, self.nails, columns=["name", "location", "tags", "field.colour"])
        self.assertEqual(rows, [
            ["name", "location", "tags", "field.colour"],
            ["Screws", "Garage / Box", "Metal", ""],
            ["Nails", "Garage", "", "blue"],
        ])
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertRegex(response["Content-Disposition"], r'^attachment; filename="entries-\d{4}-\d\d-\d\d\.csv"$')

    def test_formulas_are_defused(self):
        self.nails.name = "=1+1"
        self.nails.save()
        self.assertEqual(self.export(self.nails, columns=["name"])[1], [["name"], ["'=1+1"]])

    def test_a_viewer_may(self):
        change_role(self.inventory, self.anna, InventoryRole.VIEWER)
        self.assertEqual(self.export(self.nails, columns=["name"])[1], [["name"], ["Nails"]])

    def test_the_columns_have_to_be_known(self):
        for wrong in ([], ["name", "secret"], "name", None, [1], ["name"] * 101):
            with self.subTest(wrong):
                self.refused("export", self.nails, columns=wrong, code="invalid_parameter")

    def test_nothing_of_an_inventory_of_others(self):
        hidden = self.make("Hidden", "article", inventory=self.make_inventory("Secret", self.stranger))
        self.refused("export", self.nails, hidden, columns=["name"], code="inaccessible_items")

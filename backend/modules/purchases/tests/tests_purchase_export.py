"""The purchases as a CSV file and with their receipts in a ZIP file."""

import csv
import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from account_auth.models import UserAPIKey
from inventory.models import InventoryEntry

from ..models import COMMERCIAL_FIELDS, COMMERCIAL_LINE_FIELDS, Receipt
from .base import PDF, PurchasesTestCase
from .tests_commercial import INVOICE, CommercialTestCase


class ExportMixin:
    def export(self, user=None, file="csv", **query):
        return self.call(user or self.viewer, "get", f"{self.base}export/", {"file": file, **query})

    def rows(self, **query):
        response = self.export(**query)
        self.assertEqual(response.status_code, 200, response.content)
        return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))

    def archive(self, **query):
        """{name: content} of the ZIP file."""
        response = self.export(file="zip", **query)
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
            self.assertIsNone(archive.testzip())
            return {name: archive.read(name) for name in archive.namelist()}


class PurchaseExportTests(ExportMixin, PurchasesTestCase):
    def test_one_row_per_line(self):
        purchase = self.purchase(
            self.line("30.00", quantity=3, pieces=[{"serial_number": "SN-1"}, {"serial_number": "SN-2"}]),
            self.line("10.00", warranty_until="2028-03-01"), postage="4.00", order_number="A-1", note="For the shop",
        )
        self.give_back(purchase, refund="9.50")
        first, second = self.rows()
        self.assertEqual(first, {
            "purchase": purchase["uuid"], "purchased_on": "2026-03-01", "shop": "Example Shop", "order_number": "A-1",
            "currency": "EUR", "article": "Clamp", "quantity": "3", "amount": "30.00", "amount_with_shares": "33.00",
            "warranty_until": "", "serial_numbers": "SN-1, SN-2", "returned": "1", "refund": "9.50",
            "postage": "4.00", "discount": "0.00", "note": "For the shop", "receipts": "", "receipt_links": "",
        })
        # Postage only once, so that the column can be added up.
        self.assertEqual((second["postage"], second["discount"], second["amount_with_shares"]), ("", "", "11.00"))
        self.assertEqual((second["purchase"], second["warranty_until"]), (purchase["uuid"], "2028-03-01"))

    def test_unknown_and_free_are_different(self):
        self.purchase(self.line(None), self.line("0"), postage="1.00")
        self.assertEqual([(row["amount"], row["amount_with_shares"]) for row in self.rows()], [("", ""), ("0.00", "0.00")])

    def test_the_period_and_purchases_without_a_date(self):
        for shop, day in (("Late", "2026-12-31"), ("Early", "2026-01-01"), ("Before", "2025-12-31"), ("Undated", None)):
            self.purchase(shop=shop, purchased_on=day)
        self.assertEqual([row["shop"] for row in self.rows(first="2026-01-01", last="2026-12-31")], ["Early", "Late"])
        self.assertCountEqual([row["shop"] for row in self.rows()], ["Before", "Early", "Late", "Undated"])

    def test_wrong_questions(self):
        for query in (
            {"file": "pdf"}, {"first": "2026-01-01"}, {"last": "2026-01-01"}, {"first": "x", "last": "y"},
            {"first": "2026-02-01", "last": "2026-01-01"},
        ):
            with self.subTest(query=query):
                self.assertEqual(self.export(**query).status_code, 400)

    def test_nothing_is_a_formula(self):
        self.article.name = "=1+1"
        self.article.save()
        self.purchase(self.line(pieces=[{"serial_number": "+49"}]), shop="@shop", order_number="-1", note="\t=2")
        [row] = self.rows()
        for column in ("article", "serial_numbers", "shop", "order_number", "note"):
            self.assertTrue(row[column].startswith("'"), column)

    def test_an_empty_purchase_still_has_a_row(self):
        purchase = self.purchase(postage="3.00")
        self.call(self.recorder, "delete", f"lines/{purchase['lines'][0]['id']}/")
        [row] = self.rows()
        self.assertEqual((row["article"], row["postage"]), ("", "3.00"))

    def test_names_from_another_inventory_stay_there(self):
        self.purchase()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.elsewhere, name="Secret")
        self.assertEqual(self.rows()[0]["article"], "Clamp")

    def test_private_inventories_have_no_commercial_columns(self):
        self.purchase()
        self.assertFalse({*COMMERCIAL_FIELDS, *COMMERCIAL_LINE_FIELDS, "cancelled_on"} & set(self.rows()[0]))

    def test_receipts_come_with_the_names_in_the_table(self):
        purchase = self.purchase()
        self.add_receipt(purchase, file=SimpleUploadedFile("Secret name.PDF", PDF))
        self.add_receipt(purchase, link="https://shop.example/1")
        other = self.purchase(purchased_on="2025-01-01")
        self.add_receipt(other, file=SimpleUploadedFile("other.pdf", PDF))
        files = self.archive(first="2026-01-01", last="2026-12-31")
        [row] = csv.DictReader(io.StringIO(files.pop("purchases.csv").decode("utf-8-sig")))
        self.assertEqual(files, {f"receipts/{row['receipts']}": PDF})
        self.assertRegex(row["receipts"], r"^receipt-2026-03-01-[0-9a-f]{8}\.pdf$")
        self.assertEqual(row["receipt_links"], "https://shop.example/1")
        # The same name as when it is downloaded alone.
        receipt = Receipt.objects.exclude(file="").get(purchase=purchase["uuid"])
        response = self.call(self.viewer, "get", f"receipts/{receipt.pk}/")
        self.assertIn(row["receipts"], response["Content-Disposition"])
        self.assertNotIn("Secret", " ".join(files))

    def test_a_missing_file_is_named(self):
        self.add_receipt(self.purchase(), file=SimpleUploadedFile("invoice.pdf", PDF))
        receipt = Receipt.objects.get()
        receipt.file.storage.delete(receipt.file.name)
        files = self.archive()
        self.assertEqual(set(files), {"purchases.csv", "missing-receipts.txt"})
        self.assertIn(str(receipt.pk)[:8], files["missing-receipts.txt"].decode())

    def test_only_who_may_see_purchases_gets_it(self):
        self.purchase(self.line("12.34"), shop="Secret Shop")
        self.member.is_superuser = True
        self.member.save()
        for user in (self.owner, self.recorder, self.viewer):
            self.assertEqual(self.export(user).status_code, 200)
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.owner)
        with_key = APIClient()
        with_key.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        for file in ("csv", "zip"):
            self.assertError(self.export(self.member, file), 403, "purchases_access_required")
            self.assertError(self.export(self.stranger, file), 404, "not_found")
            for client in (with_key, APIClient()):
                response = client.get(f"/api/purchases/{self.base}export/", {"file": file})
                self.assertIn(response.status_code, (401, 403))

    def test_the_number_of_queries_does_not_depend_on_the_purchases(self):
        self.purchase(self.line(), self.line())
        before = self.count_queries()
        for _ in range(5):
            self.give_back(self.purchase(self.line(pieces=[]), self.line()))
        self.assertEqual(self.count_queries(), before)

    def count_queries(self):
        with CaptureQueriesContext(connection) as queries:
            self.export()
        return len(queries)


class CommercialExportTests(ExportMixin, CommercialTestCase):
    def test_everything_on_the_invoice(self):
        self.purchase(self.line("11.90", tax_rate="19", net_amount="10.00"), self.line(tax_rate="0"), **INVOICE)
        first, second = self.rows()
        self.assertEqual({name: first[name] for name in INVOICE}, INVOICE)
        self.assertEqual((first["tax_rate"], first["net_amount"]), ("19.00", "10.00"))
        # 0 percent isn't the same as no rate.
        self.assertEqual((second["tax_rate"], second["net_amount"], second["postage_net"]), ("0.00", "", ""))

    def test_cancelled_ones_only_if_wanted(self):
        purchase = self.purchase(shop="Wrong Shop")
        self.purchase()
        self.cancel(purchase, reason="=Twice")
        self.assertEqual([row["shop"] for row in self.rows()], ["Example Shop"])
        self.assertNotIn("cancelled_on", self.rows()[0])
        cancelled, other = self.rows(cancelled="true")
        self.assertRegex(cancelled["cancelled_on"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual((cancelled["cancel_reason"], other["cancelled_on"]), ("'=Twice", ""))

    def test_replaced_receipts_say_so(self):
        receipt = self.add_receipt(self.purchase(), link="https://shop.example/1").json()
        self.call(self.recorder, "patch", f"receipts/{receipt['uuid']}/", {"replaced": True})
        self.assertEqual(self.rows()[0]["receipt_links"], "https://shop.example/1 (replaced)")

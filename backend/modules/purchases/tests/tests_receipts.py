import re
from io import BytesIO

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from PIL import Image

from ..models import Purchase, Receipt
from .base import PDF, PurchasesTestCase


def photo(format="JPEG"):
    """A small photo with something in its metadata."""
    output = BytesIO()
    exif = Image.Exif()
    exif[0x010E] = "Taken in the example shop"
    Image.new("RGB", (4, 4), "white").save(output, format=format, exif=exif)
    return output.getvalue()


class ReceiptTests(PurchasesTestCase):
    def setUp(self):
        super().setUp()
        self.recorded = self.purchase()

    def upload(self, name, content):
        return self.add_receipt(self.recorded, file=SimpleUploadedFile(name, content))

    def test_files_come_back_unchanged_under_another_name(self):
        for name, content in (("Invoice for Jo.pdf", PDF), ("a.JPG", photo()), ("b.png", photo("PNG"))):
            with self.subTest(name=name):
                response = self.upload(name, content)
                self.assertEqual(response.status_code, 201, response.content)
                self.assertNotIn("Jo", response.content.decode())
                stored = Receipt.objects.get(pk=response.json()["uuid"])
                self.assertRegex(stored.file.name, r"^purchase-receipts/[0-9a-f-]{36}\.(pdf|jpg|png)\Z")
                download = self.call(self.viewer, "get", f"receipts/{stored.pk}/")
                self.assertEqual(b"".join(download.streaming_content), content)
                extension = re.escape(stored.file.name[-4:])
                self.assertRegex(
                    download["Content-Disposition"], rf'^attachment; filename="receipt-2026-03-01-[0-9a-f]{{8}}{extension}"\Z',
                )
                self.assertEqual((download["Cache-Control"], download["X-Content-Type-Options"]), ("private, no-store", "nosniff"))

    def test_other_files_are_refused(self):
        for name, content in (
            ("a.html", b"<script></script>"), ("a.svg", b"<svg/>"), ("a.pdf", b"<script></script>"), ("a.jpg", PDF),
            ("a.pdf", b""), ("a.zip", b"PK"), ("a", PDF), ("a.pdf", PDF + b"x" * 4 * 1024 * 1024),
        ):
            with self.subTest(name=name):
                self.assertError(self.upload(name, content), 400, "validation_error")
        self.assertFalse(Receipt.objects.exists())
        self.assertFalse(default_storage.exists("purchase-receipts"))

    def test_links(self):
        response = self.add_receipt(self.recorded, link="https://shop.example/invoice?id=1")
        self.assertEqual((response.status_code, response.json()["link"]), (201, "https://shop.example/invoice?id=1"))
        self.assertEqual(self.call(self.viewer, "get", f"receipts/{response.json()['uuid']}/").status_code, 404)
        for link in ("javascript:alert(1)", "ftp://shop.example/1", "file:///etc/passwd", "shop.example", "data:text/html,x", ""):
            with self.subTest(link=link):
                self.assertError(self.add_receipt(self.recorded, link=link), 400, "validation_error")

    def test_either_a_file_or_a_link(self):
        both = {"file": SimpleUploadedFile("a.pdf", PDF), "link": "https://shop.example/1"}
        self.assertError(self.add_receipt(self.recorded, **both), 400, "validation_error")
        self.assertError(self.add_receipt(self.recorded), 400, "validation_error")
        for fields in ({}, {"file": "a.pdf", "link": "https://shop.example/1"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Receipt.objects.create(purchase=Purchase.objects.get(), **fields)

    def test_deleting_removes_the_file(self):
        for number, delete in enumerate((
            lambda receipt: self.call(self.recorder, "delete", f"receipts/{receipt.pk}/"),
            lambda receipt: self.call(self.recorder, "delete", f"purchases/{self.recorded['uuid']}/"),
            lambda receipt: self.inventory.delete(),
        )):
            with self.subTest(number=number):
                if not Purchase.objects.exists():
                    self.recorded = self.purchase()
                receipt = Receipt.objects.get(pk=self.upload("a.pdf", PDF).json()["uuid"])
                name = receipt.file.name
                with self.captureOnCommitCallbacks(execute=True):
                    delete(receipt)
                    self.assertTrue(default_storage.exists(name))
                self.assertFalse(default_storage.exists(name))
                self.assertFalse(Receipt.objects.filter(pk=receipt.pk).exists())

    def test_receipts_stay_when_the_article_is_deleted(self):
        receipt = self.upload("a.pdf", PDF).json()
        with self.captureOnCommitCallbacks(execute=True):
            self.article.delete()
        self.assertEqual(self.call(self.viewer, "get", f"receipts/{receipt['uuid']}/").status_code, 200)

    def test_a_missing_file_is_a_404(self):
        receipt = Receipt.objects.get(pk=self.upload("a.pdf", PDF).json()["uuid"])
        default_storage.delete(receipt.file.name)
        self.assertEqual(self.call(self.viewer, "get", f"receipts/{receipt.pk}/").status_code, 404)

    def test_several_per_purchase_in_their_order(self):
        for number in range(3):
            self.add_receipt(self.recorded, link=f"https://shop.example/{number}")
        links = [receipt["link"][-1] for receipt in self.call(self.viewer, "get", f"purchases/{self.recorded['uuid']}/").json()["receipts"]]
        self.assertEqual(links, ["0", "1", "2"])

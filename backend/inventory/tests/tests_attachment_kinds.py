import csv
import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from test_support import CREDENTIAL

from ..models import ArticleAttachment, Inventory, InventoryEntry
from .tests_attachment_names import png


class AttachmentKindTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.user)
        self.box = InventoryEntry.objects.create(
            inventory=self.inventory, type="box", name="Tools",
            parent=InventoryEntry.objects.create(inventory=self.inventory, type="area", name="Workshop"),
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.url = f"/api/article-attachments/?entry={self.box.pk}"

    def upload(self, file_name="manual.pdf", content=b"%PDF-1.4", **data):
        return self.client.post(self.url, {"file": SimpleUploadedFile(file_name, content), **data}, format="multipart")

    def add_link(self, **data):
        return self.client.post(self.url, {"link": "https://maker.example/manual?a=1", "name": "Manual", **data}, format="json")

    def test_a_kind_can_be_chosen_and_changed(self):
        self.assertEqual(self.upload().json()["kind"], "other")
        self.assertEqual(self.upload("photo.png", png()).json()["kind"], "photo")
        self.assertEqual(self.upload("receipt.png", png(), kind="receipt").json()["kind"], "receipt")
        self.assertEqual(self.upload(kind="invoice").status_code, 400)
        uploaded = self.upload(kind="manual").json()
        url = f"/api/article-attachments/?id={uploaded['id']}"
        changed = self.client.patch(url, {"kind": "warranty"}, format="json").json()
        self.assertEqual((changed["kind"], changed["name"]), ("warranty", "manual.pdf"))
        self.assertEqual(self.client.patch(url, {"kind": "invoice"}, format="json").status_code, 400)

    def test_a_missing_file_does_not_hide_the_others(self):
        missing, other = self.upload("missing.pdf").json(), self.upload("other.pdf").json()
        file = ArticleAttachment.objects.get(pk=missing["id"]).file
        file.storage.delete(file.name)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual({row["id"]: row["size"] for row in response.json()}, {missing["id"]: None, other["id"]: 8})

    def test_a_link_has_an_address_and_a_name_but_no_file(self):
        response = self.add_link(kind="manual")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assertEqual(
            (data["url"], data["link"], data["name"], data["kind"], data["size"], data["extension"], data["is_image"]),
            ("https://maker.example/manual?a=1", "https://maker.example/manual?a=1", "Manual", "manual", None, "", False),
        )
        url = f"/api/article-attachments/?id={data['id']}"
        self.assertEqual(self.client.patch(url, {"name": " "}, format="json").status_code, 400)
        changed = self.client.patch(url, {"name": "Video", "link": "https://other.example"}, format="json").json()
        self.assertEqual((changed["name"], changed["link"]), ("Video", "https://maker.example/manual?a=1"))
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_other_addresses_and_links_without_a_name_are_refused(self):
        for link in ("javascript:alert(1)", "data:text/html,x", "ftp://maker.example/a", "maker.example", "https://" + "a" * 2100 + ".example"):
            with self.subTest(link[:30]):
                self.assertEqual(self.add_link(link=link).status_code, 400)
        self.assertEqual(self.add_link(name="").status_code, 400)
        self.assertFalse(ArticleAttachment.objects.exists())

    def test_an_attachment_is_either_a_file_or_a_link(self):
        self.assertEqual(self.upload(link="https://maker.example").status_code, 400)
        self.assertEqual(self.client.post(self.url, {"name": "Nothing"}, format="json").status_code, 400)
        for values in ({}, {"file": "attachments/a.pdf", "link": "https://maker.example"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                ArticleAttachment.objects.create(entry=self.box, name="Both or none", **values)

    def test_the_export_and_deleting_the_entry_work_with_links(self):
        self.add_link()
        self.upload(kind="manual")
        response = self.client.get(f"/api/inventories/{self.inventory.pk}/export/")
        archive = zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))
        rows = {row["link"]: row for row in csv.DictReader(io.StringIO(archive.read("attachments.csv").decode("utf-8-sig")))}
        self.assertEqual(rows["https://maker.example/manual?a=1"]["archive_file"], "")
        self.assertEqual(rows[""]["kind"], "manual")
        self.box.delete()
        self.assertFalse(ArticleAttachment.objects.exists())

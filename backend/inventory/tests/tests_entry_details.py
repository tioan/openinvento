"""Attachments and field values belong to entries of every type."""

import csv
import io
import json
import zipfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser, Notification
from test_support import CREDENTIAL

from ..importers import import_inventory
from ..jobs.date_field_sync import sync_date_field_notifications
from ..models import (
    ArticleAttachment,
    ArticleFieldValue,
    CategoryField,
    Inventory,
    InventoryEntry,
)


class EntryDetailsTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.user)
        self.area = self.entry("area", "Workshop")
        self.shelf = self.entry("shelf", "Shelf A", self.area)
        self.box = self.entry("box", "First-aid box", self.shelf)
        self.article = self.entry("article", "Plaster", self.box)
        self.field = CategoryField.objects.create(
            inventory=self.inventory, label="Inspection date", key="inspection_date", field_type="date",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def entry(self, entry_type, name, parent=None):
        return InventoryEntry.objects.create(inventory=self.inventory, type=entry_type, name=name, parent=parent)

    @property
    def entries(self):
        return self.area, self.shelf, self.box, self.article

    def upload(self, entry, name="Plan"):
        return self.client.post(
            f"/api/article-attachments/?entry={entry.uuid}",
            {"file": SimpleUploadedFile("plan.pdf", b"%PDF-1.4"), "name": name}, format="multipart",
        )

    def change(self, entry, **data):
        return self.client.patch(f"/api/entries/{entry.uuid}/", data, format="json")

    def test_every_type_can_have_attachments(self):
        for entry in self.entries:
            with self.subTest(entry.type):
                uploaded = self.upload(entry)
                self.assertEqual(uploaded.status_code, 201, uploaded.content)
                listed = self.client.get(f"/api/article-attachments/?entry={entry.uuid}").json()
                self.assertEqual([item["name"] for item in listed], ["Plan"])
                self.assertEqual(self.client.delete(f"/api/article-attachments/?id={listed[0]['id']}").status_code, 204)

    def test_attachments_of_places_stay_within_the_inventory(self):
        attachment = self.upload(self.area).json()
        self.client.force_authenticate(CustomUser.objects.create_user(username="other", password=CREDENTIAL))
        self.assertEqual(self.upload(self.area).status_code, 404)
        self.assertEqual(self.client.get(f"/api/article-attachments/?entry={self.area.uuid}").status_code, 404)
        self.assertEqual(self.client.get(f"/media/{ArticleAttachment.objects.get(pk=attachment['id']).file.name}").status_code, 404)

    def test_every_type_can_have_field_values(self):
        for entry in self.entries:
            with self.subTest(entry.type):
                value = {"field": str(self.field.pk), "value": "2027-03-14", "notify_on_date": True}
                response = self.change(entry, field_values_input=[value])
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["field_values"], [{**value, "key": "inspection_date"}])
                self.assertIn(str(self.field.pk), [field["uuid"] for field in response.json()["category_fields"]])
                self.assertEqual(self.change(entry, field_values_remove_input=[str(self.field.pk)]).json()["field_values"], [])

    def test_a_place_can_be_created_with_field_values(self):
        response = self.client.post("/api/entries/", {
            "inventory": str(self.inventory.pk), "type": "box", "name": "Tools", "parent": str(self.area.pk),
            "field_values_input": [{"field": str(self.field.pk), "value": "2027-03-14"}],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["field_values"][0]["value"], "2027-03-14")

    def test_fields_of_another_inventory_are_refused(self):
        other = CategoryField.objects.create(inventory=Inventory.objects.create(name="Other"), label="Other", field_type="text")
        self.assertEqual(self.change(self.box, field_values_input=[{"field": str(other.pk), "value": "x"}]).status_code, 400)

    def test_date_reminders_open_a_page_that_exists(self):
        for entry in self.entries:
            ArticleFieldValue.objects.create(
                entry=entry, field=self.field, value=timezone.localdate().isoformat(), notify_on_date=True,
            )
        sync_date_field_notifications(self.user)
        links = {item.metadata["article_name"]: item.link for item in Notification.objects.filter(kind="date_reminder")}
        self.assertEqual(links, {
            "Workshop": f"/app/areas/{self.area.pk}",
            "Shelf A": f"/app/shelves/{self.shelf.pk}",
            "First-aid box": f"/app/boxes/{self.box.pk}",
            "Plaster": f"/app/articles/{self.article.pk}",
        })

    def test_the_export_has_the_entry_and_the_file_of_every_attachment(self):
        for entry in self.entries:
            self.upload(entry, name=entry.name)
        response = self.client.get(f"/api/inventories/{self.inventory.pk}/export/")
        self.assertEqual(response.status_code, 200)
        archive = zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))
        rows = list(csv.DictReader(io.StringIO(archive.read("attachments.csv").decode("utf-8-sig"))))
        self.assertEqual({row["name"]: row["entry"] for row in rows}, {entry.name: str(entry.pk) for entry in self.entries})
        for row in rows:
            self.assertEqual(archive.read(row["archive_file"]), b"%PDF-1.4")
        entries = {row["uuid"]: row for row in csv.DictReader(io.StringIO(archive.read("entries.csv").decode("utf-8-sig")))}
        self.assertEqual(json.loads(entries[str(self.area.pk)]["field_values"]), [])


class HomeboxPlacesTests(TestCase):
    homebox = "inventory.import.homebox"

    def test_locations_keep_their_attachments_and_fields(self):
        inventory = Inventory.objects.create(name="Home")
        tree = [{"id": "place", "name": "Workshop", "type": "location", "children": []}]
        details = {
            "attachments": [
                {"id": "plan", "title": "Floor plan.pdf", "type": "manual"},
                {"id": "shop", "title": "Shop", "type": "attachment", "mimeType": "link/url", "path": "https://shop.example/1"},
                {"id": "bad", "title": "Bad", "type": "attachment", "mimeType": "link/url", "path": "javascript:alert(1)"},
            ],
            "fields": [{"name": "Key number", "type": "text", "textValue": "12"}],
        }
        with (
            patch(f"{self.homebox}._get_entity_tree", return_value=tree),
            patch(f"{self.homebox}._get_items", return_value=[]),
            patch(f"{self.homebox}._entity_details", return_value=details),
            patch(f"{self.homebox}._request", return_value=(b"%PDF-1.4", "application/pdf")),
        ):
            import_inventory("homebox", inventory, {"base_url": "https://homebox.example", "token": "token"})
        area = InventoryEntry.objects.get(inventory=inventory, name="Workshop")
        self.assertEqual(area.type, "area")
        self.assertEqual(
            sorted(area.attachments.values_list("name", "kind", "link")),
            [("Floor_plan.pdf", "manual", ""), ("Shop", "other", "https://shop.example/1")],
        )
        self.assertEqual([value.value for value in area.field_values.all()], ["12"])

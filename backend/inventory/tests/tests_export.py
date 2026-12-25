"""Tests that describe what the inventory export (a ZIP with CSV tables and images) contains today."""

import csv
import io
import json
import shutil
import tempfile
import zipfile

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from test_support import CREDENTIAL

from ..models import (
    ArticleAttachment,
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    EntryPhoto,
    EntryTemplate,
    EntryTemplateValue,
    Inventory,
    InventoryEntry,
    Tag,
)


def png_bytes(color="red"):
    output = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(output, "PNG")
    return output.getvalue()


class InventoryExportTests(TestCase):
    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        media_settings = override_settings(MEDIA_ROOT=media_root)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

        self.user = CustomUser.objects.create_user(username="exporter", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.user)
        self.other_inventory = Inventory.objects.create(name="Office")
        self.client = APIClient()
        self.client.force_login(self.user)

    def create_article(self, name="Drill", **kwargs):
        return InventoryEntry.objects.create(inventory=self.inventory, type="article", name=name, **kwargs)

    def export(self):
        response = self.client.get(f"/api/inventories/{self.inventory.uuid}/export/")
        self.assertEqual(response.status_code, 200)
        archive = zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))
        self.addCleanup(archive.close)
        return archive

    @staticmethod
    def rows(archive, table):
        return list(csv.DictReader(io.StringIO(archive.read(table).decode("utf-8-sig"), newline="")))

    def test_the_download_is_a_zip_named_after_the_inventory(self):
        response = self.client.get(f"/api/inventories/{self.inventory.uuid}/export/")

        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertEqual(
            response["Content-Disposition"], f'attachment; filename="inventory-{self.inventory.uuid}-csv-export.zip"'
        )
        response.close()

    def test_people_without_access_get_no_export(self):
        response = self.client.get(f"/api/inventories/{self.other_inventory.uuid}/export/")
        self.assertEqual(response.status_code, 404)

        response = APIClient().get(f"/api/inventories/{self.inventory.uuid}/export/")
        self.assertIn(response.status_code, (401, 403))

    def test_an_inventory_without_entries_has_all_tables_with_their_headers(self):
        archive = self.export()

        self.assertEqual(archive.namelist(), [
            "inventory.csv", "entries.csv", "categories.csv", "category_fields.csv", "entry_templates.csv",
            "photos.csv", "pieces.csv", "attachments.csv", "history.csv",
        ])
        self.assertEqual(self.rows(archive, "entries.csv"), [])
        for table in ("entry_templates.csv", "photos.csv", "pieces.csv", "attachments.csv", "history.csv"):
            with self.subTest(table=table):
                self.assertEqual(self.rows(archive, table), [])
                self.assertTrue(archive.read(table).decode("utf-8-sig").strip())

    def test_every_table_starts_with_a_byte_order_mark_for_excel(self):
        archive = self.export()

        for table in archive.namelist():
            with self.subTest(table=table):
                self.assertTrue(archive.read(table).startswith(b"\xef\xbb\xbf"))

    def test_the_inventory_table_has_one_row(self):
        (row,) = self.rows(self.export(), "inventory.csv")

        self.assertEqual(row["uuid"], str(self.inventory.uuid))
        self.assertEqual(row["name"], "Home")
        self.assertEqual(row["identifier"], self.inventory.identifier)

    def test_entries_point_to_their_parent_and_category(self):
        category = ArticleCategory.objects.get(inventory=self.inventory, name="electronics")
        area = InventoryEntry.objects.create(inventory=self.inventory, type="area", name="Workshop")
        article = self.create_article(parent=area, category=category, quantity=3, stock_tracking=True)

        rows = {row["name"]: row for row in self.rows(self.export(), "entries.csv")}

        self.assertEqual(rows["Workshop"]["parent"], "")
        self.assertEqual(rows["Workshop"]["type"], "area")
        drill = rows["Drill"]
        self.assertEqual(drill["uuid"], str(article.uuid))
        self.assertEqual(drill["identifier"], article.identifier)
        self.assertEqual(drill["parent"], str(area.uuid))
        self.assertEqual(drill["category"], str(category.uuid))
        self.assertEqual(drill["quantity"], "3")
        self.assertEqual(drill["stock_tracking"], "True")

    def test_names_keep_umlauts_separators_and_line_breaks(self):
        name = 'Müller; "Größe", 5 µm'
        self.create_article(name, description="First line\nSecond line")

        (row,) = self.rows(self.export(), "entries.csv")

        self.assertEqual(row["name"], name)
        self.assertEqual(row["description"], "First line\nSecond line")

    def test_field_values_and_tags_are_json_in_a_cell(self):
        field = CategoryField.objects.get(inventory=self.inventory, category=None, key="manufacturer")
        article = self.create_article()
        ArticleFieldValue.objects.create(entry=article, field=field, value="Müller")
        article.tags.add(Tag.objects.create(inventory=self.inventory, name="Lendable", color="#ff0000"))

        (row,) = self.rows(self.export(), "entries.csv")

        self.assertEqual(json.loads(row["field_values"]), [
            {"field": str(field.uuid), "key": "manufacturer", "value": "Müller", "notify_on_date": False},
        ])
        self.assertIn("Müller", row["field_values"])
        self.assertEqual([tag["name"] for tag in json.loads(row["tag_details"])], ["Lendable"])

    def test_columns_that_only_accept_input_are_empty(self):
        article = self.create_article()
        article.tags.add(Tag.objects.create(inventory=self.inventory, name="Lendable"))

        (row,) = self.rows(self.export(), "entries.csv")

        for column in ("field_values_input", "field_values_remove_input", "barcodes_input", "tags"):
            with self.subTest(column=column):
                self.assertEqual(row[column], "")

    def test_categories_and_their_fields_are_tables_of_their_own(self):
        category = ArticleCategory.objects.create(inventory=self.inventory, name="Tools", prefix="T", icon="Hammer")
        CategoryField.objects.create(
            inventory=self.inventory, category=category, label="Power", field_type="select", options=["battery", "cable"]
        )

        archive = self.export()

        categories = {row["name"]: row for row in self.rows(archive, "categories.csv")}
        self.assertEqual(categories["Tools"]["uuid"], str(category.uuid))
        self.assertEqual(categories["Tools"]["prefix"], "T")
        self.assertEqual(categories["Tools"]["icon"], "Hammer")
        fields = {(row["category"], row["key"]): row for row in self.rows(archive, "category_fields.csv")}
        power = fields[(str(category.uuid), "power")]
        self.assertEqual(power["field_type"], "select")
        self.assertEqual(json.loads(power["options"]), ["battery", "cable"])
        # A field for all categories has no category.
        self.assertIn(("", "manufacturer"), fields)

    def test_the_image_of_an_entry_is_in_the_archive(self):
        content = png_bytes()
        article = self.create_article(image=ContentFile(content, name="drill.png"))
        self.create_article("Hammer")

        archive = self.export()

        rows = {row["name"]: row for row in self.rows(archive, "entries.csv")}
        self.assertEqual(rows["Drill"]["image_archive_file"], f"files/{article.image.name}")
        self.assertEqual(archive.read(rows["Drill"]["image_archive_file"]), content)
        self.assertEqual(rows["Hammer"]["image_archive_file"], "")

    def test_an_image_used_by_two_entries_is_stored_once(self):
        first = self.create_article(image=ContentFile(png_bytes(), name="drill.png"))
        second = self.create_article("Second drill")
        InventoryEntry.objects.filter(pk=second.pk).update(image=first.image.name)

        archive = self.export()

        self.assertEqual(archive.namelist().count(f"files/{first.image.name}"), 1)
        paths = {row["image_archive_file"] for row in self.rows(archive, "entries.csv")}
        self.assertEqual(paths, {f"files/{first.image.name}"})

    def test_an_image_path_outside_the_media_folder_is_skipped(self):
        article = self.create_article()
        for path in ("../secret.png", "/etc/secret.png", "articles\\..\\..\\secret.png"):
            with self.subTest(path=path):
                InventoryEntry.objects.filter(pk=article.pk).update(image=path)

                archive = self.export()

                self.assertEqual(self.rows(archive, "entries.csv")[0]["image_archive_file"], "")
                self.assertFalse([name for name in archive.namelist() if "secret" in name])

    def test_attachments_come_with_their_file_and_their_entry(self):
        article = self.create_article()
        attachment = ArticleAttachment.objects.create(
            entry=article, kind="manual", name="Manual.txt", file=ContentFile(b"Read me", name="Manual.txt")
        )
        ArticleAttachment.objects.create(entry=article, name="Shop", link="https://example.org/drill")

        archive = self.export()

        manual, shop = self.rows(archive, "attachments.csv")
        self.assertEqual({row["entry"] for row in (manual, shop)}, {str(article.uuid)})
        self.assertEqual((manual["name"], manual["kind"]), ("Manual.txt", "manual"))
        self.assertEqual(manual["archive_file"], f"files/{attachment.file.name}")
        self.assertEqual(archive.read(manual["archive_file"]), b"Read me")
        # A link has no file.
        self.assertEqual((shop["link"], shop["archive_file"]), ("https://example.org/drill", ""))

    def test_templates_come_with_their_values_and_their_photo(self):
        category = ArticleCategory.objects.create(inventory=self.inventory, name="Power tools")
        field = CategoryField.objects.create(inventory=self.inventory, key="color", label="Color", category=category)
        template = EntryTemplate.objects.create(
            inventory=self.inventory, name="Drills", type="article", entry_name="Drill", quantity=3, category=category,
            image=ContentFile(png_bytes("blue"), name="template.png"),
        )
        template.tags.add(Tag.objects.create(inventory=self.inventory, name="Loud"))
        EntryTemplateValue.objects.create(template=template, field=field, value="blue")

        archive = self.export()

        row = self.rows(archive, "entry_templates.csv")[0]
        self.assertEqual(
            (row["name"], row["type"], row["entry_name"], row["quantity"], row["category"]),
            ("Drills", "article", "Drill", "3", str(category.pk)),
        )
        self.assertEqual(json.loads(row["field_values"]), [{"field": str(field.pk), "key": "color", "value": "blue"}])
        self.assertEqual([tag["name"] for tag in json.loads(row["tag_details"])], ["Loud"])
        self.assertEqual(archive.read(row["image_archive_file"]), default_storage.open(template.image.name).read())
        self.assertFalse({"tags", "field_values_input", "image_small"} & set(row))
        self.assertNotIn("template", archive.read("entries.csv").decode("utf-8-sig").splitlines()[0].split(","))

    def test_other_inventories_stay_out_of_the_export(self):
        self.create_article()
        EntryTemplate.objects.create(inventory=self.other_inventory, name="Foreign", type="article")
        foreign = InventoryEntry.objects.create(
            inventory=self.other_inventory, type="article", name="Foreign", image=ContentFile(png_bytes(), name="foreign.png")
        )
        ArticleAttachment.objects.create(
            entry=foreign, name="Foreign.txt", file=ContentFile(b"Foreign", name="Foreign.txt")
        )

        archive = self.export()

        self.assertEqual([row["name"] for row in self.rows(archive, "entries.csv")], ["Drill"])
        self.assertEqual(self.rows(archive, "attachments.csv"), [])
        self.assertEqual(self.rows(archive, "entry_templates.csv"), [])
        self.assertNotIn(f"files/{foreign.image.name}", archive.namelist())
        inventories = {row["inventory"] for table in ("categories.csv", "category_fields.csv") for row in self.rows(archive, table)}
        self.assertEqual(inventories, {str(self.inventory.uuid)})

    def test_a_missing_file_is_left_out(self):
        article = self.create_article(image=ContentFile(png_bytes(), name="drill.png"))
        photo = EntryPhoto.objects.create(entry=article, image=ContentFile(png_bytes(), name="further.png"))
        attachment = ArticleAttachment.objects.create(entry=article, name="Manual.txt", file=ContentFile(b"Read me", name="Manual.txt"))
        template = EntryTemplate.objects.create(
            inventory=self.inventory, name="Drills", type="article", image=ContentFile(png_bytes(), name="template.png"),
        )
        files = {
            "entry_templates.csv": ("image_archive_file", template.image.name),
            "entries.csv": ("image_archive_file", article.image.name),
            "photos.csv": ("image_archive_file", photo.image.name),
            "attachments.csv": ("archive_file", attachment.file.name),
        }
        for table, (column, name) in files.items():
            with self.subTest(table=table):
                content = default_storage.open(name).read()
                default_storage.delete(name)

                with self.assertLogs("inventory.export_utils", "WARNING") as logs:
                    archive = self.export()

                self.assertIn(name, logs.output[0])
                self.assertEqual(self.rows(archive, table)[0][column], "")
                # Everything else is there.
                others = {f"files/{other}" for _, other in files.values() if other != name}
                self.assertEqual({entry for entry in archive.namelist() if entry.startswith("files/")}, others)
                default_storage.save(name, ContentFile(content))

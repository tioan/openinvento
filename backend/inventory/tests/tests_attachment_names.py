from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from PIL import Image
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from test_support import CREDENTIAL

from ..models import ArticleAttachment, Inventory, InventoryEntry

UUID_PATTERN = r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"


def png():
    output = BytesIO()
    Image.new("RGB", (4, 4), "red").save(output, format="PNG")
    return output.getvalue()


class AttachmentNameTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.user)
        self.article = InventoryEntry.objects.create(inventory=self.inventory, type="article", name="Drill")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.url = f"/api/article-attachments/?entry={self.article.uuid}"

    def upload(self, file_name="Invoice Jane Doe.pdf", content=b"%PDF-1.4", **data):
        response = self.client.post(self.url, {"file": SimpleUploadedFile(file_name, content), **data}, format="multipart")
        self.assertEqual(response.status_code, 201, response.content)
        return ArticleAttachment.objects.get(pk=response.json()["id"]), response.json()

    def rename(self, attachment, name):
        return self.client.patch(f"/api/article-attachments/?id={attachment.pk}", {"name": name}, format="json")

    def download_header(self, attachment):
        response = self.client.get(f"/media/{attachment.file.name}")
        self.assertEqual(response.status_code, 200)
        response.close()
        return response["Content-Disposition"]

    def test_the_stored_file_has_only_a_random_name_and_its_extension(self):
        attachment, data = self.upload("Invoice Jane Doe.PDF")
        self.assertRegex(attachment.file.name, rf"^attachments/{UUID_PATTERN}\.pdf$")
        self.assertEqual(data["extension"], "pdf")
        self.assertNotIn("jane", data["url"].lower())

    def test_a_document_gets_the_name_of_its_file_unless_a_name_is_sent(self):
        _, data = self.upload()
        self.assertEqual((data["name"], data["original_name"]), ("Invoice Jane Doe.pdf", "Invoice Jane Doe.pdf"))
        _, data = self.upload(name="  Invoice\n drill ")
        self.assertEqual(data["name"], "Invoice drill")
        _, data = self.upload(name="")
        self.assertEqual(data["name"], "")

    def test_an_image_has_a_name_only_if_one_is_sent(self):
        attachment, data = self.upload("Jane Doe at home.png", png())
        self.assertEqual((data["name"], data["is_image"]), ("", True))
        self.assertEqual(self.download_header(attachment), f'attachment; filename="{attachment.file.name.split("/")[-1]}"')
        _, data = self.upload("Jane Doe at home.png", png(), name="Receipt")
        self.assertEqual(data["name"], "Receipt")

    def test_the_name_can_be_changed_and_removed_later(self):
        attachment, data = self.upload()
        response = self.rename(attachment, "Manual")
        self.assertEqual((response.status_code, response.json()["name"]), (200, "Manual"))
        self.assertEqual(self.rename(attachment, "").json()["name"], "")
        self.assertEqual(self.rename(attachment, "x" * 256).status_code, 400)
        attachment.refresh_from_db()
        self.assertEqual((attachment.name, attachment.file.name), ("", data["url"].split("/media/")[1]))

    def test_nothing_but_the_name_can_be_changed(self):
        attachment, _ = self.upload()
        other = InventoryEntry.objects.create(inventory=self.inventory, type="article", name="Saw")
        self.client.patch(
            f"/api/article-attachments/?id={attachment.pk}",
            {"entry": str(other.pk), "file": "articles/other.png", "original_name": "No"}, format="json",
        )
        stored = ArticleAttachment.objects.get(pk=attachment.pk)
        self.assertEqual((stored.entry_id, stored.file.name, stored.name), (self.article.pk, attachment.file.name, attachment.name))

    def test_members_of_other_inventories_cannot_rename(self):
        attachment, _ = self.upload()
        self.client.force_authenticate(CustomUser.objects.create_user(username="other", password=CREDENTIAL))
        self.assertEqual(self.rename(attachment, "Mine").status_code, 404)

    def test_a_download_has_the_name_with_the_extension_once(self):
        for name, header in (
            ("Manual", 'attachment; filename="Manual.pdf"'),
            ("Manual.PDF", 'attachment; filename="Manual.PDF"'),
            ('A "b"/c\\d', 'attachment; filename="A \\"b\\"-c-d.pdf"'),
            ("Prüfbericht", "attachment; filename*=utf-8''Pr%C3%BCfbericht.pdf"),
        ):
            with self.subTest(name):
                attachment, _ = self.upload(name=name)
                self.assertEqual(self.download_header(attachment), header)


class AttachmentNameMigrationTests(TransactionTestCase):
    before = "0022_category_prefix"
    after = "0023_attachment_name"

    def migrate(self, name):
        target = [("inventory", name)]
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return MigrationExecutor(connection).loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_stored_attachments_keep_name_and_file_in_both_directions(self):
        apps = self.migrate(self.before)
        inventory = apps.get_model("inventory", "Inventory").objects.create(name="Home", identifier="HOME1")
        entry = apps.get_model("inventory", "InventoryEntry").objects.create(
            inventory=inventory, type="article", name="Drill", identifier="DRILL01"
        )
        path = default_storage.save("article-attachments/old-invoice.pdf", ContentFile(b"%PDF-1.4"))
        self.addCleanup(default_storage.delete, path)
        old = apps.get_model("inventory", "ArticleAttachment").objects.create(
            entry=entry, original_name="Invoice Jane Doe.pdf", file=path
        )

        new = self.migrate(self.after).get_model("inventory", "ArticleAttachment").objects.get(pk=old.pk)
        self.assertEqual((new.name, new.file.name), ("Invoice Jane Doe.pdf", path))
        self.assertTrue(default_storage.exists(path))

        back = self.migrate(self.before).get_model("inventory", "ArticleAttachment").objects.get(pk=old.pk)
        self.assertEqual((back.original_name, back.file.name), ("Invoice Jane Doe.pdf", path))

from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser, UserAPIKey
from test_support import CREDENTIAL

from ..label_codes import get_or_create_label
from ..models import (
	ArticleAttachment,
	ArticleCategory,
	ArticleFieldValue,
	Barcode,
	CategoryField,
	Inventory,
	InventoryEntry,
	Tag,
)
from .tests import ONE_PIXEL_PNG


class DuplicateArticleTests(TestCase):
	def setUp(self):
		media = TemporaryDirectory()
		self.addCleanup(media.cleanup)
		media_settings = override_settings(MEDIA_ROOT=media.name)
		media_settings.enable()
		self.addCleanup(media_settings.disable)

		self.user = CustomUser.objects.create_user(username="keeper", password=CREDENTIAL)
		self.inventory = Inventory.objects.create(name="Home", identifier="URB29")
		self.inventory.users.add(self.user)
		self.area = self.entry("area", "Garage")
		self.box = self.entry("box", "Box", parent=self.area)
		self.category = ArticleCategory.objects.create(inventory=self.inventory, name="Tools", prefix="WZ")
		self.article = self.entry(
			"article", "Drill", parent=self.box, category=self.category, description="Blue", quantity=3,
			stock_tracking=True, icon="Drill",
			image=SimpleUploadedFile("drill.png", ONE_PIXEL_PNG, content_type="image/png"),
		)
		self.client = APIClient()
		self.client.force_authenticate(self.user)

	def entry(self, type, name, **kwargs):
		return InventoryEntry.objects.create(inventory=self.inventory, type=type, name=name, **kwargs)

	def field(self, key, field_type):
		return CategoryField.objects.create(
			inventory=self.inventory, category=self.category, key=key, label=key, field_type=field_type)

	def duplicate(self, entry=None, data=None):
		return self.client.post(f"/api/entries/{(entry or self.article).pk}/duplicate/", data or {}, format="json")

	def copy(self, **kwargs):
		response = self.duplicate(**kwargs)
		self.assertEqual(response.status_code, 201, response.content)
		return InventoryEntry.objects.get(pk=response.data["uuid"])

	def test_copy_has_the_same_details_at_the_same_place(self):
		tag = Tag.objects.create(inventory=self.inventory, name="loud")
		self.article.tags.add(tag)

		copy = self.copy()

		self.assertNotEqual(copy.pk, self.article.pk)
		self.assertEqual(copy.name, "Drill (copy)")
		for name in ("inventory", "type", "parent", "category", "description", "quantity", "stock_tracking", "icon"):
			with self.subTest(field=name):
				self.assertEqual(getattr(copy, name), getattr(self.article, name))
		self.assertEqual(list(copy.tags.all()), [tag])

	def test_copy_gets_the_field_values_except_barcode_fields(self):
		warranty, serial = self.field("warranty", "date"), self.field("serial", "barcode")
		ArticleFieldValue.objects.create(entry=self.article, field=warranty, value="2027-01-31", notify_on_date=True)
		ArticleFieldValue.objects.create(entry=self.article, field=serial, value="SN-1")

		values = self.copy().field_values.all()

		self.assertEqual([(v.field, v.value, v.notify_on_date) for v in values], [(warranty, "2027-01-31", True)])
		self.assertEqual(self.article.field_values.count(), 2)

	def test_what_belongs_to_one_piece_is_not_copied(self):
		get_or_create_label(self.article)
		Barcode.objects.create(entry=self.article, kind="ean", value="4006381333931")
		ArticleAttachment.objects.create(
			entry=self.article, original_name="a.png", file=SimpleUploadedFile("a.png", ONE_PIXEL_PNG))

		copy = self.copy()

		self.assertNotEqual(copy.identifier, self.article.identifier)
		self.assertTrue(copy.identifier.startswith("WZ"))
		self.assertFalse(hasattr(copy, "label"))
		self.assertFalse(copy.barcodes.exists())
		self.assertFalse(copy.attachments.exists())

	def test_deleting_the_copy_keeps_the_image_of_the_original(self):
		copy = self.copy()
		self.assertNotEqual(copy.image.name, self.article.image.name)
		with copy.image.open() as file:
			self.assertEqual(file.read(), ONE_PIXEL_PNG)

		response = self.client.delete(f"/api/entries/{copy.pk}/")

		self.assertEqual(response.status_code, 204)
		self.assertFalse(copy.image.storage.exists(copy.image.name))
		self.assertTrue(self.article.image.storage.exists(self.article.image.name))

	def test_missing_image_file_does_not_prevent_the_copy(self):
		self.article.image.storage.delete(self.article.image.name)

		with self.assertLogs("inventory.duplicate", "WARNING"):
			self.assertFalse(self.copy().image)

	def test_name_can_be_chosen(self):
		self.assertEqual(self.copy(data={"name": "Drill (Kopie)"}).name, "Drill (Kopie)")

	def test_long_names_stay_within_the_limit(self):
		self.article.name = "x" * 255
		self.article.save()

		self.assertEqual(self.copy().name, "x" * 248 + " (copy)")

		response = self.duplicate(data={"name": "x" * 256})
		self.assertEqual(response.status_code, 400)

	def test_only_articles_can_be_duplicated(self):
		for entry in (self.area, self.box):
			with self.subTest(type=entry.type):
				self.assertEqual(self.duplicate(entry).status_code, 404)

	def test_articles_of_other_inventories_are_not_found(self):
		self.inventory.users.remove(self.user)

		self.assertEqual(self.duplicate().status_code, 404)
		self.assertEqual(InventoryEntry.objects.filter(type="article").count(), 1)

	def test_login_is_required_and_an_api_key_works(self):
		self.client = APIClient()
		self.assertIn(self.duplicate().status_code, (401, 403))

		_, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
		self.client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
		self.assertEqual(self.duplicate().status_code, 201)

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
	EntryHistory,
	EntryPhoto,
	Inventory,
	InventoryEntry,
	Piece,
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

	def test_serial_number_field_stays_empty(self):
		ArticleFieldValue.objects.create(entry=self.article, field=self.field("serial_number", "text"), value="SN-1")

		self.assertFalse(self.copy().field_values.exists())

	def test_what_belongs_to_one_piece_is_not_copied(self):
		get_or_create_label(self.article)
		Barcode.objects.create(entry=self.article, kind="ean", value="4006381333931")
		ArticleAttachment.objects.create(
			entry=self.article, name="a.png", file=SimpleUploadedFile("a.png", ONE_PIXEL_PNG))

		EntryPhoto.objects.create(
			entry=self.article, image=SimpleUploadedFile("b.png", ONE_PIXEL_PNG, content_type="image/png"), is_public=True)
		Piece.objects.create(entry=self.article, serial_number="SN-1")

		copy = self.copy()

		self.assertNotEqual(copy.identifier, self.article.identifier)
		self.assertTrue(copy.identifier.startswith("WZ"))
		self.assertFalse(hasattr(copy, "label"))
		self.assertFalse(copy.barcodes.exists())
		self.assertFalse(copy.attachments.exists())
		self.assertFalse(copy.photos.exists())
		self.assertFalse(copy.pieces.exists())
		self.assertEqual(copy.quantity, 3)

	def test_history_starts_with_the_creation_of_the_copy(self):
		before = EntryHistory.objects.filter(entry_uuid=self.article.pk).count()

		copy = self.copy()

		history = EntryHistory.objects.filter(entry_uuid=copy.pk)
		self.assertEqual([(item.kind, item.user) for item in history], [("entry_created", self.user)])
		self.assertEqual(EntryHistory.objects.filter(entry_uuid=self.article.pk).count(), before)

	def test_image_is_copied_as_it_is(self):
		copy = self.copy()

		self.assertTrue(copy.image_is_clean)
		for name in ("image", "image_small"):
			with self.subTest(file=name), getattr(copy, name).open() as file, getattr(self.article, name).open() as original:
				self.assertNotEqual(file.name, original.name)
				self.assertEqual(file.read(), original.read())

	def test_image_from_before_photos_were_cleaned(self):
		InventoryEntry.objects.filter(pk=self.article.pk).update(image_is_clean=False, image_small=None)

		copy = self.copy()

		self.assertTrue(copy.image_is_clean)
		self.assertTrue(copy.image.storage.exists(copy.image.name))
		self.assertTrue(copy.image.storage.exists(copy.image_small.name))

	def add_photo(self, position, **kwargs):
		image = SimpleUploadedFile(f"{position}.png", ONE_PIXEL_PNG, content_type="image/png")
		return EntryPhoto.objects.create(entry=self.article, image=image, position=position, **kwargs)

	def test_further_photos_come_along_if_wanted(self):
		originals = [self.add_photo(position, is_public=True) for position in (5, 2)][::-1]

		copy = self.copy(data={"photos": True})

		photos = list(copy.photos.all())
		self.assertEqual([(photo.position, photo.is_public) for photo in photos], [(0, False), (1, False)])
		for original, photo in zip(originals, photos, strict=True):
			for name in ("image", "image_small"):
				with getattr(original, name).open() as file, getattr(photo, name).open() as copied:
					self.assertNotEqual(file.name, copied.name)
					self.assertEqual(file.read(), copied.read())
		self.assertEqual(self.article.photos.filter(is_public=True).count(), 2)
		history = EntryHistory.objects.filter(entry_uuid=copy.pk)
		self.assertEqual([item.kind for item in history], ["entry_created"])

	def test_a_missing_further_photo_is_left_out(self):
		gone = self.add_photo(0)
		self.add_photo(1)
		gone.image.storage.delete(gone.image.name)

		with self.assertLogs("inventory.duplicate", "WARNING"):
			self.assertEqual(self.copy(data={"photos": True}).photos.count(), 1)

	def test_deleting_the_copy_keeps_the_image_of_the_original(self):
		copy = self.copy()
		self.assertNotEqual(copy.image.name, self.article.image.name)

		with self.captureOnCommitCallbacks(execute=True):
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

	def test_unknown_article_is_not_found(self):
		for entry in ("no-uuid", self.inventory.pk):
			with self.subTest(entry=entry):
				self.assertEqual(self.client.post(f"/api/entries/{entry}/duplicate/").status_code, 404)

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

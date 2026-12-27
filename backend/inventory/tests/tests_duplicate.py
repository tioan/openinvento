from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser, UserAPIKey
from test_support import CREDENTIAL

from .. import duplicate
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


class DuplicateTestCase(TestCase):
	def setUp(self):
		media = TemporaryDirectory()
		self.addCleanup(media.cleanup)
		self.media = Path(media.name)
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

	def copies(self, **kwargs):
		response = self.duplicate(**kwargs)
		self.assertEqual(response.status_code, 201, response.content)
		self.assertEqual(response.data["uuid"], str(response.data["copies"][0]["uuid"]))
		found = InventoryEntry.objects.in_bulk([copy["uuid"] for copy in response.data["copies"]])
		copies = [found[copy["uuid"]] for copy in response.data["copies"]]
		self.assertEqual([copy.name for copy in copies], [copy["name"] for copy in response.data["copies"]])
		return copies

	def check(self, entry=None, **options):
		response = self.duplicate(entry, {**options, "check_only": True})
		self.assertEqual(response.status_code, 200, response.content)
		return response.data

	def files(self):
		return {path for path in self.media.rglob("*") if path.is_file()}


class DuplicateArticleTests(DuplicateTestCase):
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
		before = self.files()

		copy = self.copy()

		self.assertTrue(copy.image_is_clean)
		self.assertTrue(copy.image.storage.exists(copy.image.name))
		self.assertTrue(copy.image.storage.exists(copy.image_small.name))
		# No file with the metadata of the original is left next to them.
		self.assertEqual(len(self.files() - before), 2)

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
			response = self.client.delete(f"/api/entries/{copy.pk}/?permanently=true")

		self.assertEqual(response.status_code, 204)
		self.assertFalse(copy.image.storage.exists(copy.image.name))
		self.assertTrue(self.article.image.storage.exists(self.article.image.name))

	def test_missing_image_file_does_not_prevent_the_copy(self):
		self.article.image.storage.delete(self.article.image.name)

		with self.assertLogs("inventory.stored_files", "WARNING"):
			self.assertFalse(self.copy().image)

	def test_name_can_be_chosen(self):
		self.assertEqual(self.copy(data={"name": "Drill (Kopie)"}).name, "Drill (Kopie)")

	def test_long_names_stay_within_the_limit(self):
		self.article.name = "x" * 255
		self.article.save()

		self.assertEqual(self.copy().name, "x" * 248 + " (copy)")

		response = self.duplicate(data={"name": "x" * 256})
		self.assertEqual(response.status_code, 400)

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


class DuplicateSeveralTimesTests(DuplicateTestCase):
	def names(self, name, count=3, entry=None):
		return self.check(entry, name=name, count=count)["names"]

	def test_every_copy_is_complete(self):
		tag = Tag.objects.create(inventory=self.inventory, name="loud")
		self.article.tags.add(tag)
		ArticleFieldValue.objects.create(entry=self.article, field=self.field("color", "text"), value="blue")
		EntryPhoto.objects.create(
			entry=self.article, image=SimpleUploadedFile("b.png", ONE_PIXEL_PNG, content_type="image/png"))
		before = self.files()

		copies = self.copies(data={"count": 3, "photos": True})

		self.assertEqual([copy.name for copy in copies], ["Drill (copy)", "Drill (copy 2)", "Drill (copy 3)"])
		self.assertEqual(len({copy.identifier for copy in copies}), 3)
		for copy in copies:
			with self.subTest(copy=copy.name):
				self.assertEqual(copy.parent, self.box)
				self.assertEqual(list(copy.tags.all()), [tag])
				self.assertEqual([value.value for value in copy.field_values.all()], ["blue"])
				self.assertEqual(copy.photos.count(), 1)
				kinds = EntryHistory.objects.filter(entry_uuid=copy.pk).values_list("kind", flat=True)
				self.assertEqual(list(kinds), ["entry_created"])
		# An image and a photo, each in two sizes, for each copy.
		self.assertEqual(len(self.files() - before), 12)

	def test_a_number_at_the_end_counts_on(self):
		for name, expected in (
			("Bin 3", ["Bin 3", "Bin 4", "Bin 5"]),
			("Bin 09", ["Bin 09", "Bin 10", "Bin 11"]),
			("Bin 098", ["Bin 098", "Bin 099", "Bin 100"]),
			("Bin 99", ["Bin 99", "Bin 100", "Bin 101"]),
			("7", ["7", "8", "9"]),
			("Bin", ["Bin", "Bin 2", "Bin 3"]),
			("Bin (Kopie)", ["Bin (Kopie)", "Bin (Kopie 2)", "Bin (Kopie 3)"]),
			("Bin (Kopie 2)", ["Bin (Kopie 2)", "Bin (Kopie 3)", "Bin (Kopie 4)"]),
			("Bin 3 (Kopie)", ["Bin 3 (Kopie)", "Bin 3 (Kopie 2)", "Bin 3 (Kopie 3)"]),
			("Bin (3 mm)", ["Bin (3 mm)", "Bin (3 mm) 2", "Bin (3 mm) 3"]),
		):
			with self.subTest(name=name):
				self.assertEqual(self.names(name), expected)

	def test_names_at_the_same_place_are_left_out(self):
		first = self.entry("box", "Bin 3", parent=self.area)
		self.entry("box", "bin 5", parent=self.area)
		# At another place, so it doesn't matter.
		self.entry("box", "Bin 4", parent=self.box)

		expected = ["Bin 4", "Bin 6", "Bin 7"]
		self.assertEqual(self.names("Bin 3", entry=first), expected)
		self.assertEqual(self.names("", entry=first), expected)
		self.assertEqual([copy.name for copy in self.copies(entry=first, data={"count": 3})], expected)

	def test_areas_are_next_to_other_areas(self):
		area = self.entry("area", "Room 1")
		self.entry("area", "Room 2")

		self.assertEqual(self.names("", entry=area), ["Room 3", "Room 4", "Room 5"])

	def test_a_single_copy_gets_exactly_the_given_name(self):
		self.assertEqual(self.copy(data={"name": "Drill"}).name, "Drill")
		self.article.name = "Drill 3"
		self.article.save()
		self.assertEqual(self.copy().name, "Drill 3 (copy)")

	def test_long_names_are_cut_before_the_number(self):
		for name, last in (
			("x" * 255, "x" * 253 + " 3"),
			("x" * 254 + "9", "x" * 253 + "11"),
			("x" * 248 + " (copy)", "x" * 246 + " (copy 3)"),
			("9" * 255, "9" * 236 + "1" + "0" * 17 + "1"),
		):
			with self.subTest(name=name):
				names = self.names(name)
				self.assertEqual(names[-1], last)
				self.assertEqual(len(set(names)), 3)
				self.assertLessEqual(max(map(len, names)), 255)

	def test_the_number_of_copies_is_limited(self):
		for count in (0, -1, 51, "many"):
			with self.subTest(count=count):
				self.assertEqual(self.duplicate(data={"count": count}).status_code, 400)
		self.assertEqual(len(self.copies(data={"count": 50})), 50)

	def test_a_failure_leaves_neither_entries_nor_files_behind(self):
		EntryPhoto.objects.create(
			entry=self.article, image=SimpleUploadedFile("b.png", ONE_PIXEL_PNG, content_type="image/png"))
		files, entries, history = self.files(), InventoryEntry.objects.count(), EntryHistory.objects.count()
		self.client.raise_request_exception = False

		copy_photos = duplicate._copy_photos
		seen = []

		def full_disk(*args):
			seen.append(args)
			if len(seen) == 2:
				raise OSError("No space left on device")
			copy_photos(*args)

		for name, failure in (
			("_copy_photos", full_disk),
			("publish_entry_created", OSError("Failed after the last file")),
		):
			with self.subTest(failing=name), patch.object(duplicate, name, side_effect=failure):
				self.assertEqual(self.duplicate(data={"count": 3, "photos": True}).status_code, 500)
				self.assertEqual(self.files(), files)
				self.assertEqual(InventoryEntry.objects.count(), entries)
				self.assertEqual(EntryHistory.objects.count(), history)
		self.assertEqual(len(seen), 2)


class DuplicateContainerTests(DuplicateTestCase):
	def setUp(self):
		super().setUp()
		self.shelf = self.entry("shelf", "Shelf", parent=self.area)
		self.outer = self.entry("box", "Outer", parent=self.shelf, description="Red", quantity=2)
		self.inner = self.entry("box", "Inner", parent=self.outer)
		self.innermost = self.entry("box", "Innermost", parent=self.inner)
		self.case = self.entry("article", "Case", parent=self.inner, quantity=4)
		self.bit = self.entry("article", "Bit", parent=self.case)

	def tree(self, entry):
		return {child.name: self.tree(child) for child in entry.children.all()}

	def test_every_type_is_copied_empty_at_the_same_place(self):
		for original in (self.area, self.shelf, self.outer, self.case):
			with self.subTest(type=original.type):
				before = InventoryEntry.objects.count()
				copy = self.copy(entry=original)
				self.assertEqual((copy.type, copy.parent), (original.type, original.parent))
				self.assertEqual((copy.description, copy.quantity), (original.description, original.quantity))
				self.assertEqual(self.tree(copy), {})
				self.assertEqual(InventoryEntry.objects.count(), before + 1)

	def test_only_the_containers_come_along(self):
		copy = self.copy(entry=self.outer, data={"contents": "containers"})

		self.assertEqual(self.tree(copy), {"Inner": {"Innermost": {}}})

	def test_everything_comes_along(self):
		get_or_create_label(self.case)
		Barcode.objects.create(entry=self.case, kind="ean", value="4006381333931")
		Piece.objects.create(entry=self.case, serial_number="SN-1")

		copy = self.copy(entry=self.shelf, data={"contents": "all"})

		self.assertEqual(self.tree(copy), {"Outer": {"Inner": {"Innermost": {}, "Case": {"Bit": {}}}}})
		self.assertEqual(self.tree(self.shelf), self.tree(copy))
		case = InventoryEntry.objects.exclude(pk=self.case.pk).get(name="Case")
		self.assertEqual(case.quantity, 4)
		self.assertNotEqual(case.identifier, self.case.identifier)
		self.assertFalse(hasattr(case, "label"))
		self.assertFalse(case.barcodes.exists() or case.pieces.exists())

	def test_every_copy_has_its_own_contents(self):
		copies = self.copies(entry=self.inner, data={"contents": "all", "count": 2, "name": "Inner"})

		self.assertEqual([copy.name for copy in copies], ["Inner 2", "Inner 3"])
		for copy in copies:
			self.assertEqual(self.tree(copy), {"Innermost": {}, "Case": {"Bit": {}}})
		self.assertEqual(EntryHistory.objects.filter(kind="entry_created", entry_name="Bit").count(), 2)

	def test_photos_of_the_contents_come_along_if_wanted(self):
		image = SimpleUploadedFile("b.png", ONE_PIXEL_PNG, content_type="image/png")
		EntryPhoto.objects.create(entry=self.article, image=image)

		for photos in (False, True):
			with self.subTest(photos=photos):
				copy = self.copy(entry=self.box, data={"contents": "all", "photos": photos})
				drill = copy.children.get()
				self.assertTrue(drill.image)
				self.assertNotEqual(drill.image.name, self.article.image.name)
				self.assertEqual(drill.photos.count(), int(photos))

	def test_too_many_new_entries_are_refused(self):
		for number in range(9):
			self.entry("article", f"Nail {number}", parent=self.innermost)
		before = InventoryEntry.objects.count()

		self.assertEqual(self.check(self.innermost, contents="all", count=21)["entries"], 210)
		response = self.duplicate(self.innermost, {"contents": "all", "count": 21})

		self.assertEqual(response.status_code, 400)
		self.assertEqual(response.data["code"], "too_many_new_entries")
		self.assertEqual(response.data["params"], {"entries": 210, "max": 200})
		self.assertEqual(InventoryEntry.objects.count(), before)
		self.assertEqual(len(self.copies(entry=self.innermost, data={"contents": "all", "count": 20})), 20)

	def test_check_only_creates_nothing(self):
		before = InventoryEntry.objects.count()
		EntryPhoto.objects.create(
			entry=self.bit, image=SimpleUploadedFile("b.png", ONE_PIXEL_PNG, content_type="image/png"))

		self.assertEqual(self.check(self.shelf, contents="containers", count=2, name="Shelf (Kopie)"), {
			"names": ["Shelf (Kopie)", "Shelf (Kopie 2)"],
			"entries": 8,
			"max_entries": 200,
			"contents": {"containers": 3, "all": 5},
			"photos": 0,
		})
		self.assertEqual(self.check(self.shelf, contents="all")["photos"], 1)
		self.assertEqual(InventoryEntry.objects.count(), before)

	def test_contents_that_break_a_rule_are_named(self):
		InventoryEntry.objects.filter(pk=self.inner.pk).update(type="area")

		response = self.duplicate(self.outer, {"contents": "all"})

		self.assertEqual(response.status_code, 400)
		self.assertEqual(self.outer.parent.children.count(), 1)

	def test_an_unknown_choice_is_refused(self):
		self.assertEqual(self.duplicate(self.outer, {"contents": "some"}).status_code, 400)

	def test_a_read_key_can_not_copy(self):
		self.client = APIClient()
		_, secret = UserAPIKey.objects.create_key(name="reader", user=self.user, scope="read")
		self.client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")

		self.assertEqual(self.duplicate(self.outer).status_code, 403)

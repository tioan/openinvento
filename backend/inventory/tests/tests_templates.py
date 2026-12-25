import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InventoryRole, UserAPIKey
from account_auth.roles import add_member
from test_support import CREDENTIAL

from .. import serializers, templates
from ..label_codes import get_or_create_label
from ..models import (
	ArticleAttachment,
	ArticleCategory,
	ArticleFieldValue,
	Barcode,
	CategoryField,
	EntryHistory,
	EntryPhoto,
	EntryTemplate,
	Inventory,
	InventoryEntry,
	Piece,
	Tag,
)
from .tests import ONE_PIXEL_PNG
from .tests_entry_photos import photo_file

URL = "/api/entry-templates/"


def picture(name="drill.png"):
	return SimpleUploadedFile(name, ONE_PIXEL_PNG, content_type="image/png")


class TemplateTestCase(TestCase):
	def setUp(self):
		media = TemporaryDirectory()
		self.addCleanup(media.cleanup)
		self.media = Path(media.name)
		media_settings = override_settings(MEDIA_ROOT=media.name)
		media_settings.enable()
		self.addCleanup(media_settings.disable)

		self.inventory = Inventory.objects.create(name="Home", identifier="URB29")
		self.other = Inventory.objects.create(name="Office")
		self.user = CustomUser.objects.create_user(username="keeper", password=CREDENTIAL)
		add_member(self.inventory, self.user, InventoryRole.EDITOR)
		self.client = self.signed_in(self.user)

		self.category = ArticleCategory.objects.create(inventory=self.inventory, name="Tools", prefix="WZ", icon="Wrench")
		self.color = self.field("color")
		self.power = self.field("power", "number", category=self.category)
		self.tag = Tag.objects.create(inventory=self.inventory, name="Loud")

	@staticmethod
	def signed_in(user):
		client = APIClient()
		client.force_authenticate(user)
		return client

	def field(self, key, type="text", inventory=None, category=None):
		return CategoryField.objects.create(
			inventory=inventory or self.inventory, key=key, label=key.title(), field_type=type, category=category,
		)

	def entry(self, type="article", name="Drill", inventory=None, **values):
		return InventoryEntry.objects.create(inventory=inventory or self.inventory, type=type, name=name, **values)

	def files(self):
		return sorted(str(path.relative_to(self.media)) for path in self.media.rglob("*") if path.is_file())

	def create(self, status=201, **data):
		response = self.client.post(
			URL, {"inventory": str(self.inventory.pk), "type": "article", "name": "Drills", **data}, format="json",
		)
		self.assertEqual(response.status_code, status, response.content)
		return EntryTemplate.objects.get(pk=response.data["uuid"]) if status == 201 else response.json()

	def change(self, template, status=200, **data):
		response = self.client.patch(f"{URL}{template.pk}/", data, format="json")
		self.assertEqual(response.status_code, status, response.content)
		return response.json()

	def save_as_template(self, entry, name="Drills", status=201):
		response = self.client.post(URL, {"from_entry": str(entry.pk), "name": name}, format="json")
		self.assertEqual(response.status_code, status, response.content)
		return EntryTemplate.objects.get(pk=response.data["uuid"]) if status == 201 else response.json()

	def full(self, **data):
		"""A template with a value for everything but a photo."""
		return self.create(**{
			"entry_name": "Drill", "description": "Blue", "quantity": 3, "stock_tracking": True, "icon": "Drill",
			"category": str(self.category.pk), "tags": [str(self.tag.pk)],
			"field_values_input": [
				{"field": str(self.color.pk), "value": "blue"}, {"field": str(self.power.pk), "value": 500},
			], **data,
		})

	def presets(self, template):
		return {preset.field.key: preset.value for preset in template.values.all()}


class TemplateTests(TemplateTestCase):
	def test_a_template_has_everything_it_was_created_with(self):
		template = self.full()

		data = self.client.get(f"{URL}{template.pk}/").json()
		self.assertEqual(
			{name: data[name] for name in (
				"name", "type", "entry_name", "description", "quantity", "stock_tracking", "icon", "category", "image",
			)},
			{
				"name": "Drills", "type": "article", "entry_name": "Drill", "description": "Blue", "quantity": 3,
				"stock_tracking": True, "icon": "Drill", "category": str(self.category.pk), "image": None,
			},
		)
		self.assertEqual([tag["name"] for tag in data["tag_details"]], ["Loud"])
		self.assertEqual({value["key"]: value["value"] for value in data["field_values"]}, {"color": "blue", "power": 500})

	def test_only_name_and_type_are_needed(self):
		for type in ("area", "shelf", "box", "article"):
			with self.subTest(type=type):
				template = self.create(type=type, name=type)
				self.assertEqual((template.type, template.quantity, template.entry_name), (type, 1, ""))
		self.create(type="room", name="Room", status=400)
		self.create(name=" ", status=400)

	def test_a_list_can_be_of_one_inventory_and_one_type(self):
		add_member(self.other, self.user, InventoryRole.EDITOR)
		self.create(name="Drills")
		self.create(name="Boxes", type="box")
		self.create(name="Desks", inventory=str(self.other.pk))

		def names(**query):
			return [template["name"] for template in self.client.get(URL, query).json()]

		self.assertEqual(names(), ["Boxes", "Desks", "Drills"])
		self.assertEqual(names(inventory=self.inventory.pk), ["Boxes", "Drills"])
		self.assertEqual(names(inventory=self.inventory.pk, type="box"), ["Boxes"])

	def test_a_name_is_there_once_in_an_inventory(self):
		add_member(self.other, self.user, InventoryRole.EDITOR)
		template = self.create()
		self.assertEqual(self.create(status=400)["fields"]["name"][0]["code"], "template_name_taken")
		self.assertEqual(self.save_as_template(self.entry(), status=400)["code"], "template_name_taken")
		self.create(inventory=str(self.other.pk))

		second = self.create(name="Saws")
		self.assertEqual(self.change(second, name="Drills", status=400)["code"], "template_name_taken")
		self.change(template, name="Drills", quantity=2)

	def test_a_change_replaces_only_what_it_names(self):
		template = self.full()
		self.change(template, description="Green", quantity=0)

		template.refresh_from_db()
		self.assertEqual((template.description, template.quantity, template.entry_name), ("Green", 0, "Drill"))
		self.assertEqual(template.tags.count(), 1)
		self.assertEqual(self.presets(template), {"color": "blue", "power": 500})

		data = self.change(template, tags=[], field_values_input=[{"field": str(self.color.pk), "value": "red"}])
		self.assertEqual(data["tag_details"], [])
		self.assertEqual([(value["key"], value["value"]) for value in data["field_values"]], [("color", "red")])

	def test_another_category_takes_the_fields_of_the_former_one_away(self):
		template = self.full()
		self.assertEqual([value["key"] for value in self.change(template, category=None)["field_values"]], ["color"])

	def test_inventory_and_type_stay(self):
		add_member(self.other, self.user, InventoryRole.EDITOR)
		template = self.create()
		self.change(template, inventory=str(self.other.pk), status=400)
		self.change(template, type="box", status=400)
		self.change(template, inventory=str(self.inventory.pk), type="article")

	def test_everything_has_to_be_of_the_same_inventory(self):
		add_member(self.other, self.user, InventoryRole.EDITOR)
		category = ArticleCategory.objects.create(inventory=self.other, name="Desks")
		tag = Tag.objects.create(inventory=self.other, name="Oak")
		field = self.field("wood", inventory=self.other)
		self.create(category=str(category.pk), status=400)
		self.create(tags=[str(tag.pk)], status=400)
		self.create(field_values_input=[{"field": str(field.pk), "value": "oak"}], status=400)

	def test_values_that_are_no_values_are_refused(self):
		color = str(self.color.pk)
		for values in (
			"red", ["red"], [{"value": "red"}], [{"field": color, "value": 1}, {"field": color, "value": 2}],
			# Only entries of the category have it.
			[{"field": str(self.power.pk), "value": 1}],
		):
			with self.subTest(values=values):
				self.create(field_values_input=values, status=400)
		for tags in ("loud", ["loud"], [None], [[]]):
			with self.subTest(tags=tags):
				self.create(tags=tags, status=400)

	def test_there_is_no_value_for_what_belongs_to_one_piece(self):
		for field in (self.field("code", "barcode"), self.field("serial_number")):
			with self.subTest(field=field.key):
				self.create(field_values_input=[{"field": str(field.pk), "value": "1"}], status=400)

	def test_empty_values_are_not_stored(self):
		template = self.create(field_values_input=[
			{"field": str(self.color.pk), "value": ""}, {"field": str(self.field("weight", "number").pk), "value": None},
			{"field": str(self.field("cordless", "boolean").pk), "value": False},
		])
		self.assertEqual(self.presets(template), {"cordless": False})

	def test_deleting_a_category_a_field_or_a_tag_leaves_the_template(self):
		template = self.full()
		self.category.delete()
		self.color.delete()
		self.tag.delete()

		template.refresh_from_db()
		self.assertIsNone(template.category)
		self.assertEqual(self.presets(template), {})
		self.assertEqual(template.tags.count(), 0)
		self.assertEqual(self.client.get(URL).status_code, 200)


class TemplatePhotoTests(TemplateTestCase):
	def with_photo(self, name="Drills"):
		response = self.client.post(URL, {
			"inventory": str(self.inventory.pk), "type": "article", "name": name, "image": photo_file(),
			"tags": json.dumps([str(self.tag.pk)]),
			"field_values_input": json.dumps([{"field": str(self.color.pk), "value": "blue"}]),
		}, format="multipart")
		self.assertEqual(response.status_code, 201, response.content)
		return EntryTemplate.objects.get(pk=response.data["uuid"])

	def test_a_form_with_a_photo_stores_it_without_its_metadata(self):
		template = self.with_photo()
		self.assertEqual(self.files(), sorted([template.image.name, template.image_small.name]))
		self.assertTrue(all(name.startswith("templates/") for name in self.files()))
		self.assertNotIn(b"SECRET", (self.media / template.image.name).read_bytes())
		self.assertEqual(template.tags.count(), 1)
		self.assertEqual(self.presets(template), {"color": "blue"})

	def test_the_files_go_with_the_photo_and_with_the_template(self):
		template = self.with_photo()
		with self.captureOnCommitCallbacks(execute=True):
			response = self.client.patch(f"{URL}{template.pk}/", {"image": picture()}, format="multipart")
		self.assertEqual(response.status_code, 200)
		template.refresh_from_db()
		self.assertEqual(self.files(), sorted([template.image.name, template.image_small.name]))

		with self.captureOnCommitCallbacks(execute=True):
			self.change(template, quantity=5)
		self.assertEqual(len(self.files()), 2)
		with self.captureOnCommitCallbacks(execute=True):
			self.change(template, image=None)
		self.assertEqual(self.files(), [])

		template = self.with_photo("Saws")
		with self.captureOnCommitCallbacks(execute=True):
			self.assertEqual(self.client.delete(f"{URL}{template.pk}/").status_code, 204)
		self.assertEqual(self.files(), [])

		self.with_photo("Saws")
		with self.captureOnCommitCallbacks(execute=True):
			self.inventory.delete()
		self.assertEqual(self.files(), [])

	def test_what_is_no_photo_is_refused(self):
		file = SimpleUploadedFile("drill.png", b"no picture", content_type="image/png")
		response = self.client.post(
			URL, {"inventory": str(self.inventory.pk), "type": "box", "name": "Boxes", "image": file}, format="multipart",
		)
		self.assertEqual(response.status_code, 400)
		self.assertEqual(self.files(), [])

	def test_only_members_see_the_photo(self):
		template = self.with_photo()
		viewer, stranger = (CustomUser.objects.create_user(username=name) for name in ("viewer", "stranger"))
		add_member(self.inventory, viewer, InventoryRole.VIEWER)
		add_member(self.other, stranger, InventoryRole.ADMIN)
		data = self.client.get(f"{URL}{template.pk}/").json()
		for name in ("image", "image_small"):
			with self.subTest(file=name):
				self.assertEqual(self.signed_in(viewer).get(data[name]).status_code, 200)
				self.assertEqual(self.signed_in(stranger).get(data[name]).status_code, 404)
				self.assertIn(APIClient().get(data[name]).status_code, (401, 403))


class SaveAsTemplateTests(TemplateTestCase):
	def original(self, **values):
		entry = self.entry(
			parent=self.entry("area", "Garage"), description="Blue", quantity=3, stock_tracking=True, icon="Drill",
			category=self.category, image=picture(), **values,
		)
		entry.tags.add(self.tag)
		for field, value in ((self.color, "blue"), (self.power, 500)):
			ArticleFieldValue.objects.create(entry=entry, field=field, value=value)
		return entry

	def test_the_template_gets_what_others_like_it_share(self):
		entry = self.original()
		template = self.save_as_template(entry)

		self.assertEqual(
			(template.name, template.entry_name, template.type, template.description, template.quantity,
			 template.stock_tracking, template.icon, template.category),
			("Drills", "Drill", "article", "Blue", 3, True, "Drill", self.category),
		)
		self.assertEqual(list(template.tags.all()), [self.tag])
		self.assertEqual(self.presets(template), {"color": "blue", "power": 500})
		self.assertEqual(
			(self.media / template.image.name).read_bytes(), (self.media / entry.image.name).read_bytes(),
		)
		self.assertEqual(len(self.files()), 4)

	def test_what_belongs_to_one_piece_stays_out(self):
		entry = self.original()
		for field, value in ((self.field("code", "barcode"), "123"), (self.field("serial_number"), "SN-1")):
			ArticleFieldValue.objects.create(entry=entry, field=field, value=value)
		# From before the entry got its present category
		former = ArticleCategory.objects.create(inventory=self.inventory, name="Former")
		ArticleFieldValue.objects.create(entry=entry, field=self.field("old", category=former), value="1")
		ArticleFieldValue.objects.create(entry=entry, field=self.field("empty"), value="")
		Barcode.objects.create(entry=entry, kind="other", value="456")
		Piece.objects.create(entry=entry, serial_number="SN-2")
		EntryPhoto.objects.create(entry=entry, image=picture())
		ArticleAttachment.objects.create(entry=entry, name="Manual", link="https://example.org/")
		get_or_create_label(entry)
		before = len(self.files())

		template = self.save_as_template(entry)

		self.assertEqual(self.presets(template), {"color": "blue", "power": 500})
		self.assertEqual(len(self.files()), before + 2)

	def test_containers_and_bare_entries_work_too(self):
		area = self.entry("area", "Garage")
		shelf = self.entry("shelf", "Shelf", parent=area)
		box = self.entry("box", "Box", parent=shelf, description=None, quantity=-1)
		for entry in (area, shelf, box):
			with self.subTest(type=entry.type):
				template = self.save_as_template(entry, name=entry.name)
				self.assertEqual((template.type, template.description, bool(template.image)), (entry.type, "", False))
				self.assertGreaterEqual(template.quantity, 0)

	def test_template_and_entry_go_their_own_ways(self):
		entry = self.original()
		template = self.save_as_template(entry)
		with self.captureOnCommitCallbacks(execute=True):
			entry.delete()
		self.assertEqual(self.files(), sorted([template.image.name, template.image_small.name]))
		template.refresh_from_db()
		self.assertEqual(template.entry_name, "Drill")

	def test_a_photo_from_before_photos_were_cleaned_is_cleaned(self):
		entry = self.original()
		(self.media / entry.image.name).write_bytes(photo_file().read())
		InventoryEntry.objects.filter(pk=entry.pk).update(image_is_clean=False, image_small="")
		template = self.save_as_template(entry)
		self.assertNotIn(b"SECRET", (self.media / template.image.name).read_bytes())
		self.assertTrue(template.image_small)

	def test_a_missing_file_does_not_prevent_the_template(self):
		entry = self.original()
		(self.media / entry.image.name).unlink()
		with self.assertLogs("inventory.stored_files", "WARNING"):
			self.assertFalse(self.save_as_template(entry).image)

	def test_a_failure_leaves_no_files_behind(self):
		entry, before = self.original(), self.files()
		self.client.raise_request_exception = False
		copy = templates.copy_main_photo

		def full_disk(*args):
			copy(*args)
			raise OSError("No space left on device")

		with patch.object(templates, "copy_main_photo", side_effect=full_disk):
			self.save_as_template(entry, status=500)
		self.assertEqual(self.files(), before)
		self.assertEqual(EntryTemplate.objects.count(), 0)

	def test_the_entry_has_to_be_one_the_user_may_edit(self):
		foreign = self.entry(inventory=self.other)
		self.save_as_template(foreign, status=400)
		add_member(self.other, self.user, InventoryRole.BORROWER)
		self.save_as_template(foreign, status=403)
		self.save_as_template(self.original(), name="", status=400)
		self.save_as_template(self.original(), name="x" * 101, status=400)


class EntryFromTemplateTests(TemplateTestCase):
	def setUp(self):
		super().setUp()
		self.area = self.entry("area", "Garage")

	def post(self, template, format="json", status=201, **data):
		data = {
			"inventory": str(self.inventory.pk), "type": template.type if template else "article",
			"template": str(template.pk) if template else "", **data,
		}
		response = self.client.post("/api/entries/", data, format=format)
		self.assertEqual(response.status_code, status, response.content)
		return InventoryEntry.objects.get(pk=response.data["uuid"]) if status == 201 else response.json()

	def with_photo(self, **data):
		template = self.full(**data)
		response = self.client.patch(f"{URL}{template.pk}/", {"image": picture()}, format="multipart")
		self.assertEqual(response.status_code, 200)
		template.refresh_from_db()
		return template

	def values(self, entry):
		return {stored.field.key: stored.value for stored in entry.field_values.all()}

	def test_an_entry_gets_what_the_request_leaves_out(self):
		template = self.with_photo()
		for format in ("json", "multipart"):
			with self.subTest(format=format):
				entry = self.post(template, format)
				self.assertEqual(
					(entry.name, entry.description, entry.quantity, entry.stock_tracking, entry.icon, entry.category),
					("Drill", "Blue", 3, True, "Drill", self.category),
				)
				self.assertTrue(entry.identifier.startswith("WZ"))
				self.assertEqual(list(entry.tags.all()), [self.tag])
				self.assertEqual(self.values(entry), {"color": "blue", "power": 500})
				self.assertTrue(entry.image_is_clean)
				self.assertNotEqual(entry.image.name, template.image.name)
				self.assertTrue(entry.image.name.startswith("articles/"))
				self.assertEqual(
					(self.media / entry.image.name).read_bytes(), (self.media / template.image.name).read_bytes(),
				)

	def test_every_value_of_the_request_wins(self):
		template = self.with_photo()
		sent = {
			"name": ("Saw", "Saw"), "description": ("", ""), "quantity": (0, 0), "stock_tracking": (False, False),
			"icon": ("Hammer", "Hammer"), "category": (None, None),
		}
		for name, (value, expected) in sent.items():
			with self.subTest(sent=name):
				entry = self.post(template, **{name: value})
				self.assertEqual(getattr(entry, name), expected)
				# Everything else still comes from the template.
				others = {other: getattr(entry, other) for other in sent if other != name}
				self.assertEqual(others, {
					other: getattr(template, "entry_name" if other == "name" else other) for other in others
				})
		self.assertEqual(self.post(template, tags=[]).tags.count(), 0)
		self.assertEqual(self.values(self.post(template, field_values_input=[])), {})
		self.assertFalse(self.post(template, image=None).image)
		self.assertFalse(self.post(template, "multipart", image="").image)
		own = self.post(template, "multipart", image=photo_file())
		self.assertNotEqual(
			(self.media / own.image.name).read_bytes(), (self.media / template.image.name).read_bytes(),
		)

	def test_another_category_brings_none_of_the_fields_of_the_template_s(self):
		other = ArticleCategory.objects.create(inventory=self.inventory, name="Toys")
		self.assertEqual(self.values(self.post(self.full(), category=str(other.pk))), {"color": "blue"})

	def test_a_container_only_needs_its_name_and_its_place(self):
		for type in ("shelf", "box"):
			with self.subTest(type=type):
				template = self.with_photo(name=type, type=type, category=None, field_values_input=[
					{"field": str(self.color.pk), "value": "blue"},
				])
				entry = self.post(template, name="Left", parent=str(self.area.pk))
				self.assertEqual((entry.name, entry.parent, entry.description), ("Left", self.area, "Blue"))
				self.assertEqual(self.values(entry), {"color": "blue"})
				self.assertTrue(entry.image)

	def test_a_name_is_needed_somewhere(self):
		template = self.create()
		self.assertIn("name", self.post(template, status=400)["fields"])
		self.post(self.full(name="Named"), name="", status=400)
		self.assertIn("name", self.post(None, status=400)["fields"])
		self.assertEqual(self.post(None, name="Bare").description, None)

	def test_the_template_has_to_fit(self):
		box = self.create(name="Boxes", type="box")
		self.assertIn("template", self.post(box, type="article", name="Drill", status=400)["fields"])
		foreign = EntryTemplate.objects.create(inventory=self.other, name="Foreign", type="article")
		self.assertIn("template", self.post(foreign, name="Drill", status=400)["fields"])
		add_member(self.other, self.user, InventoryRole.EDITOR)
		self.assertIn("template", self.post(foreign, name="Drill", status=400)["fields"])

	def test_an_entry_that_exists_takes_no_template(self):
		response = self.client.patch(f"/api/entries/{self.area.pk}/", {"template": str(self.full().pk)}, format="json")
		self.assertEqual(response.status_code, 400)

	def test_the_answer_does_not_name_the_template(self):
		entry = self.post(self.full())
		self.assertNotIn("template", self.client.get(f"/api/entries/{entry.pk}/").json())

	def test_a_changed_or_deleted_template_changes_no_entry(self):
		template = self.with_photo()
		entry = self.post(template)
		with self.captureOnCommitCallbacks(execute=True):
			self.change(template, description="Green", tags=[], field_values_input=[])
			self.client.delete(f"{URL}{template.pk}/")
		entry.refresh_from_db()
		self.assertEqual((entry.description, entry.tags.count(), len(self.values(entry))), ("Blue", 1, 2))
		self.assertEqual(self.files(), sorted([entry.image.name, entry.image_small.name]))

	def test_the_history_has_one_new_entry(self):
		entry = self.post(self.with_photo())
		self.assertEqual(EntryHistory.objects.filter(entry_uuid=entry.pk).count(), 1)

	def test_a_failure_leaves_neither_an_entry_nor_files_behind(self):
		template, entries = self.with_photo(), InventoryEntry.objects.count()
		before = self.files()
		self.client.raise_request_exception = False
		with patch.object(serializers, "publish_entry_created", side_effect=OSError("Failed after the last file")):
			self.post(template, status=500)
		self.assertEqual(self.files(), before)
		self.assertEqual(InventoryEntry.objects.count(), entries)


class TemplateAccessTests(TemplateTestCase):
	def test_editors_change_templates_and_others_only_read_them(self):
		template = self.create()
		entry = self.entry()
		expected = {
			InventoryRole.VIEWER: (200, 403), InventoryRole.BORROWER: (200, 403), InventoryRole.EDITOR: (200, 200),
			InventoryRole.ADMIN: (200, 200),
		}
		for role, (reads, writes) in expected.items():
			with self.subTest(role=role):
				user = CustomUser.objects.create_user(username=f"member-{role}")
				add_member(self.inventory, user, role)
				client = self.signed_in(user)
				self.assertEqual(client.get(f"{URL}{template.pk}/").status_code, reads)
				self.assertEqual(client.patch(f"{URL}{template.pk}/", {"quantity": 2}, format="json").status_code, writes)
				created = client.post(URL, {"from_entry": str(entry.pk), "name": f"By {role}"}, format="json")
				self.assertEqual(created.status_code, 201 if writes == 200 else 403)

	def test_strangers_find_nothing(self):
		template = self.create()
		stranger = CustomUser.objects.create_user(username="stranger")
		add_member(self.other, stranger, InventoryRole.ADMIN)
		client = self.signed_in(stranger)
		self.assertEqual(client.get(URL).json(), [])
		for method in ("get", "patch", "delete"):
			with self.subTest(method=method):
				self.assertEqual(getattr(client, method)(f"{URL}{template.pk}/").status_code, 404)
		self.assertEqual(EntryTemplate.objects.count(), 1)

	def test_an_api_key_needs_the_scope(self):
		template = self.create()
		for scope, reads, writes in (("read", 200, 403), ("write", 200, 200), ("admin", 200, 200)):
			with self.subTest(scope=scope):
				_, secret = UserAPIKey.objects.create_key(name=scope, user=self.user, scope=scope)
				client = APIClient()
				client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
				self.assertEqual(client.get(URL).status_code, reads)
				self.assertEqual(client.patch(f"{URL}{template.pk}/", {"quantity": 2}, format="json").status_code, writes)

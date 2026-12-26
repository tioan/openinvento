"""Areas inside areas: the rules, moving them, and what happens to the contents when one is deleted."""

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.test.client import MULTIPART_CONTENT, encode_multipart
from rest_framework.test import APIClient

from account_auth.models import CustomUser

from ..models import Inventory, InventoryEntry


class NestedAreaTestCase(TestCase):
	def setUp(self):
		self.user = CustomUser.objects.create_user(username="nested-areas-user")
		self.inventory = Inventory.objects.create(name="Space")
		self.inventory.users.add(self.user)
		self.client = APIClient()
		self.client.force_authenticate(user=self.user)

	def entry(self, name, entry_type="area", parent=None, inventory=None):
		return InventoryEntry.objects.create(
			inventory=inventory or self.inventory, name=name, type=entry_type, parent=parent,
		)

	def url(self, entry, query=""):
		return f"/api/entries/{entry.uuid}/{query}"


class NestedAreaRuleTests(NestedAreaTestCase):
	def test_areas_nest_to_any_depth(self):
		outer = self.entry("Space")
		middle = self.entry("Hack", parent=outer)
		inner = self.entry("Electronics", parent=middle)
		innermost = self.entry("Bench", parent=inner)

		self.assertEqual(innermost.parent.parent.parent, outer)

	def test_an_area_only_goes_into_an_area(self):
		area = self.entry("Space")
		shelf = self.entry("Shelf", "shelf", area)
		box = self.entry("Box", "box", area)
		article = self.entry("Article", "article", area)

		for parent in (shelf, box, article):
			with self.subTest(parent=parent.type), self.assertRaises(ValidationError):
				self.entry("Inner", parent=parent)

	def test_other_rules_stay(self):
		for entry_type in ("shelf", "box"):
			with self.subTest(entry_type=entry_type), self.assertRaises(ValidationError):
				self.entry("Without area", entry_type)

	def test_no_cycles(self):
		outer = self.entry("Space")
		middle = self.entry("Hack", parent=outer)
		inner = self.entry("Electronics", parent=middle)

		for target in (outer, middle, inner):
			with self.subTest(target=target.name):
				outer.parent = target
				with self.assertRaises(ValidationError):
					outer.save()
		self.assertIsNone(InventoryEntry.objects.get(pk=outer.pk).parent)


class NestedAreaApiTests(NestedAreaTestCase):
	def setUp(self):
		super().setUp()
		self.space = self.entry("Space")
		self.hack = self.entry("Hack", parent=self.space)

	def parent_of(self, entry):
		return InventoryEntry.objects.get(pk=entry.pk).parent

	def test_create_an_area_in_an_area(self):
		response = self.client.post(
			"/api/entries/",
			{"inventory": str(self.inventory.uuid), "type": "area", "name": "Electronics", "parent": str(self.hack.uuid)},
			format="json",
		)

		self.assertEqual(response.status_code, 201, response.data)
		self.assertEqual(response.data["parent"], self.hack.uuid)

	def test_an_area_of_another_inventory_is_no_parent(self):
		other = Inventory.objects.create(name="Other")
		foreign = self.entry("Foreign", inventory=other)

		response = self.client.patch(self.url(self.hack), {"parent": str(foreign.uuid)}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertEqual(self.parent_of(self.hack), self.space)

	def test_move_an_area(self):
		cellar = self.entry("Cellar")

		response = self.client.patch(self.url(self.hack), {"parent": str(cellar.uuid)}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(self.parent_of(self.hack), cellar)

	def test_move_an_area_to_the_top_level(self):
		response = self.client.patch(self.url(self.hack), {"parent": None}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertIsNone(self.parent_of(self.hack))

	def test_an_empty_form_value_moves_an_area_to_the_top_level(self):
		response = self.client.patch(
			self.url(self.hack),
			encode_multipart("BoUnDaRyStRiNg", {"parent": ""}),
			content_type=MULTIPART_CONTENT,
		)

		self.assertEqual(response.status_code, 200, response.data)
		self.assertIsNone(self.parent_of(self.hack))

	def test_a_rename_keeps_the_parent(self):
		response = self.client.patch(self.url(self.hack), {"name": "Hackerspace"}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(self.parent_of(self.hack), self.space)

	def test_an_area_cannot_move_into_itself_or_into_one_of_its_own(self):
		inner = self.entry("Electronics", parent=self.hack)

		for target in (self.space, self.hack, inner):
			with self.subTest(target=target.name):
				response = self.client.patch(self.url(self.space), {"parent": str(target.uuid)}, format="json")
				self.assertEqual(response.status_code, 400)
				self.assertIn("parent", response.data["fields"])
		self.assertIsNone(self.parent_of(self.space))

	def test_lists_of_areas(self):
		box = self.entry("Box", "box", self.hack)

		within = self.client.get(f"/api/entries/?within={self.space.uuid}")
		top = self.client.get("/api/entries/?type=area&root=true")

		self.assertEqual({item["uuid"] for item in within.data}, {str(entry.uuid) for entry in (self.space, self.hack, box)})
		self.assertEqual([item["uuid"] for item in top.data], [str(self.space.uuid)])


class DeleteAreaTests(NestedAreaTestCase):
	def setUp(self):
		super().setUp()
		self.space = self.entry("Space")
		self.hack = self.entry("Hack", parent=self.space)
		self.electronics = self.entry("Electronics", parent=self.hack)
		self.shelf = self.entry("Shelf", "shelf", self.hack)
		self.box = self.entry("Box", "box", self.hack)
		self.article = self.entry("Article", "article", self.hack)
		self.in_shelf = self.entry("In the shelf", "article", self.shelf)

	def parents(self):
		return dict(InventoryEntry.objects.values_list("name", "parent__name"))

	def test_delete_removes_everything_in_it_by_default(self):
		for query in ("", "?delete_contents=true"):
			with self.subTest(query=query):
				area = self.entry("Attic")
				inner = self.entry("Inner", parent=area)
				shelf = self.entry("Attic shelf", "shelf", inner)

				response = self.client.delete(self.url(area, query))

				self.assertEqual(response.status_code, 204)
				self.assertFalse(InventoryEntry.objects.filter(pk__in=[area.pk, inner.pk, shelf.pk]).exists())

	def test_keeping_the_contents_moves_the_direct_children_to_the_parent(self):
		response = self.client.delete(self.url(self.hack, "?delete_contents=false"))

		self.assertEqual(response.status_code, 204)
		self.assertEqual(self.parents(), {
			"Space": None,
			"Electronics": "Space",
			"Shelf": "Space",
			"Box": "Space",
			"Article": "Space",
			"In the shelf": "Shelf",
		})

	def test_areas_and_articles_can_move_to_the_top_level(self):
		cellar = self.entry("Cellar")
		self.entry("Wine", parent=cellar)
		self.entry("Rack", "shelf", self.entry("Back", parent=cellar))
		self.entry("Note", "article", cellar)

		response = self.client.delete(self.url(cellar, "?delete_contents=false"))

		self.assertEqual(response.status_code, 204)
		parents = self.parents()
		self.assertEqual((parents["Wine"], parents["Back"], parents["Note"], parents["Rack"]), (None, None, None, "Back"))

	def test_contents_that_need_an_area_cannot_move_to_the_top_level(self):
		for entry_type in ("shelf", "box"):
			with self.subTest(entry_type=entry_type):
				area = self.entry(f"Top with a {entry_type}")
				child = self.entry("Child", entry_type, area)
				inner = self.entry("Inner", parent=area)

				response = self.client.delete(self.url(area, "?delete_contents=false"))

				self.assertEqual(response.status_code, 400)
				self.assertEqual(response.data["code"], "contents_cannot_be_kept")
				self.assertEqual(InventoryEntry.objects.get(pk=child.pk).parent, area)
				self.assertEqual(InventoryEntry.objects.get(pk=inner.pk).parent, area)

	def test_an_empty_area_can_be_deleted_either_way(self):
		for query in ("?delete_contents=false", "?delete_contents=true"):
			with self.subTest(query=query):
				response = self.client.delete(self.url(self.entry("Empty"), query))

				self.assertEqual(response.status_code, 204)

	def test_delete_contents_does_not_affect_other_types(self):
		response = self.client.delete(self.url(self.shelf, "?delete_contents=false"))

		self.assertEqual(response.status_code, 204)
		self.assertFalse(InventoryEntry.objects.filter(pk=self.in_shelf.pk).exists())

from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from test_support import CREDENTIAL

from ..models import ArticleCategory, Inventory, InventoryEntry


class CategoryIconTests(TestCase):
	def setUp(self):
		self.inventory = Inventory.objects.create(name="Home", identifier="URB29")
		self.tools = ArticleCategory.objects.create(inventory=self.inventory, name="Tools", icon="Hammer")
		self.plain = ArticleCategory.objects.create(inventory=self.inventory, name="Plain")

	def article(self, category=None, **kwargs):
		return InventoryEntry.objects.create(inventory=self.inventory, type="article", name="Drill", category=category, **kwargs)

	def test_new_entry_without_an_icon_gets_the_icon_of_its_category(self):
		for data in ({}, {"icon": ""}, {"icon": None}):
			with self.subTest(data=data):
				self.assertEqual(self.article(self.tools, **data).icon, "Hammer")

	def test_an_icon_of_its_own_is_kept(self):
		# Also the general default: picking it by hand is a choice too.
		for icon in ("Drill", "Package"):
			with self.subTest(icon=icon):
				self.assertEqual(self.article(self.tools, icon=icon).icon, icon)

	def test_without_category_or_category_icon_the_icon_stays_empty(self):
		for category in (None, self.plain):
			with self.subTest(category=category):
				self.assertFalse(self.article(category).icon)

	def test_existing_entries_do_not_change(self):
		with_icon = self.article(self.tools)
		without_icon = self.article(self.plain)

		for category in (self.tools, self.plain):
			category.icon = "Wrench"
			category.save()
		for entry, icon in ((with_icon, "Hammer"), (without_icon, None)):
			entry = InventoryEntry.objects.get(pk=entry.pk)
			entry.save()
			self.assertEqual(entry.icon, icon)

	def test_moving_to_another_category_keeps_the_icon(self):
		entry = self.article(self.plain)

		entry.category = self.tools
		entry.save()

		self.assertFalse(entry.icon)


class CategoryIconApiTests(TestCase):
	def setUp(self):
		self.inventory = Inventory.objects.create(name="Home", identifier="URB29")
		user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
		user.inventories.add(self.inventory)
		self.client = APIClient()
		self.client.force_authenticate(user)

	def create(self, **data):
		return self.client.post(
			"/api/article-categories/",
			{"name": "Tools", "inventory": str(self.inventory.uuid), **data},
			format="json",
		)

	def test_icon_is_optional(self):
		response = self.create()

		self.assertEqual(response.status_code, 201, response.data)
		self.assertEqual(response.data["icon"], "")

	def test_icon_can_be_set_changed_and_removed(self):
		response = self.create(icon="Hammer")
		self.assertEqual(response.data["icon"], "Hammer")

		for icon in ("Wrench", ""):
			with self.subTest(icon=icon):
				response = self.client.patch(
					f"/api/article-categories/{response.data['uuid']}/", {"icon": icon}, format="json")

				self.assertEqual(response.status_code, 200, response.data)
				self.assertEqual(response.data["icon"], icon)

	def test_too_long_icon_is_rejected(self):
		response = self.create(icon="x" * 41)

		self.assertEqual(response.status_code, 400)
		self.assertIn("icon", response.data["fields"])

	def test_article_created_without_an_icon_gets_the_icon_of_its_category(self):
		category = self.create(icon="Hammer").data["uuid"]

		response = self.client.post(
			"/api/entries/",
			{"type": "article", "name": "Drill", "inventory": str(self.inventory.uuid), "category": category},
			format="json",
		)

		self.assertEqual(response.status_code, 201, response.data)
		self.assertEqual(response.data["icon"], "Hammer")

import uuid

from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory.models import ArticleCategory, Inventory, InventoryEntry
from test_support import CREDENTIAL


class ReportTestCase(TestCase):
    def setUp(self):
        super().setUp()
        self.enable_modules(["reports"])
        self.user = CustomUser.objects.create_user(username="reporter", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.user)
        self.other_inventory = Inventory.objects.create(name="Office")
        self.category = ArticleCategory.objects.get(inventory=self.inventory, name="electronics")
        self.area = self.create("area", "Workshop")
        self.client = APIClient()
        self.client.force_login(self.user)

    @staticmethod
    def enable_modules(names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = names
        settings.save()

    def create(self, entry_type, name, image=None, **kwargs):
        entry = InventoryEntry.objects.create(
            **{"inventory": self.inventory, "type": entry_type, "name": name} | kwargs
        )
        if image is not None:
            # The report only looks at the path, so no file is needed.
            InventoryEntry.objects.filter(pk=entry.pk).update(image=image)
        return entry

    def get(self, report="incomplete", inventory=None, **params):
        return self.client.get(f"/api/reports/{report}/", {"inventory": str((inventory or self.inventory).uuid), **params})

    def report(self, report, **params):
        response = self.get(report, **params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()


class IncompleteEntriesTests(ReportTestCase):
    def missing(self):
        """What entries lack besides a label code, see tests_more.py."""
        found = {entry["name"]: [kind for kind in entry["missing"] if kind != "label_code"] for entry in self.report("incomplete")}
        return {name: missing for name, missing in found.items() if missing}

    def test_each_article_lists_what_it_lacks(self):
        self.create("article", "Nothing set")
        self.create("article", "No image", category=self.category, parent=self.area)
        self.create("article", "No category", parent=self.area, image="articles/a.png")
        self.create("article", "No location", category=self.category, image="articles/a.png")
        self.create("article", "Complete", category=self.category, parent=self.area, image="articles/a.png")

        self.assertEqual(self.missing(), {
            "Nothing set": ["image", "category", "location"],
            "No image": ["image"],
            "No category": ["category"],
            "No location": ["location"],
        })

    def test_an_empty_image_path_counts_as_no_image(self):
        self.create("article", "Drill", category=self.category, parent=self.area, image="")

        self.assertEqual(self.missing(), {"Drill": ["image"]})

    def test_boxes_only_need_an_image(self):
        self.create("box", "Box without image", parent=self.area)
        self.create("box", "Box with image", parent=self.area, image="articles/a.png")

        self.assertEqual(self.missing(), {"Box without image": ["image"]})

    def test_areas_and_shelves_are_left_out(self):
        self.create("shelf", "Shelf", parent=self.area)

        self.assertEqual(self.missing(), {})

    def test_entries_carry_what_the_list_shows(self):
        shelf = self.create("shelf", "Shelf 1", parent=self.area)
        box = self.create("box", "Box 1", parent=shelf, image="articles/b.png")
        article = self.create("article", "Drill", parent=box, image="articles/a.png", icon="Drill")

        (entry,) = [entry for entry in self.report("incomplete") if entry["name"] == "Drill"]

        self.assertEqual(entry, {
            "uuid": str(article.uuid),
            "name": "Drill",
            "type": "article",
            "icon": "Drill",
            "image": "/media/articles/a.png",
            "location": ["Workshop", "Shelf 1", "Box 1"],
            "missing": ["category", "label_code"],
        })

    def test_the_number_of_queries_does_not_grow_with_the_entries(self):
        self.create("article", "First", parent=self.area)
        with self.assertNumQueries(7):
            self.get()
        box = self.create("box", "Box", parent=self.area)
        for number in range(5):
            self.create("article", f"Article {number}", parent=box)
        with self.assertNumQueries(7):
            self.assertEqual(len(self.get().json()), 8)

    def test_entries_of_other_inventories_are_left_out(self):
        self.create("article", "Foreign", inventory=self.other_inventory)

        self.assertEqual(self.missing(), {})

    def test_the_report_of_a_foreign_or_unknown_inventory_is_not_found(self):
        self.assertEqual(self.get(inventory=self.other_inventory).status_code, 404)
        response = self.client.get("/api/reports/incomplete/", {"inventory": str(uuid.uuid4())})
        self.assertEqual(response.status_code, 404)

    def test_the_inventory_is_required_and_must_be_a_uuid(self):
        self.assertEqual(self.client.get("/api/reports/incomplete/").status_code, 400)
        self.assertEqual(self.client.get("/api/reports/incomplete/", {"inventory": "home"}).status_code, 400)

    def test_the_report_needs_a_login_or_an_api_key(self):
        self.client = APIClient()
        self.assertIn(self.get().status_code, (401, 403))

        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user, scope="read")
        self.client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertEqual(self.get().status_code, 200)

    def test_the_report_is_gone_while_the_module_is_disabled(self):
        self.enable_modules([])

        self.assertEqual(self.get().status_code, 404)

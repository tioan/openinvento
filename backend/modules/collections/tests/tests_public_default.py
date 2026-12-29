from modules.module_settings import store_values

from ..models import Collection
from .tests_public import PublicTestCase


class PublicDefaultTests(PublicTestCase):
    def set_default(self, value, user=None):
        return self.as_user(user or self.member).patch(
            f"/api/modules/collections/settings/{self.inventory.pk}/", {"public_default": value}, format="json",
        )

    def create(self, inventory=None):
        response = self.as_user(self.owner).post(
            "/api/collections/", {"inventory": str((inventory or self.inventory).pk), "name": "New"}, format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_new_collections_are_private_without_the_setting(self):
        created = self.create()
        self.assertEqual((created["is_public"], created["public_token"]), (False, None))

    def test_new_collections_are_public_with_it(self):
        self.assertEqual(self.set_default(True).status_code, 200)
        created = self.create()
        self.assertTrue(created["is_public"])
        self.assertEqual(self.view(created["public_token"]).status_code, 200)
        self.assertEqual(Collection.objects.get(pk=created["uuid"]).owner, self.owner)

    def test_it_changes_no_existing_collection_and_no_other_inventory(self):
        store_values("collections", {"public_default": True}, inventory=self.inventory)
        self.collection.refresh_from_db()
        self.assertFalse(self.collection.is_public)
        other = self.owner.inventories.create(name="Other")
        self.assertFalse(self.create(other)["is_public"])

    def test_only_members_change_it(self):
        self.assertEqual(self.set_default(True, user=self.stranger).status_code, 404)
        self.assertFalse(self.create()["is_public"])

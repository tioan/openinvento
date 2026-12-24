from django.db import connection
from django.test.utils import CaptureQueriesContext

from account_auth.models import CustomUser, UserAPIKey
from inventory.models import Tag
from test_support import CREDENTIAL

from ..models import CollectionEntry
from .tests import CollectionTestCase


class CollectionAdministrationTests(CollectionTestCase):
    url_all = "/api/collections/administration/"

    def setUp(self):
        super().setUp()
        # Not a member of any inventory.
        self.admin = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL)
        self.collection = self.make_collection(name="Tools", is_public=True, public_token="token-of-tools")

    def assign(self, collection, new_owner, user=None):
        return self.as_user(user or self.admin).post(
            f"{self.url_all}{collection.uuid}/owner/", {"owner": str(new_owner.uuid)}, format="json",
        )

    def test_lists_all_collections_without_their_entries(self):
        CollectionEntry.objects.create(collection=self.collection, entry=self.drill)
        self.make_collection(name="Unowned", inventory=self.other_inventory, owner=None)
        response = self.as_user(self.admin).get(self.url_all)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["collections"][1], {
            "uuid": str(self.collection.uuid), "name": "Tools", "inventory": str(self.inventory.uuid),
            "owner": {"uuid": str(self.owner.uuid), "username": "owner", "name": "Owner", "image": None}, "is_public": True,
        })
        # Those without an owner come first.
        self.assertEqual([c["name"] for c in response.data["collections"]], ["Unowned", "Tools"])
        self.assertNotIn("Drill", str(response.data))
        self.assertNotIn("token-of-tools", str(response.data))
        members = {i["name"]: {m["username"] for m in i["members"]} for i in response.data["inventories"]}
        self.assertEqual(members, {"Workshop": {"owner", "member"}, "Elsewhere": {"owner", "stranger"}})

    def test_an_owner_who_left_the_inventory_does_not_count(self):
        self.inventory.users.remove(self.owner)
        data = self.as_user(self.admin).get(self.url_all).data["collections"][0]
        self.assertIsNone(data["owner"])
        self.assertFalse(data["is_public"])

    def test_assigning_makes_the_collection_private_and_keeps_the_link(self):
        response = self.assign(self.collection, self.member)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["owner"]["username"], "member")
        self.assertFalse(response.data["is_public"])
        self.collection.refresh_from_db()
        self.assertEqual(self.collection.owner, self.member)
        self.assertFalse(self.collection.is_public)
        self.assertEqual(self.collection.public_token, "token-of-tools")

    def test_assigns_when_the_owner_is_gone(self):
        self.collection.owner = None
        self.collection.save()
        self.assertEqual(self.assign(self.collection, self.member).status_code, 200)
        self.collection.refresh_from_db()
        self.assertEqual(self.collection.owner, self.member)

    def test_assigning_the_current_owner_changes_nothing(self):
        self.assertEqual(self.assign(self.collection, self.owner).status_code, 200)
        self.collection.refresh_from_db()
        self.assertTrue(self.collection.is_public)

    def test_the_new_owner_must_be_a_member(self):
        self.assert_code(self.assign(self.collection, self.stranger), 400, "collection_owner_not_member")
        # Being an administrator doesn't replace the membership.
        self.assert_code(self.assign(self.collection, self.admin), 400, "collection_owner_not_member")
        self.collection.refresh_from_db()
        self.assertEqual(self.collection.owner, self.owner)

    def test_unknown_collection_and_bad_user(self):
        response = self.as_user(self.admin).post(f"{self.url_all}{self.drill.uuid}/owner/", {"owner": str(self.owner.uuid)}, format="json")
        self.assertEqual(response.status_code, 404)
        response = self.client.post(f"{self.url_all}{self.collection.uuid}/owner/", {"owner": "nobody"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_only_for_instance_administrators(self):
        self.assertEqual(self.client.get(self.url_all).status_code, 403)
        # Staff opens the Django admin, but gives no rights in the API.
        self.member.is_staff = True
        self.member.save()
        for user in (self.owner, self.member):
            self.assert_code(self.as_user(user).get(self.url_all), 403, "instance_admin_required")
            self.assert_code(self.assign(self.collection, self.member, user), 403, "instance_admin_required")
        self.collection.refresh_from_db()
        self.assertEqual(self.collection.owner, self.owner)

    def test_the_number_of_queries_does_not_grow(self):
        def queries():
            with CaptureQueriesContext(connection) as captured:
                self.as_user(self.admin).get(self.url_all)
            return len(captured)

        before = queries()
        for number in range(4):
            self.make_collection(name=f"More {number}", inventory=self.other_inventory)
        self.assertEqual(queries(), before)

    def test_the_new_owner_allows_requests_offers_and_filters_again(self):
        tag = Tag.objects.create(name="Loud", inventory=self.inventory)
        type(self.collection).objects.filter(pk=self.collection.pk).update(
            requests_enabled=True, show_offers=True, show_manufacturer=True)
        self.collection.public_tags.add(tag)
        self.assertEqual(self.assign(self.collection, self.member).status_code, 200)
        self.collection.refresh_from_db()
        self.assertEqual(
            (self.collection.requests_enabled, self.collection.show_offers, self.collection.show_manufacturer), (False,) * 3)
        self.assertFalse(self.collection.public_tags.exists())

    def test_no_api_key_is_enough(self):
        _, secret = UserAPIKey.objects.create_key(name="admin key", user=self.admin, scope="admin")
        self.client.force_authenticate(user=None)
        response = self.client.get(self.url_all, HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertIn(response.status_code, (401, 403))

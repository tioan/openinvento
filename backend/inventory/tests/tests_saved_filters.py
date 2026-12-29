from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser

from ..models import Inventory, SavedFilter


class SavedFilterTests(TestCase):
    def setUp(self):
        self.inventory = Inventory.objects.create(name="Home")
        self.owner, self.member, self.stranger = (CustomUser.objects.create_user(username=name) for name in ("owner", "member", "stranger"))
        self.inventory.users.add(self.owner, self.member)
        self.client = self.client_of(self.owner)

    def client_of(self, user):
        client = APIClient()
        client.force_login(user)
        return client

    def save(self, name="Expiring", query="field.expiry.days=30&tag=", client=None, status=201, **data):
        response = (client or self.client).post("/api/saved-filters/", {
            "inventory": str(self.inventory.pk), "name": name, "query": query, **data,
        }, format="json")
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def names(self, user):
        response = self.client_of(user).get("/api/saved-filters/", {"inventory": str(self.inventory.pk)})
        self.assertEqual(response.status_code, 200)
        return [saved["name"] for saved in response.data]

    def test_a_filter_is_private_until_it_is_shared(self):
        saved = self.save()
        self.assertEqual((saved["query"], saved["is_own"], saved["is_shared"], saved["owner_name"]), ("field.expiry.days=30&tag=", True, False, "owner"))
        self.assertEqual(self.names(self.owner), ["Expiring"])
        self.assertEqual(self.names(self.member), [])
        self.assertEqual(self.client_of(self.member).get(f"/api/saved-filters/{saved['uuid']}/").status_code, 404)
        response = self.client.patch(f"/api/saved-filters/{saved['uuid']}/", {"is_shared": True}, format="json")
        self.assertEqual((response.status_code, response.data["is_shared"]), (200, True))
        self.assertEqual(self.names(self.member), ["Expiring"])
        self.assertEqual(self.names(self.stranger), [])

    def test_only_the_person_who_created_it_changes_it(self):
        url = f"/api/saved-filters/{self.save(is_shared=True)['uuid']}/"
        member = self.client_of(self.member)
        self.assertFalse(member.get(url).data["is_own"])
        self.assertEqual(member.patch(url, {"name": "Mine"}, format="json").status_code, 403)
        self.assertEqual(member.delete(url).status_code, 403)
        self.assertEqual(self.client_of(self.stranger).delete(url).status_code, 404)
        self.assertEqual(self.client.patch(url, {"name": "Soon", "query": "q=x"}, format="json").data["query"], "q=x")
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_members_can_delete_it_once_that_person_has_left(self):
        url = f"/api/saved-filters/{self.save(is_shared=True)['uuid']}/"
        self.inventory.users.remove(self.owner)
        member = self.client_of(self.member)
        self.assertTrue(member.get(url).data["is_orphaned"])
        self.assertEqual(member.patch(url, {"name": "Mine"}, format="json").status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(member.delete(url).status_code, 204)

    def test_a_name_is_used_once_per_person(self):
        saved = self.save()
        self.assertIn("name", self.save(status=400)["fields"])
        self.save(client=self.client_of(self.member))
        other = self.save("Other")
        self.assertEqual(self.client.patch(f"/api/saved-filters/{other['uuid']}/", {"name": "Expiring"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(f"/api/saved-filters/{saved['uuid']}/", {"name": "Expiring"}, format="json").status_code, 200)

    def test_refuses_other_inventories_and_broken_searches(self):
        foreign = Inventory.objects.create(name="Strangers")
        self.save(inventory=str(foreign.pk), status=400)
        for query in ("", "nothing", "a=1&&b", "x" * 5000):
            with self.subTest(query=query[:10]):
                self.save(query=query, status=400)
        saved = self.save()
        foreign.users.add(self.owner)
        response = self.client.patch(f"/api/saved-filters/{saved['uuid']}/", {"inventory": str(foreign.pk)}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(SavedFilter.objects.count(), 1)

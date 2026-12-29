from rest_framework.test import APIClient

from account_auth.models import (
    CustomUser,
    InventoryRole,
    InventoryRoleSettings,
    Membership,
    Notification,
)
from modules.module_settings import store_values

from .tests_loan_requests import LoanRequestTestCase


class OwnerRoleTests(LoanRequestTestCase):
    """An owner has to be at least Editor. Otherwise they count like one who left."""

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.collection.inventory).update(role=role)

    def public(self):
        self.collection.refresh_from_db()
        return self.visitor.get(f"/api/collections/public/{self.collection.public_token}/").status_code

    def data(self, user):
        return self.as_user(user).get(self.url(self.collection)).json()

    def test_a_demotion_closes_the_public_page_until_the_role_is_back(self):
        self.assertEqual(self.public(), 200)
        for role, status in (
            (InventoryRole.BORROWER, 404), (InventoryRole.VIEWER, 404), (InventoryRole.EDITOR, 200),
        ):
            with self.subTest(role=role.name):
                self.set_role(self.owner, role)
                self.assertEqual(self.public(), status)
                data = self.data(self.member)
                self.assertEqual((data["owner"] is None, data["permissions"]["can_take_over"]), (status == 404,) * 2)

    def test_somebody_else_can_take_it_over(self):
        self.set_role(self.owner, InventoryRole.BORROWER)
        response = self.as_user(self.member).post(self.url(self.collection, "take-over/"), {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["permissions"]["is_owner"])

    def test_nobody_below_editor_becomes_the_owner(self):
        self.set_role(self.member, InventoryRole.BORROWER)
        response = self.as_user(self.owner).post(
            self.url(self.collection, "transfer/"), {"owner": str(self.member.uuid)}, format="json",
        )
        self.assertEqual(response.json()["code"], "collection_owner_not_member")
        admin = CustomUser.objects.create_superuser(username="instance-admin")
        client = APIClient()
        client.force_authenticate(admin)
        response = client.post(
            f"/api/collections/administration/{self.collection.pk}/owner/", {"owner": str(self.member.uuid)}, format="json",
        )
        self.assertEqual(response.json()["code"], "collection_owner_not_member")
        [inventory] = client.get("/api/collections/administration/").json()["inventories"]
        self.assertNotIn(str(self.member.uuid), str(inventory["members"]))

    def test_the_permissions_include_the_role(self):
        self.set_requests(members_decide=True)
        editor = self.data(self.member)["permissions"]
        self.assertEqual((editor["can_edit"], editor["can_decide"]), (True, True))
        self.set_role(self.member, InventoryRole.BORROWER)
        self.assertFalse(any(self.data(self.member)["permissions"].values()))
        listed = self.as_user(self.member).get("/api/collections/").json()
        self.assertFalse(any(value for found in listed for value in found["permissions"].values()))

    def test_with_the_switch_an_editor_still_changes_what_visitors_never_see(self):
        self.set_role(self.owner, InventoryRole.EDITOR)
        InventoryRoleSettings.objects.update_or_create(inventory=self.collection.inventory, defaults={"only_admins_publish": True})
        for changes, status in (
            ({"members_decide": True, "request_retention_days": 7}, 200), ({"period_info": "none"}, 200),
            ({"period_info": "until"}, 403), ({"members_decide": True, "requests_enabled": True}, 403),
        ):
            with self.subTest(changes=changes):
                url = self.url(self.collection, "public/requests/")
                self.assertEqual(self.as_user(self.owner).patch(url, changes, format="json").status_code, status)

    def test_a_new_collection_says_before_whether_it_is_public(self):
        def is_public(user):
            answer = self.as_user(user).get(f"/api/collections/defaults/?inventory={self.collection.inventory.pk}")
            return answer.json()["is_public"]

        self.assertFalse(is_public(self.member))
        store_values("collections", {"public_default": True}, inventory=self.collection.inventory)
        self.set_role(self.member, InventoryRole.EDITOR)
        self.assertTrue(is_public(self.member))
        InventoryRoleSettings.objects.update_or_create(inventory=self.collection.inventory, defaults={"only_admins_publish": True})
        self.assertEqual((is_public(self.member), is_public(self.owner)), (False, True))
        self.assertEqual(self.as_user(self.member).get("/api/collections/defaults/").status_code, 400)

    def test_only_those_who_can_decide_hear_about_a_request(self):
        self.set_requests(members_decide=True)
        self.set_role(self.member, InventoryRole.BORROWER)
        self.assertEqual(self.ask().status_code, 201)
        self.assertFalse(Notification.objects.filter(user=self.member, kind="loan_request").exists())
        self.assertTrue(Notification.objects.filter(user=self.owner, kind="loan_request").exists())

from account_auth.models import CustomUser, InventoryRole, Membership, Notification

from ..models import SalesSettings
from .tests_requests import RequestTestCase


class OwnerRoleTests(RequestTestCase):
    """The owner of the sales page has to be at least Editor, like everybody who offers, sells or decides."""

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def settings_data(self, client=None):
        return (client or self.client).get(f"/api/sales/inventories/{self.inventory.pk}/").json()

    def test_a_demotion_closes_the_page_until_the_role_is_back(self):
        for role, is_public in ((InventoryRole.BORROWER, False), (InventoryRole.EDITOR, True)):
            with self.subTest(role=role.name):
                self.set_role(self.user, role)
                data = self.settings_data()
                self.assertEqual((data["is_public"], data["owner"] is not None), (is_public, is_public))
                self.assertEqual(any(data["permissions"].values()), is_public)

    def test_without_an_owner_the_permissions_still_need_the_role(self):
        self.sales_settings().update(owner=None, public_token=None, is_public=False)
        self.assertTrue(self.settings_data()["permissions"]["can_offer"])
        self.set_role(self.user, InventoryRole.VIEWER)
        self.assertFalse(any(self.settings_data()["permissions"].values()))

    def test_only_those_who_can_decide_hear_about_a_request(self):
        self.configure(members_decide=True)
        editor, viewer = (self.add_member(name) for name in ("editor", "viewer"))
        self.set_role(editor, InventoryRole.EDITOR)
        self.set_role(viewer, InventoryRole.VIEWER)
        self.asked(self.clamp())
        told = Notification.objects.filter(kind="purchase_request").values_list("user__username", flat=True)
        self.assertIn("editor", told)
        self.assertNotIn("viewer", told)

    def sales_settings(self):
        return SalesSettings.objects.filter(inventory=self.inventory)

    def add_member(self, name):
        user = CustomUser.objects.create_user(username=name)
        self.inventory.users.add(user)
        return user

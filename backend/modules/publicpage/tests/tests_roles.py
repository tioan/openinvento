from unittest.mock import patch

from account_auth import roles
from account_auth.models import InventoryRole, Membership, Notification

from ..models import PublicPage
from .tests import PublicPageTestCase


class RoleTests(PublicPageTestCase):
    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def test_only_members_who_may_edit_get_the_messages_of_visitors(self):
        PublicPage.objects.create(entry=self.backpack)
        self.set_role(self.owner, InventoryRole.EDITOR)
        self.set_role(self.member, InventoryRole.BORROWER)
        response = self.client.post("/api/publicpage/scan/HOME1/BAG1/contact/", {"message": "Found it"})
        self.assertEqual(response.status_code, 204)
        self.assertEqual([note.user for note in Notification.objects.filter(kind="publicpage")], [self.owner])

    def test_hiding_something_needs_less_than_showing_it(self):
        """If only Admins make things public, an Editor can still close what is."""
        PublicPage.objects.create(entry=self.backpack, show_photo=True, note="Reward")
        self.set_role(self.member, InventoryRole.EDITOR)
        self.client.force_authenticate(self.member)
        url = f"/api/publicpage/entries/{self.backpack.pk}/"
        now = {"show_name": True, "show_photo": True, "allow_contact": True, "note": "Reward"}
        with patch.dict(roles.SPECIAL_ACTIONS, {"publish": InventoryRole.ADMIN}):
            for change, status in (
                ({}, 200), ({"note": "More"}, 403), ({"show_photo": False}, 200), ({"show_photo": True}, 403),
            ):
                with self.subTest(change=change):
                    self.assertEqual(self.client.put(url, {**now, **change}).status_code, status)
            self.assertEqual(self.client.delete(url).status_code, 204)
            self.assertEqual(self.client.put(url, now).status_code, 403)

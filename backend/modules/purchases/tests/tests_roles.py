from account_auth.models import InventoryRole, Membership
from modules.losses import may_record_losses

from ..models import PurchaseAccess, PurchaseSettings
from .base import PurchasesTestCase


class RoleTests(PurchasesTestCase):
    """The role sets the limit for what the owner of the purchases has chosen."""

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def access(self, user):
        data = self.call(user, "get", self.base).json()
        return [name for name in ("can_see", "can_record", "is_owner", "can_take_over", "can_name_owner") if data[name]]

    def test_whoever_may_not_edit_sees_purchases_at_most(self):
        self.purchase()
        self.set_role(self.recorder, InventoryRole.BORROWER)
        self.assertEqual(self.access(self.recorder), ["can_see"])
        self.assertEqual(self.call(self.recorder, "get", f"{self.base}purchases/").json()["count"], 1)
        self.assertError(self.post_purchase(), 403, "role_insufficient")
        self.set_role(self.recorder, InventoryRole.EDITOR)
        self.assertEqual(self.access(self.recorder), ["can_see", "can_record"])

    def test_who_sees_nothing_does_not_learn_that_a_purchase_exists(self):
        purchase = self.purchase()
        self.set_role(self.member, InventoryRole.VIEWER)
        for method in ("get", "patch", "delete"):
            with self.subTest(method=method):
                self.assertError(self.call(self.member, method, f"purchases/{purchase['uuid']}/", {}), 404, "not_found")

    def test_a_demoted_owner_counts_like_one_who_left(self):
        self.set_role(self.owner, InventoryRole.BORROWER)
        self.assertEqual(self.access(self.owner), [])
        self.assertEqual(self.access(self.viewer), ["can_see"])
        self.assertEqual(self.access(self.recorder), ["can_see", "can_record", "can_take_over"])
        self.assertEqual(self.call(self.recorder, "post", f"{self.base}take-over/").status_code, 200)
        self.assertEqual(PurchaseSettings.objects.get().owner, self.recorder)

    def test_a_demoted_owner_is_one_again_with_the_role(self):
        for role, expected in ((InventoryRole.VIEWER, False), (InventoryRole.EDITOR, True)):
            with self.subTest(role=role.name):
                self.set_role(self.owner, role)
                self.assertEqual("is_owner" in self.access(self.owner), expected)

    def test_an_instance_administrator_names_an_owner_if_nobody_with_the_role_can_take_over(self):
        self.stranger.is_superuser = True
        self.stranger.save()
        transfer = f"{self.base}transfer/"
        chosen = {"user": str(self.member.uuid)}
        self.set_role(self.owner, InventoryRole.VIEWER)
        self.assertError(self.call(self.stranger, "post", transfer, chosen), 404, "not_found")
        self.set_role(self.recorder, InventoryRole.BORROWER)
        self.set_role(self.viewer, InventoryRole.BORROWER)
        self.assertError(
            self.call(self.stranger, "post", transfer, {"user": str(self.viewer.uuid)}), 400, "invalid_parameter",
        )
        self.assertEqual(self.call(self.stranger, "post", transfer, chosen).status_code, 200)
        self.assertEqual(PurchaseSettings.objects.get().owner, self.member)

    def test_only_somebody_who_may_edit_becomes_the_owner(self):
        self.set_role(self.viewer, InventoryRole.BORROWER)
        response = self.call(self.owner, "post", f"{self.base}transfer/", {"user": str(self.viewer.uuid)})
        self.assertError(response, 400, "invalid_parameter")

    def test_only_an_admin_sets_purchases_up(self):
        PurchaseSettings.objects.all().delete()
        self.set_role(self.recorder, InventoryRole.EDITOR)
        self.assertError(self.set_up(self.recorder), 403, "role_insufficient")
        self.assertEqual(self.set_up(self.owner).status_code, 201)

    def test_other_modules_only_record_losses_with_the_role(self):
        self.assertTrue(may_record_losses(self.recorder, self.inventory.pk))
        self.set_role(self.recorder, InventoryRole.BORROWER)
        self.assertFalse(may_record_losses(self.recorder, self.inventory.pk))
        # What the owner has chosen stays for the time after.
        self.assertTrue(PurchaseAccess.objects.get(user=self.recorder).can_record)

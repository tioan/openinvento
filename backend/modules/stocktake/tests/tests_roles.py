from account_auth.models import InventoryRole, Membership, Notification
from modules.module_settings import store_values

from ..models import Stocktake
from ..reminders import send_reminders
from .tests_checks import ChecksTestCase


class RoleTests(ChecksTestCase):
    def setUp(self):
        super().setUp()
        self.set_role(self.ben, InventoryRole.EDITOR)

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def only_admins(self, value=True):
        store_values("stocktake", {"only_admins_start": value}, inventory=self.inventory)

    def test_an_editor_does_everything_but_deleting(self):
        self.start(self.basement, user=self.ben)
        self.act("finish", user=self.ben)
        self.call("delete", f"{self.stocktake}/", user=self.ben, status=403)
        self.call("delete", f"{self.stocktake}/", status=204)

    def test_with_the_switch_only_admins_start_and_finish(self):
        self.start(self.basement, user=self.ben)
        self.only_admins()
        refused = {"code": "role_insufficient", "params": {"role": "editor", "required": "admin"}}
        for answer in (
            self.call("post", data={"inventory": str(self.inventory.pk)}, user=self.ben, status=403),
            self.act("finish", user=self.ben, status=403),
        ):
            self.assertEqual({name: answer.get(name) for name in refused}, refused)
        self.assertIsNone(Stocktake.objects.get().finished_at)
        # Everything in between stays with the Editor.
        self.found(self.screw, user=self.ben)
        self.act("count", {"entry": str(self.screw.pk), "counted": 7}, user=self.ben)
        self.act("missing/lost", {"entries": [str(self.drill.pk)]}, user=self.ben)
        self.act("finish")

    def test_the_switch_counts_at_once_and_only_in_its_inventory(self):
        self.only_admins()
        self.other_inventory.users.add(self.ben, through_defaults={"role": InventoryRole.EDITOR})
        self.start(user=self.ben, inventory=str(self.other_inventory.pk))
        self.only_admins(False)
        self.start(self.basement, user=self.ben)

    def test_only_those_who_may_edit_are_reminded(self):
        self.set_role(self.anna, InventoryRole.BORROWER)
        store_values("stocktake", {"interval": "1"}, inventory=self.inventory)
        type(self.basement).objects.filter(type="area").update(created_at="2025-01-01T00:00Z")
        send_reminders()
        told = Notification.objects.filter(kind="stocktake_due").values_list("user__username", flat=True)
        self.assertEqual(set(told), {"ben"})

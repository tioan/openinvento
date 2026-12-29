"""Two people change something at the same moment: each request only writes what it was sent."""

from django.utils import timezone

from test_support import meanwhile

from ..models import Checklist, ChecklistItem, Kit, Loan, LoanSettings
from .tests_kits import KitTestCase


class SimultaneousEditTests(KitTestCase):
    def patch(self, path, status=200, **data):
        response = self.client.patch(f"/api/loans/{path}/", data, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_new_notes_keep_a_return(self):
        loan = self.lend(self.projector)
        loans = Loan.objects.filter(pk=loan.pk)
        with meanwhile(lambda: loans.update(returned_at=timezone.now(), return_note="Scratched")):
            answer = self.patch(loan.pk, notes="With cable")
        self.assertIsNotNone(answer["returned_at"])
        self.assertEqual((answer["notes"], answer["return_note"]), ("With cable", "Scratched"))
        self.assertIsNotNone(loans.get().returned_at)

    def test_new_items_of_a_kit_keep_its_new_name(self):
        with meanwhile(lambda: Kit.objects.filter(pk=self.kit.pk).update(name="Cinema")):
            answer = self.patch(f"kits/{self.kit.pk}", items=[{"entry": str(self.box.pk), "quantity": 1}])
        self.assertEqual((answer["name"], [item["entry_name"] for item in answer["items"]]), ("Cinema", ["Tent box"]))

    def test_a_deleted_kit_stays_deleted(self):
        with meanwhile(lambda: Kit.objects.filter(pk=self.kit.pk).delete()):
            self.patch(f"kits/{self.kit.pk}", status=404, name="Cinema")
        self.assertFalse(Kit.objects.exists())

    def test_new_items_of_a_checklist_keep_its_switch(self):
        checklist = Checklist.objects.create(kind="return", entry=self.projector)
        ChecklistItem.objects.create(checklist=checklist, text="Clean", position=0)
        with meanwhile(lambda: Checklist.objects.filter(pk=checklist.pk).update(add_general=True)):
            answer = self.patch(f"checklists/{checklist.pk}", items=[{"text": "Dry"}])
        self.assertEqual((answer["add_general"], [item["text"] for item in answer["items"]]), (True, ["Dry"]))

    def test_two_admins_change_the_settings(self):
        path = f"settings/{self.inventory.pk}"
        LoanSettings.objects.filter(inventory=self.inventory).delete()
        # The first time there is no row yet.
        with meanwhile(lambda: LoanSettings.objects.create(inventory=self.inventory, show_names=True)):
            self.assertTrue(self.patch(path, ask_on_return=True)["show_names"])
        with meanwhile(lambda: LoanSettings.objects.update(show_names=False)):
            self.assertFalse(self.patch(path, only_own_returns=True)["show_names"])
        settings = LoanSettings.objects.get(inventory=self.inventory)
        self.assertEqual((settings.show_names, settings.ask_on_return, settings.only_own_returns), (False, True, True))

from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from inventory.models import Inventory, InventoryEntry

from ..models import Kit, KitItem, KitLoan, Loan
from .tests_reservations import ReservationTestCase

URL = "/api/loans/kits/"


class KitTestCase(ReservationTestCase):
    def setUp(self):
        super().setUp()
        self.kit = Kit.objects.create(inventory=self.inventory, name="Film night")
        KitItem.objects.create(kit=self.kit, entry=self.projector)
        KitItem.objects.create(kit=self.kit, entry=self.chairs, quantity=4)

    def payload(self, *items, name="Party", inventory=None):
        return {
            "inventory": str((inventory or self.inventory).pk), "name": name,
            "items": [{"entry": str(entry.pk), "quantity": quantity} for entry, quantity in items],
        }

    def lend_kit(self, client=None, due=3, **extra):
        due_at = None if due is None else self.at(due).isoformat()
        return (client or self.client).post(f"{URL}{self.kit.pk}/lend/", {"due_at": due_at, **extra}, format="json")


class KitTests(KitTestCase):
    def test_create_and_list(self):
        response = self.client.post(URL, self.payload((self.box, 1), (self.chairs, 2)), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual([(item["entry_name"], item["quantity"]) for item in response.data["items"]],
                         [("Chair", 2), ("Tent box", 1)])
        listed = self.client_of(self.other).get(URL, {"inventory": str(self.inventory.pk)}).data
        self.assertEqual([kit["name"] for kit in listed], ["Film night", "Party"])

    def test_change_replaces_the_items(self):
        response = self.client.patch(
            f"{URL}{self.kit.pk}/", {"name": "Cinema", "items": [{"entry": str(self.box.pk), "quantity": 1}]}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["name"], [item["entry_name"] for item in response.data["items"]]), ("Cinema", ["Tent box"]))

    def test_renaming_keeps_the_items(self):
        response = self.client.patch(f"{URL}{self.kit.pk}/", {"name": "Cinema"}, format="json")
        self.assertEqual(len(response.data["items"]), 2)

    def test_invalid_kits(self):
        second = Inventory.objects.create(name="Second")
        second.users.add(self.user)
        drill = InventoryEntry.objects.create(name="Drill", inventory=second, type="article")
        for name, payload in {
            "empty": self.payload(),
            "area": self.payload((self.area, 1)),
            "twice": self.payload((self.chairs, 1), (self.chairs, 2)),
            "quantity": self.payload((self.chairs, 0)),
            "other inventory": self.payload((drill, 1)),
        }.items():
            with self.subTest(name):
                self.assert_error(self.client.post(URL, payload, format="json"), 400, "validation_error")
        move = self.client.patch(f"{URL}{self.kit.pk}/", {"inventory": str(second.pk)}, format="json")
        self.assert_error(move, 400, "validation_error")
        self.assertEqual(Kit.objects.count(), 1)

    def test_outsiders(self):
        client = self.client_of(self.outsider)
        self.assertEqual(client.get(URL).data, [])
        self.assertEqual(client.post(URL, self.payload((self.box, 1)), format="json").status_code, 400)
        for response in (client.delete(f"{URL}{self.kit.pk}/"), self.lend_kit(client),
                         client.patch(f"{URL}{self.kit.pk}/", {"name": "x"}, format="json")):
            self.assertEqual(response.status_code, 404)
        self.assertEqual(APIClient().get(URL).status_code, 401)

    def test_moved_and_deleted_entries_drop_out(self):
        second = Inventory.objects.create(name="Second")
        InventoryEntry.objects.filter(pk=self.projector.pk).update(inventory=second)
        self.assertEqual([item["entry_name"] for item in self.client.get(URL).data[0]["items"]], ["Chair"])
        self.chairs.delete()
        self.assert_error(self.lend_kit(), 409, "kit_empty")


class LendKitTests(KitTestCase):
    def test_lends_every_item(self):
        response = self.lend_kit(notes="Bring back clean")
        self.assertEqual(response.status_code, 201, response.data)
        loans = Loan.objects.order_by("entry__name")
        self.assertEqual([(loan.entry, loan.quantity) for loan in loans], [(self.chairs, 4), (self.projector, 1)])
        self.assertEqual(len({loan.kit_loan_id for loan in loans}), 1)
        for loan in loans:
            self.assertEqual((loan.lent_by, loan.due_at, loan.notes), (self.user, self.at(3), "Bring back clean"))
        self.assertEqual({item["kit_name"] for item in self.client.get("/api/loans/").data}, {"Film night"})

    def test_all_or_nothing(self):
        self.lend(self.projector, due=1, user=self.other)
        response = self.lend_kit()
        self.assert_error(response, 409, "kit_item_not_available")
        self.assertEqual(response.data["params"], {"item": "Projector", "available": 0})
        self.assertEqual(Loan.objects.count(), 1)
        self.assertFalse(KitLoan.objects.exists())

    def test_respects_reservations_and_quantities(self):
        self.make(self.chairs, 2, 4, quantity=7)
        response = self.lend_kit()
        self.assertEqual(response.data["params"], {"item": "Chair", "available": 3})
        self.assertEqual(self.lend_kit(due=1).status_code, 201)

    def test_without_a_due_date_any_later_reservation_counts(self):
        self.make(self.projector, 50, 51)
        self.assert_error(self.lend_kit(due=None), 409, "kit_item_not_available")

    def test_lent_items_block_reservations(self):
        self.lend_kit()
        self.assert_error(self.reserve(self.projector, 3, 4), 409, "entry_not_available")

    def test_partial_return_leaves_the_rest_open(self):
        loans = {item["entry_name"]: item for item in self.lend_kit().data}
        self.client.post(f"/api/loans/{loans['Chair']['id']}/return/")
        missing = [item["entry_name"] for item in self.client.get("/api/loans/").data if item["returned_at"] is None]
        self.assertEqual(missing, ["Projector"])
        self.assert_error(self.lend_kit(), 409, "kit_item_not_available")

    def test_returning_the_rest_keeps_the_earlier_date(self):
        loans = {item["entry_name"]: item for item in self.lend_kit().data}
        earlier = timezone.now() - timedelta(hours=3)
        Loan.objects.filter(pk=loans["Chair"]["id"]).update(returned_at=earlier)
        response = self.client.post(f"/api/loans/kit-loans/{loans['Chair']['kit_loan']}/return/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(all(item["returned_at"] for item in response.data))
        self.assertEqual(Loan.objects.get(pk=loans["Chair"]["id"]).returned_at, earlier)
        self.assertEqual(self.lend_kit().status_code, 201)

    def test_others_cannot_return_the_kit(self):
        self.only_own_returns()
        kit_loan = self.lend_kit().data[0]["kit_loan"]
        for user in (self.other, self.outsider):
            self.assertEqual(self.client_of(user).post(f"/api/loans/kit-loans/{kit_loan}/return/").status_code, 404)
        self.assertEqual(Loan.objects.filter(returned_at__isnull=True).count(), 2)

    def test_changing_or_deleting_the_kit_keeps_its_loans(self):
        self.lend_kit()
        self.client.patch(f"{URL}{self.kit.pk}/", {"name": "Cinema"}, format="json")
        self.assertEqual(self.client.delete(f"{URL}{self.kit.pk}/").status_code, 204)
        loans = self.client.get("/api/loans/").data
        self.assertEqual([item["kit_name"] for item in loans], ["Film night", "Film night"])

    def test_single_loans_have_no_kit(self):
        self.lend(self.projector)
        loan = self.client.get("/api/loans/").data[0]
        self.assertEqual((loan["kit_loan"], loan["kit_name"]), (None, None))

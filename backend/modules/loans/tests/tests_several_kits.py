from inventory.models import InventoryEntry

from ..models import Kit, KitItem, KitLoan, Loan, Reservation
from .simultaneous import run_simultaneously
from .tests_kits import KitTestCase
from .tests_several import LEND, RESERVE, RETURN, lines


class SeveralKitsTestCase(KitTestCase):
    """The kit of KitTestCase has the projector and 4 of the 10 chairs."""

    def setUp(self):
        super().setUp()
        self.tent = Kit.objects.create(inventory=self.inventory, name="Camping")
        KitItem.objects.create(kit=self.tent, entry=self.box)
        KitItem.objects.create(kit=self.tent, entry=self.chairs, quantity=2)

    def lend_several(self, *items, kits=(), due=3, client=None):
        return (client or self.client).post(LEND, {
            "items": lines(*items), "kits": [kit.pk for kit in kits], "due_at": self.at(due).isoformat(),
        }, format="json")

    def reserve_several(self, *items, kits=(), start=0, end=3):
        return self.client.post(RESERVE, {
            "items": lines(*items), "kits": [kit.pk for kit in kits], "notes": "Party",
            "starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat(),
        }, format="json")

    def assert_missing_parts(self, response, items=(), kits=()):
        self.assert_error(response, 409, "entries_not_available")
        params = response.data["params"]
        self.assertEqual([(item["index"], item["name"], item["available"]) for item in params["items"]], list(items))
        self.assertEqual(
            [(item["index"], item["name"], item["item"], item["available"]) for item in params["kits"]], list(kits),
        )


class LendSeveralKitsTests(SeveralKitsTestCase):
    def test_items_and_kits_in_one_step(self):
        response = self.lend_several((self.chairs, 3), kits=[self.kit, self.tent])

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            [(item["entry_name"], item["quantity"], item["kit_name"]) for item in response.data],
            [("Chair", 3, None), ("Chair", 4, "Film night"), ("Projector", 1, "Film night"),
             ("Chair", 2, "Camping"), ("Tent box", 1, "Camping")],
        )
        self.assertEqual(KitLoan.objects.count(), 2)
        self.assertEqual(len({loan.lent_at for loan in Loan.objects.all()}), 1)

    def test_an_article_alone_and_in_kits_counts_together(self):
        response = self.lend_several((self.chairs, 5), kits=[self.kit, self.tent])
        self.assert_missing_parts(response, kits=[(1, "Camping", "Chair", 1)])
        self.assertFalse(Loan.objects.exists())
        self.assertFalse(KitLoan.objects.exists())

    def test_a_missing_kit_takes_nothing_from_the_next_one(self):
        self.lend(self.projector)
        response = self.lend_several((self.chairs, 5), (self.projector, 1), kits=[self.kit, self.tent])
        # Without the first kit there are enough chairs for the second one.
        self.assert_missing_parts(response, items=[(1, "Projector", 0)], kits=[(0, "Film night", "Projector", 0)])
        self.assertEqual(self.lend_several((self.chairs, 5), kits=[self.tent]).status_code, 201)

    def test_every_missing_part_of_a_kit_is_named(self):
        self.lend(self.projector)
        self.lend(self.chairs, quantity=8)
        self.assert_missing_parts(
            self.lend_several(kits=[self.kit]),
            kits=[(0, "Film night", "Chair", 2), (0, "Film night", "Projector", 0)],
        )

    def test_invalid_requests(self):
        empty = Kit.objects.create(inventory=self.inventory, name="Empty")
        self.assert_error(self.lend_several((self.box, 1), kits=[empty]), 409, "kit_empty")
        for name, response in {
            "nothing": self.lend_several(),
            "too many": self.lend_several(*[(self.chairs, 1)] * 19, kits=[self.kit, self.tent]),
            "foreign kit": self.lend_several(kits=[self.kit], client=self.client_of(self.outsider)),
        }.items():
            with self.subTest(name):
                self.assert_error(response, 400, "validation_error")
        self.assertFalse(Loan.objects.exists())

    def test_returns_kits_and_items_together(self):
        self.lend_several((self.chairs, 1), kits=[self.kit])
        ids = list(Loan.objects.values_list("pk", flat=True))
        self.assertEqual(self.client.post(RETURN, {"loans": ids}, format="json").status_code, 200)
        self.assertFalse(Loan.objects.filter(returned_at__isnull=True).exists())

    def test_only_one_of_two_steps_gets_the_shared_article(self):
        client, other = self.client, self.client_of(self.other)
        responses, loans = run_simultaneously(
            lambda: self.lend_several((self.chairs, 5), kits=[self.kit], client=client),
            lambda: self.lend_several((self.chairs, 1), kits=[self.tent], client=other),
            afterwards=lambda: (Loan.objects.count(), KitLoan.objects.count()),
        )
        self.assertEqual(sorted(getattr(response, "status_code", 0) for response in responses), [201, 409])
        self.assertEqual(loans, (3, 1))


class ReserveKitsTests(SeveralKitsTestCase):
    def test_a_reserved_kit_becomes_a_lent_kit(self):
        response = self.reserve_several((self.box, 1), kits=[self.kit])
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual([item["kit_name"] for item in response.data], [None, "Film night", "Film night"])
        kit_loan = response.data[1]["kit_loan"]
        self.assertEqual(response.data[2]["kit_loan"], kit_loan)
        self.assertEqual([item["kit_name"] for item in self.client.get("/api/loans/reservations/").data],
                         [None, "Film night", "Film night"])

        ids = [item["id"] for item in response.data]
        lent = self.client.post("/api/loans/reservations/lend/", {"reservations": ids}, format="json")

        self.assertEqual(lent.status_code, 201, lent.data)
        self.assertEqual([item["kit_loan"] for item in lent.data], [None, kit_loan, kit_loan])
        returned = self.client.post(f"/api/loans/kit-loans/{kit_loan}/return/")
        self.assertEqual(len(returned.data), 2)

    def test_later_changes_of_the_kit_do_not_matter(self):
        self.reserve_several(kits=[self.kit])
        self.kit.items.all().delete()
        self.kit.delete()
        self.assertEqual({item["kit_name"] for item in self.client.get("/api/loans/reservations/").data}, {"Film night"})

    def test_names_the_missing_part_and_reserves_nothing(self):
        self.make(self.chairs, 2, 2, quantity=9)
        self.assert_missing_parts(self.reserve_several(kits=[self.kit]), kits=[(0, "Film night", "Chair", 1)])
        self.assertEqual(Reservation.objects.count(), 1)
        self.assertFalse(KitLoan.objects.exists())

    def test_the_number_of_queries_of_the_list_does_not_grow(self):
        # One of the queries asks which time zones the inventories have (inventory/days.py), one where the entries
        # are (inventory/places.py).
        self.reserve_several(kits=[self.kit])
        with self.assertNumQueries(6):
            self.client.get("/api/loans/reservations/")
        InventoryEntry.objects.filter(pk=self.chairs.pk).update(quantity=50)
        self.reserve_several(kits=[self.tent])
        with self.assertNumQueries(6):
            self.client.get("/api/loans/reservations/")

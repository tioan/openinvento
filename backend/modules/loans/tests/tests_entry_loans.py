from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings

from ..models import KitLoan, Loan, LoanSettings
from .tests_reservations import ReservationTestCase


class EntryLoansTests(ReservationTestCase):
    def get(self, entry, client=None):
        return (client or self.client).get(f"/api/loans/entries/{entry.pk}/")

    def test_shows_what_is_out_and_what_is_free(self):
        own = self.lend(self.chairs, due=3, quantity=2)
        Loan.objects.filter(pk=own.pk).update(notes="Stage")
        self.lend(self.chairs, quantity=3, user=self.other)
        # Neither returned loans nor those of other entries.
        Loan.objects.filter(pk=self.lend(self.chairs, quantity=4).pk).update(returned_at=self.at(0))
        self.lend(self.projector)

        response = self.get(self.chairs)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["free"], 5)
        loans = {loan["quantity"]: loan for loan in response.data["loans"]}
        self.assertEqual(loans.keys(), {2, 3})
        self.assertEqual((loans[2]["id"], loans[2]["notes"], loans[2]["is_own"], loans[2]["can_change"]), (own.pk, "Stage", True, True))
        self.assertIsNone(loans[2]["kit_name"])

    def test_hides_what_belongs_to_other_members(self):
        self.only_own_returns()
        loan = self.lend(self.projector, due=2, user=self.other)
        Loan.objects.filter(pk=loan.pk).update(notes="Secret")
        shown = self.get(self.projector).data["loans"][0]
        self.assertEqual((shown["notes"], shown["is_own"], shown["can_change"], shown["lent_by_name"]), ("", False, False, None))
        LoanSettings.objects.update(show_names=True)
        shown = self.get(self.projector).data["loans"][0]
        self.assertEqual((shown["notes"], shown["lent_by_name"]), ("", "Otto"))

    def test_loans_of_someone_who_left_can_be_returned(self):
        self.lend(self.projector, user=self.outsider)
        loan = self.get(self.projector).data["loans"][0]
        self.assertEqual((loan["is_own"], loan["can_change"]), (False, True))
        self.assertEqual(self.client.post(f"/api/loans/{loan['id']}/return/").status_code, 200)

    def test_names_the_kit(self):
        loan = self.lend(self.projector)
        Loan.objects.filter(pk=loan.pk).update(kit_loan=KitLoan.objects.create(name="Film night"))
        self.assertEqual(self.get(self.projector).data["loans"][0]["kit_name"], "Film night")

    def test_shows_the_reservations_from_today_on(self):
        self.only_own_returns()
        self.make(self.chairs, -9, -5)
        self.make(self.chairs, 0, 2, quantity=4, notes="Mine")
        self.make(self.chairs, 5, 6, user=self.other, notes="Secret")
        data = self.get(self.chairs).data
        # A reservation that runs today takes its pieces.
        self.assertEqual(data["free"], 6)
        self.assertEqual(
            [(item["quantity"], item["notes"], item["can_change"]) for item in data["reservations"]],
            [(4, "Mine", True), (1, "", False)],
        )

    def test_a_box_is_one_piece(self):
        self.assertEqual(self.get(self.box).data["free"], 1)
        self.lend(self.box)
        self.assertEqual(self.get(self.box).data["free"], 0)

    def test_only_for_members_and_what_can_be_lent(self):
        self.assertEqual(self.get(self.projector, self.client_of(self.outsider)).status_code, 404)
        self.assertEqual(self.get(self.area).status_code, 404)
        self.assertEqual(self.get(self.projector, APIClient()).status_code, 401)

    def test_not_without_the_module(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.assertEqual(self.get(self.projector).status_code, 404)

    def test_the_number_of_queries_does_not_grow(self):
        LoanSettings.objects.create(inventory=self.inventory, show_names=True)

        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.get(self.chairs).status_code, 200)
            return len(queries)

        self.lend(self.chairs, user=self.other)
        self.make(self.chairs, 1, 2, user=self.other)
        before = count()
        for _ in range(3):
            self.lend(self.chairs, user=self.other)
            self.make(self.chairs, 1, 2, user=self.other)
        self.assertEqual(count(), before)


class OnlyFreeTests(ReservationTestCase):
    def lend_free(self, entry, due=None, quantity=1, **extra):
        return self.client.post("/api/loans/", {
            "entry": str(entry.pk), "quantity": quantity, "due_at": None if due is None else self.at(due).isoformat(),
            "only_free": True, **extra,
        }, format="json")

    def test_refuses_what_other_loans_take(self):
        self.assertEqual(self.lend_free(self.projector).status_code, 201)
        response = self.lend_free(self.projector, due=1)
        self.assert_error(response, 409, "entry_not_available")
        self.assertEqual(response.data["params"], {"available": 0})
        self.assertEqual(Loan.objects.count(), 1)
        # Without it, this is possible as before.
        self.assertEqual(self.post_loan(self.projector).status_code, 201)

    def test_names_how_many_are_free(self):
        self.lend(self.chairs, quantity=8, user=self.other)
        response = self.lend_free(self.chairs, quantity=3)
        self.assert_error(response, 409, "entry_not_available")
        self.assertEqual(response.data["params"], {"available": 2})
        self.assertEqual(self.lend_free(self.chairs, quantity=2).status_code, 201)

    def test_names_the_day_of_a_reservation(self):
        self.make(self.projector, 3, 5, user=self.other)
        response = self.lend_free(self.projector, due=4)
        self.assert_error(response, 409, "entry_reserved")
        self.assertEqual(response.data["params"], {"from": self.day(3).isoformat()})
        self.assertEqual(self.lend_free(self.projector, due=2).status_code, 201)

    def test_a_due_date_in_the_past_still_takes_today(self):
        self.lend(self.projector, due=2)
        self.assert_error(self.lend_free(self.projector, due=-3), 409, "entry_not_available")

    def test_has_to_be_a_yes_or_no(self):
        self.assert_error(self.lend_free(self.projector, only_free="maybe"), 400, "validation_error")
        self.assertFalse(Loan.objects.exists())

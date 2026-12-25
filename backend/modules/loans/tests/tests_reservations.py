from datetime import UTC, datetime, time, timedelta

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory.models import Inventory, InventoryEntry
from test_support import CREDENTIAL

from ..models import Loan, LoanSettings, Reservation

URL = "/api/loans/reservations/"


class ReservationTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["loans"]
        settings.save()
        cls.user = CustomUser.objects.create_user(username="reserver", name="Rea", password=CREDENTIAL)
        cls.other = CustomUser.objects.create_user(username="other", name="Otto", password=CREDENTIAL)
        cls.outsider = CustomUser.objects.create_user(username="outsider", password=CREDENTIAL)
        cls.inventory = Inventory.objects.create(name="Club")
        cls.inventory.users.add(cls.user, cls.other)
        cls.area = InventoryEntry.objects.create(name="Storage", inventory=cls.inventory, type="area")
        cls.projector = InventoryEntry.objects.create(name="Projector", inventory=cls.inventory, type="article")
        cls.chairs = InventoryEntry.objects.create(name="Chair", inventory=cls.inventory, type="article", quantity=10)
        cls.box = InventoryEntry.objects.create(name="Tent box", inventory=cls.inventory, parent=cls.area, type="box", quantity=5)
        cls.today = timezone.localdate()

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def only_own_returns(self):
        """Nobody gives back or cancels for others, unless the person has left."""
        LoanSettings.objects.update_or_create(inventory=self.inventory, defaults={"only_own_returns": True})

    def day(self, offset):
        return self.today + timedelta(days=offset)

    def at(self, offset):
        return datetime.combine(self.day(offset), time.min, tzinfo=UTC)

    def reserve(self, entry, start, end, quantity=1, client=None, **extra):
        return (client or self.client).post(URL, {
            "entry": str(entry.pk), "starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat(),
            "quantity": quantity, **extra,
        }, format="json")

    def make(self, entry, start, end, quantity=1, user=None, **extra):
        return Reservation.objects.create(
            entry=entry, reserved_by=user or self.user, starts_on=self.day(start), ends_on=self.day(end),
            quantity=quantity, **extra,
        )

    def lend(self, entry, due=None, quantity=1, days_ago=0, user=None):
        return Loan.objects.create(
            entry=entry, lent_by=user or self.user, quantity=quantity, lent_at=timezone.now() - timedelta(days=days_ago),
            due_at=None if due is None else self.at(due),
        )

    def post_loan(self, entry, due=None, quantity=1):
        return self.client.post("/api/loans/", {
            "entry": str(entry.pk), "quantity": quantity, "due_at": None if due is None else self.at(due).isoformat(),
        }, format="json")

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.data)
        self.assertEqual(response.data["code"], code)

    def client_of(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client


class ReserveTests(ReservationTestCase):
    def test_reserves_an_entry(self):
        response = self.reserve(self.projector, 3, 5, notes="Film night")
        self.assertEqual(response.status_code, 201, response.data)
        reservation = Reservation.objects.get()
        self.assertEqual(reservation.reserved_by, self.user)
        self.assertEqual((reservation.starts_on, reservation.ends_on), (self.day(3), self.day(5)))
        self.assertEqual(response.data["notes"], "Film night")
        self.assertTrue(response.data["is_own"])

    def test_refuses_every_kind_of_overlap(self):
        self.make(self.projector, 5, 8)
        for start, end in ((5, 8), (6, 7), (3, 5), (8, 9), (1, 20)):
            with self.subTest(start=start, end=end):
                response = self.reserve(self.projector, start, end)
                self.assert_error(response, 409, "entry_not_available")
                self.assertEqual(response.data["params"], {"available": 0})
        self.assertEqual(Reservation.objects.count(), 1)

    def test_accepts_the_days_right_before_and_after(self):
        self.make(self.projector, 5, 8)
        self.assertEqual(self.reserve(self.projector, 3, 4).status_code, 201)
        self.assertEqual(self.reserve(self.projector, 9, 9).status_code, 201)

    def test_counts_the_quantity_of_an_article(self):
        self.make(self.chairs, 2, 4, quantity=6)
        self.assertEqual(self.reserve(self.chairs, 3, 5, quantity=4).status_code, 201)
        response = self.reserve(self.chairs, 4, 4, quantity=1)
        self.assert_error(response, 409, "entry_not_available")

    def test_reservations_that_do_not_meet_each_other_do_not_add_up(self):
        self.make(self.chairs, 1, 2, quantity=6)
        self.make(self.chairs, 5, 6, quantity=6)
        response = self.reserve(self.chairs, 1, 6, quantity=5)
        self.assertEqual(response.data["params"], {"available": 4})
        self.assertEqual(self.reserve(self.chairs, 1, 6, quantity=4).status_code, 201)

    def test_a_box_is_one_piece_whatever_its_quantity(self):
        self.make(self.box, 1, 2)
        self.assert_error(self.reserve(self.box, 2, 3), 409, "entry_not_available")

    def test_more_pieces_than_there_are(self):
        response = self.reserve(self.chairs, 1, 2, quantity=11)
        self.assertEqual(response.data["params"], {"available": 10})

    def test_cancelled_reservations_free_the_entry(self):
        self.make(self.projector, 1, 3, cancelled_at=timezone.now())
        self.assertEqual(self.reserve(self.projector, 1, 3).status_code, 201)

    def test_open_loan_blocks_until_its_due_date(self):
        self.lend(self.projector, due=4)
        self.assert_error(self.reserve(self.projector, 4, 6), 409, "entry_not_available")
        self.assertEqual(self.reserve(self.projector, 5, 6).status_code, 201)

    def test_loan_without_a_due_date_blocks_every_day(self):
        self.lend(self.projector)
        self.assert_error(self.reserve(self.projector, 300, 301), 409, "entry_not_available")

    def test_overdue_loan_blocks_only_today(self):
        self.lend(self.projector, due=-2, days_ago=5)
        self.assert_error(self.reserve(self.projector, 0, 1), 409, "entry_not_available")
        self.assertEqual(self.reserve(self.projector, 1, 2).status_code, 201)

    def test_returned_loan_does_not_block(self):
        loan = self.lend(self.projector)
        self.client.post(f"/api/loans/{loan.pk}/return/")
        self.assertEqual(self.reserve(self.projector, 0, 1).status_code, 201)

    def test_invalid_requests(self):
        for name, response in {
            "ends before start": self.reserve(self.projector, 5, 4),
            "past": self.reserve(self.projector, -3, 4),
            "area": self.reserve(self.area, 1, 2),
            "quantity": self.reserve(self.projector, 1, 2, quantity=0),
            "no dates": self.client.post(URL, {"entry": str(self.projector.pk)}, format="json"),
        }.items():
            with self.subTest(name):
                self.assert_error(response, 400, "validation_error")
        self.assertFalse(Reservation.objects.exists())

    def test_model_rejects_areas(self):
        with self.assertRaises(ValidationError):
            self.make(self.area, 1, 2)

    def test_takes_the_write_lock_before_it_reads(self):
        """Otherwise two requests could both see a free entry and both reserve it."""
        for name, request in {
            "reserve": lambda: self.reserve(self.projector, 1, 2),
            "loan": lambda: self.post_loan(self.chairs, due=1),
        }.items():
            with self.subTest(name), CaptureQueriesContext(connection) as queries:
                self.assertEqual(request().status_code, 201)
            statements = [query["sql"] for query in queries]
            lock = next(i for i, sql in enumerate(statements) if sql.startswith('UPDATE "inventory_inventoryentry"'))
            reads = [i for i, sql in enumerate(statements) if 'FROM "loans_' in sql and "loansettings" not in sql]
            self.assertTrue(reads)
            self.assertLess(lock, min(reads))


class LoanConflictTests(ReservationTestCase):
    def test_loan_that_would_run_into_a_reservation_is_refused(self):
        self.make(self.projector, 5, 8, user=self.other)
        for due in (5, 30, None):
            with self.subTest(due=due):
                response = self.post_loan(self.projector, due=due)
                self.assert_error(response, 409, "entry_reserved")
                self.assertEqual(response.data["params"], {"from": self.day(5).isoformat()})
        self.assertEqual(self.post_loan(self.projector, due=4).status_code, 201)

    def test_loan_of_the_pieces_that_are_left(self):
        self.make(self.chairs, 5, 8, quantity=6)
        self.assert_error(self.post_loan(self.chairs, quantity=5), 409, "entry_reserved")
        self.assertEqual(self.post_loan(self.chairs, quantity=4).status_code, 201)

    def test_loans_that_only_meet_other_loans_stay_possible(self):
        self.lend(self.projector)
        self.assertEqual(self.post_loan(self.projector, quantity=2).status_code, 201)

    def test_extending_a_loan_into_a_reservation_is_refused(self):
        loan = self.lend(self.projector, due=2)
        self.make(self.projector, 5, 8)
        url = f"/api/loans/{loan.pk}/"
        self.assert_error(self.client.patch(url, {"due_at": None}, format="json"), 409, "entry_reserved")
        self.assertEqual(self.client.patch(url, {"due_at": self.at(4).isoformat()}, format="json").status_code, 200)

    def test_notes_of_a_loan_can_change_next_to_a_reservation(self):
        loan = self.lend(self.projector, due=-1, days_ago=4)
        self.make(self.projector, 0, 8)
        response = self.client.patch(f"/api/loans/{loan.pk}/", {"notes": "Call them"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)


class LendReservationTests(ReservationTestCase):
    def post(self, reservation, action, client=None):
        return (client or self.client).post(f"{URL}{reservation.pk}/{action}/")

    def test_due_reservation_becomes_a_loan(self):
        reservation = self.make(self.chairs, 0, 3, quantity=4, notes="Party")
        response = self.post(reservation, "lend")
        self.assertEqual(response.status_code, 201, response.data)
        loan = Loan.objects.get()
        self.assertEqual((loan.entry, loan.quantity, loan.notes, loan.lent_by), (self.chairs, 4, "Party", self.user))
        self.assertEqual(loan.due_at, self.at(3))
        reservation.refresh_from_db()
        self.assertEqual(reservation.loan, loan)
        self.assertEqual(self.client.get(URL).data, [])

    def test_the_new_loan_takes_the_place_of_the_reservation(self):
        reservation = self.make(self.projector, 0, 3)
        self.post(reservation, "lend")
        self.assert_error(self.reserve(self.projector, 3, 4), 409, "entry_not_available")
        self.assertEqual(self.reserve(self.projector, 4, 5).status_code, 201)

    def test_second_tap_does_not_lend_twice(self):
        reservation = self.make(self.projector, 0, 3)
        self.post(reservation, "lend")
        self.assert_error(self.post(reservation, "lend"), 409, "reservation_closed")
        self.assertEqual(Loan.objects.count(), 1)

    def test_not_before_it_starts(self):
        self.assert_error(self.post(self.make(self.projector, 2, 3), "lend"), 409, "reservation_not_due")

    def test_not_when_it_is_over_or_cancelled(self):
        over = self.make(self.projector, -5, -2)
        cancelled = self.make(self.projector, 0, 2, cancelled_at=timezone.now())
        for reservation in (over, cancelled):
            self.assert_error(self.post(reservation, "lend"), 409, "reservation_closed")

    def test_not_while_the_entry_is_still_out(self):
        self.lend(self.projector, due=-1, days_ago=5)
        self.assert_error(self.post(self.make(self.projector, 0, 3), "lend"), 409, "entry_not_available")

    def test_cancel(self):
        reservation = self.make(self.projector, 1, 3)
        self.assertEqual(self.post(reservation, "cancel").status_code, 204)
        self.assertEqual(self.client.get(URL).data, [])
        self.assert_error(self.post(reservation, "cancel"), 409, "reservation_closed")

    def test_deleting_the_loan_does_not_reopen_the_reservation(self):
        reservation = self.make(self.projector, 0, 3)
        loan = self.post(reservation, "lend").data["id"]
        self.client.delete(f"/api/loans/{loan}/")
        self.assertEqual(self.client.get(URL).data, [])


class ReservationAccessTests(ReservationTestCase):
    def test_other_members_see_days_but_no_name_and_no_notes(self):
        self.make(self.projector, 1, 3, notes="Secret party")
        self.only_own_returns()
        item = self.client_of(self.other).get(URL).data[0]
        self.assertEqual(item["entry_name"], "Projector")
        self.assertIsNone(item["reserved_by_name"])
        self.assertEqual(item["notes"], "")
        self.assertFalse(item["is_own"])
        self.assertFalse(item["can_change"])
        self.assertNotIn("Rea", str(item))

    def test_name_is_shown_when_the_inventory_allows_it(self):
        self.make(self.projector, 1, 3, notes="Secret party")
        LoanSettings.objects.create(inventory=self.inventory, show_names=True)
        item = self.client_of(self.other).get(URL).data[0]
        self.assertEqual(item["reserved_by_name"], "Rea")
        self.assertEqual(item["notes"], "")

    def test_setting_of_one_inventory_does_not_show_names_in_another(self):
        second = Inventory.objects.create(name="Second")
        second.users.add(self.user, self.other)
        LoanSettings.objects.create(inventory=second, show_names=True)
        self.make(self.projector, 1, 3)
        self.assertIsNone(self.client_of(self.other).get(URL).data[0]["reserved_by_name"])

    def test_other_members_cannot_cancel_or_lend(self):
        self.only_own_returns()
        reservation = self.make(self.projector, 0, 3)
        for action in ("cancel", "lend"):
            response = self.client_of(self.other).post(f"{URL}{reservation.pk}/{action}/")
            self.assert_error(response, 403, "forbidden")
        self.assertTrue(Reservation.objects.open().exists())

    def test_members_can_cancel_what_someone_left_behind(self):
        left = self.make(self.projector, 1, 3, notes="Private")
        self.inventory.users.remove(self.user)
        deleted = self.make(self.chairs, 1, 3, user=self.outsider)
        self.outsider.delete()
        client = self.client_of(self.other)
        for item in client.get(URL).data:
            self.assertTrue(item["can_change"])
            self.assertEqual(item["notes"], "")
        for reservation in (left, deleted):
            self.assertEqual(client.post(f"{URL}{reservation.pk}/cancel/").status_code, 204)

    def test_outsiders_see_and_change_nothing(self):
        reservation = self.make(self.projector, 0, 3)
        client = self.client_of(self.outsider)
        self.assertEqual(client.get(URL).data, [])
        self.assertEqual(client.post(f"{URL}{reservation.pk}/cancel/").status_code, 404)
        self.assertEqual(client.post(f"{URL}{reservation.pk}/lend/").status_code, 404)
        self.assert_error(self.reserve(self.projector, 5, 6, client=client), 400, "validation_error")

    def test_list_of_one_inventory(self):
        second = Inventory.objects.create(name="Second")
        second.users.add(self.user)
        drill = InventoryEntry.objects.create(name="Drill", inventory=second, type="article")
        self.make(self.projector, 1, 3)
        self.make(drill, 1, 3)
        listed = self.client.get(URL, {"inventory": str(second.pk)}).data
        self.assertEqual([item["entry_name"] for item in listed], ["Drill"])
        self.assertEqual(len(self.client.get(URL).data), 2)

    def test_list_leaves_out_what_is_over(self):
        self.make(self.projector, -5, -2)
        self.make(self.projector, -1, 0)
        self.assertEqual(len(self.client.get(URL).data), 1)

    def test_api_key(self):
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertEqual(self.reserve(self.projector, 1, 2, client=client).status_code, 201)
        self.assertEqual(len(client.get(URL).data), 1)

    def test_login_required(self):
        for url in (URL, f"/api/loans/settings/{self.inventory.pk}/"):
            self.assertEqual(APIClient().get(url).status_code, 401)


class LoanSettingsTests(ReservationTestCase):
    def setUp(self):
        super().setUp()
        self.url = f"/api/loans/settings/{self.inventory.pk}/"

    def test_names_are_hidden_by_default(self):
        self.assertIs(self.client.get(self.url).data["show_names"], False)
        self.assertFalse(LoanSettings.objects.exists())

    def test_change(self):
        response = self.client.patch(self.url, {"show_names": True}, format="json")
        self.assertIs(response.data["show_names"], True)
        self.assertIs(self.client_of(self.other).get(self.url).data["show_names"], True)
        self.client.patch(self.url, {"show_names": False}, format="json")
        self.assertFalse(LoanSettings.objects.get().show_names)

    def test_not_for_outsiders(self):
        client = self.client_of(self.outsider)
        self.assertEqual(client.get(self.url).status_code, 404)
        self.assertEqual(client.patch(self.url, {"show_names": True}, format="json").status_code, 404)

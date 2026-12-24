from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from ..availability import Line, unavailable_lines
from ..models import Loan, Reservation
from .simultaneous import run_simultaneously
from .tests_reservations import ReservationTestCase

LEND = "/api/loans/lend/"
RETURN = "/api/loans/return/"
RESERVE = "/api/loans/reservations/reserve/"


def lines(*items):
    return [{"entry": str(entry.pk), "quantity": quantity} for entry, quantity in items]


class SeveralTestCase(ReservationTestCase):
    def lend_several(self, *items, due=None, client=None, **extra):
        return (client or self.client).post(LEND, {
            "items": lines(*items), "due_at": None if due is None else self.at(due).isoformat(), **extra,
        }, format="json")

    def assert_missing(self, response, *expected):
        """The answer names exactly these lines, as (index, name, free pieces)."""
        self.assert_error(response, 409, "entries_not_available")
        self.assertEqual(
            [(item["index"], item["name"], item["available"]) for item in response.data["params"]["items"]], list(expected),
        )


class LendSeveralTests(SeveralTestCase):
    def test_lends_all_with_the_same_due_date_and_notes(self):
        response = self.lend_several((self.projector, 1), (self.chairs, 4), (self.box, 1), due=3, notes="Max")

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual([item["entry_name"] for item in response.data], ["Projector", "Chair", "Tent box"])
        loans = Loan.objects.all()
        self.assertEqual({(loan.entry, loan.quantity) for loan in loans}, {(self.projector, 1), (self.chairs, 4), (self.box, 1)})
        self.assertEqual({(loan.lent_by, loan.due_at, loan.notes) for loan in loans}, {(self.user, self.at(3), "Max")})
        self.assertEqual(len({loan.lent_at for loan in loans}), 1)

    def test_names_every_missing_entry_and_lends_nothing(self):
        self.lend(self.projector)
        self.make(self.chairs, 2, 4, quantity=7)

        response = self.lend_several((self.projector, 1), (self.box, 1), (self.chairs, 5), due=3)

        self.assert_missing(response, (0, "Projector", 0), (2, "Chair", 3))
        self.assertEqual(Loan.objects.count(), 1)
        # The rest can be lent out without them.
        self.assertEqual(self.lend_several((self.box, 1), due=3).status_code, 201)

    def test_lines_of_one_article_count_together(self):
        self.assert_missing(self.lend_several((self.chairs, 6), (self.chairs, 5), (self.chairs, 4)), (1, "Chair", 4))
        self.assertEqual(self.lend_several((self.chairs, 6), (self.chairs, 4)).status_code, 201)

    def test_an_overdue_date_still_takes_today(self):
        self.make(self.projector, 0, 2)
        self.assert_missing(self.lend_several((self.projector, 1), due=-3), (0, "Projector", 0))

    def test_invalid_requests(self):
        for name, response in {
            "no items": self.lend_several(),
            "area": self.lend_several((self.projector, 1), (self.area, 1)),
            "quantity": self.lend_several((self.projector, 0)),
            "too many": self.lend_several(*[(self.chairs, 1)] * 21),
        }.items():
            with self.subTest(name):
                self.assert_error(response, 400, "validation_error")
        self.assertFalse(Loan.objects.exists())

    def test_not_for_entries_of_others(self):
        response = self.lend_several((self.projector, 1), client=self.client_of(self.outsider))
        self.assert_error(response, 400, "validation_error")
        self.assertEqual(APIClient().post(LEND, {}, format="json").status_code, 401)

    def test_takes_the_write_lock_before_it_reads(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.lend_several((self.projector, 1), (self.chairs, 1)).status_code, 201)
        statements = [query["sql"] for query in queries]
        lock = next(i for i, sql in enumerate(statements) if sql.startswith('UPDATE "inventory_inventoryentry"'))
        self.assertLess(lock, min(i for i, sql in enumerate(statements) if 'FROM "loans_' in sql))


class ReserveSeveralTests(SeveralTestCase):
    def reserve_several(self, *items, start=1, end=3, **extra):
        return self.client.post(RESERVE, {
            "items": lines(*items), "starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat(), **extra,
        }, format="json")

    def test_reserves_all_for_the_same_days(self):
        response = self.reserve_several((self.projector, 1), (self.chairs, 4), notes="Party")

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual([item["entry_name"] for item in response.data], ["Projector", "Chair"])
        self.assertTrue(all(item["is_own"] for item in response.data))
        for reservation in Reservation.objects.all():
            self.assertEqual((reservation.starts_on, reservation.ends_on), (self.day(1), self.day(3)))
            self.assertEqual((reservation.reserved_by, reservation.notes), (self.user, "Party"))
        self.assertEqual(Reservation.objects.get(entry=self.chairs).quantity, 4)

    def test_names_every_missing_entry_and_reserves_nothing(self):
        self.lend(self.projector, due=1)
        self.make(self.chairs, 3, 4, quantity=8)

        response = self.reserve_several((self.projector, 1), (self.chairs, 1), (self.chairs, 2), (self.box, 1))

        self.assert_missing(response, (0, "Projector", 0), (2, "Chair", 1))
        self.assertEqual(Reservation.objects.count(), 1)

    def test_invalid_requests(self):
        for name, response in {
            "no items": self.reserve_several(),
            "past": self.reserve_several((self.projector, 1), start=-3),
            "ends before start": self.reserve_several((self.projector, 1), start=4),
            "too many": self.reserve_several(*[(self.chairs, 1)] * 21),
        }.items():
            with self.subTest(name):
                self.assert_error(response, 400, "validation_error")
        self.assertFalse(Reservation.objects.exists())


class ReturnSeveralTests(SeveralTestCase):
    def return_several(self, *loans, client=None):
        return (client or self.client).post(RETURN, {"loans": [loan.pk for loan in loans]}, format="json")

    def test_returns_only_the_chosen_loans(self):
        first, second, third = self.lend(self.projector), self.lend(self.chairs, quantity=2), self.lend(self.box)

        response = self.return_several(first, second)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual({item["id"] for item in response.data}, {first.pk, second.pk})
        self.assertTrue(all(item["returned_at"] for item in response.data))
        self.assertEqual(list(Loan.objects.filter(returned_at__isnull=True)), [third])

    def test_returned_loans_keep_their_date(self):
        first, second = self.lend(self.projector), self.lend(self.chairs)
        self.return_several(first)
        first.refresh_from_db()
        returned_at = first.returned_at

        self.assertEqual(self.return_several(first, second).status_code, 200)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.returned_at, returned_at)
        self.assertIsNotNone(second.returned_at)

    def test_one_foreign_loan_returns_none(self):
        self.only_own_returns()
        own, foreign = self.lend(self.projector), self.lend(self.chairs, user=self.other)

        self.assertEqual(self.return_several(own, foreign).status_code, 404)

        self.assertFalse(Loan.objects.filter(returned_at__isnull=False).exists())

    def test_needs_loans(self):
        self.assert_error(self.return_several(), 400, "validation_error")
        self.assertEqual(APIClient().post(RETURN, {}, format="json").status_code, 401)


class SeveralReservationsTests(SeveralTestCase):
    def post(self, action, *reservations, client=None):
        return (client or self.client).post(
            f"/api/loans/reservations/{action}/", {"reservations": [item.pk for item in reservations]}, format="json",
        )

    def test_lends_out_several(self):
        first = self.make(self.projector, 0, 3, notes="Party")
        second = self.make(self.chairs, -1, 5, quantity=4)

        response = self.post("lend", first, second)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual([item["entry_name"] for item in response.data], ["Projector", "Chair"])
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.loan.due_at, first.loan.notes), (self.at(3), "Party"))
        self.assertEqual((second.loan.due_at, second.loan.quantity), (self.at(5), 4))
        self.assertEqual(self.client.get("/api/loans/reservations/").data, [])

    def test_names_what_is_still_out_and_lends_nothing(self):
        first, second = self.make(self.projector, 0, 3), self.make(self.box, 0, 3)
        self.lend(self.box, due=-1, days_ago=5)

        self.assert_missing(self.post("lend", first, second), (1, "Tent box", 0))

        self.assertEqual(Loan.objects.count(), 1)
        self.assertEqual(self.post("lend", first).status_code, 201)

    def test_reservations_of_one_article_count_together(self):
        """Its quantity was lowered after both were made."""
        first, second = self.make(self.chairs, 0, 3, quantity=6), self.make(self.chairs, 0, 3, quantity=4)
        type(self.chairs).objects.filter(pk=self.chairs.pk).update(quantity=9)
        self.assert_missing(self.post("lend", first, second), (1, "Chair", 3))

    def test_one_that_is_not_due_stops_all(self):
        self.assert_error(
            self.post("lend", self.make(self.projector, 0, 3), self.make(self.chairs, 2, 3)), 409, "reservation_not_due",
        )
        self.assertFalse(Loan.objects.exists())

    def test_cancels_several(self):
        first, second, third = (self.make(self.chairs, 1, 2) for _ in range(3))
        self.assertEqual(self.post("cancel", first, second).status_code, 204)
        self.assertEqual(list(Reservation.objects.open()), [third])

    def test_one_that_is_closed_stops_all(self):
        first, second = self.make(self.projector, 0, 3), self.make(self.chairs, 0, 3, cancelled_at=timezone.now())
        for action in ("cancel", "lend"):
            with self.subTest(action):
                self.assert_error(self.post(action, first, second), 409, "reservation_closed")
        self.assertEqual(list(Reservation.objects.open()), [first])

    def test_not_those_of_others(self):
        self.only_own_returns()
        own, foreign = self.make(self.projector, 0, 3), self.make(self.chairs, 0, 3, user=self.other)
        for action in ("cancel", "lend"):
            with self.subTest(action):
                self.assert_error(self.post(action, own, foreign), 403, "forbidden")
                self.assertEqual(self.post(action, own, client=self.client_of(self.outsider)).status_code, 404)
        self.assertEqual(Reservation.objects.open().count(), 2)

    def test_needs_different_reservations(self):
        reservation = self.make(self.projector, 0, 3)
        for response in (self.post("cancel"), self.post("lend", reservation, reservation)):
            self.assert_error(response, 400, "validation_error")


class LinesTests(SeveralTestCase):
    """Lines of one entry with periods of their own."""

    def missing(self, *periods, entry=None):
        entry = entry or self.projector
        return unavailable_lines([
            Line(entry, self.day(start), None if end is None else self.day(end), quantity) for start, end, quantity in periods
        ])

    def test_overlapping_periods(self):
        self.assertEqual(self.missing((1, 3, 1), (3, 5, 1)), [(1, 0)])
        self.assertEqual(self.missing((3, 5, 1), (1, 3, 1)), [(1, 0)])
        self.assertEqual(self.missing((1, None, 1), (300, 301, 1)), [(1, 0)])

    def test_periods_after_each_other(self):
        self.assertEqual(self.missing((1, 3, 1), (4, 5, 1), (6, None, 1)), [])

    def test_a_missing_line_takes_nothing_from_the_later_ones(self):
        self.make(self.projector, 5, 5)
        self.assertEqual(self.missing((1, 5, 1), (1, 4, 1)), [(0, 0)])

    def test_partly_overlapping_quantities(self):
        self.make(self.chairs, 4, 4, quantity=2)
        # Day 3 has 4 + 5 pieces, day 4 has 5 + 2.
        self.assertEqual(self.missing((1, 3, 4), (3, 6, 5), (3, 3, 2), entry=self.chairs), [(2, 1)])
        self.assertEqual(self.missing((1, 3, 4), (3, 6, 5), (4, 4, 3), entry=self.chairs), [])


class SimultaneousTests(SeveralTestCase):
    def statuses(self, *calls):
        responses, loans = run_simultaneously(*calls, afterwards=lambda: list(Loan.objects.values_list("entry__name", flat=True)))
        return sorted(getattr(response, "status_code", response) for response in responses), sorted(loans)

    def test_only_one_of_two_overlapping_steps_wins(self):
        statuses, loans = self.statuses(
            lambda: self.lend_several((self.projector, 1), (self.chairs, 2)),
            lambda: self.lend_several((self.box, 1), (self.projector, 1), client=self.client_of(self.other)),
        )
        self.assertEqual(statuses, [201, 409])
        self.assertIn(loans, [["Chair", "Projector"], ["Projector", "Tent box"]])

    def test_many_steps_never_lend_more_pieces_than_there_are(self):
        client = self.client
        statuses, loans = self.statuses(*[lambda: self.lend_several((self.chairs, 2), (self.chairs, 1), client=client)] * 6)
        self.assertEqual(statuses, [201, 201, 201, 409, 409, 409])
        self.assertEqual(len(loans), 6)

    def test_lending_against_reserving(self):
        statuses, loans = self.statuses(
            lambda: self.lend_several((self.projector, 1), (self.box, 1), due=3),
            lambda: self.reserve(self.projector, 2, 4, client=self.client_of(self.other)),
        )
        self.assertEqual(statuses, [201, 409])
        self.assertIn(loans, [[], ["Projector", "Tent box"]])

    def test_a_reservation_is_lent_out_only_once(self):
        first, second = self.make(self.projector, 0, 3), self.make(self.box, 0, 3)
        ids = {"reservations": [first.pk, second.pk]}
        client = self.client
        statuses, loans = self.statuses(*[lambda: client.post("/api/loans/reservations/lend/", ids, format="json")] * 3)
        self.assertEqual(statuses, [201, 409, 409])
        self.assertEqual(loans, ["Projector", "Tent box"])

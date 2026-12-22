from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from ..availability import Line, unavailable_lines
from ..models import Loan, Reservation
from .simultaneous import run_simultaneously
from .tests_reservations import ReservationTestCase

LEND = "/api/loans/lend/"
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

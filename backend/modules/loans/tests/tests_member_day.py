"""Days are counted where the member is, whatever the hour on the server. Every test sets its own clock."""

from datetime import UTC, date, datetime
from unittest import mock

from modules import member_day

from ..models import Loan, Reservation
from .tests_reservations import ReservationTestCase

BERLIN = "Europe/Berlin"
NEW_YORK = "America/New_York"

# 00:05 on 27 December in Berlin, still the 26th in UTC.
AFTER_MIDNIGHT = datetime(2026, 12, 26, 23, 5, tzinfo=UTC)
# 21:00 on 26 December in New York, already the 27th in UTC.
EVENING = datetime(2026, 12, 27, 2, 0, tzinfo=UTC)


def clock(moment):
    return mock.patch("django.utils.timezone.now", return_value=moment)


def december(day, hour=0, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


class MemberDayTests(ReservationTestCase):
    def get(self, url, zone=None, **params):
        headers = {} if zone is None else {"X-Timezone": zone}
        response = self.client.get(url, params, headers=headers)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def free(self, zone=None):
        return self.get(f"/api/loans/entries/{self.projector.pk}/", zone)["free"]

    def reserved(self, first, last):
        return Reservation.objects.create(
            entry=self.projector, reserved_by=self.user,
            starts_on=date(2026, 12, first), ends_on=date(2026, 12, last),
        )

    def lent(self, **fields):
        return Loan.objects.create(entry=self.projector, lent_by=self.user, **fields)

    def calendar(self, zone, first, last):
        items = self.get(f"/api/loans/calendar/{self.inventory.pk}/", zone, **{
            "from": date(2026, 12, first).isoformat(), "to": date(2026, 12, last).isoformat(),
        })
        return [(item["starts_on"], item["ends_on"], item["overdue"]) for item in items]

    def found(self, zone, **filters):
        return [entry["name"] for entry in self.get("/api/search/", zone, inventory="all", **filters)]

    def test_a_reservation_from_today_is_not_free_after_midnight(self):
        self.reserved(27, 29)
        with clock(AFTER_MIDNIGHT):
            self.assertEqual(self.free(BERLIN), 0)
            # A client that doesn't say where it is gets the server's day, still the 26th.
            self.assertEqual(self.free(), 1)

    def test_west_of_utc_a_reservation_for_tomorrow_is_still_free_today(self):
        self.reserved(27, 29)
        with clock(EVENING):
            self.assertEqual(self.free(NEW_YORK), 1)
            self.assertEqual(self.free(), 0)

    def test_west_of_utc_a_reservation_counts_until_the_day_ends_there(self):
        self.reserved(25, 26)
        with clock(EVENING):
            self.assertEqual(self.free(NEW_YORK), 0)
            self.assertEqual(self.free(), 1)

    def test_a_name_that_is_no_time_zone_is_ignored(self):
        self.reserved(27, 29)
        with clock(AFTER_MIDNIGHT):
            for name in ("", "Mars/Olympus", "../../etc/localtime", "/etc/localtime", "Europe", "x" * 300):
                with self.subTest(name=name):
                    self.assertEqual(self.free(name), 1)

    def test_the_time_zone_of_a_request_does_not_stay(self):
        with clock(AFTER_MIDNIGHT):
            self.free(BERLIN)
            self.assertEqual(member_day.today(), date(2026, 12, 26))

    def test_overdue_from_the_day_after_the_due_date(self):
        self.lent(lent_at=december(20), due_at=december(27))
        for moment, zone, names in (
            (december(27, 10), BERLIN, []),
            (december(27, 23, 5), BERLIN, ["Projector"]),
            (december(27, 23, 5), None, []),
            (december(28), None, ["Projector"]),
            # Still the 27th there.
            (december(28, 2), NEW_YORK, []),
        ):
            with self.subTest(moment=moment, zone=zone), clock(moment):
                self.assertEqual(self.found(zone, loan="overdue"), names)

    def test_reserved_filter_uses_the_members_day(self):
        self.reserved(26, 26)
        with clock(AFTER_MIDNIGHT):
            self.assertEqual(self.found(BERLIN, reservation="reserved"), [])
            self.assertEqual(self.found(None, reservation="reserved"), ["Projector"])

    def test_a_loan_made_after_midnight_is_shown_on_that_day(self):
        self.lent(lent_at=AFTER_MIDNIGHT, due_at=december(28))
        with clock(december(27, 10)):
            self.assertEqual(self.calendar(BERLIN, 27, 28), [("2026-12-27", "2026-12-28", False)])
            self.assertEqual(self.calendar(None, 26, 28), [("2026-12-26", "2026-12-28", False)])
            # The due date is a day of its own and the same everywhere.
            self.assertEqual(self.calendar(NEW_YORK, 26, 28), [("2026-12-26", "2026-12-28", False)])

    def test_the_calendar_has_a_loan_that_came_back_after_midnight(self):
        self.lent(lent_at=december(20), returned_at=AFTER_MIDNIGHT)
        with clock(december(27, 10)):
            self.assertEqual(self.calendar(BERLIN, 27, 28), [("2026-12-20", "2026-12-27", False)])
            self.assertEqual(self.calendar(None, 27, 28), [])

    def test_the_calendar_starts_on_the_first_day_there_is(self):
        url = f"/api/loans/calendar/{self.inventory.pk}/"
        self.assertEqual(self.get(url, BERLIN, **{"from": "0001-01-01", "to": "0001-01-02"}), [])

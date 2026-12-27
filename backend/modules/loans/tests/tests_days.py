"""Days are counted in the time zone of the inventory, or where the member is, whatever the hour on the server.

Every test sets its own clock.
"""

from datetime import UTC, date, datetime
from unittest import mock

from account_auth.models import InventoryRole, Membership, Notification
from inventory import days
from inventory.jobs.date_field_sync import sync_date_field_notifications
from inventory.models import ArticleFieldValue, CategoryField, Inventory

from ..models import Loan, Reservation
from ..reminders import send_reminders
from .tests_reservations import URL as RESERVATIONS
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


class DayTestCase(ReservationTestCase):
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

class MemberDayTests(DayTestCase):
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
            self.assertEqual(days.today(), date(2026, 12, 26))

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


class InventoryDayTests(DayTestCase):
    """An inventory with a time zone counts its days there, for everybody."""

    def make_admin(self):
        Membership.objects.filter(customuser=self.user, inventory=self.inventory).update(role=InventoryRole.ADMIN)

    def set_zone(self, name):
        Inventory.objects.filter(pk=self.inventory.pk).update(time_zone=name)
        self.inventory.refresh_from_db()

    def reserve_from(self, first, zone=None):
        headers = {} if zone is None else {"X-Timezone": zone}
        return self.client.post(RESERVATIONS, {
            "entry": str(self.projector.pk), "starts_on": date(2026, 12, first).isoformat(),
            "ends_on": date(2026, 12, 29).isoformat(),
        }, format="json", headers=headers)

    def test_the_zone_of_the_inventory_counts_over_that_of_the_member(self):
        self.reserved(27, 29)
        self.set_zone(BERLIN)
        with clock(AFTER_MIDNIGHT):
            for zone in (None, BERLIN, NEW_YORK, "Pacific/Kiritimati"):
                with self.subTest(zone=zone):
                    self.assertEqual(self.free(zone), 0)
        self.set_zone(NEW_YORK)
        with clock(AFTER_MIDNIGHT):
            self.assertEqual(self.free(BERLIN), 1)

    def test_a_stored_name_that_is_no_time_zone_leaves_the_members_day(self):
        self.reserved(27, 29)
        self.set_zone("Mars/Olympus")
        with clock(AFTER_MIDNIGHT):
            self.assertEqual(self.free(BERLIN), 0)
            self.assertEqual(self.free(), 1)

    def test_no_day_of_grace_for_an_inventory_that_knows_its_day(self):
        with clock(AFTER_MIDNIGHT):
            # It is the 27th in Berlin. Nobody says where they are, so the 25th may still be somebody's day.
            self.assertEqual(self.reserve_from(25).status_code, 201)
        Reservation.objects.all().delete()
        self.set_zone(BERLIN)
        with clock(AFTER_MIDNIGHT):
            self.assertEqual(self.reserve_from(26, NEW_YORK).status_code, 400)
            self.assertEqual(self.reserve_from(27, NEW_YORK).status_code, 201)

    def test_the_filters_use_the_day_of_the_inventory(self):
        self.lent(lent_at=december(20), due_at=december(26))
        self.reserved(26, 26)
        with clock(AFTER_MIDNIGHT):
            self.assertEqual(self.found(None, loan="overdue"), [])
            self.assertEqual(self.found(None, reservation="reserved"), ["Projector"])
            self.set_zone(BERLIN)
            self.assertEqual(self.found(NEW_YORK, loan="overdue"), ["Projector"])
            self.assertEqual(self.found(NEW_YORK, reservation="reserved"), [])

    def test_days_of_creation_are_those_of_the_inventory(self):
        type(self.projector).objects.filter(pk=self.projector.pk).update(created_at=AFTER_MIDNIGHT)
        type(self.projector).objects.exclude(pk=self.projector.pk).update(created_at=december(1))

        def created(**params):
            with clock(december(27, 10)):
                return self.found(NEW_YORK, **{f"created.{key}": value for key, value in params.items()})

        # Where the member is, New York, it was made on the 26th.
        self.assertEqual(created(to="2026-12-26", **{"from": "2026-12-26"}), ["Projector"])
        self.assertEqual(created(days="0"), [])
        self.set_zone(BERLIN)
        self.assertEqual(created(to="2026-12-26", **{"from": "2026-12-26"}), [])
        self.assertEqual(created(to="2026-12-27", **{"from": "2026-12-27"}), ["Projector"])
        self.assertEqual(created(days="0"), ["Projector"])

    def test_the_first_and_last_day_there_is_can_be_searched(self):
        self.set_zone(BERLIN)
        everything = {"created.from": "0001-01-01", "created.to": "9999-12-31"}
        self.assertIn("Projector", self.found(None, **everything))

    def set_date(self, day):
        field = CategoryField.objects.get(inventory=self.inventory, category=None, key="purchase_date")
        ArticleFieldValue.objects.create(
            entry=self.projector, field=field, value=date(2026, 12, day).isoformat(), notify_on_date=True,
        )

    def test_date_fields_count_from_the_day_of_the_inventory(self):
        self.set_date(27)
        with clock(AFTER_MIDNIGHT):
            self.assertEqual(self.found(None, **{"field.purchase_date.days": "0"}), [])
            self.set_zone(BERLIN)
            self.assertEqual(self.found(None, **{"field.purchase_date.days": "0"}), ["Projector"])

    def test_the_reminder_of_a_date_field_comes_on_the_day_of_the_inventory(self):
        self.make_admin()
        self.set_date(27)
        with clock(AFTER_MIDNIGHT):
            sync_date_field_notifications()
            self.assertFalse(Notification.objects.filter(kind="date_reminder").exists())
            self.set_zone(BERLIN)
            sync_date_field_notifications()
            self.assertEqual(
                list(Notification.objects.filter(kind="date_reminder", user=self.user).values_list("message", flat=True)),
                ["Club: Projector - 2026-12-27"],
            )

    def test_loan_reminders_use_the_day_of_the_inventory(self):
        self.lent(lent_at=december(20), due_at=december(26))
        self.set_zone(BERLIN)
        with clock(AFTER_MIDNIGHT):
            send_reminders()
        self.assertEqual(
            list(Notification.objects.filter(user=self.user).values_list("title", flat=True)),
            ["Loan overdue since 2026-12-26: Projector"],
        )

    def test_admins_set_the_zone_of_an_inventory(self):
        self.make_admin()
        url = f"/api/inventories/{self.inventory.pk}/"
        response = self.client.patch(url, {"time_zone": BERLIN}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["time_zone"], BERLIN)
        self.assertEqual(self.client.patch(url, {"time_zone": "Mars/Olympus"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"name": "Club"}, format="json").data["time_zone"], BERLIN)
        self.assertEqual(self.client.patch(url, {"time_zone": ""}, format="json").data["time_zone"], "")

    def test_a_new_inventory_can_have_a_zone(self):
        response = self.client.post("/api/inventories/", {"name": "Lab", "time_zone": BERLIN}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Inventory.objects.get(pk=response.data["uuid"]).time_zone, BERLIN)

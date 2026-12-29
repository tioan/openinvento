import re

from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory.models import Inventory, InventoryEntry

from ..calendar import calendar_items, render_ical
from ..models import CalendarFeed, Loan, LoanSettings
from .tests_reservations import ReservationTestCase


class CalendarTests(ReservationTestCase):
    def get(self, first, last, client=None):
        return (client or self.client).get(
            f"/api/loans/calendar/{self.inventory.pk}/", {"from": self.day(first).isoformat(), "to": self.day(last).isoformat()},
        )

    def test_shows_loans_and_reservations_of_all_members(self):
        self.lend(self.projector, due=2, user=self.other)
        self.make(self.chairs, 1, 3, quantity=4)
        items = self.get(0, 6).data
        self.assertEqual([(item["kind"], item["entry_name"], item["quantity"]) for item in items],
                         [("loan", "Projector", 1), ("reservation", "Chair", 4)])
        self.assertEqual((items[0]["starts_on"], items[0]["last_day"]), (self.day(0).isoformat(), self.day(2).isoformat()))

    def test_only_what_touches_the_range(self):
        self.make(self.projector, 1, 3)
        for first, last, count in ((3, 5, 1), (0, 1, 1), (4, 9, 0), (0, 0, 0), (2, 2, 1)):
            with self.subTest(first=first, last=last):
                self.assertEqual(len(self.get(first, last).data), count)

    def test_open_loans_run_until_today(self):
        self.lend(self.projector, days_ago=5)
        self.lend(self.chairs, due=-2, days_ago=4)
        without_due, overdue = self.get(-10, 10).data
        self.assertIsNone(without_due["ends_on"])
        self.assertFalse(without_due["overdue"])
        self.assertTrue(overdue["overdue"])
        self.assertEqual({without_due["last_day"], overdue["last_day"]}, {self.today.isoformat()})

    def test_returned_loan_ends_when_it_came_back(self):
        loan = self.lend(self.projector, due=5, days_ago=4)
        Loan.objects.filter(pk=loan.pk).update(returned_at=self.at(-2))
        item = self.get(-10, 10).data[0]
        self.assertTrue(item["returned"])
        self.assertFalse(item["can_change"])
        self.assertEqual(item["last_day"], self.day(-2).isoformat())
        self.assertEqual(self.get(-1, 5).data, [])

    def test_leaves_out_unused_and_cancelled_reservations(self):
        self.make(self.projector, -5, -3)
        self.make(self.chairs, 1, 2, cancelled_at=timezone.now())
        self.assertEqual(self.get(-10, 10).data, [])

    def test_notes_and_names_of_others_stay_private(self):
        self.only_own_returns()
        loan = self.lend(self.projector, user=self.other)
        Loan.objects.filter(pk=loan.pk).update(notes="Private")
        item = self.get(0, 1).data[0]
        self.assertEqual((item["notes"], item["user_name"], item["is_own"], item["can_change"]), ("", None, False, False))
        LoanSettings.objects.update(show_names=True)
        item = self.get(0, 1).data[0]
        self.assertEqual((item["notes"], item["user_name"]), ("", "Otto"))

    def test_invalid_ranges(self):
        self.assert_error(self.get(3, 1), 400, "validation_error")
        self.assert_error(self.get(0, 100), 400, "validation_error")
        self.assertEqual(self.get(0, 99).status_code, 200)
        self.assert_error(self.client.get(f"/api/loans/calendar/{self.inventory.pk}/"), 400, "validation_error")

    def test_access(self):
        self.assertEqual(self.get(0, 1, self.client_of(self.outsider)).status_code, 404)
        self.assertEqual(self.get(0, 1, APIClient()).status_code, 401)
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertEqual(self.get(0, 1, client).status_code, 200)

    def test_members_can_return_the_loan_of_someone_who_left(self):
        self.only_own_returns()
        loan = self.lend(self.projector, user=self.other)
        Loan.objects.filter(pk=loan.pk).update(notes="Private")
        url = f"/api/loans/{loan.pk}/return/"
        self.assertEqual(self.client.post(url).status_code, 404)
        self.inventory.users.remove(self.other)
        self.assertTrue(self.get(0, 1).data[0]["can_change"])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["notes"], "")
        self.assertEqual(self.client_of(self.outsider).post(url).status_code, 404)


class CalendarFeedTests(ReservationTestCase):
    def setUp(self):
        super().setUp()
        self.url = f"/api/loans/feed/{self.inventory.pk}/"
        self.anonymous = APIClient()

    def create(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["path"]

    def text(self, path):
        response = self.anonymous.get(path)
        self.assertEqual(response.status_code, 200)
        return response.content.decode().replace("\r\n ", "")

    def test_feed_works_without_a_login(self):
        self.make(self.projector, 2, 4)
        response = self.anonymous.get(self.create())
        self.assertEqual(response["Content-Type"], "text/calendar; charset=utf-8")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        text = response.content.decode()
        self.assertIn("SUMMARY:Projector (reserved)\r\n", text)
        self.assertIn(f"DTSTART;VALUE=DATE:{self.day(2):%Y%m%d}\r\n", text)
        self.assertIn(f"DTEND;VALUE=DATE:{self.day(5):%Y%m%d}\r\n", text)

    def test_calendar_apps_can_ask_for_any_type(self):
        path = self.create()
        for accept in ("text/calendar", "text/calendar, application/ics;q=0.9", "text/html", "*/*"):
            with self.subTest(accept):
                self.assertEqual(self.anonymous.get(path, HTTP_ACCEPT=accept).status_code, 200)

    def test_feed_has_no_names_and_no_notes(self):
        LoanSettings.objects.create(inventory=self.inventory, show_names=True)
        self.make(self.projector, 2, 4, notes="Private")
        text = self.text(self.create())
        for secret in ("Rea", "reserver", "Private"):
            self.assertNotIn(secret, text)

    def test_token_is_stored_as_a_hash_only(self):
        token = self.create().rsplit("/", 1)[1].removesuffix(".ics")
        self.assertGreaterEqual(len(token), 40)
        self.assertNotIn(token, str(CalendarFeed.objects.values()))
        self.assertNotIn(token, str(self.client.get(self.url).data))

    def test_new_link_replaces_the_old_one(self):
        old, new = self.create(), self.create()
        self.assertEqual(self.anonymous.get(old).status_code, 404)
        self.assertEqual(self.anonymous.get(new).status_code, 200)
        self.assertEqual(CalendarFeed.objects.count(), 1)

    def test_revoked_link(self):
        path = self.create()
        self.assertIsNotNone(self.client.get(self.url).data["created_at"])
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertEqual(self.anonymous.get(path).status_code, 404)
        self.assertIsNone(self.client.get(self.url).data["created_at"])

    def test_link_ends_with_the_membership(self):
        path = self.create()
        self.inventory.users.remove(self.user)
        self.assertEqual(self.anonymous.get(path).status_code, 404)

    def test_link_ends_with_the_account(self):
        path = self.create()
        CustomUser.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.anonymous.get(path).status_code, 404)

    def test_link_ends_while_the_module_is_off(self):
        path = self.create()
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.assertEqual(self.anonymous.get(path).status_code, 404)

    def test_links_of_other_members_are_untouched(self):
        mine = self.create()
        self.client_of(self.other).post(self.url)
        self.client_of(self.other).delete(self.url)
        self.assertEqual(self.anonymous.get(mine).status_code, 200)

    def test_feed_shows_only_its_inventory(self):
        second = Inventory.objects.create(name="Second")
        second.users.add(self.user)
        self.make(InventoryEntry.objects.create(name="Hidden drill", inventory=second, type="article"), 1, 2)
        self.assertNotIn("Hidden drill", self.text(self.create()))

    def test_unknown_token(self):
        self.assertEqual(self.anonymous.get("/api/loans/ical/unknown.ics").status_code, 404)

    def test_managing_the_link_needs_a_session(self):
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        for response in (client.post(self.url), self.anonymous.post(self.url)):
            self.assertIn(response.status_code, (401, 403))
        self.assertEqual(self.client_of(self.outsider).post(self.url).status_code, 404)
        self.assertFalse(CalendarFeed.objects.exists())

    def test_text_is_escaped_and_folded(self):
        self.projector.name = "Größe; A, B\\C " + "ü" * 80
        self.projector.save()
        self.inventory.name = "Line\nBEGIN:VEVENT"
        self.make(self.projector, 1, 2)
        feed = render_ical(self.inventory, calendar_items(self.inventory, self.today))
        self.assertEqual(feed.count("\r\nBEGIN:VEVENT\r\n"), 1)
        self.assertTrue(all(len(line.encode()) <= 75 for line in feed.split("\r\n")))
        unfolded = feed.replace("\r\n ", "")
        self.assertIn("SUMMARY:Größe\\; A\\, B\\\\C " + "ü" * 80 + " (reserved)", unfolded)
        self.assertIn("X-WR-CALNAME:Line\\nBEGIN:VEVENT\r\n", unfolded)
        self.assertFalse(re.search(r"(?<!\r)\n", feed))

    def test_states(self):
        self.lend(self.projector, due=3)
        self.lend(self.chairs, due=-1, days_ago=3, quantity=2)
        returned = self.lend(self.box, days_ago=3)
        Loan.objects.filter(pk=returned.pk).update(returned_at=timezone.now())
        text = self.text(self.create())
        for summary in ("Projector (lent out)", "Chair × 2 (overdue)", "Tent box (returned)"):
            self.assertIn(f"SUMMARY:{summary}\r\n", text)

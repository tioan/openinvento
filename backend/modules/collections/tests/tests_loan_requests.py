from datetime import UTC, date, datetime, timedelta
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings, Notification
from inventory.models import InventoryEntry
from modules.daily_jobs import get_module_daily_jobs
from modules.loans.models import Loan, Reservation
from test_support import notification_events

from ..loan_requests import MAX_OPEN_REQUESTS, delete_old_requests
from ..models import LoanRequest, LoanRequestItem
from ..public import RequestThrottle
from .tests_public import NOT_FOUND_BODY, PublicTestCase


class LoanRequestTestCase(PublicTestCase):
    def setUp(self):
        super().setUp()
        self.set_modules("collections", "loans")
        self.today = timezone.localdate()
        InventoryEntry.objects.filter(pk=self.drill.pk).update(quantity=3)
        self.publish()
        self.set_requests(requests_enabled=True)

    def set_modules(self, *names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(names)
        settings.save()

    def set_requests(self, user=None, **settings):
        return self.as_user(user or self.owner).patch(
            self.url(self.collection, "public/requests/"), settings, format="json",
        )

    def day(self, offset):
        return self.today + timedelta(days=offset)

    def public_id(self, entry):
        return self.collection.items.get(entry=entry).public_id

    def request_url(self, entry=None, token=None):
        self.collection.refresh_from_db()
        return (f"/api/collections/public/{token or self.collection.public_token}"
                f"/entries/{self.public_id(entry or self.drill)}/requests/")

    def form(self, start=2, end=4, **changes):
        return {
            "starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat(),
            "name": "Anna Example", "email": "anna@example.org", "contact": "+49 123 456", "message": "For a shelf",
            **changes,
        }

    def ask(self, entry=None, url=None, **form):
        return self.visitor.post(url or self.request_url(entry), self.form(**form), format="json")

    def asked(self, entry=None, **form):
        """A new request and the token of the visitor's link."""
        response = self.ask(entry, **form)
        self.assertEqual(response.status_code, 201, response.data)
        return LoanRequest.objects.latest("created_at"), response.data["token"]

    def make_request(self, number, **fields):
        """A request for the drill tomorrow, made without the form and its limits."""
        loan_request = LoanRequest.objects.create(**{
            "collection": self.collection, "token_hash": f"t{number}", "name": "A", "email": "a@example.org",
            "retention_days": 30, **fields,
        })
        LoanRequestItem.objects.create(
            request=loan_request, entry=self.drill, entry_name="Drill", starts_on=self.day(1), ends_on=self.day(1),
        )
        return loan_request

    def decide(self, loan_request, action, user=None, **data):
        return self.as_user(user or self.owner).post(
            self.url(self.collection, f"requests/{loan_request.pk}/{action}/"), data, format="json",
        )

    def list(self, user=None):
        return self.as_user(user or self.owner).get(self.url(self.collection, "requests/"))

    def status(self, token):
        return self.visitor.get(f"/api/collections/public-requests/{token}/")

    def assert_refused_without_change(self, loan_request, response, status, code):
        self.assert_code(response, status, code)
        loan_request.refresh_from_db()
        self.assertEqual((loan_request.status, loan_request.answer, loan_request.decided_by), ("open", "", None))


class RequestSettingsTests(LoanRequestTestCase):
    def test_off_by_default(self):
        collection = self.make_collection(name="Other")

        data = self.as_user(self.owner).get(self.url(collection)).data

        self.assertEqual(data["request_settings"], {
            "requests_enabled": False, "members_decide": False, "period_info": "none", "request_retention_days": 30, "can_lend": True,
            "show_offers": False, "can_show_offers": False,
        })

    def test_only_the_owner_changes_them(self):
        self.assert_code(self.set_requests(self.member, members_decide=True), 403, "collection_owner_only")
        self.assertEqual(self.set_requests(self.stranger, members_decide=True).status_code, 404)

        response = self.set_requests(members_decide=True, request_retention_days=7)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["request_settings"]["request_retention_days"], 7)
        self.assertTrue(response.data["request_settings"]["members_decide"])

    def test_only_the_offered_retention_periods(self):
        self.assertEqual(self.set_requests(request_retention_days=365).status_code, 400)

    def test_switching_on_needs_a_public_collection_and_loans(self):
        self.collection = self.make_collection(name="Private")
        self.assert_code(self.set_requests(requests_enabled=True), 409, "collection_requests_unavailable")
        self.publish()
        self.set_modules("collections")
        self.assert_code(self.set_requests(requests_enabled=True), 409, "collection_requests_unavailable")
        self.set_modules("collections", "loans")
        self.assertEqual(self.set_requests(requests_enabled=True).status_code, 200)

    def test_taking_over_switches_requests_off(self):
        self.inventory.users.remove(self.owner)

        response = self.as_user(self.member).post(
            self.url(self.collection, "take-over/"), {"keep_link": True}, format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["request_settings"]["requests_enabled"])

    def test_the_public_view_says_what_the_form_needs(self):
        self.set_requests(members_decide=True, request_retention_days=90)

        data = self.view().json()

        self.assertEqual(data["requests"], {
            "members_decide": True, "period_info": "none", "retention_days": 90, "today": self.today.isoformat(),
        })
        self.assertEqual(
            {entry["name"]: entry["can_choose_quantity"] for entry in data["entries"]}, {"Drill": True, "Bits": False},
        )

    def test_the_public_view_offers_no_form_when_off_or_without_loans(self):
        self.set_modules("collections")
        self.assertIsNone(self.view().json()["requests"])
        self.set_modules("collections", "loans")
        self.set_requests(requests_enabled=False)
        self.assertIsNone(self.view().json()["requests"])


class AskTests(LoanRequestTestCase):
    def test_a_request_is_saved_with_what_the_visitor_was_told(self):
        self.set_requests(members_decide=True, request_retention_days=7)

        loan_request, token = self.asked(quantity=2, name="  Anna\n Example ")

        item = loan_request.items.get()
        self.assertEqual((loan_request.collection, item.entry), (self.collection, self.drill))
        self.assertEqual((item.entry_name, item.quantity), ("Drill", 2))
        self.assertEqual((item.starts_on, item.ends_on), (self.day(2), self.day(4)))
        self.assertEqual((loan_request.name, loan_request.email), ("Anna Example", "anna@example.org"))
        self.assertEqual((loan_request.contact, loan_request.message), ("+49 123 456", "For a shelf"))
        self.assertEqual((loan_request.members_told, loan_request.retention_days), (True, 7))
        self.assertNotIn(token, str(LoanRequest.objects.values()))

    def test_name_email_and_days_are_required(self):
        for field in ("name", "email", "starts_on", "ends_on"):
            with self.subTest(field):
                self.assertEqual(self.ask(**{field: ""}).status_code, 400)
        for field in ("contact", "message"):
            self.assertEqual(self.ask(**{field: ""}).status_code, 201)

    def test_invalid_input_is_refused(self):
        invalid = (
            {"email": "anna"}, {"quantity": 0}, {"quantity": 10000}, {"name": "x" * 101}, {"contact": "x" * 201},
            {"message": "x" * 1001}, {"homepage": "https://example.org"},
            {"start": -2}, {"start": 4, "end": 3}, {"start": 1, "end": 91}, {"start": 370, "end": 371},
        )
        RequestThrottle.rate, rate = "100/hour", RequestThrottle.rate
        self.addCleanup(setattr, RequestThrottle, "rate", rate)
        for changes in invalid:
            with self.subTest(changes):
                self.assertEqual(self.ask(**changes).status_code, 400)
        self.assertFalse(LoanRequest.objects.exists())
        # The longest period, and a day that is still today or already tomorrow for the visitor.
        for start, end in ((1, 90), (-1, -1), (365, 366)):
            self.assertEqual(self.ask(start=start, end=end).status_code, 201)

    def test_a_box_is_one_piece(self):
        loan_request, _ = self.asked(self.box, quantity=5)

        self.assertEqual(loan_request.items.get().quantity, 1)

    def test_the_answer_does_not_tell_whether_the_days_are_free(self):
        free = self.ask()
        Loan.objects.create(entry=self.drill, lent_by=self.member, quantity=3)
        taken = self.ask()

        self.assertEqual((free.status_code, set(free.data)), (201, {"token"}))
        self.assertEqual((taken.status_code, set(taken.data)), (201, {"token"}))

    def test_everything_that_is_not_open_for_requests_gives_the_same_404(self):
        url = self.request_url()
        cases = {
            "wrong link": (lambda: None, self.request_url(token="unknown")),
            "hidden entry": (lambda: self.collection.items.update(hidden=True), url),
            "requests off": (lambda: (self.collection.items.update(hidden=False), self.set_requests(requests_enabled=False)), url),
            "loans off": (lambda: (self.set_requests(requests_enabled=True), self.set_modules("collections")), url),
            "private": (lambda: (
                self.set_modules("collections", "loans"),
                self.as_user(self.owner).delete(self.url(self.collection, "public/")),
            ), url),
        }
        for name, (prepare, case_url) in cases.items():
            with self.subTest(name):
                prepare()
                response = self.ask(url=case_url)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), NOT_FOUND_BODY)
        self.assertFalse(LoanRequest.objects.exists())

    def test_the_owner_is_notified_without_contact_data(self):
        self.asked()

        notification = Notification.objects.get()
        self.assertEqual((notification.user, notification.kind), (self.owner, "loan_request"))
        self.assertEqual(notification.title, f"New request for Drill ({self.drill.identifier})")
        self.assertEqual(notification.link, f"/app/collections/{self.collection.uuid}")
        content = str(Notification.objects.values())
        for private in ("Anna", "anna@example.org", "123 456", "shelf"):
            self.assertNotIn(private, content)

    def test_all_members_are_notified_if_they_decide(self):
        self.set_requests(members_decide=True)
        self.asked()

        self.assertEqual({item.user for item in Notification.objects.all()}, {self.owner, self.member})

    def test_the_inventory_only_hears_about_it_if_the_members_decide(self):
        for members_decide, inventory, entry in ((False, None, None), (True, self.inventory, self.drill)):
            with self.subTest(members_decide=members_decide), notification_events() as events:
                self.set_requests(members_decide=members_decide)
                self.asked()
                [event] = events
                self.assertEqual((event.kind, event.inventory, event.entry), ("loan_request", inventory, entry))
                self.assertEqual(len(event.created), 2 if members_decide else 1)

    def test_ten_attempts_per_hour(self):
        for _ in range(9):
            self.assertEqual(self.ask(email="").status_code, 400)
        self.assertEqual(self.ask().status_code, 201)
        self.assertEqual(self.ask().status_code, 429)
        self.assertEqual(self.view().status_code, 200)

    def test_a_collection_takes_a_limited_number_of_open_requests(self):
        for number in range(MAX_OPEN_REQUESTS):
            self.make_request(number)

        self.assert_code(self.ask(), 409, "collection_requests_full")
        self.assertEqual(LoanRequest.objects.count(), MAX_OPEN_REQUESTS)

        LoanRequest.objects.filter(token_hash="t0").update(status="declined")
        self.assertEqual(self.ask().status_code, 201)


class PeriodInfoTests(LoanRequestTestCase):
    def busy_url(self, entry=None):
        return self.request_url(entry).replace("/requests/", "/busy/")

    def busy(self, entry=None):
        response = self.visitor.get(self.busy_url(entry))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def period(self, start, end):
        return {"starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat()}

    def test_only_the_owner_chooses_it_from_the_list(self):
        self.assert_code(self.set_requests(self.member, period_info="calendar"), 403, "collection_owner_only")
        self.assertEqual(self.set_requests(period_info="everything").status_code, 400)
        self.assertEqual(self.set_requests(period_info="check").data["request_settings"]["period_info"], "check")
        self.assertEqual(self.view().json()["requests"]["period_info"], "check")

    def test_taken_days_are_refused_without_details(self):
        Reservation.objects.create(
            entry=self.drill, reserved_by=self.member, quantity=2, starts_on=self.day(4), ends_on=self.day(6),
        )
        for period_info in ("check", "calendar"):
            with self.subTest(period_info):
                self.set_requests(period_info=period_info)
                response = self.ask(quantity=2)
                self.assert_code(response, 409, "collection_request_period_taken")
                self.assertEqual(set(response.json()), {"detail", "code", "error"})
                self.assertEqual(self.ask(quantity=1).status_code, 201)
                self.assertEqual(self.ask(start=7, end=8, quantity=2).status_code, 201)

    def test_a_box_is_checked_as_one_piece(self):
        self.set_requests(period_info="check")
        self.assertEqual(self.ask(self.box, quantity=5).status_code, 201)

    def test_the_calendar_shows_only_days_without_a_free_piece(self):
        self.set_requests(period_info="calendar")
        self.assertEqual(self.busy(), [])
        Loan.objects.create(entry=self.drill, lent_by=self.member, quantity=2, notes="SECRET")
        Reservation.objects.create(
            entry=self.drill, reserved_by=self.member, starts_on=self.day(4), ends_on=self.day(6), notes="SECRET",
        )

        self.assertEqual(self.busy(), [self.period(4, 6)])

    def test_the_calendar_starts_on_the_visitors_day(self):
        self.set_requests(period_info="calendar")
        Reservation.objects.create(
            entry=self.drill, reserved_by=self.member, quantity=3, starts_on=date(2026, 12, 25), ends_on=date(2026, 12, 27),
        )
        # 00:05 on 27 December in Berlin, still the 26th in UTC.
        with mock.patch("django.utils.timezone.now", return_value=datetime(2026, 12, 26, 23, 5, tzinfo=UTC)):
            response = self.visitor.get(self.busy_url(), headers={"X-Timezone": "Europe/Berlin"})
            self.assertEqual(response.json(), [{"starts_on": "2026-12-27", "ends_on": "2026-12-27"}])
            self.assertEqual(
                self.visitor.get(self.busy_url()).json(), [{"starts_on": "2026-12-26", "ends_on": "2026-12-27"}],
            )

    def test_the_calendar_is_closed_unless_the_owner_shows_it(self):
        for prepare in (
            lambda: None,
            lambda: self.set_requests(period_info="check"),
            lambda: self.set_requests(period_info="calendar", requests_enabled=False),
            lambda: (self.set_requests(requests_enabled=True), self.set_modules("collections")),
            lambda: (self.set_modules("collections", "loans"), self.collection.items.update(hidden=True)),
        ):
            prepare()
            self.assert_not_found(self.busy_url())


class AccessTests(LoanRequestTestCase):
    def test_only_the_owner_sees_requests(self):
        loan_request, _ = self.asked()

        self.assertEqual(self.list().data[0]["email"], "anna@example.org")
        self.assert_code(self.list(self.member), 403, "collection_deciders_only")
        self.assertEqual(self.list(self.stranger).status_code, 404)
        self.assertIn(self.visitor.get(self.url(self.collection, "requests/")).status_code, (401, 403))
        for action in ("accept", "decline"):
            self.assert_code(self.decide(loan_request, action, self.member), 403, "collection_deciders_only")
        self.assert_code(self.as_user(self.member).delete(
            self.url(self.collection, f"requests/{loan_request.pk}/")), 403, "collection_deciders_only")

    def test_members_decide_only_on_requests_made_since_the_switch(self):
        before, _ = self.asked()
        self.set_requests(members_decide=True)
        after, _ = self.asked()

        self.assertEqual([item["uuid"] for item in self.list(self.member).data], [str(after.pk)])
        self.assertEqual(len(self.list().data), 2)
        self.assertEqual(self.decide(before, "decline", self.member).status_code, 404)
        self.assertEqual(self.decide(after, "decline", self.member).status_code, 200)

        self.set_requests(members_decide=False)
        self.assert_code(self.list(self.member), 403, "collection_deciders_only")

    def test_without_an_owner_nobody_decides_until_someone_takes_over(self):
        self.set_requests(members_decide=True)
        self.asked()
        self.inventory.users.remove(self.owner)

        self.assert_code(self.list(self.member), 403, "collection_deciders_only")
        self.as_user(self.member).post(self.url(self.collection, "take-over/"))
        self.assertEqual(len(self.list(self.member).data), 1)

    def test_open_requests_are_counted_for_those_who_decide(self):
        self.asked()
        self.set_requests(members_decide=True)
        self.asked()
        declined, _ = self.asked()
        self.decide(declined, "decline")

        def count(user):
            return self.as_user(user).get("/api/collections/").data[0]["open_request_count"]

        self.assertEqual((count(self.owner), count(self.member)), (2, 1))
        self.set_requests(members_decide=False)
        self.assertEqual((count(self.owner), count(self.member)), (2, 0))

    def test_a_request_of_another_collection_is_not_found(self):
        loan_request, _ = self.asked()
        other = self.make_collection(name="Other")

        response = self.as_user(self.owner).post(self.url(other, f"requests/{loan_request.pk}/decline/"))

        self.assertEqual(response.status_code, 404)

    def test_queries_do_not_grow_with_finished_requests(self):
        self.make_request(0, status="declined")
        with CaptureQueriesContext(connection) as few:
            self.list()
        for number in range(1, 10):
            self.make_request(number, status="declined")
        with self.assertNumQueries(len(few)):
            self.assertEqual(len(self.list().data), 10)


class DecisionTests(LoanRequestTestCase):
    def test_accepting_reserves_in_the_name_of_whoever_accepts(self):
        self.set_requests(members_decide=True)
        loan_request, token = self.asked(quantity=2)

        response = self.decide(loan_request, "accept", self.member, answer="Come by at 6")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["state"], response.data["can_accept"]), ("accepted", False))
        reservation = Reservation.objects.get()
        self.assertEqual((reservation.entry, reservation.reserved_by, reservation.quantity), (self.drill, self.member, 2))
        self.assertEqual((reservation.starts_on, reservation.ends_on), (self.day(2), self.day(4)))
        self.assertEqual(reservation.notes, "Requested by Anna Example")
        loan_request.refresh_from_db()
        self.assertEqual(loan_request.decided_by, self.member)
        self.assertEqual((self.status(token).data["state"], self.status(token).data["answer"]), ("accepted", "Come by at 6"))

    def test_declining_books_nothing(self):
        loan_request, token = self.asked()

        response = self.decide(loan_request, "decline", answer="Sorry, try May")

        self.assertEqual((response.status_code, response.data["state"]), (200, "declined"))
        self.assertFalse(Reservation.objects.exists())
        self.assertEqual(self.status(token).data["answer"], "Sorry, try May")

    def test_a_request_is_decided_once(self):
        loan_request, _ = self.asked()
        self.decide(loan_request, "accept")

        for action in ("accept", "decline"):
            self.assert_code(self.decide(loan_request, action), 409, "collection_request_closed")
        self.assertEqual(Reservation.objects.count(), 1)
        self.assertEqual(self.list().data[0]["state"], "accepted")

    def test_the_list_says_what_is_free_and_accepting_checks_it_again(self):
        loan_request, token = self.asked(quantity=2)
        self.assertEqual((self.list().data[0]["free_pieces"], self.list().data[0]["can_accept"]), (3, True))
        Reservation.objects.create(
            entry=self.drill, reserved_by=self.member, quantity=2, starts_on=self.day(4), ends_on=self.day(6),
        )
        self.assertEqual(self.list().data[0]["free_pieces"], 1)

        response = self.decide(loan_request, "accept", answer="Yes")

        self.assert_refused_without_change(loan_request, response, 409, "entry_not_available")
        self.assertEqual(response.data["params"], {"available": 1})
        self.assertEqual(Reservation.objects.count(), 1)
        self.assertEqual(self.status(token).data["state"], "open")

    def test_requests_that_can_only_be_declined(self):
        moved, _ = self.asked()
        InventoryEntry.objects.filter(pk=self.drill.pk).update(inventory=self.other_inventory, parent=None)
        self.assert_refused_without_change(
            moved, self.decide(moved, "accept"), 409, "collection_request_not_bookable")
        InventoryEntry.objects.filter(pk=self.drill.pk).update(inventory=self.inventory)
        self.set_modules("collections")
        self.assert_refused_without_change(
            moved, self.decide(moved, "accept"), 409, "collection_request_not_bookable")
        self.set_modules("collections", "loans")
        InventoryEntry.objects.filter(pk=self.drill.pk).delete()
        self.assert_refused_without_change(
            moved, self.decide(moved, "accept"), 409, "collection_request_not_bookable")
        self.assertEqual((self.list().data[0]["entry_name"], self.list().data[0]["free_pieces"]), ("Drill", None))

        self.assertEqual(self.decide(moved, "decline").status_code, 200)

    def test_an_expired_request_can_not_be_decided(self):
        loan_request, token = self.asked()
        LoanRequestItem.objects.update(starts_on=self.day(-5), ends_on=self.day(-2))

        self.assertEqual(self.status(token).data["state"], "expired")
        for action in ("accept", "decline"):
            self.assert_refused_without_change(
                loan_request, self.decide(loan_request, action), 409, "collection_request_closed")

    def test_a_period_that_has_begun_can_still_be_accepted(self):
        loan_request, _ = self.asked()
        LoanRequestItem.objects.update(starts_on=self.day(-1))

        self.assertEqual(self.decide(loan_request, "accept").status_code, 200)
        self.assertEqual(Reservation.objects.get().starts_on, self.today)

    def test_open_requests_come_first(self):
        declined, _ = self.asked(start=1, end=1)
        later, _ = self.asked(start=9, end=9)
        sooner, _ = self.asked(start=5, end=5)
        self.decide(declined, "decline")

        self.assertEqual([item["uuid"] for item in self.list().data], [str(item.pk) for item in (sooner, later, declined)])

    def test_only_finished_requests_can_be_deleted(self):
        loan_request, token = self.asked()
        url = self.url(self.collection, f"requests/{loan_request.pk}/")
        self.assert_code(self.as_user(self.owner).delete(url), 409, "collection_request_not_finished")
        self.decide(loan_request, "accept")
        self.assert_code(self.as_user(self.owner).delete(url), 409, "collection_request_not_finished")
        Reservation.objects.update(cancelled_at=timezone.now())

        self.assertEqual(self.as_user(self.owner).delete(url).status_code, 204)
        self.assertEqual(self.status(token).status_code, 404)


class StatusPageTests(LoanRequestTestCase):
    def test_shows_nothing_private(self):
        loan_request, token = self.asked()
        self.decide(loan_request, "accept", answer="See you")

        response = self.status(token)

        self.assertEqual(set(response.json()), {
            "items", "needs_everything", "state", "answer", "created_at", "retention_days",
            "entry_name", "quantity", "starts_on", "ends_on",
        })
        [item] = response.json()["items"]
        self.assertEqual(set(item), {"entry_name", "identifier", "room", "quantity", "starts_on", "ends_on", "state"})
        # Empty while the public page publishes neither.
        self.assertEqual((item["identifier"], item["room"]), (None, []))
        body = response.content.decode()
        for private in ("Anna", "anna@example.org", "123 456", "shelf", self.owner.username, self.area.name,
                        self.shelf.name, self.inventory.name, str(self.drill.uuid), self.drill.identifier,
                        self.collection.public_token):
            self.assertNotIn(private, body)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["X-Robots-Tag"], "noindex")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")

    def test_follows_the_booking(self):
        loan_request, token = self.asked(start=0, end=2)
        self.decide(loan_request, "accept")
        reservation = Reservation.objects.get()
        client = APIClient()
        client.force_authenticate(self.owner)

        loan = client.post(f"/api/loans/reservations/{reservation.pk}/lend/")
        self.assertEqual(loan.status_code, 201, loan.data)
        self.assertEqual(self.status(token).data["state"], "accepted")
        self.assertEqual(self.list().data[0]["state"], "lent")

        client.post(f"/api/loans/{loan.data['id']}/return/")
        self.assertEqual(self.status(token).data["state"], "returned")

    def test_shows_a_cancelled_reservation(self):
        loan_request, token = self.asked()
        self.decide(loan_request, "accept")
        Reservation.objects.update(cancelled_at=timezone.now())

        self.assertEqual(self.status(token).data["state"], "cancelled")

    def test_works_after_the_collection_became_private(self):
        _, token = self.asked()
        self.as_user(self.owner).delete(self.url(self.collection, "public/"))

        self.assertEqual(self.status(token).data["state"], "open")

    def test_only_an_open_request_can_be_withdrawn(self):
        loan_request, token = self.asked()
        self.assertEqual(self.visitor.delete(f"/api/collections/public-requests/{token}/").status_code, 204)
        self.assertFalse(LoanRequest.objects.filter(pk=loan_request.pk).exists())
        self.assertEqual(self.status(token).json(), NOT_FOUND_BODY)

        loan_request, token = self.asked()
        self.decide(loan_request, "accept")
        self.assert_code(
            self.visitor.delete(f"/api/collections/public-requests/{token}/"), 409, "collection_request_closed")
        self.assertTrue(LoanRequest.objects.filter(pk=loan_request.pk).exists())

    def test_unknown_links_and_the_disabled_module_give_404(self):
        _, token = self.asked()
        self.assertEqual(self.status("unknown").json(), NOT_FOUND_BODY)
        self.set_modules("loans")
        self.assertEqual(self.status(token).status_code, 404)


class DeletionTests(LoanRequestTestCase):
    def run_job(self, days_later=0):
        """Run the job, as if the requests finished so far had been closed that many days earlier."""
        for loan_request in LoanRequest.objects.filter(closed_at__isnull=False):
            loan_request.closed_at -= timedelta(days=days_later)
            loan_request.save()
        delete_old_requests()

    def exists(self, loan_request):
        return LoanRequest.objects.filter(pk=loan_request.pk).exists()

    def assert_deleted_after(self, loan_request, days):
        self.run_job()
        self.run_job(days - 1)
        self.assertTrue(self.exists(loan_request))
        self.run_job(1)
        self.assertFalse(self.exists(loan_request))

    def test_the_job_is_registered(self):
        self.assertIn(delete_old_requests, [item.job for item in get_module_daily_jobs()])

    def test_declined(self):
        loan_request, _ = self.asked()
        self.decide(loan_request, "decline")
        self.assert_deleted_after(loan_request, 30)

    def test_the_time_the_visitor_was_told_counts(self):
        self.set_requests(request_retention_days=7)
        loan_request, _ = self.asked()
        self.set_requests(request_retention_days=90)
        self.decide(loan_request, "decline")
        self.assert_deleted_after(loan_request, 7)

    def test_never_decided(self):
        loan_request, _ = self.asked()
        self.run_job()
        self.assertTrue(self.exists(loan_request))
        LoanRequestItem.objects.update(starts_on=self.day(-9), ends_on=self.day(-9))
        self.assert_deleted_after(loan_request, 30)

    def test_cancelled(self):
        loan_request, _ = self.asked()
        self.decide(loan_request, "accept")
        Reservation.objects.update(cancelled_at=timezone.now())
        self.assert_deleted_after(loan_request, 30)

    def test_kept_while_lent_out_and_deleted_after_the_return(self):
        loan_request, _ = self.asked()
        self.decide(loan_request, "accept")
        loan = Loan.objects.create(entry=self.drill, lent_by=self.owner)
        Reservation.objects.update(loan=loan)
        LoanRequestItem.objects.update(starts_on=self.day(-400), ends_on=self.day(-390))
        self.run_job()
        loan_request.refresh_from_db()
        self.assertIsNone(loan_request.closed_at)

        loan.returned_at = timezone.now()
        loan.save()
        self.assert_deleted_after(loan_request, 30)

    def test_runs_while_the_modules_are_disabled(self):
        declined, _ = self.asked()
        self.decide(declined, "decline")
        accepted, _ = self.asked()
        self.decide(accepted, "accept")
        self.set_modules()

        self.assert_deleted_after(declined, 30)
        # Nobody knows whether the entry is back, so it takes much longer.
        LoanRequestItem.objects.update(ends_on=self.day(-180))
        self.run_job()
        self.assertTrue(self.exists(accepted))
        LoanRequestItem.objects.update(ends_on=self.day(-181))
        self.run_job()
        self.assertFalse(self.exists(accepted))

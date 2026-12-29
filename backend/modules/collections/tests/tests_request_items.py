from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import Notification
from inventory.models import Inventory, InventoryEntry
from modules.loans.models import Loan, Reservation
from modules.loans.tests.simultaneous import run_simultaneously

from ..loan_requests import MAX_ITEMS, delete_old_requests
from ..models import LoanRequest, LoanRequestItem
from ..public import RequestThrottle
from .tests_loan_requests import LoanRequestTestCase


class SeveralItemsTestCase(LoanRequestTestCase):
    """The collection has 3 drills and a box."""

    def wanted(self, entry, start=2, end=4, quantity=1):
        return {
            "entry": str(self.public_id(entry)), "quantity": quantity,
            "starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat(),
        }

    def ask_for(self, *items, url=None, **changes):
        self.collection.refresh_from_db()
        body = {key: value for key, value in self.form(**changes).items() if key not in ("starts_on", "ends_on")}
        return self.visitor.post(
            url or f"/api/collections/public/{self.collection.public_token}/requests/", {**body, "items": items}, format="json",
        )

    def asked_for(self, *items, **changes):
        response = self.ask_for(*items, **changes)
        self.assertEqual(response.status_code, 201, response.data)
        return LoanRequest.objects.latest("created_at"), response.data["token"]

    def ids(self, loan_request):
        return list(loan_request.items.values_list("pk", flat=True))

    def reserve(self, entry, start, end, quantity=1):
        return Reservation.objects.create(
            entry=entry, reserved_by=self.member, quantity=quantity, starts_on=self.day(start), ends_on=self.day(end),
        )

    def states(self, data):
        return data["state"], [item["state"] for item in data["items"]]


class AskForSeveralTests(SeveralItemsTestCase):
    def test_each_item_has_its_own_period(self):
        loan_request, token = self.asked_for(self.wanted(self.drill, 2, 4, quantity=2), self.wanted(self.box, 8, 9, quantity=5))

        self.assertEqual((loan_request.name, loan_request.needs_everything), ("Anna Example", False))
        self.assertEqual(
            list(loan_request.items.values_list("entry", "entry_name", "quantity", "starts_on", "ends_on")),
            # A box is one piece.
            [(self.drill.pk, "Drill", 2, self.day(2), self.day(4)), (self.box.pk, "Bits", 1, self.day(8), self.day(9))],
        )
        data = self.status(token).data
        self.assertEqual(self.states(data), ("open", ["open", "open"]))
        # The fields for a single entry have no answer now.
        self.assertEqual({data[name] for name in ("entry_name", "quantity", "starts_on", "ends_on")}, {None})

    def test_one_notification_for_all_items(self):
        self.asked_for(self.wanted(self.drill), self.wanted(self.drill, 8, 9), self.wanted(self.box))

        notification = Notification.objects.get()
        self.assertEqual(notification.title, "New request for 3 items")
        self.assertNotIn("Anna", str(Notification.objects.values()))

    def test_invalid_items(self):
        RequestThrottle.rate, rate = "100/hour", RequestThrottle.rate
        self.addCleanup(setattr, RequestThrottle, "rate", rate)
        valid = self.wanted(self.drill)
        for name, items in {
            "none": [], "too many": [valid] * (MAX_ITEMS + 1), "past": [valid, self.wanted(self.box, -3, 1)],
            "reversed": [self.wanted(self.box, 4, 3)], "too long": [self.wanted(self.box, 1, 91)],
            "no pieces": [self.wanted(self.drill, quantity=0)], "no entry": [{**valid, "entry": None}],
        }.items():
            with self.subTest(name):
                self.assert_code(self.ask_for(*items), 400, "validation_error")
        self.assert_code(self.ask_for(valid, homepage="https://example.org"), 400, "validation_error")
        self.assertFalse(LoanRequest.objects.exists())
        self.asked_for(*[valid] * MAX_ITEMS)

    def test_an_entry_that_is_hidden_by_now(self):
        items = [self.wanted(self.drill), self.wanted(self.box)]
        self.collection.items.filter(entry=self.box).update(hidden=True)

        response = self.ask_for(*items)

        self.assert_code(response, 400, "collection_entry_not_found")
        self.assertEqual(response.json()["params"], {"items": [{"index": 1}]})
        self.assertFalse(LoanRequest.objects.exists())

    def test_closed_when_requests_are_off(self):
        item = self.wanted(self.drill)
        self.assertEqual(self.ask_for(item, url="/api/collections/public/unknown/requests/").status_code, 404)
        self.set_requests(requests_enabled=False)
        self.assertEqual(self.ask_for(item).status_code, 404)

    def test_both_ways_to_ask_share_the_limit(self):
        for _ in range(5):
            self.ask()
            self.ask_for(self.wanted(self.drill))
        self.assertEqual(self.ask_for(self.wanted(self.drill)).status_code, 429)
        self.assertEqual(self.ask().status_code, 429)

    def test_what_is_taken_is_named_without_details_if_the_owner_allows_it(self):
        self.reserve(self.box, 3, 3)
        items = [self.wanted(self.drill, 2, 4, 2), self.wanted(self.box), self.wanted(self.drill, 4, 5, 2), self.wanted(self.drill, 6, 7, 3)]
        self.assertEqual(self.ask_for(*items).status_code, 201)

        for period_info in ("check", "calendar"):
            with self.subTest(period_info):
                self.set_requests(period_info=period_info)
                response = self.ask_for(*items)
                self.assert_code(response, 409, "collection_request_period_taken")
                # The third one needs a fourth drill on day 4.
                self.assertEqual(response.json()["params"], {
                    "items": [{"index": 1, "name": "Bits"}, {"index": 2, "name": "Drill"}],
                })
        self.assertEqual(LoanRequest.objects.count(), 1)


class DecideOnSeveralTests(SeveralItemsTestCase):
    def test_accepting_everything(self):
        loan_request, token = self.asked_for(self.wanted(self.drill, quantity=2), self.wanted(self.box, 8, 9))

        response = self.decide(loan_request, "accept", answer="Come by")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.states(response.data), ("accepted", ["accepted", "accepted"]))
        self.assertEqual(
            list(Reservation.objects.order_by("pk").values_list("entry", "quantity", "starts_on", "reserved_by", "notes")),
            [(self.drill.pk, 2, self.day(2), self.owner.pk, "Requested by Anna Example"),
             (self.box.pk, 1, self.day(8), self.owner.pk, "Requested by Anna Example")],
        )
        self.assertEqual(self.states(self.status(token).data), ("accepted", ["accepted", "accepted"]))

    def test_accepting_a_part_declines_the_rest(self):
        loan_request, token = self.asked_for(self.wanted(self.drill), self.wanted(self.box))

        response = self.decide(loan_request, "accept", items=self.ids(loan_request)[1:])

        self.assertEqual(self.states(response.data), ("accepted", ["declined", "accepted"]))
        self.assertEqual(Reservation.objects.get().entry, self.box)
        self.assertEqual(self.states(self.status(token).data), ("accepted", ["declined", "accepted"]))
        self.assert_code(self.decide(loan_request, "accept"), 409, "collection_request_closed")

    def test_items_must_be_of_this_request(self):
        other, _ = self.asked_for(self.wanted(self.drill))
        loan_request, _ = self.asked_for(self.wanted(self.drill), self.wanted(self.box))
        first = self.ids(loan_request)[0]
        for items in ([], self.ids(other), [first, first], ["x"]):
            with self.subTest(items):
                self.assert_refused_without_change(
                    loan_request, self.decide(loan_request, "accept", items=items), 400, "validation_error")

    def test_someone_who_needs_everything_gets_all_or_nothing(self):
        loan_request, token = self.asked_for(self.wanted(self.drill), self.wanted(self.box), needs_everything=True)
        self.assertTrue(self.status(token).data["needs_everything"])

        self.assert_refused_without_change(
            loan_request, self.decide(loan_request, "accept", items=self.ids(loan_request)[:1]),
            409, "collection_request_all_or_nothing")
        self.assertEqual(self.decide(loan_request, "accept").status_code, 200)

    def test_nothing_is_booked_if_a_chosen_item_is_taken(self):
        loan_request, _ = self.asked_for(self.wanted(self.drill), self.wanted(self.box))
        self.reserve(self.box, 3, 3)

        response = self.decide(loan_request, "accept")

        self.assert_refused_without_change(loan_request, response, 409, "entries_not_available")
        self.assertEqual(
            [(item["index"], item["name"], item["available"]) for item in response.data["params"]["items"]], [(1, "Bits", 0)])
        self.assertEqual(Reservation.objects.count(), 1)
        self.assertEqual(self.decide(loan_request, "accept", items=self.ids(loan_request)[:1]).status_code, 200)

    def test_the_list_counts_the_items_of_a_request_together(self):
        self.asked_for(self.wanted(self.drill, 2, 4, 2), self.wanted(self.drill, 4, 6, 2), self.wanted(self.box))

        [data] = self.list().data

        self.assertEqual([item["free_pieces"] for item in data["items"]], [3, 1, 1])
        self.assertEqual((data["can_accept"], data["free_pieces"], data["entry_name"]), (True, None, None))

    def test_an_item_that_can_not_be_booked_any_more(self):
        part, _ = self.asked_for(self.wanted(self.drill), self.wanted(self.box))
        everything, _ = self.asked_for(self.wanted(self.drill), self.wanted(self.box), needs_everything=True)
        InventoryEntry.objects.filter(pk=self.box.pk).delete()

        listed = {data["uuid"]: data for data in self.list().data}
        self.assertEqual([item["can_accept"] for item in listed[str(part.pk)]["items"]], [True, False])
        self.assertEqual([listed[str(item.pk)]["can_accept"] for item in (part, everything)], [True, False])
        for loan_request in (part, everything):
            self.assert_refused_without_change(
                loan_request, self.decide(loan_request, "accept"), 409, "collection_request_not_bookable")
        self.assertEqual(self.decide(part, "accept", items=self.ids(part)[:1]).status_code, 200)

    def test_an_item_whose_days_are_over_does_not_close_the_request(self):
        loan_request, token = self.asked_for(self.wanted(self.drill), self.wanted(self.box, 8, 9))
        loan_request.items.filter(entry=self.drill).update(starts_on=self.day(-5), ends_on=self.day(-3))

        self.assertEqual(self.states(self.status(token).data), ("open", ["expired", "open"]))
        self.assertEqual(self.as_user(self.owner).get("/api/collections/").data[0]["open_request_count"], 1)
        self.assert_refused_without_change(
            loan_request, self.decide(loan_request, "accept"), 409, "collection_request_not_bookable")
        self.assertEqual(self.decide(loan_request, "accept", items=self.ids(loan_request)[1:]).status_code, 200)

    def test_only_one_of_two_people_accepts(self):
        first, _ = self.asked_for(self.wanted(self.drill, quantity=3), self.wanted(self.box))
        second, _ = self.asked_for(self.wanted(self.box), self.wanted(self.drill, 8, 9))
        owner = self.as_user(self.owner)
        for pair, status in (((first, second), "entries_not_available"), ((first, first), "collection_request_closed")):
            with self.subTest(status):
                urls = [self.url(self.collection, f"requests/{loan_request.pk}/accept/") for loan_request in pair]
                responses, count = run_simultaneously(
                    *[lambda url=url: owner.post(url) for url in urls],
                    afterwards=Reservation.objects.count,
                )
                self.assertEqual(sorted(getattr(response, "status_code", 0) for response in responses), [200, 409], responses)
                refused = next(response for response in responses if response.status_code == 409)
                self.assertEqual(refused.data["code"], status)
                self.assertEqual(count, 2)

    def test_queries_do_not_grow_with_the_items(self):
        def queries():
            with CaptureQueriesContext(connection) as captured:
                self.list()
            return len(captured)

        declined, _ = self.asked_for(self.wanted(self.drill), self.wanted(self.box))
        self.decide(declined, "decline")
        few = queries()
        declined, _ = self.asked_for(*[self.wanted(self.drill)] * MAX_ITEMS)
        self.decide(declined, "decline")
        self.assertEqual(queries(), few)


class FollowSeveralTests(SeveralItemsTestCase):
    def setUp(self):
        super().setUp()
        self.loan_request, self.token = self.asked_for(self.wanted(self.drill, 0, 2), self.wanted(self.box, 0, 2))
        self.decide(self.loan_request, "accept")

    def exists(self):
        return LoanRequest.objects.filter(pk=self.loan_request.pk).exists()

    def run_job(self, days_later=0):
        LoanRequest.objects.filter(closed_at__isnull=False).update(closed_at=timezone.now() - timedelta(days=days_later))
        delete_old_requests()

    def test_kept_while_one_item_is_out(self):
        loan = Loan.objects.create(entry=self.box, lent_by=self.owner)
        Reservation.objects.filter(entry=self.box).update(loan=loan)
        Reservation.objects.filter(entry=self.drill).update(cancelled_at=timezone.now())
        self.assertEqual(self.states(self.list().data[0]), ("lent", ["cancelled", "lent"]))
        # Visitors don't learn when it is picked up.
        self.assertEqual(self.states(self.status(self.token).data), ("accepted", ["cancelled", "accepted"]))
        url = self.url(self.collection, f"requests/{self.loan_request.pk}/")
        self.assert_code(self.as_user(self.owner).delete(url), 409, "collection_request_not_finished")
        self.run_job()
        self.run_job(400)
        self.assertTrue(self.exists())

        Loan.objects.update(returned_at=timezone.now())
        self.assertEqual(self.states(self.status(self.token).data), ("returned", ["cancelled", "returned"]))
        self.run_job()
        self.run_job(29)
        self.assertTrue(self.exists())
        self.run_job(30)
        self.assertFalse(self.exists())
        self.assertFalse(LoanRequestItem.objects.exists())

    def test_without_the_loans_module_the_last_accepted_item_counts(self):
        self.set_modules()
        self.loan_request.items.filter(entry=self.drill).update(ends_on=self.day(-181))
        self.run_job()
        self.assertTrue(self.exists())
        self.loan_request.items.filter(entry=self.box).update(ends_on=self.day(-181))
        self.run_job()
        self.assertFalse(self.exists())


class RequestItemMigrationTests(TransactionTestCase):
    def test_every_old_request_gets_one_item(self):
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(
            MigrationExecutor(connection).loader.graph.leaf_nodes()))
        executor = MigrationExecutor(connection)
        before = [("collections", "0004_request_period_info")]
        executor.migrate(before)
        apps = executor.loader.project_state(before).apps
        # The tables of the inventory stay as they are now, so these two come from the current models.
        inventory = Inventory.objects.create(name="Old")
        entry = InventoryEntry.objects.create(name="Drill", inventory=inventory, type="article")
        collection = apps.get_model("collections", "Collection").objects.create(inventory_id=inventory.pk, name="Old")
        today = timezone.localdate()
        for number, fields in enumerate(({"entry_id": entry.pk, "booking_reference": "7", "status": "accepted"}, {"entry_id": None})):
            apps.get_model("collections", "LoanRequest").objects.create(
                collection=collection, entry_name="Drill", quantity=number + 1, starts_on=today, ends_on=today, name="Anna",
                email="anna@example.org", token_hash=f"t{number}", retention_days=30, **fields,
            )

        after = [("collections", "0006_remove_request_entry")]
        executor = MigrationExecutor(connection)
        executor.migrate(after)

        items = executor.loader.project_state(after).apps.get_model("collections", "LoanRequestItem").objects
        self.assertEqual(
            list(items.order_by("quantity").values_list(
                "request__token_hash", "request__status", "entry", "entry_name", "quantity", "starts_on", "booking_reference")),
            [("t0", "accepted", entry.pk, "Drill", 1, today, "7"), ("t1", "open", None, "Drill", 2, today, "")],
        )

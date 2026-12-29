from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings, Notification
from inventory.models import InventoryEntry
from modules.daily_jobs import get_module_daily_jobs
from modules.loans.tests.simultaneous import run_simultaneously
from test_support import notification_events

from ..models import Hold, KitOffer, Offer, PurchaseRequest, Sale, SalesSettings
from ..purchase_requests import (
    MAX_ITEMS,
    MAX_OPEN_REQUESTS,
    RequestThrottle,
    delete_old_requests,
)
from .tests_public import PublicTestCase

CONTACT = {"name": "Robin  Example", "email": "robin@example.org", "contact": "555", "message": "Hello"}


class RequestTestCase(PublicTestCase):
    """Visitors can ask for the clamps, 8 of 10 for 5 € each, and for the kit of 2 clamps and a saw for 40 €."""

    def setUp(self):
        super().setUp()
        RequestThrottle.rate, rate = "1000/hour", RequestThrottle.rate
        self.addCleanup(setattr, RequestThrottle, "rate", rate)
        self.publish()
        self.configure(requests_enabled=True)

    def configure(self, **settings):
        response = self.as_user(self.user).patch(self.url(), settings, format="json")
        self.assertEqual(response.status_code, 200, response.content)

    def clamp(self, quantity=1, **fields):
        return {"offer": str(Offer.objects.get(entry=self.article).public_id), "quantity": quantity, **fields}

    def bench(self, quantity=1, **fields):
        return {"kit": str(KitOffer.objects.get().public_id), "quantity": quantity, **fields}

    def ask(self, *items, **fields):
        token = SalesSettings.objects.get().public_token
        return self.visitor.post(
            f"/api/sales/public/{token}/requests/", {"items": items or [self.clamp()], **CONTACT, **fields}, format="json",
        )

    def asked(self, *items, **fields):
        """The request and the visitor's token."""
        response = self.ask(*items, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        token = response.json()["token"]
        return PurchaseRequest.objects.get(token_hash=PurchaseRequest.hash_token(token)), token

    def status(self, token):
        return self.visitor.get(f"/api/sales/public-requests/{token}/")

    def states(self, token):
        data = self.status(token).json()
        return data["state"], [item["state"] for item in data["items"]]

    def answer(self, found, verb="accept", user=None, **data):
        return self.as_user(user or self.user).post(f"/api/sales/requests/{found.pk}/{verb}/", data, format="json")

    def accepted(self, *items, **fields):
        found, token = self.asked(*items, **fields)
        response = self.answer(found)
        self.assertEqual(response.status_code, 200, response.content)
        return found, token

    def ids(self, found):
        return [item.pk for item in found.items.all()]

    def requests(self, user=None):
        return self.as_user(user or self.user).get(self.url("requests/"))

    def assertRefused(self, response, status, code, items=None):
        self.assertError(response, status, code)
        if items is not None:
            self.assertEqual(response.json()["params"]["items"], items)


class AskTests(RequestTestCase):
    def test_a_request_keeps_the_offer_as_it_was(self):
        found, token = self.asked(self.clamp(2, amount="4.50"), self.bench(), needs_everything=True)
        self.offer(price="9", stock_number=2)
        self.assertEqual((found.name, found.email, found.retention_days, found.members_told), (
            "Robin Example", "robin@example.org", 30, False,
        ))
        [listed] = self.requests().json()
        self.assertEqual([
            (item["entry_name"], item["quantity"], item["asking_price"], item["amount"], item["agreed_price"], item["currency"])
            for item in listed["items"]
        ], [("Clamp", 2, "5.00", "4.50", "4.50", "EUR"), ("Bench", 1, "40.00", None, "40.00", "EUR")])
        self.assertEqual(self.states(token), ("open", ["open", "open"]))

    def test_the_private_link_shows_no_contact_data(self):
        _, token = self.asked()
        response = self.status(token)
        self.assertEqual(response.json().keys(), {
            "items", "needs_everything", "state", "answer", "created_at", "retention_days",
        })
        self.assertEqual(response.json()["items"], [{
            "entry_name": "Clamp", "quantity": 1, "asking_price": "5.00", "amount": None, "currency": "EUR", "state": "open",
        }])
        self.assertEqual((response["Cache-Control"], response["Referrer-Policy"]), ("private, no-store", "no-referrer"))
        self.assertEqual(self.status("wrong").status_code, 404)
        self.assertFalse(PurchaseRequest.objects.filter(token_hash=token).exists())

    def test_the_notification_has_no_contact_data(self):
        self.asked()
        [notification] = Notification.objects.all()
        self.assertEqual((notification.user, notification.title), (self.user, "New request for Clamp"))
        for secret in ("Robin", "robin@", "555", "Hello"):
            self.assertNotIn(secret, f"{notification.title}{notification.message}{notification.metadata}")

    def test_everyone_who_decides_is_notified_once(self):
        self.configure(members_decide=True)
        self.asked(self.clamp(), self.bench())
        self.assertEqual({(each.user, each.title) for each in Notification.objects.all()}, {
            (self.user, "New request for 2 items"), (self.member, "New request for 2 items"),
        })
        self.assertEqual(Notification.objects.count(), 2)

    def test_the_inventory_only_hears_about_it_if_the_members_decide(self):
        with notification_events() as events:
            self.asked()
            self.configure(members_decide=True)
            self.asked()
            self.asked(self.clamp(), self.bench())
        self.assertEqual({event.kind for event in events}, {"purchase_request"})
        self.assertEqual([(event.inventory, event.entry and event.entry.name, len(event.created)) for event in events], [
            (None, None, 1), (self.inventory, "Clamp", 2), (self.inventory, None, 2),
        ])

    def test_an_amount_is_needed_only_without_a_price(self):
        self.offer(price=None)
        self.assertRefused(self.ask(self.bench(), self.clamp()), 400, "sales_amount_required", [{"index": 1}])
        found, _ = self.asked(self.clamp(amount="0"))
        self.assertEqual(found.items.get().amount, 0)
        self.offer(price="0")
        found, _ = self.asked(self.clamp(amount="3"))
        item = found.items.get()
        self.assertEqual((item.asking_price, item.amount, item.currency), (0, None, ""))

    def test_what_is_not_on_the_page_is_refused(self):
        hidden = Offer.objects.create(entry=self.saw, inventory=self.inventory, only_in_kits=True)
        items = [self.clamp(), {"offer": str(hidden.public_id)}]
        self.assertRefused(self.ask(*items), 409, "sales_request_offer_gone", [{"index": 1}])
        kit = self.bench()
        self.client.delete(self.kit_url())
        self.assertRefused(self.ask(kit), 409, "sales_request_offer_gone", [{"index": 0}])

    def test_the_number_of_pieces_is_limited_to_what_the_page_shows(self):
        self.hold_kit()
        self.assertRefused(self.ask(self.clamp(7)), 409, "sales_not_enough_pieces", [{"index": 0, "available": 6}])
        self.assertEqual(self.ask(self.clamp(6)).status_code, 201)
        # Everything is held: they can still ask, in case the sale doesn't happen.
        self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 6}, format="json")
        self.assertEqual(self.ask(self.clamp(8)).status_code, 201)

    def test_invalid_requests_are_refused(self):
        invalid = (
            {"name": ""}, {"email": "robin"}, {"homepage": "x"}, {"message": "x" * 1001}, {"items": []},
            {"items": [self.clamp(), self.clamp(2)]}, {"items": [self.clamp(0)]}, {"items": [{"quantity": 1}]},
            {"items": [self.clamp() | self.bench()]}, {"items": [self.clamp(amount="-1")]},
            {"items": [self.clamp()] * (MAX_ITEMS + 1)},
        )
        for changes in invalid:
            with self.subTest(changes):
                self.assertEqual(self.ask(**changes).status_code, 400)
        self.assertFalse(PurchaseRequest.objects.exists())

    def test_only_while_the_owner_allows_it(self):
        self.assertEqual(self.seen()["requests"], {"members_decide": False, "retention_days": 30})
        self.configure(requests_enabled=False)
        self.assertIsNone(self.seen()["requests"])
        self.assertEqual(self.ask().status_code, 404)
        self.client.delete(self.url("public/"))
        response = self.client.patch(self.url(), {"requests_enabled": True}, format="json")
        self.assertRefused(response, 409, "sales_requests_unavailable")

    def test_a_page_without_a_currency_takes_no_requests(self):
        SalesSettings.objects.update(currency="", requests_enabled=False)
        response = self.client.patch(self.url(), {"requests_enabled": True}, format="json")
        self.assertRefused(response, 400, "sales_currency_required")
        self.configure(requests_enabled=True, currency="CHF")

    def test_a_flood_is_limited(self):
        RequestThrottle.rate = "2/hour"
        self.assertEqual([self.ask().status_code for _ in range(3)], [201, 201, 429])
        first = PurchaseRequest.objects.first()
        RequestThrottle.rate = "1000/hour"
        PurchaseRequest.objects.bulk_create(
            PurchaseRequest(inventory=self.inventory, name="x", email="x@example.org", token_hash=str(index), retention_days=7)
            for index in range(MAX_OPEN_REQUESTS - 2)
        )
        self.assertRefused(self.ask(), 409, "sales_requests_full")
        self.assertEqual(PurchaseRequest.objects.count(), MAX_OPEN_REQUESTS)
        # An expired one no longer counts.
        PurchaseRequest.objects.filter(pk=first.pk).update(created_at=timezone.now() - timedelta(days=60))
        self.assertEqual(self.ask().status_code, 201)

    def test_withdrawing(self):
        found, token = self.asked()
        url = f"/api/sales/public-requests/{token}/"
        self.assertEqual(self.visitor.delete(url).status_code, 204)
        self.assertEqual(self.status(token).status_code, 404)
        found, token = self.accepted()
        self.assertRefused(self.visitor.delete(f"/api/sales/public-requests/{token}/"), 409, "sales_request_closed")
        self.assertTrue(PurchaseRequest.objects.filter(pk=found.pk).exists())


class DecideTests(RequestTestCase):
    def test_accepting_holds_and_the_rest_is_declined(self):
        found, token = self.asked(self.clamp(3), self.bench())
        response = self.answer(found, items=self.ids(found)[:1], answer="Come on Tuesday")
        self.assertEqual(response.json()["state"], "held")
        self.assertEqual(self.states(token), ("held", ["held", "declined"]))
        self.assertEqual(self.status(token).json()["answer"], "Come on Tuesday")
        [hold] = self.state()["offer"]["holds"]
        self.assertEqual((hold["quantity"], hold["note"], hold["is_requested"]), (3, "", True))
        self.assertNotIn("Robin", self.client.get(f"/api/sales/entries/{self.article.pk}/").content.decode())

    def test_several_articles_and_kits_are_held_together_or_not_at_all(self):
        # Kits of 2 clamps each: 3 kits leave 2 clamps.
        found, token = self.asked(self.bench(3), self.clamp(3))
        response = self.answer(found)
        self.assertRefused(response, 409, "sales_request_not_available", [{"index": 1, "available": 2}])
        self.assertFalse(Hold.objects.exists())
        self.assertEqual(self.states(token), ("open", ["open", "open"]))
        self.assertEqual(self.answer(found, items=self.ids(found)[:1]).status_code, 200)
        self.assertEqual(Hold.objects.get().kit_offer_id, self.kit.pk)

    def test_everything_together(self):
        found, _ = self.asked(self.clamp(), self.bench(), needs_everything=True)
        self.assertRefused(self.answer(found, items=self.ids(found)[:1]), 409, "sales_request_all_or_nothing")
        self.assertEqual(self.answer(found).status_code, 200)
        self.assertEqual(Hold.objects.count(), 2)

    def test_items_of_other_requests_are_refused(self):
        found, _ = self.asked()
        other, _ = self.asked()
        for ids in (self.ids(other), self.ids(found) * 2, []):
            with self.subTest(ids):
                self.assertEqual(self.answer(found, items=ids).status_code, 400)

    def test_a_decision_is_final(self):
        found, token = self.asked()
        self.assertEqual(self.answer(found, "decline", answer="Sorry").json()["state"], "declined")
        self.assertRefused(self.answer(found), 409, "sales_request_closed")
        self.assertEqual((self.states(token), self.status(token).json()["answer"]), (("declined", ["declined"]), "Sorry"))
        found, token = self.asked()
        PurchaseRequest.objects.filter(pk=found.pk).update(created_at=timezone.now() - timedelta(days=60))
        self.assertRefused(self.answer(found), 409, "sales_request_closed")
        self.assertEqual(self.states(token), ("expired", ["expired"]))

    def test_the_last_piece_goes_to_one_of_two(self):
        self.set_quantity(3)
        first, _ = self.asked()
        second, _ = self.asked()
        client = self.as_user(self.user)
        for pair, code in (((first, second), "sales_request_not_available"), ((first, first), "sales_request_closed")):
            with self.subTest(code):
                responses, count = run_simultaneously(
                    *[lambda pk=found.pk: client.post(f"/api/sales/requests/{pk}/accept/") for found in pair],
                    afterwards=Hold.objects.count,
                )
                self.assertEqual(sorted(getattr(each, "status_code", 0) for each in responses), [200, 409], responses)
                self.assertEqual(next(each for each in responses if each.status_code == 409).data["code"], code)
                self.assertEqual(count, 1)

    def test_a_request_is_either_withdrawn_or_accepted(self):
        found, token = self.asked()
        client = self.as_user(self.user)
        responses, left = run_simultaneously(
            lambda: self.visitor.delete(f"/api/sales/public-requests/{token}/"),
            lambda: client.post(f"/api/sales/requests/{found.pk}/accept/"),
            afterwards=lambda: (PurchaseRequest.objects.count(), Hold.objects.count()),
        )
        withdrawn, accepted = (getattr(each, "status_code", 0) for each in responses)
        self.assertIn((withdrawn, accepted, left), [(204, 404, (0, 0)), (409, 200, (1, 1))], responses)

    def test_the_list_says_what_can_be_held(self):
        self.asked(self.clamp(2), self.bench())
        self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 5}, format="json")
        [listed] = self.requests().json()
        self.assertEqual([(item["for_sale"], item["available"]) for item in listed["items"]], [(8, 3), (3, 1)])
        self.client.delete(self.kit_url())
        self.offer(price="5", only_in_kits=True)
        [listed] = self.requests().json()
        self.assertEqual([(item["for_sale"], item["available"]) for item in listed["items"]], [(10, 0), (None, None)])

    def test_the_list_starts_with_the_one_that_waits_longest(self):
        held, _ = self.accepted()
        first, _ = self.asked()
        second, _ = self.asked()
        declined, _ = self.asked()
        self.answer(declined, "decline")
        self.assertEqual([each["uuid"] for each in self.requests().json()], [
            str(found.pk) for found in (first, second, held, declined)
        ])

    def test_queries_do_not_grow_with_the_requests(self):
        def queries():
            with CaptureQueriesContext(connection) as captured:
                self.requests()
            return len(captured)

        self.accepted(self.clamp(), self.bench())
        self.asked(self.clamp(), self.bench())
        before = queries()
        for _ in range(3):
            self.asked(self.clamp(), self.bench())
        self.accepted(self.clamp())
        self.assertEqual(queries(), before)

    def test_declining_what_is_sold_out(self):
        _single, single_token = self.asked()
        both, both_token = self.asked(self.clamp(), self.bench())
        _everything, everything_token = self.asked(self.clamp(), self.bench(), needs_everything=True)
        _kit, kit_token = self.asked(self.bench())
        url = self.url("requests/decline-item/")
        self.assertEqual(self.client.post(url, {"entry": self.article.pk}, format="json").status_code, 204)
        self.assertEqual([self.states(token) for token in (single_token, both_token, everything_token, kit_token)], [
            ("declined", ["declined"]), ("open", ["declined", "open"]), ("declined", ["declined", "declined"]), ("open", ["open"]),
        ])
        self.assertEqual(self.answer(both).status_code, 200)
        self.assertEqual(self.states(both_token), ("held", ["declined", "held"]))
        self.assertEqual(self.client.post(url, {"kit_id": self.kit.pk}, format="json").status_code, 204)
        self.assertEqual([self.states(token)[0] for token in (both_token, kit_token)], ["held", "declined"])
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 400)


class HeldTests(RequestTestCase):
    """What becomes of a request follows its holds, wherever they are sold or released."""

    def test_sold_in_two_steps(self):
        _found, token = self.accepted(self.clamp(3))
        hold = Hold.objects.get()
        self.sell_hold(hold.pk, 2, "5")
        [item] = self.requests().json()[0]["items"]
        self.assertEqual((item["state"], item["held_quantity"], item["sold_quantity"]), ("held", 1, 2))
        self.assertEqual(self.sell_hold(hold.pk, 1, "5").status_code, 201)
        self.assertEqual(self.states(token), ("sold", ["sold"]))
        self.assertEqual((self.quantity(), Sale.objects.count()), (7, 2))

    def test_a_sold_kit(self):
        _, token = self.accepted(self.bench())
        self.assertEqual(self.sell_hold(Hold.objects.get().pk).status_code, 201)
        self.assertEqual((self.states(token)[0], self.quantity()), ("sold", 8))

    def test_released(self):
        _, token = self.accepted()
        self.assertEqual(self.client.delete(f"/api/sales/holds/{Hold.objects.get().pk}/").status_code, 204)
        self.assertEqual(self.states(token), ("released", ["released"]))

    def test_a_deleted_or_moved_article_is_not_held_any_more(self):
        _, moved = self.accepted()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.assertEqual(self.states(moved), ("released", ["released"]))
        InventoryEntry.objects.filter(pk=self.article.pk).delete()
        self.assertEqual(self.states(moved), ("released", ["released"]))
        self.assertEqual(self.requests().status_code, 200)

    def test_only_those_who_decide_sell_or_release_it(self):
        self.configure(members_offer=True)
        self.accepted()
        url = f"/api/sales/holds/{Hold.objects.get().pk}/"
        client = self.as_user(self.member)
        self.assertRefused(client.delete(url), 403, "sales_deciders_only")
        self.assertRefused(client.post(f"{url}sell/", {"quantity": 1, "price": "5"}, format="json"), 403, "sales_deciders_only")
        # And the other way round.
        self.configure(members_offer=False, members_decide=True)
        self.assertEqual(self.as_user(self.member).post(
            f"{url}sell/", {"quantity": 1, "price": "5"}, format="json",
        ).status_code, 201)


class AccessTests(RequestTestCase):
    def calls(self, found):
        return (
            ("get", self.url("requests/")),
            ("post", self.url("requests/decline-item/")),
            ("post", f"/api/sales/requests/{found.pk}/accept/"),
            ("post", f"/api/sales/requests/{found.pk}/decline/"),
            ("delete", f"/api/sales/requests/{found.pk}/"),
        )

    def test_nobody_else_sees_or_answers_requests(self):
        found, token = self.asked()
        for user, status in ((self.member, 403), (self.stranger, 404), (None, 403)):
            client = self.as_user(user) if user else self.visitor
            for method, url in self.calls(found):
                with self.subTest(user=user, url=url):
                    response = getattr(client, method)(url, {"entry": self.article.pk}, format="json")
                    self.assertIn(response.status_code, (status,) if user else (401, 403))
                    self.assertNotIn("robin@", response.content.decode())
        self.assertEqual(self.states(token)[0], "open")

    def test_members_see_only_what_visitors_were_told(self):
        before, _ = self.asked()
        self.configure(members_decide=True)
        after, _ = self.asked()
        self.assertEqual([each["uuid"] for each in self.requests(self.member).json()], [str(after.pk)])
        self.assertEqual(self.answer(before, user=self.member).status_code, 404)
        self.assertEqual(self.answer(after, user=self.member).status_code, 200)
        self.assertEqual(len(self.requests().json()), 2)

    def test_nobody_decides_without_an_owner(self):
        self.configure(members_decide=True)
        _found, _ = self.asked()
        self.inventory.users.remove(self.user)
        self.assertRefused(self.requests(self.member), 403, "sales_deciders_only")
        self.as_user(self.member).post(self.url("take-over/"), {"keep_link": True}, format="json")
        self.assertEqual(len(self.requests(self.member).json()), 1)
        self.assertFalse(SalesSettings.objects.get().requests_enabled)

    def test_nothing_while_the_module_is_disabled(self):
        _found, token = self.asked()
        InstanceSettings.objects.update(enabled_modules=["loans"])
        self.assertEqual((self.status(token).status_code, self.requests().status_code, self.ask_status()), (404, 404, 404))

    def ask_status(self):
        return self.visitor.post("/api/sales/public/x/requests/", {}, format="json").status_code


class RetentionTests(RequestTestCase):
    def run_job(self, days=0):
        """As if everything had been closed so many days earlier."""
        delete_old_requests()
        for found in PurchaseRequest.objects.exclude(closed_at=None):
            PurchaseRequest.objects.filter(pk=found.pk).update(closed_at=found.closed_at - timedelta(days=days))
        delete_old_requests()

    def test_finished_requests_are_deleted_after_the_time_the_visitor_was_told(self):
        declined, _ = self.asked()
        self.answer(declined, "decline")
        self.accepted(self.clamp())
        self.client.delete(f"/api/sales/holds/{Hold.objects.get().pk}/")
        self.accepted(self.clamp())
        self.sell_hold(Hold.objects.get().pk, 1, "5")
        expired, _ = self.asked()
        PurchaseRequest.objects.filter(pk=expired.pk).update(created_at=timezone.now() - timedelta(days=61))
        waiting, _ = self.asked()
        held, _ = self.accepted()
        self.configure(request_retention_days=90)
        self.run_job(29)
        self.assertEqual(PurchaseRequest.objects.count(), 6)
        InstanceSettings.objects.update(enabled_modules=[])
        self.run_job(1)
        self.assertEqual(set(PurchaseRequest.objects.all()), {waiting, held})
        # The sale stays, without a buyer.
        self.assertEqual(Sale.objects.count(), 1)

    def test_the_job_runs_every_day(self):
        self.assertIn(delete_old_requests, [job.job for job in get_module_daily_jobs()])

    def test_deleting_early_only_when_finished(self):
        found, _ = self.asked()
        url = f"/api/sales/requests/{found.pk}/"
        self.assertRefused(self.client.delete(url), 409, "sales_request_not_finished")
        self.answer(found)
        self.assertRefused(self.client.delete(url), 409, "sales_request_not_finished")
        self.client.delete(f"/api/sales/holds/{Hold.objects.get().pk}/")
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertFalse(PurchaseRequest.objects.exists())

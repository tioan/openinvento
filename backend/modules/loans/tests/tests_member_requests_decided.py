"""What becomes of requests of members: accepting, declining, handing out, notifications and the daily job."""

from datetime import timedelta
from unittest import mock

from django.utils import timezone

from account_auth.models import InventoryRole, Notification, UserAPIKey
from inventory.models import Inventory, InventoryEntry

from ..lending_provider import free_pieces
from ..member_requests import delete_old_requests
from ..models import Checklist, Loan, LoanCheck, Reservation, ReservationRequest
from .simultaneous import run_simultaneously
from .tests_member_requests import REQUESTS, MemberRequestTestCase

RESERVATIONS = "/api/loans/reservations/"


class DecisionTestCase(MemberRequestTestCase):
    def decide(self, how, pk, client=None, **data):
        return (client or self.client).post(f"{REQUESTS}{pk}/{how}/", data, format="json")

    def accept(self, pk, client=None, **data):
        """The accepted request, as the answer shows it."""
        response = self.decide("accept", pk, client, **data)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def reserved(self, *items, **options):
        """The ids of the reservations of a new request that was accepted."""
        found = self.accept(self.asked(*items, **options))
        return [pk for item in found["items"] for pk in item["reservations"]]

    def lend_out(self, *pks, client=None, **data):
        if len(pks) == 1:
            return (client or self.client).post(f"{RESERVATIONS}{pks[0]}/lend/", data, format="json")
        return (client or self.client).post(f"{RESERVATIONS}lend/", {"reservations": pks, **data}, format="json")

    def states(self, client=None):
        """The state of the only request, and those of its items."""
        [found] = self.listed(client or self.viewer)
        return found["state"], [item["state"] for item in found["items"]]


class AcceptTests(DecisionTestCase):
    def test_it_makes_reservations_of_the_member(self):
        pk = self.asked(self.box, (self.chairs, 2), kits=[self.kit], start=3, end=5, message="Secret")
        found = self.accept(pk, answer="Have fun")
        reservations = Reservation.objects.order_by("pk")
        self.assertEqual(
            [(item.entry.name, item.quantity) for item in reservations],
            [("Tent box", 1), ("Chair", 2), ("Chair", 4), ("Projector", 1)],
        )
        self.assertEqual(
            {(item.reserved_by, item.starts_on, item.ends_on) for item in reservations}, {(self.other, self.day(3), self.day(5))},
        )
        single, chairs, *of_kit = reservations
        self.assertEqual((single.kit_loan, chairs.kit_loan), (None, None))
        self.assertEqual({(item.kit_loan.kit, item.kit_loan.name) for item in of_kit}, {(self.kit, "Film night")})
        self.assertEqual(len({item.kit_loan_id for item in of_kit}), 1)
        self.assertEqual(
            [item["reservations"] for item in found["items"]], [[single.pk], [chairs.pk], [item.pk for item in of_kit]],
        )
        self.assertEqual((found["state"], found["answer"], found["can_decide"]), ("accepted", "Have fun", False))
        self.assertEqual(free_pieces(self.chairs, self.day(3), self.day(5)), 4)
        stored = ReservationRequest.objects.get()
        self.assertEqual((stored.decided_by, stored.closed_at), (self.user, None))
        self.assertNotIn("Secret", str(self.client.get(RESERVATIONS).data))

    def test_in_part(self):
        pk = self.asked(self.box, self.projector)
        [found] = self.listed()
        self.accept(pk, items=[found["items"][1]["id"]])
        self.assertEqual([item.entry for item in Reservation.objects.all()], [self.projector])
        self.assertEqual(self.states(), ("accepted", ["declined", "accepted"]))

    def test_everything_or_nothing(self):
        pk = self.asked(self.box, self.projector, needs_everything=True)
        [found] = self.listed()
        self.assert_error(self.decide("accept", pk, items=[found["items"][0]["id"]]), 409, "loan_request_all_or_nothing")
        self.assertEqual(self.states()[0], "open")
        self.accept(pk, items=[item["id"] for item in found["items"]])

    def test_items_of_something_else(self):
        other = self.stored(self.box)
        pk = self.asked(self.box)
        self.assertEqual(self.decide("accept", pk, items=[other.items.get().pk]).status_code, 400)
        self.assertEqual(self.decide("accept", pk, items=[]).status_code, 400)
        self.assertFalse(Reservation.objects.exists())

    def test_nothing_happens_if_something_was_taken(self):
        first, second = self.asked(self.box, self.projector), self.asked(self.projector)
        self.accept(second)
        response = self.decide("accept", first)
        self.assert_error(response, 409, "entries_not_available")
        self.assertEqual([item["name"] for item in response.data["params"]["items"]], ["Projector"])
        self.assertEqual(Reservation.objects.count(), 1)
        [waiting] = [found for found in self.listed() if found["state"] == "open"]
        self.assertEqual([item["free_pieces"] for item in waiting["items"]], [1, 0])
        # Without it, the rest can be accepted.
        self.accept(first, items=[waiting["items"][0]["id"]])

    def test_a_kit_is_booked_as_it_is_now(self):
        pk = self.asked(kits=[self.kit])
        self.kit.items.filter(entry=self.projector).delete()
        self.kit.items.create(entry=self.box)
        self.accept(pk)
        self.assertEqual({item.entry for item in Reservation.objects.all()}, {self.chairs, self.box})

    def test_what_is_gone_can_only_be_declined(self):
        def moved():
            elsewhere = Inventory.objects.create(name="Elsewhere")
            InventoryEntry.objects.filter(pk=self.chairs.pk).update(inventory=elsewhere)

        for name, item, change in (
            ("kit without items", {"kits": [self.kit]}, self.kit.items.all().delete),
            ("kit", {"kits": [self.kit]}, self.kit.delete),
            ("moved", {"items": [self.chairs]}, moved),
            ("deleted", {"items": [self.projector]}, self.projector.delete),
        ):
            with self.subTest(name):
                if name == "kit":
                    self.kit.items.create(entry=self.box)
                pk = self.asked(*item.get("items", ()), kits=item.get("kits", ()))
                change()
                self.assert_error(self.decide("accept", pk), 409, "loan_request_not_bookable")
                self.assertEqual(self.decide("decline", pk).status_code, 200)
        self.assertFalse(Reservation.objects.exists())

    def test_from_today_on_if_the_first_day_is_over(self):
        self.accept(self.stored(self.box, start=-3, end=2).pk)
        reservation = Reservation.objects.get()
        self.assertEqual((reservation.starts_on, reservation.ends_on), (self.day(0), self.day(2)))

    def test_only_once(self):
        pk, over = self.asked(self.box), self.stored(self.box, start=-9, end=-5).pk
        self.accept(pk)
        for how in ("accept", "decline"):
            for found in (pk, over):
                self.assert_error(self.decide(how, found), 409, "loan_request_closed")
        self.assertEqual(Reservation.objects.count(), 1)

    def test_two_at_the_same_moment(self):
        pk = self.asked((self.chairs, 2))
        second = self.client_of(self.member("ada", InventoryRole.ADMIN))
        responses, count = run_simultaneously(
            lambda: self.decide("accept", pk), lambda: self.decide("accept", pk, second),
            afterwards=Reservation.objects.count,
        )
        self.assertEqual(sorted(getattr(found, "status_code", found) for found in responses), [200, 409])
        self.assertEqual(count, 1)

    def test_withdrawing_while_somebody_accepts(self):
        pk = self.asked(self.box)
        responses, left = run_simultaneously(
            lambda: self.decide("accept", pk), lambda: self.viewer.delete(f"{REQUESTS}{pk}/"),
            afterwards=lambda: (ReservationRequest.objects.count(), Reservation.objects.count()),
        )
        accepted, withdrawn = [getattr(found, "status_code", found) for found in responses]
        self.assertIn((accepted, withdrawn, left), [(200, 409, (1, 1)), (404, 204, (0, 0))])


class DeclineTests(DecisionTestCase):
    def test_with_an_answer(self):
        pk = self.asked(self.box, self.projector)
        response = self.decide("decline", pk, answer="Broken")
        self.assertEqual((response.status_code, response.data["state"]), (200, "declined"))
        self.assertEqual(self.states(), ("declined", ["declined", "declined"]))
        self.assertEqual(self.listed(self.viewer)[0]["answer"], "Broken")
        self.assertFalse(Reservation.objects.exists())
        self.assertIsNotNone(ReservationRequest.objects.get().closed_at)


class WhoDecidesTests(DecisionTestCase):
    def test_by_role_and_switch(self):
        admin, borrower = self.member("ada", InventoryRole.ADMIN), self.member("bo", InventoryRole.BORROWER)
        for strict, user, may in (
            (False, admin, True), (False, self.user, True), (False, borrower, False), (False, self.other, False),
            (True, admin, True), (True, self.user, False), (True, borrower, False), (True, self.other, False),
        ):
            for how in ("accept", "decline"):
                with self.subTest(strict=strict, user=user.username, how=how):
                    self.settings(only_admins_decide=strict)
                    response = self.decide(how, self.stored(self.chairs).pk, self.client_of(user))
                    if may:
                        self.assertEqual(response.status_code, 200, response.data)
                    else:
                        self.assert_error(response, 403, "role_insufficient")
                        self.assertEqual(response.data["params"]["required"], "admin" if strict else "editor")

    def test_strangers_and_those_who_left(self):
        pk = self.asked(self.box)
        self.assertEqual(self.decide("accept", pk, self.client_of(self.outsider)).status_code, 404)
        self.inventory.users.remove(self.other)
        for how in ("accept", "decline"):
            self.assertEqual(self.decide(how, pk).status_code, 404)
        self.assertFalse(Reservation.objects.exists())

    def test_whoever_was_demoted_does_not_decide_any_more(self):
        pk = self.asked(self.box)
        self.set_role(self.user, InventoryRole.BORROWER)
        self.assert_error(self.decide("accept", pk), 403, "role_insufficient")

    def test_open_ones_can_be_answered_after_asking_was_switched_off(self):
        pk = self.asked(self.box)
        self.settings(members_can_ask=False)
        self.accept(pk)

    def test_a_read_key_does_not_decide(self):
        pk = self.asked(self.box)
        client = type(self.client)()
        _, secret = UserAPIKey.objects.create_key(name="read", user=self.user, scope="read")
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assert_error(self.decide("accept", pk, client), 403, "api_key_scope_insufficient")


class HandOutTests(DecisionTestCase):
    def test_the_member_takes_it_and_brings_it_back(self):
        [pk] = self.reserved(self.projector, start=0, end=3)
        response = self.lend_out(pk, client=self.viewer)
        self.assertEqual(response.status_code, 201, response.data)
        loan = Loan.objects.get()
        self.assertEqual((loan.lent_by, loan.due_at), (self.other, self.at(3)))
        self.assertEqual(self.states()[0], "lent")
        self.assertEqual(self.viewer.post(f"/api/loans/{loan.pk}/return/").status_code, 200)
        self.assertEqual(self.states()[0], "returned")

    def test_an_editor_hands_it_out(self):
        checklist = Checklist.objects.create(kind="lend", inventory=self.inventory)
        item = checklist.items.create(position=0, text="Charged", required=True)
        self.settings(lending_checklists=True)
        [pk] = self.reserved(self.projector, start=0, end=3)
        self.assert_error(self.lend_out(pk), 409, "checklist_incomplete")
        response = self.lend_out(pk, checklist=[{"item": item.pk, "state": "done"}])
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((Loan.objects.get().lent_by, LoanCheck.objects.get().recorded_by), (self.other, self.user))
        self.assertEqual(response.data["checks"], [])
        # Overdue reminders and returning belong to the member now.
        [own] = self.viewer.get("/api/loans/").data
        self.assertEqual(own["id"], response.data["id"])
        self.assertEqual(self.client.get("/api/loans/").data, [])

    def test_several_and_kits_at_once(self):
        pks = self.reserved(self.box, kits=[self.kit], start=0, end=1)
        self.assertEqual(len(pks), 3)
        self.assertEqual(self.lend_out(*pks).status_code, 201)
        self.assertEqual({loan.lent_by for loan in Loan.objects.all()}, {self.other})
        self.assertEqual(self.states(), ("lent", ["lent", "lent"]))

    def test_not_before_its_first_day(self):
        [pk] = self.reserved(self.projector, start=3, end=4)
        for client in (self.client, self.viewer):
            self.assert_error(self.lend_out(pk, client=client), 409, "reservation_not_due")

    def test_who_may(self):
        borrower = self.member("bo", InventoryRole.BORROWER)
        for strict, role, user, may in (
            (False, InventoryRole.VIEWER, self.other, True), (True, InventoryRole.VIEWER, self.other, False),
            (True, InventoryRole.BORROWER, self.other, True), (True, InventoryRole.VIEWER, self.user, True),
            (False, InventoryRole.VIEWER, borrower, False),
        ):
            with self.subTest(strict=strict, role=role, user=user.username):
                self.set_role(self.other, InventoryRole.VIEWER)
                self.settings(only_editors_hand_out=False)
                [pk] = self.reserved(self.chairs, start=0, end=1)
                # Changed after it was accepted.
                self.settings(only_editors_hand_out=strict)
                self.set_role(self.other, role)
                client = self.client_of(user)
                [shown] = [item for item in client.get(RESERVATIONS).data if item["id"] == pk]
                self.assertEqual(shown["can_lend"], may)
                response = self.lend_out(pk, client=client)
                if may:
                    self.assertEqual(response.status_code, 201, response.data)
                else:
                    self.assert_error(response, 403, "role_insufficient")
                    Reservation.objects.filter(pk=pk).update(cancelled_at=timezone.now())

    def test_an_editor_hands_out_although_only_admins_decide(self):
        [pk] = self.reserved(self.projector, start=0, end=1)
        self.settings(only_admins_decide=True)
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.lend_out(pk).status_code, 201)

    def test_nothing_without_a_request(self):
        own = self.make(self.projector, 0, 1, user=self.other)
        self.assert_error(self.lend_out(own.pk, client=self.viewer), 403, "role_insufficient")
        self.assert_error(self.lend_out(own.pk), 403, "forbidden")
        [pk] = self.reserved(self.chairs, start=0, end=1)
        # One of several isn't allowed, so nothing is lent.
        self.assert_error(self.lend_out(pk, own.pk, client=self.viewer), 403, "role_insufficient")
        self.assert_error(self.lend_out(pk, own.pk), 403, "forbidden")
        self.assertFalse(Loan.objects.exists())

    def test_of_somebody_who_left(self):
        [pk] = self.reserved(self.projector, start=0, end=1)
        self.inventory.users.remove(self.other)
        self.assertEqual(self.lend_out(pk, client=self.viewer).status_code, 404)
        self.assertEqual(self.lend_out(pk).status_code, 201)
        # Like every reservation of somebody who left: it is a loan of whoever lends it.
        self.assertEqual(Loan.objects.get().lent_by, self.user)

    def test_whose_loan_it_becomes(self):
        """The page names the member on the button, but not if it becomes the loan of the user."""
        self.reserved(self.box, start=0)
        self.client.post(RESERVATIONS, {
            "entry": str(self.projector.pk), "quantity": 1, "starts_on": self.day(0), "ends_on": self.day(1),
        }, format="json")

        def handed_out(client):
            found = client.get(RESERVATIONS, {"inventory": str(self.inventory.pk)}).data
            return {item["entry_name"]: item["hands_out"] for item in found}

        self.assertEqual(handed_out(self.client), {"Tent box": True, "Projector": False})
        self.assertEqual(handed_out(self.viewer), {"Tent box": False, "Projector": False})
        self.inventory.users.remove(self.other)
        self.assertEqual(handed_out(self.client), {"Tent box": False, "Projector": False})

    def test_names_for_whoever_can_hand_it_out(self):
        borrower = self.client_of(self.member("bo", InventoryRole.BORROWER))
        self.reserved(self.projector, start=1, end=2)
        self.make(self.box, 1, 2, user=self.other)

        def names(client):
            return {item["entry_name"]: item["reserved_by_name"] for item in client.get(RESERVATIONS).data}

        self.assertEqual(names(self.client), {"Projector": "Otto", "Tent box": None})
        self.assertEqual(names(borrower), {"Projector": None, "Tent box": None})
        self.settings(show_names=True)
        self.assertEqual(names(borrower), {"Projector": "Otto", "Tent box": "Otto"})


class AfterwardsTests(DecisionTestCase):
    def test_states(self):
        [pk] = self.reserved(self.projector, start=0, end=1)
        self.assertEqual(self.viewer.post(f"{RESERVATIONS}{pk}/cancel/").status_code, 204)
        self.assertEqual(self.states()[0], "cancelled")
        Reservation.objects.update(cancelled_at=None, starts_on=self.day(-9), ends_on=self.day(-5))
        self.assertEqual(self.states()[0], "expired")
        self.projector.delete()
        self.assertEqual(self.states()[0], "cancelled")

    def test_it_stays_on_the_list_as_long_as_it_has_effects(self):
        [pk] = self.reserved(self.projector, start=0, end=1)
        [found] = self.listed()
        url = f"{REQUESTS}{found['id']}/"
        self.assert_error(self.viewer.delete(url), 409, "loan_request_closed")
        loan = self.lend_out(pk).data["id"]
        self.assert_error(self.viewer.delete(url), 409, "loan_request_closed")
        self.viewer.post(f"/api/loans/{loan}/return/")
        self.assertEqual(self.viewer.delete(url).status_code, 204)
        self.assertEqual((Loan.objects.count(), Reservation.objects.count()), (1, 1))

    def test_the_daily_job(self):
        now = timezone.now()
        old = {"status": "declined", "closed_at": now - timedelta(days=91)}
        gone, kept = self.stored(self.box, **old), self.stored(self.box, status="declined", closed_at=now - timedelta(days=89))
        waiting, over = self.stored(self.box), self.stored(self.box, start=-9, end=-5)
        [pk] = self.reserved(self.projector, start=0, end=1)
        lent = ReservationRequest.objects.get(status="accepted")
        self.lend_out(pk)

        def run(days=0):
            with mock.patch("django.utils.timezone.now", return_value=now + timedelta(days=days)):
                delete_old_requests()
            return set(ReservationRequest.objects.all())

        self.assertEqual(run(), {kept, waiting, over, lent})
        self.assertNotIn(gone, run())
        self.assertEqual(
            set(ReservationRequest.objects.filter(closed_at__isnull=False)), {kept, over},
        )
        # Nobody answered the open one, so it is finished too, but the loan is still out.
        self.assertEqual(run(days=100), {waiting, lent})
        self.assertEqual(run(days=191), {lent})
        self.assertTrue(Loan.objects.exists())

    def test_the_job_is_registered(self):
        from modules.daily_jobs import get_module_daily_jobs

        self.assertIn(delete_old_requests, [job.job for job in get_module_daily_jobs()])


class NotificationTests(DecisionTestCase):
    def told(self, user, kind):
        return [(note.title, note.message) for note in Notification.objects.filter(user=user, kind=kind).order_by("pk")]

    def period(self, start, end):
        return f"{self.day(start).isoformat()} to {self.day(end).isoformat()}"

    def test_whoever_decides_is_told_about_a_request(self):
        admin = self.member("ada", InventoryRole.ADMIN)
        inactive = self.member("ina", InventoryRole.ADMIN)
        type(inactive).objects.filter(pk=inactive.pk).update(is_active=False)
        self.member("bo", InventoryRole.BORROWER)
        self.asked((self.chairs, 2), message="Secret")
        message = ("Request to borrow: Chair", f"Club: Chair × 2, {self.period(1, 2)}")
        for user in (self.user, admin):
            self.assertEqual(self.told(user, "reservation_requested"), [message])
        self.assertEqual(Notification.objects.count(), 2)
        self.settings(only_admins_decide=True, show_names=True)
        self.asked(self.box, kits=[self.kit])
        self.assertEqual(len(self.told(self.user, "reservation_requested")), 1)
        self.assertEqual(self.told(admin, "reservation_requested")[1], (
            "Request to borrow: 2 items", f"Club: Tent box, Film night, {self.period(1, 2)} (by Otto)",
        ))

    def test_nobody_is_told_about_the_own_request(self):
        self.asked(self.box, client=self.client)
        self.assertFalse(Notification.objects.exists())
        self.accept(ReservationRequest.objects.get().pk)
        self.assertFalse(Notification.objects.exists())

    def test_the_member_is_told_the_answer(self):
        first, second, third = (self.asked(self.box, self.projector, start=day, end=day) for day in (1, 2, 3))
        self.accept(first, answer="Have fun")
        [item] = [found["items"][0]["id"] for found in self.listed() if found["id"] == second]
        self.accept(second, items=[item])
        self.decide("decline", third, answer="Broken")
        self.assertEqual(self.told(self.other, "reservation_request_decided"), [
            ("Your request was accepted: 2 items", "Club: Tent box, Projector. Answer: Have fun"),
            ("Your request was accepted in part: 2 items", "Club: Tent box. Not accepted: Projector."),
            ("Your request was declined: 2 items", "Club: Tent box, Projector. Answer: Broken"),
        ])

    def test_no_webhook_gets_the_answer(self):
        """An event with an inventory goes to its webhooks."""
        pk = self.asked(self.box)
        with mock.patch("account_auth.services.publish") as publish:
            self.accept(pk, answer="Secret")
        [event] = [call.args[0] for call in publish.call_args_list]
        self.assertEqual((event.kind, event.inventory, event.entry), ("reservation_request_decided", None, None))

    def test_the_member_is_told_when_somebody_hands_it_out(self):
        self.lend_out(*self.reserved(self.projector, start=0, end=2))
        self.assertEqual(self.told(self.other, "loan_handed_out"), [
            ("Handed out to you: Projector", f"Club: Projector, until {self.day(2).isoformat()}"),
        ])

    def test_once_for_a_kit_and_never_for_oneself(self):
        self.lend_out(*self.reserved(kits=[self.kit], start=0, end=2))
        self.assertEqual(self.told(self.other, "loan_handed_out"), [
            ("Handed out to you: Film night", f"Club: Chair × 4, Projector, until {self.day(2).isoformat()}"),
        ])
        [pk] = self.reserved(self.box, start=0, end=2)
        self.lend_out(pk, client=self.viewer)
        self.assertEqual(len(self.told(self.other, "loan_handed_out")), 1)

    def test_each_one_opens_the_list_it_is_about(self):
        self.lend_out(*self.reserved(self.projector, start=0, end=2))
        self.assertEqual(dict(Notification.objects.values_list("kind", "link")), {
            "reservation_requested": "/app/loans?view=requests",
            "reservation_request_decided": "/app/loans?view=own-requests",
            "loan_handed_out": "/app/loans",
        })

    def test_people_can_choose_where_they_go(self):
        from modules.notify import get_notification_kinds

        kinds = {found.kind for found in get_notification_kinds() if found.module == "loans"}
        self.assertLessEqual({"reservation_requested", "reservation_request_decided", "loan_handed_out"}, kinds)

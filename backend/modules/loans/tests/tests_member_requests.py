"""Members who may not lend ask for entries and kits: asking, the list, withdrawing and the switch."""

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import (
    CustomUser,
    InventoryRole,
    Membership,
    Notification,
    UserAPIKey,
)
from inventory.models import Inventory, InventoryEntry

from ..calendar import calendar_items
from ..lending_provider import free_pieces
from ..models import Kit, LoanSettings, Reservation, ReservationRequest
from .tests_reservations import ReservationTestCase

REQUESTS = "/api/loans/requests/"


class MemberRequestTestCase(ReservationTestCase):
    """The user is an Editor, the other member is a Viewer and asks."""

    def setUp(self):
        super().setUp()
        self.set_role(self.user, InventoryRole.EDITOR)
        self.set_role(self.other, InventoryRole.VIEWER)
        self.viewer = self.client_of(self.other)
        self.kit = Kit.objects.create(inventory=self.inventory, name="Film night")
        self.kit.items.create(entry=self.projector, quantity=1)
        self.kit.items.create(entry=self.chairs, quantity=4)

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def member(self, name, role):
        user = CustomUser.objects.create_user(username=name, name=name.title())
        self.inventory.users.add(user, through_defaults={"role": role})
        return user

    def settings(self, **switches):
        LoanSettings.objects.update_or_create(inventory=self.inventory, defaults=switches)

    def ask(self, *items, start=1, end=2, client=None, kits=(), **extra):
        """items are entries, or pairs of an entry and a quantity."""
        pairs = [item if isinstance(item, tuple) else (item, 1) for item in items]
        return (client or self.viewer).post(REQUESTS, {
            "inventory": str(self.inventory.pk), "kits": [kit.pk for kit in kits],
            "items": [{"entry": str(entry.pk), "quantity": quantity} for entry, quantity in pairs],
            "starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat(), **extra,
        }, format="json")

    def asked(self, *items, **options):
        """The id of a new request."""
        response = self.ask(*items, **options)
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def stored(self, *entries, start=1, end=2, user=None, **fields):
        """A request that is only in the database, for days and states nobody can ask for."""
        request = ReservationRequest.objects.create(
            inventory=self.inventory, requested_by=user or self.other, starts_on=self.day(start), ends_on=self.day(end),
            **fields,
        )
        for entry in entries:
            request.items.create(entry=entry, name=entry.name)
        return request

    def listed(self, client=None, **params):
        response = (client or self.client).get(REQUESTS, params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data


class AskTests(MemberRequestTestCase):
    def test_a_viewer_asks_for_entries_and_kits(self):
        response = self.ask(
            self.box, (self.chairs, 2), kits=[self.kit], start=3, end=5, message="For the film night", needs_everything=True,
        )
        self.assertEqual(response.status_code, 201, response.data)
        request = ReservationRequest.objects.get()
        self.assertEqual((request.requested_by, request.inventory, request.status), (self.other, self.inventory, "open"))
        self.assertEqual((request.starts_on, request.ends_on), (self.day(3), self.day(5)))
        self.assertEqual(
            [(item.entry, item.kit, item.name, item.quantity) for item in request.items.all()],
            [(self.box, None, "Tent box", 1), (self.chairs, None, "Chair", 2), (None, self.kit, "Film night", 1)],
        )
        data = response.data
        self.assertEqual((data["message"], data["needs_everything"], data["state"]), ("For the film night", True, "open"))
        self.assertEqual((data["is_own"], data["can_decide"]), (True, False))
        self.assertEqual([item["state"] for item in data["items"]], ["open"] * 3)

    def test_it_takes_no_pieces(self):
        before = self.taken()
        self.asked(self.projector, (self.chairs, 10), start=0, end=5)
        self.assertEqual(self.taken(), before)
        self.assertFalse(Reservation.objects.exists())
        # Somebody else can still reserve all of it, and ask for it too.
        self.assertEqual(self.ask(self.projector, start=0, end=5).status_code, 201)
        self.assertEqual(self.reserve(self.projector, 0, 5).status_code, 201)

    def taken(self):
        """What somebody who isn't involved sees. For them, there is no request."""
        if not hasattr(self, "uninvolved"):
            self.uninvolved = self.client_of(self.member("una", InventoryRole.BORROWER))
        params = {"from": self.day(0).isoformat(), "to": self.day(9).isoformat()}
        return (
            free_pieces(self.projector, self.day(0), self.day(5)), free_pieces(self.chairs, self.day(0), self.day(5)),
            self.uninvolved.get("/api/loans/reservations/").data,
            self.uninvolved.get(f"/api/loans/entries/{self.projector.pk}/").data,
            self.uninvolved.get(f"/api/loans/calendar/{self.inventory.pk}/", params).data,
            # What the iCal feed is made of.
            calendar_items(self.inventory, self.day(0)),
        )

    def test_names_what_is_not_free(self):
        self.make(self.projector, 2, 4)
        response = self.ask(self.box, self.projector, (self.chairs, 11), kits=[self.kit])
        self.assert_error(response, 409, "entries_not_available")
        self.assertEqual(
            [(item["index"], item["name"], item["available"]) for item in response.data["params"]["items"]],
            [(1, "Projector", 0), (2, "Chair", 10)],
        )
        self.assertEqual([(kit["name"], kit["item"]) for kit in response.data["params"]["kits"]], [("Film night", "Projector")])
        self.assertFalse(ReservationRequest.objects.exists())
        self.assertFalse(Notification.objects.exists())

    def test_refuses_what_makes_no_sense(self):
        elsewhere = Inventory.objects.create(name="Elsewhere")
        elsewhere.users.add(self.other)
        foreign = InventoryEntry.objects.create(name="Saw", inventory=elsewhere, type="article")
        foreign_kit = Kit.objects.create(inventory=elsewhere, name="Tools")
        foreign_kit.items.create(entry=foreign)
        for name, call in {
            "nothing": lambda: self.ask(),
            "too much": lambda: self.ask(*[self.chairs] * 21),
            "no area": lambda: self.ask(self.area),
            "another inventory": lambda: self.ask(foreign),
            "kit of another inventory": lambda: self.ask(kits=[foreign_kit]),
            "in the past": lambda: self.ask(self.box, start=-3, end=2),
            "ends before it starts": lambda: self.ask(self.box, start=3, end=2),
            "long message": lambda: self.ask(self.box, message="x" * 1001),
            "no quantity": lambda: self.ask((self.chairs, 0)),
        }.items():
            with self.subTest(name):
                self.assertEqual(call().status_code, 400)
        self.assertFalse(ReservationRequest.objects.exists())

    def test_an_empty_kit(self):
        self.kit.items.all().delete()
        self.assert_error(self.ask(kits=[self.kit]), 409, "kit_empty")

    def test_strangers_learn_nothing(self):
        self.assertEqual(self.ask(self.box, client=self.client_of(self.outsider)).status_code, 400)
        self.asked(self.box)
        self.assertEqual(self.listed(self.client_of(self.outsider)), [])

    def test_the_switch(self):
        waiting = self.asked(self.box)
        self.settings(members_can_ask=False)
        self.assert_error(self.ask(self.box), 409, "loan_requests_disabled")
        # What is open stays, and can be withdrawn.
        self.assertEqual([request["id"] for request in self.listed()], [waiting])
        self.assertEqual(self.viewer.delete(f"{REQUESTS}{waiting}/").status_code, 204)

    def test_at_most_20_open_ones(self):
        for _ in range(18):
            self.stored(self.box)
        # Neither finished ones count nor those of others.
        self.stored(self.box, status="declined")
        self.stored(self.box, start=-9, end=-5)
        self.stored(self.box, user=self.user)
        self.asked(self.box)
        self.asked(self.box)
        before = Notification.objects.count()
        self.assert_error(self.ask(self.box), 409, "loan_requests_full")
        self.assertEqual(ReservationRequest.objects.filter(requested_by=self.other, status="open").count(), 21)
        self.assertEqual(Notification.objects.count(), before)

    def test_reserving_stays_strict(self):
        self.assert_error(self.reserve(self.projector, 1, 2, client=self.viewer), 403, "role_insufficient")
        self.assertFalse(ReservationRequest.objects.exists())

    def test_a_read_key_can_not_ask(self):
        client = type(self.client)()
        _, secret = UserAPIKey.objects.create_key(name="read", user=self.other, scope="read")
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assert_error(self.ask(self.box, client=client), 403, "api_key_scope_insufficient")
        self.assertEqual(self.listed(client), [])


class ListTests(MemberRequestTestCase):
    def test_who_sees_what(self):
        self.asked(self.box, message="Secret")
        self.stored(self.box, user=self.user)
        borrower, admin = self.member("bo", InventoryRole.BORROWER), self.member("ada", InventoryRole.ADMIN)
        for user, count, strict in ((self.other, 1, 1), (self.user, 2, 1), (borrower, 0, 0), (admin, 2, 2)):
            with self.subTest(user=user.username):
                self.settings(only_admins_decide=False)
                self.assertEqual(len(self.listed(self.client_of(user))), count)
                self.settings(only_admins_decide=True)
                self.assertEqual(len(self.listed(self.client_of(user))), strict)

    def test_deciders_always_see_who_asks(self):
        self.asked(self.box, message="For the trip")
        [seen] = self.listed()
        self.assertEqual((seen["requested_by_name"], seen["message"]), ("Otto", "For the trip"))
        self.assertEqual((seen["is_own"], seen["can_decide"]), (False, True))

    def test_deciders_see_what_is_free(self):
        self.stored_with_kit()
        self.make(self.chairs, 2, 2, quantity=3)
        [seen] = self.listed()
        # Next to the items before it: 7 chairs are left for the first, 3 for the second, and the kit needs 4.
        self.assertEqual([item["free_pieces"] for item in seen["items"]], [7, 3, 0])
        self.assertTrue(all(item["can_accept"] for item in seen["items"]))
        [own] = self.listed(self.viewer)
        self.assertEqual([item["free_pieces"] for item in own["items"]], [None] * 3)
        self.assertFalse(any(item["can_accept"] for item in own["items"]) or own["can_accept"])

    def stored_with_kit(self):
        request = self.stored(start=1, end=3)
        request.items.create(entry=self.chairs, name="Chair", quantity=4)
        request.items.create(entry=self.chairs, name="Chair", quantity=5)
        request.items.create(kit=self.kit, name="Film night")
        return request

    def test_what_is_gone_can_not_be_accepted(self):
        elsewhere = Inventory.objects.create(name="Elsewhere")
        self.asked(self.projector, self.chairs, self.box)
        self.asked(self.box, kits=[self.kit], needs_everything=True, start=2)
        InventoryEntry.objects.filter(pk=self.chairs.pk).update(inventory=elsewhere)
        self.projector.delete()
        first, second = self.listed()
        self.assertEqual([item["can_accept"] for item in first["items"]], [False, False, True])
        self.assertEqual([item["name"] for item in first["items"]], ["Projector", "Chair", "Tent box"])
        self.assertEqual([item["entry"] for item in first["items"]], [None, None, self.box.pk])
        # The kit has nothing left in this inventory.
        self.assertEqual([item["can_accept"] for item in second["items"]], [True, False])
        self.assertEqual((first["can_accept"], second["can_accept"]), (True, False))

    def test_order_and_states(self):
        declined = self.stored(self.box, status="declined", decided_at=timezone.now(), answer="Broken")
        over = self.stored(self.box, start=-9, end=-5)
        later, sooner = self.stored(self.box, start=8, end=9), self.stored(self.box, start=4, end=9)
        seen = self.listed()
        self.assertEqual([request["id"] for request in seen], [sooner.pk, later.pk, over.pk, declined.pk])
        self.assertEqual([request["state"] for request in seen], ["open", "open", "expired", "declined"])
        self.assertEqual(self.listed(self.viewer)[3]["answer"], "Broken")
        self.assertFalse(seen[2]["can_accept"])

    def test_withdrawn_while_the_list_is_loaded(self):
        """Its items are loaded after it, and are gone by then."""
        self.stored()
        self.asked(self.box)
        self.assertEqual([len(found["items"]) for found in self.listed()], [1])

    def test_one_inventory(self):
        elsewhere = Inventory.objects.create(name="Elsewhere")
        elsewhere.users.add(self.user)
        self.asked(self.box)
        self.assertEqual(self.listed(inventory=str(elsewhere.pk)), [])
        self.assertEqual(len(self.listed(inventory=str(self.inventory.pk))), 1)

    def test_open_ones_of_somebody_who_left_are_hidden(self):
        self.asked(self.box)
        self.stored(self.box, status="declined")
        self.inventory.users.remove(self.other)
        self.assertEqual([request["state"] for request in self.listed()], ["declined"])
        self.assertEqual(self.listed(self.viewer), [])

    def test_the_number_of_queries_does_not_grow(self):
        def queries():
            with CaptureQueriesContext(connection) as found:
                self.listed()
            return len(found)

        self.stored_with_kit()
        before = queries()
        for _ in range(4):
            self.stored_with_kit()
            self.stored(self.box, self.projector)
        self.assertEqual(queries(), before)


class WithdrawTests(MemberRequestTestCase):
    def test_an_open_one_is_gone_at_once(self):
        self.assertEqual(self.viewer.delete(f"{REQUESTS}{self.asked(self.box)}/").status_code, 204)
        self.assertFalse(ReservationRequest.objects.exists())

    def test_finished_ones_leave_the_list(self):
        for request in (self.stored(self.box, status="declined"), self.stored(self.box, start=-9, end=-5)):
            self.assertEqual(self.viewer.delete(f"{REQUESTS}{request.pk}/").status_code, 204)

    def test_only_the_own_ones(self):
        waiting = self.asked(self.box)
        for user in (self.user, self.member("bo", InventoryRole.BORROWER), self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.client_of(user).delete(f"{REQUESTS}{waiting}/").status_code, 404)
        self.assertTrue(ReservationRequest.objects.exists())

    def test_whoever_was_promoted_still_can(self):
        waiting = self.asked(self.box)
        self.set_role(self.other, InventoryRole.BORROWER)
        self.assertEqual([request["id"] for request in self.listed(self.viewer)], [waiting])
        self.assertEqual(self.viewer.delete(f"{REQUESTS}{waiting}/").status_code, 204)


class SwitchTests(MemberRequestTestCase):
    SWITCHES = ("members_can_ask", "only_admins_decide", "only_editors_hand_out")

    def test_admins_change_them_and_every_member_reads_them(self):
        url = f"/api/loans/settings/{self.inventory.pk}/"
        read = self.viewer.get(url).data
        self.assertEqual([read[name] for name in self.SWITCHES], [True, False, False])
        change = {"members_can_ask": False, "only_admins_decide": True, "only_editors_hand_out": True}
        self.assert_error(self.client.patch(url, change, format="json"), 403, "role_insufficient")
        self.set_role(self.user, InventoryRole.ADMIN)
        self.assertEqual(self.client.patch(url, change, format="json").status_code, 200)
        read = self.viewer.get(url).data
        self.assertEqual([read[name] for name in self.SWITCHES], [False, True, True])

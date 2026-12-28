"""Articles and boxes that are not lendable: every way of lending out, reserving or asking refuses them."""

from account_auth.models import InventoryRole, Membership
from inventory.models import Inventory, InventoryEntry
from modules import lending

from ..models import Kit, KitLoan, LendingLock, Loan, Reservation, ReservationRequest
from .tests_reservations import ReservationTestCase
from .tests_several import LEND, RESERVE, RETURN, lines

LOANS = "/api/loans/"
RESERVATIONS = "/api/loans/reservations/"
REQUESTS = "/api/loans/requests/"


def entry_url(entry):
    return f"{LOANS}entries/{entry.pk}/"


class LockTestCase(ReservationTestCase):
    """The user is an Editor. The projector is not lendable, the chairs are."""

    def setUp(self):
        super().setUp()
        self.set_role(self.user, InventoryRole.EDITOR)
        self.kit = Kit.objects.create(inventory=self.inventory, name="Film night")
        self.kit.items.create(entry=self.projector, quantity=1)
        self.kit.items.create(entry=self.chairs, quantity=4)

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def lock(self, *entries):
        for entry in entries or (self.projector,):
            LendingLock.objects.create(entry=entry)

    def assert_locked(self, response, *names):
        self.assert_error(response, 409, "entry_not_lendable")
        self.assertEqual(response.data["params"]["names"], list(names or ("Projector",)))

    def assert_nothing_booked(self):
        self.assertFalse(Loan.objects.exists())
        self.assertFalse(Reservation.objects.exists())
        self.assertFalse(KitLoan.objects.exists())

    def days(self, start=1, end=2):
        return {"starts_on": self.day(start).isoformat(), "ends_on": self.day(end).isoformat()}


class SwitchTests(LockTestCase):
    def switch(self, entry, lendable, client=None):
        return (client or self.client).patch(entry_url(entry), {"lendable": lendable}, format="json")

    def test_every_entry_is_lendable_at_first(self):
        data = self.client.get(entry_url(self.projector)).data
        self.assertTrue(data["lendable"])
        self.assertTrue(data["can_change_lendable"])

    def test_switches_it_off_and_on_again(self):
        response = self.switch(self.projector, False)

        self.assertEqual((response.status_code, response.data), (200, {"lendable": False}))
        self.assertEqual([lock.entry for lock in LendingLock.objects.all()], [self.projector])
        self.assertFalse(self.client.get(entry_url(self.projector)).data["lendable"])
        self.assertTrue(self.client.get(entry_url(self.chairs)).data["lendable"])

        self.assertEqual(self.switch(self.projector, True).data, {"lendable": True})
        self.assertFalse(LendingLock.objects.exists())

    def test_switching_to_what_it_is_changes_nothing(self):
        for lendable in (True, False, False):
            self.assertEqual(self.switch(self.box, lendable).status_code, 200)
        self.assertEqual(LendingLock.objects.count(), 1)

    def test_only_who_may_edit_switches_it(self):
        for role in (InventoryRole.VIEWER, InventoryRole.BORROWER):
            with self.subTest(role):
                self.set_role(self.other, role)
                client = self.client_of(self.other)
                self.assertEqual(self.switch(self.projector, False, client).status_code, 403)
                self.assertFalse(client.get(entry_url(self.projector)).data["can_change_lendable"])
        self.assertFalse(LendingLock.objects.exists())

    def test_what_can_not_be_switched(self):
        self.assertEqual(self.switch(self.projector, False, self.client_of(self.outsider)).status_code, 404)
        self.assertEqual(self.switch(self.area, False).status_code, 404)
        self.assert_error(self.client.patch(entry_url(self.projector), {}, format="json"), 400, "validation_error")
        self.assert_error(self.switch(self.projector, "maybe"), 400, "validation_error")
        self.assertFalse(LendingLock.objects.exists())

    def test_goes_away_with_its_entry(self):
        self.lock()
        self.projector.delete()
        self.assertFalse(LendingLock.objects.exists())

    def test_stays_when_the_entry_moves_to_another_inventory(self):
        self.lock()
        other = Inventory.objects.create(name="Second")
        InventoryEntry.objects.filter(pk=self.projector.pk).update(inventory=other)
        self.assertTrue(LendingLock.objects.filter(entry=self.projector).exists())


class RefusedTests(LockTestCase):
    """One test for each way of booking something."""

    def setUp(self):
        super().setUp()
        self.lock()

    def test_a_single_loan(self):
        self.assert_locked(self.post_loan(self.projector))
        self.assert_nothing_booked()
        self.assertEqual(self.post_loan(self.chairs).status_code, 201)

    def test_several_loans_at_once(self):
        response = self.client.post(LEND, {"items": lines((self.chairs, 1), (self.projector, 1))}, format="json")

        self.assert_locked(response)
        self.assert_nothing_booked()

    def test_names_every_locked_entry(self):
        self.lock(self.box)
        response = self.client.post(LEND, {"items": lines((self.box, 1), (self.projector, 1))}, format="json")

        self.assert_locked(response, "Projector", "Tent box")

    def test_a_kit_with_a_locked_entry(self):
        for name, response in {
            "from the kit": self.client.post(f"{LOANS}kits/{self.kit.pk}/lend/", {}, format="json"),
            "with others": self.client.post(LEND, {"kits": [self.kit.pk]}, format="json"),
            "reserved": self.client.post(RESERVE, {"kits": [self.kit.pk], **self.days()}, format="json"),
        }.items():
            with self.subTest(name):
                self.assert_locked(response)
        self.assert_nothing_booked()

    def test_a_reservation(self):
        self.assert_locked(self.reserve(self.projector, 1, 2))
        self.assert_locked(self.client.post(RESERVE, {
            "items": lines((self.projector, 1), (self.chairs, 1)), **self.days(),
        }, format="json"))
        self.assert_nothing_booked()

    def test_lending_a_reservation_made_before(self):
        reservation = self.make(self.projector, 0, 1)
        chairs = self.make(self.chairs, 0, 1)

        self.assert_locked(self.client.post(f"{RESERVATIONS}{reservation.pk}/lend/", {}, format="json"))
        self.assert_locked(self.client.post(
            f"{RESERVATIONS}lend/", {"reservations": [chairs.pk, reservation.pk]}, format="json",
        ))
        self.assertFalse(Loan.objects.exists())

        listed = {item["id"]: item for item in self.client.get(RESERVATIONS).data}
        self.assertEqual((listed[reservation.pk]["lendable"], listed[reservation.pk]["can_lend"]), (False, False))
        self.assertEqual((listed[chairs.pk]["lendable"], listed[chairs.pk]["can_lend"]), (True, True))
        # It can still be cancelled.
        self.assertEqual(self.client.post(f"{RESERVATIONS}{reservation.pk}/cancel/").status_code, 204)

    def test_a_request_of_a_member(self):
        self.set_role(self.other, InventoryRole.VIEWER)
        response = self.client_of(self.other).post(REQUESTS, {
            "inventory": str(self.inventory.pk), "items": lines((self.projector, 1)), **self.days(),
        }, format="json")

        self.assert_locked(response)
        self.assertFalse(ReservationRequest.objects.exists())

    def test_the_bookings_of_other_modules(self):
        entry, days = self.projector, (self.day(1), self.day(2))
        with self.assertRaises(Exception) as single:
            lending.book(entry, self.user, *days)
        with self.assertRaises(Exception) as several:
            lending.book_several(self.user, [
                lending.BookingLine(self.chairs, *days), lending.BookingLine(entry, *days),
            ])
        for raised in (single, several):
            self.assertEqual(raised.exception.get_codes(), "entry_not_lendable")
        self.assert_nothing_booked()

        [kit] = lending.kits(pks=[self.kit.pk])
        self.assertFalse(kit.lendable)
        self.assertEqual(
            lending.unavailable_lines([
                lending.BookingLine(self.chairs, *days), lending.BookingLine(entry, *days),
                lending.KitLine(kit, *days),
            ]),
            [(1, 0), (2, 0)],
        )
        self.assertEqual(lending.unlendable([entry.pk, self.chairs.pk]), {entry.pk})

    def test_the_pieces_stay_what_they_are(self):
        """Selling and purchases count with them."""
        self.assertEqual(lending.free_pieces(self.projector, self.today, self.today), 1)
        self.assertEqual(lending.unreserved_pieces(self.projector), 1)


class LoansThatAreOutTests(LockTestCase):
    def setUp(self):
        super().setUp()
        self.loan = self.lend(self.chairs, quantity=4)
        self.lock(self.chairs)

    def patch(self, **data):
        return self.client.patch(f"{LOANS}{self.loan.pk}/", data, format="json")

    def test_can_be_changed_but_not_grow(self):
        self.assertEqual(self.patch(notes="Until the party", quantity=4).status_code, 200)
        self.assertEqual(self.patch(quantity=3).status_code, 200)
        self.assertEqual(self.patch(due_at=self.at(5).isoformat()).status_code, 200)
        self.assert_locked(self.patch(quantity=4), "Chair")
        self.loan.refresh_from_db()
        self.assertEqual(self.loan.quantity, 3)

    def test_no_loan_moves_to_a_locked_entry(self):
        other = self.lend(self.projector)
        response = self.client.patch(f"{LOANS}{other.pk}/", {"entry": str(self.chairs.pk)}, format="json")

        self.assert_locked(response, "Chair")

    def test_come_back(self):
        self.assertEqual(self.client.post(f"{LOANS}{self.loan.pk}/return/").status_code, 200)
        other = self.lend(self.chairs)
        self.assertEqual(self.client.post(RETURN, {"loans": [other.pk]}, format="json").status_code, 200)
        self.assertFalse(Loan.objects.filter(returned_at__isnull=True).exists())


class OpenRequestTests(LockTestCase):
    """A request from before the lock can only be declined, or accepted without what is locked."""

    def setUp(self):
        super().setUp()
        self.set_role(self.other, InventoryRole.VIEWER)
        response = self.client_of(self.other).post(REQUESTS, {
            "inventory": str(self.inventory.pk), "items": lines((self.projector, 1), (self.chairs, 1)), **self.days(),
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.request_url = f"{REQUESTS}{response.data['id']}/"
        self.items = {item["name"]: item["id"] for item in response.data["items"]}
        self.lock()

    def test_shows_what_can_not_be_accepted(self):
        [found] = self.client.get(REQUESTS).data
        self.assertEqual(
            {item["name"]: (item["lendable"], item["can_accept"]) for item in found["items"]},
            {"Projector": (False, False), "Chair": (True, True)},
        )

    def test_can_not_accept_the_locked_item(self):
        self.assert_locked(self.client.post(f"{self.request_url}accept/", {}, format="json"))
        self.assertFalse(Reservation.objects.exists())

        response = self.client.post(f"{self.request_url}accept/", {"items": [self.items["Chair"]]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([reservation.entry for reservation in Reservation.objects.all()], [self.chairs])

    def test_can_be_declined(self):
        response = self.client.post(f"{self.request_url}decline/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)

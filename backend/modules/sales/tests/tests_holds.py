from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings
from inventory.models import InventoryEntry
from modules.availability import get_availability
from modules.holds import held_for_buyers, register_holds_provider
from modules.lending import kits
from modules.loans.models import Kit, KitItem, Loan, Reservation

from ..models import Hold, Offer, Sale
from .tests import SalesTestCase


class HoldTestCase(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.set_currency()
        self.offer(price="5")

    def hold(self, quantity=1, **fields):
        return self.client.post(
            f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": quantity, **fields}, format="json",
        )

    def held(self, quantity=1, **fields):
        response = self.hold(quantity, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def release(self, hold_id):
        return self.client.delete(f"/api/sales/holds/{hold_id}/")

    def sell_hold(self, hold_id, quantity=1, price="5"):
        return self.client.post(
            f"/api/sales/holds/{hold_id}/sell/", {"quantity": quantity, "price": price}, format="json",
        )

    def numbers(self):
        offer = self.state()["offer"]
        return offer["pieces_for_sale"], offer["sellable_pieces"]


class HoldTests(HoldTestCase):
    def test_held_pieces_are_not_sold_to_others(self):
        self.held(4, note="For the neighbours")
        self.assertEqual(self.numbers(), (10, 6))
        [hold] = self.offers()[0]["holds"]
        self.assertEqual((hold["quantity"], hold["note"], hold["held_by"]), (4, "For the neighbours", "seller"))
        response = self.sell(7)
        self.assertError(response, 409, "sales_pieces_held")
        self.assertEqual(response.json()["params"], {"available": 6})
        self.assertEqual(self.sell(6).status_code, 201)
        self.assertEqual(self.numbers(), (4, 0))

    def test_only_free_pieces_are_held(self):
        self.assertError(self.hold(11), 409, "sales_not_enough_pieces")
        self.held(6)
        self.assertError(self.hold(5), 409, "sales_pieces_held")
        self.held(4)
        for quantity in (0, -1, None):
            self.assertEqual(self.hold(quantity).status_code, 400)
        self.assertEqual(self.hold(note="x" * 201).status_code, 400)

    def test_released_pieces_are_free_again(self):
        hold = self.held(4)
        self.assertEqual(self.release(hold).status_code, 204)
        self.assertEqual(self.release(hold).status_code, 404)
        self.assertEqual(self.numbers(), (10, 10))

    def test_selling_a_hold_removes_it(self):
        hold = self.held(4)
        self.held(6)
        self.assertError(self.sell_hold(hold, 5), 409, "sales_not_enough_pieces")
        self.assertEqual(self.sell_hold(hold, 1).status_code, 201)
        self.assertEqual(Hold.objects.get(pk=hold).quantity, 3)
        self.assertEqual(self.sell_hold(hold, 3).status_code, 201)
        self.assertFalse(Hold.objects.filter(pk=hold).exists())
        self.assertEqual(self.sell_hold(hold, 1).status_code, 404)
        self.assertEqual((self.quantity(), self.numbers()), (6, (6, 0)))

    def test_undoing_the_sale_does_not_hold_the_pieces_again(self):
        sale = self.sell_hold(self.held(4), 4).json()["id"]
        self.assertEqual(self.undo(sale).status_code, 204)
        self.assertEqual(self.numbers(), (10, 10))

    def test_the_last_held_piece_ends_the_offer(self):
        hold = self.held(10)
        self.assertEqual(self.sell_hold(hold, 10).status_code, 201)
        self.assertIsNotNone(Offer.objects.get().ended_at)
        self.assertError(self.hold(), 409, "sales_not_enough_pieces")

    def test_too_few_pieces_left_for_all_holds(self):
        first, second = self.held(4), self.held(4)
        self.set_quantity(5)
        self.assertEqual(self.numbers(), (5, 0))
        response = self.sell_hold(first, 4)
        self.assertError(response, 409, "sales_pieces_held")
        self.assertEqual(response.json()["params"], {"available": 1})
        # The refused sale leaves the hold alone.
        self.assertEqual(Hold.objects.get(pk=first).quantity, 4)
        self.release(second)
        self.assertEqual(self.sell_hold(first, 4).status_code, 201)

    def test_the_offer_stays_while_pieces_are_held(self):
        url = f"/api/sales/entries/{self.article.pk}/"
        hold = self.held()
        self.assertError(self.client.delete(url), 409, "sales_offer_has_holds")
        self.assertEqual(self.offer(price="6").status_code, 200)
        self.assertTrue(Hold.objects.filter(pk=hold).exists())
        self.release(hold)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_holds_do_not_move_to_another_inventory(self):
        hold = self.held(4, note="Private")
        self.inventory.users.remove(self.user)
        self.other_inventory.users.add(self.user)
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.assertEqual(held_for_buyers([self.article.pk]), {})
        self.assertEqual(self.release(hold).status_code, 404)
        self.assertEqual(self.offer(price=None).json()["offer"]["holds"], [])
        self.assertFalse(Hold.objects.exists())

    def test_strangers_get_a_404(self):
        hold = self.held()
        self.client.force_authenticate(self.stranger)
        for response in (self.hold(), self.release(hold), self.sell_hold(hold)):
            self.assertEqual(response.status_code, 404)
        self.client.force_authenticate(None)
        for response in (self.hold(), self.release(hold), self.sell_hold(hold)):
            self.assertIn(response.status_code, (401, 403))
        self.assertEqual((Hold.objects.count(), Sale.objects.count()), (1, 0))

    def test_the_number_of_queries_does_not_depend_on_the_holds(self):
        self.held()
        with CaptureQueriesContext(connection) as queries:
            self.offers()
        # The next request clears the log.
        count = len(queries)
        self.held()
        self.held()
        with self.assertNumQueries(count):
            self.offers()

    def test_only_one_module_holds_pieces(self):
        with self.assertRaises(ValueError):
            register_holds_provider("other", lambda ids: {})


class HeldPiecesAndLoansTests(HoldTestCase):
    """The other direction: held pieces can't be lent out."""

    def setUp(self):
        super().setUp()
        self.modules("sales", "loans")

    def modules(self, *names):
        InstanceSettings.objects.update(enabled_modules=list(names))

    def lend(self, quantity, **fields):
        return self.client.post("/api/loans/", {"entry": str(self.article.pk), "quantity": quantity, **fields}, format="json")

    def reserve(self, quantity, start=5, end=8):
        return self.client.post("/api/loans/reservations/", {
            "entry": str(self.article.pk), "quantity": quantity, "starts_on": self.day(start), "ends_on": self.day(end),
        }, format="json")

    def day(self, offset):
        return (timezone.localdate() + timedelta(days=offset)).isoformat()

    def test_held_pieces_are_not_lent_or_reserved(self):
        hold = self.held(8)
        for response in (self.lend(3), self.reserve(3)):
            self.assertError(response, 409, "entry_held_for_buyer")
            self.assertEqual(response.json()["params"], {"available": 2})
        several = {"items": [{"entry": str(self.article.pk), "quantity": 3}], "kits": []}
        self.assertError(self.client.post("/api/loans/lend/", several, format="json"), 409, "entries_not_available")
        self.assertEqual(self.lend(2).status_code, 201)
        self.release(hold)
        self.assertEqual(self.reserve(8).status_code, 201)

    def test_a_reservation_from_before_is_kept(self):
        self.assertEqual(self.reserve(4).status_code, 201)
        response = self.hold(7)
        self.assertError(response, 409, "sales_pieces_lent_out")
        self.assertEqual(response.json()["params"], {"available": 6})
        self.held(6)
        self.assertEqual(self.numbers(), (10, 0))

    def test_lent_pieces_can_be_held_but_are_sold_after_their_return(self):
        self.assertEqual(self.lend(4).status_code, 201)
        hold = self.held(10)
        response = self.sell_hold(hold, 7)
        self.assertError(response, 409, "sales_pieces_lent_out")
        self.assertEqual(response.json()["params"], {"available": 6})
        self.assertEqual(Hold.objects.get().quantity, 10)
        # The four that stay held are the lent ones.
        self.assertEqual(self.sell_hold(hold, 6).status_code, 201)
        self.assertEqual((self.quantity(), Hold.objects.get().quantity), (4, 4))
        self.assertError(self.sell_hold(hold, 1), 409, "sales_pieces_lent_out")
        Loan.objects.update(returned_at=timezone.now())
        self.assertEqual(self.sell_hold(hold, 4).status_code, 201)

    def test_pieces_of_other_holds_are_not_sold_instead_of_lent_ones(self):
        self.lend(4)
        first, second = self.held(5), self.held(5)
        self.assertError(self.sell_hold(first, 2), 409, "sales_pieces_lent_out")
        self.assertEqual(self.sell_hold(first, 1).status_code, 201)
        self.release(second)
        self.assertEqual(self.sell_hold(first, 4).status_code, 201)

    def test_lent_pieces_are_not_promised_to_a_buyer_and_a_reservation(self):
        self.lend(4)
        Reservation.objects.create(
            entry=self.article, reserved_by=self.user, quantity=4, starts_on=self.day(5), ends_on=self.day(6),
        )
        self.assertError(self.hold(3), 409, "sales_pieces_lent_out")
        self.held(2)

    def test_kits_and_the_status_see_held_pieces(self):
        kit = Kit.objects.create(name="Set", inventory=self.inventory)
        KitItem.objects.create(kit=kit, entry=self.article, quantity=3)
        hold = self.held(8)

        def status():
            return kits()[0].availability, get_availability([self.article])[self.article.pk]

        self.assertEqual(status(), ("unavailable", "available"))
        response = self.client.post(
            "/api/loans/lend/", {"items": [], "kits": [{"kit": kit.pk}]}, format="json",
        )
        self.assertIn(response.status_code, (400, 409))
        self.held(2)
        self.assertEqual(status(), ("unavailable", "unavailable"))
        self.release(hold)
        self.assertEqual(status(), ("available", "available"))

    def test_nothing_is_blocked_while_the_other_module_is_disabled(self):
        self.held(8)
        self.modules("loans")
        self.assertEqual(self.lend(5).status_code, 201)
        self.modules("sales")
        self.assertEqual(self.numbers(), (10, 2))
        self.assertEqual(self.hold(2).status_code, 201)

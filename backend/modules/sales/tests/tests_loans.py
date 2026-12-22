from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings
from inventory.models import InventoryEntry
from modules.loans.models import Loan, Reservation

from .tests import SalesTestCase


class LentPiecesTests(SalesTestCase):
    """Pieces that are lent out or reserved can't be sold."""

    def setUp(self):
        super().setUp()
        InstanceSettings.objects.update(enabled_modules=["sales", "loans"])
        self.set_currency()

    def lend(self, quantity, due_in=None):
        due = timezone.now() + timedelta(days=due_in) if due_in is not None else None
        return Loan.objects.create(entry=self.article, lent_by=self.user, quantity=quantity, due_at=due)

    def reserve(self, quantity, start, end):
        today = timezone.localdate()
        return Reservation.objects.create(
            entry=self.article, reserved_by=self.user, quantity=quantity,
            starts_on=today + timedelta(days=start), ends_on=today + timedelta(days=end),
        )

    def sellable(self):
        offer = self.state()["offer"]
        self.assertEqual(self.offers()[0]["sellable_pieces"], offer["sellable_pieces"])
        return offer["pieces_for_sale"], offer["sellable_pieces"]

    def test_lent_pieces_are_sold_only_after_their_return(self):
        self.offer()
        for due_in in (None, 5, -5):
            with self.subTest(due_in=due_in):
                loan = self.lend(4, due_in)
                self.assertEqual(self.sellable(), (10, 6))
                response = self.sell(7)
                self.assertError(response, 409, "sales_pieces_lent_out")
                self.assertEqual(response.json()["params"], {"available": 6})
                self.assertEqual(self.quantity(), 10)
                loan.returned_at = timezone.now()
                loan.save()
                self.assertEqual(self.sellable(), (10, 10))

    def test_the_number_of_queries_does_not_depend_on_the_offers(self):
        self.offer()
        self.lend(4)
        with CaptureQueriesContext(connection) as queries:
            self.offers()
        count = len(queries)
        for name in ("One", "Two"):
            entry = InventoryEntry.objects.create(name=name, inventory=self.inventory, type="article", quantity=3)
            self.offer(entry=entry)
            Loan.objects.create(entry=entry, lent_by=self.user, quantity=1)
        with self.assertNumQueries(count):
            self.assertEqual([offer["sellable_pieces"] for offer in self.offers()], [6, 2, 2])

    def test_the_kept_pieces_can_be_the_lent_ones(self):
        self.offer(stock_number=2)
        self.lend(2)
        self.assertEqual(self.sellable(), (8, 8))
        self.lend(1)
        self.assertEqual(self.sellable(), (8, 7))
        self.assertEqual(self.sell(7).status_code, 201)
        self.assertEqual((self.quantity(), self.sellable()), (3, (1, 0)))

    def test_later_reservations_count_too(self):
        self.offer()
        self.reserve(3, 5, 8)
        self.reserve(4, 7, 9)
        self.reserve(6, 20, 21)
        # On the worst day, two of them overlap.
        self.assertEqual(self.sellable(), (10, 3))
        self.assertError(self.sell(4), 409, "sales_pieces_lent_out")
        Reservation.objects.update(cancelled_at=timezone.now())
        self.assertEqual(self.sellable(), (10, 10))

    def test_pieces_that_are_not_for_sale_keep_their_own_error(self):
        self.offer(stock_number=2)
        self.lend(5)
        self.assertError(self.sell(9), 409, "sales_not_enough_pieces")

    def test_everything_lent_out(self):
        self.offer()
        self.lend(12)
        self.assertEqual(self.sellable(), (10, 0))
        self.assertError(self.sell(1), 409, "sales_pieces_lent_out")

    def test_loans_of_other_articles_do_not_matter(self):
        self.offer()
        other = InventoryEntry.objects.create(name="Vice", inventory=self.inventory, type="article", quantity=3)
        Loan.objects.create(entry=other, lent_by=self.user, quantity=3)
        self.assertEqual(self.sellable(), (10, 10))

    def test_nothing_is_blocked_while_loans_are_disabled(self):
        self.offer()
        self.lend(4)
        InstanceSettings.objects.update(enabled_modules=["sales"])
        self.assertEqual(self.sellable(), (10, 10))
        self.assertEqual(self.sell(10).status_code, 201)

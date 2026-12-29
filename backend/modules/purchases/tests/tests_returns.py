import random
from datetime import date
from decimal import Decimal

from inventory.models import InventoryEntry

from ..costs import exact_shares, price_per_piece
from ..models import Purchase, PurchaseReturn
from .base import PurchasesTestCase


class ReturnTests(PurchasesTestCase):
    def get(self, purchase):
        return self.call(self.viewer, "get", f"purchases/{purchase['uuid']}/").json()

    def test_some_pieces_go_back(self):
        purchase = self.purchase(self.line("50.00", quantity=5, kind="stock"), postage="5.00")
        self.assertEqual(self.quantity(), 15)
        response = self.return_pieces(
            purchase, quantity=2, refund="20.00", returned_on="2026-03-10", note="Wrong size",
        )
        self.assertEqual(response.status_code, 201)
        line = response.json()["lines"][0]
        returned = PurchaseReturn.objects.get()
        self.assertEqual(line["returns"], [{
            "id": returned.pk, "quantity": 2, "refund": "20.00", "returned_on": "2026-03-10", "stock_removed": 2,
            "note": "Wrong size",
        }])
        self.assertEqual(returned.returned_on, date(2026, 3, 10))
        # 55 were paid and 20 refunded: 35 for the three pieces that stay. The receipt itself doesn't change.
        self.assertEqual((line["left"], line["price_per_piece"]), (3, "11.67"))
        self.assertEqual((line["quantity"], line["share"], response.json()["total"]), (5, "55.00", "55.00"))
        self.assertEqual((self.quantity(), line["stock"]), (13, 13))
        self.assertEqual(self.card()["lines"][0]["left"], 3)

    def test_several_times_but_at_most_all_pieces(self):
        purchase = self.purchase(self.line("30.00", quantity=3))
        self.give_back(purchase, quantity=2, refund="20.00")
        self.assertError(self.return_pieces(purchase, quantity=2), 400, "purchases_return_too_many")
        self.assertEqual(self.return_pieces(purchase, quantity=2).json()["params"], {"left": 1})
        self.assertEqual(self.quantity(), 8)
        self.give_back(purchase, quantity=1, refund="10.00")
        line = self.get(purchase)["lines"][0]
        self.assertEqual((line["left"], line["price_per_piece"], self.quantity()), (0, None, 7))
        self.assertError(self.return_pieces(purchase), 400, "purchases_return_too_many")

    def test_refunds_can_include_the_postage_but_not_more_than_everything(self):
        purchase = self.purchase(self.line("10.00"), self.line("20.00", quantity=2), postage="5.00")
        self.give_back(purchase, refund="15.00")
        # Nothing below zero for a line whose refund includes the postage of others.
        self.assertIsNone(self.get(purchase)["lines"][0]["price_per_piece"])
        self.assertEqual(self.get(purchase)["lines"][1]["price_per_piece"], "11.67")
        before = self.quantity()
        self.assertError(self.return_pieces(purchase, 1, refund="20.01"), 400, "purchases_refund_too_high")
        self.assertEqual((self.quantity(), PurchaseReturn.objects.count()), (before, 1))
        self.give_back(purchase, 1, refund="20.00")

    def test_a_refund_above_the_share_leaves_no_negative_price(self):
        purchase = self.purchase(self.line("4.00", quantity=2), self.line("20.00"))
        self.give_back(purchase, refund="6.00")
        self.assertEqual(self.get(purchase)["lines"][0]["price_per_piece"], "0.00")

    def test_corrections_keep_the_refunds_possible(self):
        purchase = self.purchase(self.line("0.00"), self.line("20.00", quantity=2))
        self.give_back(purchase, refund="15.00")
        path, line = f"purchases/{purchase['uuid']}/", purchase["lines"][1]["id"]
        cheaper = {"lines": [{"id": line, "amount": "14.99"}]}
        self.assertError(self.call(self.recorder, "patch", path, cheaper), 400, "purchases_refund_too_high")
        self.assertError(self.call(self.recorder, "patch", path, {"discount": "6"}), 400, "purchases_refund_too_high")
        response = self.call(self.recorder, "delete", f"lines/{line}/?remove_stock=true")
        self.assertError(response, 400, "purchases_refund_too_high")
        self.assertEqual(self.get(purchase)["total"], "20.00")

    def test_unknown_price(self):
        purchase = self.purchase(self.line(None, quantity=2))
        self.give_back(purchase, refund="99.00")
        self.assertIsNone(self.get(purchase)["lines"][0]["price_per_piece"])

    def test_invalid_values_are_refused(self):
        purchase = self.purchase(self.line(quantity=3))
        for fields in (
            {"quantity": 0}, {"quantity": -1}, {"quantity": 1.5}, {"quantity": None}, {"refund": "-1"},
            {"refund": "1.001"}, {"refund": None}, {"returned_on": "yesterday"}, {"note": "x" * 501},
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.return_pieces(purchase, **fields).status_code, 400)
        self.assertEqual((PurchaseReturn.objects.count(), self.quantity()), (0, 10))

    def test_the_stock_can_stay(self):
        purchase = self.purchase(self.line(quantity=3))
        self.give_back(purchase, quantity=2, remove_stock=False)
        self.assertEqual((self.quantity(), PurchaseReturn.objects.get().stock_removed), (10, 0))

    def test_only_pieces_that_are_counted_leave_the_stock(self):
        purchase = self.purchase(self.line(quantity=30))
        returned = self.give_back(purchase, quantity=12)
        self.assertEqual((self.quantity(), PurchaseReturn.objects.get().stock_removed), (0, 10))
        self.call(self.recorder, "delete", f"returns/{returned}/")
        self.assertEqual(self.quantity(), 10)

    def test_articles_that_are_gone_or_moved_keep_their_stock(self):
        moved = InventoryEntry.objects.create(name="Vise", inventory=self.inventory, type="article", quantity=4)
        purchase = self.purchase(self.line(quantity=2), self.line(quantity=2, entry=moved))
        returned = self.give_back(purchase, 1)
        moved.refresh_from_db()
        moved.inventory = self.elsewhere
        moved.save()
        self.article.delete()
        for line in (0, 1):
            self.give_back(purchase, line)
        self.assertEqual(self.quantity(moved), 3)
        self.assertEqual(self.call(self.recorder, "delete", f"returns/{returned}/").status_code, 200)
        self.assertEqual(self.quantity(moved), 3)

    def test_a_deleted_return_puts_the_pieces_back(self):
        purchase = self.purchase(self.line("30.00", quantity=3, kind="stock"))
        returned = self.give_back(purchase, quantity=2, refund="5.00")
        response = self.call(self.recorder, "delete", f"returns/{returned}/")
        line = response.json()["lines"][0]
        self.assertEqual((line["left"], line["returns"], line["price_per_piece"]), (3, [], "10.00"))
        self.assertEqual(self.quantity(), 13)
        self.assertEqual(self.call(self.recorder, "delete", f"returns/{returned}/").status_code, 404)
        self.assertEqual(self.quantity(), 13)

    def test_undoing_does_not_take_returned_pieces_twice(self):
        for undo in ("purchase", "line"):
            with self.subTest(undo=undo):
                purchase = self.purchase(self.line("30.00", quantity=5, kind="stock"))
                self.give_back(purchase, quantity=2)
                self.assertEqual(self.quantity(), 13)
                path = f"purchases/{purchase['uuid']}/" if undo == "purchase" else f"lines/{purchase['lines'][0]['id']}/"
                response = self.call(self.recorder, "delete", f"{path}?remove_stock=true")
                self.assertIn(response.status_code, (200, 204))
                self.assertEqual((self.quantity(), PurchaseReturn.objects.count()), (10, 0))
        # The line that only documented the purchase had added nothing.
        purchase = self.purchase(self.line(quantity=5))
        self.give_back(purchase, quantity=2)
        self.call(self.recorder, "delete", f"purchases/{purchase['uuid']}/?remove_stock=true")
        self.assertEqual(self.quantity(), 8)
        self.assertEqual(Purchase.objects.filter(pk=purchase["uuid"]).count(), 0)


class PriceOfTheRestTests(PurchasesTestCase):
    def test_refunds_and_the_rest_make_up_the_total(self):
        """As long as no refund is above the share of its line, what the rest cost and the refunds are the total."""
        numbers = random.Random(216)
        for _ in range(1000):
            quantities = [numbers.randint(1, 9) for _ in range(numbers.randint(1, 5))]
            amounts = [Decimal(numbers.randint(1, 50_000)) / 100 for _ in quantities]
            postage = Decimal(numbers.randint(0, 2_000)) / 100
            rest = Decimal(0)
            refunds = Decimal(0)
            for share, quantity in zip(exact_shares(amounts, quantities, postage, 0), quantities, strict=True):
                refund = Decimal(numbers.randint(0, int(share * 100))) / 100
                left = numbers.randint(1, quantity)
                price = price_per_piece(share, refund, left)
                self.assertGreaterEqual(price, 0)
                rest += price * left
                refunds += refund
            # Each price is rounded once, so every piece can be off by half a cent.
            self.assertLessEqual(abs(rest + refunds - sum(amounts) - postage), Decimal("0.005") * sum(quantities))

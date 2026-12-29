from decimal import Decimal
from fractions import Fraction
from random import Random

from django.test import SimpleTestCase

from ..costs import exact_shares, rounded_shares, to_cent, total
from .base import PurchasesTestCase


def money(*values):
    return [None if value is None else Decimal(value) for value in values]


class CostTests(SimpleTestCase):
    def shares(self, amounts, quantities, postage="0", discount="0"):
        return exact_shares(money(*amounts), quantities, Decimal(postage), Decimal(discount))

    def test_shares_always_add_up_to_the_total(self):
        random = Random(20261223)

        def cents(highest):
            return Decimal(random.randint(0, highest)) / 100

        for attempt in range(5000):
            lines = random.randint(1, 12)
            # Many free lines and small amounts, because that is where rounding is hardest.
            amounts = [random.choice((Decimal(0), cents(5), cents(500), cents(99_999_999))) for _ in range(lines)]
            quantities = [random.choice((1, 2, 3, 7, random.randint(1, 1_000_000))) for _ in range(lines)]
            postage = random.choice((Decimal(0), cents(10), cents(2000)))
            discount = min(random.choice((Decimal(0), cents(10), cents(100_000))), sum(amounts) + postage)
            with self.subTest(attempt=attempt, amounts=amounts, postage=postage, discount=discount):
                shares = exact_shares(amounts, quantities, postage, discount)
                paid = total(amounts, postage, discount)
                self.assertEqual(sum(shares), Fraction(paid))
                rounded = rounded_shares(shares)
                self.assertEqual(sum(rounded), paid)
                for share, cent in zip(shares, rounded, strict=True):
                    self.assertGreaterEqual(cent, 0)
                    self.assertLess(abs(share - Fraction(cent)), Fraction(1, 100))

    def test_postage_follows_the_amounts(self):
        # The example of the docs: 2 for 40 in all, 1 for 40, postage 8.
        self.assertEqual(self.shares(["40", "40"], [2, 1], postage="8"), [44, 44])
        self.assertEqual(self.shares(["30", "10"], [1, 1], discount="4"), [27, 9])
        self.assertEqual(self.shares(["30", "10"], [1, 1], postage="8", discount="4"), [33, 11])

    def test_a_free_line_gets_no_postage_while_others_cost_something(self):
        self.assertEqual(self.shares(["10", "0"], [1, 5], postage="2"), [12, 0])

    def test_pieces_decide_if_everything_was_free(self):
        self.assertEqual(self.shares(["0", "0"], [1, 3], postage="4"), [1, 3])
        self.assertEqual(self.shares(["0", "0"], [1, 3]), [0, 0])

    def test_with_an_unknown_amount_nothing_is_split(self):
        shares = self.shares(["10", None], [1, 1], postage="5", discount="1")
        self.assertEqual(shares, [10, None])
        self.assertEqual(rounded_shares(shares), money("10.00", None))
        self.assertIsNone(total(money("10", None), Decimal(5), Decimal(1)))

    def test_a_purchase_without_lines_has_no_total(self):
        self.assertIsNone(total([], Decimal(5), Decimal(0)))
        self.assertEqual(rounded_shares(self.shares([], [], postage="5")), [])

    def test_missing_cents_go_to_the_lines_that_lost_the_most(self):
        shares = self.shares(["1", "1", "1"], [1, 1, 1], discount="1")
        self.assertEqual(rounded_shares(shares), money("0.67", "0.67", "0.66"))

    def test_single_prices_are_rounded_half_up(self):
        self.assertEqual(to_cent(Fraction(10, 3)), Decimal("3.33"))
        self.assertEqual(to_cent(Fraction(5, 1000)), Decimal("0.01"))


class CostApiTests(PurchasesTestCase):
    def test_three_pieces_for_ten(self):
        [line] = self.purchase(self.line("10.00", quantity=3))["lines"]
        self.assertEqual((line["amount"], line["share"], line["price_per_piece"]), ("10.00", "10.00", "3.33"))

    def test_example_with_postage(self):
        purchase = self.purchase(self.line("40", quantity=2), self.line("40"), postage="8")
        self.assertEqual(purchase["total"], "88.00")
        self.assertEqual([line["price_per_piece"] for line in purchase["lines"]], ["22.00", "44.00"])

    def test_discount_can_not_be_higher_than_everything_else(self):
        self.assertEqual(self.purchase(self.line("10"), postage="5", discount="15")["total"], "0.00")
        self.assertError(self.post_purchase(self.line("10"), postage="5", discount="15.01"), 400, "purchases_discount_too_high")
        self.assertEqual(self.call(self.viewer, "get", f"{self.base}purchases/").json()["count"], 1)

    def test_unknown_and_free_are_different(self):
        purchase = self.purchase(self.line(None), self.line("0"), self.line("4"), postage="3", discount="100")
        self.assertIsNone(purchase["total"])
        self.assertEqual([line["price_per_piece"] for line in purchase["lines"]], [None, "0.00", "4.00"])
        self.assertEqual([line["amount"] for line in purchase["lines"]], [None, "0.00", "4.00"])

"""What articles had cost, for other modules (modules/costs.py)."""

from decimal import Decimal
from fractions import Fraction
from random import Random
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext

from account_auth.models import InstanceSettings
from inventory.models import InventoryEntry
from modules import costs
from modules.costs import Basis, Cost, CostQuestion, can_see_costs

from ..models import PurchaseLine
from ..prices import article_prices
from .base import PurchasesTestCase


class PricesTestCase(PurchasesTestCase):
    def cost(self, quantity=1, *pieces, entry=None, currency="EUR"):
        question = CostQuestion((entry or self.article).pk, quantity, pieces)
        [found] = costs.costs(self.inventory.pk, [question], currency)
        return found

    def assertCost(self, found, amount, basis, currency="EUR"):
        expected = (None if amount is None else Decimal(amount), basis, currency)
        self.assertEqual((found.amount, found.basis, found.currency), expected)

    def assertPrices(self, found, *prices):
        prices_found = found.prices
        self.assertEqual(
            [str(price) for price in (prices_found.average, prices_found.lowest, prices_found.highest, prices_found.last)],
            list(prices),
        )

    def linked(self, purchase, line=0):
        """The ids of the pieces of a line, as the database has them."""
        rows = PurchaseLine.objects.get(pk=purchase["lines"][line]["id"]).pieces.all()
        return [row.piece_id for row in rows]


class AverageTests(PricesTestCase):
    def test_the_example_of_the_docs(self):
        # 2 for 40 in all and 1 for 40, postage 8.
        self.purchase(self.line("40.00", quantity=2), self.line("40.00"), postage="8.00")
        found = self.cost()
        self.assertCost(found, "29.33", Basis.AVERAGE)
        self.assertPrices(found, "29.33", "22.00", "44.00", "22.00")
        self.assertEqual((found.prices.known, found.prices.bought, found.without_shares), (3, 3, False))
        # Rounded once, not per piece.
        self.assertCost(self.cost(3), "88.00", Basis.AVERAGE)

    def test_one_price(self):
        self.purchase(self.line("10.00", quantity=3))
        self.assertCost(self.cost(), "3.33", Basis.PRICE)
        self.assertCost(self.cost(3), "10.00", Basis.PRICE)
        self.purchase(self.line("6.66", quantity=2))
        self.assertCost(self.cost(), "3.33", Basis.PRICE)

    def test_the_last_price_is_that_of_the_latest_purchase(self):
        self.purchase(self.line("20.00"), purchased_on="2026-05-01")
        self.purchase(self.line("10.00"), purchased_on="2026-02-01")
        self.purchase(self.line("90.00"), purchased_on=None)
        self.assertEqual(str(self.cost().prices.last), "20.00")

    def test_without_any_date_the_one_recorded_last_counts(self):
        self.purchase(self.line("20.00"), purchased_on=None)
        self.purchase(self.line("10.00"), purchased_on=None)
        self.assertEqual(str(self.cost().prices.last), "10.00")

    def test_discount_and_refunds_lower_the_price_and_returned_pieces_do_not_count(self):
        purchase = self.purchase(self.line("44.00", quantity=4), discount="4.00")
        self.assertCost(self.cost(), "10.00", Basis.PRICE)
        self.give_back(purchase, quantity=2, refund="25.00")
        found = self.cost()
        self.assertCost(found, "7.50", Basis.PRICE)
        self.assertEqual((found.prices.known, found.prices.bought), (2, 2))
        self.give_back(purchase, quantity=2, refund="15.00")
        self.assertEqual(self.cost(), Cost())

    def test_unknown_prices_are_left_out_and_counted(self):
        self.purchase(self.line("30.00", quantity=3))
        self.purchase(self.line(None, quantity=2))
        found = self.cost()
        self.assertCost(found, "10.00", Basis.PRICE)
        self.assertEqual((found.prices.known, found.prices.bought), (3, 5))

    def test_free_is_a_price(self):
        self.purchase(self.line("0.00"))
        self.assertCost(self.cost(2), "0.00", Basis.PRICE)

    def test_without_a_known_price_the_cost_is_unknown(self):
        self.assertEqual(self.cost(), Cost())
        self.purchase(self.line(None))
        self.assertEqual(self.cost(), Cost())

    def test_an_unknown_price_in_the_purchase_leaves_postage_out(self):
        saw = InventoryEntry.objects.create(name="Saw", inventory=self.inventory, type="article", quantity=1)
        self.purchase(self.line("10.00"), self.line(None, entry=saw), postage="5.00")
        found = self.cost()
        self.assertCost(found, "10.00", Basis.PRICE)
        self.assertTrue(found.without_shares)
        # Without postage and discount, nothing is missing.
        self.purchase(self.line("10.00"), self.line(None, entry=saw))
        self.purchase(self.line("7.00", entry=saw))
        self.assertFalse(self.cost(entry=saw).without_shares)

    def test_other_lines_only_matter_for_the_postage(self):
        saw = InventoryEntry.objects.create(name="Saw", inventory=self.inventory, type="article", quantity=1)
        self.purchase(self.line("10.00"), self.line("30.00", entry=saw), postage="8.00")
        self.assertCost(self.cost(), "12.00", Basis.PRICE)
        self.assertCost(self.cost(entry=saw), "36.00", Basis.PRICE)

    def test_currencies_are_never_mixed(self):
        self.purchase(self.line("10.00"), purchased_on="2026-01-01")
        self.purchase(self.line("50.00"), purchased_on="2026-02-01", currency="USD")
        self.purchase(self.line("70.00"), purchased_on="2026-01-15", currency="CHF")
        found = self.cost()
        self.assertCost(found, "10.00", Basis.PRICE)
        self.assertPrices(found, "10.00", "10.00", "10.00", "10.00")
        self.assertEqual((found.prices.known, found.prices.bought), (1, 3))
        self.assertCost(self.cost(currency="CHF"), "70.00", Basis.PRICE, "CHF")
        # None in this currency: that of the latest purchase.
        self.assertCost(self.cost(currency="GBP"), "50.00", Basis.PRICE, "USD")
        self.assertCost(self.cost(currency=""), "50.00", Basis.PRICE, "USD")

    def test_an_article_in_another_inventory_has_no_cost(self):
        self.purchase(self.line("10.00"))
        self.article.inventory = self.elsewhere
        self.article.save()
        self.assertEqual(self.cost(), Cost())
        self.assertEqual(article_prices(self.inventory.pk), {})
        self.assertEqual(article_prices(self.elsewhere.pk), {})


class PieceTests(PricesTestCase):
    def setUp(self):
        super().setUp()
        self.cheap = self.purchase(
            self.line("20.00", quantity=2, kind="stock", pieces=[{"serial_number": "SN-1"}]), purchased_on="2026-01-01",
        )
        self.dear = self.purchase(
            self.line("40.00", kind="stock", pieces=[{"serial_number": "SN-2"}]), purchased_on="2026-02-01", postage="4.00",
        )
        [self.one], [self.two] = self.linked(self.cheap), self.linked(self.dear)

    def test_each_piece_counts_on_its_own(self):
        self.assertCost(self.cost(1, self.one), "10.00", Basis.PIECE)
        self.assertCost(self.cost(1, self.two), "44.00", Basis.PIECE)
        found = self.cost(2, self.one, self.two)
        self.assertCost(found, "54.00", Basis.PIECE)
        self.assertEqual(found.own, 2)

    def test_the_others_count_with_the_average(self):
        # The average is (20 + 44) / 3.
        found = self.cost(3, self.two)
        self.assertCost(found, "86.67", Basis.AVERAGE)
        self.assertEqual((found.own, str(found.prices.average)), (1, "21.33"))

    def test_a_piece_without_a_purchase_counts_with_the_average(self):
        [unknown] = self.record_pieces("SN-3").values()
        found = self.cost(1, unknown)
        self.assertCost(found, "21.33", Basis.AVERAGE)
        self.assertEqual(found.own, 0)

    def test_a_piece_with_an_unknown_price_is_unknown(self):
        self.call(self.recorder, "patch", f"purchases/{self.dear['uuid']}/", {
            "lines": [{"id": self.dear["lines"][0]["id"], "amount": None}],
        })
        self.assertCost(self.cost(1, self.two), None, Basis.UNKNOWN, "")
        self.assertCost(self.cost(2, self.one, self.two), "10.00", Basis.AT_LEAST)
        self.assertCost(self.cost(2, self.two), "10.00", Basis.AT_LEAST)

    def test_postage_is_missing_in_the_price_of_a_piece(self):
        self.purchase(self.line("5.00", pieces=[{"piece": str(self.one)}]), self.line(None), postage="3.00")
        self.assertTrue(self.cost(1, self.one).without_shares)
        self.assertTrue(self.cost(1).without_shares)
        self.assertFalse(self.cost(1, self.two).without_shares)

    def test_pieces_from_several_currencies_have_no_sum(self):
        self.call(self.recorder, "patch", f"purchases/{self.dear['uuid']}/", {"currency": "USD"})
        self.assertCost(self.cost(1, self.two), "44.00", Basis.PIECE, "USD")
        self.assertCost(self.cost(2, self.one, self.two), None, Basis.CURRENCIES, "")
        self.assertCost(self.cost(2, self.two), None, Basis.CURRENCIES, "")
        self.assertCost(self.cost(2, self.two, currency="USD"), "88.00", Basis.PRICE, "USD")

    def test_the_latest_purchase_of_a_piece_counts(self):
        self.purchase(self.line("5.00", pieces=[{"piece": str(self.two)}]), purchased_on="2026-03-01")
        self.assertCost(self.cost(1, self.two), "5.00", Basis.PIECE)

    def test_a_returned_piece_is_no_longer_in_its_purchase(self):
        again = self.purchase(
            self.line("10.00", quantity=2, pieces=[{"piece": str(self.two)}]), purchased_on="2026-03-01",
        )
        self.assertCost(self.cost(1, self.two), "5.00", Basis.PIECE)
        self.give_back(again, refund="5.00", pieces=[str(self.two)])
        self.assertCost(self.cost(1, self.two), "44.00", Basis.PIECE)


class ManyArticlesTests(PricesTestCase):
    def test_the_costs_of_an_inventory_add_up_to_what_was_paid(self):
        """Without returns, all bought pieces together cost what is on the receipts."""
        random = Random(20261223)
        entries = InventoryEntry.objects.bulk_create(
            InventoryEntry(name=f"Part {number}", identifier=f"PART{number}", inventory=self.inventory, type="article", quantity=1)
            for number in range(8)
        )
        paid = Decimal(0)
        for _ in range(25):
            lines = [
                self.line(str(Decimal(random.randint(0, 9999)) / 100), quantity=random.randint(1, 7), entry=entry)
                for entry in random.sample(entries, random.randint(1, 6))
            ]
            postage = Decimal(random.randint(0, 900)) / 100
            paid += sum(Decimal(line["amount"]) for line in lines) + postage
            self.purchase(*lines, postage=str(postage))
        found = article_prices(self.inventory.pk)
        total = sum(
            (article.exact_average("EUR") * sum(line.pieces for line in article.lines) for article in found.values()),
            Fraction(0),
        )
        self.assertEqual(total, Fraction(paid))
        for pk, article in found.items():
            self.assertEqual(article_prices(self.inventory.pk, {pk}), {pk: article})

    def test_the_number_of_queries_stays_the_same(self):
        def ask(*entries):
            with CaptureQueriesContext(connection) as queries:
                answers = costs.costs(self.inventory.pk, [CostQuestion(entry.pk, 1) for entry in entries], "EUR")
                article_prices(self.inventory.pk)
            return len(queries), [str(answer.amount) for answer in answers]

        self.purchase(self.line("1.00", kind="stock", pieces=[{"serial_number": "SN-1"}]))
        before, _ = ask(self.article)
        entries = [
            InventoryEntry.objects.create(name=f"Part {number}", inventory=self.inventory, type="article", quantity=1)
            for number in range(5)
        ]
        for number, entry in enumerate(entries):
            purchase = self.purchase(self.line(f"{number}.00", quantity=2, entry=entry), self.line("1.00"))
            self.give_back(purchase)
        self.assertEqual(ask(self.article, *entries), (before, ["1.00", "0.00", "1.00", "2.00", "3.00", "4.00"]))


class ProviderTests(PricesTestCase):
    def setUp(self):
        super().setUp()
        self.purchase(self.line("10.00"))

    def seeing(self):
        users = (self.owner, self.recorder, self.viewer, self.member, self.stranger)
        return [can_see_costs(user, self.inventory.pk) for user in users]

    def test_who_may_see_purchases_may_see_costs(self):
        self.assertEqual(self.seeing(), [True, True, True, False, False])
        self.call(self.owner, "patch", self.base, {"all_members": "see"})
        self.assertEqual(self.seeing(), [True, True, True, True, False])
        self.inventory.users.remove(self.owner)
        self.assertFalse(can_see_costs(self.owner, self.inventory.pk))
        # Nobody has set purchases up there.
        self.assertFalse(can_see_costs(self.stranger, self.elsewhere.pk))

    def test_while_purchases_is_disabled_nothing_is_known(self):
        InstanceSettings.objects.update(enabled_modules=[])
        self.assertEqual(self.cost(), Cost())
        self.assertEqual(self.seeing(), [False] * 5)

    def test_without_a_provider_nothing_is_known(self):
        with mock.patch.object(costs, "_registered", None):
            self.assertEqual(self.cost(), Cost())
            self.assertEqual(self.seeing(), [False] * 5)

    def test_only_one_module_provides_costs(self):
        with self.assertRaises(ValueError):
            costs.register_costs_provider("other", lambda *_: [], lambda *_: True)

    def test_no_questions(self):
        with self.assertNumQueries(0):
            self.assertEqual(costs.costs(self.inventory.pk, [], "EUR"), [])

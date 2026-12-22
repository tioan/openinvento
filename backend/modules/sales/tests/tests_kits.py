from decimal import Decimal
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext

from account_auth.models import InstanceSettings
from inventory.models import InventoryEntry
from modules.holds import held_for_buyers
from modules.loans.models import Kit, KitItem, Loan

from .. import stock
from ..models import Hold, KitOffer, Offer, Sale, SaleItem
from .tests import SalesTestCase


class KitTestCase(SalesTestCase):
    """A kit of 2 of the 10 clamps and the only saw."""

    def setUp(self):
        super().setUp()
        InstanceSettings.objects.update(enabled_modules=["sales", "loans"])
        self.set_currency()
        self.saw = InventoryEntry.objects.create(name="Saw", inventory=self.inventory, type="article", quantity=3)
        self.kit = self.make_kit("Bench", (self.article, 2), (self.saw, 1))

    def make_kit(self, name, *items, inventory=None):
        kit = Kit.objects.create(name=name, inventory=inventory or self.inventory)
        for entry, quantity in items:
            KitItem.objects.create(kit=kit, entry=entry, quantity=quantity)
        return kit

    def kit_url(self, path="", kit=None):
        return f"/api/sales/kits/{(kit or self.kit).pk}/{path}"

    def offer_kit(self, kit=None, **fields):
        return self.client.put(self.kit_url(kit=kit), {"price": "40", **fields}, format="json")

    def sell_kit(self, quantity=1, price="40"):
        return self.client.post(self.kit_url("sell/"), {"quantity": quantity, "price": price}, format="json")

    def hold_kit(self, quantity=1, **fields):
        return self.client.post(self.kit_url("holds/"), {"quantity": quantity, **fields}, format="json")

    def sell_hold(self, hold_id, quantity=1, price="40"):
        return self.client.post(
            f"/api/sales/holds/{hold_id}/sell/", {"quantity": quantity, "price": price}, format="json",
        )

    def kits(self):
        return self.client.get(f"/api/sales/inventories/{self.inventory.pk}/kits/").json()

    def numbers(self):
        offer = self.kits()[0]["offer"]
        return offer["pieces_for_sale"], offer["unheld_pieces"], offer["sellable_pieces"]

    def quantities(self):
        self.saw.refresh_from_db()
        return self.quantity(), self.saw.quantity


class KitOfferTests(KitTestCase):
    def test_kits_are_listed_with_and_without_an_offer(self):
        [kit] = self.kits()
        self.assertEqual((kit["name"], kit["exists"], kit["has_box"], kit["offer"]), ("Bench", True, False, None))
        self.assertEqual([(item["entry_name"], item["quantity"]) for item in kit["items"]], [("Clamp", 2), ("Saw", 1)])
        response = self.offer_kit(negotiable=True, note="Complete")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), self.kits()[0])
        offer = response.json()["offer"]
        self.assertEqual((offer["price"], offer["negotiable"], offer["note"]), ("40.00", True, "Complete"))
        self.assertEqual(KitOffer.objects.get().created_by, self.user)

    def test_the_scarcest_article_decides_how_many(self):
        self.offer_kit()
        self.assertEqual(self.numbers(), (3, 3, 3))
        self.offer(stock_number=5)
        self.assertEqual(self.numbers(), (2, 2, 2))
        self.offer(stock_mode="fixed", stock_number=1)
        self.assertEqual((self.numbers(), self.kits()[0]["short"]), ((0, 0, 0), ["Clamp"]))

    def test_an_article_that_was_sold_out_does_not_come_back_through_a_kit(self):
        self.offer(price="5", stock_mode="fixed", stock_number=2)
        self.offer_kit()
        self.sell(2)
        self.assertEqual((self.numbers(), self.kits()[0]["short"]), ((0, 0, 0), ["Clamp"]))

    def test_a_price_needs_a_currency(self):
        self.inventory.sales_settings.delete()
        self.assertError(self.offer_kit(), 400, "sales_currency_required")
        self.assertEqual(self.offer_kit(price=None).status_code, 200)

    def test_a_kit_with_a_box_is_not_sold(self):
        self.offer_kit()
        area = InventoryEntry.objects.create(name="Garage", inventory=self.inventory, type="area")
        box = InventoryEntry.objects.create(name="Case", inventory=self.inventory, type="box", parent=area)
        KitItem.objects.create(kit=self.kit, entry=box)
        self.assertEqual((self.kits()[0]["has_box"], self.numbers()), (True, (0, 0, 0)))
        self.assertError(self.sell_kit(), 409, "sales_not_enough_pieces")
        self.assertError(self.offer_kit(), 400, "sales_kit_has_box")

    def test_taking_it_off_sale(self):
        self.offer_kit()
        held = self.hold_kit().json()["id"]
        self.assertError(self.client.delete(self.kit_url()), 409, "sales_offer_has_holds")
        self.client.delete(f"/api/sales/holds/{held}/")
        self.assertEqual(self.client.delete(self.kit_url()).status_code, 204)
        self.assertIsNone(self.kits()[0]["offer"])
        self.assertError(self.sell_kit(), 409, "sales_not_offered")
        self.assertError(self.hold_kit(), 409, "sales_not_offered")

    def test_kits_pause_while_loans_are_disabled(self):
        self.offer_kit()
        self.offer(price="5", only_in_kits=True)
        InstanceSettings.objects.update(enabled_modules=["sales"])
        self.assertEqual((self.kits(), self.state()["kits"]), ([], []))
        self.assertError(self.sell_kit(), 409, "sales_not_offered")
        self.assertError(self.sell(), 409, "sales_only_in_kits")

    def test_the_number_of_queries_does_not_depend_on_the_kits_without_an_offer(self):
        with CaptureQueriesContext(connection) as queries:
            self.kits()
        count = len(queries)
        self.make_kit("Other", (self.article, 1), (self.saw, 2))
        with self.assertNumQueries(count):
            self.kits()


class SellKitTests(KitTestCase):
    def setUp(self):
        super().setUp()
        self.offer_kit()

    def test_a_kit_is_one_sale_of_all_its_articles(self):
        self.offer(price="5", stock_mode="fixed", stock_number=6)
        response = self.sell_kit(2, "35.50")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.quantities(), (6, 1))
        self.assertEqual(Offer.objects.get().stock_number, 2)
        [sale] = self.client.get(f"/api/sales/inventories/{self.inventory.pk}/sales/").json()
        self.assertEqual(
            (sale["entry"], sale["kit_id"], sale["entry_name"], sale["quantity"], sale["price"], sale["currency"]),
            (None, self.kit.pk, "Bench", 2, "35.50", "EUR"),
        )
        self.assertEqual([(item["entry_name"], item["quantity"]) for item in sale["items"]], [("Clamp", 4), ("Saw", 2)])
        self.assertEqual(self.state()["last_sale"]["id"], sale["id"])

    def test_undo_puts_everything_back(self):
        self.offer(price="5", stock_mode="fixed", stock_number=6)
        sale = self.sell_kit(3).json()
        self.assertEqual(self.quantities(), (4, 0))
        self.assertIsNotNone(Offer.objects.get().ended_at)
        self.assertIsNotNone(KitOffer.objects.get().ended_at)
        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        self.assertEqual((self.quantities(), self.numbers()), ((10, 3), (3, 3, 3)))
        self.assertEqual((Offer.objects.get().stock_number, Offer.objects.get().ended_at), (6, None))
        self.assertEqual(self.undo(sale["id"]).status_code, 404)
        self.assertFalse(SaleItem.objects.exists())

    def test_restocking_does_not_offer_a_sold_out_kit_again(self):
        self.sell_kit(3)
        InventoryEntry.objects.filter(pk=self.saw.pk).update(quantity=5)
        self.assertEqual(self.numbers(), (0, 0, 0))
        self.offer_kit()
        self.assertEqual(self.numbers(), (2, 2, 2))

    def test_kept_pieces_are_not_sold_with_a_kit(self):
        self.offer(price="5", stock_number=7)
        response = self.sell_kit(2)
        self.assertError(response, 409, "sales_not_enough_pieces")
        self.assertEqual(response.json()["params"], {"available": 1})
        self.assertEqual(self.sell_kit(1).status_code, 201)
        # Paused, not ended: it returns with more clamps.
        self.assertIsNone(KitOffer.objects.get().ended_at)

    def test_lent_pieces_are_not_sold_with_a_kit(self):
        Loan.objects.create(entry=self.saw, lent_by=self.user, quantity=2)
        self.assertEqual(self.numbers(), (3, 3, 1))
        response = self.sell_kit(2)
        self.assertError(response, 409, "sales_pieces_lent_out")
        self.assertEqual(response.json()["params"], {"available": 1})
        self.assertEqual(self.quantities(), (10, 3))

    def test_an_article_that_disappears_at_the_same_moment(self):
        items = stock.lending.kits(pks=[self.kit.pk])[0].items
        InventoryEntry.objects.filter(pk=self.saw.pk).delete()
        with mock.patch.object(stock, "_kit_items", return_value=items):
            self.assertError(self.sell_kit(), 409, "sales_not_enough_pieces")
            self.assertError(self.hold_kit(), 409, "sales_not_enough_pieces")
        self.assertEqual(self.quantity(), 10)

    def test_nothing_is_changed_if_recording_fails(self):
        with mock.patch.object(stock.SaleItem.objects, "bulk_create", side_effect=RuntimeError), \
                self.assertRaises(RuntimeError):
            stock.sell_kit(self.kit.pk, self.inventory.pk, self.user, 1, Decimal(1))
        self.assertEqual((self.quantities(), Sale.objects.count()), ((10, 3), 0))

    def test_a_sale_outlives_its_kit_and_articles(self):
        sale = self.sell_kit(1).json()
        Kit.objects.all().delete()
        self.saw.delete()
        [listed] = self.client.get(f"/api/sales/inventories/{self.inventory.pk}/sales/").json()
        self.assertEqual((listed["entry_name"], listed["can_restore"]), ("Bench", True))
        self.assertEqual([item["entry_name"] for item in listed["items"]], ["Clamp", "Saw"])
        self.article.refresh_from_db()
        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        self.assertEqual(self.quantity(), 10)

    def test_invalid_sales_are_refused(self):
        for quantity, price in ((0, "1"), (1, "-1"), (1, None)):
            self.assertEqual(self.sell_kit(quantity, price).status_code, 400)
        self.assertEqual(self.quantities(), (10, 3))


class OnlyInKitsTests(KitTestCase):
    def test_an_article_is_only_sold_with_its_kit(self):
        self.offer(price="5", only_in_kits=True)
        self.assertEqual(self.state()["kits"], [{"id": self.kit.pk, "name": "Bench", "is_offered": False}])
        self.assertError(self.sell(), 409, "sales_only_in_kits")
        url = f"/api/sales/entries/{self.article.pk}/holds/"
        self.assertError(self.client.post(url, {"quantity": 1}, format="json"), 409, "sales_only_in_kits")
        self.offer_kit()
        [offer] = self.offers()
        self.assertEqual((offer["only_in_kits"], offer["kits"][0]["is_offered"]), (True, True))
        self.assertEqual(self.sell_kit().status_code, 201)
        self.assertEqual(self.quantities(), (8, 2))

    def test_pieces_held_before_are_still_sold(self):
        self.offer(price="5")
        url = f"/api/sales/entries/{self.article.pk}/holds/"
        held = self.client.post(url, {"quantity": 1}, format="json").json()["id"]
        self.offer(price="5", only_in_kits=True)
        self.assertEqual(self.sell_hold(held, price="5").status_code, 201)


class HoldKitTests(KitTestCase):
    def setUp(self):
        super().setUp()
        self.offer(price="5")
        self.offer_kit()

    def test_a_held_kit_keeps_all_its_articles(self):
        response = self.hold_kit(2, note="For Robin")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(held_for_buyers([self.article.pk, self.saw.pk]), {self.article.pk: 4, self.saw.pk: 2})
        self.assertEqual(self.numbers(), (3, 1, 1))
        [hold] = self.kits()[0]["offer"]["holds"]
        self.assertEqual((hold["quantity"], hold["note"], hold["held_by"]), (2, "For Robin", "seller"))
        offer = self.state()["offer"]
        self.assertEqual((offer["held_pieces"], offer["sellable_pieces"], offer["holds"]), (4, 6, []))
        self.assertError(self.sell(7), 409, "sales_pieces_held")
        self.assertError(self.sell_kit(2), 409, "sales_pieces_held")
        lend = self.client.post("/api/loans/", {"entry": str(self.saw.pk), "quantity": 2}, format="json")
        self.assertError(lend, 409, "entry_held_for_buyer")

    def test_selling_some_of_the_held_kits(self):
        hold = self.hold_kit(3).json()["id"]
        self.assertError(self.sell_hold(hold, 4), 409, "sales_not_enough_pieces")
        self.assertEqual(self.sell_hold(hold, 1).status_code, 201)
        self.assertEqual((Hold.objects.get().quantity, self.quantities()), (2, (8, 2)))
        self.assertEqual(self.sell_hold(hold, 2).status_code, 201)
        self.assertFalse(Hold.objects.exists())
        self.assertEqual(self.sell_hold(hold, 1).status_code, 404)

    def test_the_buyer_gets_what_was_held(self):
        hold = self.hold_kit().json()["id"]
        KitItem.objects.filter(kit=self.kit, entry=self.saw).delete()
        self.assertEqual(self.sell_hold(hold).status_code, 201)
        self.assertEqual(self.quantities(), (8, 2))

    def test_held_kits_can_be_sold_or_released_after_the_kit_is_gone(self):
        first, second = self.hold_kit().json()["id"], self.hold_kit().json()["id"]
        Kit.objects.all().delete()
        [kit] = self.kits()
        self.assertEqual((kit["name"], kit["exists"], len(kit["offer"]["holds"])), ("Bench", False, 2))
        self.assertEqual(self.sell_hold(first).status_code, 201)
        self.assertEqual(self.client.delete(f"/api/sales/holds/{second}/").status_code, 204)
        self.assertEqual((self.kits(), self.quantities()), ([], (8, 2)))
        self.assertEqual(self.client.delete(self.kit_url()).status_code, 204)

    def test_reserved_pieces_are_not_held(self):
        response = self.client.post("/api/loans/reservations/", {
            "entry": str(self.saw.pk), "quantity": 2, "starts_on": "2099-01-01", "ends_on": "2099-01-02",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        response = self.hold_kit(2)
        self.assertError(response, 409, "sales_pieces_lent_out")
        self.assertEqual(response.json()["params"], {"available": 1})
        self.assertEqual(self.hold_kit(1).status_code, 201)

    def test_an_article_that_moved_away_is_not_sold_with_a_held_kit(self):
        hold = self.hold_kit().json()["id"]
        InventoryEntry.objects.filter(pk=self.saw.pk).update(inventory=self.other_inventory)
        self.assertEqual(held_for_buyers([self.saw.pk]), {})
        self.assertError(self.sell_hold(hold), 409, "sales_not_enough_pieces")
        self.assertEqual(self.quantities(), (10, 3))


class KitAccessTests(KitTestCase):
    def test_strangers_and_visitors(self):
        self.offer_kit()
        hold = self.hold_kit().json()["id"]
        data = {"quantity": 1, "price": "1"}
        requests = (
            ("get", f"/api/sales/inventories/{self.inventory.pk}/kits/"), ("put", self.kit_url()),
            ("delete", self.kit_url()), ("post", self.kit_url("sell/")), ("post", self.kit_url("holds/")),
            ("delete", f"/api/sales/holds/{hold}/"), ("post", f"/api/sales/holds/{hold}/sell/"),
            ("put", "/api/sales/kits/999999/"),
        )
        for user, expected in ((self.stranger, (404,)), (None, (401, 403))):
            self.client.force_authenticate(user)
            for method, url in requests:
                with self.subTest(user=user, method=method, url=url):
                    self.assertIn(getattr(self.client, method)(url, data, format="json").status_code, expected)
        self.assertEqual((KitOffer.objects.count(), Hold.objects.count(), Sale.objects.count()), (1, 1, 0))

from decimal import Decimal
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory.models import Inventory, InventoryEntry
from test_support import CREDENTIAL

from .. import stock
from ..models import Offer, Sale, SalesSettings


class SalesTestCase(TestCase):
    def setUp(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["sales"]
        settings.save()
        self.user = CustomUser.objects.create_user(username="seller", password=CREDENTIAL)
        self.stranger = CustomUser.objects.create_user(username="stranger", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Workshop")
        self.inventory.users.add(self.user)
        self.other_inventory = Inventory.objects.create(name="Elsewhere")
        self.other_inventory.users.add(self.stranger)
        self.article = InventoryEntry.objects.create(
            name="Clamp", inventory=self.inventory, type="article", quantity=10,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def set_currency(self, currency="EUR"):
        return self.client.patch(f"/api/sales/inventories/{self.inventory.pk}/", {"currency": currency}, format="json")

    def offer(self, entry=None, **fields):
        return self.client.put(f"/api/sales/entries/{(entry or self.article).pk}/", fields, format="json")

    def sell(self, quantity=1, price="5.00"):
        return self.client.post(
            f"/api/sales/entries/{self.article.pk}/sell/", {"quantity": quantity, "price": price}, format="json",
        )

    def undo(self, sale_id):
        return self.client.post(f"/api/sales/sales/{sale_id}/undo/")

    def state(self):
        return self.client.get(f"/api/sales/entries/{self.article.pk}/").json()

    def offers(self):
        return self.client.get(f"/api/sales/inventories/{self.inventory.pk}/offers/").json()

    def set_quantity(self, quantity):
        InventoryEntry.objects.filter(pk=self.article.pk).update(quantity=quantity)

    def quantity(self):
        self.article.refresh_from_db()
        return self.article.quantity

    def assertError(self, response, status, code):
        self.assertEqual((response.status_code, response.json()["code"]), (status, code))


class OfferTests(SalesTestCase):
    def test_article_is_not_for_sale_at_first(self):
        self.assertEqual(self.state(), {
            "inventory": str(self.inventory.pk), "currency": "", "is_public": False, "can_offer": True, "quantity": 10, "offer": None,
            "last_sale": None, "kits": [],
        })

    def test_offer_with_a_price_needs_a_currency(self):
        self.assertError(self.offer(price="5"), 400, "sales_currency_required")
        self.assertFalse(Offer.objects.exists())
        self.assertEqual(self.set_currency().status_code, 200)
        response = self.offer(price="5", negotiable=True, note="Like new")
        self.assertEqual(response.status_code, 200)
        offer = response.json()["offer"]
        self.assertEqual((offer["price"], offer["negotiable"], offer["note"]), ("5.00", True, "Like new"))
        self.assertEqual(Offer.objects.get().created_by, self.user)

    def test_without_a_price_or_for_free_there_is_no_currency_and_nothing_to_negotiate(self):
        for price in (None, "0"):
            with self.subTest(price=price):
                response = self.offer(price=price, negotiable=True)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.json()["offer"]["negotiable"])

    def test_put_replaces_the_offer(self):
        self.set_currency()
        self.offer(price="5", note="Old", stock_mode="fixed", stock_number=3)
        offer = self.offer(price="6").json()["offer"]
        self.assertEqual((offer["note"], offer["stock_mode"], offer["stock_number"]), ("", "keep", 0))
        self.assertEqual(Offer.objects.count(), 1)

    def test_invalid_values_are_refused(self):
        self.set_currency()
        for fields in (
            {"price": "-1"}, {"price": "1.234"}, {"price": "NaN"}, {"price": "123456789"}, {"stock_number": -1},
            {"stock_mode": "some"}, {"stock_mode": "fixed"}, {"note": "x" * 1001},
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.offer(**fields).status_code, 400)

    def test_invalid_currencies_are_refused(self):
        for currency in ("", "eur", "EURO", "€", "EUR\n1", None):
            with self.subTest(currency=currency):
                self.assertEqual(self.set_currency(currency).status_code, 400)

    def test_only_articles_can_be_offered(self):
        area = InventoryEntry.objects.create(name="Garage", inventory=self.inventory, type="area")
        self.assertError(self.offer(entry=area), 400, "sales_articles_only")

    def test_taking_it_off_sale(self):
        self.offer()
        self.assertEqual(self.client.delete(f"/api/sales/entries/{self.article.pk}/").status_code, 204)
        self.assertIsNone(self.state()["offer"])
        self.assertEqual(self.quantity(), 10)

    def test_list_holds_the_offers_with_their_article(self):
        self.offer(stock_number=2)
        [offer] = self.offers()
        self.assertEqual(
            (offer["entry"], offer["entry_name"], offer["quantity"], offer["pieces_for_sale"]),
            (str(self.article.pk), "Clamp", 10, 8),
        )

    def test_offer_does_not_move_to_another_inventory(self):
        self.offer()
        self.other_inventory.users.add(self.user)
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.assertIsNone(self.state()["offer"])
        self.assertEqual(self.offers(), [])
        self.assertEqual(self.client.get(f"/api/sales/inventories/{self.other_inventory.pk}/offers/").json(), [])
        self.assertError(self.sell(price="0"), 409, "sales_not_offered")
        self.assertEqual(self.offer().status_code, 200)
        self.assertEqual(len(self.client.get(f"/api/sales/inventories/{self.other_inventory.pk}/offers/").json()), 1)


class StockTests(SalesTestCase):
    def pieces(self):
        return self.state()["offer"]["pieces_for_sale"]

    def test_keep_follows_the_stock(self):
        self.offer(stock_number=2)
        for quantity, for_sale in ((10, 8), (15, 13), (5, 3), (2, 0), (1, 0), (0, 0)):
            with self.subTest(quantity=quantity):
                self.set_quantity(quantity)
                self.assertEqual(self.pieces(), for_sale)

    def test_fixed_number_is_only_limited_by_the_stock(self):
        self.offer(stock_mode="fixed", stock_number=8)
        for quantity, for_sale in ((10, 8), (15, 8), (5, 5), (0, 0)):
            with self.subTest(quantity=quantity):
                self.set_quantity(quantity)
                self.assertEqual(self.pieces(), for_sale)


class SellTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.set_currency()

    def test_selling_reduces_the_quantity_and_is_recorded(self):
        self.offer(price="5", stock_number=2)
        response = self.sell(3, "4.50")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.quantity(), 7)
        sale = Sale.objects.get()
        self.assertEqual(
            (sale.entry_name, sale.quantity, sale.price, sale.currency, sale.sold_by),
            ("Clamp", 3, Decimal("4.50"), "EUR", self.user),
        )
        state = self.state()
        self.assertEqual((state["offer"]["pieces_for_sale"], state["last_sale"]["id"]), (5, sale.pk))

    def test_kept_pieces_are_not_sold(self):
        self.offer(stock_number=2)
        response = self.sell(9)
        self.assertError(response, 409, "sales_not_enough_pieces")
        self.assertEqual(response.json()["params"], {"available": 8})
        self.assertEqual((self.quantity(), Sale.objects.count()), (10, 0))

    def test_selling_all_but_the_kept_pieces_pauses_the_offer(self):
        self.offer(stock_number=2)
        self.assertEqual(self.sell(8).status_code, 201)
        offer = self.state()["offer"]
        self.assertEqual((offer["pieces_for_sale"], offer["ended_at"]), (0, None))
        self.set_quantity(5)
        self.assertEqual(self.state()["offer"]["pieces_for_sale"], 3)

    def test_the_last_piece_ends_the_offer(self):
        self.offer()
        self.sell(10)
        self.assertIsNotNone(self.state()["offer"]["ended_at"])
        self.assertEqual(self.offers(), [])
        # Restocking doesn't offer it again, saving the offer does.
        self.set_quantity(4)
        self.assertError(self.sell(1), 409, "sales_not_enough_pieces")
        self.offer()
        self.assertEqual(self.state()["offer"]["pieces_for_sale"], 4)

    def test_a_fixed_number_goes_down_and_ends_the_offer(self):
        self.offer(stock_mode="fixed", stock_number=8)
        self.sell(5)
        self.assertEqual((self.quantity(), Offer.objects.get().stock_number), (5, 3))
        self.sell(3)
        self.assertEqual(self.quantity(), 2)
        self.assertIsNotNone(Offer.objects.get().ended_at)

    def test_an_article_that_is_not_offered_is_not_sold(self):
        self.assertError(self.sell(), 409, "sales_not_offered")

    def test_invalid_sales_are_refused(self):
        self.offer()
        for quantity, price in ((0, "1"), (-1, "1"), (1, "-1"), (1, None), (1, ""), ("", "1")):
            with self.subTest(quantity=quantity, price=price):
                self.assertEqual(self.sell(quantity, price).status_code, 400)
        self.assertEqual(self.quantity(), 10)

    def test_giving_away_needs_no_currency(self):
        SalesSettings.objects.all().delete()
        self.offer(price="0")
        self.assertEqual(self.sell(1, "0").json()["currency"], "")
        self.assertError(self.sell(1, "1"), 400, "sales_currency_required")
        self.assertEqual(self.quantity(), 9)

    def test_a_new_currency_leaves_sales_alone(self):
        self.offer(price="5")
        self.sell()
        self.set_currency("CHF")
        state = self.state()
        self.assertEqual((state["currency"], state["last_sale"]["currency"]), ("CHF", "EUR"))

    def test_nothing_is_changed_if_recording_fails(self):
        self.offer(stock_mode="fixed", stock_number=8)
        with mock.patch.object(stock.Sale.objects, "create", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            stock.sell(self.article.pk, self.inventory.pk, self.user, 1, Decimal(1))
        self.assertEqual((self.quantity(), Offer.objects.get().stock_number), (10, 8))

    def test_a_sale_outlives_its_article(self):
        self.offer()
        self.sell(2)
        self.article.delete()
        [sale] = self.client.get(f"/api/sales/inventories/{self.inventory.pk}/sales/").json()
        self.assertEqual((sale["entry"], sale["entry_name"], sale["can_restore"]), (None, "Clamp", False))
        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        self.assertFalse(Sale.objects.exists())


class UndoTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.set_currency()

    def test_undo_puts_the_pieces_back_once(self):
        self.offer(stock_number=2)
        sale = self.sell(3).json()
        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        self.assertEqual((self.quantity(), Sale.objects.count()), (10, 0))
        self.assertEqual(self.undo(sale["id"]).status_code, 404)
        self.assertEqual(self.quantity(), 10)

    def test_the_slower_of_two_undos_changes_nothing(self):
        self.offer()
        self.sell(3)
        sale = Sale.objects.get()
        stock.undo(sale)
        with self.assertRaises(stock.Http404):
            stock.undo(sale)
        self.assertEqual(self.quantity(), 10)

    def test_undo_starts_an_ended_offer_again(self):
        self.offer(stock_mode="fixed", stock_number=8)
        sale = self.sell(8).json()
        self.undo(sale["id"])
        offer = self.state()["offer"]
        self.assertEqual((offer["ended_at"], offer["stock_number"], offer["pieces_for_sale"]), (None, 8, 8))

    def test_undo_after_the_offer_is_gone_or_changed(self):
        self.offer(stock_mode="fixed", stock_number=8)
        first, second = self.sell(1).json(), self.sell(1).json()
        self.offer(stock_number=2)
        self.undo(first["id"])
        self.assertEqual((self.quantity(), Offer.objects.get().stock_number), (9, 2))
        self.client.delete(f"/api/sales/entries/{self.article.pk}/")
        self.undo(second["id"])
        self.assertEqual((self.quantity(), Offer.objects.count()), (10, 0))

    def test_undo_leaves_an_article_in_another_inventory_alone(self):
        self.offer()
        sale = self.sell(1).json()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        self.assertEqual(self.quantity(), 9)


class AccessTests(SalesTestCase):
    def requests(self, sale_id):
        entry = f"/api/sales/entries/{self.article.pk}/"
        inventory = f"/api/sales/inventories/{self.inventory.pk}/"
        return (
            ("get", inventory), ("patch", inventory), ("get", f"{inventory}offers/"), ("get", f"{inventory}sales/"),
            ("get", entry), ("put", entry), ("delete", entry), ("post", f"{entry}sell/"),
            ("post", f"/api/sales/sales/{sale_id}/undo/"),
        )

    def setUp(self):
        super().setUp()
        self.offer()
        self.sale_id = self.sell(1, "0").json()["id"]

    def test_other_people_get_a_404_and_change_nothing(self):
        self.client.force_authenticate(self.stranger)
        for method, url in self.requests(self.sale_id):
            with self.subTest(method=method, url=url):
                data = {"currency": "EUR", "quantity": 1, "price": "0"}
                self.assertEqual(getattr(self.client, method)(url, data, format="json").status_code, 404)
        self.assertEqual((self.quantity(), Offer.objects.count(), Sale.objects.count()), (9, 1, 1))

    def test_nothing_without_signing_in(self):
        self.client.force_authenticate(None)
        for method, url in self.requests(self.sale_id):
            with self.subTest(method=method, url=url):
                self.assertIn(getattr(self.client, method)(url, {}, format="json").status_code, (401, 403))

    def test_nothing_while_the_module_is_disabled(self):
        InstanceSettings.objects.update(enabled_modules=[])
        for method, url in self.requests(self.sale_id):
            with self.subTest(method=method, url=url):
                self.assertEqual(getattr(self.client, method)(url, {}, format="json").status_code, 404)

    def test_an_api_key_works_like_its_user(self):
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        url = f"/api/sales/entries/{self.article.pk}/sell/"
        self.assertEqual(client.post(url, {"quantity": 1, "price": "0"}, format="json").status_code, 201)
        self.assertEqual(self.quantity(), 8)


class HistoryTests(SalesTestCase):
    def test_a_sale_and_its_undoing_name_the_seller(self):
        self.set_currency()
        self.offer(price="5")
        sale = self.sell(3, price="17.00").json()
        self.undo(sale["id"])
        response = self.client.get(f"/api/entries/{self.article.pk}/history/")
        self.assertEqual(
            [(row["user"], row["source"], row["changes"]) for row in response.json()["results"]],
            [
                ("seller", "app", [{"field": "quantity", "before": 7, "after": 10}]),
                ("seller", "app", [{"field": "quantity", "before": 10, "after": 7}]),
            ],
        )
        self.assertNotIn("17.00", response.content.decode())

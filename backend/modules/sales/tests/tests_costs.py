"""What sold things had cost. The prices come from the module purchases, which sales doesn't know."""

import json
from decimal import Decimal
from io import BytesIO
from unittest import mock
from zipfile import ZipFile

from django.contrib.admin.sites import site
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import get_resolver
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, Notification, UserAPIKey
from inventory.models import InventoryEntry
from modules.ai_assistant.inventory_tools import (
    execute_inventory_tool,
    inventory_tool_specs,
)
from modules.costs import Basis, Cost
from modules.loans.models import KitItem
from modules.purchases.models import (
    Purchase,
    PurchaseAccess,
    PurchasedPiece,
    PurchaseLine,
    PurchaseSettings,
    ReplacementValue,
)
from test_support import without_times

from .. import stock
from ..costs import total
from ..models import Hold, Sale, SaleItem
from . import tests_pieces
from .tests import SalesTestCase
from .tests_kits import KitTestCase

COST_KEYS = {"cost", "cost_currency", "cost_basis", "difference"}


class CostsMixin(tests_pieces.PiecesMixin):
    """The seller owns the purchases. Another member sells too, but can't see any prices."""

    def setUp(self):
        super().setUp()
        modules = InstanceSettings.get_solo().enabled_modules
        InstanceSettings.objects.update(enabled_modules=[*modules, "purchases"])
        PurchaseSettings.objects.create(inventory=self.inventory, owner=self.user, currency="EUR")
        self.blind = CustomUser.objects.create_user(username="blind")
        self.inventory.users.add(self.blind)
        self.set_currency()

    def buy(self, amount, quantity=1, entry=None, pieces=(), day="2026-03-01", currency="EUR", **fields):
        purchase = Purchase.objects.create(
            inventory=self.inventory, shop="Example Shop", purchased_on=day, currency=currency, **fields,
        )
        entry = entry or self.article
        line = PurchaseLine.objects.create(
            purchase=purchase, entry=entry, entry_name=entry.name, quantity=quantity,
            amount=None if amount is None else Decimal(amount),
        )
        for piece in pieces:
            PurchasedPiece.objects.create(line=line, piece=piece, serial_number=piece.serial_number)
        return line

    def as_member(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def ask(self, *pieces, quantity=1, url=None, user=None):
        return self.as_member(user or self.user).post(
            url or f"/api/sales/entries/{self.article.pk}/sell/cost/",
            {"quantity": quantity, "pieces": [str(piece.pk) for piece in pieces]}, format="json",
        )

    def again(self, sale, user=None):
        return self.as_member(user or self.user).post(f"/api/sales/sales/{sale['id']}/cost/")

    def assertCost(self, data, cost, basis, difference=None, currency="EUR"):
        self.assertEqual(
            (data["cost"], data["cost_basis"], data["cost_currency"], data["difference"]),
            (cost, basis, currency, difference),
        )


class SaleCostTests(CostsMixin, SalesTestCase):
    def setUp(self):
        super().setUp()
        self.offer(price="5")

    def test_the_sale_saves_its_cost(self):
        self.buy("20", quantity=2)
        self.buy("40", postage=4)
        sale = self.sell(3, price="30").json()
        self.assertCost(sale, "64.00", "average", "26.00")
        self.assertEqual(self.sales(), [sale])
        self.assertEqual(self.state()["last_sale"], sale)

    def test_a_later_purchase_does_not_change_it(self):
        self.buy("10")
        sale = self.sell(price="8").json()
        self.assertCost(sale, "10.00", "price", "-2.00")
        self.buy("30")
        self.assertCost(self.sales()[0], "10.00", "price", "-2.00")
        again = self.again(sale)
        self.assertEqual(again.status_code, 200)
        self.assertCost(again.json(), "20.00", "average", "-12.00")
        self.assertEqual(self.sales(), [again.json()])

    def test_an_unknown_cost_can_be_calculated_later(self):
        sale = self.sell(2).json()
        self.assertCost(sale, None, "", currency="")
        self.buy("4")
        self.assertCost(self.again(sale).json(), "8.00", "price", "2.00")

    def test_a_deleted_purchase_leaves_the_saved_cost(self):
        line = self.buy("10")
        sale = self.sell().json()
        line.purchase.delete()
        self.assertEqual(self.sales(), [sale])
        self.assertCost(self.again(sale).json(), None, "", currency="")

    def test_given_away(self):
        self.buy("10")
        self.assertCost(self.sell(price="0").json(), "10.00", "price", "-10.00")

    def test_currencies_are_never_subtracted(self):
        self.buy("10", currency="USD")
        sale = self.sell().json()
        self.assertCost(sale, "10.00", "price", currency="USD")
        # Given away, there is nothing to convert.
        self.assertCost(self.sell(price="0").json(), "10.00", "price", "-10.00", currency="USD")
        self.buy("7")
        self.assertCost(self.sell(price="0").json(), "7.00", "price", "-7.00")
        # The currency of the sale counts, not the one the inventory has now.
        self.set_currency("USD")
        self.assertCost(self.again(sale).json(), "7.00", "price", "-2.00")

    def test_undoing_deletes_the_cost_and_leaves_the_purchase(self):
        self.buy("10")
        sale = self.sell().json()
        self.assertEqual(self.undo(sale["id"]).status_code, 204)
        self.assertEqual((Sale.objects.count(), PurchaseLine.objects.count(), self.quantity()), (0, 1, 10))
        self.assertEqual(self.again(sale).status_code, 404)

    def test_the_highest_amounts_fit(self):
        self.set_quantity(2_000_000_000)
        self.buy("99999999.99", postage=Decimal("99999999.99"))
        sale = self.sell(2_000_000_000, price="99999999.99").json()
        self.assertCost(sale, "399999999960000000.00", "price", "-199999999980000000.00")
        self.assertEqual(self.sales(), [sale])

    def test_an_article_that_is_gone_keeps_its_cost(self):
        self.buy("10")
        sale = self.sell().json()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.other_inventory)
        self.assertError(self.again(sale), 409, "sales_cost_article_gone")
        self.article.delete()
        self.assertError(self.again(sale), 409, "sales_cost_article_gone")
        self.assertCost(self.sales()[0], "10.00", "price", "-5.00")

    def test_undone_while_it_is_calculated(self):
        self.buy("10")
        sale = self.sell().json()

        def undone(*args):
            Sale.objects.all().delete()
            return [Cost()]

        with mock.patch.object(stock, "costs", undone):
            self.assertEqual(self.again(sale).status_code, 404)
        self.assertFalse(Sale.objects.exists())

    def test_the_list_does_not_ask_for_each_sale(self):
        self.buy("10")
        self.sell()
        with CaptureQueriesContext(connection) as one:
            self.sales()
        self.sell()
        self.sell()
        with CaptureQueriesContext(connection) as three:
            self.sales()
        self.assertEqual(len(three), len(one))


class PieceCostTests(CostsMixin, SalesTestCase):
    def setUp(self):
        super().setUp()
        self.offer(price="5")
        self.one, self.two = self.record("SN-1", "SN-2")
        self.buy("20", quantity=2, pieces=[self.one])
        self.buy("40", pieces=[self.two])

    def test_chosen_pieces_count_with_their_own_price(self):
        sale = self.sold(self.one)
        self.assertCost(sale, "10.00", "piece", "-5.00")
        self.assertCost(self.sold(self.two), "40.00", "piece", "-35.00")
        self.assertCost(self.again(sale).json(), "10.00", "piece", "-5.00")

    def test_what_is_shown_before_is_what_the_sale_saves(self):
        for pieces, quantity in (((), 1), ((self.two,), 3), ((self.one,), 1)):
            with self.subTest(quantity=quantity):
                shown = self.ask(*pieces, quantity=quantity).json()
                sale = self.sold(*pieces, quantity=quantity)
                self.assertEqual({key: sale[key] for key in COST_KEYS - {"difference"}}, {
                    key: shown[key] for key in COST_KEYS - {"difference"}
                })

    def test_the_prices_that_are_shown(self):
        self.buy(None, quantity=4)
        self.assertEqual(self.ask(self.two, quantity=2).json(), {
            "can_see": True, "cost": "60.00", "cost_currency": "EUR", "cost_basis": "average", "items": [{
                "entry": str(self.article.pk), "entry_name": "Clamp", "quantity": 2,
                "cost": "60.00", "cost_currency": "EUR", "cost_basis": "average", "own": 1,
                "prices": {
                    "currency": "EUR", "average": "20.00", "lowest": "10.00", "highest": "40.00", "last": "40.00",
                    "known": 3, "bought": 7,
                },
                "without_shares": False,
            }],
        })
        self.assertEqual((self.quantity(), Sale.objects.count(), self.in_stock()), (10, 0, {"SN-1", "SN-2"}))

    def test_wrong_questions(self):
        self.assertError(self.ask(self.one, self.two), 400, "sales_too_many_pieces_chosen")
        [elsewhere] = self.record("SN-9", entry=InventoryEntry.objects.create(
            name="Saw", inventory=self.inventory, type="article", quantity=1,
        ))
        self.assertError(self.ask(elsewhere), 400, "piece_not_found")
        self.assertEqual(self.ask(quantity=0).status_code, 400)

    def test_a_held_piece(self):
        held = self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 1}, format="json").json()
        self.assertEqual(self.ask(self.two, url=f"/api/sales/holds/{held['id']}/sell/cost/").json()["cost"], "40.00")
        self.assertCost(self.sold(self.two, url=f"/api/sales/holds/{held['id']}/sell/"), "40.00", "piece", "-35.00")

    def test_a_deleted_piece_counts_with_the_average_from_then_on(self):
        sale = self.sold(self.two)
        self.two.delete()
        self.assertCost(self.sales()[0], "40.00", "piece", "-35.00")
        self.assertCost(self.again(sale).json(), "20.00", "average", "-15.00")

    def test_an_article_that_is_not_for_sale(self):
        self.client.delete(f"/api/sales/entries/{self.article.pk}/")
        self.assertEqual(self.ask().json(), {"can_see": False})


class KitCostTests(CostsMixin, KitTestCase):
    """A kit has 2 of the clamps and a saw."""

    def setUp(self):
        super().setUp()
        self.offer_kit()

    def test_a_kit_costs_what_its_articles_had_cost(self):
        self.buy("10")
        self.buy("15", entry=self.saw)
        shown = self.ask(quantity=2, url=self.kit_url("sell/cost/")).json()
        self.assertEqual((shown["cost"], shown["cost_basis"]), ("70.00", "price"))
        self.assertEqual([(item["entry_name"], item["quantity"], item["cost"]) for item in shown["items"]], [
            ("Clamp", 4, "40.00"), ("Saw", 2, "30.00"),
        ])
        sale = self.sell_kit(2).json()
        self.assertCost(sale, "70.00", "price", "10.00")
        self.assertEqual(self.sales(), [sale])
        self.assertEqual(self.state()["last_sale"], sale)

    def test_an_unknown_article_makes_it_at_least(self):
        self.assertCost(self.sell_kit().json(), None, "", currency="")
        self.buy("10")
        sale = self.sell_kit().json()
        self.assertCost(sale, "20.00", "at_least")
        self.buy("15", entry=self.saw)
        self.assertCost(self.again(sale).json(), "35.00", "price", "5.00")

    def test_several_currencies_have_no_sum(self):
        self.buy("10")
        self.buy("15", entry=self.saw, currency="USD")
        self.assertCost(self.sell_kit().json(), None, "currencies", currency="")

    def test_pieces_of_a_kit(self):
        clamp, _ = self.record("C-1", "C-2")
        [saw] = self.record("S-1", entry=self.saw)
        self.buy("10", pieces=[clamp])
        self.buy("30")
        self.buy("15", entry=self.saw, pieces=[saw])
        sale = self.sold(clamp, saw, url=self.kit_url("sell/"))
        self.assertCost(sale, "45.00", "average", "-40.00")
        self.assertEqual(
            list(SaleItem.objects.values_list("entry_name", "cost", "cost_basis")),
            [("Clamp", Decimal(30), "average"), ("Saw", Decimal(15), "piece")],
        )
        self.assertCost(self.again(sale).json(), "45.00", "average", "-40.00")

    def test_a_held_kit_costs_what_it_had_when_it_was_held(self):
        self.buy("10")
        self.buy("15", entry=self.saw)
        held = self.hold_kit().json()["id"]
        KitItem.objects.filter(kit=self.kit, entry=self.saw).delete()
        self.assertEqual(self.ask(url=f"/api/sales/holds/{held}/sell/cost/").json()["cost"], "35.00")
        self.assertEqual(self.ask(url=self.kit_url("sell/cost/")).json()["cost"], "20.00")
        self.assertCost(self.sell_hold(held).json(), "35.00", "price", "5.00")

    def test_a_deleted_article_keeps_its_part_of_the_cost(self):
        self.buy("10")
        self.buy("15", entry=self.saw)
        sale = self.sell_kit().json()
        self.saw.delete()
        self.buy("30")
        self.assertCost(self.again(sale).json(), "55.00", "average", "-15.00")

    def test_the_sum_of_costs(self):
        def cost(amount, basis, currency="EUR"):
            return Cost(None if amount is None else Decimal(amount), currency if amount is not None else "", basis)

        unknown, several = cost(None, Basis.UNKNOWN), cost(None, Basis.CURRENCIES)
        piece, average, least = cost(1, Basis.PIECE), cost(2, Basis.AVERAGE), cost(4, Basis.AT_LEAST)
        for found, expected in (
            ([], Cost()),
            ([piece], piece),
            ([piece, average], cost(3, Basis.AVERAGE)),
            ([piece, cost(1, Basis.PRICE)], cost(2, Basis.PRICE)),
            ([average, least], cost(6, Basis.AT_LEAST)),
            ([average, unknown], cost(2, Basis.AT_LEAST)),
            ([unknown, unknown], Cost()),
            ([several, piece], several),
            ([several, unknown], several),
            ([piece, cost(1, Basis.PIECE, "USD")], several),
        ):
            with self.subTest(found=found):
                self.assertEqual(total(found), expected)


class HiddenCostTests(CostsMixin, SalesTestCase):
    """Only members who may see purchases get a cost, whatever they ask."""

    def setUp(self):
        super().setUp()
        self.offer(price="5")
        self.buy("31.41")

    def answers(self, client):
        """Every answer about sales a member can get, by its address."""
        base = f"/api/sales/inventories/{self.inventory.pk}/"
        entry = f"/api/sales/entries/{self.article.pk}/"
        sold = client.post(f"{entry}sell/", {"quantity": 1, "price": "5"}, format="json")
        self.assertEqual(sold.status_code, 201)
        held = client.post(f"{entry}holds/", {"quantity": 1}, format="json").json()["id"]
        asked = {"quantity": 1}
        return {
            "sell": sold.json(),
            "sell hold": client.post(f"/api/sales/holds/{held}/sell/", {"quantity": 1, "price": "5"}, format="json").json(),
            "cost": client.post(f"{entry}sell/cost/", asked, format="json").json(),
            **{url: client.get(url).json() for url in (
                entry, f"{entry}sell/", base, f"{base}offers/", f"{base}sales/", f"{base}kits/", f"{base}requests/", f"{base}views/",
            )},
        }

    def assertHidden(self, answers):
        text = without_times(json.dumps(answers))
        for secret in ("31.41", "26.41", *(f'"{key}"' for key in COST_KEYS - {"cost"}), "average"):
            self.assertNotIn(secret, text)
        self.assertEqual(answers["cost"], {"can_see": False})
        self.assertNotIn("cost", answers["sell"])

    def test_a_member_without_access_sells_and_the_cost_is_saved(self):
        self.assertHidden(self.answers(self.as_member(self.blind)))
        self.assertEqual(list(Sale.objects.values_list("cost", flat=True)), [Decimal("31.41")] * 2)
        self.assertCost(self.sales()[0], "31.41", "price", "-26.41")
        response = self.again(self.sales()[0], user=self.blind)
        self.assertError(response, 403, "sales_costs_hidden")

    def test_access_decides(self):
        self.assertIn("31.41", json.dumps(self.answers(self.client)))
        access = PurchaseAccess.objects.create(settings=self.inventory.purchase_settings, user=self.blind)
        self.assertIn("31.41", json.dumps(self.answers(self.as_member(self.blind))))
        self.assertEqual(self.again(self.sales()[0], user=self.blind).status_code, 200)
        access.delete()
        self.assertHidden(self.answers(self.as_member(self.blind)))

    def test_an_api_key_never_gets_a_cost(self):
        _, key = UserAPIKey.objects.create_key(name="Script", user=self.user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
        self.assertHidden(self.answers(client))
        sale = Sale.objects.first()
        self.assertEqual(sale.cost, Decimal("31.41"))
        self.assertError(client.post(f"/api/sales/sales/{sale.pk}/cost/"), 403, "sales_costs_hidden")

    def test_strangers(self):
        sale = self.sell().json()
        self.assertEqual(self.again(sale, user=self.stranger).status_code, 404)
        self.assertEqual(self.ask(user=self.stranger).status_code, 404)
        anonymous = APIClient()
        for url in (f"/api/sales/sales/{sale['id']}/cost/", f"/api/sales/entries/{self.article.pk}/sell/cost/"):
            self.assertIn(anonymous.post(url).status_code, (401, 403))

    def test_only_who_can_sell_asks_for_the_cost_of_an_offer(self):
        self.client.put(f"/api/sales/inventories/{self.inventory.pk}/public/", {}, format="json")
        PurchaseAccess.objects.create(settings=self.inventory.purchase_settings, user=self.blind)
        self.assertError(self.ask(user=self.blind), 403, "sales_members_cant_offer")

    def test_without_purchases_everything_is_as_before(self):
        sale = self.sell().json()
        InstanceSettings.objects.update(enabled_modules=["sales"])
        self.assertHidden(self.answers(self.client))
        self.assertError(self.again(sale), 403, "sales_costs_hidden")
        first, *others = Sale.objects.order_by("pk")
        self.assertEqual(first.cost, Decimal("31.41"))
        self.assertEqual({(other.cost, other.cost_basis) for other in others}, {(None, "")})
        InstanceSettings.objects.update(enabled_modules=["sales", "purchases"])
        self.assertCost(self.sales()[-1], "31.41", "price", "-26.41")

    def test_the_tools_of_the_ai_chat_and_mcp_do_not_know_it(self):
        def use(tool, **arguments):
            answer = execute_inventory_tool(self.inventory, self.user, tool, arguments)
            for secret in ("31.41", "26.41", "cost", "Example Shop"):
                self.assertNotIn(secret, without_times(json.dumps(answer)))
            return answer

        area = InventoryEntry.objects.create(name="Garage", inventory=self.inventory, type="area")
        InventoryEntry.objects.filter(pk=self.article.pk).update(parent=area)
        sale = self.sell().json()
        article = str(self.article.pk)
        self.assertEqual(use("get_entry", identifier=article)["quantity"], 9)
        self.assertEqual(len(use("search_entries", query="Clamp")), 1)
        self.assertEqual(len(use("list_contents", identifier=str(area.pk))["entries"]), 1)
        use("create_entry", name="Saw", entry_type="article")
        if "create_entries" in {tool["function"]["name"] for tool in inventory_tool_specs()}:
            use("create_entries", entries=[
                {"ref": "box", "name": "Box", "entry_type": "box", "parent": str(area.pk)},
                {"ref": "vise", "name": "Vise", "entry_type": "article", "parent_ref": "box"},
            ])
        # The cost of a sale doesn't depend on what happens to the article.
        self.assertEqual(use("update_entry", identifier=article, name="Big clamp", quantity=4)["quantity"], 4)
        self.assertEqual(self.sales(), [sale])
        use("delete_entry", identifier=article)
        self.assertEqual(self.sales(), [{**sale, "entry": None, "can_restore": False}])

    def test_the_export_and_the_admin_site_do_not_know_it(self):
        self.sell()
        response = self.client.get(f"/api/inventories/{self.inventory.pk}/export/")
        self.assertEqual(response.status_code, 200)
        with ZipFile(BytesIO(response.getvalue())) as exported:
            content = {name: exported.read(name) for name in exported.namelist()}
        self.assertIn(b"Clamp", content["entries.csv"])
        self.assertNotIn("31.41", without_times(b"".join(content.values()).decode()))
        request = RequestFactory().get("/")
        request.user = CustomUser.objects.create_superuser(username="admin", password=None)
        for model_admin in (site.get_model_admin(Sale), *site.get_model_admin(Sale).get_inline_instances(request)):
            fields = {field for _, options in model_admin.get_fieldsets(request) for field in options["fields"]}
            self.assertFalse(fields & {"cost", "cost_currency", "cost_basis"}, model_admin)


class PublicAnswersWithCostsTests(tests_pieces.PublicAnswersTests):
    """Every answer to a buyer once more, now with the prices of purchases as the secret."""

    def setUp(self):
        super().setUp()
        InstanceSettings.objects.update(enabled_modules=[*InstanceSettings.get_solo().enabled_modules, "purchases"])
        PurchaseSettings.objects.create(inventory=self.inventory, owner=self.user, currency="EUR")
        for entry in (self.article, self.saw):
            purchase = Purchase.objects.create(inventory=self.inventory, shop="Example Shop", currency="EUR")
            PurchaseLine.objects.create(purchase=purchase, entry=entry, entry_name=entry.name, quantity=1, amount=Decimal("31.41"))
            ReplacementValue.objects.create(inventory=self.inventory, entry=entry, amount=Decimal("27.18"), currency="EUR")

    def visit(self, method, url, data=None, status=200):
        response = super().visit(method, url, data, status)
        if response.headers.get("Content-Type", "").startswith("application/json"):
            for secret in ("31.41", "62.82", "94.23", "26.41", "27.18", "cost", "difference", "Example Shop"):
                self.assertNotIn(secret, without_times(response.content.decode()))
        return response

    def test_every_public_answer(self):
        super().test_every_public_answer()
        self.assertTrue(Sale.objects.exclude(cost=None).exists() or SaleItem.objects.exclude(cost=None).exists())
        for notification in Notification.objects.all():
            self.assertNotIn("31.41", str(vars(notification)))

    def test_a_visitor_cannot_ask_for_costs(self):
        held = Hold.objects.create(offer=self.article.offer, quantity=1)
        for url in (
            f"/api/sales/entries/{self.article.pk}/sell/cost/", self.kit_url("sell/cost/"),
            f"/api/sales/holds/{held.pk}/sell/cost/",
        ):
            self.assertIn(get_resolver().resolve(url).url_name, {"sales-sell-cost", "sales-kit-sell-cost", "sales-hold-sell-cost"})
            self.assertIn(self.visitor.post(url, {"quantity": 1}, format="json").status_code, (401, 403))

"""What articles, boxes, areas and the inventory are worth (values.py)."""

import json
from decimal import Decimal
from random import Random

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings, UserAPIKey
from inventory.models import InventoryEntry, Piece
from modules.ai_assistant.inventory_tools import (
    execute_inventory_tool,
    inventory_tool_specs,
)
from modules.collections.models import Collection, CollectionEntry
from test_support import without_times

from ..access import settings_of
from ..models import (
    Purchase,
    PurchasedPiece,
    PurchaseLine,
    PurchaseReturn,
    ReplacementValue,
)
from ..values import load_values
from .base import PurchasesTestCase


def amount(value, currency="EUR"):
    return {"currency": currency, "amount": value}


class ValuesTestCase(PurchasesTestCase):
    def entry(self, name, parent=None, quantity=1, entry_type="article"):
        return InventoryEntry.objects.create(
            name=name, inventory=self.inventory, type=entry_type, parent=parent, quantity=quantity,
        )

    def value(self, entry=None, user=None):
        response = self.call(user or self.viewer, "get", f"entries/{(entry or self.article).pk}/value/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def inventory_value(self, user=None):
        response = self.call(user or self.viewer, "get", f"{self.base}value/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def set_quantity(self, quantity, entry=None):
        InventoryEntry.objects.filter(pk=(entry or self.article).pk).update(quantity=quantity)

    def replace(self, value="50.00", entry=None, user=None, **fields):
        path = f"entries/{(entry or self.article).pk}/replacement-value/"
        return self.call(user or self.recorder, "put", path, {"amount": value, **fields})

    def noted(self, note, entry=None, user=None, page=1):
        query = f"note={note}&page={page}" + (f"&entry={entry.pk}" if entry else "")
        return self.call(user or self.viewer, "get", f"{self.base}value/articles/?{query}")

    def assertNotes(self, totals, **expected):
        found = {note: count for note, count in totals["notes"].items() if count and note != "without_replacement"}
        self.assertEqual(found, expected)


class ArticleValueTests(ValuesTestCase):
    def test_stock_times_the_average_with_postage(self):
        self.purchase(self.line("40.00", quantity=2), self.line("40.00"), postage="8.00")
        self.set_quantity(3)
        data = self.value()
        self.assertEqual(data["article"]["purchase"], [amount("88.00")])
        self.assertEqual((data["article"]["stock"], data["article"]["basis"], data["article"]["notes"]), (3, "average", ["without_replacement"]))
        self.assertEqual(data["total"]["purchase"], [amount("88.00")])
        self.assertFalse(data["has_contents"])
        # Rounded once: a third of 88 is 29.333….
        self.set_quantity(1)
        self.assertEqual(self.value()["article"]["purchase"], [amount("29.33")])

    def test_pieces_without_a_recorded_price_count_with_the_average_and_a_note(self):
        self.purchase(self.line("10.00"))
        data = self.value()
        self.assertEqual(data["article"]["purchase"], [amount("100.00")])
        self.assertEqual(data["article"]["prices"], {"currency": "EUR", "average": "10.00", "known": 1, "bought": 1})
        self.assertNotes(data["total"], estimated=1)
        self.set_quantity(1)
        self.assertNotes(self.value()["total"])
        # Bought, but nobody knows for how much.
        self.purchase(self.line(None))
        self.assertNotes(self.value()["total"], estimated=1)

    def test_free_is_a_price_and_unknown_is_not(self):
        self.assertEqual(self.value()["article"]["purchase"], [])
        self.assertNotes(self.value()["total"], without_price=1)
        self.purchase(self.line(None, quantity=10))
        self.assertNotes(self.value()["total"], without_price=1)
        self.purchase(self.line("0.00", quantity=10))
        self.assertEqual(self.value()["article"]["purchase"], [amount("0.00")])

    def test_returned_and_refunded(self):
        purchase = self.purchase(self.line("44.00", quantity=4, kind="stock"), discount="4.00")
        self.set_quantity(4)
        self.give_back(purchase, quantity=2, refund="25.00")
        self.assertEqual(self.quantity(), 2)
        self.assertEqual(self.value()["article"]["purchase"], [amount("15.00")])

    def test_out_of_stock_is_worth_nothing_and_misses_nothing(self):
        for quantity in (0, -2):
            self.set_quantity(quantity)
            data = self.value()
            self.assertEqual((data["article"]["purchase"], data["article"]["notes"], data["article"]["stock"]), ([], [], 0))
            self.assertEqual(data["total"]["articles"], 0)
            self.assertNotes(data["total"])

    def test_postage_that_could_not_be_split(self):
        self.purchase(self.line("10.00", quantity=10), self.line(None, entry=self.entry("Saw")), postage="5.00")
        self.assertNotes(self.value()["total"], without_shares=1)

    def test_an_article_that_moved_away_is_worth_nothing_here_or_there(self):
        self.purchase(self.line("10.00", quantity=10))
        self.replace()
        self.article.inventory = self.elsewhere
        self.article.save()
        self.assertEqual(self.inventory_value()["total"]["purchase"], [])
        self.assertEqual(self.inventory_value()["total"]["replacement"], [])
        self.call(self.stranger, "post", f"inventories/{self.elsewhere.pk}/", {"currency": "EUR"})
        there = self.value(user=self.stranger)
        self.assertEqual((there["article"]["purchase"], there["article"]["replacement"]), ([], None))
        # Back again, everything counts as before.
        self.article.inventory = self.inventory
        self.article.save()
        self.assertEqual(self.value()["article"]["purchase"], [amount("10.00")])
        self.assertEqual(self.value()["article"]["replacement"]["amount"], "500.00")


class PieceValueTests(ValuesTestCase):
    def setUp(self):
        super().setUp()
        self.set_quantity(0)
        self.cheap = self.purchase(self.line("10.00", kind="stock", pieces=[{"serial_number": "SN-1"}]))
        self.dear = self.purchase(self.line("40.00", kind="stock", pieces=[{"serial_number": "SN-2"}]))
        self.article.refresh_from_db()

    def piece(self, number):
        return Piece.objects.get(serial_number=number)

    def test_recorded_pieces_count_with_their_own_price(self):
        self.assertEqual(self.value()["article"]["purchase"], [amount("50.00")])
        self.assertEqual((self.value()["article"]["basis"], self.value()["article"]["own"]), ("piece", 2))
        # The dear one was sold.
        Piece.objects.filter(serial_number="SN-2").update(gone_at="2026-04-01T00:00:00Z")
        self.set_quantity(1)
        self.assertEqual(self.value()["article"]["purchase"], [amount("10.00")])

    def test_the_rest_counts_with_the_average(self):
        self.set_quantity(3)
        data = self.value()
        self.assertEqual(data["article"]["purchase"], [amount("75.00")])
        self.assertNotes(data["total"], estimated=1)

    def test_with_more_pieces_than_stock_nobody_knows_which_one_is_gone(self):
        self.set_quantity(1)
        self.assertEqual(self.value()["article"]["purchase"], [amount("25.00")])
        self.assertEqual(self.value()["article"]["own"], 0)

    def test_a_piece_with_an_unknown_price_makes_it_at_least(self):
        self.call(self.recorder, "patch", f"purchases/{self.dear['uuid']}/", {
            "lines": [{"id": self.dear["lines"][0]["id"], "amount": None}],
        })
        data = self.value()
        self.assertEqual((data["article"]["purchase"], data["article"]["unknown"]), ([amount("10.00")], 1))
        self.assertEqual(data["article"]["basis"], "at_least")
        self.assertNotes(data["total"], at_least=1)

    def test_every_currency_keeps_its_own_sum(self):
        self.call(self.recorder, "patch", f"purchases/{self.dear['uuid']}/", {"currency": "USD"})
        both = [amount("10.00"), amount("40.00", "USD")]
        data = self.value()
        self.assertEqual((data["article"]["purchase"], data["article"]["basis"]), (both, "currencies"))
        self.assertEqual(data["total"]["purchase"], both)
        self.purchase(self.line("5.00", entry=self.entry("Saw")))
        self.assertEqual(self.inventory_value()["total"]["purchase"], [amount("15.00"), amount("40.00", "USD")])
        # Several currencies and an unknown price at once: neither hides the other.
        self.purchase(self.line(None, kind="stock", pieces=[{"serial_number": "SN-3"}]))
        data = self.value()
        self.assertEqual((data["article"]["purchase"], data["article"]["unknown"]), (both, 1))
        self.assertNotes(data["total"], at_least=1)


class ReplacementTests(ValuesTestCase):
    def test_it_is_for_one_piece_and_added_up_on_its_own(self):
        self.purchase(self.line("10.00", quantity=10))
        response = self.replace("50.00")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["article"]["replacement"], {"each": "50.00", "currency": "EUR", "amount": "500.00"})
        self.assertEqual((data["total"]["purchase"], data["total"]["replacement"]), ([amount("10.00")], [amount("500.00")]))
        self.replace("7.00", entry=self.entry("Saw"), currency="USD")
        total = self.inventory_value()["total"]
        self.assertEqual((total["purchase"], total["replacement"]), ([amount("10.00")], [amount("500.00"), amount("7.00", "USD")]))
        self.assertEqual((total["notes"]["without_price"], total["notes"]["without_replacement"]), (1, 0))

    def test_change_and_remove(self):
        self.replace("50.00")
        self.assertEqual(self.replace("0").json()["article"]["replacement"]["each"], "0.00")
        self.assertEqual(ReplacementValue.objects.count(), 1)
        path = f"entries/{self.article.pk}/replacement-value/"
        for _ in range(2):
            self.assertIsNone(self.call(self.recorder, "delete", path).json()["article"]["replacement"])

    def test_wrong_values(self):
        for value, currency in (("-1", "EUR"), ("1.234", "EUR"), ("", "EUR"), (None, "EUR"), ("NaN", "EUR"), ("5", "eur"), ("5", "")):
            with self.subTest(value=value, currency=currency):
                self.assertEqual(self.replace(value, currency=currency).status_code, 400)
        self.assertEqual(self.replace(entry=self.entry("Garage", entry_type="area")).status_code, 404)
        self.assertFalse(ReplacementValue.objects.exists())

    def test_it_goes_with_its_article(self):
        self.replace()
        self.article.delete()
        self.assertFalse(ReplacementValue.objects.exists())


class TreeTests(ValuesTestCase):
    def test_everything_below_an_entry_counts_once(self):
        garage = self.entry("Garage", entry_type="area")
        shelf = self.entry("Shelf", garage, entry_type="shelf")
        box = self.entry("Box", shelf, entry_type="box")
        inner = self.entry("Inner box", box, entry_type="box")
        drill, bit, saw = self.entry("Drill", inner), None, self.entry("Saw", garage)
        bit = self.entry("Bit", drill, quantity=4)
        self.purchase(
            self.line("100.00", entry=drill), self.line("8.00", quantity=4, entry=bit), self.line("30.00", entry=saw),
        )
        for entry, expected, articles in ((garage, "138.00", 3), (shelf, "108.00", 2), (box, "108.00", 2), (inner, "108.00", 2), (drill, "108.00", 2), (bit, "8.00", 1)):
            with self.subTest(entry=entry.name):
                total = self.value(entry)["total"]
                self.assertEqual((total["purchase"], total["articles"]), ([amount(expected)], articles))
        self.assertEqual(self.value(drill)["article"]["purchase"], [amount("100.00")])
        self.assertTrue(self.value(drill)["has_contents"])
        data = self.inventory_value()
        self.assertEqual([(area["name"], area["purchase"]) for area in data["areas"]], [("Garage", [amount("138.00")])])
        # The clamp is in no area and has no price.
        self.assertEqual((data["elsewhere"]["articles"], data["elsewhere"]["purchase"]), (1, []))
        self.assertNotes(data["total"], without_price=1)

    def test_an_empty_box_is_worth_nothing(self):
        garage = self.entry("Garage", entry_type="area")
        self.assertEqual(self.value(garage)["total"]["articles"], 0)
        self.assertNotIn("article", self.value(garage))

    def test_random_trees_add_up(self):
        dice = Random(20261223)  # nosec B311
        for attempt in range(12):
            InventoryEntry.objects.filter(inventory=self.inventory).delete()
            Purchase.objects.all().delete()
            build_random_inventory(self.inventory, dice, 60)
            with self.subTest(attempt=attempt):
                data = self.inventory_value()
                parts = [*data["areas"], data["elsewhere"]]
                self.assertSums(data["total"], parts)
                # Every level: an entry is worth what is directly in it, and itself if it is an article.
                values = load_values(settings_of(self.inventory))
                for entry in values.entries.values():
                    children = [values.total(child.pk) for child in values.entries.values() if child.parent_id == entry.pk]
                    own = values.articles.get(entry.pk)
                    whole = values.total(entry.pk)
                    for currency in whole.amounts:
                        amounts = sum(child.amounts[currency] for child in children)
                        amounts += own.cost.amounts.get(currency, 0) if own else 0
                        self.assertEqual(whole.amounts[currency], amounts)
                    self.assertEqual(whole.articles, sum(child.articles for child in children) + bool(own and own.stock))
                for entry in dice.sample(list(values.entries.values()), 4):
                    # One entry on its own gives the same as reading everything.
                    self.assertEqual(load_values(settings_of(self.inventory), entry).total(entry.pk), values.total(entry.pk))

    def assertSums(self, total, parts):
        self.assertEqual(total["articles"], sum(part["articles"] for part in parts))
        for note, count in total["notes"].items():
            self.assertEqual(count, sum(part["notes"][note] for part in parts), note)
        for kind in ("purchase", "replacement"):
            sums = {}
            for part in parts:
                for row in part[kind]:
                    sums[row["currency"]] = sums.get(row["currency"], 0) + Decimal(row["amount"])
            self.assertEqual({row["currency"]: Decimal(row["amount"]) for row in total[kind]}, sums)


def build_random_inventory(inventory, dice, size):
    """Areas, shelves, boxes and articles in random places, with purchases, returns, pieces and replacement values."""
    allowed = {"area": (), "shelf": ("area",), "box": ("area", "shelf", "box"), "article": ("area", "shelf", "box", "article")}
    entries = []
    for number in range(size):
        kind = dice.choice(("area", "shelf", "box", "article", "article", "article", "article"))
        parents = [entry for entry in entries if entry.type in allowed[kind]]
        if kind in ("shelf", "box") and not parents:
            kind = "area"
        parent = None if kind == "area" or not parents or (kind == "article" and dice.random() < 0.2) else dice.choice(parents)
        entries.append(InventoryEntry(
            name=f"{kind} {number}", identifier=f"N{number}", inventory=inventory, type=kind, parent=parent,
            quantity=dice.choice((0, 1, 1, 2, 3, 7)) if kind == "article" else 1,
        ))
    InventoryEntry.objects.bulk_create(entries)
    articles = [entry for entry in entries if entry.type == "article"]

    def money(highest):
        return Decimal(dice.randint(0, highest)) / 100

    pieces = [Piece(entry=entry, serial_number=f"SN-{number}", serial_number_key=f"sn-{number}")
              for number, entry in enumerate(articles) if entry.quantity and dice.random() < 0.4]
    Piece.objects.bulk_create(pieces)
    by_entry = {piece.entry_id: piece for piece in pieces}
    purchases, lines = [], []
    for _ in range(size // 3):
        purchase = Purchase(inventory=inventory, shop="Example Shop", currency=dice.choice(("EUR", "EUR", "USD")),
                            postage=dice.choice((Decimal(0), money(900))))
        purchases.append(purchase)
        for entry in dice.sample(articles, min(len(articles), dice.randint(1, 5))):
            lines.append(PurchaseLine(
                purchase=purchase, entry=entry, entry_name=entry.name, quantity=dice.randint(1, 7),
                amount=None if dice.random() < 0.15 else money(9999),
            ))
    Purchase.objects.bulk_create(purchases)
    PurchaseLine.objects.bulk_create(lines)
    PurchasedPiece.objects.bulk_create(
        PurchasedPiece(line=line, piece=by_entry[line.entry_id]) for line in lines
        if line.entry_id in by_entry and dice.random() < 0.7
    )
    PurchaseReturn.objects.bulk_create(
        PurchaseReturn(line=line, quantity=dice.randint(1, line.quantity), refund=money(300))
        for line in lines if dice.random() < 0.2
    )
    ReplacementValue.objects.bulk_create(
        ReplacementValue(inventory=inventory, entry=entry, amount=money(9999), currency=dice.choice(("EUR", "CHF")))
        for entry in articles if dice.random() < 0.3
    )


class NotedArticlesTests(ValuesTestCase):
    def setUp(self):
        super().setUp()
        self.garage = self.entry("Garage", entry_type="area")
        self.box = self.entry("Box", self.garage, entry_type="box")
        self.saw = self.entry("Saw", self.box)

    def test_the_articles_behind_a_note(self):
        self.purchase(self.line("1.00"))
        data = self.noted("without_price").json()
        self.assertEqual(data["articles"], [
            {"uuid": str(self.saw.pk), "name": "Saw", "quantity": 1, "place": ["Garage", "Box"]},
        ])
        self.assertEqual((data["count"], data["entry_name"]), (1, None))
        self.assertEqual([row["name"] for row in self.noted("estimated").json()["articles"]], ["Clamp"])
        self.assertEqual(self.noted("estimated", self.garage).json()["articles"], [])
        self.assertEqual(self.noted("without_price", self.garage).json()["entry_name"], "Garage")

    def test_pages(self):
        InventoryEntry.objects.bulk_create(
            InventoryEntry(name=f"Part {n:02}", identifier=f"P{n}", inventory=self.inventory, type="article", parent=self.box)
            for n in range(60)
        )
        first, second = (self.noted("without_price", self.garage, page=page).json() for page in (1, 2))
        self.assertEqual((first["count"], first["pages"], len(first["articles"]), len(second["articles"])), (61, 2, 50, 11))
        self.assertEqual(self.value(self.garage)["total"]["notes"]["without_price"], 61)

    def test_wrong_questions(self):
        self.assertEqual(self.noted("everything").status_code, 400)
        self.assertEqual(self.call(self.viewer, "get", f"{self.base}value/articles/?note=estimated&entry=x").status_code, 400)
        there = InventoryEntry.objects.create(name="Attic", inventory=self.elsewhere, type="area")
        self.assertEqual(self.noted("without_price", there).status_code, 404)


class ValueAccessTests(ValuesTestCase):
    """Only members who may see purchases get any value. 12.34 and 56.78 are the secrets."""

    def setUp(self):
        super().setUp()
        self.garage = self.entry("Garage", entry_type="area")
        InventoryEntry.objects.filter(pk=self.article.pk).update(parent=self.garage, quantity=1)
        self.purchase(self.line("12.34"))
        self.replace("56.78")
        self.reading = [
            f"{self.base}value/", f"{self.base}value/articles/?note=without_price",
            f"entries/{self.article.pk}/value/", f"entries/{self.garage.pk}/value/",
        ]
        self.replacement = f"entries/{self.article.pk}/replacement-value/"

    def assertSilent(self, text):
        for secret in ("12.34", "56.78", "without_price", "replacement"):
            self.assertNotIn(secret, without_times(text))

    def test_who_may_see_reads_and_who_may_record_writes(self):
        for user in (self.owner, self.recorder, self.viewer):
            for path in self.reading:
                self.assertEqual(self.call(user, "get", path).status_code, 200)
            self.assertEqual(self.value(user=user)["article"]["purchase"], [amount("12.34")])
        for method in ("put", "delete"):
            self.assertError(self.call(self.viewer, method, self.replacement, {"amount": "1"}), 403, "purchases_record_required")
        self.assertEqual(str(ReplacementValue.objects.get().amount), "56.78")

    def test_other_members_get_nothing_not_even_as_administrators(self):
        for superuser in (False, True):
            self.member.is_superuser = self.member.is_staff = superuser
            self.member.save()
            for path in self.reading[:2]:
                response = self.call(self.member, "get", path)
                self.assertError(response, 403, "purchases_access_required")
                self.assertSilent(response.content.decode())
            # The same as the card of purchases says, for every entry.
            for path in self.reading[2:]:
                self.assertEqual(self.call(self.member, "get", path).json(), self.card(self.member))
            for method in ("put", "delete"):
                self.assertError(self.call(self.member, method, self.replacement, {"amount": "1"}), 403, "purchases_access_required")
        self.assertEqual(str(ReplacementValue.objects.get().amount), "56.78")

    def test_strangers_keys_and_visitors_get_nothing(self):
        for path in (*self.reading, self.replacement):
            method = "put" if path == self.replacement else "get"
            self.assertEqual(self.call(self.stranger, method, path, {"amount": "1"}).status_code, 404)
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.owner)
        with_key = APIClient()
        with_key.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertEqual(with_key.get(f"/api/entries/{self.article.pk}/").status_code, 200)
        for client in (with_key, APIClient()):
            for path in self.reading:
                self.assertIn(client.get(f"/api/purchases/{path}").status_code, (401, 403))
            self.assertIn(client.put(f"/api/purchases/{self.replacement}", {"amount": "1"}, format="json").status_code, (401, 403))

    def test_nothing_while_the_module_is_disabled(self):
        InstanceSettings.objects.update(enabled_modules=[])
        for path in self.reading:
            self.assertEqual(self.call(self.owner, "get", path).status_code, 404)

    def test_the_core_does_not_know_values(self):
        client = APIClient()
        for user in (self.member, self.owner):
            client.force_authenticate(user)
            for path in (
                "/api/dashboard/", f"/api/entries/{self.article.pk}/", f"/api/entries/?inventory={self.inventory.pk}",
                f"/api/search/?q=Clamp&inventory={self.inventory.pk}", "/api/notifications/",
            ):
                with self.subTest(path=path, user=user.username):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertSilent(response.content.decode())

    def test_public_pages_do_not_know_values(self):
        InstanceSettings.objects.update(enabled_modules=["purchases", "publicpage", "collections"])
        member = APIClient()
        member.force_authenticate(self.owner)
        self.assertEqual(member.put(f"/api/publicpage/entries/{self.article.pk}/", {"note": "Hello"}, format="json").status_code, 200)
        collection = Collection.objects.create(inventory=self.inventory, name="Tools", owner=self.owner)
        CollectionEntry.objects.create(collection=collection, entry=self.article)
        self.assertEqual(member.put(f"/api/collections/{collection.pk}/public/").status_code, 200)
        collection.refresh_from_db()
        for path in (
            f"/api/publicpage/scan/{self.inventory.identifier}/{self.article.identifier}/",
            f"/api/collections/public/{collection.public_token}/",
        ):
            response = APIClient().get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Clamp", response.content.decode())
            self.assertSilent(response.content.decode())

    def test_the_tools_of_the_ai_chat_and_mcp_do_not_know_them(self):
        """Not even for the owner, and using them doesn't change a value."""
        def use(tool, **arguments):
            answer = execute_inventory_tool(self.inventory, self.owner, tool, arguments)
            self.assertSilent(json.dumps(answer))
            return answer

        article = str(self.article.pk)
        use("search_entries", query="Clamp")
        use("get_entry", identifier=article)
        use("get_entry", identifier=str(self.garage.pk))
        tools = {tool["function"]["name"] for tool in inventory_tool_specs()}
        if "list_contents" in tools:
            use("list_contents", identifier=str(self.garage.pk))
        use("create_entry", name="Saw", entry_type="article", parent=str(self.garage.pk))
        if "create_entries" in tools:
            use("create_entries", entries=[
                {"ref": "box", "name": "Box", "entry_type": "box", "parent": str(self.garage.pk)},
                {"ref": "vise", "name": "Vise", "entry_type": "article", "parent_ref": "box"},
            ])
        use("update_entry", identifier=article, name="Big clamp", quantity=2)
        self.assertEqual(self.value(self.garage)["total"]["purchase"], [amount("24.68")])
        # What the tools have created has no price yet and is counted.
        self.assertEqual(self.value(self.garage)["total"]["notes"]["without_price"], 2 if "create_entries" in tools else 1)
        use("delete_entry", identifier=article)
        self.assertEqual(self.value(self.garage)["total"]["purchase"], [])


class ValueQueriesTests(ValuesTestCase):
    def test_the_number_of_queries_does_not_depend_on_the_inventory(self):
        garage = self.entry("Garage", entry_type="area")
        dice = Random(1)  # nosec B311

        def count():
            found = []
            for path in (f"{self.base}value/", f"entries/{garage.pk}/value/", f"{self.base}value/articles/?note=estimated"):
                with CaptureQueriesContext(connection) as queries:
                    self.assertEqual(self.call(self.viewer, "get", path).status_code, 200)
                found.append(len(queries))
            return found

        InventoryEntry.objects.filter(pk=self.article.pk).update(parent=garage)
        purchase = self.purchase(self.line("1.00", quantity=2, pieces=[{"serial_number": "X"}]))
        self.give_back(purchase)
        few = count()
        build_random_inventory(self.inventory, dice, 150)
        self.assertEqual(count(), few)

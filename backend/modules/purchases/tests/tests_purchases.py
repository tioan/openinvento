from unittest import mock

from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    InventoryEntry,
)

from .. import recording
from ..models import Purchase, PurchaseLine
from .base import PurchasesTestCase


class RecordingTests(PurchasesTestCase):
    def test_new_article(self):
        area = InventoryEntry.objects.create(name="Garage", inventory=self.inventory, type="area")
        category = ArticleCategory.objects.create(name="Tools", inventory=self.inventory)
        article = {"name": "Vise", "parent": str(area.pk), "category": str(category.pk)}
        [line] = self.purchase(self.line("30", quantity=3, kind="new", article=article))["lines"]
        created = InventoryEntry.objects.get(name="Vise")
        self.assertEqual(
            (created.parent, created.category, created.quantity, created.type), (area, category, 3, "article"),
        )
        self.assertTrue(created.identifier)
        self.assertEqual((line["entry"], line["entry_created"], line["stock_added"]), (str(created.pk), True, 3))

    def test_adding_to_the_stock(self):
        [line] = self.purchase(self.line(quantity=4, kind="stock"))["lines"]
        self.assertEqual(self.quantity(), 14)
        self.assertEqual((line["stock"], line["stock_added"], line["entry_created"]), (14, 4, False))

    def test_only_documenting_can_be_more_than_there_is(self):
        [line] = self.purchase(self.line(quantity=40))["lines"]
        self.assertEqual((self.quantity(), line["stock"], line["stock_added"]), (10, 10, 0))

    def test_same_article_in_two_lines(self):
        self.purchase(self.line(quantity=1, kind="stock"), self.line(quantity=2, kind="stock"), self.line(quantity=5))
        self.assertEqual(self.quantity(), 13)

    def test_fields_and_defaults(self):
        full = self.purchase(
            shop=" Example Shop ", order_number="A-1", currency="CHF", postage="4.90", discount="1", note="Two boxes",
        )
        self.assertEqual(
            [full[name] for name in ("shop", "purchased_on", "order_number", "currency", "postage", "discount", "note")],
            ["Example Shop", "2026-03-01", "A-1", "CHF", "4.90", "1.00", "Two boxes"],
        )
        self.assertEqual(Purchase.objects.get().created_by, self.recorder)
        short = self.purchase(purchased_on=None)
        self.assertEqual(
            [short[name] for name in ("purchased_on", "order_number", "currency", "postage", "discount", "note")],
            [None, "", "EUR", "0.00", "0.00", ""],
        )

    def test_invalid_values_are_refused(self):
        article = {"name": "Vise"}
        for lines, fields in (
            ([], {"lines": []}), ([], {"shop": ""}), ([], {"postage": "-1"}), ([], {"discount": "NaN"}),
            ([], {"purchased_on": "March"}), ([], {"currency": "euro"}), ([], {"currency": ""}),
            ([self.line("-1")], {}), ([self.line("1.234")], {}), ([self.line(quantity=0)], {}),
            ([self.line(quantity=1_000_001)], {}), ([self.line(kind="gift")], {}),
            ([self.line(article=article)], {}), ([self.line(kind="new")], {}),
            ([{**self.line(kind="new", article=article), "entry": str(self.article.pk)}], {}),
            ([{"kind": "stock", "quantity": 1, "amount": "1"}], {}),
            # A forgotten price isn't an unknown one.
            ([{"kind": "stock", "quantity": 1, "entry": str(self.article.pk)}], {}),
        ):
            with self.subTest(lines=lines, fields=fields):
                self.assertError(self.post_purchase(*lines, **fields), 400, "validation_error")
        self.assertEqual((Purchase.objects.count(), self.quantity()), (0, 10))

    def test_all_or_nothing(self):
        """The first line is fine, and still nothing of it stays."""
        foreign = InventoryEntry.objects.create(name="Foreign", inventory=self.elsewhere, type="article")
        area = InventoryEntry.objects.create(name="Garage", inventory=self.inventory, type="area")
        shelf = InventoryEntry.objects.create(name="Shelf", inventory=self.inventory, type="shelf", parent=area)
        before = InventoryEntry.objects.count()
        for bad in (self.line(entry=foreign), self.line(entry=area, kind="stock"), self.line(entry=shelf)):
            response = self.post_purchase(self.line(kind="stock"), bad)
            self.assertError(response, 400, "purchases_article_unavailable")
            self.assertEqual(response.json()["params"], {"line": 2})
        for article in ({"name": "Vise", "parent": str(foreign.pk)}, {"name": "Vise", "category": str(area.pk)}):
            response = self.post_purchase(
                self.line(kind="stock"), self.line(kind="new", article={"name": "Drill"}),
                self.line(kind="new", article=article),
            )
            self.assertError(response, 400, "validation_error")
            self.assertEqual([bool(line) for line in response.json()["fields"]["lines"]], [False, False, True])
        self.assertEqual((Purchase.objects.count(), self.quantity(), InventoryEntry.objects.count()), (0, 10, before))

    def test_a_change_of_the_article_in_between_is_kept(self):
        """Someone saves the article while a purchase is recorded. Only the quantity is written, on top of theirs."""
        original = recording.lock_articles

        def changed_first(*args):
            InventoryEntry.objects.filter(pk=self.article.pk).update(quantity=20, name="Big clamp")
            return original(*args)

        with mock.patch.object(recording, "lock_articles", changed_first):
            self.purchase(self.line(quantity=2, kind="stock"))
        self.assertEqual(self.quantity(), 22)
        self.assertEqual(self.article.name, "Big clamp")


class ChangingTests(PurchasesTestCase):
    def change(self, purchase, **data):
        return self.call(self.recorder, "patch", f"purchases/{purchase['uuid']}/", data)

    def test_everything_on_the_receipt_can_be_corrected(self):
        purchase = self.purchase(self.line("10"), self.line("20", quantity=2))
        first, second = (line["id"] for line in purchase["lines"])
        response = self.change(
            purchase, shop="Other Shop", purchased_on=None, order_number="B-2", currency="CHF", postage="3", discount="0",
            note="Corrected", lines=[{"id": second, "amount": "40"}, {"id": first, "amount": None}],
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual((data["shop"], data["purchased_on"], data["currency"]), ("Other Shop", None, "CHF"))
        self.assertEqual([line["amount"] for line in data["lines"]], [None, "40.00"])
        self.assertEqual(self.quantity(), 10)

    def test_nothing_else_of_a_line_can_be_changed(self):
        purchase = self.purchase(self.line("10", kind="stock"))
        line = {"id": purchase["lines"][0]["id"], "amount": "10", "quantity": 5, "stock_added": 5}
        self.assertEqual(self.change(purchase, lines=[line]).json()["lines"], purchase["lines"])

    def test_refused_changes_leave_everything(self):
        purchase, other = self.purchase(self.line("10")), self.purchase(self.line("10"))
        first, foreign = purchase["lines"][0]["id"], other["lines"][0]["id"]
        self.assertError(self.change(purchase, shop="X", discount="11"), 400, "purchases_discount_too_high")
        self.assertEqual(self.change(purchase, shop="X", lines=[{"id": foreign, "amount": "1"}]).status_code, 404)
        for lines in ([{"id": first}], [{"id": first, "amount": "1"}] * 2, [{"id": 2**70, "amount": "1"}]):
            self.assertError(self.change(purchase, shop="X", lines=lines), 400, "validation_error")
        self.assertEqual(self.call(self.viewer, "get", f"purchases/{purchase['uuid']}/").json(), purchase)

    def test_adding_a_line(self):
        purchase = self.purchase(self.line("10"))
        response = self.call(
            self.recorder, "post", f"purchases/{purchase['uuid']}/lines/", self.line("5", quantity=2, kind="stock"),
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual([line["amount"] for line in response.json()["lines"]], ["10.00", "5.00"])
        self.assertEqual((response.json()["total"], self.quantity()), ("15.00", 12))

    def test_added_lines_come_last(self):
        purchase = self.purchase(*(self.line(str(amount)) for amount in range(1, 6)))
        for line in purchase["lines"][:3]:
            self.call(self.recorder, "delete", f"lines/{line['id']}/")
        response = self.call(self.recorder, "post", f"purchases/{purchase['uuid']}/lines/", self.line("6"))
        self.assertEqual([line["amount"] for line in response.json()["lines"]], ["4.00", "5.00", "6.00"])

    def test_replacing_the_only_line(self):
        purchase = self.purchase(self.line("10", kind="stock"), discount="2")
        response = self.call(self.recorder, "delete", f"lines/{purchase['lines'][0]['id']}/?remove_stock=true")
        self.assertEqual((response.status_code, response.json()["lines"], response.json()["total"]), (200, [], None))
        self.assertEqual(self.quantity(), 10)
        lines = f"purchases/{purchase['uuid']}/lines/"
        self.assertError(self.call(self.recorder, "post", lines, self.line("1")), 400, "purchases_discount_too_high")
        self.assertEqual(self.call(self.recorder, "post", lines, self.line("12")).json()["total"], "10.00")

    def test_removing_a_line_can_keep_the_stock(self):
        purchase = self.purchase(self.line(kind="stock", quantity=3), self.line())
        response = self.call(self.recorder, "delete", f"lines/{purchase['lines'][0]['id']}/")
        self.assertEqual((len(response.json()["lines"]), self.quantity()), (1, 13))
        self.assertEqual(self.call(self.recorder, "delete", f"lines/{purchase['lines'][0]['id']}/").status_code, 404)


class UndoTests(PurchasesTestCase):
    def undo(self, purchase, remove_stock=True):
        path = f"purchases/{purchase['uuid']}/{'?remove_stock=true' if remove_stock else ''}"
        return self.call(self.recorder, "delete", path)

    def test_only_the_record(self):
        purchase = self.purchase(self.line(kind="stock", quantity=3))
        self.assertEqual(self.undo(purchase, remove_stock=False).status_code, 204)
        self.assertEqual((self.quantity(), Purchase.objects.count(), PurchaseLine.objects.count()), (13, 0, 0))

    def test_with_the_pieces_it_had_added(self):
        purchase = self.purchase(self.line(kind="stock", quantity=3), self.line(quantity=5))
        self.undo(purchase)
        self.assertEqual(self.quantity(), 10)

    def test_never_more_than_are_there(self):
        purchase = self.purchase(self.line(kind="stock", quantity=3), self.line(kind="stock", quantity=4))
        for quantity, left in ((5, 0), (0, 0), (-2, -2)):
            with self.subTest(quantity=quantity):
                InventoryEntry.objects.filter(pk=self.article.pk).update(quantity=quantity)
                self.undo(purchase)
                self.assertEqual(self.quantity(), left)
                purchase = self.purchase(self.line(kind="stock", quantity=3), self.line(kind="stock", quantity=4))

    def test_a_created_article_stays(self):
        purchase = self.purchase(self.line(kind="new", quantity=3, article={"name": "Vise"}))
        self.undo(purchase)
        self.assertEqual(InventoryEntry.objects.get(name="Vise").quantity, 0)

    def test_twice(self):
        purchase = self.purchase(self.line(kind="stock", quantity=3))
        # The second request has read the purchase before the first one deleted it.
        stale = Purchase.objects.get()
        self.undo(purchase)
        self.assertEqual(self.undo(purchase).status_code, 404)
        with self.assertRaises(recording.Http404):
            recording.undo(stale, self.recorder, remove_stock=True)
        self.assertEqual(self.quantity(), 10)


class ArticleGoneTests(PurchasesTestCase):
    def test_deleted_article(self):
        purchase = self.purchase(self.line(kind="stock"))
        self.article.delete()
        [line] = self.call(self.viewer, "get", f"purchases/{purchase['uuid']}/").json()["lines"]
        self.assertEqual(
            (line["entry"], line["entry_name"], line["moved"], line["stock"]), (None, "Clamp", False, None),
        )
        self.assertEqual(self.call(self.recorder, "delete", f"purchases/{purchase['uuid']}/?remove_stock=true").status_code, 204)

    def test_deleted_box_with_its_contents(self):
        area = InventoryEntry.objects.create(name="Garage", inventory=self.inventory, type="area")
        box = InventoryEntry.objects.create(name="Box", inventory=self.inventory, type="box", parent=area)
        self.article.parent = box
        self.article.save()
        self.purchase()
        box.delete()
        self.assertIsNone(PurchaseLine.objects.get().entry)
        self.assertEqual(Purchase.objects.count(), 1)

    def test_moved_article(self):
        purchase = self.purchase(self.line("12.34", kind="stock", quantity=2))
        path = f"purchases/{purchase['uuid']}/"
        self.owner.inventories.add(self.elsewhere)
        self.set_up_elsewhere()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.elsewhere, name="Their name")

        # Here it says so, without what the others called it or how many they have.
        [line] = self.call(self.viewer, "get", path).json()["lines"]
        self.assertEqual(
            (line["entry"], line["entry_name"], line["moved"], line["stock"]), (None, "Clamp", True, None),
        )
        for query, count in (("Their name", 0), ("Clamp", 1)):
            found = self.call(self.viewer, "get", f"{self.base}purchases/", {"search": query}).json()
            self.assertEqual(found["count"], count)
        # There nobody sees the purchase, not even the owner of the purchases there.
        self.assertEqual(self.card(self.stranger)["lines"], [])
        self.assertEqual(self.call(self.stranger, "get", path).status_code, 404)
        # Its stock belongs to the others now.
        self.call(self.recorder, "delete", f"{path}?remove_stock=true")
        self.assertEqual(self.quantity(), 12)

    def set_up_elsewhere(self):
        response = self.call(self.stranger, "post", f"inventories/{self.elsewhere.pk}/", {"currency": "EUR"})
        self.assertEqual(response.status_code, 201)

    def test_article_that_comes_back(self):
        self.purchase()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.elsewhere)
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.inventory)
        self.assertEqual(len(self.card()["lines"]), 1)

    def test_deleted_inventory(self):
        self.purchase()
        self.inventory.delete()
        self.assertFalse(Purchase.objects.exists())


class ListTests(PurchasesTestCase):
    def list(self, **parameters):
        return self.call(self.viewer, "get", f"{self.base}purchases/", parameters)

    def shops(self, **parameters):
        return [purchase["shop"] for purchase in self.list(**parameters).json()["purchases"]]

    def test_latest_first_and_without_a_date_last(self):
        for shop, day in (("Old", "2020-01-01"), ("No date", None), ("New", "2026-01-01")):
            self.purchase(shop=shop, purchased_on=day)
        data = self.list().json()
        self.assertEqual([purchase["shop"] for purchase in data["purchases"]], ["New", "Old", "No date"])
        self.assertEqual((data["shops"], data["years"], data["count"]), (["New", "No date", "Old"], [2026, 2020], 3))

    def test_search_and_filters(self):
        vise = InventoryEntry.objects.create(name="Vise", inventory=self.inventory, type="article")
        self.purchase(shop="Example Shop", order_number="A-77", purchased_on="2025-12-31")
        self.purchase(self.line(entry=vise), self.line(entry=vise), shop="Sample Store", note="Flea market")
        for parameters, shops in (
            ({"search": "clamp"}, ["Example Shop"]), ({"search": "vise"}, ["Sample Store"]),
            ({"search": "a-77"}, ["Example Shop"]), ({"search": "flea"}, ["Sample Store"]),
            ({"search": "sample"}, ["Sample Store"]), ({"search": "nothing"}, []), ({"search": " "}, ["Sample Store", "Example Shop"]),
            ({"year": "2025"}, ["Example Shop"]), ({"year": "2026"}, ["Sample Store"]), ({"year": "1999"}, []),
            ({"shop": "Sample Store"}, ["Sample Store"]), ({"shop": "Sample Store", "year": "2025"}, []),
        ):
            with self.subTest(parameters=parameters):
                self.assertEqual(self.shops(**parameters), shops)
        for year in ("x", "0", "99999", "-1"):
            self.assertError(self.list(year=year), 400, "invalid_parameter")

    def test_pages(self):
        with mock.patch("modules.purchases.views.PAGE_SIZE", 2):
            for number in range(5):
                self.purchase(shop=f"Shop {number}", purchased_on=f"2026-01-0{number + 1}")
            self.assertEqual(self.shops(page=2), ["Shop 2", "Shop 1"])
            data = self.list(page=99).json()
            self.assertEqual((data["count"], data["page"], data["pages"]), (5, 3, 3))

    def test_purchases_of_other_inventories_stay_out(self):
        self.call(self.stranger, "post", f"inventories/{self.elsewhere.pk}/", {"currency": "EUR"})
        self.purchase()
        self.viewer.inventories.add(self.elsewhere)
        self.assertError(
            self.call(self.viewer, "get", f"inventories/{self.elsewhere.pk}/purchases/"), 403, "purchases_access_required",
        )
        self.assertEqual(
            self.call(self.stranger, "get", f"inventories/{self.elsewhere.pk}/purchases/").json()["count"], 0,
        )


class CardTests(PurchasesTestCase):
    def set_date(self, value, category=None):
        field = CategoryField.objects.get(inventory=self.inventory, key="purchase_date", category=category)
        ArticleFieldValue.objects.update_or_create(entry=self.article, field=field, defaults={"value": value})

    def test_lines_with_their_share_of_the_postage(self):
        vise = InventoryEntry.objects.create(name="Vise", inventory=self.inventory, type="article")
        self.purchase(self.line("40", quantity=2), self.line("40", entry=vise), postage="8")
        self.purchase(self.line("5"), purchased_on="2026-04-01", currency="CHF")
        data = self.card()
        self.assertEqual((data["name"], data["quantity"], data["can_see"], data["can_record"]), ("Clamp", 10, True, False))
        self.assertEqual(
            [(line["purchased_on"], line["quantity"], line["price_per_piece"], line["currency"]) for line in data["lines"]],
            [("2026-04-01", 1, "5.00", "CHF"), ("2026-03-01", 2, "22.00", "EUR")],
        )

    def test_the_date_of_the_article(self):
        for value, shown in ((None, None), ("", None), ("2026-02-30", None), (5, None), ("2026-02-01", "2026-02-01")):
            self.set_date(value)
            data = self.card()
            self.assertEqual((data["article_date"], data["date_differs"]), (shown, False))
        self.purchase(purchased_on=None)
        self.assertFalse(self.card()["date_differs"])
        self.purchase(purchased_on="2026-03-01")
        self.assertTrue(self.card()["date_differs"])
        self.purchase(purchased_on="2026-02-01")
        self.assertFalse(self.card()["date_differs"])
        # The module never changes the field.
        self.assertEqual(ArticleFieldValue.objects.get().value, "2026-02-01")

    def test_the_field_of_the_category_wins(self):
        electronics = ArticleCategory.objects.get(inventory=self.inventory, name="electronics")
        self.set_date("2020-01-01")
        self.set_date("2021-01-01", electronics)
        # Left over from a category the article had before.
        self.assertEqual(self.card()["article_date"], "2020-01-01")
        self.article.category = electronics
        self.article.save()
        self.assertEqual(self.card()["article_date"], "2021-01-01")

    def test_only_articles_have_a_card(self):
        area = InventoryEntry.objects.create(name="Garage", inventory=self.inventory, type="area")
        self.assertEqual(self.call(self.viewer, "get", f"entries/{area.pk}/").status_code, 404)
        self.assertEqual(self.call(self.stranger, "get", f"entries/{self.article.pk}/").status_code, 404)

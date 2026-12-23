"""Commercial inventories: net amounts and tax rates, recorded changes, and cancelling instead of deleting."""

import json
import zipfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import override_settings
from rest_framework.test import APIClient

from account_auth.models import UserAPIKey
from inventory.models import Inventory, InventoryEntry
from modules.ai_assistant.inventory_tools import execute_inventory_tool
from modules.costs import CostQuestion, costs
from test_support import without_times

from .. import recording
from ..models import (
    COMMERCIAL_FIELDS,
    COMMERCIAL_LINE_FIELDS,
    Purchase,
    PurchaseChange,
    PurchaseSettings,
    Receipt,
)
from ..report import Options, build_report
from ..values import load_values
from .base import PDF, PurchasesTestCase

INVOICE = {
    "invoice_number": "INV-7", "invoice_date": "2026-03-02", "postage": "5.95", "postage_tax_rate": "19.00",
    "postage_net": "5.00", "discount": "1.19", "discount_tax_rate": "19.00", "discount_net": "1.00",
}


class CommercialTestCase(PurchasesTestCase):
    def setUp(self):
        super().setUp()
        self.switch("commercial")

    def switch(self, kind, user=None):
        response = self.call(user or self.owner, "patch", self.base, {"kind": kind})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def get(self, purchase, user=None):
        return self.call(user or self.viewer, "get", f"purchases/{purchase['uuid']}/").json()

    def patch(self, purchase, user=None, **fields):
        return self.call(user or self.recorder, "patch", f"purchases/{purchase['uuid']}/", fields)

    def cancel(self, purchase, user=None, **fields):
        path = f"purchases/{purchase['uuid']}/cancel/"
        return self.call(user or self.recorder, "post", path, {"reason": "Wrong invoice", **fields})

    def undo(self, purchase, query=""):
        return self.call(self.recorder, "delete", f"purchases/{purchase['uuid']}/{query}")

    def changes(self, purchase=None, user=None):
        """The latest first."""
        query = f"?purchase={purchase['uuid']}" if purchase else ""
        response = self.call(user or self.viewer, "get", f"{self.base}changes/{query}")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["changes"]

    def assertValues(self, change, *expected):
        """(part, field, before, after) of everything that changed, in any order."""
        found = [(row["part"], row["field"], row["before"], row["after"]) for row in change["values"]]
        self.assertCountEqual(found, expected)


class KindTests(PurchasesTestCase):
    switch = CommercialTestCase.switch
    patch = CommercialTestCase.patch

    def test_private_is_the_default_and_looks_as_before(self):
        self.assertEqual(self.call(self.viewer, "get", self.base).json()["kind"], "private")
        purchase = self.purchase()
        self.assertFalse(set(COMMERCIAL_FIELDS) & set(purchase))
        self.assertFalse(set(COMMERCIAL_LINE_FIELDS) & set(purchase["lines"][0]))
        self.assertIsNone(purchase["cancelled"])
        self.assertEqual(PurchaseChange.objects.count(), 0)

    def test_private_inventories_refuse_what_nobody_would_see(self):
        purchase = self.purchase()
        line = purchase["lines"][0]
        for response in (
            self.post_purchase(invoice_number="INV-7"),
            self.post_purchase(self.line(tax_rate="19")),
            self.patch(purchase, postage_net="1.00"),
            self.patch(purchase, lines=[{"id": line["id"], "amount": "1.00", "net_amount": "1.00"}]),
            self.call(self.recorder, "post", f"purchases/{purchase['uuid']}/lines/", self.line(tax_rate=None)),
            self.call(self.recorder, "post", f"purchases/{purchase['uuid']}/cancel/", {"reason": "x"}),
        ):
            self.assertError(response, 409, "purchases_not_commercial")
        self.assertEqual(Purchase.objects.count(), 1)

    def test_only_the_owner_switches(self):
        for user, code in ((self.recorder, "purchases_owner_required"), (self.member, "purchases_access_required")):
            self.assertError(self.call(user, "patch", self.base, {"kind": "commercial"}), 403, code)
        self.assertEqual(self.call(self.owner, "patch", self.base, {"kind": "other"}).status_code, 400)
        self.assertEqual(PurchaseSettings.objects.get().kind, "private")

    def test_other_settings_leave_the_kind_alone(self):
        self.switch("commercial")
        self.allow(self.member, "see")
        self.assertEqual(PurchaseSettings.objects.get().kind, "commercial")
        self.assertEqual(PurchaseChange.objects.count(), 1)

    def test_members_without_access_do_not_learn_it(self):
        self.switch("commercial")
        self.assertFalse({"kind", "has_changes"} & set(self.call(self.member, "get", self.base).json()))


class InvoiceTests(CommercialTestCase):
    def test_everything_on_the_invoice(self):
        purchase = self.purchase(self.line("11.90", tax_rate="19", net_amount="10.00"), **INVOICE)
        self.assertEqual({name: purchase[name] for name in INVOICE}, INVOICE)
        line = purchase["lines"][0]
        self.assertEqual((line["tax_rate"], line["net_amount"]), ("19.00", "10.00"))
        # What was paid counts, with the tax.
        self.assertEqual((purchase["total"], line["share"]), ("16.66", "16.66"))

    def test_an_empty_rate_is_not_zero(self):
        purchase = self.purchase(self.line(tax_rate="0"), self.line())
        self.assertEqual([line["tax_rate"] for line in purchase["lines"]], ["0.00", None])
        self.assertIsNone(purchase["postage_tax_rate"])

    def test_amounts_that_do_not_match_stay_as_they_are(self):
        purchase = self.purchase(self.line("11.90", tax_rate="19", net_amount="9.99"))
        self.assertEqual(purchase["lines"][0]["net_amount"], "9.99")
        self.assertEqual(purchase["lines"][0]["amount"], "11.90")

    def test_wrong_values(self):
        for fields in ({"tax_rate": "101"}, {"tax_rate": "-1"}, {"tax_rate": "7.123"}, {"net_amount": "-1"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.post_purchase(self.line(**fields)).status_code, 400)
        self.assertEqual(self.post_purchase(discount_tax_rate="101").status_code, 400)

    def test_what_is_not_sent_stays(self):
        purchase = self.purchase(self.line("11.90", tax_rate="19", net_amount="10.00"), **INVOICE)
        line = purchase["lines"][0]["id"]
        changed = self.patch(purchase, note="x", lines=[{"id": line, "amount": "11.90"}]).json()
        self.assertEqual((changed["invoice_number"], changed["lines"][0]["net_amount"]), ("INV-7", "10.00"))

    def test_the_search_finds_the_invoice_only_where_it_is_shown(self):
        self.purchase(**INVOICE)
        path = f"{self.base}purchases/?search=inv-7"
        self.assertEqual(self.call(self.viewer, "get", path).json()["count"], 1)
        self.switch("private")
        self.assertEqual(self.call(self.viewer, "get", path).json()["count"], 0)

    def test_switching_back_hides_the_values_and_keeps_them(self):
        purchase = self.purchase(self.line("11.90", tax_rate="19", net_amount="10.00"), **INVOICE)
        self.switch("private")
        for shown in (self.get(purchase), self.call(self.viewer, "get", f"{self.base}purchases/").json()["purchases"][0]):
            self.assertFalse(set(COMMERCIAL_FIELDS) & set(shown))
            self.assertNotIn("net_amount", shown["lines"][0])
        self.assertEqual(self.patch(purchase, note="private").status_code, 200)
        self.switch("commercial")
        shown = self.get(purchase)
        self.assertEqual((shown["invoice_number"], shown["lines"][0]["net_amount"]), ("INV-7", "10.00"))


class ChangeTests(CommercialTestCase):
    def test_every_step_leaves_an_entry(self):
        """Each call that changes a purchase, with the action it has to leave."""
        pieces = self.record_pieces("SN-1")
        purchase = self.purchase(self.line("11.90", quantity=3, kind="stock"))
        path, line = f"purchases/{purchase['uuid']}/", purchase["lines"][0]["id"]

        def latest(response, status, action):
            with self.subTest(action=action):
                self.assertEqual(response.status_code, status, response.content)
                self.assertEqual(self.changes(purchase)[0]["action"], action)
            return response.json() if response.content else None

        self.assertEqual([change["action"] for change in self.changes(purchase)], ["recorded"])
        count = PurchaseChange.objects.count()
        latest(self.patch(purchase, note="x"), 200, "changed")
        added = latest(self.call(self.recorder, "post", f"{path}lines/", self.line("1.00")), 201, "line_added")
        latest(self.call(self.recorder, "delete", f"lines/{added['lines'][1]['id']}/"), 200, "line_removed")
        linked = latest(self.call(self.recorder, "post", f"lines/{line}/pieces/", {
            "pieces": [{"piece": pieces["SN-1"]}],
        }), 201, "changed")
        piece = linked["lines"][0]["pieces"][0]["id"]
        latest(self.call(self.recorder, "patch", f"pieces/{piece}/", {"warranty_until": "2030-01-01"}), 200, "changed")
        latest(self.call(self.recorder, "delete", f"pieces/{piece}/"), 200, "changed")
        returned = latest(self.return_pieces(purchase, refund="1.00"), 201, "returned")
        latest(
            self.call(self.recorder, "delete", f"returns/{returned['lines'][0]['returns'][0]['id']}/"), 200, "return_deleted",
        )
        receipt = latest(self.add_receipt(purchase, link="https://shop.example/1"), 201, "receipt_added")
        latest(self.call(self.recorder, "patch", f"receipts/{receipt['uuid']}/", {"replaced": True}), 200, "receipt_marked")
        latest(self.cancel(purchase), 200, "cancelled")
        self.assertEqual(PurchaseChange.objects.count(), count + 11)

    def test_values_before_and_after(self):
        purchase = self.purchase(self.line("11.90"), self.line("5.00"), note="Old")
        first = purchase["lines"][0]["id"]
        self.patch(
            purchase, user=self.owner, note="", purchased_on=None, invoice_number="INV-7",
            lines=[{"id": first, "amount": None, "net_amount": "10.00", "tax_rate": "0"}],
        )
        [change, _] = self.changes(purchase)
        self.assertValues(
            change,
            ("purchase", "note", "Old", None), ("purchase", "purchased_on", "2026-03-01", None),
            ("purchase", "invoice_number", None, "INV-7"), ("line", "amount", "11.90", None),
            ("line", "net_amount", None, "10.00"), ("line", "tax_rate", None, "0.00"),
        )
        self.assertEqual({row["name"] for row in change["values"] if row["part"] == "line"}, {"Clamp"})
        # The date from before says which purchase it was.
        self.assertEqual((change["user"], change["shop"], change["purchased_on"]), ("owner", "Example Shop", "2026-03-01"))

    def test_removed_lines_keep_their_values(self):
        purchase = self.purchase(self.line("11.90", tax_rate="19"), self.line())
        self.call(self.recorder, "delete", f"lines/{purchase['lines'][0]['id']}/")
        self.assertValues(
            self.changes(purchase)[0], ("line", "quantity", "1", None), ("line", "amount", "11.90", None),
            ("line", "stock_added", "0", None), ("line", "tax_rate", "19.00", None),
        )

    def test_saving_without_a_change_leaves_none(self):
        purchase = self.purchase(self.line("11.90"))
        line = purchase["lines"][0]["id"]
        self.patch(purchase, shop="Example Shop", lines=[{"id": line, "amount": "11.9"}])
        self.assertEqual(len(self.changes(purchase)), 1)

    def test_a_refused_change_leaves_none(self):
        purchase = self.purchase()
        self.assertEqual(self.patch(purchase, discount="99.00").status_code, 400)
        self.assertEqual(len(self.changes(purchase)), 1)

    def test_nobody_can_change_them(self):
        self.purchase()
        path = f"{self.base}changes/"
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(self.call(self.owner, method, path, {}).status_code, 405)

    def test_the_switch_is_recorded(self):
        self.switch("private")
        latest, first = self.changes()
        self.assertValues(first, ("settings", "kind", "private", "commercial"))
        self.assertValues(latest, ("settings", "kind", "commercial", "private"))
        self.assertIsNone(latest["purchase"])

    def test_after_switching_back_everything_is_still_recorded(self):
        """180a: a private inventory can delete purchases again, but nobody can do that in secret."""
        purchase = self.purchase(self.line("11.90"))
        self.switch("private")
        self.assertTrue(self.call(self.viewer, "get", self.base).json()["has_changes"])
        self.patch(purchase, note="Quietly")
        self.assertEqual(self.undo(purchase).status_code, 204)
        self.switch("commercial")
        _, deleted, changed, *_ = self.changes()
        self.assertEqual((deleted["action"], deleted["purchase"], deleted["shop"]), ("deleted", None, "Example Shop"))
        self.assertIn(("amount", "11.90", None), [(row["field"], row["before"], row["after"]) for row in deleted["values"]])
        self.assertValues(changed, ("purchase", "note", None, "Quietly"))

    def test_they_stay_when_the_account_is_deleted(self):
        self.purchase()
        self.recorder.delete()
        self.assertEqual(self.changes()[0]["user"], "recorder")

    def test_names_from_another_inventory_stay_there(self):
        purchase = self.purchase(self.line())
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.elsewhere, name="Secret")
        self.patch(purchase, lines=[{"id": purchase["lines"][0]["id"], "amount": "1.00"}])
        self.assertNotIn("Secret", json.dumps(self.changes(purchase)))

    def test_pages_and_wrong_questions(self):
        PurchaseChange.objects.bulk_create(
            PurchaseChange(inventory=self.inventory, action="changed", user_name="x") for _ in range(60)
        )
        page = self.call(self.viewer, "get", f"{self.base}changes/?page=2").json()
        self.assertEqual((page["count"], page["pages"], len(page["changes"])), (61, 2, 11))
        self.assertEqual(self.call(self.viewer, "get", f"{self.base}changes/?purchase=x").status_code, 400)


class CancelTests(CommercialTestCase):
    def test_it_stays_with_its_reason_and_receipts(self):
        purchase = self.purchase(self.line("11.90"))
        self.add_receipt(purchase, file=SimpleUploadedFile("invoice.pdf", PDF))
        self.assertError(self.undo(purchase), 409, "purchases_cancel_instead")
        self.assertEqual(self.cancel(purchase).status_code, 200)
        shown = self.get(purchase)
        self.assertEqual(shown["cancelled"]["reason"], "Wrong invoice")
        self.assertEqual((len(shown["lines"]), len(shown["receipts"])), (1, 1))
        self.assertEqual(self.call(self.viewer, "get", f"{self.base}purchases/").json()["count"], 1)

    def test_it_needs_a_reason(self):
        purchase = self.purchase()
        for reason in ("", "   ", "x" * 501):
            self.assertEqual(self.cancel(purchase, reason=reason).status_code, 400)
        self.assertIsNone(self.get(purchase)["cancelled"])

    def test_the_stock_stays_or_goes(self):
        for remove_stock, left in ((False, 13), (True, 13)):
            with self.subTest(remove_stock=remove_stock):
                purchase = self.purchase(self.line(kind="stock", quantity=3))
                self.assertEqual(self.cancel(purchase, remove_stock=remove_stock).status_code, 200)
                self.assertEqual(self.quantity(), left)

    def test_chosen_pieces_go(self):
        purchase = self.purchase(self.line(kind="stock", quantity=2, pieces=[{"serial_number": "A"}, {"serial_number": "B"}]))
        piece = purchase["lines"][0]["pieces"][0]["piece"]
        self.cancel(purchase, remove_stock=True, pieces=[piece])
        self.assertEqual(self.pieces_of(), (["B"], ["A"]))

    def test_nothing_changes_afterwards(self):
        purchase = self.purchase(self.line(quantity=2))
        returned = self.give_back(purchase)
        path, line = f"purchases/{purchase['uuid']}/", purchase["lines"][0]["id"]
        self.cancel(purchase)
        before = self.get(purchase)
        for method, target, data in (
            ("patch", path, {"note": "x"}), ("post", f"{path}cancel/", {"reason": "Again"}),
            ("post", f"{path}lines/", self.line()), ("delete", f"lines/{line}/", None),
            ("post", f"lines/{line}/returns/", {"quantity": 1}), ("delete", f"returns/{returned}/", None),
            ("post", f"lines/{line}/pieces/", {"pieces": [{"serial_number": "SN-1"}]}),
        ):
            with self.subTest(path=target, method=method):
                self.assertError(self.call(self.owner, method, target, data), 409, "purchases_cancelled")
        self.assertEqual(self.get(purchase), before)

    def test_receipts_can_still_be_added(self):
        purchase = self.purchase()
        self.cancel(purchase)
        self.assertEqual(self.add_receipt(purchase, link="https://shop.example/credit-note").status_code, 201)

    def test_two_members_at_the_same_time(self):
        self.purchase(self.line(kind="stock", quantity=3))
        # The second request has read the purchase before the first one cancelled it.
        stale = Purchase.objects.get()
        recording.cancel(stale, self.recorder, "First", remove_stock=True)
        with self.assertRaises(recording.ApiException):
            recording.cancel(stale, self.owner, "Second", remove_stock=True)
        self.assertEqual(self.quantity(), 10)
        self.assertEqual(Purchase.objects.get().cancel_reason, "First")

    def test_deleted_in_private_without_taking_the_pieces_twice(self):
        purchase = self.purchase(self.line(kind="stock", quantity=3))
        self.cancel(purchase, remove_stock=True)
        self.switch("private")
        self.assertIsNotNone(self.get(purchase)["cancelled"])
        self.assertEqual(self.undo(purchase, "?remove_stock=true").status_code, 204)
        self.assertEqual(self.quantity(), 10)


class CountsNowhereTests(CommercialTestCase):
    """Everything that reads prices, with the same inventory before and after a second purchase that is cancelled."""

    def setUp(self):
        super().setUp()
        self.purchase(self.line("10.00", quantity=10))
        self.before = self.everything()
        wrong = self.purchase(
            self.line("999.00", quantity=1, pieces=[{"serial_number": "SN-1"}]), shop="Wrong Shop", purchased_on="2026-04-01",
        )
        self.assertNotEqual(self.everything(), self.before)
        # The piece itself is in the article, not in the purchase.
        self.article.pieces.all().delete()
        self.cancel(wrong)

    def everything(self):
        settings = PurchaseSettings.objects.get()
        [cost] = costs(self.inventory.pk, [CostQuestion(self.article.pk, 1)], "EUR")
        report = build_report(settings, Options(), None)
        client = APIClient()
        client.force_authenticate(self.owner)
        with zipfile.ZipFile(BytesIO(b"".join(
            client.get(f"/api/inventories/{self.inventory.pk}/export/").streaming_content
        ))) as archive:
            columns = archive.read("entries.csv").decode().split("\n")[1].split(",")[-5:]
        total = load_values(settings).total()
        card = self.card()
        return {
            "sale": (cost.amount, cost.prices.last, cost.prices.highest), "value": (total.amounts, total.notes),
            "report": [(row.amounts, row.purchases) for group in report.groups for row in group.rows],
            "export": columns, "card": [line["shop"] for line in card["lines"]],
        }

    def test_values_costs_report_and_export(self):
        self.assertEqual(self.everything(), self.before)

    def test_a_new_disposal(self):
        response = self.call(self.recorder, "post", f"{self.base}disposals/", {
            "entry": str(self.article.pk), "quantity": 1, "reason": "broken", "disposed_on": "2026-05-01",
        })
        self.assertEqual(response.json()["purchase"], [{"currency": "EUR", "amount": "1.00"}])

    def test_metrics(self):
        from ..exports import gauges

        value = gauges(self.owner)[0]
        self.assertEqual([str(amount) for _, amount in value.samples], ["10.00"])


class ReceiptTests(CommercialTestCase):
    def test_marked_instead_of_deleted(self):
        purchase = self.purchase()
        receipt = self.add_receipt(purchase, file=SimpleUploadedFile("invoice.pdf", PDF)).json()
        path = f"receipts/{receipt['uuid']}/"
        self.assertError(self.call(self.recorder, "delete", path), 409, "purchases_receipt_kept")
        for replaced in (True, True, False):
            response = self.call(self.recorder, "patch", path, {"replaced": replaced})
            self.assertEqual((response.status_code, response.json()["replaced"]), (200, replaced))
        # Marking it twice is one change.
        self.assertEqual([change["action"] for change in self.changes(purchase)].count("receipt_marked"), 2)
        self.assertEqual(self.call(self.viewer, "get", path).status_code, 200)

    def test_private_inventories_delete_them(self):
        purchase = self.purchase()
        receipt = self.add_receipt(purchase, link="https://shop.example/1").json()
        self.switch("private")
        path = f"receipts/{receipt['uuid']}/"
        self.assertError(self.call(self.recorder, "patch", path, {"replaced": True}), 409, "purchases_not_commercial")
        self.assertEqual(self.call(self.recorder, "delete", path).status_code, 204)
        self.assertEqual(self.changes(purchase)[0]["action"], "receipt_deleted")


class InventoryTests(CommercialTestCase):
    def core(self, user, method, path):
        client = APIClient()
        client.force_authenticate(user)
        # A refused deletion rolls its transaction back. Without one of its own that would be the one of the test.
        with transaction.atomic():
            return getattr(client, method)(f"/api/inventories/{self.inventory.pk}/{path}")

    def test_deleting_is_refused_with_a_proper_error(self):
        purchase = self.purchase()
        for _ in range(2):
            self.assertError(self.core(self.member, "delete", ""), 409, "purchases_inventory_kept")
            # A cancelled one is kept as well.
            self.cancel(purchase)
        self.assertEqual((Inventory.objects.count(), Purchase.objects.count()), (2, 1))

    def test_deleting_works_without_purchases_and_when_private(self):
        self.purchase()
        self.switch("private")
        self.assertEqual(self.core(self.member, "delete", "").status_code, 204)
        self.assertFalse(PurchaseChange.objects.exists())
        self.call(self.stranger, "post", f"inventories/{self.elsewhere.pk}/", {"currency": "EUR"})
        self.call(self.stranger, "patch", f"inventories/{self.elsewhere.pk}/", {"kind": "commercial"})
        client = APIClient()
        client.force_authenticate(self.stranger)
        self.assertEqual(client.delete(f"/api/inventories/{self.elsewhere.pk}/").status_code, 204)

    def test_the_last_member_can_not_leave(self):
        """The core would delete the inventory after removing them."""
        self.purchase()
        for user in (self.recorder, self.viewer, self.member):
            self.assertEqual(self.core(self.owner, "delete", f"members/{user.uuid}/").status_code, 204)
        response = self.core(self.owner, "delete", f"members/{self.owner.uuid}/")
        self.assertError(response, 409, "purchases_inventory_kept")
        self.assertEqual(self.call(self.owner, "get", self.base).json()["is_owner"], True)
        self.switch("private")
        self.assertEqual(self.core(self.owner, "delete", f"members/{self.owner.uuid}/").status_code, 204)
        self.assertFalse(Inventory.objects.filter(pk=self.inventory.pk).exists())

    @override_settings(OIDC_GROUP_SYNC=True, OIDC_GROUP_INVENTORIES={"team": "Workshop"})
    def test_everybody_can_leave_an_inventory_of_single_sign_on(self):
        self.purchase()
        Inventory.objects.filter(pk=self.inventory.pk).update(oidc_group="team")
        self.assertTrue(Inventory.objects.get(pk=self.inventory.pk).oidc_managed)
        for user in (self.recorder, self.viewer, self.member, self.owner):
            user.inventories.remove(self.inventory)
        self.assertTrue(Purchase.objects.exists())


class CommercialAccessTests(CommercialTestCase):
    """The new calls, for everybody who isn't allowed to use them."""

    def setUp(self):
        super().setUp()
        self.recorded = self.purchase(
            self.line("12.34", net_amount="10.37"), shop="Secret Shop", invoice_number="Secret 7",
        )
        self.receipt = self.add_receipt(self.recorded, link="https://shop.example/Secret").json()
        self.reading = [("get", f"{self.base}changes/", None)]
        self.writing = [
            ("post", f"purchases/{self.recorded['uuid']}/cancel/", {"reason": "x"}),
            ("patch", f"receipts/{self.receipt['uuid']}/", {"replaced": True}),
        ]

    def assertSilent(self, text):
        for secret in ("Secret", "12.34", "10.37", "commercial"):
            self.assertNotIn(secret, without_times(text))

    def test_who_may_see(self):
        for method, path, data in self.reading:
            self.assertEqual(self.call(self.viewer, method, path, data).status_code, 200)
        for method, path, data in self.writing:
            self.assertError(self.call(self.viewer, method, path, data), 403, "purchases_record_required")

    def test_nobody_else(self):
        self.member.is_superuser = True
        self.member.save()
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.owner)
        with_key = APIClient()
        with_key.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        for method, path, data in self.reading + self.writing:
            for user in (self.member, self.stranger):
                response = self.call(user, method, path, data)
                self.assertIn(response.status_code, (403, 404))
                self.assertSilent(response.content.decode())
            for client in (with_key, APIClient()):
                response = getattr(client, method)(f"/api/purchases/{path}", data, format="json")
                self.assertIn(response.status_code, (401, 403))
                self.assertSilent(response.content.decode())
        self.assertIsNone(Purchase.objects.get().cancelled_at)
        self.assertIsNone(Receipt.objects.get().replaced_at)

    def test_the_tools_of_the_ai_chat_and_mcp(self):
        for tool, arguments in (
            ("search_entries", {"query": "Clamp"}), ("get_entry", {"identifier": str(self.article.pk)}),
            ("update_entry", {"identifier": str(self.article.pk), "name": "Clamp 2"}),
        ):
            for user in (self.member, self.owner):
                with self.subTest(tool=tool, user=user.username):
                    self.assertSilent(json.dumps(execute_inventory_tool(self.inventory, user, tool, arguments), default=str))

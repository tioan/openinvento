"""Pieces that were given away, broke, got lost or were stolen (disposals.py), also in the insurance report."""

import csv
import io
import json
from datetime import date
from decimal import Decimal
from typing import ClassVar
from unittest import mock
from uuid import UUID

from rest_framework.test import APIClient

from account_auth.models import InstanceSettings, UserAPIKey
from inventory.export_utils import generate_inventory_csv_export
from inventory.models import Inventory, InventoryEntry, Piece
from inventory.pieces import mark_back, mark_gone
from modules.ai_assistant.inventory_tools import (
    execute_inventory_tool,
    inventory_tool_specs,
)
from modules.collections.models import Collection, CollectionEntry
from modules.sales.models import Sale, SalePiece
from test_support import without_times

from ..models import Disposal, DisposedPiece
from ..report import DisposalRow, Options, Report
from ..report_pdf import report_pdf
from ..report_texts import LANGUAGES, Texts
from ..values import Note
from .tests_values import ValuesTestCase, amount


class DisposalsTestCase(ValuesTestCase):
    def post(self, quantity=1, user=None, entry=None, **fields):
        data = {
            "entry": str((entry or self.article).pk), "quantity": quantity, "reason": "stolen",
            "disposed_on": "2026-05-04", **fields,
        }
        return self.call(user or self.recorder, "post", f"{self.base}disposals/", data)

    def dispose(self, quantity=1, **fields):
        response = self.post(quantity, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def change(self, disposal, user=None, **fields):
        return self.call(user or self.recorder, "patch", f"disposals/{disposal['id']}/", fields)

    def undo(self, disposal, user=None):
        return self.call(user or self.recorder, "delete", f"disposals/{disposal['id']}/")

    def value_again(self, disposal, user=None):
        return self.call(user or self.recorder, "post", f"disposals/{disposal['id']}/value/")

    def disposals(self, user=None, query=""):
        response = self.call(user or self.viewer, "get", f"{self.base}disposals/{query}")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["disposals"]


class DisposingTests(DisposalsTestCase):
    def test_everything_is_saved_and_the_stock_goes_down(self):
        garage = self.entry("Garage", entry_type="area")
        saw = self.entry("Saw", self.entry("Shelf", garage, entry_type="shelf"), quantity=3)
        self.purchase(self.line("30.00", 3, entry=saw), postage="3.00")
        self.replace("20.00", entry=saw, currency="CHF")
        disposal = self.dispose(2, entry=saw, recipient="Neighbour", received="5.00", note="Report 123")
        self.assertEqual(self.quantity(saw), 1)
        self.assertEqual((disposal["entry_name"], disposal["place"], disposal["stock"]), ("Saw", ["Garage", "Shelf"], 1))
        self.assertEqual((disposal["purchase"], disposal["notes"]), ([amount("22.00")], []))
        self.assertEqual(disposal["replacement"], amount("40.00", "CHF"))
        self.assertEqual((disposal["received"], disposal["received_currency"]), ("5.00", "EUR"))
        self.assertEqual(self.disposals(), [disposal])
        self.assertEqual(Disposal.objects.get().area, garage)
        self.assertEqual(Disposal.objects.get().created_by, self.recorder)
        self.assertEqual(self.card(entry=saw)["disposals"], [disposal])
        # What is gone is worth nothing any more here.
        self.assertEqual(self.value(saw)["article"]["purchase"], [amount("11.00")])

    def test_the_value_stays_until_it_is_calculated_again(self):
        disposal = self.dispose(2)
        self.assertEqual((disposal["purchase"], disposal["notes"]), ([], ["without_price"]))
        self.purchase(self.line("10.00"))
        self.replace("7.00")
        self.assertEqual(self.disposals(), [{**disposal}])
        again = self.value_again(disposal).json()
        self.assertEqual((again["purchase"], again["notes"]), ([amount("20.00")], ["estimated"]))
        self.assertEqual(again["replacement"], amount("14.00"))
        self.assertEqual(self.quantity(), 8)

    def test_recorded_pieces_go_with_their_own_price(self):
        self.purchase(self.line("100.00", pieces=[{"serial_number": "A"}]))
        self.purchase(self.line("1.00", pieces=[{"serial_number": "B"}]))
        piece = Piece.objects.get(serial_number="A")
        disposal = self.dispose(pieces=[str(piece.pk)])
        self.assertEqual((disposal["purchase"], disposal["pieces"]), ([amount("100.00")], [{"serial_number": "A", "note": ""}]))
        self.assertEqual(self.pieces_of(), (["B"], ["A"]))
        self.assertEqual(self.value_again(disposal).json()["purchase"], [amount("100.00")])
        flags = {row["serial_number"]: row["disposed"] for row in self.card()["pieces"]}
        self.assertEqual(flags, {"A": True, "B": False})

    def test_several_currencies(self):
        ids = []
        for number, currency in (("A", "EUR"), ("B", "USD")):
            self.purchase(self.line("10.00", pieces=[{"serial_number": number}]), currency=currency)
            ids.append(str(Piece.objects.get(serial_number=number).pk))
        self.assertEqual(self.dispose(2, pieces=ids)["purchase"], [amount("10.00"), amount("10.00", "USD")])

    def test_pieces_that_were_gone_before(self):
        """Somebody marked them as gone after the burglary, before anybody recorded the disposal."""
        pieces = self.record_pieces("A", "B")
        Piece.objects.filter(pk=pieces["A"]).update(gone_at="2026-01-01T00:00Z")
        disposal = self.dispose(3, pieces=list(pieces.values()))
        # Two of the three were still in stock.
        self.assertEqual((disposal["stock_removed"], self.quantity()), (2, 8))
        self.assertEqual(self.undo(disposal).status_code, 204)
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["B"], ["A"])))

    def test_without_changing_the_stock(self):
        pieces = self.record_pieces("A")
        disposal = self.dispose(2, pieces=[pieces["A"]], remove_stock=False)
        self.assertEqual((disposal["stock_removed"], self.quantity(), self.pieces_of()), (0, 10, ([], ["A"])))
        self.undo(disposal)
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["A"], [])))

    def test_the_stock_never_falls_below_zero(self):
        for quantity, left in ((3, 0), (-2, -2)):
            self.set_quantity(quantity)
            disposal = self.dispose(5)
            self.assertEqual(self.quantity(), left)
            self.undo(disposal)
            self.assertEqual(self.quantity(), quantity)

    def test_wrong_pieces_are_refused(self):
        pieces = self.record_pieces("A", "B")
        foreign = self.record_pieces("C", entry=self.entry("Saw"))
        self.assertError(self.post(pieces=list(pieces.values())), 400, "purchases_too_many_pieces")
        self.assertError(self.post(pieces=[foreign["C"]]), 400, "piece_not_found")
        self.dispose(pieces=[pieces["A"]])
        self.assertError(self.post(pieces=[pieces["A"]]), 400, "purchases_piece_disposed")
        self.assertEqual((self.quantity(), Disposal.objects.count()), (9, 1))

    def test_wrong_values_are_refused(self):
        for fields in (
            {"quantity": 0}, {"reason": "sold"}, {"disposed_on": None}, {"received": "-1"}, {"received_currency": "euro"},
            {"recipient": "x" * 201},
        ):
            self.assertEqual(self.post(**fields).status_code, 400, fields)
        box = self.entry("Box", self.entry("Garage", entry_type="area"), entry_type="box")
        elsewhere = InventoryEntry.objects.create(name="Foreign", inventory=self.elsewhere, type="article")
        for entry in (box, elsewhere):
            self.assertError(self.post(entry=entry), 409, "purchases_article_gone")
        self.assertEqual(Disposal.objects.count(), 0)

    def test_nothing_is_saved_if_one_part_fails(self):
        with (
            mock.patch("modules.purchases.disposals.DisposedPiece.objects.bulk_create", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.post()
        self.assertEqual((self.quantity(), Disposal.objects.count()), (10, 0))


class PiecesGoneForAnotherReasonTests(DisposalsTestCase):
    """A piece that was sold or went back to the shop can't be stolen as well."""

    def setUp(self):
        super().setUp()
        InstanceSettings.objects.update(enabled_modules=["purchases", "sales"])

    def sell(self, number):
        """What selling a piece leaves behind, in the same order."""
        piece = Piece.objects.get(serial_number=number)
        mark_gone(self.fresh_article(), piece.pk)
        sale = Sale.objects.create(inventory=self.inventory, entry=self.article, entry_name="Clamp", quantity=1, price=5, currency="EUR")
        SalePiece.objects.create(sale=sale, piece=piece, serial_number=number)
        return piece

    def fresh_article(self):
        self.article.refresh_from_db()
        return self.article

    def flags(self, flag):
        return {row["serial_number"]: row[flag] for row in self.card()["pieces"]}

    def test_a_sold_piece(self):
        self.record_pieces("A", "B")
        sold = self.sell("A")
        self.assertEqual(self.flags("sold"), {"A": True, "B": False})
        self.assertError(self.post(pieces=[str(sold.pk)]), 400, "purchases_piece_sold")
        self.assertEqual((self.quantity(), Disposal.objects.count()), (9, 0))
        # Without sales nobody knows it, so the member decides.
        InstanceSettings.objects.update(enabled_modules=["purchases"])
        self.assertEqual(self.flags("sold"), {"A": False, "B": False})
        self.dispose(pieces=[str(sold.pk)])

    def test_a_sold_piece_that_came_back(self):
        self.record_pieces("A")
        piece = self.sell("A")
        mark_back(self.fresh_article(), piece.pk)
        self.assertEqual(self.flags("sold"), {"A": False})
        mark_gone(self.fresh_article(), piece.pk)
        self.assertEqual(self.flags("sold"), {"A": False})
        self.dispose(pieces=[str(piece.pk)])

    def test_a_sale_in_another_inventory(self):
        self.record_pieces("A")
        piece = self.sell("A")
        Sale.objects.update(inventory=self.elsewhere)
        self.assertEqual(self.flags("sold"), {"A": False})
        self.dispose(pieces=[str(piece.pk)])

    def test_a_returned_piece(self):
        purchase = self.purchase(self.line("20.00", 2, pieces=[{"serial_number": "A"}, {"serial_number": "B"}]))
        piece = Piece.objects.get(serial_number="A")
        self.give_back(purchase, pieces=[str(piece.pk)])
        self.assertEqual(self.flags("returned"), {"A": True, "B": False})
        self.assertError(self.post(pieces=[str(piece.pk)]), 400, "purchases_piece_returned")
        # Exchanged by the shop, and gone again later.
        mark_back(self.fresh_article(), piece.pk)
        mark_gone(self.fresh_article(), piece.pk)
        self.assertEqual(self.flags("returned"), {"A": False, "B": False})
        self.dispose(pieces=[str(piece.pk)])


class ChangingDisposalsTests(DisposalsTestCase):
    def test_the_insurer_pays_later(self):
        self.purchase(self.line("10.00"))
        disposal = self.dispose()
        changed = self.change(disposal, received="8.00", received_currency="CHF", note="Paid", reason="lost").json()
        self.assertEqual(changed, {**disposal, "received": "8.00", "received_currency": "CHF", "note": "Paid", "reason": "lost"})
        # Pieces and value aren't changed like this.
        self.assertEqual(self.change(disposal, quantity=5, amounts={}, stock_removed=9).json(), changed)
        self.assertEqual(self.quantity(), 9)

    def test_undoing_does_not_count_a_piece_twice(self):
        pieces = self.record_pieces("A")
        disposal = self.dispose(2, pieces=[pieces["A"]])
        self.article.refresh_from_db()
        mark_back(self.article, UUID(pieces["A"]))
        self.assertEqual(self.quantity(), 9)
        self.undo(disposal)
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["A"], [])))

    def test_undoing_an_earlier_disposal_of_the_same_piece(self):
        pieces = self.record_pieces("A")
        first = self.dispose(pieces=[pieces["A"]])
        self.article.refresh_from_db()
        mark_back(self.article, UUID(pieces["A"]))
        second = self.dispose(pieces=[pieces["A"]], reason="broken")
        self.undo(first)
        self.assertEqual((self.quantity(), self.pieces_of()), (9, ([], ["A"])))
        self.undo(second)
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["A"], [])))

    def test_undoing_after_the_piece_was_bought_again_and_returned(self):
        pieces = self.record_pieces("A")
        disposal = self.dispose(pieces=[pieces["A"]])
        again = self.purchase(self.line("10.00", kind="stock", pieces=[{"piece": pieces["A"]}]))
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["A"], [])))
        self.assertEqual(self.return_pieces(again, pieces=[pieces["A"]]).status_code, 201)
        self.undo(disposal)
        self.assertEqual((self.quantity(), self.pieces_of()), (9, ([], ["A"])))

    def test_a_piece_that_was_gone_before_keeps_its_price_without_any_stock(self):
        self.purchase(self.line("10.00", pieces=[{"serial_number": "A"}]), currency="USD")
        self.purchase(self.line("99.00"))
        Piece.objects.update(gone_at="2026-01-01T00:00Z")
        self.set_quantity(0)
        disposal = self.dispose(pieces=[str(Piece.objects.get().pk)])
        self.assertEqual(disposal["purchase"], [amount("10.00", "USD")])
        self.assertEqual(self.value_again(disposal).json()["purchase"], [amount("10.00", "USD")])

    def test_an_article_of_another_inventory_is_refused(self):
        other = Inventory.objects.create(name="Other")
        foreign = InventoryEntry.objects.create(name="Foreign", inventory=other, type="article", quantity=3)
        self.assertError(self.post(entry=foreign), 409, "purchases_article_gone")
        foreign.refresh_from_db()
        self.assertEqual((foreign.quantity, Disposal.objects.count()), (3, 0))

    def test_a_deleted_article_keeps_its_disposals(self):
        self.purchase(self.line("10.00", pieces=[{"serial_number": "A"}]))
        piece = Piece.objects.get()
        disposal = self.dispose(pieces=[str(piece.pk)])
        piece.serial_number = "A-1"
        piece.save()
        self.article.delete()
        [left] = self.disposals()
        self.assertEqual((left["entry"], left["entry_name"], left["stock"]), (None, "Clamp", None))
        self.assertEqual((left["pieces"][0]["serial_number"], left["purchase"]), ("A-1", [amount("10.00")]))
        self.assertError(self.value_again(disposal), 409, "purchases_article_gone")
        self.assertEqual(self.undo(disposal).status_code, 204)
        self.assertEqual(DisposedPiece.objects.count(), 0)

    def test_an_article_that_moved_belongs_to_others(self):
        disposal = self.dispose()
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.elsewhere, name="Secret")
        [left] = self.disposals()
        self.assertEqual((left["entry"], left["entry_name"], left["stock"]), (None, "Clamp", None))
        self.undo(disposal)
        self.assertEqual(self.quantity(), 9)

    def test_the_list_has_filters_and_pages(self):
        for index in range(3):
            self.dispose(reason="broken" if index else "lost", disposed_on=f"2026-05-0{index + 1}")
        self.assertEqual([row["disposed_on"][-1] for row in self.disposals()], ["3", "2", "1"])
        self.assertEqual([row["reason"] for row in self.disposals(query="?reason=lost")], ["lost"])
        self.assertEqual(self.call(self.viewer, "get", f"{self.base}disposals/?reason=x").status_code, 400)
        with mock.patch("modules.purchases.views.PAGE_SIZE", 2):
            self.assertEqual(len(self.disposals()), 2)
            self.assertEqual(len(self.disposals(query="?page=2")), 1)


class ReportOfDisposalsTests(DisposalsTestCase):
    period: ClassVar = {"disposed_from": "2026-05-01", "disposed_to": "2026-05-31"}

    def report(self, user=None, **query):
        client = APIClient()
        client.force_authenticate(user or self.viewer)
        return client.get(f"/api/purchases/{self.base}report/", {"file": "disposals", **self.period, **query})

    def table(self, **query):
        response = self.report(**query)
        self.assertEqual(response.status_code, 200, response.content)
        lines = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        end = lines.index([])
        return [dict(zip(lines[0], line, strict=True)) for line in lines[1:end]], [line for [line] in lines[end + 1:]]

    def test_the_period_with_values_and_sums(self):
        self.purchase(self.line("10.00"), self.line("40.00", entry=self.entry("Saw")))
        saw = InventoryEntry.objects.get(name="Saw")
        self.dispose(disposed_on="2026-04-30")
        self.dispose(disposed_on="2026-05-31", entry=saw, received="25.00")
        self.dispose(2, disposed_on="2026-05-01", reason="given_away")
        self.dispose(disposed_on="2026-06-01")
        rows, sentences = self.table()
        self.assertEqual(
            [[row[key] for key in ("Date", "Reason", "Article", "Pieces", "Value", "Received")] for row in rows],
            [["2026-05-01", "Given away", "Clamp", "2", "20.00", ""], ["2026-05-31", "Stolen", "Saw", "1", "40.00", "25.00"]],
        )
        self.assertIn("Value of the disposed pieces: 60.00\u00a0EUR", sentences)
        self.assertIn("Received for them: 25.00\u00a0EUR", sentences)
        self.assertIn("1 disposal whose value is only partly known or estimated, see its notes.", sentences)

    def test_notes_and_recipients_only_if_wanted(self):
        self.dispose(note="=Case 7", recipient="Neighbour")
        for query, note, recipient in (
            ({}, False, False), ({"notes": True}, True, False), ({"recipients": True}, False, True),
            ({"notes": True, "recipients": True}, True, True),
        ):
            text = self.report(**query).content.decode("utf-8-sig")
            self.assertEqual(("Case 7" in text, "Neighbour" in text), (note, recipient), query)
            self.assertEqual(("Note," in text or ",Note\r" in text, "Recipient" in text), (note, recipient), query)
        self.assertEqual(self.table(notes=True)[0][0]["Note"], "'=Case 7")

    def test_the_replacement_value(self):
        self.replace("30.00", currency="CHF")
        self.dispose(2)
        self.dispose(entry=self.entry("Saw"))
        rows, sentences = self.table(value="replacement")
        self.assertEqual([(row["Value"], row["Currency"]) for row in rows], [("60.00", "CHF"), ("", "")])
        self.assertIn("1 disposal of unknown value. It isn’t in the total.", sentences)

    def test_one_area_as_it_was_then(self):
        garage, attic = (self.entry(name, entry_type="area") for name in ("Garage", "Attic"))
        saw = self.entry("Saw", garage)
        self.dispose()
        self.dispose(entry=saw)
        InventoryEntry.objects.filter(pk=saw.pk).update(parent=attic)
        self.assertEqual([row["Article"] for row in self.table(area=garage.pk)[0]], ["Saw"])
        self.assertEqual(self.table(area=attic.pk)[0], [])
        InventoryEntry.objects.get(pk=garage.pk).delete()
        [row] = [row for row in self.table()[0] if row["Article"] == "Saw"]
        self.assertEqual(row["Place"], "Garage")

    def test_the_pdf_has_them_only_with_a_period(self):
        def pages(**query):
            response = self.report(file="pdf", **query)
            self.assertEqual((response.status_code, response["Content-Type"]), (200, "application/pdf"))
            return len(response.content)

        for index in range(30):
            self.dispose(quantity=1, received="1.00", note="N" * 2000, recipient="مثقاب", disposed_on=f"2026-05-{index + 1:02}")
        for language in LANGUAGES:
            self.assertGreater(pages(language=language, notes=True), pages(language=language) + 1000)
        client = APIClient()
        client.force_authenticate(self.viewer)
        without = client.get(f"/api/purchases/{self.base}report/", {"file": "pdf"})
        self.assertLess(len(without.content), pages())

    def test_one_disposal_never_fills_more_than_a_page(self):
        for wide in "W电":
            row = DisposalRow(
                day=date(2026, 1, 1), reason="stolen", name=wide * 255, place=[wide * 255] * 3,
                serial_numbers=[wide * 100] * 25, pieces=3, amounts={"EUR": Decimal(5)}, notes=list(Note),
                received={"EUR": Decimal(5)}, note=wide * 2000, recipient=wide * 200,
            )
            report = Report("Home", Options(period=(date(2026, 1, 1), date(2026, 2, 1))), date(2026, 3, 1), disposals=[row])
            self.assertTrue(report_pdf(report, Texts("de")).startswith(b"%PDF-"))

    def test_wrong_periods_are_refused(self):
        for period in (
            {"disposed_from": "", "disposed_to": ""}, {"disposed_from": "2026-06-01"}, {"disposed_to": "x"},
        ):
            self.assertEqual(self.report(**period).status_code, 400, period)
        client = APIClient()
        client.force_authenticate(self.viewer)
        for query in ({"file": "disposals"}, {"file": "pdf", "disposed_from": "2026-01-01"}):
            self.assertEqual(client.get(f"/api/purchases/{self.base}report/", query).status_code, 400, query)


class DisposalAccessTests(DisposalsTestCase):
    SECRETS = ("Neighbour", "Case 7", "12.34", "98.76", "stolen", "disposal")

    def setUp(self):
        super().setUp()
        self.garage = self.entry("Garage", entry_type="area")
        InventoryEntry.objects.filter(pk=self.article.pk).update(parent=self.garage)
        self.article.refresh_from_db()
        self.purchase(self.line("12.34", pieces=[{"serial_number": "A"}]))
        self.disposal = self.dispose(
            recipient="Neighbour", note="Case 7", received="98.76", pieces=[str(Piece.objects.get().pk)],
        )

    def assertSilent(self, text):
        for secret in self.SECRETS:
            self.assertNotIn(secret, without_times(text))

    def test_what_each_level_may_do(self):
        for user, status in ((self.member, 403), (self.viewer, 403), (self.recorder, 201), (self.owner, 201)):
            self.assertEqual(self.post(user=user).status_code, status, user.username)
        for user, status in ((self.stranger, 404), (self.member, 404), (self.viewer, 403)):
            for response in (
                self.change(self.disposal, user, note="x"), self.undo(self.disposal, user), self.value_again(self.disposal, user),
            ):
                self.assertEqual(response.status_code, status, user.username)
                self.assertSilent(response.content.decode())
        self.assertEqual(self.post(user=self.stranger).status_code, 404)
        self.assertEqual(self.call(self.stranger, "get", f"{self.base}disposals/").status_code, 404)

    def test_members_without_access_learn_nothing(self):
        self.assertError(self.call(self.member, "get", f"{self.base}disposals/"), 403, "purchases_access_required")
        self.assertNotIn("disposals", self.card(self.member))
        client = APIClient()
        client.force_authenticate(self.member)
        for file in ("pdf", "csv", "disposals"):
            response = client.get(
                f"/api/purchases/{self.base}report/",
                {"file": file, "disposed_from": "2026-01-01", "disposed_to": "2026-12-31", "notes": True},
            )
            self.assertError(response, 403, "purchases_access_required")
        for path in (
            "/api/dashboard/", f"/api/entries/{self.article.pk}/", f"/api/entries/{self.article.pk}/pieces/",
            f"/api/entries/?inventory={self.inventory.pk}", f"/api/search/?q=Clamp&inventory={self.inventory.pk}",
            "/api/notifications/",
        ):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertSilent(response.content.decode())

    def test_administrators_and_api_keys_learn_nothing(self):
        admin = self.new_user("admin", self.inventory)
        admin.is_superuser = admin.is_staff = True
        admin.save()
        self.assertError(self.call(admin, "get", f"{self.base}disposals/"), 403, "purchases_access_required")
        _, key = UserAPIKey.objects.create_key(name="key", user=self.owner)
        for path in (f"{self.base}disposals/", f"{self.base}report/?file=csv"):
            response = APIClient().get(f"/api/purchases/{path}", headers={"Authorization": f"Api-Key {key}"})
            self.assertIn(response.status_code, (401, 403))

    def test_the_export_of_an_inventory_does_not_have_them(self):
        # There they would be in a file that other members get too.
        for user in (self.member, self.owner):
            with generate_inventory_csv_export(self.inventory, user) as file:
                self.assertNotIn(b"disposals", file.read())

    def test_public_pages_do_not_have_them(self):
        InstanceSettings.objects.update(enabled_modules=["purchases", "publicpage", "collections"])
        member = APIClient()
        member.force_authenticate(self.owner)
        member.put(f"/api/publicpage/entries/{self.article.pk}/", {"note": "Hello"}, format="json")
        collection = Collection.objects.create(inventory=self.inventory, name="Tools", owner=self.owner)
        CollectionEntry.objects.create(collection=collection, entry=self.article)
        member.put(f"/api/collections/{collection.pk}/public/")
        collection.refresh_from_db()
        for path in (
            f"/api/publicpage/scan/{self.inventory.identifier}/{self.article.identifier}/",
            f"/api/collections/public/{collection.public_token}/",
        ):
            response = APIClient().get(path)
            self.assertEqual(response.status_code, 200)
            self.assertSilent(response.content.decode())

    def test_the_tools_of_the_ai_chat_and_mcp_do_not_know_them(self):
        """Not even for the owner."""
        article = str(self.article.pk)
        calls = [
            ("search_entries", {"query": "Clamp"}), ("get_entry", {"identifier": article}),
            ("get_entry", {"identifier": str(self.garage.pk)}), ("list_contents", {"identifier": str(self.garage.pk)}),
            ("update_entry", {"identifier": article, "name": "Big clamp", "quantity": 2}),
            ("delete_entry", {"identifier": article}),
        ]
        tools = {tool["function"]["name"] for tool in inventory_tool_specs()}
        self.assertSilent(json.dumps(inventory_tool_specs()))
        for tool, arguments in calls:
            if tool in tools:
                self.assertSilent(json.dumps(execute_inventory_tool(self.inventory, self.owner, tool, arguments)))
        # Deleting the article through a tool keeps what was disposed of.
        self.assertEqual([row["entry_name"] for row in self.disposals()], ["Clamp"])

    def test_deleting_the_inventory_deletes_them(self):
        self.inventory.delete()
        self.assertEqual((Disposal.objects.count(), DisposedPiece.objects.count()), (0, 0))

    def test_the_day_is_the_one_that_was_entered(self):
        self.assertEqual(Disposal.objects.get().disposed_on, date(2026, 5, 4))


class HistoryTests(DisposalsTestCase):
    """The history of the entry has the stock and who changed it, and nothing that says it was a purchase."""

    def test_every_change_of_the_stock_has_its_person(self):
        purchase = self.purchase(self.line("50.00", quantity=5, kind="stock"), shop="Secret shop")
        returned = self.give_back(purchase, quantity=2, refund="20.00", note="Secret note")
        self.call(self.recorder, "delete", f"returns/{returned}/")
        self.undo(self.dispose(3, note="Secret note"))
        client = APIClient()
        client.force_authenticate(self.member)
        response = client.get(f"/api/entries/{self.article.pk}/history/")
        rows = response.json()["results"][::-1]
        self.assertEqual(
            [(change["before"], change["after"]) for row in rows for change in row["changes"]],
            [(10, 15), (15, 13), (13, 15), (15, 12), (12, 15)],
        )
        self.assertEqual({(row["user"], row["source"], row["kind"]) for row in rows}, {("recorder", "app", "entry_quantity_changed")})
        for private in ("Secret", "50.00", "purchase", "stolen"):
            self.assertNotIn(private, response.content.decode())

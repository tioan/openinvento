"""Pieces in the history of entries: recorded, edited, gone, back and deleted, also when the stock stays the same."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory import entry_events
from inventory.models import CategoryField, EntryHistory, Piece
from inventory.pieces import add_pieces, change_stock, locked_entries

from .tests_history import HistoryTestCase


def about(label, before, after, field="piece"):
    return {"field": field, "label": label, "before": before, "after": after}


class PieceHistoryTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        self.events = []
        entry_events.register_entry_event_handler("test_pieces", self.events.append)
        self.addCleanup(entry_events._handlers.pop, "test_pieces")

    def request(self, method, url, status, data=None):
        response = getattr(self.client, method)(url, data, format="json")
        self.assertEqual(response.status_code, status, response.content)

    def add(self, *numbers, entry=None, **options):
        pieces = [number if isinstance(number, dict) else {"serial_number": number} for number in numbers]
        self.request("post", f"/api/entries/{(entry or self.screws).pk}/pieces/", 201, {"pieces": pieces, **options})
        self.events.clear()

    def piece(self, number):
        return Piece.objects.get(serial_number=number)

    def test_recorded(self):
        self.add("A1", {"note": "blue sticker"})
        self.assertEqual(self.rows()[0], ("updated", [about("A1", False, True), about("blue sticker", False, True)]))
        self.assertEqual(len(self.rows()), 1)

    def test_recorded_with_more_stock_is_one_change(self):
        self.patch(self.screws, quantity=0)
        self.add("A1", raise_stock=True)
        kind, changes = self.rows()[0]
        self.assertEqual(kind, "quantity_changed")
        self.assertCountEqual(changes, [{"field": "quantity", "before": 0, "after": 1}, about("A1", False, True)])
        self.assertEqual(len(self.rows()), 2)

    def test_the_first_piece_takes_the_field_over(self):
        field = CategoryField.objects.filter(category__inventory=self.inventory, key="serial_number").first()
        self.patch(self.screws, category=field.category_id)
        self.screws.field_values.create(field=field, value="F7")
        self.add("A1", take_field=True)
        kind, changes = self.rows()[0]
        self.assertEqual(kind, "updated")
        self.assertCountEqual(changes, [
            about("F7", False, True), about("A1", False, True), about(field.label, "F7", None, "field_value"),
        ])

    def test_edited(self):
        self.add("A1")
        url = f"/api/pieces/{self.piece('A1').pk}/"
        self.request("patch", url, 200, {"serial_number": "B2"})
        self.assertEqual(self.rows()[0], ("updated", [about("B2", "A1", "B2", "piece_serial_number")]))
        self.request("patch", url, 200, {"note": "scratched"})
        self.assertEqual(self.rows()[0], ("updated", [about("B2", "", "scratched", "piece_note")]))
        self.request("patch", url, 200, {"serial_number": "", "note": "red"})
        self.assertEqual(self.rows()[0], ("updated", [
            about("red", "B2", "", "piece_serial_number"), about("red", "scratched", "red", "piece_note"),
        ]))
        # Nothing changed, nothing to tell.
        count = len(self.rows())
        self.request("patch", url, 200, {"note": "red"})
        self.assertEqual(len(self.rows()), count)

    def test_gone_and_back_with_the_stock(self):
        self.add("A1", "A2")
        url = f"/api/pieces/{self.piece('A1').pk}"
        self.request("post", f"{url}/gone/", 200, {})
        self.assertEqual(self.rows()[0], ("quantity_changed", [
            {"field": "quantity", "before": 5, "after": 4}, about("A1", True, False, "piece_in_stock"),
        ]))
        self.request("post", f"{url}/back/", 200, {})
        self.assertEqual(self.rows()[0], ("quantity_changed", [
            {"field": "quantity", "before": 4, "after": 5}, about("A1", False, True, "piece_in_stock"),
        ]))
        self.assertEqual([event.kind for event in self.events], ["entry_quantity_changed"] * 2)

    def test_gone_and_back_without_the_stock(self):
        self.add("A1")
        url = f"/api/pieces/{self.piece('A1').pk}"
        self.request("post", f"{url}/gone/", 200, {"change_stock": False})
        self.assertEqual(self.rows()[0], ("updated", [about("A1", True, False, "piece_in_stock")]))
        self.request("post", f"{url}/back/", 200, {"change_stock": False})
        self.assertEqual(self.rows()[0], ("updated", [about("A1", False, True, "piece_in_stock")]))

    def test_gone_with_the_form_of_the_article(self):
        self.add("A1", "A2")
        self.patch(self.screws, name="Bolts", quantity=4, gone_pieces=[str(self.piece("A2").pk)])
        rows = dict(self.rows()[:2])
        self.assertEqual(rows["updated"], [{"field": "name", "before": "Screws", "after": "Bolts"}])
        self.assertEqual(rows["quantity_changed"], [
            {"field": "quantity", "before": 5, "after": 4}, about("A2", True, False, "piece_in_stock"),
        ])

    def test_gone_together_with_a_move_to_another_inventory(self):
        self.add("A1")
        cabin = self.make_inventory("Cabin", self.anna)
        self.patch(self.screws, inventory=str(cabin.pk), parent=None, gone_pieces=[str(self.piece("A1").pk)])
        arrived = [change for row in self.inventory_history(cabin)["results"] for change in row["changes"]]
        self.assertEqual(
            [change for change in arrived if change["field"].startswith("piece")],
            [about("A1", True, False, "piece_in_stock")],
        )

    def test_deleted(self):
        self.add("A1", "A2")
        self.request("delete", f"/api/pieces/{self.piece('A1').pk}/", 204)
        self.assertEqual(self.rows()[0], ("updated", [about("A1", True, False)]))
        self.assertEqual(self.rows()[0][1][0]["field"], "piece")

    def test_only_what_changed_is_stored(self):
        self.add("A1", "A2", "A3")
        piece = self.piece("A2")
        self.request("post", f"/api/pieces/{piece.pk}/gone/", 200, {})
        before, after = EntryHistory.objects.latest("pk").changes["pieces"]
        self.assertEqual((list(before), list(after)), ([str(piece.pk)], [str(piece.pk)]))

    def test_an_error_leaves_no_trace(self):
        self.add("A1")
        count = len(self.rows())
        self.request("post", f"/api/pieces/{self.piece('A1').pk}/back/", 400, {})
        self.assertEqual(len(self.rows()), count)

    def test_the_functions_modules_use(self):
        with locked_entries([self.screws.pk]) as entries:
            [piece] = add_pieces(entries[self.screws.pk], [{"serial_number": "A1"}])
            change_stock(entries[self.screws.pk], -3, gone=[piece.pk])
        self.assertEqual([kind for kind, _ in self.rows()], ["quantity_changed", "updated"])
        self.assertEqual(self.rows()[0][1][1], about("A1", True, False, "piece_in_stock"))

    def test_a_change_of_the_stock_alone_does_not_ask_for_the_pieces(self):
        self.add("A1")
        with locked_entries([self.screws.pk]) as entries, CaptureQueriesContext(connection) as queries:
            change_stock(entries[self.screws.pk], -1)
        self.assertEqual([query["sql"] for query in queries if "inventory_piece" in query["sql"]], [])
        self.assertEqual([event.changes for event in self.events], [{"quantity": (5, 4)}])

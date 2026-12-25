"""The tools of the AI chat, which MCP uses too, know nothing of a stocktake. What they change while one is running has to
end up in it like a change on the page."""

from inventory.models import InventoryEntry, Piece
from modules.ai_assistant.inventory_tools import execute_inventory_tool
from modules.loans.tests.simultaneous import run_simultaneously

from ..correcting import count
from ..models import Stocktake
from .tests_missing import MissingTestCase


class ToolTests(MissingTestCase):
    def tool(self, tool, entry=None, **arguments):
        if entry is not None:
            arguments["identifier"] = str(entry.pk)
        return execute_inventory_tool(self.inventory, self.ben, tool, arguments)

    def test_moving_out_of_the_place_and_back(self):
        self.tool("update_entry", self.box, parent=str(self.attic.pk))
        self.assertEqual(self.names(state="moved_away"), ["Box", "Inner box", "Screw"])
        self.tool("update_entry", self.box, parent=str(self.shelf.pk))
        self.assertEqual(self.names(state="open"), ["Box", "Drill", "Inner box", "Screw"])

    def test_moving_on_what_the_stocktake_has_moved(self):
        self.move(self.drill, self.box)
        self.tool("update_entry", self.drill, parent=str(self.attic.pk))
        line = self.line(self.drill)
        self.assertEqual((line["state"], line["now"]["path"]), ("found", ["Attic"]))
        self.assertEqual(self.move(self.drill, self.shelf, expected=self.box, status=409)["code"], "entry_moved_meanwhile")
        self.assertEqual(self.parent(self.drill), self.attic)

    def test_changing_the_stock_before_and_after_a_count(self):
        self.tool("change_stock", self.screw, change=-2)
        self.assertEqual(self.line(self.screw)["now"]["quantity"], 6)
        # The page still shows eight.
        self.assertEqual(self.count(self.screw, 5, expected=8, status=409)["code"], "stocktake_stock_changed")
        self.assertEqual(self.count(self.screw, 5, expected=6)["line"]["count"]["change"], -1)
        self.tool("change_stock", self.screw, change=3)
        self.assertEqual(self.line(self.screw)["count"]["counted"], 5)
        # Only the count is taken back, the three stay.
        self.undo_count(self.screw)
        self.assertEqual(self.stock(self.screw), 9)

    def test_setting_the_stock_after_a_count(self):
        self.count(self.screw, 5)
        self.tool("update_entry", self.screw, quantity=1)
        self.undo_count(self.screw)
        self.assertEqual(self.stock(self.screw), 4)

    def test_using_up_and_refilling(self):
        self.tool("change_stock", self.drill, change=-1)
        self.assertEqual(self.line(self.drill)["state"], "out_of_stock")
        self.tool("change_stock", self.drill, change=1)
        self.assertEqual(self.line(self.drill)["state"], "open")

    def test_refilling_what_was_lost(self):
        self.missing("lost", self.screw)
        self.tool("change_stock", self.screw, change=2)
        self.assertEqual(self.line(self.screw)["state"], "lost")
        self.undo_lost(self.screw)
        self.assertEqual(self.stock(self.screw), 10)

    def test_a_piece_of_a_count_stays_gone(self):
        pieces = [Piece.objects.create(entry=self.screw, serial_number=number) for number in ("A1", "B2")]
        self.count(self.screw, 7, gone=[str(pieces[0].pk)])
        self.tool("change_stock", self.screw, change=1)
        self.assertEqual(list(Piece.objects.filter(entry=self.screw, gone_at=None)), [pieces[1]])

    def test_creating_in_the_place(self):
        self.tool("create_entries", entries=[
            {"ref": "tin", "name": "Tin", "entry_type": "box", "parent": str(self.shelf.pk)},
            {"ref": "nail", "name": "Nail", "entry_type": "article", "parent_ref": "tin", "quantity": 20},
        ])
        created = self.tool("create_entry", name="Glue", entry_type="article", parent=str(self.shelf.pk))
        self.assertEqual(self.names(), ["Box", "Drill", "Inner box", "Screw"])
        glue = InventoryEntry.objects.get(pk=created["uuid"])
        result = self.found(glue, InventoryEntry.objects.get(name="Nail"), seen_in=self.shelf)["results"]
        self.assertEqual([(one["line"]["expected"], one["elsewhere"]) for one in result], [(False, False)] * 2)

    def test_deleting(self):
        self.found(self.drill)
        for entry in (self.drill, self.box):
            self.assertEqual(self.tool("delete_entry", entry), {"deleted": True, "name": entry.name})
        self.assertEqual(self.names(state="deleted"), ["Box", "Inner box", "Screw"])
        self.assertEqual(self.names(state="found"), ["Drill"])
        self.act("finish")
        self.assertEqual(self.names(state="missing"), [])

    def test_deleting_the_place(self):
        self.tool("delete_entry", self.basement)
        self.assertEqual(self.names(state="deleted"), ["Box", "Drill", "Inner box", "Screw"])
        self.act("finish")

    def test_taking_some_while_somebody_counts(self):
        results, stock = run_simultaneously(
            lambda: self.tool("change_stock", self.screw, change=-2)["quantity"],
            lambda: count(Stocktake.objects.get(pk=self.stocktake), self.screw.pk, 5, self.anna).line.quantity_change,
            afterwards=lambda: InventoryEntry.objects.get(pk=self.screw.pk).quantity,
        )
        # Whoever was first, the stock and the change of the count fit together.
        self.assertIn((*results, stock), [(6, -1, 5), (3, -3, 3)])

from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from account_auth.models import InstanceSettings
from inventory.models import EntryHistory, InventoryEntry, Piece
from inventory.pieces import locked_entries, mark_back
from modules.loans.models import Loan, Reservation
from modules.loans.tests.simultaneous import run_simultaneously
from openinvento.api_errors import ApiException

from ..correcting import count, move
from ..models import Line, Stocktake
from .tests_stocktake import StocktakeTestCase


class CorrectingTestCase(StocktakeTestCase):
    def move(self, entry, parent, status=200, user=None, **data):
        if "expected" in data:
            expected = data.pop("expected")
            data["expected_parent"] = expected and str(expected.pk)
        return self.act("move", {"entry": str(entry.pk), "parent": parent and str(parent.pk), **data}, user, status)

    def count(self, entry, counted, previous=None, status=200, user=None, **data):
        return self.act("count", {"entry": str(entry.pk), "counted": counted, "previous": previous, **data}, user, status)

    def undo_count(self, entry, status=200):
        return self.act("count/undo", {"entry": str(entry.pk)}, status=status)

    def stock(self, entry):
        return InventoryEntry.objects.get(pk=entry.pk).quantity

    def parent(self, entry):
        return InventoryEntry.objects.get(pk=entry.pk).parent


class MoveTests(CorrectingTestCase):
    def setUp(self):
        super().setUp()
        self.start(self.shelf)

    def test_what_was_scanned_in_another_place(self):
        self.assertTrue(self.found(self.drill, seen_in=self.box)["results"][0]["elsewhere"])
        line = self.move(self.drill, self.box, expected=self.shelf, user=self.ben)["line"]
        self.assertEqual(self.parent(self.drill), self.box)
        self.assertEqual((line["elsewhere"], line["now"]["path"]), (False, ["Basement", "Shelf", "Box"]))
        moved = line["moved"]
        self.assertEqual((moved["from_name"], moved["to_name"], moved["by"]["name"]), ("Shelf", "Box", "ben"))
        history = EntryHistory.objects.filter(entry_uuid=self.drill.pk).latest("pk")
        self.assertEqual((history.kind, history.user), ("entry_moved", self.ben))

    def test_undo_goes_back_to_where_it_was_before(self):
        self.found(self.drill, seen_in=self.box)
        self.move(self.drill, self.box)
        self.assertEqual(self.move(self.drill, self.inner)["line"]["moved"]["from_name"], "Shelf")
        line = self.move(self.drill, self.shelf, expected=self.inner)["line"]
        # It was seen in the inner box last, and doesn't belong there any more.
        self.assertEqual((line["moved"], line["elsewhere"]), (None, True))
        self.assertEqual(self.parent(self.drill), self.shelf)

    def test_a_loose_article_goes_into_a_box_and_back(self):
        moved = self.move(self.loose, self.box)["line"]
        self.assertEqual((moved["expected"], moved["moved"]["from"], moved["moved"]["from_name"]), (False, None, ""))
        self.assertIsNone(self.move(self.loose, None, expected=self.box)["line"]["moved"])
        self.assertIsNone(self.parent(self.loose))

    def test_somebody_moved_it_outside_of_the_stocktake_in_between(self):
        self.move(self.drill, self.box)
        InventoryEntry.objects.filter(pk=self.drill.pk).update(parent=self.attic)
        self.assertEqual(self.move(self.drill, self.shelf, expected=self.box, status=409)["code"], "entry_moved_meanwhile")
        self.assertEqual(self.move(self.drill, self.inner)["line"]["moved"]["from_name"], "Attic")

    def test_sent_twice(self):
        for _ in range(2):
            line = self.move(self.drill, self.box, expected=self.shelf)["line"]
            self.assertEqual((line["moved"]["from_name"], line["moved"]["to_name"]), ("Shelf", "Box"))
        self.assertEqual(EntryHistory.objects.filter(entry_uuid=self.drill.pk, kind="entry_moved").count(), 1)

    def test_it_is_ticked_off_with_it_and_stays_so_until_it_is_undone(self):
        self.move(self.drill, self.box)
        line = self.line(self.drill)
        self.assertEqual((line["state"], line["found_how"], line["found_by"]["name"]), ("found", "hand", "anna"))
        self.assertEqual(self.act("not-found", {"entry": str(self.drill.pk)}, status=409)["code"], "stocktake_undo_first")
        self.move(self.drill, self.shelf)
        self.act("not-found", {"entry": str(self.drill.pk)})

    def test_a_box_takes_its_contents_along(self):
        first = self.lines()
        chest = self.entry("Chest", "box", self.attic)
        self.entry("Rope", parent=chest)
        self.move(chest, self.shelf)
        answer = self.lines(first["as_of"])
        self.assertTrue(answer["full"])
        # What came along joins the list only when it is scanned.
        self.assertEqual(self.names(expected=False), ["Chest"])

    def test_what_is_refused(self):
        theirs = self.entry("Theirs", "area", inventory=self.other_inventory)
        for entry, parent, status, code in (
            (self.box, self.inner, 400, "parent_not_allowed"), (self.box, self.box, 400, "parent_not_allowed"),
            (self.box, self.lamp, 400, "parent_not_allowed"), (self.drill, theirs, 400, "invalid_parameter"),
            (self.shelf, self.attic, 400, "stocktake_entry_not_found"), (self.attic, None, 400, "stocktake_entry_not_found"),
        ):
            with self.subTest(f"{entry} to {parent}"):
                self.assertEqual(self.move(entry, parent, status)["code"], code)
        # Nothing of it is left, also no tick.
        self.assertEqual(self.names(state="open"), ["Box", "Drill", "Inner box", "Screw"])


class CountTests(CorrectingTestCase):
    modules = ("stocktake", "loans")

    def setUp(self):
        super().setUp()
        self.start(self.shelf)

    def test_whose_number_is_asked(self):
        InventoryEntry.objects.filter(pk=self.lamp.pk).update(stock_tracking=True)
        results = self.found(self.screw, self.drill, self.lamp, self.box)["results"]
        self.assertEqual([result["line"]["now"].get("ask") for result in results], [True, False, True, None])

    def test_something_without_any_stock_is_there(self):
        InventoryEntry.objects.filter(pk=self.drill.pk).update(quantity=0)
        self.assertTrue(self.found(self.drill)["results"][0]["line"]["now"]["ask"])

    def test_counting_changes_the_stock_at_once(self):
        self.found(self.screw)
        line = self.count(self.screw, 6, expected=8, user=self.ben)["line"]
        self.assertEqual(self.stock(self.screw), 6)
        self.assertEqual(
            {key: line["count"][key] for key in ("counted", "lent", "before", "change")},
            {"counted": 6, "lent": 0, "before": 8, "change": -2},
        )
        self.assertEqual((line["count"]["by"]["name"], line["now"]["here"]), ("ben", 6))
        history = EntryHistory.objects.filter(entry_uuid=self.screw.pk).latest("pk")
        self.assertEqual((history.kind, history.user), ("entry_quantity_changed", self.ben))
        line = self.undo_count(self.screw)["line"]
        self.assertEqual((line["count"], line["state"], self.stock(self.screw)), (None, "found", 8))

    def test_what_is_lent_out_is_not_missing(self):
        Loan.objects.create(entry=self.screw, lent_by=self.anna, quantity=3)
        today = timezone.localdate()
        Reservation.objects.create(
            entry=self.screw, reserved_by=self.anna, quantity=1, starts_on=today, ends_on=today + timedelta(days=1),
        )
        now = self.found(self.screw)["results"][0]["line"]["now"]
        self.assertEqual((now["quantity"], now["lent"], now["here"]), (8, 3, 5))
        self.assertEqual(self.count(self.screw, 5, expected=5)["line"]["count"]["change"], 0)
        self.assertEqual(self.stock(self.screw), 8)
        self.count(self.screw, 4, previous=5)
        self.assertEqual(self.stock(self.screw), 7)

    def test_the_stock_changes_in_between(self):
        InventoryEntry.objects.filter(pk=self.screw.pk).update(quantity=7)
        answer = self.count(self.screw, 8, expected=8, status=409)
        self.assertEqual((answer["code"], answer["params"]), ("stocktake_stock_changed", {"expected": 7}))
        self.assertEqual(self.line(self.screw)["state"], "open")
        self.count(self.screw, 6, expected=7)
        # Two are sold after the count. Undoing it keeps that.
        InventoryEntry.objects.filter(pk=self.screw.pk).update(quantity=4)
        self.undo_count(self.screw)
        self.assertEqual(self.stock(self.screw), 5)

    def test_undoing_when_there_is_less_than_was_added(self):
        self.count(self.screw, 10)
        InventoryEntry.objects.filter(pk=self.screw.pk).update(quantity=1)
        answer = self.undo_count(self.screw, status=409)
        self.assertEqual((answer["code"], answer["params"]), ("not_enough_stock", {"quantity": 1}))
        self.assertEqual(self.line(self.screw)["count"]["counted"], 10)

    def test_somebody_else_has_counted_meanwhile(self):
        self.count(self.screw, 5, user=self.ben)
        answer = self.count(self.screw, 3, status=409)
        self.assertEqual((answer["code"], answer["params"]), ("stocktake_counted_meanwhile", {"counted": 5, "name": "ben"}))
        # The rest was somewhere else, so both add up.
        line = self.count(self.screw, 8, previous=5)["line"]
        self.assertEqual((line["count"]["before"], line["count"]["change"], line["count"]["by"]["name"]), (8, 0, "anna"))
        self.assertEqual(self.stock(self.screw), 8)

    def test_sent_twice(self):
        for _ in range(2):
            self.assertEqual(self.count(self.screw, 6, expected=8)["line"]["count"]["change"], -2)
        # Counted again on purpose after something was sold.
        InventoryEntry.objects.filter(pk=self.screw.pk).update(quantity=5)
        self.assertEqual(self.count(self.screw, 6, previous=6, expected=5)["line"]["count"]["change"], -1)
        self.assertEqual(self.stock(self.screw), 6)
        self.undo_count(self.screw)
        self.undo_count(self.screw)
        self.assertEqual(self.stock(self.screw), 7)

    def test_nothing_is_left(self):
        self.count(self.screw, 0)
        line = self.line(self.screw)
        self.assertEqual((line["state"], line["count"]["counted"], self.stock(self.screw)), ("found", 0, 0))

    def test_what_is_refused(self):
        self.assertEqual(self.count(self.box, 1, status=400)["code"], "stock_only_for_articles")
        for wrong in (-1, 1_000_001, "many", None):
            self.count(self.screw, wrong, status=400)
        self.undo_count(self.lamp, status=400)
        self.assertEqual(self.names(state="found"), [])


class PieceTests(CorrectingTestCase):
    def setUp(self):
        super().setUp()
        InventoryEntry.objects.filter(pk=self.drill.pk).update(quantity=3)
        self.pieces = [Piece.objects.create(entry=self.drill, serial_number=number) for number in ("A1", "B2", "C3")]
        self.start(self.shelf)

    def gone(self):
        return sorted(Piece.objects.filter(gone_at__isnull=False).values_list("serial_number", flat=True))

    def ids(self, *indexes):
        return [str(self.pieces[index].pk) for index in indexes]

    def test_which_ones_are_gone(self):
        self.count(self.drill, 1, gone=self.ids(0, 1))
        self.assertEqual((self.gone(), self.stock(self.drill)), (["A1", "B2"], 1))
        # A second count replaces the first one, also its pieces.
        self.count(self.drill, 2, previous=1, gone=self.ids(1))
        self.assertEqual((self.gone(), self.stock(self.drill)), (["B2"], 2))
        self.undo_count(self.drill)
        self.assertEqual((self.gone(), self.stock(self.drill)), ([], 3))

    def test_whoever_does_not_know_leaves_it_out(self):
        self.count(self.drill, 1)
        self.assertEqual((self.gone(), self.stock(self.drill)), ([], 1))

    def test_more_or_other_pieces_than_are_missing(self):
        other = Piece.objects.create(entry=self.lamp, serial_number="D4")
        for counted, gone, code in (
            (3, self.ids(0), "invalid_parameter"), (2, self.ids(0, 1), "invalid_parameter"), (2, [str(other.pk)], "piece_not_found"),
        ):
            self.assertEqual(self.count(self.drill, counted, gone=gone, status=400)["code"], code)
        self.assertEqual((self.gone(), self.stock(self.drill)), ([], 3))

    def back(self, index, status=200):
        return self.act("piece-back", {"entry": str(self.drill.pk), "piece": str(self.pieces[index].pk)}, status=status)

    def test_a_piece_that_is_marked_as_gone_is_there(self):
        Piece.objects.filter(pk=self.pieces[0].pk).update(gone_at=timezone.now())
        for _ in range(2):
            line = self.back(0)["line"]
            self.assertEqual((line["state"], line["count"], line["now"]["quantity"]), ("found", None, 4))
        self.assertEqual(self.gone(), [])

    def test_a_piece_is_there_after_the_count_said_it_was_gone(self):
        self.count(self.drill, 2, gone=self.ids(2))
        line = self.back(2)["line"]
        self.assertEqual((line["count"]["counted"], line["count"]["change"], self.stock(self.drill)), (3, 0, 3))
        self.undo_count(self.drill)
        self.assertEqual((self.gone(), self.stock(self.drill)), ([], 3))

    def test_a_piece_came_back_outside_of_the_stocktake(self):
        self.count(self.drill, 1, gone=self.ids(1, 2))
        with locked_entries([self.drill.pk]) as entries:
            mark_back(entries[self.drill.pk], self.pieces[1].pk)
        self.undo_count(self.drill)
        self.assertEqual((self.gone(), self.stock(self.drill)), ([], 3))

    def test_a_piece_that_was_counted_without_a_number(self):
        Piece.objects.filter(pk=self.pieces[0].pk).update(gone_at=timezone.now())
        self.count(self.drill, 3)
        self.assertEqual(self.back(0)["line"]["count"]["counted"], 3)
        self.assertEqual((self.gone(), self.stock(self.drill)), ([], 3))

    def test_unknown_pieces(self):
        self.pieces[0].delete()
        self.act("piece-back", {"entry": str(self.drill.pk), "piece": str(uuid4())}, status=400)


class CorrectingAccessTests(CorrectingTestCase):
    def requests(self):
        entry = {"entry": str(self.screw.pk)}
        return (
            ("move", {**entry, "parent": str(self.box.pk)}), ("count", {**entry, "counted": 3}), ("count/undo", entry),
            ("piece-back", {**entry, "piece": str(uuid4())}),
        )

    def test_strangers_readers_and_after_the_end(self):
        self.start(self.shelf)
        reader = self.key("read")
        for action, data in self.requests():
            with self.subTest(action):
                self.act(action, data, user=self.stranger, status=404)
                self.act(action, data, client=reader, status=403)
        self.count(self.screw, 6)
        self.move(self.screw, self.box)
        self.act("finish")
        for action, data in self.requests():
            with self.subTest(action):
                self.assertEqual(self.act(action, data, status=409)["code"], "stocktake_finished")
        line = self.line(self.screw)
        self.assertEqual((line["count"]["counted"], line["moved"]["to_name"], line["now"]), (6, "Box", None))

    def test_without_the_module_that_lends(self):
        self.start(self.shelf)
        Loan.objects.create(entry=self.screw, lent_by=self.anna, quantity=3)
        self.assertNotIn("loans", InstanceSettings.get_solo().enabled_modules)
        self.assertEqual(self.line(self.screw)["now"]["here"], 8)


class SimultaneousCorrectingTests(CorrectingTestCase):
    def run_both(self, call, afterwards):
        self.start(self.shelf)
        # Loaded in the thread, like in a request.
        return run_simultaneously(*(
            lambda user=user, value=value: call(Stocktake.objects.get(pk=self.stocktake), value, user)
            for user, value in ((self.anna, 0), (self.ben, 1))
        ), afterwards=afterwards)

    def test_two_people_count_the_same(self):
        results, (stock, counted) = self.run_both(
            lambda stocktake, value, user: count(stocktake, self.screw.pk, 5 + value, user).line.counted,
            lambda: (self.stock(self.screw), Line.objects.get(entry=self.screw).counted),
        )
        refused = [result for result in results if isinstance(result, ApiException)]
        self.assertEqual((len(refused), refused[0].error.code), (1, "stocktake_counted_meanwhile"))
        self.assertEqual((stock, counted), (next(result for result in results if isinstance(result, int)),) * 2)

    def test_two_people_move_the_same(self):
        places = (self.box, self.inner)
        results, (parent, line) = self.run_both(
            lambda stocktake, value, user: move(stocktake, self.drill.pk, places[value].pk, user, self.shelf.pk).line.moved_to,
            lambda: (self.parent(self.drill), Line.objects.get(entry=self.drill)),
        )
        self.assertEqual(sum(isinstance(result, ApiException) for result in results), 1)
        self.assertEqual((line.moved_to, line.moved_from), (parent.pk, self.shelf.pk))

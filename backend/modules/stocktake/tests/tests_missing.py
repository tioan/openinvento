import csv
import io
from uuid import uuid4

from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from inventory.models import EntryHistory, InventoryEntry, Piece
from inventory.pieces import locked_entries, mark_back
from modules.loans.models import Loan
from modules.loans.tests.simultaneous import run_simultaneously
from modules.purchases.models import Disposal, PurchaseAccess, PurchaseSettings
from openinvento.api_errors import ApiException

from ..checking import mark_found
from ..missing import mark_lost
from ..models import Line, Stocktake
from .tests_correcting import CorrectingTestCase


class MissingTestCase(CorrectingTestCase):
    def setUp(self):
        super().setUp()
        self.lost_and_found = self.entry("Not found", "box", self.attic)
        self.start(self.shelf)

    def missing(self, action, *entries, status=200, user=None, **data):
        return self.act(f"missing/{action}", {"entries": [str(entry.pk) for entry in entries], **data}, user, status)

    def move_missing(self, parent, *entries, **data):
        return self.missing("move", *entries, parent=parent and str(parent.pk), **data)

    def undo_lost(self, entry, status=200, user=None):
        return self.act("missing/lost/undo", {"entry": str(entry.pk)}, user, status)


class MoveMissingTests(MissingTestCase):
    def test_it_stays_missing_where_it_was_moved_to(self):
        answer = self.move_missing(self.lost_and_found, self.drill, self.screw, user=self.ben)
        self.assertEqual((len(answer["lines"]), answer["skipped"]), (2, []))
        line = self.line(self.drill)
        self.assertEqual((line["state"], line["found_at"], line["seen_in"]), ("open", None, None))
        self.assertEqual((line["moved"]["from_name"], line["moved"]["to_name"], line["moved"]["by"]["name"]), ("Shelf", "Not found", "ben"))
        self.assertEqual(self.parent(self.drill), self.lost_and_found)
        self.act("finish")
        self.assertEqual((self.line(self.drill)["state"], self.line(self.drill)["moved"]["to_name"]), ("missing", "Not found"))

    def test_moving_it_back_undoes_it(self):
        self.move_missing(self.lost_and_found, self.drill)
        self.move_missing(self.attic, self.drill)
        InventoryEntry.objects.filter(pk=self.drill.pk).update(parent=self.box)
        self.assertEqual(self.move_missing(self.shelf, self.drill, expected_parent=str(self.attic.pk), status=409)["code"], "entry_moved_meanwhile")
        InventoryEntry.objects.filter(pk=self.drill.pk).update(parent=self.attic)
        line = self.move_missing(self.shelf, self.drill, expected_parent=str(self.attic.pk))["lines"][0]
        self.assertEqual((line["moved"], line["state"], self.parent(self.drill)), (None, "open", self.shelf))

    def test_what_is_in_a_missing_box_stays_part_of_it(self):
        self.move_missing(self.lost_and_found, self.box)
        self.assertEqual(self.names(state="open"), ["Box", "Drill", "Inner box", "Screw"])
        # Somebody moves the box on, so that isn't the doing of the stocktake any more.
        InventoryEntry.objects.filter(pk=self.box.pk).update(parent=self.attic)
        self.assertEqual(self.names(state="moved_away"), ["Box", "Inner box", "Screw"])

    def test_the_target_can_be_among_them(self):
        self.move_missing(self.inner, self.drill, self.inner)
        self.assertEqual((self.parent(self.drill), self.parent(self.inner)), (self.inner, self.box))

    def test_it_is_found_afterwards(self):
        self.move_missing(self.lost_and_found, self.drill)
        result = self.found(self.drill, seen_in=self.shelf)["results"][0]
        self.assertEqual((result["elsewhere"], result["already"]), (True, False))
        # The move is older than the tick, so the tick can be taken back alone.
        self.assertEqual(self.act("not-found", {"entry": str(self.drill.pk)})["line"]["state"], "open")
        self.found(self.drill, seen_in=self.shelf)
        self.assertIsNone(self.move(self.drill, self.shelf)["line"]["moved"])

    def test_only_what_is_still_open(self):
        self.found(self.drill)
        InventoryEntry.objects.filter(pk=self.inner.pk).update(parent=self.attic)
        answer = self.move_missing(self.lost_and_found, self.drill, self.inner, self.box)
        self.assertEqual(sorted(answer["skipped"]), sorted([str(self.drill.pk), str(self.inner.pk)]))
        self.assertEqual({line["name"]: line["state"] for line in answer["lines"]}, {
            "Drill": "found", "Inner box": "moved_away", "Box": "open",
        })
        self.assertEqual(self.parent(self.drill), self.shelf)

    def test_what_is_refused(self):
        theirs = self.entry("Theirs", "area", inventory=self.other_inventory)
        for entries, parent, code in (
            ((self.drill, self.box), self.inner, "parent_not_allowed"), ((self.drill,), theirs, "invalid_parameter"),
            ((self.lamp,), self.attic, "stocktake_entry_not_found"),
        ):
            with self.subTest(code):
                self.assertEqual(self.move_missing(parent, *entries, status=400)["code"], code)
        # All or nothing.
        self.assertEqual(self.parent(self.drill), self.shelf)


class LostTests(MissingTestCase):
    modules = ("stocktake", "loans")

    def test_the_stock_is_gone_and_comes_back(self):
        pieces = [Piece.objects.create(entry=self.screw, serial_number=number) for number in ("A1", "B2")]
        line = self.missing("lost", self.screw, user=self.ben)["lines"][0]
        self.assertEqual((line["state"], line["now"]["quantity"], line["count"]), ("lost", 0, None))
        self.assertEqual((line["lost"]["pieces"], line["lost"]["by"]["name"]), (8, "ben"))
        self.assertEqual(Piece.objects.filter(entry=self.screw, gone_at=None).count(), 0)
        history = EntryHistory.objects.filter(entry_uuid=self.screw.pk).latest("pk")
        self.assertEqual((history.kind, history.user), ("entry_quantity_changed", self.ben))
        # One came back in another way, that isn't added twice.
        with locked_entries([self.screw.pk]) as entries:
            mark_back(entries[self.screw.pk], pieces[0].pk)
        line = self.undo_lost(self.screw)["lines"][0]
        self.assertEqual((line["state"], line["lost"], self.stock(self.screw)), ("open", None, 8))
        self.assertEqual(Piece.objects.filter(entry=self.screw, gone_at=None).count(), 2)

    def test_what_is_lent_out_is_not_lost(self):
        Piece.objects.create(entry=self.screw, serial_number="A1")
        Loan.objects.create(entry=self.screw, lent_by=self.anna, quantity=3)
        line = self.missing("lost", self.screw)["lines"][0]
        self.assertEqual((line["state"], line["lost"]["pieces"], self.stock(self.screw)), ("lost", 5, 3))
        # It may be the one that is lent out.
        self.assertTrue(Piece.objects.filter(entry=self.screw, gone_at=None).exists())

    def test_sent_twice_and_undone_twice(self):
        for _ in range(2):
            answer = self.missing("lost", self.screw)
            self.assertEqual((answer["skipped"], self.stock(self.screw)), ([], 0))
        for _ in range(2):
            self.undo_lost(self.screw)
            self.assertEqual(self.stock(self.screw), 8)

    def test_more_recorded_pieces_than_stock(self):
        for number in ("A1", "B2"):
            Piece.objects.create(entry=self.drill, serial_number=number)
        self.missing("lost", self.drill)
        self.assertEqual((self.stock(self.drill), Piece.objects.filter(gone_at=None).count()), (0, 2))

    def test_somebody_deletes_what_is_lost(self):
        self.missing("lost", self.screw)
        InventoryEntry.objects.filter(pk=self.screw.pk).delete()
        for action, data in (("lost", {}), ("move", {"parent": str(self.lost_and_found.pk)})):
            with self.subTest(action):
                answer = self.missing(action, self.screw, self.drill, **data)
                self.assertEqual(answer["skipped"], [str(self.screw.pk)])
        self.assertEqual(self.undo_lost(self.screw, status=400)["code"], "stocktake_entry_not_found")

    def test_found_after_all(self):
        self.missing("lost", self.screw)
        line = self.found(self.screw)["results"][0]["line"]
        self.assertEqual((line["state"], line["lost"]["pieces"]), ("found", 8))
        self.assertEqual(self.count(self.screw, 5, status=409)["code"], "stocktake_undo_first")
        self.assertEqual(self.undo_count(self.screw)["line"]["lost"]["pieces"], 8)
        self.act("not-found", {"entry": str(self.screw.pk)})
        self.assertEqual(self.line(self.screw)["state"], "lost")
        self.found(self.screw)
        self.undo_lost(self.screw)
        self.assertEqual(self.count(self.screw, 7, expected=8)["line"]["count"]["change"], -1)

    def test_one_of_the_lost_pieces_is_scanned(self):
        InventoryEntry.objects.filter(pk=self.drill.pk).update(quantity=3)
        first, _ = (Piece.objects.create(entry=self.drill, serial_number=number) for number in ("A1", "B2"))
        self.missing("lost", self.drill)
        line = self.act("piece-back", {"entry": str(self.drill.pk), "piece": str(first.pk)})["line"]
        self.assertEqual((line["state"], line["lost"]["pieces"], self.stock(self.drill)), ("found", 2, 1))
        self.undo_lost(self.drill)
        self.assertEqual((self.stock(self.drill), Piece.objects.filter(gone_at=None).count()), (3, 2))

    def test_only_articles_that_nobody_found(self):
        self.assertEqual(self.missing("lost", self.drill, self.box, status=400)["code"], "stock_only_for_articles")
        self.found(self.drill)
        answer = self.missing("lost", self.drill, self.screw)
        self.assertEqual((answer["skipped"], self.stock(self.drill), self.stock(self.screw)), ([str(self.drill.pk)], 1, 0))

    def test_the_result(self):
        self.missing("lost", self.screw, self.drill)
        self.screw.delete()
        counts = self.act("finish")["counts"]
        self.assertEqual(counts, {"expected": 4, "found": 0, "unexpected": 0, "missing": 2, "lost": 2})
        self.assertEqual(self.names(state="lost"), ["Drill", "Screw"])
        rows = self.call("get", f"?inventory={self.inventory.pk}")
        self.assertEqual(rows[0]["counts"], counts)

    def test_while_it_is_running(self):
        self.missing("lost", self.screw)
        self.assertEqual(self.call("get", f"?inventory={self.inventory.pk}")[0]["counts"], self.lines()["stocktake"]["counts"])
        first = self.lines()
        self.undo_lost(self.screw)
        answer = self.lines(first["as_of"])
        self.assertNotIn("lost", answer["states"].values())


class RecordedLossTests(MissingTestCase):
    """Purchases records what is lost, for those who may do that."""

    modules = ("stocktake", "purchases")

    def setUp(self):
        super().setUp()
        settings = PurchaseSettings.objects.create(inventory=self.inventory, currency="EUR", owner=self.anna)
        self.carla = self.new_user("carla", self.inventory)
        PurchaseAccess.objects.create(settings=settings, user=self.carla, can_record=True)

    def test_with_and_without_the_right(self):
        self.assertTrue(self.lines()["records_losses"])
        self.missing("lost", self.screw)
        self.missing("lost", self.drill, user=self.ben)
        disposal = Disposal.objects.get()
        self.assertEqual((disposal.entry, disposal.quantity, disposal.reason, disposal.created_by), (self.screw, 8, "lost", self.anna))
        self.assertEqual((self.stock(self.screw), self.stock(self.drill)), (0, 0))
        self.assertFalse(self.call("get", f"{self.stocktake}/lines/", user=self.ben)["records_losses"])
        # Anybody can take back what only changed the stock.
        self.undo_lost(self.drill)
        self.assertEqual(self.undo_lost(self.screw, user=self.ben, status=409)["code"], "stocktake_loss_recorded")
        self.assertEqual(self.undo_lost(self.screw, user=self.carla)["lines"][0]["state"], "open")
        self.assertEqual((self.stock(self.screw), Disposal.objects.count()), (8, 0))

    def test_it_was_undone_in_the_purchases(self):
        self.missing("lost", self.screw)
        Disposal.objects.all().delete()
        InventoryEntry.objects.filter(pk=self.screw.pk).update(quantity=8)
        self.undo_lost(self.screw)
        self.assertEqual((self.stock(self.screw), self.line(self.screw)["lost"]), (8, None))

    def test_purchases_was_disabled_since(self):
        self.missing("lost", self.screw)
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["stocktake"]
        settings.save()
        self.assertEqual(self.undo_lost(self.screw, status=409)["code"], "stocktake_loss_recorded")
        self.assertEqual(self.stock(self.screw), 0)


class ResultFileTests(MissingTestCase):
    def rows(self, status=200, user=None):
        response = self.client_of(user or self.anna).get(f"/api/stocktake/stocktakes/{self.stocktake}/csv/")
        self.assertEqual(response.status_code, status)
        if status != 200:
            return None
        self.assertIn(f"stocktake-{timezone.localdate().isoformat()}.csv", response["Content-Disposition"])
        content = response.content.decode("utf-8-sig")
        return {row["name"]: row for row in csv.DictReader(io.StringIO(content))}

    def client_of(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_what_it_says(self):
        InventoryEntry.objects.filter(pk=self.lamp.pk).update(name="=1+1")
        CustomUser.objects.filter(pk=self.ben.pk).update(name="@ben")
        self.ben.refresh_from_db()
        self.found(self.lamp, seen_in=self.shelf, user=self.ben)
        self.count(self.screw, 6)
        self.move(self.screw, self.box)
        self.missing("lost", self.drill)
        self.move_missing(self.lost_and_found, self.box)
        self.assertEqual(self.rows()["Box"]["result"], "open")
        self.act("finish")
        rows = self.rows()
        self.assertEqual({name: row["result"] for name, row in rows.items()}, {
            "'=1+1": "found", "Screw": "found", "Drill": "lost", "Box": "missing", "Inner box": "missing",
        })
        lamp, screw, drill = rows["'=1+1"], rows["Screw"], rows["Drill"]
        self.assertEqual((lamp["expected"], lamp["expected_place"], lamp["seen_in"], lamp["elsewhere"]), ("no", "", "Shelf", "yes"))
        self.assertEqual((lamp["found_by"], lamp["found_how"]), ("'@ben", "scan"))
        self.assertEqual((screw["expected"], screw["expected_place"]), ("yes", "Basement › Shelf › Box › Inner box"))
        self.assertEqual((screw["stock_before"], screw["counted"], screw["change"], screw["counted_by"]), ("8", "6", "-2", "anna"))
        self.assertEqual((screw["moved_from"], screw["moved_to"]), ("Inner box", "Box"))
        self.assertEqual((drill["stock_before"], drill["change"], drill["counted"], drill["lost_by"]), ("1", "-1", "", "anna"))
        self.assertEqual((rows["Box"]["moved_to"], rows["Box"]["found_at"]), ("Not found", ""))

    def test_strangers(self):
        self.rows(status=404, user=self.stranger)


class MissingAccessTests(MissingTestCase):
    def test_strangers_readers_and_after_the_end(self):
        entries = {"entries": [str(self.screw.pk)]}
        requests = (
            ("missing/move", {**entries, "parent": str(self.box.pk)}), ("missing/lost", entries),
            ("missing/lost/undo", {"entry": str(self.screw.pk)}),
        )
        reader = self.key("read")
        for action, data in requests:
            with self.subTest(action):
                self.act(action, data, user=self.stranger, status=404)
                self.act(action, data, client=reader, status=403)
        self.act("missing/lost", {"entries": [str(uuid4())]}, status=400)
        self.act("missing/lost", {"entries": []}, status=400)
        self.act("finish")
        for action, data in requests:
            with self.subTest(action):
                self.assertEqual(self.act(action, data, status=409)["code"], "stocktake_finished")


class SimultaneousMissingTests(MissingTestCase):
    def test_somebody_finds_it_while_it_is_given_up(self):
        results, (stock, line) = run_simultaneously(
            lambda: mark_lost(Stocktake.objects.get(pk=self.stocktake), [self.screw.pk], self.anna).skipped,
            lambda: mark_found(Stocktake.objects.get(pk=self.stocktake), [self.screw.pk], None, "scan", self.ben),
            afterwards=lambda: (self.stock(self.screw), Line.objects.get(entry=self.screw)),
        )
        self.assertFalse(any(isinstance(result, ApiException) for result in results), results)
        # Whoever was first counts: found and still there, or given up and found after that.
        self.assertEqual((stock, line.lost_at is None), (8, True) if results[0] else (0, False))
        self.assertIsNotNone(line.found_at)

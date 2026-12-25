"""SQLite lets one process write at a time. The others have to wait for it instead of failing."""

from threading import Event

from django.test import TestCase

from inventory.entry_events import track_entry_changes
from inventory.models import Inventory, InventoryEntry
from inventory.pieces import change_stock, locked_entries
from modules.loans.tests.simultaneous import run_simultaneously


class SimultaneousChangesTests(TestCase):
    def test_a_change_that_reads_first_does_not_fail_when_somebody_else_writes(self):
        inventory = Inventory.objects.create(name="Workshop")
        entry = InventoryEntry.objects.create(name="Drill", type="article", quantity=3, inventory=inventory)
        has_read, has_written = Event(), Event()

        def rename():
            with track_entry_changes(entry):
                has_read.set()
                # Time for the other one to write. It can't, so this always waits until the end.
                has_written.wait(timeout=1)
                InventoryEntry.objects.filter(pk=entry.pk).update(name="Cordless drill")

        def take_one():
            has_read.wait(timeout=10)
            with locked_entries([entry.pk]) as entries:
                change_stock(entries[entry.pk], -1)
            has_written.set()

        results, stored = run_simultaneously(
            rename, take_one, afterwards=lambda: InventoryEntry.objects.values_list("name", "quantity").get(pk=entry.pk),
        )

        self.assertEqual(results, [None, None])
        self.assertEqual(stored, ("Cordless drill", 2))

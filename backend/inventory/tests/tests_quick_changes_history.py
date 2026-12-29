from inventory.models import EntryHistory
from modules.ai_assistant.inventory_tools import execute_inventory_tool

from .tests_history import HistoryTestCase


class QuickChangesInHistoryTests(HistoryTestCase):
    """Taking, adding and moving after a scan end up in the history, with who did it."""

    def post(self, what, **data):
        return self.client.post(f"/api/entries/{self.screws.pk}/{what}/", data, format="json").status_code

    def recorded(self):
        rows = EntryHistory.objects.filter(entry_uuid=self.screws.pk).order_by("id")
        return [(row.kind, row.changes, row.user_id) for row in rows]

    def test_taking_adding_and_moving(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post("stock", change=-2), 200)
            self.assertEqual(self.post("stock", change=3), 200)
            self.assertEqual(self.post("move", parent=str(self.cellar.pk)), 200)
        rows = self.recorded()
        self.assertEqual(len(rows), 3)
        self.assertEqual({user for _, _, user in rows}, {self.anna.pk})
        self.assertEqual([changes.get("quantity") for _, changes, _ in rows], [[5, 3], [3, 6], None])

    def test_refused_and_empty_changes_leave_nothing(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post("stock", change=-99), 409)
            self.assertEqual(self.post("move", parent=str(self.box.pk)), 200)
        self.assertEqual(self.recorded(), [])

    def test_the_tool_of_the_ai_chat(self):
        with self.captureOnCommitCallbacks(execute=True):
            execute_inventory_tool(self.inventory, self.anna, "change_stock", {"identifier": str(self.screws.pk), "change": -1})
        rows = self.recorded()
        self.assertEqual([(changes, user) for _, changes, user in rows], [({"quantity": [5, 4]}, self.anna.pk)])

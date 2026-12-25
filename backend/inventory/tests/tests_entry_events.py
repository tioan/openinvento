import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from inventory import entry_events, pieces
from inventory.models import (
    ArticleCategory,
    CategoryField,
    Inventory,
    InventoryEntry,
    Tag,
)
from modules.ai_assistant.inventory_tools import execute_inventory_tool
from test_support import CREDENTIAL


class EntryEventTests(TestCase):
    def setUp(self):
        self.events = []
        patcher = patch.dict(entry_events._handlers, {"test": self.events.append}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = CustomUser.objects.create_user(username="anna", password=CREDENTIAL)
        self.inventory = self.make_inventory("Home")
        self.garage = self.make("Garage", "area")
        self.cellar = self.make("Cellar", "area")
        self.box = self.make("Box", "box", self.garage)
        self.screws = self.make("Screws", "article", self.box, quantity=5)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def make_inventory(self, name):
        inventory = Inventory.objects.create(name=name)
        inventory.users.add(self.user)
        return inventory

    def make(self, name, entry_type, parent=None, **values):
        return InventoryEntry.objects.create(inventory=self.inventory, name=name, type=entry_type, parent=parent, **values)

    def seen(self):
        """What happened since the last call, as (kind, name of the entry, changes)."""
        events = [(event.kind.removeprefix("entry_"), event.entry.name, event.changes) for event in self.events]
        self.assertEqual({event.user for event in self.events} - {self.user}, set())
        self.events.clear()
        return events

    def patch(self, entry, **data):
        response = self.client.patch(f"/api/entries/{entry.pk}/", data, format="json")
        self.assertEqual(response.status_code, 200, response.data)

    def reference(self, thing):
        return {"id": str(thing.pk), "name": thing.name}

    def test_created_once_everything_is_stored(self):
        tag = Tag.objects.create(inventory=self.inventory, name="Metal")
        tags = []
        with patch.dict(entry_events._handlers, {"tags": lambda event: tags.extend(event.entry.tags.all())}):
            response = self.client.post("/api/entries/", {
                "inventory": str(self.inventory.pk), "name": "Nails", "type": "article", "tags": [str(tag.pk)],
            }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.seen(), [("created", "Nails", {})])
        self.assertEqual(tags, [tag])

    def test_a_refused_entry_is_no_event_and_leaves_nothing(self):
        response = self.client.post("/api/entries/", {
            "inventory": str(self.inventory.pk), "name": "Nails", "type": "box",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.seen(), [])
        self.assertFalse(InventoryEntry.objects.filter(name="Nails").exists())

    def test_each_kind_of_change_is_an_event_of_its_own(self):
        self.patch(self.screws, name="Bolts", quantity=3, parent=str(self.cellar.pk))
        self.assertCountEqual(self.seen(), [
            ("updated", "Bolts", {"name": ("Screws", "Bolts")}),
            ("quantity_changed", "Bolts", {"quantity": (5, 3)}),
            ("moved", "Bolts", {"parent": (self.reference(self.box), self.reference(self.cellar))}),
        ])

    def test_saving_without_a_change_is_no_event(self):
        self.patch(self.screws, name="Screws", quantity=5, tags=[], barcodes_input=[], description="")
        self.assertEqual(self.seen(), [])

    def test_tags_barcodes_fields_and_category(self):
        tag = Tag.objects.create(inventory=self.inventory, name="Metal")
        category = ArticleCategory.objects.create(inventory=self.inventory, name="Hardware")
        field = CategoryField.objects.create(inventory=self.inventory, key="size", label="Size", field_type="text")
        self.patch(self.screws, tags=[str(tag.pk)], category=str(category.pk),
                   barcodes_input=[{"kind": "other", "value": "A1"}],
                   field_values_input=[{"field": str(field.pk), "value": "M4"}])
        value = {str(field.pk): {"key": "size", "value": "M4", "notify_on_date": False}}
        [(kind, _, changes)] = self.seen()
        self.assertEqual((kind, changes), ("updated", {
            "tags": ([], ["Metal"]), "barcodes": ([], ["A1"]), "field_values": ({}, value),
            "category": (None, self.reference(category)),
        }))
        json.dumps(changes)
        self.patch(self.screws, field_values_remove_input=[str(field.pk)])
        self.assertEqual(self.seen(), [("updated", "Screws", {"field_values": (value, {})})])

    def test_deleting_a_box_moves_or_deletes_its_contents(self):
        self.client.delete(f"/api/entries/{self.box.pk}/")
        self.assertEqual(self.seen(), [
            ("moved", "Screws", {"parent": (self.reference(self.box), self.reference(self.garage))}),
            ("deleted", "Box", {}),
        ])
        self.screws.refresh_from_db()
        self.assertEqual(self.screws.parent, self.garage)

        self.screws = self.make("Case", "box", self.garage)
        self.make("Nuts", "article", self.screws)
        self.client.delete(f"/api/entries/{self.screws.pk}/?delete_contents=true")
        self.assertCountEqual(self.seen(), [("deleted", "Case", {}), ("deleted", "Nuts", {})])

    def test_a_deleted_entry_still_has_its_values(self):
        pk = self.screws.pk
        seen = []
        with patch.dict(entry_events._handlers, {"pk": lambda event: seen.append((event.entry.pk, event.entry.inventory))}):
            InventoryEntry.objects.filter(pk=pk).delete()
        self.assertEqual(seen, [(pk, self.inventory)])
        self.assertIsNone(self.events[0].user)

    def test_a_deleted_inventory_is_no_event(self):
        self.inventory.delete()
        self.assertEqual(self.events, [])

    def test_a_failing_handler_changes_nothing_for_the_others(self):
        def fail(event):
            Inventory.objects.create(name="Half done")
            raise RuntimeError

        with (
            patch.dict(entry_events._handlers, {"broken": fail, "after": self.events.append}),
            self.assertLogs("inventory.entry_events", "ERROR"),
        ):
            self.patch(self.screws, quantity=1)
        self.assertEqual(len(self.events), 2)
        self.assertFalse(Inventory.objects.filter(name="Half done").exists())

    def test_a_handler_name_is_taken_once(self):
        entry_events.register_entry_event_handler("test", entry_events._handlers["test"])
        with self.assertRaises(ValueError):
            entry_events.register_entry_event_handler("test", print)

    def tool(self, tool, **arguments):
        return execute_inventory_tool(self.inventory, self.user, tool, arguments)

    def test_the_tools_of_the_ai_chat_and_mcp(self):
        created = self.tool("create_entry", name="Nails", entry_type="article", parent=str(self.box.pk))
        self.assertEqual(self.seen(), [("created", "Nails", {})])
        self.tool("update_entry", identifier=created["uuid"], quantity=7, parent=str(self.garage.pk))
        self.assertCountEqual([event[0] for event in self.seen()], ["moved", "quantity_changed"])
        self.tool("delete_entry", identifier=created["uuid"])
        self.assertEqual(self.seen(), [("deleted", "Nails", {})])

    def test_a_change_inside_another_one_is_published_once(self):
        def set_quantity(entry, quantity):
            with entry_events.track_entry_changes(entry):
                InventoryEntry.objects.filter(pk=entry.pk).update(quantity=quantity)

        with entry_events.entry_changes_by(self.user):
            with entry_events.track_entry_changes(self.screws):
                set_quantity(self.screws, 4)
                set_quantity(self.garage, 2)
                InventoryEntry.objects.filter(pk=self.screws.pk).update(name="Bolts")
            set_quantity(self.screws, 3)
        self.assertEqual([(kind, changes) for kind, _, changes in self.seen()], [
            ("quantity_changed", {"quantity": (1, 2)}), ("quantity_changed", {"quantity": (5, 4)}),
            ("updated", {"name": ("Screws", "Bolts")}), ("quantity_changed", {"quantity": (4, 3)}),
        ])

    def test_stock_changes_without_the_serializer(self):
        # Sales and purchases change the stock with this, too.
        pieces.change_stock(self.screws, -1)
        [event] = self.events
        self.assertEqual((event.kind, event.changes), ("entry_quantity_changed", {"quantity": (5, 4)}))

    def test_the_user_is_only_known_inside_the_block(self):
        with entry_events.entry_changes_by(self.user), entry_events.track_entry_changes(self.screws):
            self.screws.quantity = 4
            self.screws.save()
        self.assertEqual(self.seen(), [("quantity_changed", "Screws", {"quantity": (5, 4)})])
        with entry_events.entry_changes_by(SimpleNamespace(pk=None)):
            self.assertIsNone(entry_events.current_author().user)
        self.assertEqual(entry_events.current_author(), entry_events.Author())

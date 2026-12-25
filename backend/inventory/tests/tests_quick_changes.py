from unittest.mock import patch
from uuid import uuid4

from rest_framework.test import APIClient

from account_auth.models import UserAPIKey
from modules.ai_assistant.inventory_tools import execute_inventory_tool
from openinvento.api_errors import ApiException

from .. import entry_events
from ..models import InventoryEntry
from ..serializers import InventoryEntrySerializer
from .tests_pieces import PiecesTestCase


class QuickChangesTestCase(PiecesTestCase):
    def setUp(self):
        super().setUp()
        self.events = []
        handlers = patch.dict(entry_events._handlers, {"test": self.events.append})
        handlers.start()
        self.addCleanup(handlers.stop)

    def post(self, entry, action, data, status=200, client=None):
        response = (client or self.client).post(f"/api/entries/{entry.pk}/{action}/", data, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def entry(self, name, type_, parent=None, inventory=None):
        return InventoryEntry.objects.create(
            name=name, type=type_, parent=parent, inventory=inventory or self.inventory,
        )

    def key(self, scope):
        _, secret = UserAPIKey.objects.create_key(name=scope, user=self.user, scope=scope)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        return client


class StockChangeTests(QuickChangesTestCase):
    def test_take_and_add_are_relative_and_name_the_user(self):
        self.assertEqual(self.post(self.radio, "stock", {"change": -1})["quantity"], 3)
        self.assertEqual(self.post(self.radio, "stock", {"change": -1})["quantity"], 2)
        self.assertEqual(self.post(self.radio, "stock", {"change": 5})["quantity"], 7)
        self.assert_quantity(7)
        self.assertEqual([event.changes for event in self.events], [
            {"quantity": (4, 3)}, {"quantity": (3, 2)}, {"quantity": (2, 7)},
        ])
        self.assertEqual({event.kind for event in self.events}, {entry_events.QUANTITY_CHANGED})
        self.assertEqual({event.user for event in self.events}, {self.user})

    def test_taking_more_than_there_is_changes_nothing(self):
        answer = self.post(self.radio, "stock", {"change": -5}, status=409)
        self.assertEqual((answer["code"], answer["params"]), ("not_enough_stock", {"quantity": 4}))
        self.assert_quantity(4)
        self.assertEqual(self.post(self.radio, "stock", {"change": -4})["quantity"], 0)

    def test_values_that_are_refused(self):
        for change in (0, 1_000_001, -1_000_001, "x", 1.5, None, True):
            self.post(self.radio, "stock", {"change": change}, status=400)
        self.post(self.radio, "stock", {}, status=400)
        InventoryEntry.objects.filter(pk=self.radio.pk).update(quantity=2_147_483_647)
        self.post(self.radio, "stock", {"change": 1}, status=400)
        self.assertEqual(self.events, [])

    def test_only_articles_of_own_inventories(self):
        self.post(self.entry("Attic", "area"), "stock", {"change": 1}, status=404)
        self.post(self.article("Lamp", inventory=self.foreign_inventory), "stock", {"change": 1}, status=404)
        self.post(self.radio, "stock", {"change": 1}, status=403, client=self.key("read"))
        self.post(self.radio, "stock", {"change": 1}, client=self.key("write"))
        # It isn't the selected inventory, but one of the person's own.
        self.post(self.article("Saw", inventory=self.other_inventory), "stock", {"change": 1})

    def test_pieces_go_and_come_back_with_the_stock(self):
        self.add("A1", "B2")
        piece = str(self.piece("A1").pk)
        self.assertEqual(self.post(self.radio, "stock", {"change": -2, "gone": [piece]})["quantity"], 2)
        self.assertEqual(self.in_stock(), ["B2"])
        self.assertEqual(self.post(self.radio, "stock", {"change": 2, "back": [piece]})["quantity"], 4)
        self.assertEqual(self.in_stock(), ["A1", "B2"])

    def test_pieces_have_to_fit_the_change(self):
        self.add("A1", "B2")
        first, second = (str(self.piece(number).pk) for number in ("A1", "B2"))
        for data in (
            {"change": -1, "gone": [first, second]},
            {"change": 1, "gone": [first]},
            {"change": -1, "back": [first]},
            {"change": -1, "gone": [str(uuid4())]},
            {"change": 1, "back": [first]},
        ):
            self.post(self.radio, "stock", data, status=400)
        self.assert_quantity(4)
        self.assertEqual(self.in_stock(), ["A1", "B2"])


class MoveTests(QuickChangesTestCase):
    def setUp(self):
        super().setUp()
        self.area = self.entry("Cellar", "area")
        self.shelf = self.entry("Shelf", "shelf", self.area)
        self.box = self.entry("Box", "box", self.shelf)
        self.events.clear()

    def parent_of(self, entry):
        return InventoryEntry.objects.get(pk=entry.pk).parent

    def test_move_and_undo(self):
        answer = self.post(self.radio, "move", {"parent": str(self.box.pk)})
        self.assertEqual(answer, {"uuid": str(self.radio.pk), "parent": str(self.box.pk), "previous_parent": None})
        self.assertEqual(self.parent_of(self.radio), self.box)
        self.assertEqual([(event.kind, event.user) for event in self.events], [(entry_events.MOVED, self.user)])
        self.post(self.radio, "move", {"parent": None, "expected_parent": str(self.box.pk)})
        self.assertIsNone(self.parent_of(self.radio))

    def test_undo_leaves_an_entry_that_was_moved_on(self):
        self.post(self.radio, "move", {"parent": str(self.box.pk)})
        self.post(self.radio, "move", {"parent": str(self.shelf.pk)})
        answer = self.post(self.radio, "move", {"parent": None, "expected_parent": str(self.box.pk)}, status=409)
        self.assertEqual(answer["code"], "entry_moved_meanwhile")
        self.assertEqual(self.parent_of(self.radio), self.shelf)

    def test_already_there_is_no_event(self):
        self.post(self.radio, "move", {"parent": str(self.box.pk)})
        self.post(self.radio, "move", {"parent": str(self.box.pk)})
        self.assertEqual(len(self.events), 1)

    def test_places_that_are_not_allowed(self):
        inner = self.entry("Inner box", "box", self.box)
        for entry, parent in ((self.box, self.box), (self.box, inner), (self.shelf, self.box), (self.box, self.radio),
                              (self.area, self.box), (self.box, None)):
            answer = self.post(entry, "move", {"parent": parent and str(parent.pk)}, status=400)
            self.assertEqual(answer["code"], "parent_not_allowed")
        elsewhere = self.entry("Shed", "area", inventory=self.other_inventory)
        self.assertEqual(
            self.post(self.radio, "move", {"parent": str(elsewhere.pk)}, status=400)["code"], "parent_not_allowed",
        )
        self.assertEqual(self.events, [])

    def test_foreign_entries_and_places_stay_hidden(self):
        hidden = self.entry("Hidden", "area", inventory=self.foreign_inventory)
        self.assertEqual(
            self.post(self.radio, "move", {"parent": str(hidden.pk)}, status=400),
            self.post(self.radio, "move", {"parent": str(uuid4())}, status=400),
        )
        lamp = self.article("Lamp", inventory=self.foreign_inventory)
        self.post(lamp, "move", {"parent": None}, status=404)
        self.post(self.radio, "move", {}, status=400)
        self.post(self.radio, "move", {"parent": str(self.box.pk)}, status=403, client=self.key("read"))

    def test_moves_an_entry_whose_category_is_not_valid_any_more(self):
        category = self.other_inventory.articlecategory_set.first()
        InventoryEntry.objects.filter(pk=self.radio.pk).update(category=category)
        self.post(self.radio, "move", {"parent": str(self.box.pk)})
        self.assertEqual(self.parent_of(self.radio), self.box)

    def test_a_move_keeps_a_quantity_changed_since_the_page_was_loaded(self):
        # Also through the entry API, which gets an entry that was read before.
        stale = InventoryEntry.objects.get(pk=self.radio.pk)
        self.post(self.radio, "stock", {"change": -1})
        self.post(self.radio, "move", {"parent": str(self.box.pk)})
        self.assert_quantity(3)
        serializer = InventoryEntrySerializer(stale, data={"parent": self.shelf.pk}, partial=True)
        serializer.fields["parent"].queryset = InventoryEntry.objects.all()
        serializer.is_valid(raise_exception=True)
        serializer.save()
        self.assert_quantity(3)
        self.assertEqual(self.parent_of(self.radio), self.shelf)


class StockToolTests(QuickChangesTestCase):
    def use(self, **arguments):
        return execute_inventory_tool(self.inventory, self.user, "change_stock", arguments)

    def test_take_and_add(self):
        self.assertEqual(self.use(identifier=self.radio.identifier, change=-3)["quantity"], 1)
        self.assertEqual(self.use(identifier=str(self.radio.pk), change=2.0)["quantity"], 3)
        self.assertEqual({event.user for event in self.events}, {self.user})

    def test_refused(self):
        with self.assertRaises(ApiException):
            self.use(identifier=self.radio.identifier, change=-5)
        for change in (None, "2", 1.5, True):
            with self.assertRaises(ValueError):
                self.use(identifier=self.radio.identifier, change=change)
        with self.assertRaises(ApiException):
            self.use(identifier=self.entry("Attic", "area").identifier, change=1)
        lamp = self.article("Lamp", inventory=self.other_inventory)
        with self.assertRaises(ValueError):
            self.use(identifier=str(lamp.pk), change=1)
        self.assert_quantity(4)

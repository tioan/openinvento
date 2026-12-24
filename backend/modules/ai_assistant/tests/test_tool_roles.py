"""What the tools of the AI chat and the MCP server do for each role."""

import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.http import Http404
from django.test import TestCase
from django.urls import reverse
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

from account_auth.models import (
    CustomUser,
    InstanceSettings,
    InventoryRole,
    InventoryRoleSettings,
    Membership,
)
from account_auth.roles import add_member
from inventory.models import Inventory, InventoryEntry, Tag
from third_party_providers.models import ThirdPartyProvider

from ..inventory_tools import (
    TOOL_ACTIONS,
    execute_inventory_tool,
    inventory_tool_specs,
    missing_tools_note,
    offered_tools,
    tool_specs_for,
)
from ..models import AIAssistantSettings

READING = {"search_entries", "list_contents", "list_categories", "list_tags", "get_entry"}
EDITING = READING | {"create_entry", "create_entries", "update_entry", "change_stock"}
OFFERED = {
    InventoryRole.VIEWER: READING,
    InventoryRole.BORROWER: READING,
    InventoryRole.EDITOR: EDITING,
    InventoryRole.ADMIN: EDITING | {"delete_entry"},
}


class ToolRoleTestCase(TestCase):
    def setUp(self):
        self.inventory = Inventory.objects.create(name="Workshop")
        self.users = {role: CustomUser.objects.create_user(username=role.name.lower()) for role in InventoryRole}
        for role, user in self.users.items():
            add_member(self.inventory, user, role)
        Tag.objects.create(inventory=self.inventory, name="Loud", color="#112233")
        self.shed = InventoryEntry.objects.create(inventory=self.inventory, name="Shed", type="area")
        self.drill = InventoryEntry.objects.create(
            inventory=self.inventory, name="Drill", type="article", parent=self.shed, quantity=5, stock_tracking=True,
        )
        shed, drill = str(self.shed.pk), str(self.drill.pk)
        # What works for whoever may use the tool. Deleting comes last.
        self.arguments = {
            "search_entries": {"query": "drill"},
            "list_contents": {"identifier": shed},
            "list_categories": {},
            "list_tags": {},
            "get_entry": {"identifier": drill},
            "create_entry": {"name": "Box", "entry_type": "area"},
            "create_entries": {"entries": [{"ref": "a", "name": "Attic", "entry_type": "area"}]},
            "update_entry": {"identifier": drill, "description": "Loud"},
            "change_stock": {"identifier": drill, "change": -1},
            "delete_entry": {"identifier": drill},
        }

    def execute(self, user, name, arguments=None):
        return execute_inventory_tool(self.inventory, user, name, self.arguments[name] if arguments is None else arguments)

    def assertRefused(self, user, name, arguments=None):
        with self.assertRaises(APIException) as raised:
            self.execute(user, name, arguments)
        self.assertEqual(raised.exception.get_codes(), "role_insufficient")


class ExecuteTests(ToolRoleTestCase):
    def test_the_table_has_all_tools(self):
        self.assertEqual({spec["function"]["name"] for spec in inventory_tool_specs()}, set(TOOL_ACTIONS))
        self.assertEqual(set(self.arguments), set(TOOL_ACTIONS))

    def test_each_role_can_only_do_what_it_is_offered(self):
        for role, user in self.users.items():
            self.assertEqual(offered_tools(self.inventory, user), OFFERED[role])
            names = {spec["function"]["name"] for spec in tool_specs_for(self.inventory, user)}
            self.assertEqual(names, OFFERED[role])
            before = list(InventoryEntry.objects.order_by("pk").values())
            for name in self.arguments:
                with self.subTest(role=role.name, tool=name):
                    if name in OFFERED[role]:
                        self.execute(user, name)
                    else:
                        self.assertRefused(user, name)
            if role < InventoryRole.EDITOR:
                self.assertEqual(list(InventoryEntry.objects.order_by("pk").values()), before)

    def test_a_tool_that_nobody_has_put_into_the_table_needs_admin(self):
        for role, user in self.users.items():
            with self.subTest(role=role.name):
                if role < InventoryRole.ADMIN:
                    self.assertRefused(user, "empty_inventory", {})
                else:
                    with self.assertRaisesMessage(ValueError, "Unknown inventory tool."):
                        self.execute(user, "empty_inventory", {})

    def test_somebody_who_is_no_member_gets_nothing(self):
        stranger = CustomUser.objects.create_user(username="stranger", is_superuser=True)
        self.assertEqual(offered_tools(self.inventory, stranger), set())
        for name in self.arguments:
            with self.subTest(tool=name), self.assertRaises(Http404):
                self.execute(stranger, name)

    def test_whoever_may_only_take_pieces_adds_none(self):
        """An inventory can let Borrowers take pieces out of the stock."""
        borrower, drill = self.users[InventoryRole.BORROWER], str(self.drill.pk)
        InventoryRoleSettings.objects.create(inventory=self.inventory, borrowers_take_stock=True)
        self.assertIn("change_stock", offered_tools(self.inventory, borrower))
        self.assertRefused(borrower, "change_stock", {"identifier": drill, "change": 1})
        self.assertEqual(self.execute(borrower, "change_stock")["quantity"], 4)
        self.assertRefused(borrower, "change_stock", {"identifier": drill, "change": 2})
        self.assertRefused(borrower, "update_entry", {"identifier": drill, "quantity": 9})
        # What they just took can go back.
        self.assertEqual(self.execute(borrower, "change_stock", {"identifier": drill, "change": 1})["quantity"], 5)
        self.assertEqual(self.execute(borrower, "change_stock")["quantity"], 4)
        self.drill.refresh_from_db()
        self.assertEqual(self.drill.quantity, 4)

    def test_moving_an_entry_out_of_the_inventory_needs_the_role_for_deleting(self):
        """No tool offers it, but a model can send any arguments."""
        elsewhere = Inventory.objects.create(name="Elsewhere")
        entry = InventoryEntry.objects.create(inventory=self.inventory, name="Lamp", type="article")
        arguments = {"identifier": str(entry.pk), "inventory": str(elsewhere.pk)}
        for role in (InventoryRole.EDITOR, InventoryRole.ADMIN):
            add_member(elsewhere, self.users[role], InventoryRole.EDITOR)
        self.assertRefused(self.users[InventoryRole.EDITOR], "update_entry", arguments)
        entry.refresh_from_db()
        self.assertEqual(entry.inventory, self.inventory)
        self.execute(self.users[InventoryRole.ADMIN], "update_entry", arguments)
        entry.refresh_from_db()
        self.assertEqual(entry.inventory, elsewhere)


class ChatTests(ToolRoleTestCase):
    def setUp(self):
        super().setUp()
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["ai_assistant"]
        settings.save()
        self.provider = ThirdPartyProvider(
            inventory=self.inventory, provider="ollama", type="llm", name="Local", model_name="qwen3",
        )
        self.provider.api_key = ""
        self.provider.save()
        AIAssistantSettings.objects.create(inventory=self.inventory, enabled=True, provider=self.provider)

    def chat(self, user, *messages):
        """Chat with a model that gives these messages. Returns the requests it got."""
        client = APIClient()
        client.force_authenticate(user)
        answers = [
            SimpleNamespace(status_code=200, json=lambda message=message: {"choices": [{"message": message}]}, raise_for_status=Mock())
            for message in messages
        ]
        with patch("requests.post", side_effect=answers) as post:
            response = client.post(reverse("ai-assistant-chat"), {
                "inventory": str(self.inventory.pk), "provider": str(self.provider.pk), "message": "Hello",
            }, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return [call.kwargs["json"] for call in post.call_args_list]

    def test_the_model_is_offered_what_the_role_allows(self):
        for role, user in self.users.items():
            with self.subTest(role=role.name):
                [sent] = self.chat(user, {"content": "Hello"})
                self.assertEqual({tool["function"]["name"] for tool in sent["tools"]}, OFFERED[role])

    def test_the_model_is_told_what_the_role_does_not_allow(self):
        """Otherwise it looks for a tool that isn't there: qwen3 gave no answer at all then."""
        changes = ["creating entries", "changing or moving entries", "taking pieces", "deleting entries"]
        refused = {InventoryRole.VIEWER: changes, InventoryRole.BORROWER: changes, InventoryRole.EDITOR: changes[-1:], InventoryRole.ADMIN: []}
        for role, user in self.users.items():
            with self.subTest(role=role.name):
                [sent] = self.chat(user, {"content": "Hello"})
                prompt = sent["messages"][0]["content"]
                self.assertEqual([what for what in changes if what in prompt], refused[role])
                self.assertEqual("does not allow" in prompt, role < InventoryRole.ADMIN)

    def test_the_note_follows_the_switches_of_the_inventory(self):
        InventoryRoleSettings.objects.create(inventory=self.inventory, borrowers_take_stock=True, editors_delete=True)
        self.assertNotIn("taking pieces", missing_tools_note(self.inventory, self.users[InventoryRole.BORROWER]))
        self.assertEqual(missing_tools_note(self.inventory, self.users[InventoryRole.EDITOR]), "")

    def test_a_tool_that_was_not_offered_is_refused_and_the_model_is_told(self):
        for role, user in self.users.items():
            with self.subTest(role=role.name):
                call = {"id": "1", "type": "function", "function": {
                    "name": "delete_entry", "arguments": json.dumps({"identifier": str(self.drill.pk)}),
                }}
                _, sent = self.chat(user, {"role": "assistant", "tool_calls": [call]}, {"content": "Done"})
                result = json.loads(sent["messages"][-1]["content"])
                self.assertEqual(result["ok"], role == InventoryRole.ADMIN)
                self.assertEqual(InventoryEntry.objects.filter(pk=self.drill.pk).exists(), role != InventoryRole.ADMIN)
                if role != InventoryRole.ADMIN:
                    self.assertEqual(result["error"], "Your role in this inventory does not allow this.")

    def test_a_demotion_counts_in_a_chat_that_is_open(self):
        editor = self.users[InventoryRole.EDITOR]
        call = {"id": "1", "type": "function", "function": {
            "name": "create_entry", "arguments": json.dumps({"name": "Cellar", "entry_type": "area"}),
        }}

        def demoted(*_args, **_kwargs):
            Membership.objects.filter(customuser=editor, inventory=self.inventory).update(role=InventoryRole.VIEWER)
            return {"choices": [{"message": {"role": "assistant", "tool_calls": [call]}}]}

        client = APIClient()
        client.force_authenticate(editor)
        answers = [
            SimpleNamespace(status_code=200, json=demoted, raise_for_status=Mock()),
            SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": "No"}}]}, raise_for_status=Mock()),
        ]
        with patch("requests.post", side_effect=answers):
            client.post(reverse("ai-assistant-chat"), {
                "inventory": str(self.inventory.pk), "provider": str(self.provider.pk), "message": "Hello",
            }, format="json")
        self.assertFalse(InventoryEntry.objects.filter(name="Cellar").exists())

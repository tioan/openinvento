import httpx
from asgiref.sync import async_to_sync
from django.test import TestCase

from account_auth.models import (
    CustomUser,
    InstanceSettings,
    InventoryRole,
    Membership,
)
from account_auth.roles import add_member
from inventory.models import Inventory, InventoryEntry
from modules.ai_assistant.inventory_tools import TOOL_ACTIONS
from modules.ai_assistant.tests.test_tool_roles import OFFERED
from modules.mcp.models import MCPAccessToken, MCPSettings
from openinvento.asgi import application


class RoleTests(TestCase):
    """A token does what the person who made it may do at that moment. Requests go through the ASGI application."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(username="token-maker")
        self.inventory = Inventory.objects.create(name="Workshop")
        add_member(self.inventory, self.user, InventoryRole.ADMIN)
        self.area = InventoryEntry.objects.create(inventory=self.inventory, name="Garage", type="area")
        MCPSettings.objects.update_or_create(inventory=self.inventory, defaults={"enabled": True})
        _, self.secret = MCPAccessToken.issue(inventory=self.inventory, user=self.user, name="Test")
        instance = InstanceSettings.get_solo()
        instance.enabled_modules = ["mcp"]
        instance.save()

    def set_role(self, role):
        Membership.objects.filter(customuser=self.user, inventory=self.inventory).update(role=role)

    @async_to_sync
    async def request(self, method, params):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(transport=transport, base_url="https://inventory.example.org") as client:
            return await client.post(
                "/api/mcp/server",
                headers={"Authorization": f"Bearer {self.secret}", "Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )

    def offered(self):
        return {tool["name"] for tool in self.request("tools/list", {}).json()["result"]["tools"]}

    def fails(self, tool, **arguments):
        return self.request("tools/call", {"name": tool, "arguments": arguments}).json()["result"]["isError"]

    def test_an_admin_is_offered_all_tools_of_the_table(self):
        self.assertEqual(self.offered(), set(TOOL_ACTIONS))

    def test_the_same_token_shrinks_and_grows_with_the_role(self):
        for role in (*reversed(InventoryRole), InventoryRole.EDITOR):
            with self.subTest(role=role.name):
                self.set_role(role)
                self.assertEqual(self.offered(), OFFERED[role])
                name = f"Made by {role.name} {InventoryEntry.objects.count()}"
                failed = self.fails("create_entry", name=name, entry_type="area")
                self.assertEqual(failed, role < InventoryRole.EDITOR)
                self.assertEqual(InventoryEntry.objects.filter(name=name).exists(), role >= InventoryRole.EDITOR)
                self.assertFalse(self.fails("search_entries", query="garage"))

    def test_only_an_admin_deletes(self):
        for role in InventoryRole:
            with self.subTest(role=role.name):
                self.set_role(role)
                failed = self.fails("delete_entry", identifier=str(self.area.pk))
                self.assertEqual(failed, role != InventoryRole.ADMIN)
        self.assertFalse(InventoryEntry.objects.filter(pk=self.area.pk).exists())

    def test_without_a_membership_the_token_is_worth_nothing(self):
        self.inventory.users.remove(self.user)
        self.assertEqual(self.request("tools/list", {}).status_code, 401)

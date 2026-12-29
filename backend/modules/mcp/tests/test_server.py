import json
from unittest.mock import patch

import httpx
from asgiref.sync import sync_to_async
from django.test import TestCase

from account_auth.models import CustomUser, InstanceSettings
from inventory import entry_events
from inventory.models import Inventory, InventoryEntry
from modules.mcp.models import MCPAccessToken, MCPSettings
from openinvento.asgi import application


class MCPServerTests(TestCase):
    """Requests through the ASGI application, like an MCP client sends them."""

    def setUp(self):
        user = CustomUser.objects.create_user(username="mcp-server-user")
        self.inventory = Inventory.objects.create(name="MCP inventory")
        self.inventory.users.add(user)
        self.area = InventoryEntry.objects.create(inventory=self.inventory, name="Garage", type="area")
        MCPSettings.objects.update_or_create(inventory=self.inventory, defaults={"enabled": True})
        _, self.secret = MCPAccessToken.issue(inventory=self.inventory, user=user, name="Test")
        instance = InstanceSettings.get_solo()
        instance.enabled_modules = [*{*instance.enabled_modules, "mcp"}]
        instance.save()

    async def request(self, method, params, secret=None):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(transport=transport, base_url="https://inventory.example.org") as client:
            return await client.post(
                "/api/mcp/server",
                headers={
                    "Authorization": f"Bearer {secret or self.secret}",
                    "Accept": "application/json, text/event-stream",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )

    async def call_tool(self, tool, /, **arguments):
        response = await self.request("tools/call", {"name": tool, "arguments": arguments})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()["result"]
        self.assertFalse(result.get("isError"), result)
        return [json.loads(item["text"]) for item in result["content"]]

    async def test_changes_are_made_in_the_name_of_whoever_created_the_token(self):
        events = []
        second = await CustomUser.objects.acreate(username="second-member", name="Second")
        await sync_to_async(self.inventory.users.add)(second)
        _, secret = await sync_to_async(MCPAccessToken.issue)(inventory=self.inventory, user=second, name="Second")
        with patch.dict(entry_events._handlers, {"test": events.append}, clear=True):
            response = await self.request(
                "tools/call", {"name": "create_entry", "arguments": {"name": "Shed", "entry_type": "area"}}, secret,
            )
        self.assertFalse(response.json()["result"].get("isError"), response.text)
        self.assertEqual([(event.user, event.source, event.source_name) for event in events], [(second, "mcp", "Second")])

    async def test_client_can_connect_with_the_host_name_of_the_instance(self):
        response = await self.request("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        })

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["result"]["serverInfo"]["name"], "OpenInvento")

    async def test_request_needs_a_valid_token(self):
        response = await self.request("tools/list", {}, secret=self.secret + "x")

        self.assertEqual(response.status_code, 401)

    async def test_tools_create_an_area_inside_an_area(self):
        [hack] = await self.call_tool("create_entry", name="Hack", entry_type="area", parent=self.area.identifier)
        _, bench = await self.call_tool("create_entries", entries=[
            {"ref": "electronics", "name": "Electronics", "entry_type": "area", "parent": hack["uuid"]},
            {"ref": "bench", "name": "Bench", "entry_type": "area", "parent_ref": "electronics"},
        ])

        self.assertEqual(hack["parent"], str(self.area.uuid))
        stored = await sync_to_async(InventoryEntry.objects.get)(uuid=bench["uuid"])
        self.assertEqual((stored.type, stored.name), ("area", "Bench"))

    async def test_tool_descriptions_say_that_areas_can_be_nested(self):
        response = await self.request("tools/list", {})
        descriptions = {tool["name"]: tool["description"] for tool in response.json()["result"]["tools"]}

        for name in ("create_entry", "create_entries"):
            self.assertIn("inside another area", descriptions[name])

    async def test_tools_create_and_list_nested_boxes(self):
        outer, inner, article = await self.call_tool("create_entries", entries=[
            {"ref": "outer", "name": "Toolbox", "entry_type": "box", "parent": self.area.identifier},
            {"ref": "inner", "name": "Screws", "entry_type": "box", "parent_ref": "outer"},
            {"ref": "article", "name": "M3 screw", "entry_type": "article", "parent_ref": "inner"},
        ])
        [contents] = await self.call_tool("list_contents", identifier=outer["identifier"])

        self.assertEqual(outer["parent"], str(self.area.uuid))
        self.assertEqual(
            [(entry["name"], entry["parent"]) for entry in contents["entries"]],
            [("Screws", outer["uuid"]), ("M3 screw", inner["uuid"])],
        )
        stored = await sync_to_async(InventoryEntry.objects.get)(name="M3 screw")
        self.assertEqual(str(stored.uuid), article["uuid"])

"""MCP protocol adapters for shared inventory operations."""

from typing import Literal

from asgiref.sync import sync_to_async
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

from inventory.entry_events import Source, entry_changes_by
from modules.ai_assistant.inventory_tools import execute_inventory_tool, offered_tools


class EntryBatchItem(BaseModel):
    ref: str
    name: str
    entry_type: Literal["area", "shelf", "box", "article"]
    parent: str | None = Field(default=None, description="UUID or printed identifier of an existing parent.")
    parent_ref: str | None = Field(default=None, description="Ref of an earlier entry in this batch.")
    description: str = ""
    quantity: int = 1
    stock_tracking: bool = False
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    icon: str = ""


def create_server(token):
    inventory = token.inventory
    # Whoever created the token: what happens here is done in their name.
    user = token.created_by

    # These typed wrappers define MCP's public JSON schemas. All operation logic
    # delegates to the same functions used by the internal AI chat.
    server = FastMCP(
        "OpenInvento",
        json_response=True,
        stateless_http=True,
        # The path that openinvento/asgi.py passes on unchanged; the default is /mcp.
        streamable_http_path="/api/mcp/server",
        # The default only accepts localhost as host. Another website can't use this endpoint through
        # DNS rebinding either way, because every request needs a bearer token.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    offered = offered_tools(inventory, user)

    def tool(function):
        """Offer it as a tool if the role of the user allows it. There is a new server for every request."""
        return server.tool()(function) if function.__name__ in offered else function

    def execute(name, arguments):
        with entry_changes_by(user, Source.MCP, token.name):
            return execute_inventory_tool(inventory, user, name, arguments)

    async def run_tool(name, arguments):
        # FastMCP runs in the event loop, where Django refuses to use the database.
        return await sync_to_async(execute, thread_sensitive=True)(name, arguments)

    @tool
    async def search_entries(query: str = "", entry_type: str = "", limit: int = 20, category: str = "",
                             tags: list[str] | None = None) -> list[dict]:
        """Find entries or locations by words in their name, description, codes or text fields. All words have to match, in any order, so use few.

        The words are not looked up in tags and categories. Filter by those with category and tags (an entry needs all of them),
        with names from list_categories and list_tags.
        Use list_contents to see everything inside a location.
        """
        return await run_tool("search_entries", {
            "query": query, "entry_type": entry_type, "limit": limit, "category": category, "tags": tags or [],
        })

    @tool
    async def list_contents(identifier: str, limit: int = 50) -> dict:
        """List nested entries inside an area, shelf, or box by its UUID or printed identifier."""
        return await run_tool("list_contents", {"identifier": identifier, "limit": limit})

    @tool
    async def get_entry(identifier: str) -> dict:
        """Get a full inventory entry by UUID or printed identifier."""
        return await run_tool("get_entry", {"identifier": identifier})

    @tool
    async def list_categories() -> list[dict]:
        """List article categories in this inventory."""
        return await run_tool("list_categories", {})

    @tool
    async def list_tags() -> list[dict]:
        """List tags in this inventory."""
        return await run_tool("list_tags", {})

    @tool
    async def create_entry(name: str, entry_type: str, parent: str = "", description: str = "", quantity: int = 1,
                     stock_tracking: bool = False, category: str = "", tags: list[str] | None = None,
                     icon: str = "") -> dict:
        """Create an area, shelf, box, or article. For shelf/box, supply the UUID or printed identifier of a compatible parent; articles may be root entries, and an area can be at the top level or inside another area. Find an existing parent with search_entries first."""
        return await run_tool("create_entry", {
            "name": name, "entry_type": entry_type, "parent": parent, "description": description,
            "quantity": quantity, "stock_tracking": stock_tracking, "category": category,
            "tags": tags or [], "icon": icon,
        })

    @tool
    async def create_entries(entries: list[EntryBatchItem]) -> list[dict]:
        """Create related entries in one operation. Each entry needs a unique ref; use parent for an existing location and parent_ref to link to an earlier entry's ref. An area can be at the top level or inside another area."""
        return await run_tool(
            "create_entries",
            {"entries": [entry.model_dump(exclude_unset=True, exclude_none=True) for entry in entries]},
        )

    @tool
    async def update_entry(identifier: str, name: str | None = None, parent: str | None = None,
                     description: str | None = None, quantity: int | None = None,
                     stock_tracking: bool | None = None, category: str | None = None,
                     tags: list[str] | None = None, icon: str | None = None) -> dict:
        """Update an entry. Only supplied non-empty fields are changed; pass tags to replace all tags."""
        return await run_tool("update_entry", {
            "identifier": identifier, "name": name, "parent": parent, "description": description,
            "quantity": quantity, "stock_tracking": stock_tracking, "category": category,
            "tags": tags, "icon": icon,
        })

    @tool
    async def change_stock(identifier: str, change: int) -> dict:
        """Take pieces of an article out of the stock (a negative change) or add some. The change is relative, so
        use this and not update_entry when something was taken or added. Refused if there are not that many."""
        return await run_tool("change_stock", {"identifier": identifier, "change": change})

    @tool
    async def delete_entry(identifier: str, include_busy: bool = False) -> dict:
        """Delete an entry and its descendants. This action cannot be undone.

        Refused if something of it is lent out, reserved, returned with an open problem or held for buyers. Then tell the
        user what the error names, and only set include_busy after the user agreed to lose that too.
        """
        return await run_tool("delete_entry", {"identifier": identifier, "include_busy": include_busy})

    return server

"""One request for every route of this module, see account_auth/tests/tests_role_routes.py.

The MCP server itself is no route of Django, see test_roles.py.
"""

from account_auth.tests.tests_role_routes import Case

from ..models import MCPAccessToken

WITHOUT_ROLE = {}


def set_up(world):
    world.mcp_token, _ = MCPAccessToken.issue(inventory=world.inventory, user=world.member, name="Laptop")


def cases(world, user):
    about = f"/api/mcp/inventories/{world.inventory.pk}/"
    return {
        "MCPSettingsView.GET": Case("admin", "get", f"{about}settings/"),
        "MCPSettingsView.PATCH": Case("admin", "patch", f"{about}settings/", {"enabled": True}),
        "MCPTokenListCreateView.GET": Case("admin", "get", f"{about}tokens/"),
        "MCPTokenListCreateView.POST": Case("admin", "post", f"{about}tokens/", {"name": "Phone"}),
        "MCPTokenDeleteView.DELETE": Case("admin", "delete", f"{about}tokens/{world.mcp_token.pk}/"),
    }

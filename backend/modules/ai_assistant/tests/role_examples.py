"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from account_auth.tests.tests_role_routes import Case
from third_party_providers.models import ThirdPartyProvider

from ..models import AIAssistantSettings

WITHOUT_ROLE = {}


def set_up(world):
    world.llm = ThirdPartyProvider(
        inventory=world.inventory, provider="ollama", type="llm", name="Local", model_name="qwen3",
    )
    world.llm.api_key = ""
    world.llm.save()
    # Otherwise only Admins read the settings, see test_settings_roles.py.
    AIAssistantSettings.objects.create(inventory=world.inventory, members_see_settings=True)


def cases(world, user):
    inventory = str(world.inventory.pk)
    settings = f"/api/ai_assistant/inventories/{inventory}/settings/"
    chat = {"inventory": inventory, "provider": str(world.llm.pk), "message": "Where is my drill?"}
    return {
        # Both are switched off, so no model is asked.
        "LLMChatView.create": Case("read", "post", "/api/ai_assistant/chat/", chat, status=400),
        "AIQuickCreationView.POST": Case(
            "edit", "post", "/api/ai_assistant/quick-creation/", {"inventory": inventory, "prompt": "A drill"}, status=400,
        ),
        "AIAssistantSettingsView.GET": Case("read", "get", settings),
        "AIAssistantSettingsView.PATCH": Case("admin", "patch", settings, {"enabled": False}),
    }

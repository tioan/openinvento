from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, InventoryRole
from account_auth.roles import add_member
from inventory.models import Inventory
from test_support import meanwhile

from ..models import AIAssistantSettings


class SettingsRoleTests(TestCase):
    """Only Admins read the settings, unless they let all members do it. The chat is only shown to whoever reads them."""

    def setUp(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["ai_assistant"]
        settings.save()
        self.inventory = Inventory.objects.create(name="Workshop")
        self.clients = {role: self.client_with(role) for role in InventoryRole}
        self.url = f"/api/ai_assistant/inventories/{self.inventory.pk}/settings/"

    def client_with(self, role=None):
        user = CustomUser.objects.create_user(username=role.name.lower() if role else "stranger")
        if role:
            add_member(self.inventory, user, role)
        client = APIClient()
        client.force_authenticate(user)
        return client

    def switch(self, value):
        response = self.clients[InventoryRole.ADMIN].patch(self.url, {"members_see_settings": value}, format="json")
        self.assertEqual((response.status_code, response.json()["members_see_settings"]), (200, value))

    def readers(self):
        return {role for role, client in self.clients.items() if client.get(self.url).status_code == 200}

    def test_only_admins_read_them_at_first(self):
        response = self.clients[InventoryRole.EDITOR].get(self.url)
        self.assertEqual((response.status_code, response.json()["code"]), (403, "role_insufficient"))
        self.assertEqual(response.json()["params"], {"role": "editor", "required": "admin"})
        self.assertFalse(AIAssistantSettings.objects.exists())
        self.assertEqual(self.readers(), {InventoryRole.ADMIN})

    def test_the_switch_counts_at_once(self):
        self.switch(True)
        self.assertEqual(self.readers(), set(InventoryRole))
        self.switch(False)
        self.assertEqual(self.readers(), {InventoryRole.ADMIN})

    def test_only_admins_change_them_in_both_cases(self):
        for value in (True, False):
            self.switch(value)
            for role in (InventoryRole.VIEWER, InventoryRole.BORROWER, InventoryRole.EDITOR):
                with self.subTest(value=value, role=role.name):
                    response = self.clients[role].patch(self.url, {"members_see_settings": not value}, format="json")
                    self.assertEqual((response.status_code, response.json()["code"]), (403, "role_insufficient"))
        self.assertFalse(AIAssistantSettings.objects.get().members_see_settings)

    def test_strangers_get_a_404_in_both_cases(self):
        stranger = self.client_with()
        for value in (True, False):
            self.switch(value)
            self.assertEqual(stranger.get(self.url).status_code, 404)

    def test_another_setting_keeps_the_switch(self):
        AIAssistantSettings.objects.create(inventory=self.inventory, members_see_settings=True)
        with meanwhile(lambda: AIAssistantSettings.objects.update(members_see_settings=False)):
            response = self.clients[InventoryRole.ADMIN].patch(self.url, {"enabled": False}, format="json")
        self.assertEqual((response.status_code, response.json()["members_see_settings"]), (200, False))
        self.assertFalse(AIAssistantSettings.objects.get().members_see_settings)

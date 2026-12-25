"""Changing several instance settings in one request.

These tests describe what the app does today. Where that looks wrong, the test says so.
"""

from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from test_support import CREDENTIAL


class InstanceSettingsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL))
        self.settings = InstanceSettings.get_solo()
        self.settings.enabled_modules = []
        self.settings.save()

    def change(self, **data):
        response = self.client.patch("/api/instance-settings/", data, format="json")
        self.settings.refresh_from_db()
        return response

    def test_everything_in_one_request(self):
        response = self.change(enabled_modules=["loans"], allow_email_login=True, entry_history="1_year")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["enabled_modules"], ["loans"])
        self.assertEqual(self.settings.enabled_modules, ["loans"])
        self.assertTrue(self.settings.allow_email_login)
        self.assertEqual(self.settings.entry_history, "1_year")

    def test_a_wrong_module_list_saves_nothing(self):
        for modules in ("loans", ["loans", 5], ["loans", "loans"], ["unknown"]):
            with self.subTest(modules=modules):
                response = self.change(enabled_modules=modules, allow_email_login=True)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.settings.enabled_modules, [])
                self.assertFalse(self.settings.allow_email_login)

    def test_another_wrong_field_still_saves_the_modules(self):
        # Looks wrong: the request is refused, but the modules are switched already.
        response = self.change(enabled_modules=["loans"], entry_history="for a while", allow_email_login=True)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.settings.enabled_modules, ["loans"])
        self.assertFalse(self.settings.allow_email_login)
        self.assertEqual(self.settings.entry_history, "forever")

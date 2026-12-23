from dataclasses import replace
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, ModuleSetting
from inventory.models import Inventory
from test_support import CREDENTIAL

from ..manifest import SettingField
from ..module_settings import get_module_setting
from ..registry import get_available_modules

FIELDS = (
    SettingField(key="title", label="Title", type="string"),
    SettingField(key="pin", label="PIN", type="secret"),
    SettingField(key="active", label="Active", type="bool", default=True),
    SettingField(key="days", label="Days", type="number", default=7, min=1, max=90),
    SettingField(key="size", label="Size", type="select", options=(("s", "Small"), ("l", "Large")), default="s"),
)


class ModuleSettingsTests(TestCase):
    def setUp(self):
        module = next(module for module in get_available_modules() if module.name == "loans")
        self.module = replace(
            module, manifest=replace(module.manifest, instance_settings=FIELDS, inventory_settings=FIELDS),
        )
        others = tuple(module for module in get_available_modules() if module.name != "loans")
        for name in ("modules.module_settings.get_available_modules", "openinvento.views.get_available_modules"):
            patcher = patch(name, return_value=(self.module, *others))
            patcher.start()
            self.addCleanup(patcher.stop)

        self.admin = CustomUser.objects.create_superuser("admin", password=CREDENTIAL)
        self.member = CustomUser.objects.create_user("member", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Workshop")
        self.member.inventories.add(self.inventory)
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["loans"]
        settings.save()
        self.instance_url = "/api/modules/loans/settings/"
        self.inventory_url = f"{self.instance_url}{self.inventory.uuid}/"

    def client_of(self, user):
        client = APIClient()
        client.force_login(user)
        return client

    def fields(self, response):
        return {field["key"]: field for field in response.json()["fields"]}

    def test_defaults(self):
        fields = self.fields(self.client_of(self.admin).get(self.instance_url))
        self.assertEqual([fields[key].get("value") for key in ("title", "active", "days", "size")], [None, True, 7, "s"])
        self.assertEqual(fields["size"]["options"], [{"value": "s", "label": "Small"}, {"value": "l", "label": "Large"}])
        self.assertEqual((fields["days"]["min"], fields["days"]["max"]), (1, 90))
        self.assertFalse(fields["pin"]["has_value"])

    def test_change_and_reset(self):
        client = self.client_of(self.admin)
        response = client.patch(self.instance_url, {"title": "Hi", "active": False, "days": 30.0, "size": "l"}, format="json")
        self.assertEqual(response.status_code, 200)
        values = [get_module_setting("loans", key) for key in ("title", "active", "days", "size")]
        self.assertEqual(values, ["Hi", False, 30, "l"])
        client.patch(self.instance_url, {"title": "", "days": None}, format="json")
        self.assertIsNone(get_module_setting("loans", "title"))
        self.assertEqual(get_module_setting("loans", "days"), 7)
        self.assertFalse(get_module_setting("loans", "active"))

    def test_wrong_values_change_nothing(self):
        client = self.client_of(self.admin)
        wrong = {"title": 5, "active": 1, "days": 91, "size": "m", "pin": True, "other": "x"}
        for key, value in wrong.items():
            with self.subTest(key=key):
                response = client.patch(self.instance_url, {"size": "l", key: value}, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["params"]["parameter"], key)
        for value in (True, "7", 0, [7]):
            self.assertEqual(client.patch(self.instance_url, {"days": value}, format="json").status_code, 400)
        self.assertEqual(client.patch(self.instance_url, ["title"], format="json").status_code, 400)
        self.assertFalse(ModuleSetting.objects.exists())

    def test_secret_is_encrypted_and_never_returned(self):
        client = self.client_of(self.admin)
        response = client.patch(self.instance_url, {"pin": "0815-marker"}, format="json")
        self.assertNotContains(response, "0815-marker")
        self.assertTrue(self.fields(response)["pin"]["has_value"])
        self.assertNotIn("0815-marker", ModuleSetting.objects.get().value)
        self.assertEqual(get_module_setting("loans", "pin"), "0815-marker")
        with override_settings(SECRET_KEY="another-key"):  # nosec B106
            self.assertIsNone(get_module_setting("loans", "pin"))
        client.patch(self.instance_url, {"pin": None}, format="json")
        self.assertFalse(ModuleSetting.objects.exists())

    def test_stored_value_that_no_longer_fits_counts_as_not_set(self):
        ModuleSetting.objects.create(module="loans", key="days", value=500)
        ModuleSetting.objects.create(module="loans", key="pin", value=5)
        self.assertEqual(get_module_setting("loans", "days"), 7)
        self.assertIsNone(get_module_setting("loans", "pin"))
        self.assertTrue(self.fields(self.client_of(self.admin).get(self.instance_url))["pin"]["needs_value"])

    def test_inventories_are_separate(self):
        other = Inventory.objects.create(name="Other")
        self.client_of(self.member).patch(self.inventory_url, {"days": 3}, format="json")
        self.assertEqual(get_module_setting("loans", "days", inventory=self.inventory), 3)
        self.assertEqual(get_module_setting("loans", "days", inventory=other), 7)
        self.assertEqual(get_module_setting("loans", "days"), 7)

    def test_who_may(self):
        self.assertEqual(self.client_of(self.member).get(self.instance_url).status_code, 403)
        self.assertEqual(self.client_of(self.member).patch(self.instance_url, {"days": 3}, format="json").status_code, 403)
        self.assertIn(APIClient().get(self.instance_url).status_code, (302, 401, 403))
        stranger = CustomUser.objects.create_user("stranger", password=CREDENTIAL)
        self.assertEqual(self.client_of(stranger).get(self.inventory_url).status_code, 404)
        self.assertEqual(self.client_of(stranger).patch(self.inventory_url, {"days": 3}, format="json").status_code, 404)

    def test_disabled_module(self):
        InstanceSettings.objects.update(enabled_modules=[])
        self.assertEqual(self.client_of(self.admin).get(self.instance_url).status_code, 200)
        self.assertEqual(self.client_of(self.member).get(self.inventory_url).status_code, 404)

    def test_module_without_settings(self):
        client = self.client_of(self.admin)
        self.assertEqual(client.get("/api/modules/metrics/settings/").status_code, 404)
        self.assertEqual(client.get("/api/modules/nothing/settings/").status_code, 404)
        with self.assertRaises(LookupError):
            get_module_setting("loans", "nothing")

    def test_module_lists(self):
        client = self.client_of(self.member)
        self.assertEqual(client.get("/api/modules/").json()["inventory_settings"], {"loans": "Loans"})
        modules = {module["name"]: module for module in client.get("/api/instance-settings/").json()["available_modules"]}
        self.assertTrue(modules["loans"]["has_settings"])
        self.assertFalse(modules["metrics"]["has_settings"])

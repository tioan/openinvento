"""Rules for the providers of an inventory over the API, and how their keys are stored.

These tests describe what the app does today. Where that looks wrong, the test says so.
"""

from django.db import connection
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from inventory.models import Inventory
from test_support import CREDENTIAL

from ..catalog import PROVIDER_CONFIGURATIONS
from ..models import ThirdPartyProvider
from ..services import get_inventory_provider_api_key

ADDRESS = "/api/third-party-providers/"
FIRST_KEY = "first-key-4711"
SECOND_KEY = "second-key-0815"


class ProviderTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = CustomUser.objects.create_user(username="owner", password=CREDENTIAL)
        cls.inventory = Inventory.objects.create(name="Home")
        cls.other = Inventory.objects.create(name="Club")
        cls.foreign = Inventory.objects.create(name="Somebody else")
        cls.inventory.users.add(cls.user)
        cls.other.users.add(cls.user)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def add(self, **data):
        return self.client.post(ADDRESS, {
            "inventory": str(self.inventory.pk), "provider": "gemini", "type": "llm", "name": "Gemini", "api_key": FIRST_KEY,
            **data,
        }, format="json")

    def added(self, **data):
        response = self.add(**data)
        self.assertEqual(response.status_code, 201, response.data)
        return ThirdPartyProvider.objects.get(pk=response.data["uuid"])

    def change(self, provider, /, **data):
        response = self.client.patch(f"{ADDRESS}{provider.pk}/", data, format="json")
        provider.refresh_from_db()
        return response

    def assert_refused(self, response, field):
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(list(response.data["fields"]), [field])


class ProviderRuleTests(ProviderTestCase):
    def test_every_configuration_can_be_added_with_what_it_asks_for(self):
        for configuration in PROVIDER_CONFIGURATIONS:
            with self.subTest(provider=configuration["provider"], type=configuration["type"]):
                data = {
                    "inventory": str(self.inventory.pk), "provider": configuration["provider"], "type": configuration["type"],
                    "name": f"{configuration['provider']} {configuration['type']}",
                }
                if configuration["requires_api_key"]:
                    self.assert_refused(self.client.post(ADDRESS, data, format="json"), "api_key")
                    data["api_key"] = FIRST_KEY
                if configuration.get("requires_model") and not configuration.get("default_model"):
                    self.assert_refused(self.client.post(ADDRESS, data, format="json"), "model_name")
                    data["model_name"] = "a-model"

                response = self.client.post(ADDRESS, data, format="json")

                self.assertEqual(response.status_code, 201, response.data)
                self.assertEqual(
                    response.data["model_name"], data.get("model_name") or configuration.get("default_model", ""),
                )
                self.assertEqual(response.data["has_api_key"], configuration["requires_api_key"])

    def test_the_type_has_to_fit_the_provider(self):
        self.assert_refused(self.add(type="barcode_lookup"), "provider")
        self.assert_refused(self.add(provider="unknown"), "provider")
        self.assert_refused(self.change(self.added(), type="barcode_lookup"), "provider")

    def test_an_empty_model_is_refused_where_one_is_needed(self):
        self.assert_refused(self.add(model_name=" "), "model_name")
        provider = self.added()
        self.assert_refused(self.change(provider, model_name=""), "model_name")
        self.assertEqual(provider.model_name, "gemini-3.5-flash-lite")

    def test_the_address_of_a_server_cant_be_set(self):
        self.assert_refused(self.add(api_url="https://llm.example"), "api_url")
        provider = self.added()
        self.assert_refused(self.change(provider, api_url="https://llm.example"), "api_url")
        self.assertEqual(provider.api_url, "")

    def test_a_provider_stays_in_its_inventory(self):
        provider = self.added()

        self.assert_refused(self.change(provider, inventory=str(self.other.pk)), "inventory")

        self.assertEqual(provider.inventory, self.inventory)
        self.assertEqual(self.change(provider, inventory=str(self.inventory.pk), name="Same").status_code, 200)

    def test_somebody_elses_inventory(self):
        foreign = ThirdPartyProvider.objects.create(inventory=self.foreign, provider="ollama", type="llm", name="Hidden")

        self.assert_refused(self.add(inventory=str(self.foreign.pk)), "inventory")
        self.assertEqual(self.client.get(f"{ADDRESS}{foreign.pk}/").status_code, 404)
        self.assertEqual(self.client.delete(f"{ADDRESS}{foreign.pk}/").status_code, 404)
        self.assertEqual(self.client.get(ADDRESS, {"inventory": str(self.foreign.pk)}).data, [])

    def test_the_list_can_be_limited_to_an_inventory(self):
        self.added()
        self.added(inventory=str(self.other.pk), name="Other")

        self.assertEqual(len(self.client.get(ADDRESS).data), 2)
        self.assertEqual(
            [item["name"] for item in self.client.get(ADDRESS, {"inventory": str(self.other.pk)}).data], ["Other"],
        )

    def test_the_name_is_unique_for_a_provider_in_an_inventory(self):
        self.added()

        self.assertEqual(self.add().status_code, 400)
        self.added(inventory=str(self.other.pk))
        self.added(provider="openai")

    def test_the_newest_change_decides_which_one_is_used(self):
        first = self.added(name="First")
        self.added(name="Second", api_key=SECOND_KEY)
        self.assertEqual(get_inventory_provider_api_key(self.inventory.pk, provider_type="llm"), ("gemini", SECOND_KEY))

        self.change(first, name="First, changed")

        self.assertEqual(get_inventory_provider_api_key(self.inventory.pk, provider_type="llm"), ("gemini", FIRST_KEY))
        self.assertEqual(get_inventory_provider_api_key(self.inventory.pk, "gemini", "llm"), ("gemini", FIRST_KEY))
        self.assertEqual(get_inventory_provider_api_key(self.inventory.pk, "openai", "llm"), (None, None))
        self.assertEqual(get_inventory_provider_api_key(self.other.pk, provider_type="llm"), (None, None))


class ProviderKeyTests(ProviderTestCase):
    def stored(self, provider):
        """The row as it is in the database, without the model that decrypts the key."""
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM inventory_thirdpartyprovider WHERE name = %s", [provider.name])
            return repr(cursor.fetchone())

    def test_the_key_is_stored_encrypted_and_never_sent(self):
        response = self.add()
        provider = ThirdPartyProvider.objects.get(pk=response.data["uuid"])

        self.assertNotIn(FIRST_KEY, self.stored(provider))
        self.assertEqual(provider.api_key, FIRST_KEY)
        detail = self.client.get(f"{ADDRESS}{provider.pk}/")
        for answer in (response, detail, self.client.get(ADDRESS)):
            self.assertNotIn(FIRST_KEY, answer.content.decode())
            self.assertNotIn(provider.encrypted_api_key, answer.content.decode())
        self.assertTrue(detail.data["has_api_key"])

    def test_a_new_key_replaces_the_old_one(self):
        provider = self.added()
        before = provider.encrypted_api_key

        response = self.change(provider, api_key=SECOND_KEY)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn(SECOND_KEY, response.content.decode())
        self.assertNotIn(before, self.stored(provider))
        self.assertNotIn(SECOND_KEY, self.stored(provider))
        self.assertEqual(provider.api_key, SECOND_KEY)

    def test_other_changes_keep_the_key(self):
        provider = self.added()

        self.assertEqual(self.change(provider, name="Renamed", model_name="other-model").status_code, 200)

        self.assertEqual((provider.name, provider.model_name), ("Renamed", "other-model"))
        self.assertEqual(provider.api_key, FIRST_KEY)

    def test_the_key_cant_be_emptied(self):
        provider = self.added()

        self.assert_refused(self.change(provider, api_key=""), "api_key")

        self.assertEqual(provider.api_key, FIRST_KEY)

    def test_another_provider_gets_the_key_of_the_old_one(self):
        # Looks wrong: the key for one company is sent to the other. The app offers no change of the provider.
        provider = self.added()

        response = self.change(provider, provider="openai")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(get_inventory_provider_api_key(self.inventory.pk, "openai", "llm"), ("openai", FIRST_KEY))

    def test_the_key_can_only_be_read_with_the_secret_key_of_the_instance(self):
        provider = self.added()

        with override_settings(SECRET_KEY="another-secret-key-of-another-instance"), self.assertRaises(Exception) as raised:
            _ = provider.api_key

        self.assertEqual(type(raised.exception).__name__, "InvalidToken")

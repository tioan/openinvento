"""The value of articles in the export of an inventory and in the metrics."""

import csv
import io
import zipfile
from unittest import mock

from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory.export_utils import generate_inventory_csv_export
from inventory.models import Inventory, InventoryEntry
from modules import export_columns, more_metrics
from test_support import without_times

from ..exports import COLUMNS
from ..models import PurchaseSettings
from .tests_values import ValuesTestCase


class ExportTests(ValuesTestCase):
    def setUp(self):
        super().setUp()
        self.set_quantity(2)
        self.purchase(self.line("12.34", quantity=2))
        self.replace("56.78", currency="CHF")

    def export(self, user=None, client=None):
        if client is None:
            client = APIClient()
            client.force_authenticate(user)
        response = client.get(f"/api/inventories/{self.inventory.pk}/export/")
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
            return {name: archive.read(name).decode("utf-8-sig") for name in archive.namelist()}

    def rows(self, user):
        return {row["name"]: row for row in csv.DictReader(io.StringIO(self.export(user)["entries.csv"]))}

    def values(self, user, name="Clamp"):
        return [self.rows(user)[name][column] for column in COLUMNS]

    def assertHidden(self, files):
        for name, text in files.items():
            for secret in ("12.34", "113.56", "56.78", "purchase_value", "value_currency", "replacement_value"):
                self.assertNotIn(secret, without_times(text), name)

    def test_who_may_see_purchases_gets_the_values(self):
        self.entry("Garage", entry_type="area")
        self.entry("Saw")
        for user in (self.owner, self.recorder, self.viewer):
            self.assertEqual(self.values(user), ["12.34", "EUR", "price", "113.56", "CHF"])
        for name in ("Garage", "Saw"):
            self.assertEqual(self.values(self.viewer, name), [""] * 5)

    def test_what_is_not_the_whole_value_says_so(self):
        dear = self.purchase(self.line("40.00", pieces=[{"serial_number": "SN-1"}]), currency="USD")
        self.assertEqual(self.values(self.viewer)[:3], ["", "", "currencies"])
        self.call(self.recorder, "patch", f"purchases/{dear['uuid']}/", {
            "lines": [{"id": dear["lines"][0]["id"], "amount": None}],
        })
        self.assertEqual(self.values(self.viewer)[:3], ["6.17", "EUR", "at_least"])

    def test_nobody_else_gets_a_column(self):
        self.assertHidden(self.export(self.member))
        self.member.is_superuser = True
        self.member.save()
        self.assertHidden(self.export(self.member))
        _, secret = UserAPIKey.objects.create_key(name="backup", user=self.owner)
        with_key = APIClient()
        with_key.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        self.assertHidden(self.export(client=with_key))
        InstanceSettings.objects.update(enabled_modules=[])
        self.assertHidden(self.export(self.owner))

    def test_without_a_user_there_are_no_columns_of_modules(self):
        with generate_inventory_csv_export(self.inventory) as exported, zipfile.ZipFile(exported) as archive:
            self.assertHidden({name: archive.read(name).decode("utf-8-sig") for name in archive.namelist()})

    def test_the_other_columns_are_the_same_for_everybody(self):
        own, other = self.rows(self.member)["Clamp"], self.rows(self.owner)["Clamp"]
        self.assertEqual(own, {name: value for name, value in other.items() if name not in COLUMNS})

    def test_two_modules_can_not_have_the_same_column(self):
        with mock.patch.dict(export_columns._registered), self.assertRaises(ValueError):
            export_columns.register_export_columns("other", ("purchase_value",), lambda *_: None)

    def test_a_module_can_not_replace_a_column_of_the_core(self):
        with mock.patch.dict(export_columns._registered), self.assertRaises(ValueError):
            export_columns.register_export_columns("other", ("image_archive_file",), lambda *_: None)


class MetricsTests(ValuesTestCase):
    def setUp(self):
        super().setUp()
        InstanceSettings.objects.update(enabled_modules=["purchases", "metrics"])
        self.set_quantity(2)
        self.purchase(self.line("12.34", quantity=2))
        self.entry("Saw")

    def scrape(self, user, with_key=True):
        client = APIClient()
        if with_key:
            _, secret = UserAPIKey.objects.create_key(name="prometheus", user=user)
            client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        else:
            client.force_authenticate(user)
        response = client.get("/api/metrics/")
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def values(self, user, **options):
        return [line for line in self.scrape(user, **options).splitlines()
                if line.startswith(("openinvento_inventory_value", "openinvento_inventory_entries_with"))]

    def test_the_keys_of_those_who_may_see_purchases(self):
        inventory = f'inventory_uuid="{self.inventory.pk}"'
        expected = [
            f'openinvento_inventory_value{{{inventory},currency="EUR"}} 12.34',
            f"openinvento_inventory_entries_without_price{{{inventory}}} 1",
            f"openinvento_inventory_entries_with_incomplete_price{{{inventory}}} 0",
        ]
        for user in (self.owner, self.recorder, self.viewer):
            self.assertEqual(self.values(user), expected)
        self.assertEqual(self.values(self.viewer, with_key=False), expected)

    def test_nobody_else_not_even_an_administrator(self):
        administrator = CustomUser.objects.create_superuser(username="admin", password=None)
        self.member.is_superuser = True
        self.member.save()
        for user in (administrator, self.member, self.stranger):
            text = self.scrape(user)
            self.assertNotIn("openinvento_inventory_value", text)
            self.assertNotIn("price", text)
            self.assertNotIn("12.34", text)
        # The counts of the inventory are there as before.
        self.assertIn(f'openinvento_inventory_entries{{inventory_uuid="{self.inventory.pk}",type="article"}} 2', self.scrape(administrator))

    def test_former_members_get_nothing(self):
        self.inventory.users.remove(self.owner, self.viewer)
        self.assertEqual((self.values(self.owner), self.values(self.viewer)), ([], []))

    def test_every_inventory_and_currency_on_its_own(self):
        second = Inventory.objects.create(name="Second")
        second.users.add(self.owner, self.viewer)
        PurchaseSettings.objects.create(inventory=second, owner=self.owner, currency="CHF")
        # Nobody has set purchases up here.
        third = Inventory.objects.create(name="Third")
        third.users.add(self.owner)
        saw = InventoryEntry.objects.get(name="Saw")
        self.purchase(self.line("5.00", entry=saw), currency="USD")
        found = {line for line in self.values(self.owner) if line.startswith("openinvento_inventory_value")}
        self.assertEqual(found, {
            f'openinvento_inventory_value{{inventory_uuid="{self.inventory.pk}",currency="EUR"}} 12.34',
            f'openinvento_inventory_value{{inventory_uuid="{self.inventory.pk}",currency="USD"}} 5.00',
            f'openinvento_inventory_value{{inventory_uuid="{second.pk}",currency="CHF"}} 0',
        })
        # The viewer sees purchases only in the first one.
        self.assertFalse([line for line in self.values(self.viewer) if str(second.pk) in line])

    def test_nothing_while_purchases_are_disabled(self):
        InstanceSettings.objects.update(enabled_modules=["metrics"])
        self.assertEqual(self.values(self.owner), [])

    def test_without_a_module_that_adds_metrics(self):
        with mock.patch.object(more_metrics, "_registered", {}):
            self.assertEqual(self.values(self.owner), [])

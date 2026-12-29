import ipaddress
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, UserAPIKey
from inventory.models import Inventory, InventoryEntry

from .. import queue
from ..models import LabelPrinter, PrintJob
from .fake_printer import FakePrinter

THIS_COMPUTER = (ipaddress.ip_network("127.0.0.0/8"),)


@override_settings(LABEL_PRINTERS_ALLOWED_NETWORKS=THIS_COMPUTER, APP_URL="https://inventory.example")
class PrinterTestCase(TestCase):
    """A workshop with a printer, and an inventory elsewhere without one."""

    def setUp(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["label_printers"]
        settings.save()
        self.fake = FakePrinter()
        self.addCleanup(self.fake.close)
        for target, value in (
            ("sending.PORT", self.fake.port), ("snmp.PORT", self.fake.status_port), ("snmp.TIMEOUT_SECONDS", 0.3),
            ("sending.WATCH_AT_LEAST_SECONDS", 0.2), ("sending.WATCH_PAUSE", 0.05),
        ):
            patcher = patch(f"modules.label_printers.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.inventory, self.elsewhere = (Inventory.objects.create(name=name) for name in ("Workshop", "Elsewhere"))
        self.anna, self.ben = (self.new_user(name, self.inventory) for name in ("anna", "ben"))
        self.stranger = self.new_user("stranger", self.elsewhere)
        self.admin = self.new_user("admin")
        self.admin.is_superuser = True
        self.admin.save()
        self.printer = LabelPrinter.objects.create(name="Tape", host="127.0.0.1")
        self.printer.assignments.create(inventory=self.inventory)
        self.drill, self.saw, self.lamp = (self.entry(name) for name in ("Drill", "Säge Q", "Lamp"))

    @staticmethod
    def new_user(name, *inventories):
        user = CustomUser.objects.create_user(username=name)
        user.inventories.add(*inventories)
        return user

    def entry(self, name, inventory=None):
        return InventoryEntry.objects.create(name=name, type="article", inventory=inventory or self.inventory)

    def call(self, method, path, data=None, user=None, status=200, client=None):
        if client is None:
            client = APIClient()
            client.force_authenticate(user or self.anna)
        response = getattr(client, method)(f"/api/label-printers/{path}", data, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json() if response.content else None

    def key(self, scope, user=None):
        _, secret = UserAPIKey.objects.create_key(name=scope, user=user or self.anna, scope=scope)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        return client

    def order(self, *entries, **values):
        """What the page sends to print."""
        return {
            "uuid": str(uuid4()), "printer": str(self.printer.pk), "inventory": str(self.inventory.pk),
            "uuids": [str(entry.pk) for entry in entries or (self.drill,)], **values,
        }

    def new_job(self, *entries, user=None, **values):
        return PrintJob.objects.get(pk=self.call("post", "jobs/", self.order(*entries, **values), user=user, status=201)["uuid"])

    def work(self, job=None):
        queue.print_due_jobs()
        self.assertEqual(self.fake.problems, [])
        if job is not None:
            job.refresh_from_db()
            return job.state, job.error

    @property
    def printed(self):
        return self.fake.state.pages

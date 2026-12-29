from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from inventory.models import Inventory, InventoryEntry

from ..models import Kit, KitItem, Loan, Reservation


class ReservationAndKitFilterTests(TestCase):
    def setUp(self):
        InstanceSettings.get_solo()
        InstanceSettings.objects.update(enabled_modules=["loans"])
        self.user = CustomUser.objects.create_user(username="owner")
        self.inventory, self.other = (Inventory.objects.create(name=name) for name in ("Workshop", "Elsewhere"))
        self.inventory.users.add(self.user)
        self.other.users.add(self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.camera, self.battery, self.lamp = (self.add(name) for name in ("Camera", "Battery", "Lamp"))

    def add(self, name):
        return InventoryEntry.objects.create(name=name, inventory=self.inventory, type="article")

    def names(self, **params):
        response = self.client.get("/api/search/", {"inventory": "all", **params})
        self.assertEqual(response.status_code, 200, response.content)
        return [entry["name"] for entry in response.json()]

    def reserve(self, entry, start, end, **values):
        today = timezone.localdate()
        return Reservation.objects.create(
            entry=entry, reserved_by=self.user, starts_on=today + timedelta(days=start), ends_on=today + timedelta(days=end), **values,
        )

    def test_reserved_now_or_later(self):
        self.reserve(self.camera, 5, 6)
        self.reserve(self.battery, -2, 0)
        self.reserve(self.lamp, -5, -1)
        self.assertEqual(self.names(reservation="reserved"), ["Battery", "Camera"])

    def test_not_cancelled_or_lent_out(self):
        self.reserve(self.camera, 1, 2, cancelled_at=timezone.now())
        self.reserve(self.lamp, 0, 2, loan=Loan.objects.create(entry=self.lamp, lent_by=self.user))
        self.assertEqual(self.names(reservation="reserved"), [])

    def test_in_a_kit(self):
        kit = Kit.objects.create(name="Shoot", inventory=self.inventory)
        for entry in (self.camera, self.battery):
            KitItem.objects.create(kit=kit, entry=entry)
        self.assertEqual(self.names(kit="any"), ["Battery", "Camera"])
        InventoryEntry.objects.filter(pk=self.battery.pk).update(inventory=self.other)
        self.assertEqual(self.names(kit="any"), ["Camera"])

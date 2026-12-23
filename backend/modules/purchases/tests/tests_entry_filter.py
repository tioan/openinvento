from rest_framework.test import APIClient

from inventory.models import InventoryEntry

from ..models import InventoryKind, Purchase, PurchaseSettings
from .base import PurchasesTestCase


class PurchaseFilterTests(PurchasesTestCase):
    def setUp(self):
        super().setUp()
        InventoryEntry.objects.create(name="Vise", inventory=self.inventory, type="article")
        InventoryEntry.objects.create(name="Room", inventory=self.inventory, type="area")
        self.purchase()

    def search(self, user, value, inventory="all"):
        return self.request(user, "/api/search/", {"inventory": inventory, "purchase": value})

    @staticmethod
    def request(user, path, params):
        client = APIClient()
        client.force_authenticate(user)
        return client.get(path, params)

    def names(self, user, value):
        response = self.search(user, value)
        self.assertEqual(response.status_code, 200, response.content)
        return [entry["name"] for entry in response.json()]

    def choices(self, user):
        response = self.request(user, "/api/search/filters/", {"inventory": "all"})
        return {module["name"]: [choice["value"] for choice in module["choices"]] for module in response.json()["modules"]}["purchase"]

    def test_with_and_without_a_purchase(self):
        for user in (self.owner, self.recorder, self.viewer):
            self.assertEqual((self.names(user, "recorded"), self.names(user, "missing")), (["Clamp"], ["Vise"]))
            self.assertEqual(self.choices(user), ["recorded", "missing"])

    def test_others_learn_nothing(self):
        for user in (self.member, self.stranger):
            self.assertEqual(self.choices(user), [])
            for value in ("recorded", "missing"):
                self.assertEqual(self.search(user, value).json()["code"], "invalid_parameter")

    def test_only_inventories_whose_purchases_the_user_sees(self):
        self.viewer.inventories.add(self.elsewhere)
        InventoryEntry.objects.create(name="Lamp", inventory=self.elsewhere, type="article")
        self.assertEqual(self.names(self.viewer, "missing"), ["Vise"])

    def test_a_purchase_stays_where_it_was_recorded(self):
        self.viewer.inventories.add(self.elsewhere)
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=self.elsewhere)
        self.assertEqual((self.names(self.viewer, "recorded"), self.names(self.viewer, "missing")), ([], ["Vise"]))

    def test_a_cancelled_purchase_is_none(self):
        PurchaseSettings.objects.update(kind=InventoryKind.COMMERCIAL)
        purchase = Purchase.objects.get()
        response = self.call(self.recorder, "post", f"purchases/{purchase.pk}/cancel/", {"reason": "Ordered twice"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((self.names(self.viewer, "recorded"), self.names(self.viewer, "missing")), ([], ["Clamp", "Vise"]))

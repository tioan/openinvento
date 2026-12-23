from django.utils import timezone

from inventory.models import Inventory, InventoryEntry

from ..models import Offer
from .tests_kits import KitTestCase


class SaleFilterTests(KitTestCase):
    def names(self, value, **params):
        response = self.client.get("/api/search/", {"inventory": str(self.inventory.pk), "sale": value, **params})
        self.assertEqual(response.status_code, 200, response.content)
        return sorted(entry["name"] for entry in response.json())

    def hold(self, **fields):
        response = self.client.post(f"/api/sales/entries/{self.article.pk}/holds/", {"quantity": 1, **fields}, format="json")
        self.assertEqual(response.status_code, 201, response.content)

    def test_offered_or_not(self):
        InventoryEntry.objects.create(name="Room", inventory=self.inventory, type="area")
        self.assertEqual((self.names("offered"), self.names("not_offered")), ([], ["Clamp", "Saw"]))
        self.offer(price="5")
        self.assertEqual((self.names("offered"), self.names("not_offered")), (["Clamp"], ["Saw"]))
        self.assertEqual(self.names("offered", q="saw"), [])
        # A sale of the last piece ended it.
        Offer.objects.update(ended_at=timezone.now())
        self.assertEqual((self.names("offered"), self.names("not_offered")), ([], ["Clamp", "Saw"]))

    def test_the_articles_of_an_offered_kit_are_for_sale(self):
        self.assertEqual(self.offer_kit().status_code, 200)
        self.assertEqual((self.names("offered"), self.names("not_offered")), (["Clamp", "Saw"], []))

    def test_without_a_price(self):
        self.offer(price=None)
        self.offer(self.saw, price="0")
        self.assertEqual(self.names("no_price"), ["Clamp"])
        Offer.objects.update(only_in_kits=True)
        self.assertEqual(self.names("no_price"), [])

    def test_held(self):
        self.offer(price="5")
        self.assertEqual(self.names("held"), [])
        self.hold()
        self.assertEqual(self.names("held"), ["Clamp"])
        self.offer_kit()
        self.assertEqual(self.hold_kit().status_code, 201)
        self.assertEqual(self.names("held"), ["Clamp", "Saw"])

    def test_nothing_of_it_follows_an_article_to_another_inventory(self):
        self.offer(price=None)
        self.hold()
        other = Inventory.objects.create(name="Elsewhere")
        other.users.add(self.inventory.users.first())
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=other)
        found = {value: self.names(value, inventory=str(other.pk)) for value in ("offered", "not_offered", "no_price", "held")}
        self.assertEqual(found, {"offered": [], "not_offered": ["Clamp"], "no_price": [], "held": []})

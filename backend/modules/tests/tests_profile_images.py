"""Where pages of core and modules name people, they also send their pictures, and nowhere else."""

from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings
from account_auth.tests.tests_profile_images import ProfileImageTestCase
from inventory.export_utils import generate_inventory_csv_export
from inventory.models import InventoryEntry
from modules.collections.models import Collection
from modules.loans.models import Loan, LoanCheck, LoanSettings, Reservation
from modules.purchases.models import PurchaseSettings
from modules.sales.models import SalesSettings
from modules.stocktake.models import Stocktake


class PicturesNextToNamesTests(ProfileImageTestCase):
    def setUp(self):
        super().setUp()
        instance = InstanceSettings.get_solo()
        instance.enabled_modules = ["collections", "loans", "purchases", "sales", "stocktake"]
        instance.save()
        self.drill = InventoryEntry.objects.create(name="Drill", type="article", inventory=self.workshop, quantity=3)
        self.anna_image = self.address_of(self.anna)

    def get(self, user, url, **params):
        response = self.as_user(user).get(url, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_history(self):
        self.as_user(self.anna).patch(f"/api/entries/{self.drill.pk}/", {"name": "Big drill"}, format="json")
        self.as_user(self.ben).patch(f"/api/entries/{self.drill.pk}/", {"name": "Small drill"}, format="json")

        for url in (f"/api/entries/{self.drill.pk}/history/", f"/api/inventories/{self.workshop.pk}/history/"):
            rows = self.get(self.ben, url)["results"]
            self.assertEqual([(row["user"], row["user_image"]) for row in rows[:2]], [("Ben", None), ("Anna", self.anna_image)])
        self.assertIsNone(self.get(self.ben, f"/api/entries/{self.drill.pk}/history/")["last_change"]["user_image"])

        # She left: her name stays, her picture doesn't.
        self.anna.inventories.clear()
        [row] = [row for row in self.get(self.ben, url)["results"] if row["user"] == "Anna"]
        self.assertIsNone(row["user_image"])
        # Nobody has a picture after the account is gone.
        self.anna.delete()
        self.assertEqual({row["user_image"] for row in self.get(self.ben, url)["results"]}, {None})

    def test_reservations_and_calendar_hide_the_picture_with_the_name(self):
        today = timezone.localdate()
        Reservation.objects.create(
            entry=self.drill, reserved_by=self.anna, quantity=1, starts_on=today, ends_on=today + timedelta(days=1),
        )

        def seen(user):
            period = {"from": today.isoformat(), "to": today.isoformat()}
            [item] = self.get(user, f"/api/loans/calendar/{self.workshop.pk}/", **period)
            [reservation] = self.get(user, "/api/loans/reservations/", inventory=str(self.workshop.pk))
            self.assertEqual(item["user_name"], reservation["reserved_by_name"])
            self.assertEqual(item["user_image"], reservation["reserved_by_image"])
            return item["user_name"], item["user_image"]

        self.assertEqual(seen(self.anna), ("Anna", self.anna_image))
        self.assertEqual(seen(self.ben), (None, None))
        LoanSettings.objects.create(inventory=self.workshop, show_names=True)
        self.assertEqual(seen(self.ben), ("Anna", self.anna_image))

    def test_loans_and_problems_of_an_entry(self):
        loan = Loan.objects.create(entry=self.drill, lent_by=self.anna, quantity=1)
        back = Loan.objects.create(entry=self.drill, lent_by=self.anna, quantity=1, returned_at=timezone.now())
        LoanCheck.objects.create(
            loan=back, kind="return", position=0, text="Clean?", required=True, state="problem", recorded_by=self.anna,
        )

        def seen(user):
            [shown] = self.get(user, f"/api/loans/entries/{self.drill.pk}/")["loans"]
            [listed] = self.get(user, "/api/loans/problems/", inventory=str(self.workshop.pk))
            self.assertEqual(shown["id"], loan.pk)
            return shown["lent_by_name"], shown["lent_by_image"], listed["recorded_by_name"], listed["recorded_by_image"]

        self.assertEqual(seen(self.ben), (None,) * 4)
        LoanSettings.objects.create(inventory=self.workshop, show_names=True)
        self.assertEqual(seen(self.ben), ("Anna", self.anna_image) * 2)

    def test_stocktake(self):
        stocktake = Stocktake.objects.create(
            inventory=self.workshop, name="Spring", scope="inventory", started_by=self.anna, finished_by=self.ben,
            finished_at=timezone.now(),
        )
        [listed] = self.get(self.ben, "/api/stocktake/stocktakes/", inventory=str(self.workshop.pk))
        shown = self.get(self.ben, f"/api/stocktake/stocktakes/{stocktake.pk}/")
        for data in (listed, shown):
            self.assertEqual((data["started_by"]["image"], data["finished_by"]["image"]), (self.anna_image, None))

    def test_owner_of_a_collection(self):
        collection = Collection.objects.create(inventory=self.workshop, name="Camping", owner=self.anna)
        self.assertEqual(self.get(self.ben, f"/api/collections/{collection.pk}/")["owner"]["image"], self.anna_image)
        [listed] = self.get(self.admin, "/api/collections/administration/")["collections"]
        self.assertEqual(listed["owner"]["image"], self.anna_image)

        collection.public_token, collection.is_public = "camping-token", True
        collection.save()
        response = APIClient().get("/api/collections/public/camping-token/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("profile_images", response.content.decode())

    def test_owner_of_the_sales_page(self):
        SalesSettings.objects.create(inventory=self.workshop, currency="EUR", owner=self.anna)
        data = self.get(self.ben, f"/api/sales/inventories/{self.workshop.pk}/")
        self.assertEqual(data["owner"]["image"], self.anna_image)

    def test_members_in_the_purchase_settings(self):
        PurchaseSettings.objects.create(inventory=self.workshop, currency="EUR", owner=self.ben)
        [member] = self.get(self.ben, f"/api/purchases/inventories/{self.workshop.pk}/")["members"]
        self.assertEqual((member["name"], member["image"]), ("Anna", self.anna_image))
        self.assertNotIn("members", self.get(self.anna, f"/api/purchases/inventories/{self.workshop.pk}/"))

    def test_the_export_has_none(self):
        self.as_user(self.anna).patch(f"/api/entries/{self.drill.pk}/", {"name": "Big drill"}, format="json")
        with generate_inventory_csv_export(self.workshop, self.anna, history_names=True) as archive:
            self.assertNotIn(b"profile_images", archive.read())

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings
from inventory.models import InventoryEntry
from modules.loans.models import Loan

from ..models import CollectionEntry
from .tests_public import PublicTestCase


class PublicLoanStatusTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        self.set_modules("collections", "loans")
        self.publish()

    def set_modules(self, *names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(names)
        settings.save()

    def statuses(self):
        response = self.view()
        self.assertEqual(response.status_code, 200)
        return {entry["name"]: entry["availability"] for entry in response.json()["entries"]}

    def test_lent_out_until_returned(self):
        self.assertEqual(self.statuses(), {"Bits": "available", "Drill": "available"})

        # Recorded by any member, not only the owner of the collection.
        loan = Loan.objects.create(entry=self.drill, lent_by=self.member)
        self.assertEqual(self.statuses(), {"Bits": "available", "Drill": "lent_out"})

        loan.returned_at = timezone.now()
        loan.save()
        self.assertEqual(self.statuses(), {"Bits": "available", "Drill": "available"})

    def test_article_with_pieces_left_is_available(self):
        InventoryEntry.objects.filter(pk=self.drill.pk).update(quantity=10)
        Loan.objects.create(entry=self.drill, lent_by=self.member)

        self.assertEqual(self.statuses()["Drill"], "available")

    def test_nothing_else_about_the_loan_is_public(self):
        Loan.objects.create(
            entry=self.drill, lent_by=self.member, notes="SECRET note", due_at="2031-05-06T00:00:00Z",
            lent_at="2030-01-02T00:00:00Z",
        )

        response = self.view()

        for entry in response.json()["entries"]:
            self.assertEqual(set(entry), {
                "id", "name", "photos", "availability", "can_choose_quantity", "can_request", "offer", "manufacturer", "category", "tags",
                "area", "quantity", "identifier", "group",
            })
        body = response.content.decode()
        for private in ("SECRET", "2031", "2030", self.member.username, str(self.member.uuid)):
            self.assertNotIn(private, body)

    def test_no_status_while_loans_is_disabled(self):
        Loan.objects.create(entry=self.drill, lent_by=self.member)
        self.set_modules("collections")

        self.assertEqual(self.statuses(), {"Bits": None, "Drill": None})

    def test_query_count_does_not_depend_on_the_number_of_entries(self):
        with CaptureQueriesContext(connection) as few:
            self.view()
        for number in range(10):
            entry = InventoryEntry.objects.create(
                name=f"Tool {number}", inventory=self.inventory, type="article", parent=self.shelf,
            )
            CollectionEntry.objects.create(collection=self.collection, entry=entry)

        with self.assertNumQueries(len(few)):
            self.assertEqual(len(self.statuses()), 12)

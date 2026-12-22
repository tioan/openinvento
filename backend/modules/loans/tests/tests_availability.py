from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from account_auth.models import CustomUser, InstanceSettings
from inventory.models import Inventory, InventoryEntry, InventoryEntryType
from modules import availability
from modules.availability import (
    Availability,
    get_availability,
    register_availability_provider,
)
from test_support import CREDENTIAL

from ..availability_provider import LENDABLE_TYPES
from ..models import Loan


class LoanAvailabilityTests(TestCase):
    def setUp(self):
        self.set_modules(["loans"])
        self.user = CustomUser.objects.create_user(username="lender", password=CREDENTIAL)
        self.other_user = CustomUser.objects.create_user(username="other-lender", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Tools")
        self.inventory.users.add(self.user, self.other_user)
        self.area = self.create_entry("Garage", "area")
        self.shelf = self.create_entry("Shelf", "shelf", self.area)
        self.box = self.create_entry("Tool box", "box", self.shelf)
        self.article = self.create_entry("Drill", "article", self.area)

    def set_modules(self, names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = names
        settings.save()

    def create_entry(self, name, entry_type, parent=None):
        return InventoryEntry.objects.create(name=name, type=entry_type, parent=parent, inventory=self.inventory)

    def lend(self, entry, user=None, **kwargs):
        return Loan.objects.create(entry=entry, lent_by=user or self.user, **kwargs)

    def test_articles_and_boxes_without_a_loan_are_available(self):
        self.assertEqual(
            get_availability([self.article, self.box]),
            {self.article.pk: "available", self.box.pk: "available"},
        )

    def test_open_loan_of_an_article_or_a_box(self):
        for lent, other in ((self.article, self.box), (self.box, self.article)):
            with self.subTest(entry=lent.type):
                loan = self.lend(lent)
                self.assertEqual(
                    get_availability([lent, other]), {lent.pk: "lent_out", other.pk: "available"},
                )
                loan.delete()

    def test_returned_loan_is_available_again(self):
        loan = self.lend(self.article)
        loan.returned_at = timezone.now()
        loan.save()

        self.assertEqual(get_availability([self.article]), {self.article.pk: "available"})

    def test_one_open_loan_among_returned_ones_counts(self):
        self.lend(self.article, returned_at=timezone.now())
        self.lend(self.article)
        self.lend(self.article, returned_at=timezone.now())

        self.assertEqual(get_availability([self.article]), {self.article.pk: "lent_out"})

    def test_loans_of_any_user_count(self):
        self.lend(self.article, user=self.other_user)
        # The account that recorded this one was deleted.
        Loan.objects.create(entry=self.box, lent_by=None)

        self.assertEqual(
            get_availability([self.article, self.box]),
            {self.article.pk: "lent_out", self.box.pk: "lent_out"},
        )

    def test_article_is_available_until_all_pieces_are_lent_out(self):
        self.article.quantity = 10
        self.article.save()

        self.lend(self.article)
        self.assertEqual(get_availability([self.article]), {self.article.pk: "available"})

        # A returned loan doesn't count, and the pieces of several users add up.
        self.lend(self.article, quantity=9, returned_at=timezone.now())
        self.lend(self.article, user=self.other_user, quantity=8)
        self.assertEqual(get_availability([self.article]), {self.article.pk: "available"})

        last = self.lend(self.article, user=self.other_user)
        self.assertEqual(get_availability([self.article]), {self.article.pk: "lent_out"})

        last.returned_at = timezone.now()
        last.save()
        self.assertEqual(get_availability([self.article]), {self.article.pk: "available"})

    def test_more_pieces_lent_out_than_there_are(self):
        self.article.quantity = 2
        self.article.save()
        self.lend(self.article, quantity=3)

        self.assertEqual(get_availability([self.article]), {self.article.pk: "lent_out"})

    def test_article_with_quantity_zero(self):
        self.article.quantity = 0
        self.article.save()
        self.assertEqual(get_availability([self.article]), {self.article.pk: "available"})

        self.lend(self.article)
        self.assertEqual(get_availability([self.article]), {self.article.pk: "lent_out"})

    def test_box_is_one_piece(self):
        self.box.quantity = 5
        self.box.save()
        self.lend(self.box)

        self.assertEqual(get_availability([self.box]), {self.box.pk: "lent_out"})

    def test_result_is_only_the_status(self):
        self.lend(self.article, notes="For Sam", due_at=timezone.now())

        result = get_availability([self.article])

        self.assertEqual(list(result), [self.article.pk])
        self.assertIs(result[self.article.pk], Availability.LENT_OUT)

    def test_types_that_cannot_be_lent_have_no_status(self):
        self.assertEqual(
            get_availability([self.area, self.shelf, self.article]), {self.article.pk: "available"},
        )
        self.assertEqual(get_availability([self.area]), {})

    def test_lendable_types_match_the_loan_model(self):
        entries = {"area": self.area, "shelf": self.shelf, "box": self.box, "article": self.article}
        self.assertEqual(set(entries), set(InventoryEntryType.values))
        for entry_type, entry in entries.items():
            with self.subTest(type=entry_type):
                if entry_type in LENDABLE_TYPES:
                    self.lend(entry)
                else:
                    with self.assertRaises(ValidationError):
                        self.lend(entry)

    def test_no_status_while_loans_is_disabled(self):
        self.lend(self.article)
        self.set_modules(["publicpage"])

        with self.assertNumQueries(1):  # the instance settings, no loans
            self.assertEqual(get_availability([self.article, self.box]), {})

    def test_query_count_does_not_depend_on_the_number_of_entries(self):
        entries = [self.create_entry(f"Tool {number}", "article", self.box) for number in range(20)]
        for entry in entries[::2]:
            self.lend(entry)

        for count in (1, 20):
            with self.subTest(count=count), self.assertNumQueries(2):  # instance settings and loans
                result = get_availability(entries[:count])
            self.assertEqual(len(result), count)
        self.assertEqual(list(result.values()).count("lent_out"), 10)

    def test_accepts_a_queryset_and_no_entries(self):
        self.lend(self.article)

        self.assertEqual(
            get_availability(InventoryEntry.objects.filter(inventory=self.inventory)),
            {self.article.pk: "lent_out", self.box.pk: "available"},
        )
        with self.assertNumQueries(0):
            self.assertEqual(get_availability([]), {})


class AvailabilityProviderTests(TestCase):
    def test_no_status_without_a_provider(self):
        with patch.object(availability, "_registered", None), self.assertNumQueries(0):
            self.assertEqual(get_availability([InventoryEntry(name="Drill", type="article")]), {})

    def test_only_one_module_can_provide_it(self):
        def provider(entries):
            return {}

        with patch.object(availability, "_registered", ("loans", provider)):
            register_availability_provider("loans", provider)
            with self.assertRaisesMessage(ValueError, "module 'loans' already does"):
                register_availability_provider("rentals", provider)

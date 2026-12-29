from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from account_auth.models import CustomUser, InstanceSettings
from inventory.models import Inventory, InventoryEntry
from modules import lent
from modules.lent import lent_pieces, register_lent_provider

from ..models import Loan, Reservation


class LentPiecesTests(TestCase):
    def setUp(self):
        self.set_modules("loans")
        self.user = CustomUser.objects.create_user(username="lender")
        self.inventory = Inventory.objects.create(name="Tools")
        area = InventoryEntry.objects.create(name="Garage", type="area", inventory=self.inventory)
        self.box, self.screw, self.drill = (
            InventoryEntry.objects.create(name=name, type=type_, parent=area, quantity=8, inventory=self.inventory)
            for name, type_ in (("Box", "box"), ("Screw", "article"), ("Drill", "article"))
        )
        self.entries = [self.box.pk, self.screw.pk, self.drill.pk]

    @staticmethod
    def set_modules(*names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(names)
        settings.save()

    def lend(self, entry, **fields):
        return Loan.objects.create(entry=entry, lent_by=self.user, **fields)

    def test_the_sum_of_what_is_not_returned(self):
        self.lend(self.screw, quantity=2)
        self.lend(self.screw, quantity=3)
        self.lend(self.screw, quantity=1, returned_at=timezone.now())
        self.lend(self.box)
        with self.assertNumQueries(2):
            self.assertEqual(lent_pieces(self.entries), {self.screw.pk: 5, self.box.pk: 1})
        self.assertEqual(lent_pieces([self.drill.pk]), {})

    def test_reserved_pieces_are_still_there(self):
        today = timezone.localdate()
        Reservation.objects.create(
            entry=self.screw, reserved_by=self.user, quantity=2, starts_on=today, ends_on=today + timedelta(days=1),
        )
        self.assertEqual(lent_pieces(self.entries), {})

    def test_nothing_without_the_module(self):
        self.lend(self.screw)
        self.set_modules()
        self.assertEqual(lent_pieces(self.entries), {})
        self.set_modules("loans")
        with self.assertNumQueries(0):
            self.assertEqual(lent_pieces([]), {})
            with patch.object(lent, "_registered", None):
                self.assertEqual(lent_pieces(self.entries), {})

    def test_only_one_module_can_answer(self):
        with self.assertRaises(ValueError):
            register_lent_provider("other", lambda entry_ids: {})

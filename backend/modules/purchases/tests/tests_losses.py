from unittest.mock import patch

from django.db import transaction
from django.utils import timezone

from account_auth.models import InstanceSettings
from inventory.pieces import add_pieces, locked_entries
from modules import losses
from modules.losses import may_record_losses, recording_losses, register_losses_provider

from ..models import Disposal, DisposalReason
from .base import PurchasesTestCase


class LossesTests(PurchasesTestCase):
    def setUp(self):
        super().setUp()
        self.purchase(self.line("30.00", quantity=3))
        with locked_entries([self.article.pk]) as entries:
            self.drill, self.saw = add_pieces(entries[self.article.pk], [{"serial_number": "A1"}, {"serial_number": "B2"}])

    def record(self, quantity=3, pieces=(), user=None):
        with transaction.atomic(), recording_losses(user or self.recorder, self.inventory.pk) as recorder:
            return recorder and recorder.record(self.article.pk, quantity, pieces)

    def undo(self, reference):
        with transaction.atomic(), recording_losses(self.recorder, self.inventory.pk) as recorder:
            recorder.undo(reference)

    def test_a_loss_is_a_disposal_that_can_be_undone(self):
        reference = self.record(pieces=[self.drill.pk])
        disposal = Disposal.objects.get(pk=reference)
        self.assertEqual(
            (disposal.reason, disposal.quantity, disposal.stock_removed, disposal.disposed_on, disposal.created_by),
            (DisposalReason.LOST, 3, 3, timezone.localdate(), self.recorder),
        )
        self.assertEqual((disposal.amounts, disposal.received_currency), ({"EUR": "30.00"}, "EUR"))
        self.assertEqual((self.quantity(), self.pieces_of()), (7, (["B2"], ["A1"])))
        self.undo(reference)
        self.assertEqual((self.quantity(), self.pieces_of()), (10, (["A1", "B2"], [])))
        self.assertFalse(Disposal.objects.exists())

    def test_it_was_undone_in_the_purchases_before(self):
        reference = self.record()
        self.assertEqual(self.call(self.recorder, "delete", f"disposals/{reference}/").status_code, 204)
        self.undo(reference)
        self.assertEqual(self.quantity(), 10)

    def test_who_may_not_record_changes_nothing_here(self):
        for user in (self.viewer, self.member, self.stranger):
            with self.subTest(user.username):
                self.assertFalse(may_record_losses(user, self.inventory.pk))
                self.assertIsNone(self.record(user=user))
        # Nobody has set it up there.
        self.assertFalse(may_record_losses(self.stranger, self.elsewhere.pk))
        self.assertTrue(may_record_losses(self.owner, self.inventory.pk))
        self.assertFalse(Disposal.objects.exists())

    def test_nothing_without_the_module(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.assertIsNone(self.record())
        settings.enabled_modules = ["purchases"]
        settings.save()
        with patch.object(losses, "_registered", None):
            self.assertIsNone(self.record())

    def test_only_one_module_records(self):
        with self.assertRaises(ValueError):
            register_losses_provider("other", may_record_losses, recording_losses)

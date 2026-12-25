from datetime import timedelta

from django.utils import timezone

from account_auth.models import InstanceSettings
from modules import lending
from modules.sales.models import Hold, Offer

from .base import PurchasesTestCase


class TakenPiecesTests(PurchasesTestCase):
    """Pieces that are lent out, reserved or held for a buyer stay in the stock."""

    def setUp(self):
        super().setUp()
        self.enable("purchases", "loans", "sales")
        self.recorded = self.purchase(self.line(quantity=5, kind="stock"))

    @staticmethod
    def enable(*modules):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(modules)
        settings.save()

    def reserve(self, quantity):
        day = timezone.localdate() + timedelta(days=30)
        self.article.refresh_from_db()
        lending.book(self.article, self.owner, day, day, quantity)

    def undo(self):
        response = self.call(self.recorder, "delete", f"purchases/{self.recorded['uuid']}/?remove_stock=true")
        self.assertEqual(response.status_code, 204)

    def test_undoing_leaves_reserved_pieces(self):
        self.reserve(12)
        purchase = self.call(self.recorder, "get", f"purchases/{self.recorded['uuid']}/").json()
        self.assertEqual((purchase["lines"][0]["stock"], purchase["lines"][0]["free"]), (15, 3))
        self.undo()
        self.assertEqual(self.quantity(), 12)

    def test_undoing_leaves_held_pieces_also_without_loans(self):
        offer = Offer.objects.create(entry=self.article, inventory=self.inventory, price=1)
        Hold.objects.create(offer=offer, quantity=13)
        for modules in (("purchases", "sales"), ("purchases", "loans", "sales")):
            self.enable(*modules)
            line = self.call(self.recorder, "get", f"purchases/{self.recorded['uuid']}/").json()["lines"][0]
            self.assertEqual(line["free"], 2)
        self.undo()
        self.assertEqual(self.quantity(), 13)

    def test_returning_needs_free_pieces(self):
        self.reserve(12)
        self.assertError(self.return_pieces(self.recorded, quantity=4), 409, "purchases_pieces_taken")
        self.assertEqual(self.quantity(), 15)
        self.give_back(self.recorded, quantity=3)
        self.give_back(self.recorded, quantity=1, remove_stock=False)
        self.assertEqual(self.quantity(), 12)

    def test_only_free_pieces_can_be_chosen(self):
        """With 14 of 15 reserved one can go, so two chosen ones are too many."""
        ids = list(self.record_pieces("SN-1", "SN-2").values())
        self.reserve(14)
        path = f"purchases/{self.recorded['uuid']}/?remove_stock=true"
        self.assertError(self.call(self.recorder, "delete", path, {"pieces": ids}), 400, "purchases_too_many_pieces")
        self.assertError(self.return_pieces(self.recorded, quantity=2, pieces=ids), 409, "purchases_pieces_taken")
        self.assertEqual((self.quantity(), self.pieces_of()), (15, (["SN-1", "SN-2"], [])))
        self.assertEqual(self.call(self.recorder, "delete", path, {"pieces": ids[:1]}).status_code, 204)
        self.assertEqual((self.quantity(), self.pieces_of()), (14, (["SN-2"], ["SN-1"])))

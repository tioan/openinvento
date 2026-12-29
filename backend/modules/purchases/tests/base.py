import shutil
import tempfile

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings
from inventory.models import Inventory, InventoryEntry, Piece

PDF = b"%PDF-1.7\nAn invoice of the Example Shop\n%%EOF\n"


class PurchasesTestCase(TestCase):
    """An inventory with an owner of the purchases, one member per kind of access, and a stranger."""

    def setUp(self):
        # The rate limit counts in the cache, together with all other tests of the process.
        cache.clear()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["purchases"]
        settings.save()

        self.inventory = Inventory.objects.create(name="Workshop")
        self.elsewhere = Inventory.objects.create(name="Elsewhere")
        self.owner, self.recorder, self.viewer, self.member = (
            self.new_user(name, self.inventory) for name in ("owner", "recorder", "viewer", "member")
        )
        self.stranger = self.new_user("stranger", self.elsewhere)
        self.article = InventoryEntry.objects.create(
            name="Clamp", inventory=self.inventory, type="article", quantity=10,
        )
        self.set_up()
        self.allow(self.recorder, "record")
        self.allow(self.viewer, "see")

    @staticmethod
    def new_user(name, *inventories):
        user = CustomUser.objects.create_user(username=name)
        user.inventories.add(*inventories)
        return user

    def call(self, user, method, path, data=None, format="json"):
        client = APIClient()
        client.force_authenticate(user)
        return getattr(client, method)(f"/api/purchases/{path}", data, format=format)

    @property
    def base(self):
        return f"inventories/{self.inventory.pk}/"

    def set_up(self, user=None, currency="EUR"):
        return self.call(user or self.owner, "post", self.base, {"currency": currency})

    def allow(self, user, access):
        response = self.call(self.owner, "patch", self.base, {"members": [{"user": str(user.uuid), "access": access}]})
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def line(self, amount="10.00", quantity=1, kind="document", entry=None, **fields):
        line = {"kind": kind, "quantity": quantity, "amount": amount, **fields}
        if kind != "new":
            line["entry"] = str((entry or self.article).pk)
        return line

    def post_purchase(self, *lines, user=None, **fields):
        data = {"shop": "Example Shop", "purchased_on": "2026-03-01", "lines": list(lines) or [self.line()], **fields}
        return self.call(user or self.recorder, "post", f"{self.base}purchases/", data)

    def purchase(self, *lines, **fields):
        response = self.post_purchase(*lines, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def add_receipt(self, purchase, user=None, **data):
        return self.call(
            user or self.recorder, "post", f"purchases/{purchase['uuid']}/receipts/", data, format="multipart",
        )

    def return_pieces(self, purchase, line=0, user=None, **fields):
        path = f"lines/{purchase['lines'][line]['id']}/returns/"
        return self.call(user or self.recorder, "post", path, {"quantity": 1, **fields})

    def give_back(self, purchase, line=0, **fields):
        """The id of a new return."""
        response = self.return_pieces(purchase, line, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["lines"][line]["returns"][-1]["id"]

    def card(self, user=None, entry=None):
        return self.call(user or self.viewer, "get", f"entries/{(entry or self.article).pk}/").json()

    def record_pieces(self, *numbers, entry=None):
        """Pieces recorded in the article without a purchase, as their ids by the number."""
        entry = entry or self.article
        return {
            number: str(Piece.objects.create(entry=entry, serial_number=number).pk) for number in numbers
        }

    def pieces_of(self, entry=None):
        """The numbers in stock and those that are gone."""
        pieces = (entry or self.article).pieces.all()
        return (
            sorted(piece.serial_number or piece.note for piece in pieces if piece.gone_at is None),
            sorted(piece.serial_number or piece.note for piece in pieces if piece.gone_at is not None),
        )

    def quantity(self, entry=None):
        entry = entry or self.article
        entry.refresh_from_db()
        return entry.quantity

    def assertError(self, response, status, code):
        self.assertEqual((response.status_code, response.json()["code"]), (status, code))

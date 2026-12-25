import json
import zipfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings, UserAPIKey
from inventory.models import InventoryEntry
from modules.ai_assistant.inventory_tools import execute_inventory_tool
from test_support import without_times

from ..models import (
    Purchase,
    PurchaseAccess,
    PurchaseReturn,
    PurchaseSettings,
    Receipt,
)
from .base import PDF, PurchasesTestCase


class PermissionTableTests(PurchasesTestCase):
    """Every row and column of the table in the docs, with the views instead of the functions behind them."""

    def setUp(self):
        super().setUp()
        self.recorded = self.purchase(self.line("12.34", quantity=4), shop="Secret Shop", note="Secret note")
        self.returned = self.give_back(self.recorded, quantity=1, refund="1.23", note="Secret reason")
        self.receipt = self.add_receipt(self.recorded, file=SimpleUploadedFile("secret.pdf", PDF)).json()

    def calls(self):
        """(name, method, path, data) of everything there is, grouped by the access it needs."""
        purchase, line = f"purchases/{self.recorded['uuid']}/", self.recorded["lines"][0]["id"]
        new = {"shop": "Example Shop", "lines": [self.line()]}
        return {
            "see": [
                ("list", "get", f"{self.base}purchases/", None),
                ("purchase", "get", purchase, None),
                ("receipt", "get", f"receipts/{self.receipt['uuid']}/", None),
            ],
            "record": [
                ("record", "post", f"{self.base}purchases/", new),
                ("edit", "patch", purchase, {"note": "Changed"}),
                ("add line", "post", f"{purchase}lines/", self.line()),
                ("add receipt", "post", f"{purchase}receipts/", {"link": "https://shop.example/1"}),
                ("return", "post", f"lines/{line}/returns/", {"quantity": 1}),
                ("remove return", "delete", f"returns/{self.returned}/", None),
                ("remove line", "delete", f"lines/{line}/", None),
                ("remove receipt", "delete", f"receipts/{self.receipt['uuid']}/", None),
                ("undo", "delete", purchase, None),
            ],
            "own": [
                ("settings", "patch", self.base, {"all_members": "record"}),
                ("transfer", "post", f"{self.base}transfer/", {"user": str(self.member.uuid)}),
            ],
        }

    def assertAllowed(self, user, group):
        for name, method, path, data in self.calls()[group]:
            with self.subTest(user=user.username, call=name):
                self.assertIn(self.call(user, method, path, data).status_code, (200, 201, 204))

    def assertRefused(self, user, group, *codes):
        for name, method, path, data in self.calls()[group]:
            with self.subTest(user=user.username, call=name):
                response = self.call(user, method, path, data)
                self.assertIn(response.json()["code"], codes)
                self.assertNotIn("Secret", response.content.decode())
                self.assertNotIn("12.34", without_times(response.content.decode()))
        # Nothing has changed.
        self.assertEqual(PurchaseReturn.objects.count(), 1)
        self.assertEqual(Purchase.objects.get().note, "Secret note")
        self.assertEqual((Receipt.objects.count(), PurchaseSettings.objects.get().all_members), (1, "none"))

    def test_owner_may_do_everything(self):
        for group in ("see", "record", "own"):
            self.assertAllowed(self.owner, group)

    def test_who_may_record_sees_and_records(self):
        self.assertRefused(self.recorder, "own", "purchases_owner_required")
        self.assertAllowed(self.recorder, "see")
        self.assertAllowed(self.recorder, "record")

    def test_who_may_see_only_sees(self):
        self.assertAllowed(self.viewer, "see")
        self.assertRefused(self.viewer, "record", "purchases_record_required")
        self.assertRefused(self.viewer, "own", "purchases_owner_required")

    def test_other_members_get_nothing(self):
        for group in ("see", "record", "own"):
            self.assertRefused(self.member, group, "purchases_access_required", "not_found")

    def test_strangers_get_nothing(self):
        for group in ("see", "record", "own"):
            self.assertRefused(self.stranger, group, "not_found")

    def test_instance_administrators_are_members_like_others(self):
        self.member.is_superuser = True
        self.member.save()
        for group in ("see", "record", "own"):
            self.assertRefused(self.member, group, "purchases_access_required", "not_found")

    def test_nobody_gets_in_without_a_session(self):
        _, secret = UserAPIKey.objects.create_key(name="automation", user=self.owner)
        with_key = APIClient()
        with_key.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        entry = f"entries/{self.article.pk}/"
        calls = [
            *(call for group in self.calls().values() for call in group),
            ("access", "get", self.base, None), ("set up", "post", self.base, {"currency": "EUR"}),
            ("take over", "post", f"{self.base}take-over/", None), ("card", "get", entry, None),
        ]
        # The key works elsewhere, so the test would notice a typing error in the header.
        self.assertEqual(with_key.get(f"/api/entries/{self.article.pk}/").status_code, 200)
        for client in (with_key, APIClient()):
            for name, method, path, data in calls:
                with self.subTest(call=name, key=client is with_key):
                    response = getattr(client, method)(f"/api/purchases/{path}", data, format="json")
                    self.assertIn(response.status_code, (401, 403))
                    self.assertNotIn("Secret", response.content.decode())
        self.assertEqual(Purchase.objects.count(), 1)

    def test_a_hidden_purchase_looks_like_a_missing_one(self):
        missing = "00000000-0000-4000-8000-000000000000"
        for path, other in (
            (f"purchases/{self.recorded['uuid']}/", f"purchases/{missing}/"),
            (f"receipts/{self.receipt['uuid']}/", f"receipts/{missing}/"),
        ):
            for method in ("get", "patch", "delete"):
                hidden, gone = (self.call(self.member, method, each, {}) for each in (path, other))
                self.assertEqual((hidden.status_code, hidden.content), (gone.status_code, gone.content))
        line = self.recorded["lines"][0]["id"]
        for method, path, own in (
            ("delete", "lines/{}/", line), ("post", "lines/{}/returns/", line), ("delete", "returns/{}/", self.returned),
        ):
            hidden, gone = (self.call(self.member, method, path.format(each), {}) for each in (own, 999999))
            self.assertEqual((hidden.status_code, hidden.content), (gone.status_code, gone.content))

    def test_module_switched_off(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.assertEqual(self.call(self.owner, "get", f"purchases/{self.recorded['uuid']}/").status_code, 404)
        self.assertEqual(Purchase.objects.count(), 1)


class SilenceTests(PurchasesTestCase):
    """Members without access don't notice purchases anywhere else either."""

    def setUp(self):
        super().setUp()
        self.recorded = self.purchase(
            self.line("12.34", quantity=2, kind="stock"), shop="Secret Shop", order_number="Secret 1", note="Secret note",
        )
        self.receipt = self.add_receipt(self.recorded, file=SimpleUploadedFile("secret.pdf", PDF)).json()
        self.add_receipt(self.recorded, link="https://shop.example/Secret")

    def assertSilent(self, text):
        for word in ("Secret", "12.34", "6.17", "purchase-receipts", self.recorded["uuid"], self.receipt["uuid"]):
            self.assertNotIn(word, without_times(text))

    def test_card_says_the_same_with_and_without_purchases(self):
        other = InventoryEntry.objects.create(name="Vise", inventory=self.inventory, type="article")
        self.assertEqual(self.card(self.member), self.card(self.member, other))
        self.assertEqual(self.card(self.member), {
            "inventory": str(self.inventory.pk), "set_up": True, "can_see": False, "can_record": False,
            "is_owner": False, "can_take_over": False, "can_name_owner": False,
        })
        self.assertEqual(self.card(self.member), self.call(self.member, "get", self.base).json())

    def test_only_the_owner_learns_what_others_may_do(self):
        for user in (self.recorder, self.viewer, self.member):
            data = self.call(user, "get", self.base).json()
            self.assertFalse({"all_members", "members", "owner"} & set(data))

    def test_core_pages(self):
        client = APIClient()
        client.force_authenticate(self.member)
        for path in (
            f"/api/entries/{self.article.pk}/", f"/api/entries/?inventory={self.inventory.pk}", "/api/dashboard/",
            f"/api/search/?q=Clamp&inventory={self.inventory.pk}", f"/api/inventories/{self.inventory.pk}/",
            "/api/notifications/",
        ):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertSilent(response.content.decode())

    def test_export_of_the_inventory(self):
        client = APIClient()
        # Not even the owner's export has them, only the value of the articles (tests_exports.py).
        for user in (self.member, self.owner):
            client.force_authenticate(user)
            response = client.get(f"/api/inventories/{self.inventory.pk}/export/")
            self.assertEqual(response.status_code, 200)
            with zipfile.ZipFile(BytesIO(b"".join(response.streaming_content))) as archive:
                self.assertSilent(" ".join(archive.namelist()))
                for name in archive.namelist():
                    self.assertSilent(archive.read(name).decode())

    def test_media_view_does_not_know_receipts(self):
        name = Receipt.objects.exclude(file="").get().file.name
        for user in (self.member, self.viewer, self.owner):
            client = Client()
            client.force_login(user)
            self.assertEqual(client.get(f"/media/{name}").status_code, 404)

    def test_assistant_and_mcp_tools(self):
        """Both use the same tools."""
        for tool, arguments in (
            ("search_entries", {"query": "Clamp"}), ("get_entry", {"identifier": str(self.article.pk)}),
            ("list_categories", {}), ("list_tags", {}),
        ):
            for user in (self.member, self.owner):
                with self.subTest(tool=tool, user=user.username):
                    self.assertSilent(json.dumps(execute_inventory_tool(self.inventory, user, tool, arguments)))


class SetUpTests(PurchasesTestCase):
    def test_first_member_becomes_the_owner(self):
        PurchaseSettings.objects.all().delete()
        before = self.call(self.member, "get", self.base).json()
        self.assertEqual((before["set_up"], before["can_see"]), (False, False))
        for path in (f"{self.base}purchases/", f"{self.base}take-over/"):
            method = "get" if path.endswith("purchases/") else "post"
            self.assertError(self.call(self.member, method, path), 403, "purchases_access_required")
        response = self.set_up(self.member, "CHF")
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual((data["is_owner"], data["currency"], data["all_members"]), (True, "CHF", "none"))
        self.assertEqual({row["access"] for row in data["members"]}, {"none"})
        # Nobody else sees anything yet.
        self.assertFalse(self.call(self.owner, "get", self.base).json()["can_see"])

    def test_only_once(self):
        self.assertError(self.set_up(self.member), 409, "purchases_already_set_up")
        self.assertEqual(PurchaseSettings.objects.get().owner, self.owner)

    def test_only_members_and_only_with_a_currency(self):
        self.assertEqual(self.set_up(self.stranger).status_code, 404)
        PurchaseSettings.objects.all().delete()
        for currency in ("", "eur", "EURO", "€", None):
            with self.subTest(currency=currency):
                self.assertEqual(self.set_up(currency=currency).status_code, 400)


class MemberAccessTests(PurchasesTestCase):
    def level(self, user):
        data = self.call(user, "get", self.base).json()
        return [name for name in ("can_see", "can_record", "is_owner") if data[name]]

    def test_members_get_the_higher_of_the_two(self):
        self.call(self.owner, "patch", self.base, {"all_members": "see"})
        self.assertEqual(self.level(self.member), ["can_see"])
        self.assertEqual(self.level(self.recorder), ["can_see", "can_record"])
        self.call(self.owner, "patch", self.base, {"all_members": "record"})
        self.assertEqual(self.level(self.viewer), ["can_see", "can_record"])
        self.call(self.owner, "patch", self.base, {"all_members": "none"})
        self.assertEqual((self.level(self.member), self.level(self.viewer)), ([], ["can_see"]))

    def test_access_can_be_withdrawn(self):
        self.allow(self.viewer, "none")
        self.assertEqual(self.level(self.viewer), [])
        self.allow(self.recorder, "see")
        self.assertEqual(self.level(self.recorder), ["can_see"])

    def test_owner_sees_the_others_with_their_access(self):
        members = self.call(self.owner, "get", self.base).json()["members"]
        self.assertEqual(
            {row["name"]: row["access"] for row in members},
            {"member": "none", "recorder": "record", "viewer": "see"},
        )

    def test_invalid_changes_are_refused_as_a_whole(self):
        for user in (self.stranger, self.owner):
            members = [{"user": str(self.member.uuid), "access": "see"}, {"user": str(user.uuid), "access": "see"}]
            response = self.call(self.owner, "patch", self.base, {"all_members": "see", "members": members})
            self.assertError(response, 400, "invalid_parameter")
        for data in ({"all_members": "own"}, {"currency": "euro"}, {"members": [{"user": "x", "access": "see"}]}):
            self.assertEqual(self.call(self.owner, "patch", self.base, data).status_code, 400)
        self.assertEqual((PurchaseSettings.objects.get().all_members, self.level(self.member)), ("none", []))

    def test_former_members_lose_their_access(self):
        for leave in (
            lambda: self.inventory.users.remove(self.viewer), lambda: self.viewer.inventories.remove(self.inventory),
            lambda: self.viewer.inventories.clear(),
        ):
            self.allow(self.viewer, "see")
            leave()
            self.assertEqual(self.call(self.viewer, "get", self.base).status_code, 404)
            self.viewer.inventories.add(self.inventory)
            self.assertEqual(self.level(self.viewer), [])
            self.assertEqual(self.level(self.recorder), ["can_see", "can_record"])
        self.inventory.users.clear()
        self.assertFalse(PurchaseAccess.objects.exists())

    def test_leaving_another_inventory_changes_nothing_here(self):
        self.viewer.inventories.add(self.elsewhere)
        self.viewer.inventories.remove(self.elsewhere)
        self.assertEqual(self.level(self.viewer), ["can_see"])


class OwnerTests(PurchasesTestCase):
    def transfer(self, by, to):
        return self.call(by, "post", f"{self.base}transfer/", {"user": str(to.uuid)})

    def take_over(self, user):
        return self.call(user, "post", f"{self.base}take-over/")

    def current(self):
        return PurchaseSettings.objects.get().owner

    def test_passing_on(self):
        response = self.transfer(self.owner, self.member)
        self.assertEqual((response.status_code, response.json()["is_owner"]), (200, False))
        self.assertEqual(self.current(), self.member)
        # The old owner may still record, until the new one decides otherwise.
        self.assertTrue(self.call(self.owner, "get", self.base).json()["can_record"])
        members = self.call(self.member, "get", self.base).json()["members"]
        self.assertIn({"uuid": str(self.owner.uuid), "name": "owner", "access": "record", "image": None}, members)

    def test_passing_on_needs_an_active_member(self):
        self.assertError(self.transfer(self.owner, self.stranger), 400, "invalid_parameter")
        self.member.is_active = False
        self.member.save()
        self.assertError(self.transfer(self.owner, self.member), 400, "invalid_parameter")
        self.assertEqual(self.current(), self.owner)

    def test_nobody_takes_over_while_there_is_an_owner(self):
        self.assertError(self.take_over(self.recorder), 409, "purchases_cannot_take_over")
        self.recorder.is_superuser = True
        self.recorder.save()
        self.assertError(self.transfer(self.recorder, self.recorder), 403, "purchases_owner_required")

    def test_who_may_record_takes_over_when_the_owner_leaves(self):
        def deactivate():
            self.owner.is_active = False
            self.owner.save()

        def activate():
            self.owner.is_active = True
            self.owner.save()

        for leave, back in (
            (lambda: self.inventory.users.remove(self.owner), lambda: self.inventory.users.add(self.owner)),
            (deactivate, activate),
        ):
            leave()
            # The data stays closed for everybody who couldn't see it before.
            self.assertError(self.take_over(self.member), 403, "purchases_access_required")
            self.assertError(self.take_over(self.viewer), 403, "purchases_record_required")
            self.assertTrue(self.call(self.recorder, "get", self.base).json()["can_take_over"])
            self.assertFalse(self.call(self.viewer, "get", self.base).json()["can_take_over"])
            response = self.take_over(self.recorder)
            self.assertEqual((response.status_code, response.json()["is_owner"]), (200, True))
            back()
            self.transfer(self.recorder, self.owner)
            self.assertEqual(self.current(), self.owner)

    def test_owner_with_a_deleted_account(self):
        self.owner.delete()
        self.assertEqual(self.take_over(self.recorder).status_code, 200)
        self.assertEqual(self.current(), self.recorder)

    def test_administrator_names_an_owner_if_nobody_can_take_over(self):
        admin = self.new_user("admin")
        admin.is_superuser = True
        admin.save()
        self.assertEqual(self.transfer(admin, self.member).status_code, 404)
        self.inventory.users.remove(self.owner)
        # The recorder is still there and can take over.
        self.assertEqual(self.transfer(admin, self.member).status_code, 404)
        self.allow_nobody()
        self.assertError(self.take_over(self.viewer), 403, "purchases_record_required")
        self.assertEqual(self.transfer(self.member, self.member).status_code, 403)
        response = self.transfer(admin, self.member)
        self.assertEqual((response.status_code, response.json()["can_see"]), (200, False))
        self.assertEqual(self.current(), self.member)

    def allow_nobody(self):
        PurchaseAccess.objects.filter(can_record=True).delete()

    def test_administrator_who_is_a_member_gets_the_choice(self):
        self.member.is_superuser = True
        self.member.save()
        self.assertFalse(self.call(self.member, "get", self.base).json()["can_name_owner"])
        self.inventory.users.remove(self.owner)
        self.allow_nobody()
        data = self.call(self.member, "get", self.base).json()
        self.assertEqual((data["can_name_owner"], data["can_see"]), (True, False))


class QueryTests(PurchasesTestCase):
    def test_list_needs_the_same_queries_for_many_purchases(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.call(self.viewer, "get", f"{self.base}purchases/").status_code, 200)
            return len(queries)

        self.purchase(self.line(), self.line())
        few = count()
        for _ in range(5):
            self.purchase(self.line(), self.line())
        self.assertEqual(count(), few)

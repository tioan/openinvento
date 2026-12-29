from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone
from rest_framework.test import APITestCase

from account_auth.models import CustomUser, InstanceSettings, InventoryRole
from account_auth.roles import add_member
from modules import entry_uses as registry
from modules.ai_assistant.inventory_tools import execute_inventory_tool
from modules.entry_uses import EntryUse, entry_uses, register_entry_uses_provider
from modules.loans.models import Loan, LoanCheck, Reservation
from modules.sales.models import Hold, KitOffer, Offer
from openinvento.api_errors import ApiException

from ..deleting import MAX_NAMES, delete_entries, uses_by_name
from ..models import Inventory, InventoryEntry


class DeletingTestCase(APITestCase):
    def setUp(self):
        self.enable("loans", "sales")
        self.user = CustomUser.objects.create_user(username="owner")
        self.inventory, self.other = (Inventory.objects.create(name=name) for name in ("Tools", "Other"))
        for inventory in (self.inventory, self.other):
            add_member(inventory, self.user, InventoryRole.ADMIN)
        self.client.force_authenticate(self.user)
        self.area = self.add("Garage", type="area")
        self.box = self.add("Box", type="box", parent=self.area)
        self.drill = self.add("Drill", parent=self.box)
        self.free = self.add("Screw", parent=self.box)

    @staticmethod
    def enable(*names):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = list(names)
        settings.save()

    def add(self, name, type="article", **fields):
        return InventoryEntry.objects.create(name=name, type=type, quantity=5, inventory=self.inventory, **fields)

    def lend(self, entry, **fields):
        return Loan.objects.create(entry=entry, lent_by=self.user, **fields)

    def reserve(self, entry, days=1, **fields):
        day = timezone.localdate() + timedelta(days=days)
        return Reservation.objects.create(entry=entry, reserved_by=self.user, starts_on=day, ends_on=day, **fields)

    def return_with_problem(self, entry):
        loan = self.lend(entry, returned_at=timezone.now())
        return LoanCheck.objects.create(loan=loan, position=0, required=False, kind="return", text="Works", state=LoanCheck.State.PROBLEM)

    def hold(self, entry):
        offer = Offer.objects.create(entry=entry, inventory=entry.inventory, created_by=self.user)
        return Hold.objects.create(offer=offer, quantity=1)

    def delete(self, entry, **params):
        query = "&".join(f"{name}={value}" for name, value in params.items())
        return self.client.delete(f"/api/entries/{entry.pk}/?{query}")

    def exists(self, entry):
        return InventoryEntry.objects.filter(pk=entry.pk).exists()

    def assert_refused(self, response, code="entries_in_use", **uses):
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], code)
        found = response.json()["params"]["uses"]
        self.assertEqual({use: [entry["name"] for entry in about["entries"]] for use, about in found.items()}, uses)


class DeleteEntryTests(DeletingTestCase):
    def test_an_unused_entry_is_deleted(self):
        self.lend(self.drill, returned_at=timezone.now())
        self.reserve(self.drill, days=-10)
        self.reserve(self.drill, cancelled_at=timezone.now())
        self.assertEqual(self.delete(self.drill).status_code, 204)
        self.assertFalse(self.exists(self.drill))

    def test_each_use_needs_to_be_confirmed(self):
        for use, start in {
            "lent": self.lend, "reserved": self.reserve, "problem": self.return_with_problem, "held": self.hold,
        }.items():
            with self.subTest(use):
                entry = self.add(f"For {use}")
                start(entry)
                self.assert_refused(self.delete(entry), **{use: [entry.name]})
                self.assertTrue(self.exists(entry))
                self.assertEqual(self.delete(entry, include_busy="true").status_code, 204)
                self.assertFalse(self.exists(entry))

    def test_the_text_has_the_names(self):
        self.lend(self.drill)
        self.assertIn("lent out: Drill", self.delete(self.drill).json()["detail"])

    def test_the_contents_of_a_box_count_only_if_they_are_deleted_too(self):
        self.lend(self.drill)
        self.assert_refused(self.delete(self.box, delete_contents="true"), lent=["Drill"])
        self.assertTrue(self.exists(self.free))
        self.assertEqual(self.delete(self.box).status_code, 204)
        self.drill.refresh_from_db()
        self.assertEqual(self.drill.parent, self.area)

    def test_a_refused_box_keeps_its_contents(self):
        self.lend(self.box)
        self.assert_refused(self.delete(self.box), lent=["Box"])
        self.drill.refresh_from_db()
        self.assertEqual(self.drill.parent, self.box)

    def test_everything_in_an_area_counts(self):
        self.lend(self.drill)
        self.reserve(self.free)
        self.assert_refused(self.delete(self.area), lent=["Drill"], reserved=["Screw"])

    def test_a_disabled_module_is_not_asked(self):
        self.lend(self.drill)
        self.enable("sales")
        self.assertEqual(self.delete(self.drill).status_code, 204)

    def test_an_entry_in_use_does_not_move_to_another_inventory(self):
        entry = self.add("Saw")
        loan = self.lend(entry)
        change = {"inventory": str(self.other.pk)}
        response = self.client.patch(f"/api/entries/{entry.pk}/?include_busy=true", change, format="json")
        self.assert_refused(response, code="entry_in_use_cant_move", lent=["Saw"])
        entry.refresh_from_db()
        self.assertEqual(entry.inventory, self.inventory)
        self.assertEqual(self.client.patch(f"/api/entries/{entry.pk}/", {"name": "Big saw"}, format="json").status_code, 200)
        Loan.objects.filter(pk=loan.pk).update(returned_at=timezone.now())
        self.assertEqual(self.client.patch(f"/api/entries/{entry.pk}/", change, format="json").status_code, 200)


class DeleteManyTests(DeletingTestCase):
    def test_many_at_once(self):
        saw = self.add("Saw")
        self.lend(self.drill)
        self.hold(saw)
        with self.assertRaises(ApiException) as refused:
            delete_entries([saw.pk, self.box.pk])
        self.assertEqual({use: found["count"] for use, found in refused.exception.params["uses"].items()}, {"lent": 1, "held": 1})
        # The box, the two articles in it and the saw. A selected entry in a selected box counts once.
        self.assertEqual(delete_entries([saw.pk, self.box.pk, self.drill.pk], include_busy=True), 4)
        self.assertTrue(self.exists(self.area))

    def test_the_number_of_queries_does_not_depend_on_the_entries(self):
        def queries():
            ids = list(InventoryEntry.objects.values_list("pk", flat=True))
            # One of them asks which time zones the inventories have (inventory/days.py).
            with self.assertNumQueries(8):
                return uses_by_name(ids)

        self.lend(self.drill)
        queries()
        for number in range(MAX_NAMES + 5):
            self.lend(self.add(f"Thing {number:02}"))
        found = queries()["lent"]
        self.assertEqual((found["count"], len(found["entries"])), (MAX_NAMES + 6, MAX_NAMES))

    def test_pieces_held_in_a_kit(self):
        kit = self.inventory.kits.create(name="Set")
        offer = KitOffer.objects.create(kit_id=kit.pk, name=kit.name, inventory=self.inventory, created_by=self.user)
        Hold.objects.create(kit_offer=offer, quantity=1).items.create(entry=self.drill, quantity=2)
        self.assertEqual(entry_uses([self.drill.pk, self.free.pk]), {EntryUse.HELD: {self.drill.pk}})


class DeleteInventoryTests(DeletingTestCase):
    def test_it_names_what_is_in_use(self):
        self.lend(self.drill)
        url = f"/api/inventories/{self.inventory.pk}/"
        self.assert_refused(self.client.delete(url), lent=["Drill"])
        self.assertTrue(Inventory.objects.filter(pk=self.inventory.pk).exists())
        self.assertEqual(self.client.delete(f"{url}?include_busy=true").status_code, 204)
        self.assertFalse(Inventory.objects.filter(pk=self.inventory.pk).exists())

    def test_the_last_member_leaves(self):
        self.lend(self.drill)
        url = f"/api/inventories/{self.inventory.pk}/members/{self.user.uuid}/"
        self.assert_refused(self.client.delete(url), lent=["Drill"])
        self.assertTrue(self.inventory.memberships.filter(customuser=self.user).exists())
        self.assertEqual(self.client.delete(f"{url}?include_busy=true").status_code, 204)
        self.assertFalse(Inventory.objects.filter(pk=self.inventory.pk).exists())


class ToolTests(DeletingTestCase):
    """The AI chat and MCP share these tools."""

    def test_the_tool_needs_the_confirmation_too(self):
        self.lend(self.drill)
        arguments = {"identifier": self.drill.identifier}
        with self.assertRaisesMessage(ApiException, "lent out: Drill"):
            execute_inventory_tool(self.inventory, self.user, "delete_entry", arguments)
        self.assertTrue(self.exists(self.drill))
        execute_inventory_tool(self.inventory, self.user, "delete_entry", {**arguments, "include_busy": True})
        self.assertFalse(self.exists(self.drill))


class ProviderTests(DeletingTestCase):
    def test_modules_of_others_can_answer(self):
        with patch.dict(registry._providers):
            register_entry_uses_provider("extra", lambda ids: {"reserved": ids})
            self.assertEqual(entry_uses([self.free.pk]), {})
            self.enable("loans", "extra")
            self.assertEqual(entry_uses([self.free.pk]), {EntryUse.RESERVED: {self.free.pk}})
            with self.assertRaises(ValueError):
                register_entry_uses_provider("extra", lambda ids: {})

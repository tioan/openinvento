from account_auth.models import (
    InstanceSettings,
    InventoryRole,
    InventoryRoleSettings,
    Membership,
)
from inventory.models import Inventory
from modules import lending

from ..models import Kit, KitItem, LendingNote
from .tests_reservations import ReservationTestCase

MARK = "ONLY-FOR-MEMBERS"


class LendingNoteTestCase(ReservationTestCase):
    def notes(self, entry, client=None):
        return (client or self.client).get(f"/api/loans/entries/{entry.pk}/").data["notes"]

    def put(self, entry, client=None, **notes):
        return (client or self.client).put(f"/api/loans/entries/{entry.pk}/notes/", notes, format="json")

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def only_admins_publish(self):
        InventoryRoleSettings.objects.update_or_create(inventory=self.inventory, defaults={"only_admins_publish": True})


class EntryNoteTests(LendingNoteTestCase):
    def test_an_entry_starts_without_notes(self):
        self.assertEqual(
            self.notes(self.projector), {"public_note": "", "internal_note": "", "can_edit": True, "can_publish": True},
        )
        self.assertFalse(LendingNote.objects.exists())

    def test_each_note_is_saved_on_its_own(self):
        self.assertEqual(self.put(self.projector, public_note="Deposit 20").status_code, 200)
        response = self.put(self.projector, internal_note="The remote is in the drawer")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, self.notes(self.projector))
        self.assertEqual(
            (response.data["public_note"], response.data["internal_note"]), ("Deposit 20", "The remote is in the drawer"),
        )

    def test_every_member_reads_both(self):
        self.put(self.projector, public_note="Deposit 20", internal_note="Not for parties")
        shown = self.notes(self.projector, self.client_of(self.other))
        self.assertEqual((shown["public_note"], shown["internal_note"]), ("Deposit 20", "Not for parties"))

    def test_an_entry_without_text_has_no_row(self):
        self.put(self.projector, public_note="Deposit 20", internal_note="Not for parties")
        self.put(self.projector, public_note="")
        self.assertEqual(LendingNote.objects.get().internal_note, "Not for parties")
        self.put(self.projector, internal_note="")
        self.assertFalse(LendingNote.objects.exists())

    def test_a_viewer_reads_and_changes_nothing(self):
        self.put(self.projector, internal_note="Not for parties")
        self.set_role(self.other, InventoryRole.VIEWER)
        client = self.client_of(self.other)

        shown = self.notes(self.projector, client)

        self.assertEqual((shown["internal_note"], shown["can_edit"], shown["can_publish"]), ("Not for parties", False, False))
        self.assertEqual(self.put(self.projector, client, internal_note="Mine").status_code, 403)
        self.assertEqual(LendingNote.objects.get().internal_note, "Not for parties")

    def test_a_new_text_for_visitors_is_publishing(self):
        self.put(self.projector, public_note="Deposit 20")
        self.only_admins_publish()
        self.set_role(self.other, InventoryRole.EDITOR)
        client = self.client_of(self.other)

        self.assertEqual(self.notes(self.projector, client)["can_publish"], False)
        for notes, status in (
            ({"internal_note": "Not for parties"}, 200),
            # The page of the entry sends both, also the one that stays.
            ({"public_note": "Deposit 20", "internal_note": "Ask Rea"}, 200),
            ({"public_note": "Free for everybody"}, 403),
            ({"public_note": ""}, 200),
            ({"public_note": "Deposit 20"}, 403),
        ):
            with self.subTest(notes=notes):
                self.assertEqual(self.put(self.projector, client, **notes).status_code, status)
        self.assertEqual(self.notes(self.projector)["public_note"], "")
        self.assertEqual(self.notes(self.projector)["internal_note"], "Ask Rea")

    def test_only_for_what_can_be_lent_and_only_for_members(self):
        self.assertEqual(self.put(self.area, internal_note="No").status_code, 404)
        self.assertEqual(self.put(self.projector, self.client_of(self.outsider), internal_note="No").status_code, 404)
        self.assertFalse(LendingNote.objects.exists())

    def test_a_note_has_at_most_1000_characters(self):
        self.assertEqual(self.put(self.projector, internal_note="x" * 1001).status_code, 400)
        self.assertEqual(self.put(self.projector, public_note="x" * 1001).status_code, 400)
        self.assertEqual(self.put(self.projector, public_note="x" * 1000).status_code, 200)

    def test_what_another_inventory_wrote_does_not_count(self):
        """The entry was moved here. Where it came from, other people decide what visitors and members read."""
        elsewhere = Inventory.objects.create(name="Elsewhere")
        LendingNote.objects.create(entry=self.projector, inventory=elsewhere, public_note="Old", internal_note=MARK)

        shown = self.notes(self.projector)
        self.assertEqual((shown["public_note"], shown["internal_note"]), ("", ""))
        self.assertEqual(lending.visitor_notes([self.projector.pk]), {})
        self.assertEqual(self.client.get(f"/api/loans/notes/{self.inventory.pk}/").data, [])

        self.put(self.projector, internal_note="New")
        note = LendingNote.objects.get()
        self.assertEqual((note.inventory, note.public_note, note.internal_note), (self.inventory, "", "New"))

    def test_the_notes_of_an_inventory(self):
        self.put(self.projector, public_note="Deposit 20")
        self.put(self.chairs, internal_note="Stack of ten")
        other_inventory = Inventory.objects.create(name="Elsewhere")

        notes = self.client.get(f"/api/loans/notes/{self.inventory.pk}/").data

        self.assertCountEqual(notes, [
            {"entry": str(self.projector.pk), "public_note": "Deposit 20", "internal_note": ""},
            {"entry": str(self.chairs.pk), "public_note": "", "internal_note": "Stack of ten"},
        ])
        self.assertEqual(self.client.get(f"/api/loans/notes/{other_inventory.pk}/").status_code, 404)


class OtherModulesTests(LendingNoteTestCase):
    """What modules/lending.py passes on, for example to the public page of a collection."""

    def test_they_get_the_text_for_visitors_and_nothing_else(self):
        self.put(self.projector, public_note="Deposit 20", internal_note=MARK)
        self.put(self.chairs, internal_note=MARK)

        notes = lending.visitor_notes([self.projector.pk, self.chairs.pk, self.box.pk])

        self.assertEqual(notes, {self.projector.pk: "Deposit 20"})

    def test_nothing_while_the_module_is_disabled(self):
        self.put(self.projector, public_note="Deposit 20")
        InstanceSettings.objects.update(enabled_modules=[])
        self.assertEqual(lending.visitor_notes([self.projector.pk]), {})


class KitNoteTests(LendingNoteTestCase):
    def setUp(self):
        super().setUp()
        self.kit = Kit.objects.create(inventory=self.inventory, name="Film night")
        KitItem.objects.create(kit=self.kit, entry=self.projector, quantity=1)

    def patch(self, client=None, **notes):
        return (client or self.client).patch(f"/api/loans/kits/{self.kit.pk}/", notes, format="json")

    def test_a_kit_has_both_notes(self):
        response = self.patch(public_note="Pick up on Tuesdays", internal_note="The screen is in room 2")

        self.assertEqual(response.status_code, 200, response.data)
        shown = self.client_of(self.other).get(f"/api/loans/kits/{self.kit.pk}/").data
        self.assertEqual((shown["public_note"], shown["internal_note"]), ("Pick up on Tuesdays", "The screen is in room 2"))

    def test_a_new_kit_starts_without_notes(self):
        response = self.client.post("/api/loans/kits/", {
            "inventory": str(self.inventory.pk), "name": "Party", "items": [{"entry": str(self.chairs.pk), "quantity": 4}],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((response.data["public_note"], response.data["internal_note"]), ("", ""))

    def test_other_modules_get_the_text_for_visitors_and_nothing_else(self):
        self.patch(public_note="Pick up on Tuesdays", internal_note=MARK)
        kit, = lending.kits(pks=[self.kit.pk])
        self.assertEqual(kit.visitor_note, "Pick up on Tuesdays")
        self.assertNotIn(MARK, repr(kit))

    def test_a_new_text_for_visitors_is_publishing(self):
        self.only_admins_publish()
        self.set_role(self.other, InventoryRole.EDITOR)
        client = self.client_of(self.other)
        for notes, status in (
            ({"internal_note": "The screen is in room 2"}, 200), ({"public_note": "Pick up on Tuesdays"}, 403),
            ({"name": "Film evening", "public_note": ""}, 200),
        ):
            with self.subTest(notes=notes):
                self.assertEqual(self.patch(client, **notes).status_code, status)
        self.assertEqual(self.patch(public_note="Pick up on Tuesdays").status_code, 200)
        # Saving the kit with the text it has is no publishing.
        self.assertEqual(self.patch(client, name="Film night", public_note="Pick up on Tuesdays").status_code, 200)
        self.assertEqual(self.patch(client, public_note="").status_code, 200)

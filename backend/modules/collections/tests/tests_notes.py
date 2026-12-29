from account_auth.models import InventoryRole, InventoryRoleSettings, Membership
from modules.loans.models import Kit, LendingNote, Loan, Reservation
from modules.sales.models import KitOffer, Offer, SalesSettings

from ..models import CollectionEntry, CollectionKit
from .tests_kits import CollectionKitTestCase
from .tests_nesting import PublicNestingTests

MARK = "ONLY-FOR-MEMBERS"


class VisitorNoteTestCase(CollectionKitTestCase):
    """The drill and the kit have a general note for visitors, and one for the members."""

    def setUp(self):
        super().setUp()
        LendingNote.objects.create(entry=self.drill, inventory=self.inventory, public_note="Deposit 20", internal_note=MARK)
        Kit.objects.filter(pk=self.kit.pk).update(public_note="Pick up on Tuesdays", internal_note=MARK)

    def seen(self):
        self.collection.refresh_from_db()
        response = self.view()
        self.assertEqual(response.status_code, 200, response.data)
        return (
            {entry["name"]: entry["note"] for entry in response.data["entries"]},
            {kit["name"]: kit["note"] for kit in response.data["kits"]},
        )

    def set_entry(self, entry=None, user=None, **changes):
        url = self.url(self.collection, f"entries/{(entry or self.drill).pk}/")
        return self.as_user(user or self.owner).patch(url, changes, format="json")

    def set_kit(self, user=None, **changes):
        return self.as_user(user or self.owner).patch(self.kits_url(f"{self.kit.pk}/"), changes, format="json")


class VisitorNoteTests(VisitorNoteTestCase):
    def test_visitors_read_the_general_notes(self):
        self.assertEqual(self.seen(), ({"Drill": "Deposit 20", "Bits": ""}, {"Site kit": "Pick up on Tuesdays"}))

    def test_a_collection_says_something_else(self):
        self.assertEqual(self.set_entry(own_note=True, public_note="Only for neighbours").status_code, 200)
        self.assertEqual(self.set_kit(own_note=True, public_note="Ask at the bar").status_code, 200)
        self.assertEqual(self.seen(), ({"Drill": "Only for neighbours", "Bits": ""}, {"Site kit": "Ask at the bar"}))

    def test_an_own_note_without_text_shows_none(self):
        self.set_entry(own_note=True)
        self.set_kit(own_note=True, public_note="")
        self.assertEqual(self.seen(), ({"Drill": "", "Bits": ""}, {"Site kit": ""}))

    def test_switching_it_off_brings_the_general_note_back_and_keeps_the_text(self):
        self.set_entry(own_note=True, public_note="Only for neighbours")
        self.set_entry(own_note=False)
        self.assertEqual(self.seen()[0]["Drill"], "Deposit 20")
        self.assertEqual(self.collection.items.get(entry=self.drill).public_note, "Only for neighbours")

    def test_an_entry_without_a_general_note_gets_one_here(self):
        self.set_entry(self.box, own_note=True, public_note="Bring it back sorted")
        self.assertEqual(self.seen()[0]["Bits"], "Bring it back sorted")

    def test_without_a_module_that_lends_the_own_note_is_all_there_is(self):
        self.set_entry(self.box, own_note=True, public_note="Bring it back sorted")
        self.set_modules("collections")
        self.assertEqual(self.seen(), ({"Drill": "", "Bits": "Bring it back sorted"}, {}))

    def test_members_see_both_texts(self):
        self.set_entry(own_note=True, public_note="Only for neighbours")
        data = self.as_user(self.member).get(self.url(self.collection)).data
        drill = next(entry for entry in data["entries"] if entry["name"] == "Drill")
        self.assertEqual(
            (drill["general_note"], drill["own_note"], drill["public_note"]), ("Deposit 20", True, "Only for neighbours"),
        )
        kit, = data["kits"]
        self.assertEqual((kit["general_note"], kit["own_note"], kit["public_note"]), ("Pick up on Tuesdays", False, ""))
        self.assertNotIn(MARK, str(data))

    def test_hiding_still_works_on_its_own(self):
        self.assertEqual(self.set_entry(hidden=True).status_code, 200)
        self.assertEqual(self.seen()[0], {"Bits": ""})
        self.assertEqual(self.set_kit(hidden=True).status_code, 200)
        self.assertEqual(self.seen()[1], {})


class WhoSetsItTests(VisitorNoteTestCase):
    def test_only_the_owner(self):
        self.assertEqual(self.set_entry(user=self.member, own_note=True, public_note="Mine").status_code, 403)
        self.assertEqual(self.set_kit(user=self.member, own_note=True, public_note="Mine").status_code, 403)
        self.assertFalse(CollectionEntry.objects.filter(own_note=True).exists())
        self.assertFalse(CollectionKit.objects.filter(own_note=True).exists())

    def test_a_new_text_is_publishing_and_taking_one_away_is_not(self):
        InventoryRoleSettings.objects.update_or_create(inventory=self.inventory, defaults={"only_admins_publish": True})
        Membership.objects.filter(customuser=self.owner, inventory=self.inventory).update(role=InventoryRole.EDITOR)
        for change, status in (
            ({"own_note": True, "public_note": "Only for neighbours"}, 403),
            ({"public_note": "Prepared"}, 200),  # not shown while the collection has no note of its own
            ({"own_note": True}, 403),
            ({"own_note": True, "public_note": ""}, 200),
            ({"public_note": "Only for neighbours"}, 403),
            ({"own_note": False}, 200),
            ({"hidden": True}, 200),
            ({"hidden": False}, 403),
        ):
            with self.subTest(change=change):
                self.assertEqual(self.set_entry(**change).status_code, status)
                self.assertEqual(self.set_kit(**change).status_code, status)

    def test_a_request_has_to_name_a_change(self):
        self.assertEqual(self.set_entry().status_code, 400)
        self.assertEqual(self.set_entry(public_note="x" * 1001).status_code, 400)

    def test_only_for_what_is_in_the_collection(self):
        self.assertEqual(self.set_entry(self.lamp, own_note=True).status_code, 404)
        self.assertEqual(
            self.as_user(self.owner).patch(self.kits_url("987654/"), {"own_note": True}, format="json").status_code, 404,
        )


class NeverForVisitorsTests(VisitorNoteTestCase):
    """What is written for the members only is in nothing a visitor can open."""

    def setUp(self):
        super().setUp()
        self.set_modules("collections", "loans", "sales")
        SalesSettings.objects.create(
            inventory=self.inventory, currency="EUR", owner=self.owner, is_public=True, public_token="s" * 22,
        )
        Offer.objects.create(entry=self.drill, inventory=self.inventory, price="5", note="Hardly used", internal_note=MARK)
        KitOffer.objects.create(kit_id=self.kit.pk, inventory=self.inventory, name="Site kit", price="40", internal_note=MARK)
        self.set_requests(show_offers=True)
        # A text the collection prepared without switching it on, and the private notes of a loan and a reservation.
        CollectionEntry.objects.filter(entry=self.box).update(public_note=MARK)
        Loan.objects.create(entry=self.drill, lent_by=self.member, notes=MARK)
        Reservation.objects.create(
            entry=self.drill, reserved_by=self.member, starts_on=self.day(1), ends_on=self.day(2), notes=MARK,
        )

    def test_the_public_page(self):
        response = self.view()

        self.assertEqual(response.status_code, 200, response.data)
        drill = next(entry for entry in response.data["entries"] if entry["name"] == "Drill")
        self.assertEqual((drill["note"], drill["offer"]["price"]), ("Deposit 20", "5.00"))
        self.assertIsNotNone(response.data["kits"][0]["offer"])
        self.assertNotIn(MARK, response.content.decode())

    def test_a_request_and_its_status_page(self):
        asked = self.ask_for(self.wanted(self.drill), self.wanted_kit())
        self.assertEqual(asked.status_code, 201, asked.data)
        status = self.visitor.get(f"/api/collections/public-requests/{asked.data['token']}/")

        self.assertEqual(status.status_code, 200)
        self.assertNotIn(MARK, asked.content.decode() + status.content.decode())


class NestedNoteTests(PublicNestingTests):
    def test_the_page_above_shows_what_the_collection_below_says(self):
        self.below.items.filter(entry=self.hammer).update(own_note=True, public_note="Ask the caretaker")

        self.client.force_authenticate(user=None)
        entries = self.client.get(f"/api/collections/public/{self.top.public_token}/").data["entries"]
        self.assertEqual([(entry["name"], entry["note"]) for entry in entries], [("Hammer", "Ask the caretaker")])

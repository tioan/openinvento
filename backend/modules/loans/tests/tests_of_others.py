"""Members who may edit give back loans and cancel reservations of others, unless the inventory says no."""

import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from account_auth.models import InventoryRole, Membership, Notification
from account_auth.tests.tests_role_routes import png

from ..models import KitLoan, Loan, LoanCheck, LoanPhoto, LoanSettings, Reservation
from .tests_reservations import ReservationTestCase


class OthersTestCase(ReservationTestCase):
    """The user is an Editor, the loans and reservations belong to the other member, a Borrower."""

    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=media.name))
        self.set_role(self.user, InventoryRole.EDITOR)
        self.set_role(self.other, InventoryRole.BORROWER)

    def set_role(self, user, role):
        Membership.objects.filter(customuser=user, inventory=self.inventory).update(role=role)

    def loan(self, entry=None, **fields):
        loan = self.lend(entry or self.projector, user=self.other)
        Loan.objects.filter(pk=loan.pk).update(notes="Secret", **fields)
        return loan

    def kit_loans(self):
        kit_loan = KitLoan.objects.create(name="Film night")
        return kit_loan, [self.loan(entry, kit_loan=kit_loan) for entry in (self.projector, self.chairs)]

    def post(self, path, data=None, client=None, status=200):
        response = (client or self.client).post(f"/api/loans/{path}", data or {}, format="json")
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def upload(self, loan, status):
        photo = {"image": SimpleUploadedFile("photo.png", png(), content_type="image/png")}
        response = self.client.post(f"/api/loans/{loan.pk}/photos/", photo, format="multipart")
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def open_loans(self):
        return Loan.objects.filter(returned_at__isnull=True).count()

    def attempts(self):
        """(name, function) of everything that gives back or cancels something of the other member."""
        single, several, (kit_loan, _), reservation, second = (
            self.loan(), self.loan(self.chairs), self.kit_loans(),
            self.make(self.chairs, 1, 2, user=self.other), self.make(self.chairs, 1, 2, user=self.other),
        )
        back = self.loan(self.chairs, returned_at=self.at(0))
        photo = LoanPhoto.objects.create(loan=back, image=SimpleUploadedFile("photo.png", png()))
        return {
            "return": lambda: self.client.post(f"/api/loans/{single.pk}/return/"),
            "return several": lambda: self.client.post("/api/loans/return/", {"loans": [several.pk]}, format="json"),
            "return a kit": lambda: self.client.post(f"/api/loans/kit-loans/{kit_loan.pk}/return/"),
            "checklist of a loan": lambda: self.client.get(
                "/api/loans/checklists/applicable/", {"kind": "return", "loan": several.pk},
            ),
            "checklist of a kit": lambda: self.client.get(
                "/api/loans/checklists/applicable/", {"kind": "return", "kit_loan": kit_loan.pk},
            ),
            "delete a photo": lambda: self.client.delete(f"/api/loans/photos/{photo.pk}/"),
            "cancel": lambda: self.client.post(f"/api/loans/reservations/{reservation.pk}/cancel/"),
            "cancel several": lambda: self.client.post(
                "/api/loans/reservations/cancel/", {"reservations": [second.pk]}, format="json",
            ),
        }


class WhoMayTests(OthersTestCase):
    def test_an_editor_gives_back_and_cancels_for_others(self):
        for name, attempt in self.attempts().items():
            with self.subTest(name):
                self.assertLess(attempt().status_code, 300)

    def test_a_borrower_only_the_own_ones(self):
        self.set_role(self.user, InventoryRole.BORROWER)
        attempts, before = self.attempts(), self.open_loans()
        for name, attempt in attempts.items():
            with self.subTest(name):
                self.assert_error(attempt(), 403, "role_insufficient")
        self.assertEqual((self.open_loans(), Reservation.objects.open().count()), (before, 2))

    def test_the_switch_keeps_it_with_the_person(self):
        self.only_own_returns()
        attempts, before = self.attempts(), self.open_loans()
        for name, attempt in attempts.items():
            with self.subTest(name):
                self.assertIn(attempt().status_code, (403, 404))
        self.assertEqual((self.open_loans(), Reservation.objects.open().count()), (before, 2))
        self.assertFalse(Notification.objects.exists())

    def test_the_switch_does_not_count_for_those_who_left(self):
        self.only_own_returns()
        attempts = self.attempts()
        self.inventory.users.remove(self.other)
        for name, attempt in attempts.items():
            with self.subTest(name):
                self.assertLess(attempt().status_code, 300)

    def test_the_switch_only_counts_in_its_inventory(self):
        LoanSettings.objects.create(
            inventory=type(self.inventory).objects.create(name="Elsewhere"), only_own_returns=True,
        )
        self.post(f"{self.loan().pk}/return/")

    def test_only_admins_change_the_switch(self):
        url = f"/api/loans/settings/{self.inventory.pk}/"
        self.assertFalse(self.client.get(url).data["only_own_returns"])
        change = {"only_own_returns": True}
        self.assert_error(self.client.patch(url, change, format="json"), 403, "role_insufficient")
        self.set_role(self.user, InventoryRole.ADMIN)
        self.assertTrue(self.client.patch(url, change, format="json").data["only_own_returns"])

    def test_changing_deleting_and_lending_stay_with_the_person(self):
        loan, reservation = self.loan(), self.make(self.chairs, 0, 2, user=self.other)
        for response in (
            self.client.patch(f"/api/loans/{loan.pk}/", {"notes": "x"}, format="json"),
            self.client.delete(f"/api/loans/{loan.pk}/"),
        ):
            self.assertEqual(response.status_code, 404)
        for path, data in (
            (f"reservations/{reservation.pk}/lend/", {}), ("reservations/lend/", {"reservations": [reservation.pk]}),
        ):
            self.assert_error(self.client.post(f"/api/loans/{path}", data, format="json"), 403, "forbidden")
        self.assertTrue(Reservation.objects.open().exists())

    def test_what_the_lists_say(self):
        self.loan()
        self.make(self.projector, 0, 2, user=self.other)

        def shown():
            data = self.client.get(f"/api/loans/entries/{self.projector.pk}/").data
            loan, reservation = data["loans"][0], data["reservations"][0]
            return loan["can_change"], reservation["can_change"], reservation["can_lend"]

        self.assertEqual(shown(), (True, True, False))
        self.only_own_returns()
        self.assertEqual(shown(), (False, False, False))
        self.inventory.users.remove(self.other)
        self.assertEqual(shown(), (True, True, True))
        self.set_role(self.user, InventoryRole.BORROWER)
        self.assertEqual(shown(), (False, False, False))

    def test_an_own_reservation_can_be_lent_from_borrower_up(self):
        reservation = self.make(self.projector, 0, 2)
        for role, expected in ((InventoryRole.BORROWER, True), (InventoryRole.VIEWER, False)):
            self.set_role(self.user, role)
            item = self.client.get("/api/loans/reservations/").data[0]
            self.assertEqual((item["id"], item["can_change"], item["can_lend"]), (reservation.pk, True, expected))


class SeveralTests(OthersTestCase):
    def test_own_ones_and_those_of_others_together(self):
        own, foreign = self.lend(self.chairs), self.loan()
        shown = self.post("return/", {
            "loans": [own.pk, foreign.pk], "return_notes": [{"loan": foreign.pk, "note": "Scratched"}],
        })
        self.assertEqual(self.open_loans(), 0)
        foreign.refresh_from_db()
        self.assertEqual(foreign.return_note, "Scratched")
        shown = {loan["id"]: loan for loan in shown}
        self.assertEqual((shown[foreign.pk]["notes"], shown[foreign.pk]["return_note"]), ("", ""))

    def test_none_of_them_if_one_is_not_allowed(self):
        own, foreign = self.lend(self.chairs), self.loan()
        self.only_own_returns()
        self.post("return/", {"loans": [own.pk, foreign.pk]}, status=404)
        self.set_role(self.user, InventoryRole.BORROWER)
        self.post("return/", {"loans": [own.pk, foreign.pk]}, status=403)
        self.assertEqual(self.open_loans(), 2)

    def test_a_borrower_still_gives_back_the_own_part_of_a_kit(self):
        kit_loan, _ = self.kit_loans()
        own = self.lend(self.box)
        Loan.objects.filter(pk=own.pk).update(kit_loan=kit_loan)
        self.set_role(self.user, InventoryRole.BORROWER)
        shown = self.post(f"kit-loans/{kit_loan.pk}/return/")
        self.assertEqual([loan["id"] for loan in shown], [own.pk])
        self.assertEqual(self.open_loans(), 2)

    def test_answers_hide_what_belongs_to_others(self):
        kit_loan, loans = self.kit_loans()
        LoanCheck.objects.create(loan=loans[0], kind="lend", state="ok", text="Secret", required=False, position=0)
        for loan in self.post(f"kit-loans/{kit_loan.pk}/return/"):
            self.assertEqual((loan["notes"], loan["checks"], loan["return_note"], loan["photos"]), ("", [], "", []))
        photo = self.upload(loans[0], 201)
        self.assertEqual(self.client.get(photo["url"]).status_code, 404)


class NotificationTests(OthersTestCase):
    def told(self, user=None):
        notes = Notification.objects.filter(user=user or self.other).order_by("pk")
        return [(note.kind, note.title, note.message) for note in notes]

    def test_the_person_is_told(self):
        self.post(f"{self.loan().pk}/return/")
        self.post(f"reservations/{self.make(self.chairs, 1, 2, quantity=3, user=self.other).pk}/cancel/", status=204)
        self.assertEqual(self.told(), [
            ("loan_returned", "Loan returned for you: Projector", "Club: Projector"),
            ("reservation_cancelled", "Reservation cancelled for you: Chair", "Club: Chair × 3"),
        ])
        self.assertFalse(self.told(self.user))
        self.assertEqual(Notification.objects.first().metadata, {
            "inventory_name": "Club", "inventory_uuid": str(self.inventory.pk), "by": None,
        })

    def test_the_link_opens_the_list_it_is_about(self):
        self.post(f"{self.loan().pk}/return/")
        self.post(f"reservations/{self.make(self.chairs, 1, 2, quantity=3, user=self.other).pk}/cancel/", status=204)
        self.assertEqual(
            dict(Notification.objects.filter(user=self.other).values_list("kind", "link")),
            {"loan_returned": "/app/loans", "reservation_cancelled": "/app/loans?view=reservations"},
        )

    def test_who_did_it_is_only_said_where_names_are_shown(self):
        LoanSettings.objects.create(inventory=self.inventory, show_names=True)
        self.post(f"{self.loan().pk}/return/")
        self.assertEqual(self.told()[0][2], "Club: Projector (by Rea)")
        self.assertEqual(Notification.objects.get().metadata["by"], "Rea")

    def test_once_for_all_items_of_a_kit(self):
        kit_loan, loans = self.kit_loans()
        self.post(f"kit-loans/{kit_loan.pk}/return/")
        self.assertEqual(self.told(), [
            ("loan_returned", "Loan returned for you: Film night", "Club: Chair, Projector"),
        ])
        # Everything is back already.
        self.post(f"kit-loans/{kit_loan.pk}/return/")
        self.post("return/", {"loans": [loan.pk for loan in loans]})
        self.post(f"{loans[0].pk}/return/")
        self.assertEqual(len(self.told()), 1)

    def test_items_of_a_kit_that_come_back_one_by_one(self):
        for loan in self.kit_loans()[1]:
            self.post("return/", {"loans": [loan.pk]})
        self.assertEqual([message for _, _, message in self.told()], ["Club: Projector", "Club: Chair"])

    def test_several_at_once(self):
        ids = [self.make(entry, 1, 2, user=self.other).pk for entry in (self.projector, self.chairs)]
        self.post("reservations/cancel/", {"reservations": ids}, status=204)
        self.assertEqual([title for _, title, _ in self.told()], [
            "Reservation cancelled for you: Chair", "Reservation cancelled for you: Projector",
        ])

    def test_nobody_is_told_about_what_they_did_themselves_or_after_they_left(self):
        self.post(f"{self.lend(self.chairs).pk}/return/")
        self.post(f"reservations/{self.make(self.chairs, 1, 2).pk}/cancel/", status=204)
        left, inactive = self.loan(), self.loan(self.chairs)
        type(self.other).objects.filter(pk=self.other.pk).update(is_active=False)
        self.post(f"{inactive.pk}/return/")
        type(self.other).objects.filter(pk=self.other.pk).update(is_active=True)
        self.inventory.users.remove(self.other)
        self.post(f"{left.pk}/return/")
        self.assertFalse(Notification.objects.exists())

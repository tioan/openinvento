from django.utils import timezone

from inventory.models import InventoryEntry
from modules.loans.models import Kit, KitItem, KitLoan, Loan, LoanCheck, Reservation
from modules.loans.tests.simultaneous import run_simultaneously

from ..models import CollectionKit, LoanRequest
from .tests_public import NOT_FOUND_BODY
from .tests_request_items import SeveralItemsTestCase


class CollectionKitTestCase(SeveralItemsTestCase):
    """The collection has 3 drills and a box. The kit has 2 drills and a lamp that isn't in the collection."""

    def setUp(self):
        super().setUp()
        self.lamp = InventoryEntry.objects.create(
            name="Lamp", inventory=self.inventory, type="article", identifier="LAMP1", quantity=1)
        self.kit = self.make_kit("Site kit", (self.drill, 2), (self.lamp, 1))
        CollectionKit.objects.create(collection=self.collection, kit_id=self.kit.pk)

    def make_kit(self, name, *items, inventory=None):
        kit = Kit.objects.create(inventory=inventory or self.inventory, name=name)
        for entry, quantity in items:
            KitItem.objects.create(kit=kit, entry=entry, quantity=quantity)
        return kit

    def row(self, kit=None):
        return self.collection.kit_items.get(kit_id=(kit or self.kit).pk)

    def wanted_kit(self, start=2, end=4, kit=None):
        data = self.wanted(self.drill, start, end)
        del data["entry"]
        return {**data, "kit": str(self.row(kit).public_id)}

    def kits_url(self, path=""):
        return self.url(self.collection, f"kits/{path}")


class ManageKitsTests(CollectionKitTestCase):
    def add(self, *kits, user=None):
        return self.as_user(user or self.owner).post(self.kits_url(), {"kits": [kit.pk for kit in kits]}, format="json")

    def test_adding_and_removing(self):
        other = self.make_kit("Box kit", (self.box, 1))

        response = self.add(self.kit, other)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([(kit["name"], kit["items"]) for kit in response.data["kits"]], [
            ("Box kit", [{"name": "Bits", "quantity": 1}]),
            ("Site kit", [{"name": "Drill", "quantity": 2}, {"name": "Lamp", "quantity": 1}]),
        ])
        self.assertEqual(self.as_user(self.owner).delete(self.kits_url(f"{other.pk}/")).status_code, 204)
        self.assertEqual(self.as_user(self.owner).delete(self.kits_url(f"{other.pk}/")).status_code, 404)
        self.assertEqual(self.collection.kit_items.count(), 1)

    def test_adding_to_a_collection_deleted_meanwhile_is_404(self):
        other = self.make_kit("Box kit", (self.box, 1))
        with self.deleted_after_loading(self.collection):
            self.assertEqual(self.add(other).status_code, 404)
        self.assertFalse(CollectionKit.objects.filter(kit_id=other.pk).exists())

    def test_only_kits_with_items_of_the_same_inventory(self):
        empty = self.make_kit("Empty")
        foreign = self.make_kit("Foreign", (self.drill, 1), inventory=self.other_inventory)
        gone = self.make_kit("Gone", (self.box, 1))
        Kit.objects.filter(pk=gone.pk).delete()
        for kit in (empty, foreign, gone):
            with self.subTest(kit.name):
                self.assert_code(self.add(self.kit, kit), 400, "collection_kit_not_found")
        candidates = self.as_user(self.owner).get(self.kits_url("candidates/")).data
        self.assertEqual([kit["name"] for kit in candidates], ["Site kit"])

    def test_who_may_change_them(self):
        self.collection.edit_mode = "owner"
        self.collection.save()
        self.assert_code(self.add(self.kit, user=self.member), 403, "collection_read_only")
        url = self.kits_url(f"{self.kit.pk}/")
        self.assert_code(self.as_user(self.member).delete(url), 403, "collection_read_only")
        self.assert_code(self.as_user(self.member).patch(url, {"hidden": True}, format="json"), 403, "collection_owner_only")
        self.assertEqual(self.as_user(self.stranger).get(self.kits_url("candidates/")).status_code, 404)
        self.assertEqual(self.as_user(self.owner).patch(url, {"hidden": True}, format="json").data["kits"][0]["hidden"], True)


class PublicKitTests(CollectionKitTestCase):
    def public_kits(self):
        return self.view().json()["kits"]

    def test_visitors_see_the_name_the_contents_and_whether_it_is_there(self):
        self.assertEqual(self.public_kits(), [{
            "id": str(self.row().public_id), "name": "Site kit", "availability": "available", "offer": None, "note": "",
            "items": [
                {"name": "Drill", "quantity": 2, "entry": str(self.collection.items.get(entry=self.drill).public_id)},
                # Not in the collection itself, so visitors only learn its name.
                {"name": "Lamp", "quantity": 1, "entry": None},
            ],
        }])
        # One of three drills may be out, two may not.
        for state in ("available", "lent_out"):
            Loan.objects.create(entry=self.drill, lent_by=self.member, notes="SECRET")
            self.assertEqual(self.public_kits()[0]["availability"], state)
        self.assertNotIn("SECRET", self.view().content.decode())

    def test_what_visitors_do_not_see(self):
        cases = {
            "hidden": lambda: self.collection.kit_items.update(hidden=True),
            "without loans": lambda: (self.collection.kit_items.update(hidden=False), self.set_modules("collections")),
            "empty": lambda: (self.set_modules("collections", "loans"), KitItem.objects.all().delete()),
            "deleted": lambda: self.kit.delete(),
        }
        for name, prepare in cases.items():
            with self.subTest(name):
                prepare()
                self.assertEqual(self.public_kits(), [])

    def test_the_calendar_shows_the_days_without_a_complete_kit(self):
        self.set_requests(period_info="calendar")
        url = f"/api/collections/public/{self.collection.public_token}/kits/{self.row().public_id}/busy/"
        self.reserve(self.lamp, 1, 2)
        self.reserve(self.drill, 3, 4, quantity=2)
        self.reserve(self.drill, 8, 9, quantity=1)

        self.assertEqual(self.visitor.get(url).json(), [
            {"starts_on": self.day(1).isoformat(), "ends_on": self.day(4).isoformat()}])

        self.collection.kit_items.update(hidden=True)
        self.assertEqual(self.visitor.get(url).json(), NOT_FOUND_BODY)
        self.collection.kit_items.update(hidden=False)
        self.set_requests(period_info="check")
        self.assertEqual(self.visitor.get(url).status_code, 404)


class RequestKitTests(CollectionKitTestCase):
    def test_a_kit_and_an_entry_are_accepted_together(self):
        loan_request, token = self.asked_for(self.wanted_kit(), self.wanted(self.drill, 3, 5))
        item = loan_request.items.first()
        self.assertEqual((item.kit_id, item.entry, item.entry_name, item.quantity), (self.kit.pk, None, "Site kit", 1))
        self.assertEqual([row["free_pieces"] for row in self.list().data[0]["items"]], [1, 3])

        response = self.decide(loan_request, "accept")

        self.assertEqual(self.states(response.data), ("accepted", ["accepted", "accepted"]))
        kit_loan = KitLoan.objects.get()
        self.assertEqual((kit_loan.kit, kit_loan.name), (self.kit, "Site kit"))
        self.assertEqual(
            list(Reservation.objects.order_by("pk").values_list("entry", "quantity", "kit_loan", "notes")),
            [(self.drill.pk, 2, kit_loan.pk, "Requested by Anna Example"), (self.lamp.pk, 1, kit_loan.pk, "Requested by Anna Example"),
             (self.drill.pk, 1, None, "Requested by Anna Example")],
        )
        self.assertEqual(self.states(self.status(token).data), ("accepted", ["accepted", "accepted"]))

    def test_the_kit_and_a_single_entry_count_together(self):
        loan_request, _ = self.asked_for(self.wanted_kit(), self.wanted(self.drill, 3, 5, 2), self.wanted_kit(8, 9))
        self.assertEqual([row["free_pieces"] for row in self.list().data[0]["items"]], [1, 1, 1])

        response = self.decide(loan_request, "accept")

        self.assert_refused_without_change(loan_request, response, 409, "entries_not_available")
        self.assertEqual(response.data["params"], {"items": [{"index": 1, "name": "Drill", "available": 1}]})
        self.assertFalse(KitLoan.objects.exists())

    def test_an_incomplete_kit_is_not_free(self):
        self.reserve(self.lamp, 3, 3)
        loan_request, _ = self.asked_for(self.wanted_kit())
        self.assertEqual(self.list().data[0]["items"][0]["free_pieces"], 0)
        response = self.decide(loan_request, "accept")
        self.assertEqual(response.data["params"], {"items": [{"index": 0, "name": "Site kit", "available": 0}]})
        self.assertEqual(Reservation.objects.count(), 1)

        self.set_requests(period_info="check")
        response = self.ask_for(self.wanted(self.drill), self.wanted_kit())
        self.assert_code(response, 409, "collection_request_period_taken")
        # The name of the kit, not of what is missing in it.
        self.assertEqual(response.json()["params"], {"items": [{"index": 1, "name": "Site kit"}]})

    def test_either_an_entry_or_a_kit(self):
        both = {**self.wanted_kit(), **self.wanted(self.drill)}
        neither = self.wanted_kit()
        del neither["kit"]
        for item in (both, neither):
            self.assert_code(self.ask_for(item), 400, "validation_error")
        # The id of an entry isn't one of a kit.
        self.assert_code(self.ask_for({**self.wanted_kit(), "kit": self.wanted(self.drill)["entry"]}), 400, "collection_entry_not_found")
        hidden = self.wanted_kit()
        self.collection.kit_items.update(hidden=True)
        self.assert_code(self.ask_for(hidden), 400, "collection_entry_not_found")

    def test_a_deleted_kit_can_only_be_declined(self):
        loan_request, token = self.asked_for(self.wanted_kit())
        self.kit.delete()
        self.assertEqual(self.list().data[0]["can_accept"], False)
        self.assert_refused_without_change(
            loan_request, self.decide(loan_request, "accept"), 409, "collection_request_not_bookable")
        self.assertEqual(self.decide(loan_request, "decline").status_code, 200)
        self.assertEqual(self.status(token).data["entry_name"], "Site kit")

    def test_the_state_follows_all_parts(self):
        loan_request, token = self.asked_for(self.wanted_kit(0, 2))
        self.decide(loan_request, "accept")

        def state():
            return self.list().data[0]["state"]

        first, second = Reservation.objects.order_by("pk")
        for reservation, expected in ((first, "lent"), (second, "lent")):
            loan = Loan.objects.create(entry=reservation.entry, lent_by=self.owner)
            Reservation.objects.filter(pk=reservation.pk).update(loan=loan)
            self.assertEqual(state(), expected)
        Loan.objects.filter(entry=self.drill).update(returned_at=timezone.now())
        self.assertEqual(state(), "lent")
        Loan.objects.update(returned_at=timezone.now())
        self.assertEqual((state(), self.status(token).data["state"]), ("returned", "returned"))
        KitLoan.objects.all().delete()
        Reservation.objects.all().delete()
        self.assertEqual(state(), "cancelled")

    def test_only_one_of_two_requests_gets_the_shared_entry(self):
        requests = [self.asked_for(self.wanted_kit())[0], self.asked_for(self.wanted(self.drill, quantity=2), self.wanted(self.box))[0]]
        owner = self.as_user(self.owner)
        urls = [self.url(self.collection, f"requests/{loan_request.pk}/accept/") for loan_request in requests]
        responses, accepted = run_simultaneously(
            *[lambda url=url: owner.post(url) for url in urls],
            afterwards=lambda: (Reservation.objects.count(), LoanRequest.objects.filter(status="accepted").count()),
        )
        self.assertEqual(sorted(getattr(response, "status_code", 0) for response in responses), [200, 409], responses)
        self.assertEqual(accepted, (2, 1))


class HeldPiecesTests(CollectionKitTestCase):
    def test_a_kit_is_unavailable_while_a_problem_holds_a_piece(self):
        loan = Loan.objects.create(entry=self.lamp, lent_by=self.member, returned_at=timezone.now())
        check = LoanCheck.objects.create(
            loan=loan, kind="return", position=0, text="Works", required=False, state="problem", blocks_lending=True)
        self.set_requests(period_info="check")
        self.assertEqual(self.view().json()["kits"][0]["availability"], "unavailable")
        self.assert_code(self.ask_for(self.wanted_kit()), 409, "collection_request_period_taken")
        check.resolved_at = timezone.now()
        check.save()
        self.assertEqual(self.view().json()["kits"][0]["availability"], "available")
        # The other drills are enough.
        loan.entry = self.drill
        loan.save()
        LoanCheck.objects.update(resolved_at=None)
        self.assertEqual(self.view().json()["kits"][0]["availability"], "available")

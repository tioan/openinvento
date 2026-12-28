"""Visitors can't ask to borrow what is not lendable, and a request from before can't get it either."""

from inventory.models import InventoryEntry
from modules.loans.models import LendingLock, Reservation

from ..models import CollectionEntry, LoanRequest
from .tests_kits import CollectionKitTestCase


class LendingLockTestCase(CollectionKitTestCase):
    """The collection has 3 drills, a box and a kit with 2 drills and a lamp."""

    def lock(self, entry):
        LendingLock.objects.create(entry=entry)

    def can_request(self):
        data = self.view().data
        return {item["name"]: item["can_request"] for item in [*data["entries"], *data["kits"]]}


class PublicPageTests(LendingLockTestCase):
    def test_no_request_for_what_is_locked(self):
        self.assertEqual(self.can_request(), {"Bits": True, "Drill": True, "Site kit": True})

        self.lock(self.drill)

        # Also not for a kit that has it.
        self.assertEqual(self.can_request(), {"Bits": True, "Drill": False, "Site kit": False})

    def test_an_entry_of_a_kit_that_is_not_on_the_page(self):
        self.lock(self.lamp)

        self.assertEqual(self.can_request(), {"Bits": True, "Drill": True, "Site kit": False})

    def test_nothing_to_request_while_requests_are_off(self):
        self.set_requests(requests_enabled=False)

        self.assertEqual(self.can_request(), {"Bits": False, "Drill": False, "Site kit": False})


class IdenticalEntriesTests(LendingLockTestCase):
    """Three spotlights that the public page shows together."""

    def setUp(self):
        super().setUp()
        self.spots = []
        for _ in range(3):
            spot = InventoryEntry.objects.create(name="Spotlight", inventory=self.inventory, type="article", parent=self.shelf)
            CollectionEntry.objects.create(collection=self.collection, entry=spot)
            self.spots.append(spot)
        self.collection.group_identical = True
        self.collection.save(update_fields=["group_identical"])

    def groups(self):
        """[whether each can be asked for] of every group of spotlights."""
        found = {}
        for row in self.view().data["entries"]:
            if row["name"] == "Spotlight":
                found.setdefault(row["group"] or row["id"], []).append(row["can_request"])
        return sorted(found.values())

    def test_locked_and_lendable_ones_do_not_share_a_group(self):
        self.lock(self.spots[1])
        self.assertEqual(self.groups(), [[False], [True, True]])

        self.lock(self.spots[2])
        self.assertEqual(self.groups(), [[False, False], [True]])

    def test_one_group_while_requests_are_off(self):
        self.lock(self.spots[1])
        self.set_requests(requests_enabled=False)

        self.assertEqual(self.groups(), [[False, False, False]])


class CollectionPageTests(LendingLockTestCase):
    """The people of the inventory see on the page of the collection which entries are not lendable."""

    def lendable(self):
        response = self.as_user(self.owner).get(self.url(self.collection))
        self.assertEqual(response.status_code, 200, response.data)
        return {entry["name"]: entry["lendable"] for entry in response.data["entries"]}

    def test_says_which_entries_are_not_lendable(self):
        self.lock(self.drill)

        self.assertEqual(self.lendable(), {"Bits": True, "Drill": False})

    def test_all_are_lendable_while_loans_is_disabled(self):
        self.lock(self.drill)
        self.set_modules("collections")

        self.assertEqual(self.lendable(), {"Bits": True, "Drill": True})


class AskTests(LendingLockTestCase):
    def assert_locked(self, response, *places):
        self.assertEqual(response.status_code, 409, response.data)
        self.assertEqual(response.data["code"], "entry_not_lendable")
        if places:
            self.assertEqual([(item["index"], item["name"]) for item in response.data["params"]["items"]], list(places))
        self.assertFalse(LoanRequest.objects.exists())

    def test_a_single_entry(self):
        self.lock(self.drill)
        # Also while visitors learn nothing about taken days.
        for period_info in ("none", "calendar"):
            with self.subTest(period_info):
                self.set_requests(period_info=period_info)
                self.assert_locked(self.ask())

    def test_several_entries_and_kits(self):
        self.lock(self.lamp)

        response = self.ask_for(self.wanted(self.box), self.wanted_kit())

        self.assert_locked(response, (1, "Site kit"))


class DecideTests(LendingLockTestCase):
    def setUp(self):
        super().setUp()
        self.loan_request, _ = self.asked_for(self.wanted(self.drill), self.wanted(self.box))
        self.lock(self.drill)

    def items(self):
        [found] = self.as_user(self.owner).get(self.url(self.collection, "requests/")).data
        return {item["entry_name"]: item for item in found["items"]}

    def accept(self, **data):
        url = self.url(self.collection, f"requests/{self.loan_request.pk}/accept/")
        return self.as_user(self.owner).post(url, data, format="json")

    def test_shows_what_can_not_be_accepted(self):
        items = self.items()

        self.assertEqual((items["Drill"]["lendable"], items["Drill"]["can_accept"]), (False, False))
        self.assertEqual((items["Bits"]["lendable"], items["Bits"]["can_accept"]), (True, True))

    def test_can_accept_the_rest_only(self):
        response = self.accept()
        self.assertEqual(response.data["code"], "entry_not_lendable")
        self.assertFalse(Reservation.objects.exists())

        response = self.accept(items=[self.items()["Bits"]["id"]])

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([reservation.entry for reservation in Reservation.objects.all()], [self.box])

    def test_can_decline(self):
        url = self.url(self.collection, f"requests/{self.loan_request.pk}/decline/")

        self.assertEqual(self.as_user(self.owner).post(url, {}, format="json").status_code, 200)

"""Requests of members after a scan and in the calendar, for the member and for those who decide. For nobody else."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from account_auth.models import CustomUser, InventoryRole
from inventory.models import Inventory

from ..models import ReservationRequest
from .tests_member_requests import MemberRequestTestCase


class ShownTestCase(MemberRequestTestCase):
    def setUp(self):
        super().setUp()
        self.borrower = self.client_of(self.member("bo", InventoryRole.BORROWER))

    def scanned(self, entry, client=None):
        response = (client or self.client).get(f"/api/loans/entries/{entry.pk}/")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def calendar(self, client=None, first=0, last=9):
        """The requests in the calendar."""
        response = (client or self.client).get(
            f"/api/loans/calendar/{self.inventory.pk}/",
            {"from": self.day(first).isoformat(), "to": self.day(last).isoformat()},
        )
        self.assertEqual(response.status_code, 200, response.data)
        return [item for item in response.data if item["kind"] == "request"]


class ScanTests(ShownTestCase):
    def test_who_sees_what(self):
        pk = self.asked((self.chairs, 3), start=3, end=5, message="Secret")
        expected = {
            "id": pk, "quantity": 3, "kit_name": None, "starts_on": self.day(3).isoformat(),
            "ends_on": self.day(5).isoformat(), "requested_by_name": "Otto", "requested_by_image": None,
        }
        self.assertEqual(self.scanned(self.chairs)["requests"], [{**expected, "is_own": False}])
        self.assertEqual(self.scanned(self.chairs, self.viewer)["requests"], [{**expected, "is_own": True}])
        self.assertEqual(self.scanned(self.chairs, self.borrower)["requests"], [])
        self.assertEqual(self.scanned(self.projector)["requests"], [])
        self.settings(only_admins_decide=True)
        self.assertEqual(self.scanned(self.chairs)["requests"], [])

    def test_as_part_of_a_kit(self):
        self.asked((self.chairs, 2), kits=[self.kit])
        self.assertEqual(
            [(item["kit_name"], item["quantity"]) for item in self.scanned(self.chairs)["requests"]],
            [(None, 2), ("Film night", 4)],
        )
        self.assertEqual([item["kit_name"] for item in self.scanned(self.projector)["requests"]], ["Film night"])

    def test_only_what_waits_for_an_answer(self):
        self.stored(self.box, start=-9, end=-5)
        self.stored(self.box, status=ReservationRequest.Status.DECLINED)
        self.assertEqual(self.scanned(self.box, self.viewer)["requests"], [])

    def test_whether_the_inventory_lets_members_ask(self):
        self.assertTrue(self.scanned(self.box, self.viewer)["can_ask"])
        self.settings(members_can_ask=False)
        self.assertFalse(self.scanned(self.box, self.viewer)["can_ask"])

    def test_free_pieces_do_not_change(self):
        before = self.scanned(self.projector)["free"]
        self.asked(self.projector, start=0)
        self.assertEqual(self.scanned(self.projector)["free"], before)


class PictureTests(ShownTestCase):
    def test_wherever_the_name_is_shown(self):
        """Also with hidden names: whoever decides and hands out sees who it is."""
        self.settings(show_names=False)
        CustomUser.objects.filter(name="Otto").update(image="otto.jpg")
        pk = self.asked(self.box, start=0, end=2)
        requests = f"/api/loans/requests/?inventory={self.inventory.pk}"
        [request] = self.client.get(requests).data
        self.assertIn("otto.jpg", request["requested_by_image"])
        self.assertIn("otto.jpg", self.scanned(self.box)["requests"][0]["requested_by_image"])
        self.assertIn("otto.jpg", self.calendar()[0]["user_image"])
        accepted = self.client.post(f"/api/loans/requests/{pk}/accept/", {}, format="json")
        self.assertIn("otto.jpg", accepted.data["requested_by_image"])
        [reservation] = self.scanned(self.box)["reservations"]
        self.assertEqual(reservation["reserved_by_name"], "Otto")
        self.assertIn("otto.jpg", reservation["reserved_by_image"])
        [hidden] = self.scanned(self.box, self.borrower)["reservations"]
        self.assertEqual((hidden["reserved_by_name"], hidden["reserved_by_image"]), (None, None))


class CalendarTests(ShownTestCase):
    def test_who_sees_what(self):
        self.asked((self.chairs, 3), start=3, end=5, message="Secret")
        [item] = self.calendar()
        self.assertEqual(
            {key: item[key] for key in ("entry_name", "quantity", "starts_on", "ends_on", "last_day", "user_name", "is_own")},
            {
                "entry_name": "Chair", "quantity": 3, "starts_on": self.day(3).isoformat(),
                "ends_on": self.day(5).isoformat(), "last_day": self.day(5).isoformat(), "user_name": "Otto", "is_own": False,
            },
        )
        self.assertEqual((item["notes"], item["can_change"], item["returned"], item["overdue"]), ("", False, False, False))
        self.assertEqual([found["is_own"] for found in self.calendar(self.viewer)], [True])
        self.assertEqual(self.calendar(self.borrower), [])

    def test_the_items_of_a_kit(self):
        self.asked(kits=[self.kit])
        self.assertEqual([(item["entry_name"], item["quantity"]) for item in self.calendar()], [("Chair", 4), ("Projector", 1)])

    def test_the_shown_days(self):
        self.asked(self.box, start=3, end=5)
        self.assertEqual([len(self.calendar(first=first, last=last)) for first, last in ((0, 2), (0, 3), (5, 9), (6, 9))], [0, 1, 1, 0])

    def test_among_the_others_by_day(self):
        self.asked(self.box, start=2, end=3)
        self.reserve(self.projector, 1, 1)
        self.reserve(self.chairs, 3, 4)
        items = self.client.get(
            f"/api/loans/calendar/{self.inventory.pk}/",
            {"from": self.day(0).isoformat(), "to": self.day(9).isoformat()},
        ).data
        self.assertEqual([item["kind"] for item in items], ["reservation", "request", "reservation"])

    def test_an_accepted_one_is_only_the_reservation(self):
        pk = self.asked(self.box)
        self.client.post(f"/api/loans/requests/{pk}/accept/", {}, format="json")
        self.assertEqual(self.calendar(), [])

    def test_only_of_this_inventory(self):
        other = Inventory.objects.create(name="Other")
        other.users.add(self.user, through_defaults={"role": InventoryRole.ADMIN})
        ReservationRequest.objects.create(
            inventory=other, requested_by=self.user, starts_on=self.day(1), ends_on=self.day(1),
        )
        self.assertEqual(self.calendar(), [])

    def test_never_in_the_feed(self):
        self.asked(self.box, start=0, end=5)
        for client in (self.client, self.viewer):
            path = client.post(f"/api/loans/feed/{self.inventory.pk}/").data["path"]
            self.assertNotIn("VEVENT", self.anonymous_get(path))

    def anonymous_get(self, path):
        response = self.client_class().get(path)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_number_of_queries_does_not_grow(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.calendar()
                self.scanned(self.chairs)
            return len(queries)

        self.asked((self.chairs, 1), kits=[self.kit])
        self.calendar()
        before = count()
        for _ in range(3):
            self.asked((self.chairs, 1), self.box, kits=[self.kit])
        self.assertEqual(count(), before)

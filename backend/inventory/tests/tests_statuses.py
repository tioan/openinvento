"""Changing the status of entries, and where archived ones show up then."""

from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings, InventoryRole
from account_auth.roles import change_role
from inventory.models import Barcode, EntryHistory, InventoryEntry, Label
from modules.loans.models import Loan, LoanCheck, Reservation
from modules.sales.models import Hold, Offer

from .tests_entry_visibility import VisibilityTestCase


class StatusTestCase(VisibilityTestCase):
    """Home: Garage with Shelf, Nails and Box, which has the Screws. Cellar is empty."""

    def set(self, status, *entries, expect=200, client=None, **data):
        body = {"entries": [str(entry.pk) for entry in entries], "status": status, **data}
        response = (client or self.client).post("/api/entries/bulk/status/", body, format="json")
        self.assertEqual(response.status_code, expect, response.data)
        return response.json()

    def refuse_status(self, status, *entries, code, expect=409, **data):
        before = list(InventoryEntry.everything.order_by("pk").values())
        answer = self.set(status, *entries, expect=expect, **data)
        self.assertEqual(answer["code"], code)
        self.assertEqual(list(InventoryEntry.everything.order_by("pk").values()), before)
        return answer.get("params", {})

    def check(self, status, *entries, **data):
        before = list(InventoryEntry.everything.order_by("pk").values())
        answer = self.set(status, *entries, check_only=True, **data)
        self.assertEqual(list(InventoryEntry.everything.order_by("pk").values()), before)
        return answer

    def statuses(self, *entries):
        return [self.now(entry).status for entry in entries]

    def parents(self, *entries):
        return [self.now(entry).parent for entry in entries]


class ChangeTests(StatusTestCase):
    def test_there_and_back(self):
        answer = self.set("sold", self.nails, date="2026-12-03", note="eBay, 40 €")
        self.assertEqual(answer, {"changed": 1, "unchanged": 0, "along": 0, "moved": 0})
        nails = self.now(self.nails)
        self.assertEqual((nails.status, nails.status_on.isoformat(), nails.status_note), ("sold", "2026-12-03", "eBay, 40 €"))
        self.assertEqual(nails.parent, self.garage)
        self.assertEqual(self.set("sold", self.nails, date="2026-12-03", note="eBay, 40 €")["unchanged"], 1)
        self.set("active", self.nails, note="is left out")
        nails = self.now(self.nails)
        self.assertEqual((nails.status, nails.status_on, nails.status_note), ("active", None, ""))
        self.assertGreater(nails.updated_at, self.nails.updated_at)

    def test_the_history_and_the_webhooks_get_one_event(self):
        self.set("broken", self.nails)
        self.set("sold", self.nails, date="2026-12-03", note="eBay")
        rows = self.history(self.nails)["results"]
        self.assertEqual([row["kind"] for row in rows], ["entry_status_changed"] * 2)
        self.assertEqual(rows[0]["changes"], [
            {"field": "status", "before": "broken", "after": "sold"},
            {"field": "status_on", "before": None, "after": "2026-12-03"},
            {"field": "status_note", "before": "", "after": "eBay"},
        ])
        self.set("lost", self.box, contents="along")
        rows = EntryHistory.objects.filter(entry_uuid__in=(self.box.pk, self.screws.pk))
        self.assertEqual(len({row.batch for row in rows}), 1)
        self.assertEqual(len(self.inventory_history(kind="entry_status_changed")["results"]), 4)

    def test_what_is_refused(self):
        for data, parameter in (
            ({"status": "gone"}, "status"), ({"status": None}, "status"), ({"date": "yesterday"}, "date"),
            ({"note": "x" * 501}, "note"), ({"contents": "keep"}, "contents"),
        ):
            with self.subTest(parameter):
                answer = self.client.post("/api/entries/bulk/status/", {"entries": [str(self.nails.pk)], "status": "sold", **data}, format="json")
                self.assertEqual(answer.status_code, 400)
                self.assertIn(parameter, str(answer.json()))
        self.refuse_status("sold", self.nails, date=(timezone.localdate() + timedelta(days=2)).isoformat(), code="invalid_parameter", expect=400)
        self.set("sold", self.nails, date=(timezone.localdate() + timedelta(days=1)).isoformat())

    def test_all_or_none(self):
        hall = self.hall
        self.refuse_status("sold", self.nails, hall, code="entries_of_several_inventories", expect=400)
        self.trash(self.shelf)
        self.refuse_status("sold", self.nails, self.shelf, code="inaccessible_items", expect=400)

    def test_the_role(self):
        change_role(self.inventory, self.ben, InventoryRole.VIEWER)
        self.set("sold", self.nails, client=self.client_of(self.ben), expect=403)
        change_role(self.inventory, self.ben, InventoryRole.EDITOR)
        self.set("sold", self.nails, client=self.client_of(self.ben))
        self.set("active", self.nails, client=self.client_of(self.ben))
        self.set("sold", self.nails, client=self.client_of(self.stranger), expect=400)

    def test_the_number_of_queries_is_fixed(self):
        counts = []
        for number in (1, 10, 100):
            boxes = [self.make(f"Box {n}", "box", self.garage) for n in range(number)]
            for box in boxes:
                self.make("Nut", "article", box)
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.set("sold", *boxes, contents="along")["along"], number)
            counts.append(len(queries))
        self.assertEqual(*counts[1:])

    def test_a_single_entry(self):
        response = self.client.post(f"/api/entries/{self.nails.pk}/status/", {"status": "lost", "date": "2026-12-03"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        about = {name: response.json()[name] for name in ("uuid", "status", "status_on", "status_note", "archived")}
        self.assertEqual(about, {
            "uuid": str(self.nails.pk), "status": "lost", "status_on": "2026-12-03", "status_note": "", "archived": True,
        })
        response = self.client.post(f"/api/entries/{self.nails.pk}/status/", {"status": "active", "check_only": True}, format="json")
        self.assertEqual(response.json()["need_place"], [])
        self.assertEqual(self.statuses(self.nails), ["lost"])

    def test_not_with_the_entry_itself(self):
        response = self.client.patch(f"/api/entries/{self.nails.pk}/", {"status": "sold"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("/status/", str(response.json()))
        # A client that sends back what it has read.
        self.patch(self.nails, status="active", name="Long nails")
        response = self.client.post(
            "/api/entries/", {"inventory": self.inventory.pk, "name": "Nut", "type": "article", "status": "sold"}, format="json",
        )
        self.assertEqual(response.status_code, 400)


class ContentsTests(StatusTestCase):
    def test_the_contents_move_up(self):
        self.assertEqual(self.check("sold", self.box), {
            "inside": 1, "uses": {}, "promises": {}, "can_move_up": True, "need_place": [],
        })
        self.assertEqual(self.set("sold", self.box), {"changed": 1, "unchanged": 0, "along": 0, "moved": 1})
        self.assertEqual((self.parents(self.screws), self.statuses(self.screws)), ([self.garage], ["active"]))

    def test_the_contents_go_along(self):
        inner = self.make("Inner box", "box", self.box)
        nut = self.make("Nut", "article", inner)
        answer = self.set("given_away", self.box, contents="along", date="2026-12-03", note="Ben")
        self.assertEqual(answer, {"changed": 1, "unchanged": 0, "along": 3, "moved": 0})
        self.assertEqual(self.statuses(self.screws, inner, nut), ["given_away"] * 3)
        self.assertEqual(self.now(nut).status_note, "Ben")

    def test_only_the_first_level_moves(self):
        inner = self.make("Inner box", "box", self.box)
        nut = self.make("Nut", "article", inner)
        self.set("sold", self.box)
        self.assertEqual(self.parents(inner, nut), [self.garage, inner])

    def test_what_cannot_move_up(self):
        self.assertFalse(self.check("sold", self.garage)["can_move_up"])
        self.refuse_status("sold", self.garage, code="contents_cannot_be_kept", expect=400)
        self.set("sold", self.garage, contents="along")
        self.assertEqual(self.statuses(self.garage, self.shelf, self.box, self.screws, self.nails), ["sold"] * 5)

    def test_selected_contents_stay_where_they_are(self):
        self.assertEqual(self.set("sold", self.box, self.screws)["moved"], 0)
        self.assertEqual(self.parents(self.screws), [self.box])

    def test_archived_contents_stay_in_it_and_keep_their_status(self):
        self.set("lost", self.screws, date="2026-12-01")
        self.assertEqual(self.check("sold", self.box)["inside"], 0)
        self.set("sold", self.box, contents="along")
        self.assertEqual((self.parents(self.screws), self.statuses(self.screws)), ([self.box], ["lost"]))

    def test_broken_things_stay_where_they_are(self):
        self.assertEqual(self.check("broken", self.garage)["inside"], 0)
        self.set("broken", self.garage, contents="along")
        self.assertEqual(self.statuses(self.garage, self.box), ["broken", "active"])


class BackTests(StatusTestCase):
    def test_what_went_along_comes_back(self):
        nut = self.make("Nut", "article", self.box)
        self.set("lost", nut, date="2026-12-01")
        self.set("sold", self.box, contents="along", note="eBay")
        self.assertEqual(self.check("active", self.box)["inside"], 1)
        self.assertEqual(self.set("active", self.box, contents="along")["along"], 1)
        self.assertEqual(self.statuses(self.box, self.screws, nut), ["active", "active", "lost"])

    def test_the_box_alone(self):
        self.set("sold", self.box, contents="along")
        self.set("active", self.box)
        self.assertEqual(self.statuses(self.box, self.screws), ["active", "sold"])

    def test_the_nearest_place_that_is_there(self):
        for hide in (self.archive, self.trash):
            with self.subTest(hide.__name__):
                hide(self.box)
                self.archive(self.screws)
                self.assertEqual(self.set("active", self.screws)["moved"], 1)
                self.assertEqual(self.parents(self.screws), [self.garage])
                InventoryEntry.everything.filter(pk=self.screws.pk).update(parent=self.box)

    def test_a_shelf_needs_another_place(self):
        self.archive(self.garage, self.shelf, self.box, self.screws, self.nails)
        self.assertEqual(self.check("active", self.shelf)["need_place"], [{"uuid": str(self.shelf.pk), "name": "Shelf", "type": "shelf"}])
        params = self.refuse_status("active", self.shelf, self.nails, code="entries_need_place")
        self.assertEqual([entry["name"] for entry in params["entries"]], ["Shelf"])
        for wrong in (self.garage, self.hall):
            self.refuse_status("active", self.shelf, parent=str(wrong.pk), code="invalid_parameter", expect=400)
        self.set("active", self.shelf, self.nails, parent=str(self.cellar.pk))
        self.assertEqual(self.parents(self.shelf, self.nails), [self.cellar, None])

    def test_another_archived_status(self):
        self.set("lost", self.box, contents="along")
        self.assertEqual(self.set("disposed", self.box, contents="along")["along"], 1)
        self.assertEqual(self.statuses(self.box, self.screws), ["disposed"] * 2)
        self.set("sold", self.box)
        self.assertEqual((self.statuses(self.box, self.screws), self.parents(self.screws)), (["sold", "disposed"], [self.box]))


class CopyTests(StatusTestCase):
    def copy(self, entry, expect=201, **data):
        response = self.client.post(f"/api/entries/{entry.pk}/duplicate/", data, format="json")
        self.assertEqual(response.status_code, expect, response.data)
        return response.json()

    def test_the_copy_of_an_archived_entry_is_there(self):
        self.set("sold", self.box, contents="along", note="eBay")
        copy = self.copy(self.screws)
        self.assertEqual((copy["status"], copy["status_note"], copy["parent"]), ("active", "", str(self.garage.pk)))

    def test_archived_contents_are_left_out(self):
        self.set("sold", self.screws)
        copy = InventoryEntry.objects.get(pk=self.copy(self.box, contents="all")["uuid"])
        self.assertFalse(copy.children(manager="everything").exists())

    def test_no_place_for_the_copy(self):
        self.set("sold", self.garage, contents="along")
        self.assertEqual(self.copy(self.shelf, expect=409)["code"], "entries_need_place")


class UseTests(StatusTestCase):
    def setUp(self):
        super().setUp()
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["loans", "sales"]
        settings.save()

    def reserve(self, entry, days):
        day = timezone.localdate() + timedelta(days=days)
        Reservation.objects.create(entry=entry, reserved_by=self.anna, starts_on=day, ends_on=day)

    def test_what_is_promised_has_to_be_cancelled_first(self):
        self.reserve(self.nails, 1)
        offer = Offer.objects.create(entry=self.screws, inventory=self.inventory, created_by=self.anna)
        Hold.objects.create(offer=offer, quantity=1)
        for entry, use in ((self.nails, "reserved"), (self.screws, "held"), (self.box, "held")):
            with self.subTest(use):
                self.assertEqual(list(self.check("sold", entry, contents="along")["promises"]), [use])
                params = self.refuse_status("sold", entry, contents="along", include_busy=True, code="entries_promised")
                self.assertEqual(list(params["uses"]), [use])
                # What has to leave the selection is the box, not what is promised in it.
                self.assertEqual(params["uuids"], [str(entry.pk)])
        # Its contents stay, so nothing is promised of what goes.
        self.set("sold", self.box)

    def test_an_old_reservation_and_broken_things(self):
        self.reserve(self.nails, -5)
        self.set("sold", self.nails)
        self.reserve(self.box, 1)
        self.set("broken", self.box)

    def test_lent_things_need_a_confirmation(self):
        loan = Loan.objects.create(entry=self.nails, lent_by=self.anna)
        self.assertEqual(self.check("lost", self.nails)["uses"]["lent"]["entries"], [{"uuid": str(self.nails.pk), "name": "Nails"}])
        self.refuse_status("lost", self.nails, code="entries_in_use_cant_archive")
        self.set("lost", self.nails, include_busy=True)
        # Another archived status doesn't ask again.
        self.set("disposed", self.nails)
        loan.returned_at = timezone.now()
        loan.save()
        LoanCheck.objects.create(loan=loan, position=0, required=False, kind="return", text="Works", state=LoanCheck.State.PROBLEM)
        self.set("active", self.nails)
        self.refuse_status("lost", self.nails, code="entries_in_use_cant_archive")


class ListTests(StatusTestCase):
    def setUp(self):
        super().setUp()
        self.set("sold", self.nails, date="2026-12-03", note="eBay")
        self.set("broken", self.shelf)

    def names(self, **query):
        response = self.client.get("/api/entries/", {"inventory": self.inventory.pk, **query})
        self.assertEqual(response.status_code, 200, response.data)
        return [entry["name"] for entry in response.json()]

    def test_the_parameters(self):
        self.assertEqual(self.names(), ["Box", "Cellar", "Garage", "Screws", "Shelf"])
        self.assertEqual(self.names(status="sold"), ["Nails"])
        self.assertEqual(self.names(status=["sold", "broken"]), ["Nails", "Shelf"])
        self.assertEqual(self.names(archived="only"), ["Nails"])
        self.assertEqual(self.names(archived="include", within=self.garage.pk), ["Box", "Garage", "Nails", "Screws", "Shelf"])
        self.assertEqual(self.names(archived="only", include_ancestors="true"), ["Garage", "Nails"])
        self.assertEqual(self.names(ids=str(self.nails.pk)), ["Nails"])
        for query in ({"status": "gone"}, {"archived": "yes"}):
            response = self.client.get("/api/entries/", query)
            self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid_parameter"))

    def search(self, **query):
        response = self.client.get("/api/search/", {"inventory": self.inventory.pk, "limit": 50, **query})
        self.assertEqual(response.status_code, 200, response.data)
        body = response.json()
        choices = {choice["key"]: choice["count"] for choice in body["filters"]["status"]}
        return [entry["name"] for entry in body["results"]], choices, body["archived"]

    def test_the_search(self):
        every = {"active": 4, "broken": 1, "sold": 1}
        self.assertEqual(self.search(), (["Box", "Cellar", "Garage", "Screws", "Shelf"], every, 1))
        self.assertEqual(self.search(q="nails"), ([], {"sold": 1}, 1))
        self.assertEqual(self.search(q="nails", status="sold"), (["Nails"], {"sold": 1}, 0))
        self.assertEqual(self.search(status=["sold", "broken"])[0], ["Nails", "Shelf"])
        self.assertEqual(self.search(type="shelf"), (["Shelf"], {"broken": 1}, 0))
        self.assertEqual(self.search(type="article")[2], 1)
        response = self.client.get("/api/search/", {"inventory": self.inventory.pk, "status": "gone"})
        self.assertEqual(response.json()["code"], "invalid_parameter")

    def test_the_choices_of_other_filters_do_not_count_archived_ones(self):
        body = self.client.get("/api/search/", {"inventory": self.inventory.pk, "limit": 50}).json()
        self.assertEqual({choice["key"]: choice["count"] for choice in body["filters"]["type"]}, {"area": 2, "shelf": 1, "box": 1, "article": 1})

    def test_the_columns(self):
        response = self.client.get("/api/search/export/", {
            "inventory": self.inventory.pk, "status": "sold", "columns": ["name", "status", "status_on", "status_note", "location"],
        })
        self.assertEqual(response.content.decode("utf-8-sig").splitlines(), [
            "name,status,status_on,status_note,location", "Nails,sold,2026-12-03,eBay,Garage",
        ])
        response = self.client.post("/api/entries/bulk/export/", {"entries": [str(self.nails.pk)], "columns": ["name", "status"]}, format="json")
        self.assertIn("Nails,sold", response.content.decode())


class ScanTests(StatusTestCase):
    def lookup(self, code):
        response = self.client.post("/api/codes/lookup/", {"identifier": code}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return [(match["name"], match["status"], match["archived"]) for match in response.json()["matches"]]

    def test_an_archived_entry_says_so(self):
        Label.objects.create(entry=self.nails, code="0000000A")
        self.set("sold", self.nails, date="2026-12-03")
        self.assertEqual(self.lookup(self.nails.identifier), [("Nails", "sold", True)])

    def test_what_is_there_comes_first(self):
        for entry in (self.nails, self.screws):
            Barcode.objects.create(entry=entry, value="4006381333931", kind="ean")
        self.assertEqual([name for name, *_ in self.lookup("4006381333931")], ["Nails", "Screws"])
        self.set("sold", self.nails)
        self.assertEqual(self.lookup("4006381333931"), [("Screws", "active", False), ("Nails", "sold", True)])

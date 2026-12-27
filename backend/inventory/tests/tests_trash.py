"""Deleting into the trash, restoring from it, and removing for good."""

import os
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

from django.apps import apps
from django.core.files.base import ContentFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings, InventoryRole
from account_auth.roles import change_role
from inventory import trash
from inventory.label_codes import get_or_create_label
from inventory.models import (
    ArticleAttachment,
    EntryHistory,
    EntryPhoto,
    InventoryEntry,
    Label,
    Tag,
)
from modules.loans.models import Loan, Reservation
from modules.sales.models import Offer

from .tests_attachment_names import png
from .tests_statuses import StatusTestCase


def database():
    """Every row of every table, except for what only says that something happened."""
    return {
        model._meta.label: list(model._base_manager.order_by("pk").values())
        for model in apps.get_models(include_auto_created=True)
        if model._meta.managed and model is not EntryHistory
    }


class TrashTestCase(StatusTestCase):
    """Home: Garage with Shelf, Nails and Box, which has the Screws. Cellar is empty."""

    def delete(self, *entries, **data):
        body = {"entries": [str(entry.pk) for entry in entries], **data}
        count = self.client.post("/api/entries/bulk/delete/", {**body, "check_only": True}, format="json").json()["count"]
        response = self.client.post("/api/entries/bulk/delete/", {**body, "expected_count": count}, format="json")
        self.assertEqual(response.status_code, 200, response.data)

    def act(self, action, *entries, expect=200, client=None, **data):
        body = {"entries": [str(entry.pk) for entry in entries], **data}
        response = (client or self.client).post(f"/api/entries/trash/{action}/", body, format="json")
        self.assertEqual(response.status_code, expect, response.data)
        return response.json()

    def restore(self, *entries, **data):
        return self.act("restore", *entries, **data)

    def remove(self, *entries, **data):
        count = self.act("remove", *entries, check_only=True)["count"]
        return self.act("remove", *entries, expected_count=count, **data)

    def content(self, expect=200, client=None, **params):
        response = (client or self.client).get(f"/api/inventories/{self.inventory.pk}/trash/", params)
        self.assertEqual(response.status_code, expect, response.data)
        return response.json()

    def rows(self, **params):
        return {row["name"]: row for row in self.content(**params)["results"]}

    def exist(self, *entries):
        return [InventoryEntry.everything.filter(pk=entry.pk).exists() for entry in entries]

    def in_trash(self, *entries):
        return [self.now(entry).trashed_at is not None for entry in entries]

    def as_old_version(self, entry, **values):
        """What a version without a trash does: it changes entries as if they were there."""
        InventoryEntry.everything.filter(pk=entry.pk).update(updated_at=timezone.now(), **values)

    @contextmanager
    def days_later(self, days):
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=days)):
            yield

    def run_job(self, days=0, last=1):
        """The daily job in some days, which ran before ``last`` days before that."""
        settings = InstanceSettings.get_solo()
        settings.trash_checked_at = None if last is None else timezone.now() + timedelta(days=days - last)
        settings.save()
        with self.days_later(days):
            trash.remove_overdue()


class DeletingTests(TrashTestCase):
    def test_deleted_together(self):
        self.delete(self.box, self.nails)
        rows = self.rows()
        self.assertEqual(rows.keys(), {"Box", "Nails"})
        box = rows["Box"]
        self.assertEqual((box["inside"], box["place"], box["deleted_by"]), (1, ["Garage"], "Anna"))
        self.assertEqual(box["removed_on"], (timezone.localdate() + timedelta(days=30)).isoformat())
        self.assertEqual(self.in_trash(self.box, self.screws, self.nails, self.garage), [True, True, True, False])
        self.assertEqual({self.now(self.box).trash_root, self.now(self.screws).trash_root}, {self.box.pk})
        self.assertEqual(self.client.get(f"/api/entries/{self.screws.pk}/").status_code, 404)

    def test_the_old_route(self):
        self.assertEqual(self.client.delete(f"/api/entries/{self.nails.pk}/").status_code, 204)
        self.assertEqual(self.client.get(f"/api/entries/{self.nails.pk}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/entries/{self.nails.pk}/").status_code, 404)
        self.assertEqual(self.in_trash(self.nails), [True])

    def test_permanently(self):
        self.assertEqual(self.client.delete(f"/api/entries/{self.nails.pk}/?permanently=true").status_code, 204)
        self.delete(self.box, permanently=True)
        self.assertEqual(self.exist(self.nails, self.box, self.screws), [False] * 3)
        self.assertEqual(self.content()["count"], 0)

    def test_keeping_the_contents_also_keeps_what_of_them_is_in_the_trash(self):
        self.delete(self.screws)
        address = f"/api/entries/{self.box.pk}/?permanently=true"
        self.assertEqual(self.client.delete(address).status_code, 204)
        self.assertEqual((self.exist(self.box, self.screws), self.parents(self.screws)), ([False, True], [self.garage]))
        case = self.make("Case", "box", self.garage)
        pins = self.make("Pins", "article", case)
        self.delete(pins)
        self.delete(case, permanently=True, keep_box_contents=True)
        self.assertEqual((self.exist(case, pins), self.parents(pins)), ([False, True], [self.garage]))
        # Unless the box goes with the area around it.
        inner = self.make("Inner", "box", self.garage)
        lost = self.make("Lost", "article", inner)
        self.delete(lost)
        self.delete(self.garage, inner, permanently=True, keep_box_contents=True)
        self.assertEqual(self.exist(self.garage, inner, lost), [False] * 3)

    def test_archived_contents_are_counted_and_go_along(self):
        self.set("lost", self.screws)
        body = {"entries": [str(self.box.pk)], "check_only": True}
        answer = self.client.post("/api/entries/bulk/delete/", body, format="json").json()
        self.assertEqual((answer["count"], answer["archived"]), (2, 1))
        self.delete(self.box)
        self.restore(self.box)
        self.assertEqual(self.statuses(self.box, self.screws), ["active", "lost"])

    def test_what_was_deleted_before_keeps_its_own_row(self):
        self.delete(self.screws)
        self.delete(self.box)
        rows = self.rows()
        self.assertEqual((rows["Screws"]["inside"], rows["Screws"]["place"]), (0, ["Garage", "Box"]))
        self.assertEqual(rows["Box"]["inside"], 1)
        self.assertEqual(self.content()["entries"], 2)
        self.restore(self.box)
        self.assertEqual(self.in_trash(self.box, self.screws), [False, True])

    def test_events(self):
        self.delete(self.box)
        self.restore(self.box)
        self.delete(self.box)
        self.remove(self.box)
        rows = EntryHistory.objects.filter(entry_uuid=self.screws.pk).order_by("pk")
        self.assertEqual(
            [row.kind for row in rows if row.kind != "entry_created"],
            ["entry_deleted", "entry_restored", "entry_deleted", "entry_removed"],
        )
        batches = EntryHistory.objects.filter(entry_uuid__in=(self.box.pk, self.screws.pk), kind="entry_removed")
        self.assertEqual(len({row.batch for row in batches}), 1)


class RestoringTests(TrashTestCase):
    def test_everything_is_as_before(self):
        tag = Tag.objects.create(inventory=self.inventory, name="Loud", color="#112233")
        self.screws.tags.add(tag)
        Label.objects.create(entry=self.screws, code="0000000A")
        photo = EntryPhoto(entry=self.screws, image=ContentFile(png(), name="photo.png"), position=0)
        photo.save()
        ArticleAttachment.objects.create(entry=self.screws, link="https://example.org/", name="Manual")
        Loan.objects.create(entry=self.screws, lent_by=self.anna, quantity=1)
        Offer.objects.create(entry=self.screws, inventory=self.inventory)
        today = timezone.localdate()
        Reservation.objects.create(entry=self.box, reserved_by=self.anna, starts_on=today, ends_on=today)
        InstanceSettings.get_solo()
        before = database()
        self.delete(self.box, include_busy=True)
        self.assertNotEqual(database(), before)
        self.assertEqual(self.restore(self.box), {"restored": 2, "moved": 0})
        self.assertEqual(database(), before)
        self.assertTrue(os.path.exists(photo.image.path))

    def test_one_of_the_contents_stands_for_all(self):
        self.delete(self.box)
        self.assertEqual(self.restore(self.screws)["restored"], 2)
        self.assertEqual(self.content()["count"], 0)

    def test_into_the_nearest_place(self):
        self.delete(self.screws)
        self.delete(self.box)
        self.assertEqual(self.restore(self.screws), {"restored": 1, "moved": 1})
        self.assertEqual(self.parents(self.screws), [self.garage])
        self.restore(self.box)
        self.assertEqual(self.parents(self.box), [self.garage])

    def test_with_its_place(self):
        self.delete(self.screws)
        self.delete(self.box)
        self.assertEqual(self.restore(self.screws, self.box), {"restored": 2, "moved": 0})
        self.assertEqual(self.parents(self.screws, self.box), [self.box, self.garage])

    def test_a_place_that_was_archived(self):
        self.delete(self.screws)
        self.set("sold", self.box)
        self.restore(self.screws)
        self.assertEqual(self.parents(self.screws), [self.garage])

    def test_an_archived_entry_stays_in_an_archived_place(self):
        self.set("sold", self.box, contents="along")
        self.delete(self.screws)
        self.assertEqual(self.restore(self.screws)["moved"], 0)
        self.assertEqual((self.parents(self.screws), self.statuses(self.screws)), ([self.box], ["sold"]))

    def test_asks_for_a_place(self):
        self.delete(self.box)
        self.delete(self.garage)
        error = self.restore(self.box, expect=409)
        self.assertEqual((error["code"], error["params"]["uuids"]), ("entries_need_place", [str(self.box.pk)]))
        self.assertEqual(self.in_trash(self.box), [True])
        self.restore(self.box, parent=str(self.garage.pk), expect=400)
        self.restore(self.box, parent=str(self.cellar.pk))
        self.assertEqual(self.parents(self.box, self.screws), [self.cellar, self.box])

    def test_only_what_is_in_the_trash(self):
        self.delete(self.nails)
        for entries in ((self.box,), (self.nails, self.box)):
            self.assertEqual(self.restore(*entries, expect=400)["code"], "inaccessible_items")
        self.assertEqual(self.in_trash(self.nails), [True])
        self.restore(self.nails)
        # Somebody else was faster.
        self.restore(self.nails, expect=400)


class RemovingTests(TrashTestCase):
    def test_by_hand(self):
        photo = EntryPhoto(entry=self.screws, image=ContentFile(png(), name="photo.png"), position=0)
        photo.save()
        self.delete(self.screws)
        self.delete(self.box)
        self.assertEqual(self.act("remove", self.box, check_only=True), {"count": 2, "uses": {}})
        self.assertEqual(self.act("remove", self.box, expect=400)["code"], "invalid_parameter")
        self.assertEqual(self.act("remove", self.box, expected_count=1, expect=409)["code"], "entries_changed_meanwhile")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.remove(self.box), {"removed": 2})
        self.assertEqual(self.exist(self.box, self.screws, self.nails), [False, False, True])
        self.assertFalse(os.path.exists(photo.image.path))

    def test_all_of_an_inventory(self):
        def empty(**data):
            return self.client.post("/api/entries/trash/remove/", {"inventory": str(self.inventory.pk), **data}, format="json").json()

        self.assertEqual(empty(check_only=True), {"count": 0, "uses": {}})
        self.assertEqual(empty(expected_count=0), {"removed": 0})
        self.delete(self.nails)
        self.delete(self.box)
        self.assertEqual(empty(check_only=True)["count"], 3)
        self.assertEqual(empty(expected_count=3), {"removed": 3})
        self.assertEqual(self.exist(self.nails, self.box, self.screws, self.garage), [False, False, False, True])

    def test_says_what_is_still_in_use(self):
        Loan.objects.create(entry=self.nails, lent_by=self.anna, quantity=1)
        self.delete(self.nails, include_busy=True)
        self.assertEqual(self.act("remove", self.nails, check_only=True)["uses"]["lent"]["count"], 1)
        self.remove(self.nails)
        self.assertFalse(Loan.objects.exists())

    def test_the_job_waits_for_the_days(self):
        self.delete(self.nails)
        self.run_job(days=29)
        self.assertEqual(self.exist(self.nails), [True])
        self.run_job(days=31)
        self.assertEqual(self.exist(self.nails), [False])

    def test_each_inventory_has_its_days(self):
        self.delete(self.nails)
        self.assertEqual(self.content(days=30), {"overdue": 0})
        address = f"/api/inventories/{self.inventory.pk}/"
        for days in (0, 366, "x"):
            self.assertEqual(self.client.patch(address, {"trash_days": days}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(address, {"trash_days": 3}, format="json").json()["trash_days"], 3)
        with self.days_later(5):
            self.assertEqual(self.content(days=4), {"overdue": 1})
            self.assertEqual(self.content(days=6), {"overdue": 0})
        self.run_job(days=4)
        self.assertEqual(self.exist(self.nails), [False])

    def test_what_was_deleted_before_goes_first(self):
        self.delete(self.screws)
        InventoryEntry.everything.filter(pk=self.screws.pk).update(
            trashed_at=timezone.now() - timedelta(days=20), updated_at=timezone.now() - timedelta(days=21),
        )
        self.delete(self.box)
        self.run_job(days=11)
        self.assertEqual(self.exist(self.box, self.screws), [True, False])

    def test_the_job_removes_nothing_after_a_pause(self):
        self.delete(self.nails)
        self.run_job(days=40, last=None)
        self.run_job(days=40, last=3)
        # Restarts, and midnight a few minutes after the backup was restored.
        for days in (40, 40.01, 40.8):
            with self.days_later(days):
                trash.remove_overdue()
        self.assertEqual(self.exist(self.nails), [True])
        with self.days_later(41):
            trash.remove_overdue()
        self.assertEqual(self.exist(self.nails), [False])

    def test_one_that_fails_stops_no_other(self):
        self.delete(self.nails)
        self.delete(self.box)
        remove = trash._remove_overdue

        def fails(inventory, root, now):
            if root == self.box.pk:
                raise ValueError
            remove(inventory, root, now)

        with patch("inventory.trash._remove_overdue", fails), self.assertLogs("inventory.trash", "ERROR"):
            self.run_job(days=31)
        self.assertEqual(self.exist(self.nails, self.box), [False, True])


class OldVersionTests(TrashTestCase):
    """After going back to a version without a trash, and forward again."""

    def test_what_was_changed_stays_until_somebody_decides(self):
        self.delete(self.box)
        self.as_old_version(self.screws, quantity=7)
        self.assertIsNone(self.rows()["Box"]["removed_on"])
        self.run_job(days=31)
        self.assertEqual(self.exist(self.box, self.screws), [True, True])
        self.remove(self.box)
        self.assertEqual(self.exist(self.box, self.screws), [False, False])

    def test_what_was_put_into_something_deleted_moves(self):
        self.delete(self.box)
        self.as_old_version(self.nails, parent=self.box)
        self.run_job(days=31)
        self.assertEqual((self.exist(self.box, self.nails), self.parents(self.nails)), ([False, True], [self.garage]))

    def test_removing_by_hand_spares_it_too(self):
        self.delete(self.box)
        self.as_old_version(self.nails, parent=self.box)
        count = self.act("remove", self.box, check_only=True)["count"]
        self.assertEqual(count, 2)
        self.assertEqual(self.act("remove", self.box, expected_count=count), {"removed": 2})
        self.assertEqual((self.exist(self.nails), self.parents(self.nails)), ([True], [self.garage]))

    def test_what_was_put_into_something_archived_moves(self):
        self.set("sold", self.box, contents="along")
        self.as_old_version(self.nails, parent=self.box)
        self.run_job()
        self.assertEqual(self.parents(self.nails, self.screws), [self.garage, self.box])

    def test_a_place_comes_back_if_there_is_no_other(self):
        self.delete(self.garage)
        self.as_old_version(self.box, trashed_at=None, trash_root=None)
        self.run_job()
        self.assertEqual(self.in_trash(self.garage, self.box, self.nails), [False, False, True])
        self.restore(self.nails)
        self.assertEqual(self.parents(self.nails), [self.garage])

    def test_without_the_outermost_entry(self):
        self.delete(self.box)
        InventoryEntry.everything.filter(pk=self.screws.pk).update(parent=self.garage)
        InventoryEntry.everything.filter(pk=self.box.pk).delete()
        self.assertEqual(self.rows().keys(), {"Screws"})
        self.restore(self.screws)
        self.assertEqual(self.in_trash(self.screws), [False])


class RouteTests(TrashTestCase):
    def test_who_may(self):
        self.delete(self.nails)
        change_role(self.inventory, self.ben, InventoryRole.EDITOR)
        self.content(client=self.client_of(self.ben), expect=403)
        self.act("restore", self.nails, client=self.client_of(self.ben), expect=403)
        self.act("remove", self.nails, client=self.client_of(self.ben), expect=403, check_only=True)
        response = self.client_of(self.ben).post("/api/entries/trash/remove/", {"inventory": str(self.inventory.pk)}, format="json")
        self.assertEqual(response.status_code, 403)
        self.client.patch(f"/api/inventories/{self.inventory.pk}/role-settings/", {"editors_delete": True}, format="json")
        self.assertEqual(self.content(client=self.client_of(self.ben))["count"], 1)
        self.act("restore", self.nails, client=self.client_of(self.ben))

    def test_the_list(self):
        self.delete(self.nails)
        self.delete(self.box)
        self.assertEqual([row["name"] for row in self.content()["results"]], ["Box", "Nails"])
        self.assertEqual([row["name"] for row in self.content(limit=1, offset=1)["results"]], ["Nails"])
        # The screws are in the box.
        self.assertEqual(self.rows(q="screw").keys(), {"Box"})
        self.assertEqual(self.content(q="nothing")["count"], 0)
        self.content(limit="x", expect=400)
        self.content(days=0, expect=400)

    def test_the_number_of_queries_stays(self):
        def queries():
            with CaptureQueriesContext(connection) as found:
                self.content()
            return len(found)

        self.delete(self.nails)
        few = queries()
        more = [InventoryEntry.objects.create(inventory=self.inventory, type="article", name=f"N{i}") for i in range(20)]
        for entry in more:
            self.delete(entry)
        self.assertEqual(queries(), few)

    def test_a_scan_says_so_to_members(self):
        code = get_or_create_label(self.nails).code
        self.delete(self.nails)
        for body in (
            {"label_code": code}, {"identifier": code}, {"identifier": self.nails.identifier},
            {"identifier": self.nails.identifier, "inventory_identifier": self.inventory.identifier},
        ):
            response = self.client.post("/api/codes/lookup/", body, format="json")
            self.assertEqual((response.status_code, response.json()["code"]), (404, "entry_in_trash"))
            params = response.json()["params"]
            self.assertEqual((params["uuid"], params["name"], params["can_restore"]), (str(self.nails.pk), "Nails", True))
        change_role(self.inventory, self.ben, InventoryRole.VIEWER)
        answer = self.client_of(self.ben).post("/api/codes/lookup/", {"label_code": code}, format="json").json()
        self.assertFalse(answer["params"]["can_restore"])
        self.inventory.memberships.filter(customuser=self.ben).delete()
        answer = self.client_of(self.ben).post("/api/codes/lookup/", {"label_code": code}, format="json").json()
        self.assertEqual(answer["code"], "code_not_found")

    def test_an_identifier_stays_taken(self):
        self.delete(self.nails)
        new = {"inventory": str(self.inventory.pk), "type": "article", "name": "New", "identifier": self.nails.identifier}
        response = self.client.post("/api/entries/", new, format="json")
        self.assertEqual((response.status_code, response.json()["code"]), (409, "identifier_in_trash"), response.data)
        self.assertEqual(response.json()["params"]["name"], "Nails")
        address = f"/api/entries/{self.screws.pk}/"
        response = self.client.patch(address, {"identifier": self.nails.identifier}, format="json")
        self.assertEqual(response.json()["code"], "identifier_in_trash")
        self.remove(self.nails)
        self.assertEqual(self.client.post("/api/entries/", new, format="json").status_code, 201)


class LoanTests(TrashTestCase):
    def test_what_is_lent_can_still_be_given_back(self):
        loan = Loan.objects.create(entry=self.nails, lent_by=self.anna, quantity=1)
        self.delete(self.nails, include_busy=True)
        found = self.client.get("/api/loans/").json()
        found = found["results"] if isinstance(found, dict) else found
        self.assertEqual([(row["entry_name"], row["entry_in_trash"]) for row in found], [("Nails", True)])
        self.restore(self.nails)
        self.assertFalse(self.client.get(f"/api/loans/{loan.pk}/").json()["entry_in_trash"])

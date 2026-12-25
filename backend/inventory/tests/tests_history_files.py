"""Attachments and further photos in the history of entries, and what of their names is kept."""

import json
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from inventory import entry_events, history
from inventory.models import ArticleAttachment, EntryHistory, EntryPhoto, InventoryEntry

from .tests_entry_photos import photo_file
from .tests_history import HistoryTestCase

JANE = "Invoice Jane Doe"


class FileHistoryTestCase(HistoryTestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        super().setUp()
        self.events = []
        handlers = patch.dict(entry_events._handlers, {"test": self.events.append})
        handlers.start()
        self.addCleanup(handlers.stop)

    def request(self, method, url, status, data=None, format="json"):
        response = getattr(self.client, method)(url, data, format=format)
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def attach(self, name=JANE, entry=None, **data):
        data = {"file": SimpleUploadedFile("scan.pdf", b"%PDF-1.4"), "name": name, "kind": "receipt", **data}
        url = f"/api/article-attachments/?entry={(entry or self.screws).pk}"
        return self.request("post", url, 201, data, "multipart")["id"]

    def change(self, pk, **data):
        self.request("patch", f"/api/article-attachments/?id={pk}", 200, data)

    def detach(self, pk):
        self.request("delete", f"/api/article-attachments/?id={pk}", 204)

    def last(self, **kwargs):
        kind, changes = self.rows(**kwargs)[0]
        self.assertEqual(kind, "updated")
        return changes

    def stored(self):
        return json.dumps(list(EntryHistory.objects.values_list("changes", flat=True)))


class AttachmentHistoryTests(FileHistoryTestCase):
    def test_added_renamed_another_kind_and_deleted(self):
        pk = self.attach()
        about = {"label": JANE, "kind": "receipt", "type": "pdf"}
        self.assertEqual(self.last(), [{"field": "attachment", **about, "before": False, "after": True}])
        self.change(pk, name="Bill")
        about["label"] = "Bill"
        self.assertEqual(self.last(), [{"field": "attachment_name", **about, "before": None, "after": None}])
        self.change(pk, kind="warranty")
        about["kind"] = "warranty"
        self.assertEqual(self.last(), [{"field": "attachment_kind", **about, "before": "receipt", "after": "warranty"}])
        self.change(pk, name="Card", kind="manual")
        self.assertEqual([change["field"] for change in self.last()], ["attachment_name", "attachment_kind"])
        # The older rows follow the name it has now, and lose it together with the attachment.
        self.assertEqual({change["label"] for _, changes in self.rows() for change in changes}, {"Card"})
        self.detach(pk)
        about = {"label": None, "kind": "manual", "type": "pdf"}
        self.assertEqual(self.last(), [{"field": "attachment", **about, "before": True, "after": False}])
        self.assertEqual({change["label"] for _, changes in self.rows() for change in changes}, {None})
        self.assertEqual(len(self.rows()), 5)
        self.assertEqual({(event.kind, event.user) for event in self.events}, {("entry_updated", self.anna)})

    def test_names_are_not_stored(self):
        pk = self.attach()
        self.change(pk, name="Contract John Roe")
        self.detach(pk)
        for name in ("Jane", "John"):
            self.assertNotIn(name, self.stored())

    def test_a_link_and_an_image_without_a_name(self):
        self.request("post", f"/api/article-attachments/?entry={self.box.pk}", 201, {
            "link": "https://example.org/private", "name": "Shop",
        })
        self.assertEqual(self.last(entry=self.box), [
            {"field": "attachment", "label": "Shop", "kind": "other", "type": "link", "before": False, "after": True},
        ])
        self.assertNotIn("example.org", self.stored())
        url = f"/api/article-attachments/?entry={self.garage.pk}"
        self.request("post", url, 201, {"file": photo_file(size=(20, 10))}, "multipart")
        self.assertEqual(self.last(entry=self.garage), [
            {"field": "attachment", "label": None, "kind": "photo", "type": "jpg", "before": False, "after": True},
        ])

    def test_only_the_attachment_that_changed(self):
        first, second = self.attach("One"), self.attach("Two")
        self.change(second, name="Three")
        [event] = self.events[2:]
        self.assertEqual([list(items) for items in event.changes["attachments"]], [[str(second)], [str(second)]])
        self.detach(first)
        self.assertEqual(list(EntryHistory.objects.first().changes["attachments"][0]), [str(first)])

    def test_nothing_for_the_same_values_and_for_what_is_refused(self):
        pk = self.attach()
        self.change(pk, name=JANE, kind="receipt")
        self.request("patch", f"/api/article-attachments/?id={pk}", 400, {"kind": "x"})
        url = f"/api/article-attachments/?entry={self.screws.pk}"
        self.request("post", url, 400, {"file": SimpleUploadedFile("x.exe", b"x")}, "multipart")
        self.client = self.client_of(self.stranger)
        self.request("delete", f"/api/article-attachments/?id={pk}", 404)
        self.client = self.client_of(self.anna)
        self.assertEqual(len(self.rows()), 1)

    def test_the_old_inventory_does_not_see_names_from_the_new_one(self):
        pk = self.attach()
        office = self.make_inventory("Office", self.stranger)
        InventoryEntry.objects.filter(pk=self.screws.pk).update(inventory=office, parent=None)
        ArticleAttachment.objects.filter(pk=pk).update(name="Secret of the office")
        [row] = self.inventory_history()["results"]
        self.assertEqual(row["changes"][0]["label"], None)

    def test_the_number_of_queries_does_not_grow(self):
        counts = []
        for number in range(3):
            self.attach(f"File {number}")
            with CaptureQueriesContext(connection) as queries:
                self.inventory_history()
            counts.append(len(queries))
        self.assertEqual(len(set(counts)), 1, counts)


class KeptAttachmentNameTests(FileHistoryTestCase):
    def test_kept_as_they_were_until_it_is_switched_off(self):
        self.assertFalse(self.client.get("/api/instance-settings/").json()["history_keeps_attachment_names"])
        before = self.attach("Before the setting")
        self.configure(history_keeps_attachment_names=True)
        pk = self.attach()
        self.change(pk, name="Bill")
        self.detach(pk)
        self.detach(before)
        labels = [(change["field"], change["label"], change["before"], change["after"]) for _, [change] in self.rows()]
        kept = [
            ("attachment", "Before the setting", True, False),
            ("attachment", "Bill", True, False),
            ("attachment_name", "Bill", JANE, "Bill"),
            ("attachment", JANE, False, True),
            ("attachment", None, False, True),
        ]
        self.assertEqual(labels, kept)

        # Another setting doesn't touch them.
        self.configure(history_keeps_names=False)
        self.assertIn(JANE, self.stored())
        with patch.object(history, "_CHUNK", 2):
            self.configure(history_keeps_attachment_names=False)
        for name in (JANE, "Bill", "Before"):
            self.assertNotIn(name, self.stored())
        labels = [(change["field"], change["label"], change["before"], change["after"]) for _, [change] in self.rows()]
        self.assertEqual(labels, [
            (field, None, *((None, None) if field == "attachment_name" else values)) for field, _, *values in kept
        ])

    def test_removing_the_names_leaves_other_rows_alone(self):
        self.configure(history_keeps_attachment_names=True)
        self.patch(self.screws, name="Bolts")
        self.attach()
        self.configure(history_keeps_attachment_names=False)
        self.assertEqual(self.rows()[1], ("updated", [{"field": "name", "before": "Screws", "after": "Bolts"}]))


class PhotoHistoryTests(FileHistoryTestCase):
    def setUp(self):
        super().setUp()
        self.url = f"/api/entries/{self.screws.pk}/photos/"

    def add(self):
        return self.request("post", self.url, 201, {"image": photo_file(size=(20, 10))}, "multipart")["uuid"]

    def photos(self, count, after, field="photo"):
        return [{"field": field, "count": count, "before": not after, "after": after}]

    def test_added_shown_hidden_and_deleted(self):
        first = self.add()
        self.assertEqual(self.last(), self.photos(1, True))
        self.request("patch", f"{self.url}{first}/", 200, {"is_public": True})
        self.assertEqual(self.last(), self.photos(1, True, "photo_public"))
        self.add()
        self.add()
        # Only those that weren't shown yet.
        self.request("patch", self.url, 200, {"is_public": True})
        self.assertEqual(self.last(), self.photos(2, True, "photo_public"))
        self.request("patch", self.url, 200, {"is_public": False})
        self.assertEqual(self.last(), self.photos(3, False, "photo_public"))
        self.request("delete", f"{self.url}{first}/", 204)
        self.assertEqual(self.last(), self.photos(1, False))
        self.assertEqual(len(self.rows()), 7)
        self.assertEqual({(event.kind, event.user) for event in self.events}, {("entry_updated", self.anna)})

    def test_nothing_for_sorting_and_for_the_same_values(self):
        first, second = self.add(), self.add()
        self.request("patch", self.url, 200, {"order": [second, first]})
        self.request("patch", self.url, 200, {"is_public": False})
        self.request("patch", f"{self.url}{first}/", 200, {"is_public": False})
        self.assertEqual(len(self.rows()), 2)
        # Sorted and shown at once: only what is shown counts.
        self.request("patch", self.url, 200, {"order": [first, second], "is_public": True})
        self.assertEqual((len(self.rows()), self.last()), (3, self.photos(2, True, "photo_public")))

    def test_the_main_photo_has_its_own_line(self):
        photo = self.add()
        self.request("post", f"{self.url}{photo}/main/", 200)
        self.assertEqual(self.last(), [{"field": "image", "before": False, "after": True}])
        self.assertEqual(len(self.rows()), 2)

    def test_a_photo_that_is_refused(self):
        self.request("post", self.url, 400, {"image": SimpleUploadedFile("x.jpg", b"x")}, "multipart")
        self.assertEqual((self.rows(), self.events, EntryPhoto.objects.count()), ([], [], 0))

    def test_in_the_export(self):
        self.add()
        self.attach()
        rows = history.history_data(EntryHistory.objects.order_by("pk"))
        self.assertEqual([row["changes"][0]["field"] for row in rows], ["photo", "attachment"])

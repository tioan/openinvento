"""What the managers of entries leave out, and what has to work with entries that they leave out."""

import tempfile

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.utils import timezone

from inventory.contents_list import contents
from inventory.lifecycle import (
    ARCHIVED_STATUSES,
    PRESENT_STATUSES,
    EntryStatus,
    visible,
)
from inventory.models import EntryPhoto, InventoryEntry, Label, Tag

from .tests_bulk_inventory import BulkInventoryTestCase
from .tests_entry_photos import photo_file


class VisibilityTestCase(BulkInventoryTestCase):
    @staticmethod
    def archive(*entries, status=EntryStatus.SOLD):
        InventoryEntry.everything.filter(pk__in=[entry.pk for entry in entries]).update(status=status)

    @staticmethod
    def trash(*entries):
        InventoryEntry.everything.filter(pk__in=[entry.pk for entry in entries]).update(trashed_at=timezone.now())

    @staticmethod
    def now(entry):
        return InventoryEntry.everything.get(pk=entry.pk)


class ManagerTests(VisibilityTestCase):
    def names(self, entries):
        return set(entries.filter(pk__in=(self.screws.pk, self.nails.pk, self.shelf.pk)).values_list("name", flat=True))

    def test_what_each_manager_leaves_out(self):
        self.archive(self.nails)
        self.trash(self.screws)
        self.assertEqual(self.names(InventoryEntry.objects), {"Shelf"})
        self.assertEqual(self.names(InventoryEntry.with_archived), {"Shelf", "Nails"})
        self.assertEqual(self.names(InventoryEntry.everything), {"Shelf", "Nails", "Screws"})

    def test_every_status(self):
        for status in EntryStatus:
            with self.subTest(status):
                self.archive(self.nails, status=status)
                self.assertEqual(InventoryEntry.objects.filter(pk=self.nails.pk).exists(), status in PRESENT_STATUSES)
                entry = self.now(self.nails)
                self.assertEqual((entry.archived, entry.is_present), (status in ARCHIVED_STATUSES, status in PRESENT_STATUSES))

    def test_the_trash_does_not_depend_on_the_status(self):
        self.archive(self.nails)
        self.trash(self.nails)
        self.assertFalse(InventoryEntry.with_archived.filter(pk=self.nails.pk).exists())
        self.assertEqual(self.now(self.nails).status, EntryStatus.SOLD)
        self.assertFalse(self.now(self.nails).is_present)

    def test_relations(self):
        tag = Tag.objects.create(inventory=self.inventory, name="Metal")
        tag.entries.add(self.nails, self.shelf)
        self.archive(self.nails)
        self.assertEqual(list(tag.entries.all()), [self.shelf])
        self.assertNotIn(self.nails, self.garage.children.all())
        self.assertIn(self.nails, self.garage.children(manager="with_archived").all())
        # The way from a record to its entry isn't filtered.
        label = Label.objects.create(entry=self.nails, code="0000000A")
        self.assertEqual(Label.objects.get(pk=label.pk).entry, self.nails)
        self.assertFalse(Label.objects.filter(visible("entry__"), pk=label.pk).exists())

    def test_the_list_of_contents(self):
        self.archive(self.nails)
        self.trash(self.box)
        self.assertEqual([entry.name for _level, entry in contents(self.garage)], ["Shelf"])


class HiddenEntryTests(VisibilityTestCase):
    def test_a_taken_identifier(self):
        for hide, status in ((self.archive, 400), (self.trash, 409)):
            with self.subTest(hide.__name__):
                hide(self.nails)
                other = InventoryEntry(name="Other", type="article", inventory=self.inventory, identifier=self.nails.identifier)
                with self.assertRaises(ValidationError):
                    other.save()
                response = self.client.post("/api/entries/", {
                    "name": "Other", "type": "article", "inventory": str(self.inventory.pk), "identifier": self.nails.identifier,
                }, format="json")
                self.assertEqual(response.status_code, status, response.data)
                response = self.client.patch(f"/api/entries/{self.shelf.pk}/", {"identifier": self.nails.identifier}, format="json")
                self.assertEqual(response.status_code, status, response.data)

    def test_an_identifier_that_a_deleted_entry_has_in_the_other_inventory(self):
        taken = self.make("Taken", "article", inventory=self.workshop, identifier=self.nails.identifier)
        self.trash(taken)
        self.refuse(self.nails, code="entries_identifier_taken")

    def test_saving_an_archived_entry_keeps_its_photo(self):
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            self.nails.image = photo_file()
            self.nails.save()
            for hide in (self.archive, self.trash):
                hide(self.nails)
                entry = self.now(self.nails)
                before = entry.image.name, entry.image_small.name
                entry.name = "Other"
                entry.save()
                self.assertEqual((entry.image.name, entry.image_small.name), before)

    def test_the_main_photo_of_an_archived_entry(self):
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            self.nails.image = photo_file()
            self.nails.save()
            photo = EntryPhoto.objects.create(entry=self.nails, image=photo_file(color="blue"))
            self.archive(self.nails)
            response = self.client.post(f"/api/entries/{self.nails.pk}/photos/{photo.pk}/main/")
            self.assertEqual(response.status_code, 200, response.data)

    def test_an_archived_entry_can_be_edited_where_it_is(self):
        self.archive(self.box, self.screws)
        self.patch(self.screws, name="Old screws", parent=str(self.box.pk))
        self.assertEqual((self.now(self.screws).name, self.now(self.screws).parent), ("Old screws", self.box))
        self.archive(self.shelf)
        for entry, place in ((self.nails, self.box), (self.screws, self.shelf)):
            response = self.client.patch(f"/api/entries/{entry.pk}/", {"parent": str(place.pk)}, format="json")
            self.assertEqual(response.status_code, 400, response.data)

    def test_nothing_goes_into_a_hidden_place(self):
        for hide in (self.archive, self.trash):
            hide(self.box)
            response = self.client.post(f"/api/entries/{self.nails.pk}/move/", {"parent": str(self.box.pk)}, format="json")
            self.assertIn(response.status_code, (400, 409), response.data)
            self.bulk("move", self.nails, parent=str(self.box.pk), status=400)


class InventoryChangeTests(VisibilityTestCase):
    def test_archived_contents_come_along_and_deleted_ones_stay_behind(self):
        self.archive(self.screws)
        deleted = self.make("Deleted", "article", self.box)
        self.trash(deleted)
        self.assertEqual(self.send(self.box, parent=self.rack)["changed"], 2)
        self.assertEqual(self.now(self.screws).inventory, self.workshop)
        deleted = self.now(deleted)
        self.assertEqual((deleted.inventory, deleted.parent), (self.inventory, None))

    def test_a_single_entry(self):
        response = self.client.patch(f"/api/entries/{self.box.pk}/", {"inventory": str(self.workshop.pk), "parent": None}, format="json")
        self.assertEqual(response.status_code, 400)
        self.archive(self.screws)
        response = self.client.patch(f"/api/entries/{self.box.pk}/", {"inventory": str(self.workshop.pk), "parent": None}, format="json")
        self.assertEqual(response.status_code, 400)
        self.trash(self.screws)
        self.patch(self.box, inventory=str(self.workshop.pk), parent=str(self.hall.pk))
        self.assertIsNone(self.now(self.screws).parent)

from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory import entry_events
from inventory.entry_events import (
    entry_batch,
    register_entry_event_handler,
    track_entry_changes,
    track_many,
)
from inventory.history import record, record_many
from inventory.label_codes import generate_label_code
from inventory.models import (
    ArticleCategory,
    Barcode,
    CategoryField,
    EntryHistory,
    EntryPhoto,
    InventoryEntry,
    Label,
    Tag,
)

from .tests_history import HistoryTestCase


class TrackManyTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        self.events = []
        patcher = patch.dict(entry_events._handlers, {"test": self.events.append}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.nails = self.make("Nails", "article", self.box, quantity=3)

    def seen(self, events=None):
        return sorted(
            (event.kind.removeprefix("entry_"), event.entry.name, event.changes)
            for event in (self.events if events is None else events)
        )

    def change_everything(self):
        """The same change of both articles, whoever watches it."""
        category = ArticleCategory.objects.create(inventory=self.inventory, name="Hardware")
        field = CategoryField.objects.create(inventory=self.inventory, label="Size")
        tag = Tag.objects.create(inventory=self.inventory, name="Metal")
        articles = InventoryEntry.objects.filter(type="article")
        articles.update(parent=self.cellar, quantity=9, category=category, description="Zinc")
        for entry in articles:
            entry.tags.add(tag)
            entry.field_values.create(field=field, value="M4")
            entry.pieces.create(serial_number=f"SN-{entry.name}")
            EntryPhoto.objects.bulk_create([EntryPhoto(entry=entry, image="photo.png")])
            entry.attachments.create(link="https://example.org/", name="Manual")
            Barcode.objects.create(entry=entry, kind="ean", value="4006381333931")
            Label.objects.create(entry=entry, code=generate_label_code())

    def test_publishes_the_same_as_one_by_one(self):
        relations = list(entry_events._RELATIONS)
        with track_entry_changes(self.screws, relations), track_entry_changes(self.nails, relations):
            self.change_everything()
        single = self.seen()
        self.events.clear()
        for model in (Tag, ArticleCategory, CategoryField):
            model.objects.all().delete()
        for entry in (self.screws, self.nails):
            for relation in ("pieces", "photos", "attachments", "barcodes"):
                getattr(entry, relation).all().delete()
        Label.objects.all().delete()
        InventoryEntry.objects.filter(type="article").update(parent=self.box, description="")
        InventoryEntry.objects.filter(pk=self.screws.pk).update(quantity=5)
        InventoryEntry.objects.filter(pk=self.nails.pk).update(quantity=3)
        with track_many([self.screws.pk, self.nails.pk], relations):
            self.change_everything()
        many = self.seen()
        self.assertEqual([(kind, name, set(changes)) for kind, name, changes in many],
                         [(kind, name, set(changes)) for kind, name, changes in single])
        self.assertEqual({name for _, _, changes in many for name in changes},
                         {"parent", "quantity", "pieces", "category", "description", *relations})

    def test_only_what_changed(self):
        with track_many([self.screws.pk, self.nails.pk, self.box.pk]):
            InventoryEntry.objects.filter(pk=self.screws.pk).update(parent=self.cellar)
        self.assertEqual(self.seen(), [("moved", "Screws", {
            "parent": ({"id": str(self.box.pk), "name": "Box"}, {"id": str(self.cellar.pk), "name": "Cellar"}),
        })])
        # As it is now, although nobody has read it again.
        self.assertEqual(self.events[0].entry.parent_id, self.cellar.pk)

    def test_inside_of_another_block(self):
        with track_entry_changes(self.screws), track_many([self.screws.pk, self.nails.pk]):
            InventoryEntry.objects.filter(type="article").update(quantity=1)
        self.assertEqual([name for _, name, _ in self.seen()], ["Nails", "Screws"])

    def test_nothing_is_published_after_an_error(self):
        with self.assertRaises(ZeroDivisionError), entry_batch(), track_many([self.screws.pk]):
            InventoryEntry.objects.filter(pk=self.screws.pk).update(quantity=1)
            raise ZeroDivisionError
        self.assertEqual(self.events, [])
        self.assertEqual(InventoryEntry.objects.get(pk=self.screws.pk).quantity, 5)

    def test_a_batch_has_one_id_and_keeps_the_values_of_what_it_deletes(self):
        with entry_batch():
            with track_many([self.nails.pk]):
                InventoryEntry.objects.filter(pk=self.nails.pk).update(quantity=1)
            InventoryEntry.objects.filter(pk=self.box.pk).delete()
            self.assertEqual(self.events, [])
        self.assertEqual({event.kind for event in self.events}, {"entry_quantity_changed", "entry_deleted"})
        self.assertEqual(len(self.events), 4)
        self.assertEqual(len({event.batch for event in self.events}), 1)
        self.assertTrue(self.events[0].batch)
        self.assertEqual({event.entry.pk for event in self.events}, {self.nails.pk, self.screws.pk, self.box.pk})

    def test_without_a_batch(self):
        with track_entry_changes(self.nails):
            InventoryEntry.objects.filter(pk=self.nails.pk).update(quantity=1)
        self.assertIsNone(self.events[0].batch)

    def test_a_handler_for_many_gets_them_at_once(self):
        calls = []
        with patch.dict(entry_events._many_handlers):
            register_entry_event_handler("test", entry_events._handlers["test"], many=calls.append)
            with entry_batch(), track_many([self.screws.pk, self.nails.pk]):
                InventoryEntry.objects.filter(type="article").update(quantity=1)
        self.assertEqual(self.events, [])
        self.assertEqual([len(events) for events in calls], [2])

    def test_the_number_of_queries_does_not_depend_on_the_number_of_entries(self):
        with patch.dict(entry_events._handlers, {"history": record}, clear=True), \
                patch.dict(entry_events._many_handlers, {"history": record_many}, clear=True):
            counts = []
            # The first one loads what is only loaded once.
            for number in (1, 10, 89):
                made = [self.make(f"Nut {number}-{index}", "article", self.box).pk for index in range(number)]
                with CaptureQueriesContext(connection) as queries, entry_batch(), track_many(made, ["tags"]):
                    InventoryEntry.objects.filter(pk__in=made).update(quantity=7)
                counts.append(len(queries))
        self.assertEqual(counts[1], counts[2])
        self.assertLess(counts[1], 20)
        self.assertEqual(EntryHistory.objects.filter(batch__isnull=False).count(), 100)


class BatchInHistoryTests(HistoryTestCase):
    def test_the_history_says_how_many_changed_together(self):
        nails = self.make("Nails", "article", self.box)
        with entry_batch(), track_many([self.screws.pk, nails.pk, self.box.pk]):
            InventoryEntry.objects.filter(pk__in=[self.screws.pk, nails.pk]).update(parent=self.cellar)
            InventoryEntry.objects.filter(pk=self.box.pk).update(name="Crate")
        self.patch(self.screws, name="Bolts")
        rows = self.history()["results"]
        self.assertEqual([(row["kind"], row["together_with"]) for row in rows], [("entry_updated", 0), ("entry_moved", 2)])

    def test_only_those_in_the_same_inventory_count(self):
        """What else moved is not for the members of the other inventory."""
        other = self.make_inventory("Other", self.anna)
        lamp = self.make("Lamp", "article", inventory=other)
        with entry_batch(), track_many([self.screws.pk, lamp.pk]):
            InventoryEntry.objects.filter(pk__in=[self.screws.pk, lamp.pk]).update(quantity=2)
        self.assertEqual(self.history()["results"][0]["together_with"], 0)

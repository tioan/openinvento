from datetime import datetime, timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from account_auth.models import InstanceSettings
from inventory.models import (
    ArticleFieldValue,
    Barcode,
    CategoryField,
    EntryHistory,
    InventoryEntry,
    Label,
    Tag,
)
from modules.reports.duplicates import similar_names
from modules.reports.unused import months_before

from .tests import ReportTestCase


class LabelCodeTests(ReportTestCase):
    def test_what_has_no_label_code(self):
        labelled = self.create("shelf", "Labelled", parent=self.area)
        Label.objects.create(entry=labelled, code="ABCD1234")
        self.create("shelf", "Shelf", parent=self.area)
        missing = {entry["name"]: entry["missing"] for entry in self.report("incomplete")}
        self.assertEqual(missing, {"Workshop": ["label_code"], "Shelf": ["label_code"]})


class ExpiringTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.field = self.date_field("Best before")

    def date_field(self, label, **data):
        return CategoryField.objects.create(inventory=self.inventory, label=label, key=label.lower().replace(" ", "_"), field_type="date", **data)

    def set(self, entry, days, field=None, notify=True):
        day = (timezone.localdate() + timedelta(days=days)).isoformat()
        ArticleFieldValue.objects.create(entry=entry, field=field or self.field, value=day, notify_on_date=notify)

    def test_the_next_30_days_by_date(self):
        for name, days in (("Milk", 30), ("Cheese", 0), ("Honey", 31), ("Bread", -1), ("Butter", 5)):
            self.set(self.create("article", name), days)
        box = self.create("box", "First aid", parent=self.area)
        self.set(box, 7)
        found = self.report("expiring")
        self.assertEqual([entry["name"] for entry in found], ["Cheese", "Butter", "First aid", "Milk"])
        self.assertEqual(found[2]["date"], (timezone.localdate() + timedelta(days=7)).isoformat())
        self.assertEqual((found[2]["field"], found[2]["location"]), ({"key": "best_before", "label": "Best before"}, ["Workshop"]))

    def test_only_with_a_reminder_and_a_field_the_entry_shows(self):
        self.set(self.create("article", "Quiet"), 3, notify=False)
        of_electronics = self.date_field("Calibration", category=self.category)
        self.set(self.create("article", "Meter", category=self.category), 3, of_electronics)
        # It was in the category once. Nobody gets a reminder for it either.
        self.set(self.create("article", "Scale"), 3, of_electronics)
        self.set(self.create("article", "Elsewhere", inventory=self.other_inventory), 3)
        self.assertEqual([entry["name"] for entry in self.report("expiring")], ["Meter"])

    def test_an_entry_with_two_dates_is_there_twice(self):
        car = self.create("article", "Car")
        self.set(car, 9)
        self.set(car, 2, self.date_field("Inspection"))
        self.assertEqual([entry["field"]["label"] for entry in self.report("expiring")], ["Inspection", "Best before"])


class DuplicateTests(ReportTestCase):
    def groups(self):
        return [(group["reason"], group["code"], [entry["name"] for entry in group["entries"]]) for group in self.report("duplicates")]

    def test_the_same_barcode_and_similar_names(self):
        for name, code in (("Milk", "4006381333931"), ("Whole milk", "4006381333931"), ("Bread", "96385074")):
            Barcode.objects.create(entry=self.create("article", name), kind="ean13", value=code)
        elsewhere = self.create("article", "Milk", inventory=self.other_inventory)
        Barcode.objects.create(entry=elsewhere, kind="ean13", value="96385074")
        self.create("article", "Cordless drill")
        self.create("article", "drill, cordless")
        self.create("box", "Cordless drill", parent=self.area)
        self.assertEqual(self.groups(), [
            ("barcode", "4006381333931", ["Milk", "Whole milk"]), ("name", None, ["Cordless drill", "drill, cordless"]),
        ])

    def test_only_within_a_category(self):
        self.create("article", "Cordless drill", category=self.category)
        self.create("article", "Cordless drill")
        self.assertEqual(self.groups(), [])

    def test_the_same_code_and_name_is_one_group(self):
        for _ in range(2):
            Barcode.objects.create(entry=self.create("article", "Milk"), kind="ean13", value="4006381333931")
        self.assertEqual([reason for reason, _, _ in self.groups()], ["barcode"])

    def test_which_names_are_similar(self):
        def similar(first, second):
            return bool(similar_names([(1, None, first), (2, None, second)]))

        for pair in (
            ("Müller Säge", "muller sage"), ("Ewon Cosy 131", "Ewon Cosy 131 OVP"), ("Thinkpad Pro Dock", "ThinkPad Pro-Dock"),
            ("Kabel 1,5 m", "Kabel 1.5 m"), ("SFP to SFP Konverter", "SFP to SFP Konverter"), ("A 4", "a4"), ("Акумулятор", "акумулятор"),
        ):
            with self.subTest(pair):
                self.assertTrue(similar(*pair))
        for pair in (
            ("Schraube M4", "Schraube M5"), ("Kabel 2 m", "Kabel 3 m"), ("Adapter Typ A", "Adapter Typ B"), ("Handschuhe L", "Handschuhe XL"),
            ("RevPi DI", "RevPi DO"), ("Sphero Mini blau", "Sphero Mini grau"), ("Set groß", "Set klein"), ("Raspberry Pi 4", "Raspberry Pi 5"),
            ("...", "---"),
        ):
            with self.subTest(pair):
                self.assertFalse(similar(*pair))


class UnusedTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()

    def ago(self, days):
        return self.now - timedelta(days=days)

    def old(self, name, created=800, updated=800, **data):
        entry = self.create("article", name, **data)
        InventoryEntry.objects.filter(pk=entry.pk).update(created_at=self.ago(created), updated_at=self.ago(updated))
        return entry

    def happened(self, entry, days, kind="entry_updated", inventory=None, **changes):
        row = EntryHistory.objects.create(
            inventory=inventory or self.inventory, entry_uuid=entry.pk, entry_name=entry.name, entry_type=entry.type,
            kind=kind, changes=changes, source="app",
        )
        EntryHistory.objects.filter(pk=row.pk).update(created_at=self.ago(days))

    def unused(self, months=12):
        return [entry["name"] for entry in self.report("unused", months=months)]

    def test_the_longest_unused_first(self):
        self.old("Fax")
        self.old("Modem", updated=500)
        self.old("Lamp", updated=100)
        self.create("article", "New")
        found = self.report("unused", months=12)
        self.assertEqual([entry["name"] for entry in found], ["Fax", "Modem"])
        self.assertEqual(datetime.fromisoformat(found[1]["last_used"]), self.ago(500))
        self.assertEqual([self.unused(months) for months in (3, 6, 24)], [["Fax", "Modem", "Lamp"], ["Fax", "Modem"], ["Fax"]])

    def test_only_these_periods(self):
        for months in ("", "1", "x", "-12", "120"):
            with self.subTest(months):
                self.assertEqual(self.get("unused", months=months).json()["code"], "invalid_parameter")

    def test_only_articles_of_the_inventory(self):
        self.old("Elsewhere", inventory=self.other_inventory)
        InventoryEntry.objects.filter(pk=self.area.pk).update(created_at=self.ago(800), updated_at=self.ago(800))
        self.assertEqual(self.unused(), [])

    def test_a_change_that_only_the_history_knows(self):
        # Taking pieces doesn't touch updated_at everywhere.
        self.happened(self.old("Nails"), 20, "entry_quantity_changed", quantity=[5, 4])
        self.happened(self.old("Screws"), 400, "entry_moved", location=[None, None])
        self.assertEqual(self.unused(), ["Screws"])

    def test_tagging_what_was_found_does_not_empty_the_list(self):
        fax, modem = self.old("Fax"), self.old("Modem", updated=500)
        self.happened(modem, 500, name=["Modm", "Modem"])
        lamp = self.old("Lamp", updated=2)
        self.happened(lamp, 2, tags=[[], ["Old"]], name=["Lam", "Lamp"])
        tag = Tag.objects.create(inventory=self.inventory, name="Sell")
        response = self.client.post(
            "/api/entries/bulk/tags/", {"entries": [str(fax.pk), str(modem.pk)], "add": [str(tag.pk)]}, format="json",
        )
        self.assertEqual(response.json()["changed"], 2)
        found = self.report("unused", months=12)
        self.assertEqual([entry["name"] for entry in found], ["Fax", "Modem"])
        self.assertEqual(datetime.fromisoformat(found[1]["last_used"]), self.ago(500))

    def test_without_the_history(self):
        InstanceSettings.objects.update(entry_history="off")
        fax = self.old("Fax", updated=30)
        # From the time when the history was on. The change since then is only in updated_at.
        self.happened(fax, 600, tags=[[], ["Old"]])
        self.old("Modem")
        self.assertEqual(self.unused(), ["Modem"])

    def test_a_loan_is_a_use(self):
        self.enable_modules(["reports", "loans"])
        from modules.loans.models import Loan

        def lend(name, lent, returned):
            entry = self.old(name)
            Loan.objects.create(
                entry=entry, lent_at=self.ago(lent), returned_at=None if returned is None else self.ago(returned),
            )

        lend("Long out", 700, None)
        lend("Just back", 700, 10)
        lend("Long back", 700, 500)
        self.assertEqual(self.unused(), ["Long back"])
        self.assertEqual(datetime.fromisoformat(self.report("unused", months=12)[0]["last_used"]), self.ago(500))
        # Nobody asks a module that is off.
        self.enable_modules(["reports"])
        self.assertEqual(self.unused(), ["Just back", "Long back", "Long out"])

    def test_months_of_different_length(self):
        for day, months, expected in (((2028, 5, 31), 3, (2028, 2, 29)), ((2027, 1, 15), 3, (2026, 10, 15)), ((2027, 12, 1), 12, (2026, 12, 1))):
            with self.subTest(day):
                self.assertEqual(months_before(datetime(*day), months), datetime(*expected))

    def test_the_number_of_queries_is_fixed(self):
        self.enable_modules(["reports", "loans"])
        tag = Tag.objects.create(inventory=self.inventory, name="Old")
        field = CategoryField.objects.create(inventory=self.inventory, label="Until", key="until", field_type="date")
        counts = []
        for name in ("Drill", "Clamp", "Lathe", "Anvil"):
            for _ in range(5):
                entry = self.old(name, parent=self.area)
                entry.tags.add(tag)
                self.happened(entry, 700, tags=[[], ["Old"]])
                ArticleFieldValue.objects.create(entry=entry, field=field, value=timezone.localdate().isoformat(), notify_on_date=True)
            with CaptureQueriesContext(connection) as queries:
                sizes = [len(self.report(report, months=12)) for report in ("unused", "duplicates", "expiring", "incomplete")]
            counts.append(len(queries))
        self.assertEqual(sizes, [20, 4, 20, 21])
        self.assertEqual(len(set(counts)), 1, counts)

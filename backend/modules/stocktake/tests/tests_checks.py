from datetime import date, datetime, timedelta
from unittest.mock import patch

from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import InstanceSettings, ModuleSetting, Notification
from inventory.models import InventoryEntry
from modules.daily_jobs import get_module_daily_jobs

from ..models import Line, Stocktake
from ..reminders import _months_later, send_reminders
from .tests_stocktake import StocktakeTestCase


class ChecksTestCase(StocktakeTestCase):
    def check(self, place=None, *found, days_ago=0, finish=True):
        """A stocktake that finds these entries, as many days ago."""
        self.start(place, anyway=True)
        if found:
            self.found(*found, how="hand")
        if finish:
            self.act("finish")
        at = timezone.now() - timedelta(days=days_ago)
        stocktakes = Stocktake.objects.filter(pk=self.stocktake)
        stocktakes.update(started_at=at, finished_at=at if finish else None)
        Line.objects.filter(stocktake=self.stocktake, found_at__isnull=False).update(found_at=at)
        return stocktakes.get()


class EntryCardTests(ChecksTestCase):
    def card(self, entry, user=None, status=200, client=None):
        if client is None:
            client = APIClient()
            client.force_authenticate(user or self.anna)
        response = client.get(f"/api/stocktake/entries/{entry.pk}/")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def names(self, card):
        checked, missing, running = (card[name] for name in ("checked", "missing", "running"))
        return (checked and checked["stocktake"]["name"], missing and missing["stocktake"]["name"], running and running["name"])

    def test_an_article(self):
        self.assertEqual(self.card(self.screw), {"checked": None, "missing": None, "running": None, "can_start": True})
        self.check(self.shelf, self.screw, days_ago=3)
        card = self.card(self.screw)
        self.assertEqual((card["checked"]["by"]["name"], card["checked"]["how"]), ("anna", "hand"))
        self.assertEqual(self.names(card), ("Shelf", None, None))
        self.check(self.basement, days_ago=2)
        card = self.card(self.screw)
        self.assertEqual((self.names(card), card["missing"]["lost"]), (("Shelf", "Basement", None), False))
        # A running one counts as soon as it is found there.
        self.check(None, finish=False)
        self.assertEqual(self.names(self.card(self.screw)), ("Shelf", "Basement", None))
        self.found(self.screw)
        self.assertEqual(self.names(self.card(self.screw)), ("Workshop", None, None))

    def test_a_place(self):
        self.assertEqual(self.names(self.card(self.basement)), (None, None, None))
        self.check(self.basement, days_ago=5)
        self.check(self.attic, days_ago=1)
        self.assertEqual(self.names(self.card(self.basement)), ("Basement", None, None))
        self.assertEqual(self.names(self.card(self.shelf)), ("Basement", None, None))
        self.check(self.shelf, finish=False)
        # The basement isn't checked by checking its shelf.
        self.assertEqual(self.names(self.card(self.basement)), ("Basement", None, None))
        self.assertEqual(self.names(self.card(self.shelf)), ("Basement", None, "Shelf"))

    def test_a_place_whose_parts_were_checked_one_by_one(self):
        other = self.entry("Other shelf", "shelf", self.basement)
        self.entry("Empty shelf", "shelf", self.basement)
        self.entry("Rope", parent=other)
        self.check(self.shelf, days_ago=2)
        self.assertIsNone(self.card(self.basement)["checked"])
        self.check(other, days_ago=4)
        self.assertEqual(self.names(self.card(self.basement)), ("Other shelf", None, None))
        # Now something lies next to the shelves.
        self.entry("Broom", parent=self.basement)
        self.assertIsNone(self.card(self.basement)["checked"])

    def test_a_box(self):
        self.check(self.shelf, days_ago=2)
        self.assertEqual(self.names(self.card(self.box)), (None, "Shelf", None))
        self.check(self.box, days_ago=1)
        self.assertEqual(self.names(self.card(self.box)), ("Box", None, None))

    def test_who_sees_it(self):
        self.check(self.shelf, self.drill)
        self.card(self.drill, user=self.stranger, status=404)
        self.assertIsNotNone(self.card(self.drill, client=self.key("read"))["checked"])
        # The members there don't learn about the stocktakes here.
        InventoryEntry.objects.filter(pk=self.drill.pk).update(inventory=self.other_inventory, parent=None)
        self.assertIsNone(self.card(self.drill, user=self.stranger)["checked"])


class SearchTests(ChecksTestCase):
    def find(self, value, user=None):
        client = APIClient()
        client.force_authenticate(user or self.anna)
        response = client.get("/api/search/", {"inventory": "all", "stocktake": value})
        self.assertEqual(response.status_code, 200, response.content)
        return sorted(entry["name"] for entry in response.json())

    def test_what_was_not_checked(self):
        self.entry("Used up", parent=self.shelf, quantity=0)
        checkable = ["Box", "Drill", "Inner box", "Lamp", "Loose", "Screw"]
        self.assertEqual(self.find("never"), checkable)
        self.check(self.shelf, self.drill, days_ago=400)
        self.check(self.shelf, self.screw, days_ago=100)
        self.check(self.inner, days_ago=1)
        self.assertEqual(self.find("never"), ["Box", "Lamp", "Loose"])
        self.assertEqual(self.find("year_1"), ["Box", "Drill", "Lamp", "Loose"])
        self.assertEqual(self.find("months_6"), ["Box", "Drill", "Lamp", "Loose"])
        self.assertEqual(self.find("months_3"), ["Box", "Drill", "Lamp", "Loose", "Screw"])

    def test_what_was_missing_at_last(self):
        self.assertEqual(self.find("missing"), [])
        self.check(self.shelf, self.drill, days_ago=2)
        self.assertEqual(self.find("missing"), ["Box", "Inner box", "Screw"])
        self.check(self.box, self.screw, days_ago=1)
        self.assertEqual(self.find("missing"), ["Box", "Inner box"])

    def test_strangers(self):
        self.assertEqual(self.find("never", user=self.stranger), [])


class ReminderTests(ChecksTestCase):
    def setUp(self):
        super().setUp()
        InventoryEntry.objects.update(created_at=timezone.now() - timedelta(days=100))
        self.entry("Empty area", "area")
        InventoryEntry.objects.filter(name="Empty area").update(created_at=timezone.now() - timedelta(days=100))

    def remind(self, interval=None, user=None):
        if interval:
            ModuleSetting.objects.update_or_create(
                module="stocktake", inventory=self.inventory, key="interval", defaults={"value": interval},
            )
        send_reminders()
        notes = Notification.objects.filter(user=user or self.anna)
        return sorted((note.title, note.message) for note in notes)

    def test_off_at_first(self):
        self.assertEqual(self.remind(), [])
        self.assertEqual(self.remind("6"), [])

    def test_each_area_that_is_due(self):
        self.check(self.attic, days_ago=95)
        self.check(self.basement, days_ago=20)
        day = (timezone.now() - timedelta(days=95)).date().isoformat()
        self.assertEqual(self.remind("3"), [("Stocktake due: Attic", f"Workshop: last checked on {day}")])
        note = Notification.objects.get(user=self.ben)
        self.assertEqual((note.kind, note.link, note.metadata["inventory_name"]), ("stocktake_due", f"/app/areas/{self.attic.pk}", "Workshop"))
        self.assertFalse(Notification.objects.filter(user=self.stranger).exists())
        # Once, also if it was read.
        Notification.objects.update(read=True)
        self.remind()
        self.assertEqual(Notification.objects.filter(user=self.anna, read=True).count(), 1)
        self.assertEqual([title for title, _ in self.remind("1")], ["Stocktake due: Attic"])
        self.assertEqual(self.remind("off"), [])

    def test_never_checked(self):
        self.assertEqual(self.remind("3"), [
            ("Stocktake due: Attic", "Workshop: not checked yet"), ("Stocktake due: Basement", "Workshop: not checked yet"),
        ])
        # Somebody is at it, then it is done.
        self.start(self.attic)
        self.assertEqual([title for title, _ in self.remind()], ["Stocktake due: Basement"])
        self.act("finish")
        self.check()
        self.assertEqual(self.remind(), [])

    def test_not_while_the_module_is_disabled(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.assertEqual(self.remind("3"), [])

    def test_it_is_a_daily_job(self):
        self.assertIn(send_reminders, [job.job for job in get_module_daily_jobs()])

    def test_months(self):
        for day, months, expected in (
            (date(2026, 1, 31), 1, date(2026, 2, 28)), (date(2026, 12, 24), 1, date(2027, 1, 24)),
            (date(2028, 2, 29), 12, date(2029, 2, 28)), (date(2026, 6, 30), 6, date(2026, 12, 30)),
        ):
            self.assertEqual(_months_later(day, months), expected)

    def test_the_day_it_is_due(self):
        self.check(None, days_ago=0)
        Stocktake.objects.update(finished_at=datetime(2026, 1, 31, 12, tzinfo=timezone.get_current_timezone()))
        for today, due in ((datetime(2026, 2, 27, 12), 0), (datetime(2026, 2, 28, 12), 2)):
            with patch("django.utils.timezone.now", return_value=today.replace(tzinfo=timezone.get_current_timezone())):
                self.assertEqual(len(self.remind("1")), due)

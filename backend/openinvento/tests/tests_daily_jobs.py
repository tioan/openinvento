"""Tests that describe what the daily jobs do today: low stock, date reminders, the update check and their schedule."""

import io
import os
from contextlib import redirect_stdout
from datetime import UTC, datetime, time, timedelta
from unittest.mock import Mock, patch

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from account_auth.models import CustomUser, Notification
from inventory.jobs.date_field_sync import sync_date_field_notifications
from inventory.jobs.low_stock_sync import sync_low_stock_notifications
from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    Inventory,
    InventoryEntry,
)
from modules.daily_jobs import ModuleJob
from openinvento.daily_scheduler import DailyScheduler
from openinvento.instance_notifications import (
    create_update_notifications,
    get_current_version,
)
from openinvento.jobs.update_check import check_for_updates
from test_support import CREDENTIAL

RELEASE = {
    "tag_name": "v9.1.0",
    "name": "Release 9.1",
    "body": "Changes",
    "published_at": "2026-12-01T10:00:00Z",
    "html_url": "https://github.com/openinvento/openinvento/releases/tag/v9.1.0",
}


class InventoryJobTestCase(TestCase):
    """A member of one inventory, an outsider and an instance administrator without a membership."""

    def setUp(self):
        self.member = CustomUser.objects.create_user(username="member", password=CREDENTIAL)
        self.outsider = CustomUser.objects.create_user(username="outsider", password=CREDENTIAL)
        self.admin = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")
        self.inventory.users.add(self.member)

    def create_article(self, name="Screws", **kwargs):
        return InventoryEntry.objects.create(inventory=self.inventory, type="article", name=name, **kwargs)

    def recipients(self, kind):
        return set(Notification.objects.filter(kind=kind).values_list("user__username", flat=True))


class LowStockJobTests(InventoryJobTestCase):
    def setUp(self):
        super().setUp()
        self.minimum_field = CategoryField.objects.get(inventory=self.inventory, category=None, key="minimum_quantity")

    def create_tracked_article(self, quantity, minimum, stock_tracking=True):
        article = self.create_article(quantity=quantity, stock_tracking=stock_tracking)
        ArticleFieldValue.objects.create(entry=article, field=self.minimum_field, value=minimum)
        return article

    def test_members_and_instance_admins_are_notified(self):
        self.create_tracked_article(quantity=1, minimum=2)

        sync_low_stock_notifications()

        self.assertEqual(self.recipients("low_stock"), {"member", "admin"})

    def test_the_notification_names_the_article_and_both_quantities(self):
        article = self.create_tracked_article(quantity=1, minimum=2)

        sync_low_stock_notifications()

        notification = Notification.objects.get(user=self.member)
        self.assertEqual(notification.title, "Low stock: Screws")
        self.assertEqual(notification.message, "Home: 1 left (minimum 2)")
        self.assertEqual(notification.link, f"/app/articles/{article.uuid}")
        self.assertEqual(notification.metadata, {
            "article_name": "Screws",
            "inventory_name": "Home",
            "inventory_uuid": str(self.inventory.uuid),
            "quantity": 1,
            "minimum_quantity": 2,
        })

    def test_the_minimum_itself_counts_as_low(self):
        self.create_tracked_article(quantity=2, minimum=2)

        sync_low_stock_notifications()

        self.assertTrue(Notification.objects.filter(user=self.member).exists())

    def test_enough_stock_no_tracking_and_no_number_as_minimum_give_no_notification(self):
        self.create_tracked_article(quantity=3, minimum=2)
        self.create_tracked_article(quantity=1, minimum=2, stock_tracking=False)
        self.create_tracked_article(quantity=1, minimum="2")
        self.create_article(quantity=0, stock_tracking=True)

        sync_low_stock_notifications()

        self.assertFalse(Notification.objects.exists())

    def test_the_next_run_updates_the_notification_and_keeps_it_read(self):
        article = self.create_tracked_article(quantity=2, minimum=2)
        sync_low_stock_notifications()
        Notification.objects.filter(user=self.member).update(read=True)
        article.quantity = 1
        article.save()

        sync_low_stock_notifications()

        notification = Notification.objects.get(user=self.member)
        self.assertEqual(notification.message, "Home: 1 left (minimum 2)")
        self.assertTrue(notification.read)

    def test_the_notification_goes_away_after_restocking(self):
        article = self.create_tracked_article(quantity=1, minimum=2)
        other_kind = Notification.objects.create(user=self.member, kind="date_reminder", title="Other", source_key="other")
        sync_low_stock_notifications()
        article.quantity = 5
        article.save()

        sync_low_stock_notifications()

        self.assertEqual(list(Notification.objects.all()), [other_kind])

    def test_only_the_restocked_article_loses_its_notification(self):
        restocked = self.create_tracked_article(quantity=1, minimum=2)
        still_low = self.create_tracked_article(quantity=0, minimum=2)
        sync_low_stock_notifications()
        restocked.quantity = 5
        restocked.save()

        sync_low_stock_notifications()

        notification = Notification.objects.get(user=self.member)
        self.assertEqual(notification.source_key, f"low-stock:article:{still_low.uuid}")

    def test_the_notification_goes_away_for_a_removed_member(self):
        self.create_tracked_article(quantity=1, minimum=2)
        sync_low_stock_notifications()
        self.inventory.users.remove(self.member)

        sync_low_stock_notifications()

        self.assertEqual(self.recipients("low_stock"), {"admin"})


class DateReminderJobTests(InventoryJobTestCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.date_field = CategoryField.objects.get(inventory=self.inventory, category=None, key="purchase_date")

    def set_date(self, article, date, field=None):
        return ArticleFieldValue.objects.create(
            entry=article, field=field or self.date_field, value=date.isoformat(), notify_on_date=True
        )

    def test_members_and_instance_admins_are_reminded(self):
        self.set_date(self.create_article("Milk"), self.today)

        sync_date_field_notifications()

        self.assertEqual(self.recipients("date_reminder"), {"member", "admin"})
        self.assertEqual(Notification.objects.get(user=self.member).message, f"Home: Milk - {self.today.isoformat()}")

    def test_a_date_that_was_missed_gives_no_reminder_later(self):
        self.set_date(self.create_article("Milk"), self.today - timedelta(days=1))

        sync_date_field_notifications()

        self.assertFalse(Notification.objects.exists())

    def test_a_field_of_another_category_is_ignored(self):
        food = ArticleCategory.objects.get(inventory=self.inventory, name="food")
        books = ArticleCategory.objects.get(inventory=self.inventory, name="books")
        expiration_date = CategoryField.objects.get(category=food, key="expiration_date")
        self.set_date(self.create_article("Milk", category=food), self.today, expiration_date)
        self.set_date(self.create_article("Novel", category=books), self.today, expiration_date)

        sync_date_field_notifications()

        names = [item.metadata["article_name"] for item in Notification.objects.filter(user=self.member)]
        self.assertEqual(names, ["Milk"])

    def test_the_reminder_stays_after_the_date_changed(self):
        value = self.set_date(self.create_article("Milk"), self.today)
        sync_date_field_notifications()
        value.value = (self.today + timedelta(days=30)).isoformat()
        value.save()

        sync_date_field_notifications()

        self.assertEqual(Notification.objects.filter(user=self.member).count(), 1)


class UpdateCheckTests(TestCase):
    """The GitHub API is mocked, so no test opens a connection."""

    def setUp(self):
        self.admin = CustomUser.objects.create_superuser(username="admin", password=CREDENTIAL)
        CustomUser.objects.create_user(username="member", password=CREDENTIAL)

    def run_check(self, releases, current_version="9.0.0"):
        response = Mock()
        response.json.return_value = releases
        # The version fetcher prints what it found.
        with (
            patch.dict(os.environ, {"APP_VERSION": current_version}),
            patch("openinvento.version_fetching.requests.get", return_value=response) as get,
            redirect_stdout(io.StringIO()),
        ):
            check_for_updates()
        get.assert_called_once()

    def test_only_instance_admins_hear_about_a_new_release(self):
        self.run_check([RELEASE])

        notification = Notification.objects.get()
        self.assertEqual(notification.user, self.admin)
        self.assertEqual(notification.kind, "update_available")
        self.assertEqual(notification.title, "OpenInvento update available: Release 9.1")
        self.assertEqual(notification.message, "OpenInvento v9.1.0 is available.")
        self.assertEqual(notification.link, "/app/settings?tab=admin")
        self.assertEqual(notification.metadata, {
            "current_version": "9.0.0",
            "latest_version": "v9.1.0",
            "published_at": RELEASE["published_at"],
            "release_url": RELEASE["html_url"],
        })

    def test_each_release_is_announced_once_and_stays_read(self):
        self.run_check([RELEASE])
        Notification.objects.update(read=True)

        self.run_check([RELEASE])

        self.assertTrue(Notification.objects.get().read)

    def test_a_later_release_is_announced_next_to_the_earlier_one(self):
        self.run_check([RELEASE])
        self.run_check([RELEASE | {"tag_name": "v9.2.0"}, RELEASE])

        source_keys = set(Notification.objects.values_list("source_key", flat=True))
        self.assertEqual(source_keys, {"openinvento-release:v9.1.0", "openinvento-release:v9.2.0"})

    def test_a_release_without_a_name_is_announced_with_its_tag(self):
        self.run_check([RELEASE | {"name": None}])

        self.assertEqual(Notification.objects.get().title, "OpenInvento update available: v9.1.0")

    def test_the_running_version_gives_no_notification_with_or_without_v(self):
        for current_version in ("9.1.0", "v9.1.0"):
            with self.subTest(current_version=current_version):
                self.run_check([RELEASE], current_version)
                self.assertFalse(Notification.objects.exists())

    def test_any_other_version_counts_as_newer_even_an_older_one(self):
        self.run_check([RELEASE], current_version="9.2.0")

        self.assertEqual(Notification.objects.get().message, "OpenInvento v9.1.0 is available.")

    def test_no_release_gives_no_notification(self):
        self.run_check([])

        self.assertFalse(Notification.objects.exists())

    def test_an_unreachable_github_is_logged_and_does_not_stop_the_job(self):
        with (
            patch("openinvento.version_fetching.requests.get", side_effect=requests.ConnectionError("offline")),
            self.assertLogs("openinvento.instance_notifications", "ERROR") as logs,
        ):
            self.assertEqual(create_update_notifications(), [])

        self.assertIn("Could not check for OpenInvento updates", logs.output[0])
        self.assertFalse(Notification.objects.exists())

    def test_the_version_comes_from_the_environment_first(self):
        with patch.dict(os.environ, {"APP_VERSION": " 9.0.0\n"}):
            self.assertEqual(get_current_version(), "9.0.0")


class StopScheduler(Exception):
    """Ends the endless loop of the scheduler in a test."""


class DailySchedulerCommandTests(SimpleTestCase):
    def registered_jobs(self, module_jobs=(), **environment):
        """Run the command without its endless loop and return the registered jobs as {name: time}."""
        names = ("DATE_FIELD_NOTIFICATION_TIME", "LOW_STOCK_NOTIFICATION_TIME", "UPDATE_CHECK_TIME", "ENABLE_UPDATE_CHECKER")
        clean_environment = {key: value for key, value in os.environ.items() if key not in names}
        with (
            patch.dict(os.environ, clean_environment | environment, clear=True),
            patch.object(DailyScheduler, "run_forever", autospec=True) as run_forever,
            # Modules add jobs of their own, and those that run every few seconds would start threads.
            patch("openinvento.management.commands.run_daily_scheduler.get_module_daily_jobs", return_value=module_jobs),
            patch("openinvento.management.commands.run_daily_scheduler.get_module_interval_jobs", return_value=()),
        ):
            call_command("run_daily_scheduler", stdout=io.StringIO())
        scheduler = run_forever.call_args.args[0]
        return {job["name"]: job["run_at"] for job in scheduler.jobs}

    def test_all_jobs_of_core_run_at_midnight_by_default(self):
        self.assertEqual(self.registered_jobs(), {
            "date field notifications": time(0, 0),
            "low stock notifications": time(0, 0),
            "delete old entry history": time(0, 0),
            "empty the trash": time(0, 0),
            "OpenInvento update check": time(0, 0),
        })

    def test_each_job_has_its_own_time(self):
        jobs = self.registered_jobs(
            DATE_FIELD_NOTIFICATION_TIME="07:30", LOW_STOCK_NOTIFICATION_TIME="18:00", UPDATE_CHECK_TIME="03:15"
        )

        self.assertEqual(jobs, {
            "date field notifications": time(7, 30),
            "low stock notifications": time(18, 0),
            # Without a setting: it is about old data, so the time doesn't matter.
            "delete old entry history": time(0, 0),
            "empty the trash": time(0, 0),
            "OpenInvento update check": time(3, 15),
        })

    def test_jobs_of_modules_come_with_their_own_time(self):
        jobs = self.registered_jobs(module_jobs=(ModuleJob("example: reminders", Mock(), time(6, 0)),))

        self.assertEqual(jobs["example: reminders"], time(6, 0))
        self.assertIn("low stock notifications", jobs)

    def test_the_update_check_can_be_switched_off(self):
        self.assertNotIn("OpenInvento update check", self.registered_jobs(ENABLE_UPDATE_CHECKER="false"))

    def test_an_invalid_time_names_the_variable(self):
        with self.assertRaisesMessage(CommandError, "LOW_STOCK_NOTIFICATION_TIME must use 24-hour HH:MM format."):
            self.registered_jobs(LOW_STOCK_NOTIFICATION_TIME="6 pm")


class DailySchedulerLoopTests(SimpleTestCase):
    @timezone.override("UTC")
    def test_a_failing_job_does_not_stop_the_others(self):
        runs = []
        scheduler = DailyScheduler()
        scheduler.register_daily_job("broken", Mock(side_effect=RuntimeError("broken")), time(9, 0))
        scheduler.register_daily_job("working", lambda: runs.append("run"), time(9, 0))

        with self.assertLogs("openinvento.daily_scheduler", "ERROR") as logs:
            scheduler._run_due_jobs(datetime(2026, 10, 20, 9, 0, tzinfo=UTC))

        self.assertEqual(runs, ["run"])
        self.assertIn("Daily job failed: broken", logs.output[0])

    @timezone.override("UTC")
    def test_the_loop_runs_due_jobs_and_sleeps_until_the_next_one(self):
        runs = []
        scheduler = DailyScheduler()
        scheduler.register_daily_job("early", lambda: runs.append("early"), time(9, 0))
        scheduler.register_daily_job("late", lambda: runs.append("late"), time(13, 0))

        with (
            patch("openinvento.daily_scheduler.timezone.localtime", return_value=datetime(2026, 10, 20, 12, 0, tzinfo=UTC)),
            patch("openinvento.daily_scheduler.time.sleep", side_effect=StopScheduler) as sleep,
            self.assertRaises(StopScheduler),
        ):
            scheduler.run_forever()

        self.assertEqual(runs, ["early"])
        sleep.assert_called_once_with(3600)

    def test_without_jobs_the_loop_wakes_up_every_hour(self):
        self.assertEqual(DailyScheduler()._seconds_until_next_job(datetime(2026, 10, 20, 12, 0, tzinfo=UTC)), 3600)

import io
from datetime import timedelta
from io import StringIO
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from PIL import Image

from account_auth.models import InstanceSettings
from inventory.models import InventoryEntry

from .drivers import OeplBusyError, OeplError, OeplNotRegisteredError, OeplTagStatus
from .models import EpaperAccessPoint, EpaperDisplay
from .signals import remember_previous_parent
from .sync import (
    FAILED,
    PUSHED,
    SKIPPED,
    UNCHANGED,
    backoff_seconds,
    due_displays,
    mark_all_stale,
    refresh_display,
    run_once,
)
from .tests_models import DisplayTestCase

NOW = timezone.now()


class FakeDriver:
    def __init__(self, error=None, status=None):
        self.pushed = []
        self.error = error
        self.status = status or OeplTagStatus(
            "0000AABBCCDDEEFF", 0, 0, 0, 0, 0, 2950, 5, -60, {}
        )
        self.status_error = None
        self.on_push = None

    def push_image(self, mac, image_bytes, **options):
        if self.on_push:
            self.on_push()
        if self.error:
            raise self.error
        self.pushed.append((mac, image_bytes, options))

    def get_status(self, mac):
        if self.status_error:
            raise self.status_error
        return self.status


def fresh(display):
    return EpaperDisplay.objects.get(pk=display.pk)


class BackoffTests(DisplayTestCase):
    def test_doubles_up_to_an_hour(self):
        self.assertEqual(
            [backoff_seconds(n) for n in (1, 2, 3, 4, 7, 20)],
            [60, 120, 240, 480, 3600, 3600],
        )


class MarkingTests(DisplayTestCase):
    def setUp(self):
        super().setUp()
        self.display_box = self.display()
        self.display_shelf = self.display(entry=self.shelf, mac="112233445566")
        EpaperDisplay.objects.update(needs_refresh=False)

    def stale(self):
        return set(
            EpaperDisplay.objects.filter(needs_refresh=True).values_list(
                "pk", flat=True
            )
        )

    def test_changing_an_entry_marks_its_displays_and_its_parents(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.box.description = "Now with a lid"
            self.box.save()
        self.assertEqual(self.stale(), {self.display_box.pk, self.display_shelf.pk})

    def test_changing_a_child_marks_the_displays_of_its_parent(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.article("Screws")
        self.assertEqual(self.stale(), {self.display_box.pk})

    def test_deleting_a_child_marks_the_displays_of_its_parent(self):
        screws = self.article("Screws")
        EpaperDisplay.objects.update(needs_refresh=False)
        with self.captureOnCommitCallbacks(execute=True):
            screws.delete()
        self.assertEqual(self.stale(), {self.display_box.pk})

    def test_unrelated_entries_leave_displays_alone(self):
        with self.captureOnCommitCallbacks(execute=True):
            InventoryEntry.objects.create(
                name="Other", inventory=self.inventory, type="area"
            )
        self.assertEqual(self.stale(), set())

    def test_nothing_is_marked_when_the_transaction_does_not_commit(self):
        with self.captureOnCommitCallbacks(execute=False):
            self.box.description = "Never committed"
            self.box.save()
        self.assertEqual(self.stale(), set())

    def test_moving_an_entry_marks_the_displays_of_the_parent_it_left(self):
        screws = self.article("Screws")
        other_box = InventoryEntry.objects.create(
            name="B03", parent=self.shelf, inventory=self.inventory, type="box"
        )
        other_display = self.display(entry=other_box, mac="665544332211")
        EpaperDisplay.objects.update(needs_refresh=False)
        screws.parent = other_box
        with self.captureOnCommitCallbacks(execute=True):
            screws.save()
        self.assertEqual(self.stale(), {self.display_box.pk, other_display.pk})

    def test_saving_without_moving_does_not_mark_other_parents(self):
        screws = self.article("Screws")
        other_box = InventoryEntry.objects.create(
            name="B03", parent=self.shelf, inventory=self.inventory, type="box"
        )
        self.display(entry=other_box, mac="665544332211")
        EpaperDisplay.objects.update(needs_refresh=False)
        with self.captureOnCommitCallbacks(execute=True):
            screws.description = "Still in B02"
            screws.save()
        self.assertEqual(self.stale(), {self.display_box.pk})

    def test_the_old_parent_is_only_looked_up_when_a_save_can_move_the_entry(self):
        screws = self.article("Screws")
        with self.assertNumQueries(0):
            # A save of other fields only needs no extra read.

            remember_previous_parent(
                InventoryEntry, screws, update_fields=["description"]
            )
        with self.assertNumQueries(1):
            remember_previous_parent(InventoryEntry, screws, update_fields=["parent"])
        self.assertIsNone(screws._epaper_previous_parent_id)

    def test_mark_all_stale(self):
        self.assertEqual(mark_all_stale(), 2)
        self.assertEqual(len(self.stale()), 2)


class RefreshTests(DisplayTestCase):
    def setUp(self):
        super().setUp()
        self.article("Screws")
        self.article("Zip ties", quantity=100)

    def test_pushes_a_jpeg_in_the_panel_size_and_records_it(self):
        display = self.display(dither=2)
        driver = FakeDriver()
        self.assertEqual(refresh_display(display, driver, now=NOW), PUSHED)
        ((mac, data, options),) = driver.pushed
        self.assertEqual((mac, options), ("AABBCCDDEEFF", {"dither": 2}))
        image = Image.open(io.BytesIO(data))
        self.assertEqual((image.format, image.size), ("JPEG", (296, 128)))
        display = fresh(display)
        self.assertFalse(display.needs_refresh)
        self.assertEqual(
            (display.last_pushed_at, display.last_error, display.failures), (NOW, "", 0)
        )
        self.assertEqual(len(display.content_hash), 64)

    def test_a_rotated_label_is_still_uploaded_in_the_native_size(self):
        display = self.display(rotate=90)
        driver = FakeDriver()
        refresh_display(display, driver, now=NOW)
        self.assertEqual(Image.open(io.BytesIO(driver.pushed[0][1])).size, (296, 128))

    def test_an_unchanged_label_is_not_uploaded_again(self):
        display = self.display()
        driver = FakeDriver()
        refresh_display(display, driver, now=NOW)
        mark_all_stale()
        self.assertEqual(refresh_display(fresh(display), driver, now=NOW), UNCHANGED)
        self.assertEqual(len(driver.pushed), 1)
        self.assertFalse(fresh(display).needs_refresh)

    def test_a_changed_entry_is_uploaded_again(self):
        display = self.display()
        driver = FakeDriver()
        refresh_display(display, driver, now=NOW)
        self.article("Nuts")
        mark_all_stale()
        self.assertEqual(refresh_display(fresh(display), driver, now=NOW), PUSHED)
        self.assertEqual(len(driver.pushed), 2)

    def test_force_uploads_even_when_nothing_changed(self):
        display = self.display()
        driver = FakeDriver()
        refresh_display(display, driver, now=NOW)
        self.assertEqual(
            refresh_display(fresh(display), driver, force=True, now=NOW), PUSHED
        )
        self.assertEqual(len(driver.pushed), 2)

    def test_a_display_that_is_not_stale_is_skipped(self):
        display = self.display()
        EpaperDisplay.objects.update(needs_refresh=False)
        driver = FakeDriver()
        self.assertEqual(refresh_display(fresh(display), driver, now=NOW), SKIPPED)
        self.assertEqual(driver.pushed, [])

    def test_a_failure_is_recorded_and_retried_later_with_backoff(self):
        display = self.display()
        driver = FakeDriver(error=OeplBusyError("busy"))
        self.assertEqual(refresh_display(display, driver, now=NOW), FAILED)
        display = fresh(display)
        self.assertTrue(display.needs_refresh)
        self.assertEqual((display.failures, display.last_error), (1, "busy"))
        self.assertEqual(display.retry_at, NOW + timedelta(seconds=60))
        self.assertEqual(display.content_hash, "")
        self.assertEqual(refresh_display(display, driver, now=NOW), FAILED)
        self.assertEqual(fresh(display).retry_at, NOW + timedelta(seconds=120))

    def test_success_clears_the_failure_state(self):
        display = self.display()
        refresh_display(
            display, FakeDriver(error=OeplNotRegisteredError("unknown tag")), now=NOW
        )
        self.assertEqual(refresh_display(fresh(display), FakeDriver(), now=NOW), PUSHED)
        display = fresh(display)
        self.assertEqual(
            (display.failures, display.last_error, display.retry_at), (0, "", None)
        )

    def test_an_unexpected_error_is_recorded_not_raised(self):
        display = self.display()
        with patch(
            "modules.epaper_displays.sync.render_payload",
            side_effect=ValueError("bad font"),
        ):
            self.assertEqual(refresh_display(display, FakeDriver(), now=NOW), FAILED)
        self.assertEqual(fresh(display).last_error, "ValueError: bad font")

    def test_a_change_during_the_upload_keeps_the_display_stale(self):
        display = self.display()
        driver = FakeDriver()
        driver.on_push = lambda: EpaperDisplay.objects.filter(pk=display.pk).update(
            needs_refresh=True
        )
        self.assertEqual(refresh_display(display, driver, now=NOW), PUSHED)
        self.assertTrue(fresh(display).needs_refresh)


class RunOnceTests(DisplayTestCase):
    def setUp(self):
        super().setUp()
        self.article("Screws")

    def test_only_stale_displays_that_are_not_waiting_are_due(self):
        due = self.display()
        waiting = self.display(mac="112233445566")
        EpaperDisplay.objects.filter(pk=waiting.pk).update(
            retry_at=NOW + timedelta(minutes=5)
        )
        quiet = self.display(mac="665544332211")
        EpaperDisplay.objects.filter(pk=quiet.pk).update(needs_refresh=False)
        self.assertEqual([d.pk for d in due_displays(NOW)], [due.pk])
        self.assertEqual(
            {d.pk for d in due_displays(NOW + timedelta(minutes=6))},
            {due.pk, waiting.pk},
        )

    def test_counts_pushes_and_failures_and_reuses_one_driver_per_access_point(self):
        self.display()
        self.display(mac="112233445566")
        other = EpaperAccessPoint.objects.create(
            name="Other AP", base_url="http://192.0.2.11"
        )
        broken = self.display(access_point=other)
        drivers = {}

        def factory(access_point):
            error = OeplError("down") if access_point == other else None
            return drivers.setdefault(access_point.pk, FakeDriver(error=error))

        result = run_once(now=NOW, driver_factory=factory)
        self.assertEqual((result.pushed, result.unchanged, result.failed), (2, 0, 1))
        self.assertEqual(len(drivers), 2)
        self.assertEqual(len(drivers[self.ap.pk].pushed), 2)
        self.assertEqual(fresh(broken).last_error, "down")

    def test_stores_the_status_after_a_push(self):
        display = self.display()
        run_once(now=NOW, driver_factory=lambda access_point: FakeDriver())
        display = fresh(display)
        self.assertEqual((display.battery_mv, display.status_checked_at), (2950, NOW))

    def test_a_status_failure_does_not_fail_the_push(self):
        display = self.display()
        driver = FakeDriver()
        driver.status_error = OeplError("no status")
        result = run_once(now=NOW, driver_factory=lambda access_point: driver)
        self.assertEqual((result.pushed, result.failed), (1, 0))
        self.assertIsNone(fresh(display).battery_mv)


COMMAND = "modules.epaper_displays.management.commands.run_epaper_sync"


class CommandTests(DisplayTestCase):
    def enable(self, enabled=True):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = ["epaper_displays"] if enabled else []
        settings.save()

    def run_command(self):
        call_command("run_epaper_sync", "--once", stdout=StringIO())

    def test_a_pass_marks_everything_and_syncs_when_the_module_is_enabled(self):
        self.enable()
        with (
            patch(f"{COMMAND}.mark_all_stale") as mark,
            patch(f"{COMMAND}.run_once") as run,
        ):
            run.return_value = Mock(pushed=0, unchanged=0, failed=0)
            self.run_command()
        mark.assert_called_once_with()
        run.assert_called_once_with()

    def test_does_nothing_when_the_module_is_disabled(self):
        self.enable(enabled=False)
        with (
            patch(f"{COMMAND}.mark_all_stale") as mark,
            patch(f"{COMMAND}.run_once") as run,
        ):
            self.run_command()
        mark.assert_not_called()
        run.assert_not_called()

    def test_rejects_a_bad_interval(self):
        for value in ("soon", "0", "-5"):
            with (
                self.subTest(value=value),
                patch.dict("os.environ", {"EPAPER_SYNC_INTERVAL": value}),
                self.assertRaises(CommandError),
            ):
                self.run_command()

    def test_end_to_end_with_a_fake_access_point(self):
        self.enable()
        self.article("Screws")
        display = self.display()
        driver = FakeDriver()
        with patch(
            f"{COMMAND}.run_once",
            lambda: run_once(driver_factory=lambda access_point: driver),
        ):
            self.run_command()
        self.assertEqual(len(driver.pushed), 1)
        self.assertFalse(fresh(display).needs_refresh)

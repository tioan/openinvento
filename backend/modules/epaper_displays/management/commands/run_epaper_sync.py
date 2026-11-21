import os
import time

from django.core.management.base import BaseCommand, CommandError

from account_auth.models import InstanceSettings
from modules.epaper_displays.sync import mark_all_stale, run_once

DEFAULT_INTERVAL_SECONDS = 10
RECONCILE_EVERY_SECONDS = 3600


class Command(BaseCommand):
    help = "Push stale e-paper labels to their access points until stopped."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once", action="store_true", help="Run a single pass and exit."
        )

    def handle(self, *args, once=False, **options):
        try:
            interval = float(
                os.environ.get("EPAPER_SYNC_INTERVAL", DEFAULT_INTERVAL_SECONDS)
            )
        except ValueError as exc:
            raise CommandError(
                "EPAPER_SYNC_INTERVAL must be a number of seconds."
            ) from exc
        if interval <= 0:
            raise CommandError("EPAPER_SYNC_INTERVAL must be positive.")

        # Re-render everything on start and every hour: changes the signals cannot see, such as a
        # moved entry or a new SCAN_BASE_URL, show up then. Labels that did not change are not uploaded.
        last_reconcile = None
        while True:
            if "epaper_displays" in InstanceSettings.get_solo().enabled_modules:
                if (
                    last_reconcile is None
                    or time.monotonic() - last_reconcile >= RECONCILE_EVERY_SECONDS
                ):
                    mark_all_stale()
                    last_reconcile = time.monotonic()
                result = run_once()
                if result.pushed or result.failed:
                    self.stdout.write(
                        f"pushed {result.pushed}, unchanged {result.unchanged}, failed {result.failed}"
                    )
            if once:
                return
            time.sleep(interval)

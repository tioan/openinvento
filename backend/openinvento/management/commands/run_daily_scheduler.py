import os
from datetime import datetime, time

from django.core.management.base import BaseCommand, CommandError

from inventory.history import delete_old_history
from inventory.jobs.date_field_sync import sync_date_field_notifications
from inventory.jobs.low_stock_sync import sync_low_stock_notifications
from inventory.trash import remove_overdue
from modules.daily_jobs import get_module_daily_jobs
from modules.interval_jobs import get_module_interval_jobs
from openinvento.daily_scheduler import DailyScheduler
from openinvento.interval_runner import IntervalRunner
from openinvento.jobs.update_check import check_for_updates


class Command(BaseCommand):
    help = "Run registered daily jobs at their configured local times."

    def parse_schedule_time(self, env_name):
        value = os.environ.get(env_name, "00:00")
        try:
            return datetime.strptime(value, "%H:%M").time()
        except ValueError as exc:
            raise CommandError(f"{env_name} must use 24-hour HH:MM format.") from exc

    def handle(self, *args, **options):
        scheduler = DailyScheduler()
        date_field_time = self.parse_schedule_time("DATE_FIELD_NOTIFICATION_TIME")
        low_stock_time = self.parse_schedule_time("LOW_STOCK_NOTIFICATION_TIME")

        # Register date field notifications sync task
        scheduler.register_daily_job(
            "date field notifications",
            sync_date_field_notifications,
            date_field_time,
        )

        # Register low stock notifications sync task
        scheduler.register_daily_job(
            "low stock notifications",
            sync_low_stock_notifications,
            low_stock_time,
        )

        scheduler.register_daily_job("delete old entry history", delete_old_history, time.min)
        scheduler.register_daily_job("empty the trash", remove_overdue, time.min)

        check_updates = os.environ.get("ENABLE_UPDATE_CHECKER", "true").lower() in {
            "1", "true", "yes", "on",
        }
        if check_updates:
            # Register update check task
            update_check_time = self.parse_schedule_time("UPDATE_CHECK_TIME")
            scheduler.register_daily_job(
                "OpenInvento update check",
                check_for_updates,
                update_check_time,
            )

        for module_job in get_module_daily_jobs():
            scheduler.register_daily_job(module_job.name, module_job.job, module_job.run_at)

        schedule = ", ".join(
            f"{job['name']} at {job['run_at'].strftime('%H:%M')}"
            for job in scheduler.jobs
        )
        self.stdout.write(f"Running daily jobs in local time: {schedule}.")

        interval_jobs = get_module_interval_jobs()
        for job in interval_jobs:
            self.stdout.write(f"Running {job.name} every {job.seconds} seconds.")
        IntervalRunner(interval_jobs).start()
        scheduler.run_forever()

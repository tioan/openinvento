import io
from datetime import time
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import SimpleTestCase

from modules import daily_jobs
from openinvento.daily_scheduler import DailyScheduler
from openinvento.interval_runner import IntervalRunner


class ModuleDailyJobTests(SimpleTestCase):
    def setUp(self):
        registered = patch.dict(daily_jobs._jobs, clear=True)
        registered.start()
        self.addCleanup(registered.stop)

    def run_scheduler_command(self):
        """The jobs the command schedules, and what it prints, without running anything."""
        output = io.StringIO()
        with (
            patch.object(DailyScheduler, "run_forever", autospec=True) as run_forever,
            # Modules may have interval jobs, which would go on in the background of the other tests.
            patch.object(IntervalRunner, "start", autospec=True),
        ):
            call_command("run_daily_scheduler", stdout=output)
        return run_forever.call_args.args[0].jobs, output.getvalue()

    def test_the_scheduler_runs_registered_jobs_next_to_its_own(self):
        job = Mock()
        without, _ = self.run_scheduler_command()
        daily_jobs.register_module_daily_job("example: tidy up", job, time(3, 30))

        jobs, output = self.run_scheduler_command()

        self.assertEqual(len(jobs), len(without) + 1)
        self.assertEqual((jobs[-1]["name"], jobs[-1]["job"], jobs[-1]["run_at"]), ("example: tidy up", job, time(3, 30)))
        self.assertIn("example: tidy up at 03:30", output)

    def test_midnight_is_the_default(self):
        daily_jobs.register_module_daily_job("example: tidy up", Mock())

        self.assertEqual(daily_jobs.get_module_daily_jobs()[0].run_at, time(0, 0))

    def test_registering_the_same_job_again_changes_nothing(self):
        job = Mock()
        daily_jobs.register_module_daily_job("example: tidy up", job)
        daily_jobs.register_module_daily_job("example: tidy up", job)

        self.assertEqual(len(daily_jobs.get_module_daily_jobs()), 1)

    def test_a_name_can_be_used_only_once(self):
        daily_jobs.register_module_daily_job("example: tidy up", Mock())

        with self.assertRaisesMessage(ValueError, "There already is a daily job named 'example: tidy up'."):
            daily_jobs.register_module_daily_job("example: tidy up", Mock())

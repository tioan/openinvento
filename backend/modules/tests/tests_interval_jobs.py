import io
import threading
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import SimpleTestCase

from modules import interval_jobs
from modules.interval_jobs import ModuleIntervalJob
from openinvento.daily_scheduler import DailyScheduler
from openinvento.interval_runner import IntervalRunner


# The runner closes unused database connections, which a SimpleTestCase doesn't allow.
@patch("openinvento.interval_runner.close_old_connections", Mock())
class IntervalRunnerTests(SimpleTestCase):
    def run_jobs(self, *jobs):
        runner = IntervalRunner(jobs)
        self.addCleanup(runner.stop, 5)
        runner.start()
        return runner

    def test_a_job_runs_again_after_a_failure(self):
        runs = []
        done = threading.Event()

        def job():
            runs.append(threading.current_thread())
            if len(runs) == 1:
                raise RuntimeError("broken")
            done.set()

        with self.assertLogs("openinvento.interval_runner", "ERROR") as logs:
            self.run_jobs(ModuleIntervalJob("example: send", job, 0.01))
            self.assertTrue(done.wait(5))
        self.assertIn("example: send", logs.output[0])

    def test_a_slow_job_does_not_delay_another(self):
        release = threading.Event()
        other = threading.Event()
        self.addCleanup(release.set)
        self.run_jobs(
            ModuleIntervalJob("slow", lambda: release.wait(5), 0.01), ModuleIntervalJob("other", other.set, 0.01),
        )
        self.assertTrue(other.wait(5))
        self.assertFalse(release.is_set())
        release.set()

    def test_stop_ends_the_threads(self):
        runner = self.run_jobs(ModuleIntervalJob("example", Mock(), 60))
        runner.stop(5)
        self.assertFalse(any(thread.is_alive() for thread in runner._threads))


class ModuleIntervalJobTests(SimpleTestCase):
    def setUp(self):
        registered = patch.dict(interval_jobs._jobs, clear=True)
        registered.start()
        self.addCleanup(registered.stop)

    def test_the_scheduler_command_starts_registered_jobs(self):
        job = Mock()
        interval_jobs.register_module_interval_job("example: send", job, 5)
        output = io.StringIO()
        with (
            patch.object(DailyScheduler, "run_forever", autospec=True),
            patch.object(IntervalRunner, "start", autospec=True) as start,
        ):
            call_command("run_daily_scheduler", stdout=output)
        self.assertEqual(start.call_args.args[0].jobs, (ModuleIntervalJob("example: send", job, 5),))
        self.assertIn("Running example: send every 5 seconds.", output.getvalue())

    def test_a_name_can_be_used_only_once(self):
        job = Mock()
        interval_jobs.register_module_interval_job("example: send", job, 5)
        interval_jobs.register_module_interval_job("example: send", job, 5)
        self.assertEqual(len(interval_jobs.get_module_interval_jobs()), 1)
        with self.assertRaisesMessage(ValueError, "There already is an interval job named 'example: send'."):
            interval_jobs.register_module_interval_job("example: send", Mock(), 5)

    def test_a_job_without_a_pause_is_refused(self):
        with self.assertRaises(ValueError):
            interval_jobs.register_module_interval_job("example: send", Mock(), 0)

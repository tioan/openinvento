"""The queue: nothing gets lost without a word, and nothing is printed twice."""

import socket
from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.utils import timezone

from account_auth.models import InstanceSettings, InventoryRole
from account_auth.roles import change_role
from inventory.deleting import delete_entries

from .. import queue
from ..models import LabelPrinter, PrintJob
from .base import PrinterTestCase

State = PrintJob.State


class QueueTests(PrinterTestCase):
    def closed(self):
        """The printer is off: nothing listens on its ports."""
        with socket.create_server(("127.0.0.1", 0)) as sock:
            port = sock.getsockname()[1]
        return patch("modules.label_printers.sending.PORT", port), patch("modules.label_printers.snmp.PORT", port)

    def switched_off(self):
        for patcher in self.closed():
            patcher.start()
            self.addCleanup(patcher.stop)

    def state_of(self, job):
        job.refresh_from_db()
        return job.state, job.error

    def later(self, job, **delta):
        """As if so much time had passed since everything that is known about the job."""
        job.refresh_from_db()
        for field in ("created_at", "first_attempt_at", "next_attempt_at", "claimed_at"):
            if value := getattr(job, field):
                PrintJob.objects.filter(pk=job.pk).update(**{field: value - timedelta(**delta)})

    def test_a_job_is_printed_once(self):
        job = self.new_job(self.drill, self.saw)
        self.assertEqual(self.work(job), ("sent", ""))
        self.assertEqual((job.sent_count, len(self.printed)), (2, 2))
        self.assertIsNotNone(job.finished_at)
        self.work()
        self.assertEqual((len(self.printed), self.fake.state.connections), (2, 1))
        self.printer.refresh_from_db()
        self.assertIsNotNone(self.printer.last_success_at)
        self.assertEqual((self.printer.last_error, self.printer.tells_state), ("", True))

    def test_deleted_entries_get_no_label(self):
        both, one = self.new_job(self.drill, self.saw), self.new_job(self.drill)
        delete_entries([self.drill.pk])
        self.work()
        self.assertEqual([self.state_of(job) for job in (both, one)], [("sent", ""), ("failed", "deleted")])
        self.assertEqual((both.sent_count, [label["entry"] for label in both.labels]), (1, [str(self.saw.pk)]))

    def test_jobs_come_out_in_their_order(self):
        jobs = [self.new_job(entry) for entry in (self.lamp, self.drill, self.saw)]
        self.work()
        self.assertEqual([self.state_of(job) for job in jobs], [("sent", "")] * 3)
        self.assertEqual(self.fake.state.connections, 3)

    def test_a_printer_without_snmp_prints_without_the_look_before(self):
        self.fake.state.tells = False
        self.assertEqual(self.work(self.new_job()), ("sent", ""))
        self.printer.refresh_from_db()
        self.assertIs(self.printer.tells_state, False)

    def test_wrong_tape_stops_it_before_anything_is_printed(self):
        self.fake.state.width_mm = 24
        job = self.new_job()
        self.assertEqual(self.work(job), ("failed", "wrong_label"))
        self.assertEqual(job.error_params, {"needed": 36, "loaded": 24})
        self.assertEqual((self.fake.state.connections, self.printed), (0, []))
        self.printer.refresh_from_db()
        self.assertEqual(self.printer.last_error, "wrong_label")

    def test_a_printer_that_sleeps_gets_five_minutes(self):
        job = self.new_job()
        with self.closed()[0], self.closed()[1]:
            self.assertEqual(self.work(job), ("queued", "no_answer"))
            self.assertEqual(self.work(job), ("queued", "no_answer"))
            self.assertEqual(PrintJob.objects.get().first_attempt_at, job.first_attempt_at)
        self.work()
        self.assertEqual(self.state_of(job), ("queued", "no_answer"), "It waits 10 seconds before the next try.")
        self.later(job, seconds=11)
        self.assertEqual(self.work(job), ("sent", ""))
        self.assertEqual(len(self.printed), 1)

    def test_then_it_gives_up_with_all_that_waited_as_long(self):
        self.switched_off()
        first, second = self.new_job(), self.new_job(self.saw)
        self.work()
        for job in (first, second):
            self.later(job, minutes=6)
        fresh = self.new_job(self.lamp)
        self.work()
        self.assertEqual(self.state_of(first), ("failed", "no_answer"))
        self.assertEqual(self.state_of(second), ("failed", "no_answer"))
        self.assertEqual(self.state_of(fresh)[0], "queued")

    def test_a_broken_connection_is_never_repeated_on_its_own(self):
        self.fake.state.hangs_up_after = 1
        job = self.new_job(self.drill, self.saw, self.lamp)
        self.assertEqual(self.work(job), ("unclear", "interrupted"))
        self.fake.state.hangs_up_after = None
        self.later(job, minutes=30)
        self.work()
        self.assertEqual((self.state_of(job), len(self.printed)), (("unclear", "interrupted"), 1))

    def test_a_printer_that_takes_nothing_more_doesnt_hold_the_queue(self):
        self.fake.state.slow = 5
        with patch("modules.label_printers.sending.JOB_SECONDS", 0.3), patch("modules.label_printers.sending.SECONDS_PER_LABEL", 0), \
                patch("modules.label_printers.sending.CHUNK", 1024):
            job = self.new_job(*[self.drill] * 100, name=True)
            queue.print_due_jobs()
        self.assertEqual(self.state_of(job), ("unclear", "interrupted"))
        self.assertLess(job.sent_count, 100)

    def test_the_end_of_the_tape_while_the_labels_come_out(self):
        self.fake.state.error_after = (2, 0x02, 0)
        with patch("modules.label_printers.sending.WATCH_AT_LEAST_SECONDS", 1):
            job = self.new_job(self.drill, self.saw)
            self.assertEqual(self.work(job), ("unclear", "tape_end"))
        # The next one isn't even sent.
        self.assertEqual(self.work(self.new_job()), ("failed", "tape_end"))
        self.assertEqual(len(self.printed), 2)

    def test_after_a_restart_in_the_middle_it_is_unclear(self):
        job = self.new_job()
        PrintJob.objects.update(state=State.SENDING, claimed_at=timezone.now())
        waiting = self.new_job(self.saw)
        self.work()
        self.assertEqual(self.state_of(job), ("sending", ""), "Another process may still be at it.")
        self.assertEqual(self.state_of(waiting), ("queued", ""))
        self.later(job, minutes=2)
        self.work()
        self.assertEqual(self.state_of(job), ("unclear", "stopped"))
        self.assertEqual(self.state_of(waiting), ("sent", ""))
        self.assertEqual(len(self.printed), 1)

    def test_two_workers_and_one_job(self):
        self.new_job()
        claimed = [queue._claim_next(set()), queue._claim_next(set())]
        self.assertEqual([job is not None for job in claimed], [True, False])

    def test_two_workers_and_two_jobs_for_one_printer(self):
        first, second = self.new_job(), self.new_job(self.saw)
        PrintJob.objects.filter(pk=first.pk).update(state=State.SENDING, claimed_at=timezone.now())
        with self.assertRaises(IntegrityError), transaction.atomic():
            PrintJob.objects.filter(pk=second.pk).update(state=State.SENDING)
        # The other worker claims the first one right after this one has looked.
        with patch.object(queue.PrintJob.objects, "filter", side_effect=self.without_the_other_one()):
            self.assertIsNone(queue._claim_next(set()))
        self.assertEqual(self.state_of(second), ("queued", ""))

    @staticmethod
    def without_the_other_one():
        real = PrintJob.objects.get_queryset().filter

        def filter_(**values):
            return PrintJob.objects.none() if values == {"state": State.SENDING} else real(**values)

        return filter_

    def test_a_job_that_was_given_up_meanwhile_stays_unclear(self):
        job = self.new_job()
        real = queue.send

        def slow(work):
            real(work)

        with patch.object(queue, "send", slow), patch.object(queue, "_claim_next", self.claim_and_lose(job)):
            queue.print_due_jobs()
        self.assertEqual(self.state_of(job), ("unclear", "stopped"))

    def claim_and_lose(self, job):
        real, done = queue._claim_next, []

        def claim(busy):
            if done:
                return None
            done.append(real(busy))
            PrintJob.objects.filter(pk=job.pk).update(state=State.UNCLEAR, error="stopped")
            return done[0]

        return claim

    def test_a_mistake_of_ours_counts_as_unclear(self):
        job = self.new_job()
        with patch.object(queue, "send", side_effect=RuntimeError("Oops")), self.assertLogs("modules.label_printers.queue", "ERROR"):
            self.assertEqual(self.work(job), ("unclear", "interrupted"))

    def test_an_hour_later_nobody_wants_it_any_more(self):
        job = self.new_job()
        self.later(job, minutes=61)
        self.assertEqual(self.work(job), ("failed", "expired"))
        self.assertEqual(self.printed, [])

    def test_a_printer_that_was_switched_off_or_taken_away(self):
        job = self.new_job()
        LabelPrinter.objects.update(enabled=False)
        self.assertEqual(self.work(job), ("failed", "not_available"))
        LabelPrinter.objects.update(enabled=True)
        job = self.new_job()
        self.printer.assignments.all().delete()
        self.assertEqual(self.work(job), ("failed", "not_available"))

    def test_somebody_who_may_no_longer_print(self):
        demoted, gone = self.new_job(user=self.ben), self.new_job()
        change_role(self.inventory, self.ben, InventoryRole.BORROWER)
        self.anna.inventories.clear()
        for job in (demoted, gone):
            self.work()
            job.refresh_from_db()
            self.assertEqual((job.state, job.error), ("failed", "not_allowed"))
        self.assertEqual(self.printed, [])
        self.assertEqual(self.printed, [])

    def test_a_printer_that_is_off_doesnt_hold_up_the_others(self):
        other = LabelPrinter.objects.create(name="Off", host="127.0.0.2.invalid")
        other.assignments.create(inventory=self.inventory)
        lost = self.new_job(printer=str(other.pk))
        job = self.new_job()
        self.assertEqual(self.work(job), ("sent", ""))
        self.assertEqual(self.state_of(lost), ("queued", "unknown_host"))

    def test_nothing_is_printed_while_the_module_is_off(self):
        job = self.new_job()
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.assertEqual(self.work(job), ("queued", ""))
        self.assertEqual(self.printed, [])

    def test_jobs_are_deleted_after_seven_days(self):
        old, new = self.new_job(), self.new_job(self.saw)
        self.later(old, days=8)
        self.later(new, days=6)
        queue.delete_old_jobs()
        self.assertEqual([job.pk for job in PrintJob.objects.all()], [new.pk])

    def test_deleting_the_printer_or_the_inventory(self):
        job = self.new_job()
        self.ben.delete()
        self.anna.delete()
        job.refresh_from_db()
        self.assertIsNone(job.created_by)
        self.inventory.delete()
        self.assertFalse(PrintJob.objects.exists())
        self.assertTrue(LabelPrinter.objects.exists())

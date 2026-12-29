from datetime import time
from unittest.mock import patch

from django.utils import timezone

from account_auth.models import InstanceSettings, Notification
from modules.daily_jobs import get_module_daily_jobs
from test_support import notification_events

from ..models import KitLoan, Loan, LoanSettings, Reservation
from ..reminders import reminder_time, send_reminders
from .tests_reservations import ReservationTestCase


class ReminderTestCase(ReservationTestCase):
    def remind(self, days=None):
        if days is not None:
            LoanSettings.objects.update_or_create(inventory=self.inventory, defaults={"reminder_days": days})
        send_reminders()
        return self.titles()

    def titles(self, user=None):
        return sorted(Notification.objects.filter(user=user or self.user).values_list("title", flat=True))

    def due(self, name, offset):
        return f"Loan due on {self.day(offset)}: {name}"

    def overdue(self, name, offset):
        return f"Loan overdue since {self.day(offset)}: {name}"

    def starts(self, name, offset):
        return f"Reservation starts on {self.day(offset)}: {name}"


class WhenTests(ReminderTestCase):
    def test_one_day_before_is_the_default(self):
        self.make(self.projector, 1, 4)
        self.make(self.box, 2, 4)
        self.lend(self.chairs, due=1)
        self.lend(self.box, due=2)
        self.lend(self.box)

        self.assertEqual(self.remind(), [self.due("Chair", 1), self.starts("Projector", 1)])

    def test_the_inventory_chooses_how_early(self):
        for offset in (0, 2, 3, 7, 8):
            self.make(self.chairs, offset, offset)
        for days, expected in {0: (), 1: (0,), 2: (0, 2), 3: (0, 2, 3), 7: (0, 2, 3, 7)}.items():
            with self.subTest(days=days):
                Notification.objects.all().delete()
                self.assertEqual(self.remind(days), [self.starts("Chair", offset) for offset in expected])

    def test_a_day_the_scheduler_missed_is_caught_up_until_the_day_itself(self):
        self.make(self.projector, 0, 2)
        self.make(self.box, -1, 2)
        self.lend(self.chairs, due=0)

        self.assertEqual(self.remind(), [self.due("Chair", 0), self.starts("Projector", 0)])

    def test_overdue_is_told_once(self):
        self.lend(self.projector, due=-1, days_ago=3)
        self.lend(self.box, due=-30, days_ago=40)
        expected = sorted([self.overdue("Projector", -1), self.overdue("Tent box", -30)])

        self.assertEqual(self.remind(), expected)
        self.assertEqual(self.remind(), expected)

    def test_off_turns_off_the_overdue_notice_too(self):
        self.lend(self.projector, due=-1, days_ago=3)
        self.lend(self.chairs, due=0)

        self.assertEqual(self.remind(0), [])

    def test_only_what_is_still_open(self):
        self.make(self.projector, 1, 2, cancelled_at=timezone.now())
        self.make(self.box, 1, 2, loan=self.lend(self.box))
        returned = self.lend(self.chairs, due=1)
        returned.returned_at = timezone.now()
        returned.save()

        self.assertEqual(self.remind(), [])

    def test_paused_while_the_module_is_disabled(self):
        self.lend(self.projector, due=1)
        InstanceSettings.objects.update(enabled_modules=[])

        self.assertEqual(self.remind(), [])


class WhatTests(ReminderTestCase):
    def test_running_again_neither_repeats_nor_brings_back_a_dismissed_one(self):
        self.lend(self.projector, due=1)
        self.remind()
        Notification.objects.update(read=True)
        self.remind()

        self.assertTrue(Notification.objects.get().read)

    def test_a_new_date_reminds_again(self):
        loan = self.lend(self.projector, due=0)
        self.remind()
        loan.due_at = self.at(1)
        loan.save()

        self.assertEqual(self.remind(), [self.due("Projector", 0), self.due("Projector", 1)])

    def test_due_and_overdue_are_two_notices(self):
        loan = self.lend(self.projector, due=0)
        self.remind()
        with patch("modules.loans.reminders.today", return_value=self.day(1)):
            send_reminders()

        self.assertEqual(self.titles(), [self.due("Projector", 0), self.overdue("Projector", 0)])
        self.assertEqual(Loan.objects.get().pk, loan.pk)

    def test_a_kit_gets_one_with_its_items_that_are_still_out(self):
        for make in (
            lambda entry, quantity, kit: self.make(entry, 1, 2, quantity, kit_loan=kit),
            lambda entry, quantity, kit: Loan.objects.create(
                entry=entry, lent_by=self.user, quantity=quantity, due_at=self.at(1), kit_loan=kit,
            ),
        ):
            Notification.objects.all().delete()
            Reservation.objects.all().delete()
            kit = KitLoan.objects.create(name="Film night")
            make(self.projector, 1, kit)
            make(self.chairs, 4, kit)
            self.remind()

            notification = Notification.objects.get()
            self.assertIn(f"{self.day(1)}: Film night", notification.title)
            self.assertEqual(notification.message, "Club: Chair × 4, Projector")

        Loan.objects.filter(entry=self.chairs).update(returned_at=timezone.now())
        self.remind()
        self.assertEqual(Notification.objects.get(title__startswith="Loan").message, "Club: Projector")

    def test_an_item_of_a_kit_with_a_date_of_its_own_gets_its_own(self):
        kit = KitLoan.objects.create(name="Film night")
        for entry, due in ((self.projector, 0), (self.chairs, 1)):
            Loan.objects.create(entry=entry, lent_by=self.user, due_at=self.at(due), kit_loan=kit)

        self.assertEqual(self.remind(), [self.due("Film night", 0), self.due("Film night", 1)])

    def test_a_long_name_fits_into_the_title(self):
        self.projector.name = "x" * 255
        self.projector.save()
        self.lend(self.projector, due=-1, days_ago=2)
        self.remind()

        Notification.objects.get().full_clean(exclude=("message",))

    def test_link_and_inventory(self):
        self.lend(self.projector, due=1)
        self.remind()

        notification = Notification.objects.get()
        self.assertEqual(notification.link, "/app/loans")
        self.assertEqual(notification.metadata, {
            "inventory_name": "Club", "inventory_uuid": str(self.inventory.pk), "date": self.day(1).isoformat(),
        })


    def test_each_reminder_has_its_own_kind(self):
        self.make(self.projector, 1, 2)
        self.lend(self.chairs, due=1)
        self.lend(self.box, due=-1, days_ago=2)
        self.remind()

        self.assertEqual(
            dict(Notification.objects.values_list("kind", "title")),
            {
                "reservation_start": self.starts("Projector", 1),
                "loan_due": self.due("Chair", 1),
                "loan_overdue": self.overdue("Tent box", -1),
            },
        )

    def test_each_reminder_opens_the_list_it_is_about(self):
        self.make(self.projector, 1, 2)
        self.lend(self.chairs, due=1)
        self.lend(self.box, due=-1, days_ago=2)
        self.remind()

        self.assertEqual(
            dict(Notification.objects.values_list("kind", "link")),
            {"reservation_start": "/app/loans?view=reservations", "loan_due": "/app/loans", "loan_overdue": "/app/loans"},
        )

    def test_the_event_has_the_entry_but_a_kit_has_none(self):
        self.lend(self.chairs, due=1)
        kit = KitLoan.objects.create(name="Film night")
        for entry in (self.projector, self.box):
            Loan.objects.create(entry=entry, lent_by=self.user, due_at=self.at(1), kit_loan=kit)
        with notification_events() as events:
            self.remind()
            self.remind()

        self.assertCountEqual(
            [(event.kind, event.inventory, event.entry) for event in events],
            [("loan_due", self.inventory, self.chairs), ("loan_due", self.inventory, None)],
        )


class WhoTests(ReminderTestCase):
    def test_only_the_member_who_made_it(self):
        self.lend(self.projector, due=1, user=self.other)
        self.make(self.chairs, 1, 1)
        self.remind()

        self.assertEqual(self.titles(), [self.starts("Chair", 1)])
        self.assertEqual(self.titles(self.other), [self.due("Projector", 1)])

    def test_nobody_who_left_or_can_not_sign_in(self):
        self.lend(self.projector, due=1, user=self.outsider)
        self.make(self.chairs, 1, 1, user=self.outsider)
        self.lend(self.box, due=1, user=self.other)
        self.other.is_active = False
        self.other.save()
        Loan.objects.create(entry=self.projector, due_at=self.at(1))
        self.remind()

        self.assertFalse(Notification.objects.exists())


class JobTests(ReminderTestCase):
    def test_the_job_is_registered(self):
        self.assertIn(send_reminders, [job.job for job in get_module_daily_jobs()])

    def test_the_time_can_be_set(self):
        self.assertEqual(reminder_time(), time(0, 0))
        with patch.dict("os.environ", LOAN_REMINDER_TIME="07:30"):
            self.assertEqual(reminder_time(), time(7, 30))
        with patch.dict("os.environ", LOAN_REMINDER_TIME=""):
            self.assertEqual(reminder_time(), time(0, 0))
        with patch.dict("os.environ", LOAN_REMINDER_TIME="7.30"), self.assertLogs("modules.loans.reminders", "ERROR"):
            self.assertEqual(reminder_time(), time(0, 0))

    def test_members_choose_the_days(self):
        url = f"/api/loans/settings/{self.inventory.pk}/"
        self.assertEqual(self.client.get(url).data["reminder_days"], 1)
        self.assertEqual(self.client.patch(url, {"reminder_days": 7}, format="json").data["reminder_days"], 7)
        self.assertEqual(self.client.patch(url, {"reminder_days": 4}, format="json").status_code, 400)
        self.assertEqual(LoanSettings.objects.get().reminder_days, 7)

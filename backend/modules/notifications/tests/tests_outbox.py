import socket
import threading
import time
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from account_auth.models import CustomUser, InstanceSettings, Notification
from account_auth.services import create_notification, notify_users
from inventory.models import Inventory
from modules.module_settings import store_values
from test_support import CREDENTIAL

from .. import outbox, results, sending
from ..models import Channel, Delivery
from .receivers import start_smtp

KINDS = ["low_stock", "publicpage"]


def set_modules(*names):
    settings = InstanceSettings.get_solo()
    settings.enabled_modules = list(names)
    settings.save()


@override_settings(EMAIL_CONFIGURED=True, APP_URL="https://inventory.example", DEFAULT_FROM_EMAIL="app@inventory.example")
class OutboxTestCase(TestCase):
    def setUp(self):
        cache.clear()
        set_modules("notifications")
        self.inventory = Inventory.objects.create(name="Home")
        self.anna, self.anna_channel = self.user("anna")

    def user(self, name, **channel):
        user = CustomUser.objects.create_user(username=name, password=CREDENTIAL, email=f"{name}@example.org")
        user.inventories.add(self.inventory)
        values = {"type": "email", "name": "Email", "kinds": KINDS} | channel
        return user, Channel.objects.create(user=user, **values)

    def notify(self, *users, **kwargs):
        values = {"kind": "low_stock", "title": "Screws", "message": "3 left", "inventory": self.inventory} | kwargs
        return notify_users(users or [self.anna], **values)

    def send(self, times=1):
        """Run the job, also for rows that wait for their next attempt."""
        for _ in range(times):
            Delivery.objects.filter(state="pending").update(next_attempt_at=timezone.now())
            sending.send_due_deliveries()


class EnqueueTests(OutboxTestCase):
    def test_one_row_for_each_channel_that_wants_the_kind(self):
        ben, _ = self.user("ben", kinds=["publicpage"])
        cleo, _ = self.user("cleo", enabled=False)
        self.notify(self.anna, ben, cleo, link="/app/articles/1")
        delivery = Delivery.objects.get()
        self.assertEqual((delivery.channel, delivery.kind, delivery.inventory), (self.anna_channel, "low_stock", self.inventory))
        self.assertEqual(delivery.payload, {"title": "Screws", "message": "3 left", "link": "/app/articles/1"})

    def test_a_notification_for_one_person(self):
        create_notification(self.anna, kind="publicpage", title="Found")
        self.assertEqual(Delivery.objects.get().inventory, None)

    def test_repeated_notifications_are_not_sent_again(self):
        self.notify(source_key="a")
        self.notify(source_key="a")
        self.assertEqual(Delivery.objects.count(), 1)

    def test_nothing_is_stored_while_the_module_is_disabled(self):
        set_modules()
        self.notify()
        self.assertEqual(Notification.objects.count(), 1)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_too_many_become_one_message(self):
        for _ in range(outbox.MAX_PER_HOUR + 5):
            self.notify()
        self.assertEqual(Delivery.objects.count(), outbox.MAX_PER_HOUR)
        self.anna_channel.refresh_from_db()
        self.assertEqual(self.anna_channel.suppressed, 5)
        outbox.enqueue_summaries()
        self.assertEqual(Delivery.objects.count(), outbox.MAX_PER_HOUR)

        Delivery.objects.update(created_at=timezone.now() - timedelta(hours=2), state="sent")
        outbox.enqueue_summaries()
        outbox.enqueue_summaries()
        summary = Delivery.objects.get(state="pending")
        self.assertEqual(summary.payload["title"], "5 more notifications")
        self.anna_channel.refresh_from_db()
        self.assertEqual(self.anna_channel.suppressed, 0)

    def test_old_rows_are_deleted(self):
        self.notify()
        self.send()
        self.notify()
        outbox.delete_old_deliveries()
        self.assertEqual(Delivery.objects.count(), 2)
        Delivery.objects.filter(state="sent").update(finished_at=timezone.now() - timedelta(days=8))
        store_values("notifications", {"keep_days": 30})
        outbox.delete_old_deliveries()
        self.assertTrue(Delivery.objects.filter(state="sent").exists())
        store_values("notifications", {"keep_days": None})
        outbox.delete_old_deliveries()
        self.assertEqual(Delivery.objects.get().state, "pending")


class SendTests(OutboxTestCase):
    def test_the_email(self):
        self.notify(title="Screws\nM4", link="/app/articles/1")
        self.send()
        message, delivery = mail.outbox[0], Delivery.objects.get()
        self.assertEqual((message.subject, message.to), ("Screws M4", ["anna@example.org"]))
        self.assertIn("3 left\n\nhttps://inventory.example/app/articles/1\n", message.body)
        self.assertEqual(message.extra_headers["Message-ID"], f"<{delivery.uuid}@inventory.example>")
        self.assertEqual((delivery.state, delivery.attempts, delivery.payload), ("sent", 1, {}))
        self.assertIsNotNone(delivery.finished_at)
        self.send()
        self.assertEqual(len(mail.outbox), 1)

    def with_results(self, *values):
        values = list(values)
        return patch.dict(sending._PREPARE, {"email": lambda delivery: lambda: values.pop(0)})

    def test_a_failure_is_tried_again_later(self):
        self.notify()
        with self.with_results(results.CONNECTION_FAILED, results.SENT):
            self.send()
            delivery = Delivery.objects.get()
            self.assertEqual((delivery.state, delivery.error), ("pending", "connection_failed"))
            self.assertAlmostEqual(delivery.next_attempt_at, timezone.now() + timedelta(minutes=1), delta=timedelta(seconds=20))
            sending.send_due_deliveries()
            self.assertEqual(Delivery.objects.get().attempts, 1)
            self.send()
        delivery = Delivery.objects.get()
        self.assertEqual((delivery.state, delivery.error, delivery.attempts), ("sent", "", 2))

    def test_it_gives_up_after_the_last_attempt(self):
        self.notify()
        with self.with_results(*[results.TIMED_OUT] * 6):
            self.send(8)
        delivery = Delivery.objects.get()
        self.assertEqual((delivery.state, delivery.error, delivery.attempts), ("failed", "timed_out", 6))
        self.assertEqual(delivery.payload, {})

    def test_a_final_failure_is_not_tried_again(self):
        self.notify()
        with self.with_results(results.TARGET_NOT_ALLOWED):
            self.send(2)
        self.assertEqual(Delivery.objects.get().state, "failed")

    def test_an_error_in_the_code_is_logged_without_its_text(self):
        self.notify()

        def broken():
            raise ValueError("https://user:SECRET@example.org")

        for prepare in (lambda delivery: broken, lambda delivery: broken()):
            with patch.dict(sending._PREPARE, {"email": prepare}), self.assertLogs(sending.logger) as logs:
                self.send()
            self.assertEqual(Delivery.objects.get().error, "internal_error")
            self.assertIn("ValueError", logs.output[0])
            self.assertNotIn("SECRET", logs.output[0])

    def test_people_who_left_get_nothing(self):
        admin, _ = self.user("admin")
        admin.is_superuser = True
        admin.save()
        self.notify(self.anna, admin)
        self.inventory.users.clear()
        self.send()
        self.assertEqual([message.to for message in mail.outbox], [["admin@example.org"]])
        self.assertEqual(Delivery.objects.count(), 1)

    def test_disabled_channels_and_accounts_get_nothing(self):
        ben, ben_channel = self.user("ben")
        self.notify(self.anna, ben)
        CustomUser.objects.filter(pk=self.anna.pk).update(is_active=False)
        Channel.objects.filter(pk=ben_channel.pk).update(enabled=False)
        self.send()
        self.assertEqual((mail.outbox, Delivery.objects.count()), ([], 0))

    def test_nothing_is_sent_while_the_module_is_disabled_and_old_news_expire(self):
        self.notify()
        set_modules()
        self.send()
        set_modules("notifications")
        Delivery.objects.update(created_at=timezone.now() - timedelta(days=2))
        self.send()
        self.assertEqual(mail.outbox, [])
        self.assertEqual(Delivery.objects.get().error, "expired")

    def test_a_row_of_a_stopped_process_is_sent_again(self):
        self.notify()
        Delivery.objects.update(state="sending", attempts=1, claimed_at=timezone.now() - timedelta(minutes=2))
        self.send()
        self.assertEqual(mail.outbox, [])
        Delivery.objects.update(claimed_at=timezone.now() - timedelta(minutes=11))
        self.send()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(Delivery.objects.get().attempts, 2)

    def test_a_slow_receiver_holds_up_only_its_own_messages(self):
        ben, _ = self.user("ben")
        for _ in range(3):
            self.notify(self.anna)
        for _ in range(3):
            self.notify(ben)
        ben_done, lock, order, together = threading.Event(), threading.Lock(), [], []

        def prepare(delivery):
            owner = delivery.channel.user.username

            def send():
                with lock:
                    together.append(owner)
                    count = together.count(owner)
                if owner == "anna" and not order.count("anna"):
                    ben_done.wait(10)
                with lock:
                    together.remove(owner)
                    order.append(owner if count == 1 else "together")
                    if order.count("ben") == 3:
                        ben_done.set()
                return results.SENT

            return send

        with patch.dict(sending._PREPARE, {"email": prepare}):
            sending.send_due_deliveries()
        self.assertEqual(order, ["ben"] * 3 + ["anna"] * 3)
        self.assertEqual(Delivery.objects.filter(state="sent").count(), 6)

    def test_sign_of_life(self):
        with override_settings(USE_LOCAL_CACHE=False):
            self.assertIs(sending.sender_running(), False)
            sending.send_due_deliveries()
            self.assertIs(sending.sender_running(), True)
        with override_settings(USE_LOCAL_CACHE=True):
            self.assertIsNone(sending.sender_running())


class SMTPTests(OutboxTestCase):
    """Against a mail server on this machine, through Django's real SMTP backend."""

    def deliver(self, server, **options):
        port = server.port if server else 1
        mailers = {"default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {"host": "127.0.0.1", "port": port, "timeout": 5} | options,
        }}
        self.notify()
        with override_settings(MAILERS=mailers):
            self.send()
        return Delivery.objects.latest("pk")

    def test_the_own_server_may_be_local(self):
        server = start_smtp(self)
        delivery = self.deliver(server)
        self.assertEqual((delivery.state, delivery.error), ("sent", ""))
        self.assertIn(b"From: app@inventory.example\r\n", server.messages[0])
        self.assertIn(b"Auto-Submitted: auto-generated\r\n", server.messages[0])

    def test_refused_addresses(self):
        delivery = self.deliver(start_smtp(self, "550 unknown"))
        self.assertEqual((delivery.state, delivery.error, delivery.status_code), ("failed", "rejected", 550))
        delivery = self.deliver(start_smtp(self, "451 later"))
        self.assertEqual((delivery.state, delivery.error, delivery.status_code), ("pending", "rejected", 451))

    def test_wrong_login_and_no_server(self):
        delivery = self.deliver(start_smtp(self, wrong_login=True), username="a", password=CREDENTIAL)
        self.assertEqual((delivery.state, delivery.error), ("pending", "email_login_failed"))
        delivery = self.deliver(None)
        self.assertEqual((delivery.state, delivery.error), ("pending", "connection_failed"))

    def test_a_server_that_never_answers(self):
        with socket.create_server(("127.0.0.1", 0)) as silent, patch("modules.notifications.mail.SECONDS", 0.5):
            started = time.monotonic()
            delivery = self.deliver(None, port=silent.getsockname()[1])
        self.assertEqual((delivery.state, delivery.error), ("pending", "timed_out"))
        self.assertLess(time.monotonic() - started, 4)

    def test_no_address_or_server_configured(self):
        self.notify()
        with override_settings(EMAIL_CONFIGURED=False):
            self.send()
        self.assertEqual(Delivery.objects.get().error, "email_not_configured")
        CustomUser.objects.update(email=None)
        self.notify()
        self.send()
        self.assertEqual(Delivery.objects.latest("pk").error, "no_address")

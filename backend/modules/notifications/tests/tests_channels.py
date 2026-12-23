from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from account_auth.models import CustomUser, UserAPIKey
from modules.notify import get_notification_kinds
from openinvento.settings_utils import networks_env, smtp_mailer_env
from test_support import CREDENTIAL

from ..models import Channel, Delivery
from .tests_outbox import set_modules

URL = "/api/outbound-notifications/channels/"


@override_settings(EMAIL_CONFIGURED=True)
class ChannelTests(TestCase):
    def setUp(self):
        set_modules("notifications")
        self.anna = CustomUser.objects.create_user(username="anna", password=CREDENTIAL, email="anna@example.org")
        self.client.force_login(self.anna)

    def add(self, **values):
        return self.client.post(URL, {"type": "email", "name": "Email"} | values, content_type="application/json")

    def patch(self, pk, **values):
        return self.client.patch(f"{URL}{pk}/", values, content_type="application/json")

    def test_a_new_channel_starts_with_the_kinds_there_are(self):
        response = self.add()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["kinds"], ["date_reminder", "low_stock", "update_available"])
        self.assertIsNone(response.json()["last_delivery"])
        set_modules("notifications", "publicpage")
        listed = self.client.get(URL).json()
        self.assertIn({"kind": "publicpage", "module": "publicpage"}, listed["kinds"])
        self.assertNotIn("publicpage", listed["channels"][0]["kinds"])
        self.assertEqual(listed["email"], {"address": "anna@example.org", "problem": None})
        self.assertIsNone(listed["sender_running"])

    def test_change_and_delete(self):
        pk = self.add().json()["id"]
        response = self.patch(pk, kinds=["low_stock", "low_stock"], enabled=False, name="Mail")
        self.assertEqual(
            {key: response.json()[key] for key in ("kinds", "enabled", "name")},
            {"kinds": ["low_stock"], "enabled": False, "name": "Mail"},
        )
        self.assertEqual(self.patch(pk, kinds=["nonsense"]).status_code, 400)
        self.assertEqual(self.client.delete(f"{URL}{pk}/").status_code, 204)
        self.assertEqual(Channel.objects.count(), 0)

    def test_the_kinds_of_a_disabled_module_are_kept(self):
        self.assertIn("publicpage", {kind.kind for kind in get_notification_kinds()})
        pk = self.add(kinds=["publicpage"]).json()["id"]
        self.assertEqual(self.patch(pk, kinds=["publicpage", "low_stock"]).status_code, 200)

    def test_email_needs_a_server_and_an_address_and_exists_once(self):
        with override_settings(EMAIL_CONFIGURED=False):
            self.assertEqual(self.add().json()["code"], "email_not_configured")
            self.assertEqual(self.client.get(URL).json()["email"]["problem"], "email_not_configured")
        CustomUser.objects.update(email=None)
        self.client.force_login(CustomUser.objects.get())
        self.assertEqual(self.add().json()["code"], "account_without_email")
        CustomUser.objects.update(email="anna@example.org")
        self.assertEqual(self.add().status_code, 201)
        self.assertEqual(self.add().json()["code"], "channel_exists")

    def test_the_last_delivery_shows_up(self):
        channel = Channel.objects.create(user=self.anna, type="email", name="Email")
        values = {"channel": channel, "next_attempt_at": timezone.now()}
        Delivery.objects.create(**values, state="failed", attempts=1, error="rejected", status_code=550)
        Delivery.objects.create(**values)
        last = self.client.get(URL).json()["channels"][0]["last_delivery"]
        self.assertEqual((last["state"], last["error"], last["status_code"]), ("failed", "rejected", 550))
        self.assertNotIn("payload", last)

    def test_only_the_own_channels(self):
        ben = CustomUser.objects.create_user(username="ben", password=CREDENTIAL)
        channel = Channel.objects.create(user=ben, type="email", name="Email")
        self.assertEqual(self.client.get(URL).json()["channels"], [])
        self.assertEqual(self.patch(channel.pk, enabled=False).status_code, 404)
        self.assertEqual(self.client.delete(f"{URL}{channel.pk}/").status_code, 404)

    def test_not_with_an_api_key_or_without_a_login_or_while_disabled(self):
        _, key = UserAPIKey.objects.create_key(name="key", user=self.anna)
        self.client.logout()
        self.assertIn(self.client.get(URL).status_code, (401, 403))
        self.assertIn(self.client.get(URL, headers={"Authorization": f"Api-Key {key}"}).status_code, (401, 403))
        self.client.force_login(self.anna)
        set_modules()
        self.assertEqual(self.client.get(URL).status_code, 404)
        self.assertEqual(self.client.get("/api/notifications/").status_code, 200)


class SettingsTests(SimpleTestCase):
    def environment(self, **values):
        return patch.dict("os.environ", values)

    def test_the_mail_server(self):
        with self.environment(EMAIL_HOST="mail.example.org", EMAIL_PORT="587", EMAIL_USE_TLS="true", EMAIL_HOST_USER="a"):
            options = smtp_mailer_env()["OPTIONS"]
        self.assertEqual(
            (options["host"], options["port"], options["use_tls"], options["use_ssl"], options["username"]),
            ("mail.example.org", 587, True, False, "a"),
        )
        for values in ({"EMAIL_USE_TLS": "1", "EMAIL_USE_SSL": "1"}, {"EMAIL_PORT": "smtp"}, {"EMAIL_PORT": "0"}):
            with self.environment(**values), self.assertRaises(ImproperlyConfigured):
                smtp_mailer_env()

    def test_the_allowed_networks(self):
        with self.environment(NOTIFICATIONS_ALLOWED_NETWORKS="192.168.1.0/24, fd00::/8,"):
            self.assertEqual([str(network) for network in networks_env("NOTIFICATIONS_ALLOWED_NETWORKS")], ["192.168.1.0/24", "fd00::/8"])
        with self.environment(NOTIFICATIONS_ALLOWED_NETWORKS="192.168.1.5/24"), self.assertRaises(ImproperlyConfigured):
            networks_env("NOTIFICATIONS_ALLOWED_NETWORKS")

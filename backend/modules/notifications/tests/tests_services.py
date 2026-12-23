import email
import ipaddress
import logging
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from third_party_providers.secrets import encrypt_secret

from .. import services
from ..models import Channel, Delivery
from ..services import UnknownServiceError, describe_url
from .receivers import start_http, start_smtp
from .tests_outbox import OutboxTestCase

LOCAL = override_settings(NOTIFICATIONS_ALLOWED_NETWORKS=(ipaddress.ip_network("127.0.0.0/8"),))
SECRET = "SECRET-MARKER"  # nosec B105


class DescribeTests(SimpleTestCase):
    def test_only_the_service_and_the_host(self):
        for url, expected in (
            (f"ntfy://user:{SECRET}@ntfy.example.org/topic", ("ntfy", "ntfy.example.org")),
            (f"ntfy://{SECRET}", ("ntfy", "")),
            ("tgram://123456789:abcdefg_hijklmnop/12315544/", ("Telegram", "")),
            ("https://discord.com/api/webhooks/4174216298/JHMHI8qBe7bk2ZwO5U711o3dV_js", ("Discord", "")),
            (f"gotifys://gotify.example.org/{SECRET}", ("Gotify", "gotify.example.org")),
        ):
            self.assertEqual(describe_url(url), expected)

    def test_no_service_and_local_services(self):
        for url in ("", "nonsense", "https://example.org", "nonsense://x", "syslog://", "dbus://", "macosx://", "file:///etc"):
            with self.assertRaises(UnknownServiceError, msg=url):
                describe_url(url)


@LOCAL
class AppriseTests(OutboxTestCase):
    def deliver(self, url, **payload):
        Channel.objects.filter(pk=self.anna_channel.pk).update(type="apprise", url=encrypt_secret(url))
        self.notify(**payload)
        self.send()
        return Delivery.objects.latest("pk")

    def test_a_message(self):
        server = start_http(self)
        delivery = self.deliver(f"json://127.0.0.1:{server.port}/x", link="/app/articles/1")
        self.assertEqual((delivery.state, delivery.error), ("sent", ""))
        path, _, body = server.requests[0]
        self.assertEqual(path, "/x")
        self.assertIn(b'"title": "Screws"', body)
        self.assertIn(b"3 left\\n\\nhttps://inventory.example/app/articles/1", body)

    def test_a_refused_message_is_tried_again(self):
        server = start_http(self, 500, 200)
        delivery = self.deliver(f"json://127.0.0.1:{server.port}/x")
        self.assertEqual((delivery.state, delivery.error), ("pending", "not_accepted"))
        self.send()
        delivery.refresh_from_db()
        self.assertEqual((delivery.state, delivery.attempts), ("sent", 2))

    def test_text_stays_text_in_html(self):
        server = start_smtp(self)
        delivery = self.deliver(
            f"mailto://user:pw@example.org?smtp=127.0.0.1&port={server.port}&mode=insecure&to=anna@example.org&format=html",
            message="<a href='https://evil.example'>here</a>\nsecond",
        )
        self.assertEqual((delivery.state, delivery.error), ("sent", ""))
        parts = [part for part in email.message_from_bytes(server.messages[0]).walk() if part.get_content_type() == "text/html"]
        html = parts[0].get_payload(decode=True).decode()
        self.assertNotIn("<a href", html)
        self.assertIn("&lt;a", html)

    @override_settings(NOTIFICATIONS_ALLOWED_NETWORKS=())
    def test_private_addresses_are_never_reached(self):
        """Fails if a new version of Apprise sends from another thread, where the guard can't see it."""
        http, smtp = start_http(self), start_smtp(self)
        for url in (
            f"json://localhost:{http.port}/x", f"json://127.0.0.1:{http.port}/x", f"ntfy://127.0.0.1:{http.port}/topic",
            f"matrix://user:pw@127.0.0.1:{http.port}/%23room", f"gotify://127.0.0.1:{http.port}/token",
            f"mailto://user:pw@example.org?smtp=127.0.0.1&port={smtp.port}&mode=insecure",
            f"rsyslog://127.0.0.1:{http.port}/",
        ):
            delivery = self.deliver(url)
            self.assertEqual((delivery.state, delivery.error), ("failed", "target_not_allowed"), url)
        self.assertEqual((http.requests, smtp.messages), ([], []))

    def test_a_redirect_to_a_private_address(self):
        target = start_http(self)
        server = start_http(self, (307, {"Location": f"http://127.0.0.2:{target.port}/"}))
        with override_settings(NOTIFICATIONS_ALLOWED_NETWORKS=(ipaddress.ip_network("127.0.0.1/32"),)):
            delivery = self.deliver(f"json://127.0.0.1:{server.port}/x")
        self.assertEqual((len(server.requests), delivery.error), (1, "target_not_allowed"))
        self.assertEqual(target.requests, [])

    def test_files_of_the_server_stay_there(self):
        """Discord, Telegram, Slack and others can read a template from a path in the URL."""
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory, "template.json")
            template.write_text(f'{{"content": "{SECRET}"}}')
            with patch("requests.post") as post, patch("requests.request") as request:
                delivery = self.deliver(
                    f"discord://4174216298/JHMHI8qBe7bk2ZwO5U711o3dV_js?template={template}",
                )
        self.assertEqual((delivery.state, delivery.error), ("failed", "target_not_allowed"))
        self.assertNotIn(SECRET, str(post.mock_calls) + str(request.mock_calls))

    def test_a_slow_service_is_cut_off_whatever_the_url_says(self):
        server = start_http(self, "drip")
        with patch.object(services, "SECONDS", 0.7):
            delivery = self.deliver(f"json://127.0.0.1:{server.port}/x?rto=5000&cto=5000")
        self.assertEqual((delivery.state, delivery.error), ("pending", "timed_out"))
        service = services.open_service("json://example.org/x?rto=5000&cto=5000")
        self.assertEqual((service.socket_connect_timeout, service.socket_read_timeout), (5, 10))

    def test_secrets_stay_out_of_the_log(self):
        server = start_http(self, 500, 403)
        with self.assertLogs(level="DEBUG") as logs:
            logging.getLogger("test").debug("so that there is something")
            self.deliver(f"ntfy://user:{SECRET}@127.0.0.1:{server.port}/topic")
            self.deliver(f"json://127.0.0.1:{server.port}/{SECRET}")
            self.deliver(f"json://127.0.0.1:1/{SECRET}")
        self.assertGreaterEqual(len(server.requests), 2)
        self.assertNotIn(SECRET, "\n".join(logs.output))

    def test_after_a_new_secret_key(self):
        url = encrypt_secret("json://127.0.0.1/x")
        Channel.objects.update(type="apprise", url=url)
        self.notify()
        with override_settings(SECRET_KEY="another"):  # nosec B106
            self.send()
        self.assertEqual(Delivery.objects.get().error, "url_unreadable")

    def test_a_test_message_has_one_attempt(self):
        Channel.objects.update(type="apprise", url=encrypt_secret("json://127.0.0.1:1/x"), enabled=False)
        Delivery.objects.create(
            channel=self.anna_channel, kind=Delivery.TEST, payload={"title": "Test"}, next_attempt_at=timezone.now(),
        )
        self.send()
        delivery = Delivery.objects.get()
        self.assertEqual((delivery.state, delivery.attempts, delivery.error), ("failed", 1, "not_accepted"))

import hashlib
import hmac
import ipaddress
import json
from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from account_auth.models import CustomUser, UserAPIKey
from inventory.entry_events import ENTRY_EVENT_KINDS
from inventory.models import Inventory, InventoryEntry
from modules.module_settings import store_values
from test_support import CREDENTIAL, meanwhile

from .. import outbox, webhooks
from ..models import Channel, Delivery, Webhook
from ..webhooks import InvalidURLError, host_of
from .receivers import start_http
from .tests_outbox import KINDS, OutboxTestCase, set_modules
from .tests_services import LOCAL, SECRET


class URLTests(SimpleTestCase):
    def test_only_http_and_https(self):
        self.assertEqual(host_of(f"https://user:{SECRET}@Hooks.example.org:8443/{SECRET}?a=b"), "hooks.example.org")
        self.assertEqual(host_of("http://[::1]/x"), "::1")
        for url in ("", "example.org", "ftp://example.org", "file:///etc/passwd", "https://", "https://a b/", "http://a:99999/", "http://[x/"):
            with self.assertRaises(InvalidURLError, msg=url):
                host_of(url)


@LOCAL
class WebhookSendTests(OutboxTestCase):
    def setUp(self):
        super().setUp()
        Channel.objects.all().delete()
        self.entry = InventoryEntry.objects.create(inventory=self.inventory, name="Screws", type="article")

    def webhook(self, url, **values):
        webhook = Webhook(inventory=self.inventory, name="Hook", kinds=KINDS, **values)
        webhook.set_url(url)
        self.key = webhook.set_new_signing_key()
        webhook.save()
        return webhook

    def deliver(self, *answers, **values):
        server = start_http(self, *answers)
        self.webhook(f"http://127.0.0.1:{server.port}/hook?token={SECRET}", **values)
        self.notify(message="Contact: anna@example.org", entry=self.entry, link="/app/articles/1")
        self.send()
        return server, Delivery.objects.get()

    def test_the_request(self):
        server, delivery = self.deliver()
        self.assertEqual((delivery.state, delivery.status_code), ("sent", 200))
        path, headers, body = server.requests[0]
        self.assertEqual(path, f"/hook?token={SECRET}")
        data = json.loads(body)
        self.assertIn("T", data.pop("created_at"))
        self.assertEqual(data, {
            "delivery_id": str(delivery.uuid), "event": "low_stock",
            "inventory": {"id": str(self.inventory.uuid), "name": "Home"},
            "entry": {"id": str(self.entry.uuid), "identifier": self.entry.identifier, "name": "Screws", "type": "article"},
            "link": "https://inventory.example/app/articles/1",
        })
        self.assertEqual((headers["X-OpenInvento-Event"], headers["X-OpenInvento-Delivery"]), ("low_stock", str(delivery.uuid)))
        # Computed here the way a receiver does.
        expected = hmac.new(self.key.encode(), headers["X-OpenInvento-Timestamp"].encode() + b"." + body, hashlib.sha256)
        self.assertEqual(headers["X-OpenInvento-Signature"], f"sha256={expected.hexdigest()}")
        self.assertLess(abs(int(headers["X-OpenInvento-Timestamp"]) - timezone.now().timestamp()), 60)

    def test_one_request_for_several_members_and_none_for_a_new_one(self):
        ben, _ = self.user("ben")
        self.webhook("https://example.org")
        self.notify(self.anna, ben, source_key="a")
        self.assertEqual(Delivery.objects.filter(webhook__isnull=False).count(), 1)
        cleo, _ = self.user("cleo")
        self.notify(self.anna, ben, cleo, source_key="a")
        self.assertEqual(Delivery.objects.filter(webhook__isnull=False).count(), 1)

    def test_other_kinds_and_inventories_and_disabled_ones(self):
        self.webhook("https://example.org", enabled=False)
        other = self.webhook("https://example.org")
        other.inventory = Inventory.objects.create(name="Other")
        other.save()
        self.notify()
        self.notify(kind="date_reminder")
        self.notify(inventory=None)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_answers(self):
        for answer, state in ((204, "sent"), (500, "pending"), (429, "pending"), (408, "pending"), (404, "failed"), (410, "failed")):
            Webhook.objects.all().delete()
            _, delivery = self.deliver(answer)
            self.assertEqual((delivery.state, delivery.status_code), (state, answer))
            self.assertEqual(delivery.error, "" if state == "sent" else "rejected")

    def test_redirects_are_not_followed(self):
        target = start_http(self)
        _, delivery = self.deliver((307, {"Location": f"http://127.0.0.1:{target.port}/"}))
        self.assertEqual((delivery.state, delivery.status_code, target.requests), ("failed", 307, []))

    def test_a_slow_receiver(self):
        with patch.object(webhooks, "SECONDS", 0.5):
            _, delivery = self.deliver("drip")
        self.assertEqual((delivery.state, delivery.error), ("pending", "timed_out"))

    def test_an_address_that_is_not_allowed(self):
        with override_settings(NOTIFICATIONS_ALLOWED_NETWORKS=(ipaddress.ip_network("10.0.0.0/8"),)):
            server, delivery = self.deliver()
        self.assertEqual((delivery.state, delivery.error, server.requests), ("failed", "target_not_allowed", []))

    def test_nobody_listens(self):
        self.webhook("http://127.0.0.1:1/")
        self.notify()
        self.send()
        self.assertEqual(Delivery.objects.get().error, "connection_failed")

    def test_after_a_new_secret_key(self):
        self.webhook("http://127.0.0.1:1/")
        self.notify()
        with override_settings(SECRET_KEY="another"):  # nosec B106
            self.send()
        self.assertEqual(Delivery.objects.get().error, "url_unreadable")

    def test_too_many_become_one(self):
        self.webhook("https://example.org")
        with patch.object(outbox, "MAX_PER_HOUR_WEBHOOK", 2):
            for _ in range(5):
                self.notify()
        self.assertEqual(Delivery.objects.count(), 2)
        Delivery.objects.update(created_at=timezone.now() - timedelta(hours=2), state="sent")
        outbox.enqueue_summaries()
        payload = Delivery.objects.get(state="pending").payload
        self.assertEqual((payload["event"], payload["count"]), ("events_left_out", 3))

    def test_a_row_has_one_target(self):
        webhook = self.webhook("https://example.org")
        channel = Channel.objects.create(user=self.anna, type="email", name="Email")
        for targets in ({}, {"webhook": webhook, "channel": channel}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Delivery.objects.create(**targets, next_attempt_at=timezone.now())


class WebhookAPITests(OutboxTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.anna)
        self.url = f"/api/outbound-notifications/inventories/{self.inventory.uuid}/webhooks/"

    def add(self, **values):
        data = {"name": "Hook", "url": f"https://example.org/{SECRET}"} | values
        return self.client.post(self.url, data, content_type="application/json")

    def patch(self, pk, **values):
        return self.client.patch(f"{self.url}{pk}/", values, content_type="application/json")

    def test_no_new_webhooks_while_own_targets_are_switched_off(self):
        pk = self.add().json()["id"]
        store_values("notifications", {"allow_own_targets": False})
        self.assertFalse(self.client.get(self.url).json()["own_targets_allowed"])
        self.assertEqual(self.add().json()["code"], "own_targets_disabled")
        self.assertEqual(self.patch(pk, url="https://example.org/other").status_code, 403)
        self.assertEqual(self.patch(pk, name="Old").status_code, 200)

    def test_the_key_is_shown_once_and_the_url_never(self):
        response = self.add()
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertTrue(data["signing_key"].startswith("oi_whk_"))
        self.assertEqual((data["host"], data["needs_url"], data["kinds"]), ("example.org", False, ["date_reminder", "low_stock"]))
        listed = self.client.get(self.url)
        self.assertEqual(listed.json()["kinds"], [
            {"kind": kind, "module": None} for kind in ("low_stock", "date_reminder", *ENTRY_EVENT_KINDS)
        ])
        self.assertIsNone(listed.json()["webhooks"][0]["signing_key"])
        for answer in (response, listed, self.patch(data["id"], name="New", kinds=[])):
            self.assertNotIn(SECRET, answer.content.decode())

        changed = self.client.post(f"{self.url}{data['id']}/key/").json()["signing_key"]
        self.assertNotIn(changed, (None, data["signing_key"]))
        self.assertIsNone(self.patch(data["id"], url="https://example.com").json()["signing_key"])

    def test_a_new_name_keeps_a_new_key(self):
        pk = self.add().json()["id"]
        with meanwhile(lambda: Webhook.objects.update(signing_key="new key", suppressed=3)):
            self.patch(pk, name="New")
        hook = Webhook.objects.get()
        self.assertEqual((hook.name, hook.signing_key, hook.suppressed), ("New", "new key", 3))

    def test_a_new_url_after_a_new_secret_key_brings_a_new_signing_key(self):
        pk = self.add().json()["id"]
        Webhook.objects.update(url="gAAAAA", signing_key="gAAAAA")
        self.assertTrue(self.client.get(self.url).json()["webhooks"][0]["needs_url"])
        data = self.patch(pk, url="https://example.org").json()
        self.assertEqual((data["needs_url"], data["signing_key"][:7]), (False, "oi_whk_"))

    def test_errors(self):
        self.assertEqual(self.add(url="ftp://example.org").json()["code"], "invalid_webhook_url")
        self.assertEqual(self.client.post(self.url, {"name": "Hook"}, content_type="application/json").json()["code"], "parameter_required")
        self.assertEqual(self.add(kinds=["nonsense"]).status_code, 400)
        for _ in range(10):
            self.assertEqual(self.add().status_code, 201)
        self.assertEqual(self.add().json()["code"], "too_many_webhooks")

    def test_deliveries_and_sending_again(self):
        pk = self.add().json()["id"]
        test = self.client.post(f"{self.url}{pk}/test/")
        self.assertEqual((test.status_code, test.json()["kind"]), (201, "test"))
        deliveries = f"{self.url}{pk}/deliveries/"
        again = f"{deliveries}{test.json()['uuid']}/again/"
        self.assertEqual(self.client.post(again).status_code, 404)
        Delivery.objects.update(state="failed", finished_at=timezone.now(), error="rejected", status_code=500)
        new = self.client.post(again)
        self.assertEqual(new.status_code, 201)
        self.assertNotEqual(new.json()["uuid"], test.json()["uuid"])
        listed = self.client.get(deliveries).json()
        self.assertEqual([item["state"] for item in listed], ["pending", "failed"])
        self.assertNotIn("payload", listed[0])
        self.assertEqual(Delivery.objects.get(uuid=new.json()["uuid"]).payload["event"], "test")

    def test_only_members_with_a_session(self):
        pk = self.add().json()["id"]
        _, key = UserAPIKey.objects.create_key(name="key", user=self.anna)
        paths = [self.url, f"{self.url}{pk}/deliveries/"]
        self.client.logout()
        for path in paths:
            self.assertIn(self.client.get(path).status_code, (401, 403))
            self.assertIn(self.client.get(path, headers={"Authorization": f"Api-Key {key}"}).status_code, (401, 403))
        self.client.force_login(CustomUser.objects.create_user(username="ben", password=CREDENTIAL))
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.patch(pk, enabled=False).status_code, 404)
        self.assertEqual(self.client.post(f"{self.url}{pk}/key/").status_code, 404)
        self.client.force_login(self.anna)
        other = Inventory.objects.create(name="Other")
        self.anna.inventories.add(other)
        self.assertEqual(self.client.delete(self.url.replace(str(self.inventory.uuid), str(other.uuid)) + f"{pk}/").status_code, 404)
        set_modules()
        self.assertEqual(self.client.get(self.url).status_code, 404)


class EntryEventWebhookTests(OutboxTestCase):
    def setUp(self):
        super().setUp()
        self.area = InventoryEntry.objects.create(inventory=self.inventory, name="Garage", type="area")
        self.hook = self.webhook(self.inventory, ENTRY_EVENT_KINDS)
        self.client.force_login(self.anna)

    def webhook(self, inventory, kinds):
        webhook = Webhook(inventory=inventory, name="Hook", kinds=list(kinds))
        webhook.set_url("https://example.org")
        webhook.set_new_signing_key()
        webhook.save()
        return webhook

    def request(self, method, path, **data):
        response = getattr(self.client, method)(f"/api/entries/{path}", data, content_type="application/json")
        self.assertLess(response.status_code, 300, response.content)
        return response

    def create(self, name="Screws", entry_type="article"):
        values = {"inventory": str(self.inventory.pk), "name": name, "type": entry_type, "parent": str(self.area.pk)}
        return InventoryEntry.objects.get(pk=self.request("post", "", **values).json()["uuid"])

    def payloads(self, webhook=None):
        """What waits to be sent, the oldest first."""
        deliveries = Delivery.objects.filter(webhook=webhook or self.hook).order_by("pk")
        return [(delivery.kind, delivery.payload["entry"]["name"], delivery.payload["link"]) for delivery in deliveries]

    def test_all_events(self):
        entry = self.create()
        link = f"https://inventory.example/app/articles/{entry.pk}"
        self.request("patch", f"{entry.pk}/", name="Bolts")
        self.request("patch", f"{entry.pk}/", quantity=9)
        self.request("patch", f"{entry.pk}/", parent=None)
        self.request("delete", f"{entry.pk}/")
        self.assertEqual(self.payloads(), [
            ("entry_created", "Screws", link), ("entry_updated", "Bolts", link), ("entry_quantity_changed", "Bolts", link),
            ("entry_moved", "Bolts", link), ("entry_deleted", "Bolts", ""),
        ])
        # The entry and no values, as for notifications.
        self.assertEqual(
            set(Delivery.objects.first().payload), {"event", "created_at", "inventory", "entry", "link"},
        )
        self.assertEqual(Delivery.objects.first().payload["entry"]["id"], str(entry.pk))

    def test_attachments_say_nothing_but_that_the_entry_changed(self):
        entry = self.create()
        Delivery.objects.all().delete()
        response = self.client.post(f"/api/article-attachments/?entry={entry.pk}", {
            "link": "https://example.org/private", "name": "Invoice Jane Doe",
        })
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.payloads(), [("entry_updated", "Screws", f"https://inventory.example/app/articles/{entry.pk}")])
        payload = Delivery.objects.get().payload
        self.assertEqual(set(payload), {"event", "created_at", "inventory", "entry", "link"})
        for private in ("Jane", "private"):
            self.assertNotIn(private, json.dumps(payload))

    def test_links_to_places(self):
        shelf, box = self.create("Rack", "shelf"), self.create("Box", "box")
        self.assertEqual([link.rpartition("/app/")[2] for _, _, link in self.payloads()], [
            f"shelves/{shelf.pk}", f"boxes/{box.pk}",
        ])
        self.assertEqual(outbox.entry_link(self.area), f"/app/areas/{self.area.pk}")

    def test_only_for_webhooks_that_want_them_and_never_for_people(self):
        self.anna_channel.kinds = [*KINDS, *ENTRY_EVENT_KINDS]
        self.anna_channel.save()
        self.hook.kinds = ["entry_deleted"]
        self.hook.save()
        entry = self.create()
        self.assertFalse(Delivery.objects.exists())
        self.request("delete", f"{entry.pk}/")
        self.assertEqual([delivery.webhook for delivery in Delivery.objects.all()], [self.hook])

    def test_nothing_while_the_module_is_disabled(self):
        set_modules()
        self.create()
        self.assertFalse(Delivery.objects.exists())

    def test_the_old_inventory_does_not_learn_where_an_entry_went(self):
        entry = self.create()
        other = Inventory.objects.create(name="Club")
        self.anna.inventories.add(other)
        other_hook = self.webhook(other, ENTRY_EVENT_KINDS)
        Delivery.objects.all().delete()
        self.request("patch", f"{entry.pk}/", inventory=str(other.pk), parent=None)
        [(kind, _, link)] = self.payloads()
        self.assertEqual((kind, link), ("entry_moved", ""))
        self.assertNotIn("Club", str(Delivery.objects.get(webhook=self.hook).payload))
        self.assertEqual(self.payloads(other_hook)[0][0], "entry_moved")

    def test_a_deleted_inventory_leaves_nothing_behind(self):
        self.create()
        self.inventory.delete()
        self.assertFalse(Delivery.objects.exists())

    def test_offered_for_webhooks_only_and_off_in_a_new_one(self):
        url = f"/api/outbound-notifications/inventories/{self.inventory.pk}/webhooks/"
        offered = [kind["kind"] for kind in self.client.get(url).json()["kinds"]]
        self.assertEqual(offered[-len(ENTRY_EVENT_KINDS):], list(ENTRY_EVENT_KINDS))
        created = self.client.post(url, {"name": "New", "url": "https://example.org"}, content_type="application/json")
        self.assertFalse(set(created.json()["kinds"]) & set(ENTRY_EVENT_KINDS))
        changed = self.client.patch(
            f"{url}{created.json()['id']}/", {"kinds": ["entry_moved"]}, content_type="application/json",
        )
        self.assertEqual(changed.json()["kinds"], ["entry_moved"])
        channels = "/api/outbound-notifications/channels/"
        self.assertFalse({kind["kind"] for kind in self.client.get(channels).json()["kinds"]} & set(ENTRY_EVENT_KINDS))
        refused = self.client.patch(
            f"{channels}{self.anna_channel.pk}/", {"kinds": ["entry_moved"]}, content_type="application/json",
        )
        self.assertEqual(refused.status_code, 400)

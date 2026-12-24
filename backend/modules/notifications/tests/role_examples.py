"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from django.utils import timezone

from account_auth.tests.tests_role_routes import Case

from ..models import Delivery, Webhook

WITHOUT_ROLE = {
    "ChannelListView": "own channels",
    "ChannelDetailView": "own channels",
    "ChannelTestView": "own channels",
    "ChannelDeliveryView": "own channels",
}


def set_up(world):
    world.webhook = Webhook(inventory=world.inventory, name="Hook", kinds=["low_stock"])
    world.webhook.set_url("https://hooks.example.org/")
    world.webhook.set_new_signing_key()
    world.webhook.save()
    now = timezone.now()
    world.delivery = Delivery.objects.create(
        webhook=world.webhook, inventory=world.inventory, kind="low_stock", state=Delivery.State.SENT,
        next_attempt_at=now, finished_at=now,
    )


def cases(world, user):
    webhooks = f"/api/outbound-notifications/inventories/{world.inventory.pk}/webhooks/"
    one = f"{webhooks}{world.webhook.pk}/"
    new = {"name": "New", "url": "https://hooks.example.org/new", "kinds": ["low_stock"]}
    return {
        "WebhookListView.GET": Case("admin", "get", webhooks),
        "WebhookListView.POST": Case("admin", "post", webhooks, new),
        "WebhookDetailView.PATCH": Case("admin", "patch", one, {"name": "Other"}),
        "WebhookDetailView.DELETE": Case("admin", "delete", one),
        "WebhookKeyView.POST": Case("admin", "post", f"{one}key/"),
        "WebhookTestView.POST": Case("admin", "post", f"{one}test/"),
        "WebhookDeliveryListView.GET": Case("admin", "get", f"{one}deliveries/"),
        "WebhookDeliveryAgainView.POST": Case("admin", "post", f"{one}deliveries/{world.delivery.uuid}/again/"),
    }

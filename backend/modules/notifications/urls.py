from django.urls import path

from . import views

_WEBHOOKS = "inventories/<uuid:inventory_uuid>/webhooks/"

urlpatterns = [
    path("channels/", views.ChannelListView.as_view(), name="notification-channels"),
    path("channels/<int:channel_id>/", views.ChannelDetailView.as_view(), name="notification-channel"),
    path("channels/<int:channel_id>/test/", views.ChannelTestView.as_view(), name="notification-channel-test"),
    path(
        "channels/<int:channel_id>/deliveries/<uuid:delivery_uuid>/", views.ChannelDeliveryView.as_view(),
        name="notification-channel-delivery",
    ),
    path(_WEBHOOKS, views.WebhookListView.as_view(), name="webhooks"),
    path(f"{_WEBHOOKS}<int:webhook_id>/", views.WebhookDetailView.as_view(), name="webhook"),
    path(f"{_WEBHOOKS}<int:webhook_id>/key/", views.WebhookKeyView.as_view(), name="webhook-key"),
    path(f"{_WEBHOOKS}<int:webhook_id>/test/", views.WebhookTestView.as_view(), name="webhook-test"),
    path(f"{_WEBHOOKS}<int:webhook_id>/deliveries/", views.WebhookDeliveryListView.as_view(), name="webhook-deliveries"),
    path(
        f"{_WEBHOOKS}<int:webhook_id>/deliveries/<uuid:delivery_uuid>/again/", views.WebhookDeliveryAgainView.as_view(),
        name="webhook-delivery-again",
    ),
]

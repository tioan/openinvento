from django.urls import path

from .views import (
    ChannelDeliveryView,
    ChannelDetailView,
    ChannelListView,
    ChannelTestView,
)

urlpatterns = [
    path("channels/", ChannelListView.as_view(), name="notification-channels"),
    path("channels/<int:channel_id>/", ChannelDetailView.as_view(), name="notification-channel"),
    path("channels/<int:channel_id>/test/", ChannelTestView.as_view(), name="notification-channel-test"),
    path(
        "channels/<int:channel_id>/deliveries/<uuid:delivery_uuid>/", ChannelDeliveryView.as_view(),
        name="notification-channel-delivery",
    ),
]

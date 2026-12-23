from django.urls import path

from .views import ChannelDetailView, ChannelListView

urlpatterns = [
    path("channels/", ChannelListView.as_view(), name="notification-channels"),
    path("channels/<int:channel_id>/", ChannelDetailView.as_view(), name="notification-channel"),
]

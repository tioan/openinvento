from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    CalendarFeedView,
    CalendarView,
    ICalFeedView,
    LoanSettingsView,
    LoanViewSet,
    ReservationViewSet,
)

router = DefaultRouter()
# Before the loans: their detail route /<id>/ would match these paths too.
router.register("reservations", ReservationViewSet, basename="reservation")
router.register("", LoanViewSet, basename="loan")
urlpatterns = [
    path("settings/<uuid:inventory_uuid>/", LoanSettingsView.as_view(), name="loan-settings"),
    path("calendar/<uuid:inventory_uuid>/", CalendarView.as_view(), name="loan-calendar"),
    path("feed/<uuid:inventory_uuid>/", CalendarFeedView.as_view(), name="loan-feed"),
    # Public: the secret token is all it asks for, calendar apps can't sign in.
    path("ical/<str:token>.ics", ICalFeedView.as_view(), name="loan-ical"),
    *router.urls,
]

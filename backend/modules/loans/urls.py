from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import LoanSettingsView, LoanViewSet, ReservationViewSet

router = DefaultRouter()
# Before the loans: their detail route /<id>/ would match these paths too.
router.register("reservations", ReservationViewSet, basename="reservation")
router.register("", LoanViewSet, basename="loan")
urlpatterns = [
    path("settings/<uuid:inventory_uuid>/", LoanSettingsView.as_view(), name="loan-settings"),
    *router.urls,
]

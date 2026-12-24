from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import PrinterAdministrationViewSet, PrintersView, PrintJobViewSet

router = DefaultRouter()
router.register("jobs", PrintJobViewSet, basename="print-job")
router.register("administration/printers", PrinterAdministrationViewSet, basename="label-printer-administration")

urlpatterns = [
    path("printers/", PrintersView.as_view(), name="label-printers"),
    *router.urls,
]

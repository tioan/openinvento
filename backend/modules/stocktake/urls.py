from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import EntryChecksView, StocktakeViewSet

router = DefaultRouter()
router.register("stocktakes", StocktakeViewSet, basename="stocktake")

urlpatterns = [
    path("entries/<uuid:entry_uuid>/", EntryChecksView.as_view(), name="stocktake-entry"),
    *router.urls,
]

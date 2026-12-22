from django.urls import path

from .views import (
    EntryView,
    OfferListView,
    SaleListView,
    SellView,
    SettingsView,
    UndoSaleView,
)

urlpatterns = [
    path("inventories/<uuid:inventory_uuid>/", SettingsView.as_view(), name="sales-settings"),
    path("inventories/<uuid:inventory_uuid>/offers/", OfferListView.as_view(), name="sales-offers"),
    path("inventories/<uuid:inventory_uuid>/sales/", SaleListView.as_view(), name="sales-sales"),
    path("entries/<uuid:entry_uuid>/", EntryView.as_view(), name="sales-entry"),
    path("entries/<uuid:entry_uuid>/sell/", SellView.as_view(), name="sales-sell"),
    path("sales/<int:sale_id>/undo/", UndoSaleView.as_view(), name="sales-undo"),
]

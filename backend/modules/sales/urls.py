from django.urls import path

from .views import (
    EntryView,
    HoldsView,
    HoldView,
    OfferListView,
    SaleListView,
    SellHoldView,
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
    path("entries/<uuid:entry_uuid>/holds/", HoldsView.as_view(), name="sales-holds"),
    path("holds/<int:hold_id>/", HoldView.as_view(), name="sales-hold"),
    path("holds/<int:hold_id>/sell/", SellHoldView.as_view(), name="sales-hold-sell"),
    path("sales/<int:sale_id>/undo/", UndoSaleView.as_view(), name="sales-undo"),
]

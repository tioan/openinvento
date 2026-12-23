from django.urls import path

from .views import (
    EntryView,
    LineListView,
    LinePieceListView,
    LinePieceView,
    LineView,
    PurchaseListView,
    PurchaseView,
    ReceiptListView,
    ReceiptView,
    ReturnListView,
    ReturnView,
    SettingsView,
    TakeOverView,
    TransferView,
)

urlpatterns = [
    path("inventories/<uuid:inventory_uuid>/", SettingsView.as_view(), name="purchases-settings"),
    path("inventories/<uuid:inventory_uuid>/transfer/", TransferView.as_view(), name="purchases-transfer"),
    path("inventories/<uuid:inventory_uuid>/take-over/", TakeOverView.as_view(), name="purchases-take-over"),
    path("inventories/<uuid:inventory_uuid>/purchases/", PurchaseListView.as_view(), name="purchases-list"),
    path("purchases/<uuid:purchase_uuid>/", PurchaseView.as_view(), name="purchases-purchase"),
    path("purchases/<uuid:purchase_uuid>/lines/", LineListView.as_view(), name="purchases-lines"),
    path("purchases/<uuid:purchase_uuid>/receipts/", ReceiptListView.as_view(), name="purchases-receipts"),
    path("lines/<int:line_id>/", LineView.as_view(), name="purchases-line"),
    path("lines/<int:line_id>/returns/", ReturnListView.as_view(), name="purchases-returns"),
    path("lines/<int:line_id>/pieces/", LinePieceListView.as_view(), name="purchases-line-pieces"),
    path("pieces/<int:piece_id>/", LinePieceView.as_view(), name="purchases-piece"),
    path("returns/<int:return_id>/", ReturnView.as_view(), name="purchases-return"),
    path("receipts/<uuid:receipt_uuid>/", ReceiptView.as_view(), name="purchases-receipt"),
    path("entries/<uuid:entry_uuid>/", EntryView.as_view(), name="purchases-entry"),
]

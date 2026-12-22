from django.urls import path

from .public import PublicImageView, PublicSalesView
from .purchase_requests import (
    AcceptView,
    AskView,
    DeclineItemView,
    DeclineView,
    RequestListView,
    RequestStatusView,
    RequestView,
)
from .view_counts import CountView
from .views import (
    EntryView,
    HoldsView,
    HoldView,
    KitHoldsView,
    KitListView,
    KitView,
    NewLinkView,
    OfferListView,
    PublicLinkView,
    SaleListView,
    SellHoldView,
    SellKitView,
    SellView,
    SettingsView,
    TakeOverView,
    TransferView,
    UndoSaleView,
    ViewCountsView,
)

urlpatterns = [
    path("inventories/<uuid:inventory_uuid>/", SettingsView.as_view(), name="sales-settings"),
    path("inventories/<uuid:inventory_uuid>/public/", PublicLinkView.as_view(), name="sales-public"),
    path("inventories/<uuid:inventory_uuid>/public/new-link/", NewLinkView.as_view(), name="sales-new-link"),
    path("inventories/<uuid:inventory_uuid>/transfer/", TransferView.as_view(), name="sales-transfer"),
    path("inventories/<uuid:inventory_uuid>/take-over/", TakeOverView.as_view(), name="sales-take-over"),
    path("inventories/<uuid:inventory_uuid>/offers/", OfferListView.as_view(), name="sales-offers"),
    path("inventories/<uuid:inventory_uuid>/sales/", SaleListView.as_view(), name="sales-sales"),
    path("inventories/<uuid:inventory_uuid>/kits/", KitListView.as_view(), name="sales-kits"),
    path("inventories/<uuid:inventory_uuid>/requests/", RequestListView.as_view(), name="sales-requests"),
    path("inventories/<uuid:inventory_uuid>/requests/decline-item/", DeclineItemView.as_view(), name="sales-decline-item"),
    path("inventories/<uuid:inventory_uuid>/views/", ViewCountsView.as_view(), name="sales-views"),
    path("requests/<uuid:request_uuid>/", RequestView.as_view(), name="sales-request"),
    path("requests/<uuid:request_uuid>/accept/", AcceptView.as_view(), name="sales-request-accept"),
    path("requests/<uuid:request_uuid>/decline/", DeclineView.as_view(), name="sales-request-decline"),
    path("entries/<uuid:entry_uuid>/", EntryView.as_view(), name="sales-entry"),
    path("entries/<uuid:entry_uuid>/sell/", SellView.as_view(), name="sales-sell"),
    path("entries/<uuid:entry_uuid>/holds/", HoldsView.as_view(), name="sales-holds"),
    path("kits/<int:kit_id>/", KitView.as_view(), name="sales-kit"),
    path("kits/<int:kit_id>/sell/", SellKitView.as_view(), name="sales-kit-sell"),
    path("kits/<int:kit_id>/holds/", KitHoldsView.as_view(), name="sales-kit-holds"),
    path("holds/<int:hold_id>/", HoldView.as_view(), name="sales-hold"),
    path("holds/<int:hold_id>/sell/", SellHoldView.as_view(), name="sales-hold-sell"),
    path("sales/<int:sale_id>/undo/", UndoSaleView.as_view(), name="sales-undo"),
    # Public: the token of the link to an inventory's sales page.
    path("public/<str:token>/", PublicSalesView.as_view(), name="sales-public-page"),
    path("public/<str:token>/offers/<uuid:public_id>/image/", PublicImageView.as_view(), name="sales-public-image"),
    path("public/<str:token>/offers/<uuid:public_id>/photos/<uuid:photo_id>/", PublicImageView.as_view(), name="sales-public-photo"),
    path("public/<str:token>/views/", CountView.as_view(), name="sales-public-views"),
    path("public/<str:token>/requests/", AskView.as_view(), name="sales-public-requests"),
    # The token of a visitor's private link to a request.
    path("public-requests/<str:token>/", RequestStatusView.as_view(), name="sales-public-request"),
]

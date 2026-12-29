from django.urls import path
from rest_framework.routers import DefaultRouter

from .administration import CollectionAdministrationView, CollectionOwnerView
from .public import (
    PublicCollectionView,
    PublicCoverView,
    PublicEntryBusyView,
    PublicEntryImageView,
    PublicEntryRequestView,
    PublicKitBusyView,
    PublicRequestStatusView,
    PublicRequestsView,
)
from .views import CollectionViewSet

router = DefaultRouter()
router.register("", CollectionViewSet, basename="collection")

urlpatterns = [
    # Public: the token of a collection's public link.
    path("public/<str:token>/", PublicCollectionView.as_view(), name="collection-public-view"),
    path("public/<str:token>/requests/", PublicRequestsView.as_view(), name="collection-public-requests"),
    path("public/<str:token>/cover/", PublicCoverView.as_view(), name="collection-public-cover"),
    path("public/<str:token>/entries/<uuid:public_id>/image/", PublicEntryImageView.as_view(),
         name="collection-public-entry-image"),
    path("public/<str:token>/entries/<uuid:public_id>/photos/<uuid:photo_id>/", PublicEntryImageView.as_view(),
         name="collection-public-entry-photo"),
    path("public/<str:token>/entries/<uuid:public_id>/requests/", PublicEntryRequestView.as_view(),
         name="collection-public-entry-request"),
    path("public/<str:token>/entries/<uuid:public_id>/busy/", PublicEntryBusyView.as_view(),
         name="collection-public-entry-busy"),
    path("public/<str:token>/kits/<uuid:public_id>/busy/", PublicKitBusyView.as_view(), name="collection-public-kit-busy"),
    # The token of a visitor's private link to their request.
    path("public-requests/<str:token>/", PublicRequestStatusView.as_view(), name="collection-public-request"),
    # For instance administrators. Before the router, which would take the word for the id of a collection.
    path("administration/", CollectionAdministrationView.as_view(), name="collection-administration"),
    path("administration/<uuid:uuid>/owner/", CollectionOwnerView.as_view(), name="collection-administration-owner"),
    *router.urls,
]

from django.urls import path
from rest_framework.routers import DefaultRouter

from .lending_notes import EntryLendingNoteView, InventoryLendingNotesView
from .request_views import ReservationRequestViewSet
from .views import (
    ApplicableChecklistView,
    CalendarFeedView,
    CalendarView,
    ChecklistViewSet,
    EntryLoansView,
    ICalFeedView,
    KitViewSet,
    LoanPhotoView,
    LoanSettingsView,
    LoanViewSet,
    ProblemViewSet,
    ReservationViewSet,
    ReturnKitView,
)

router = DefaultRouter()
# Before the loans: their detail route /<id>/ would match these paths too.
router.register("reservations", ReservationViewSet, basename="reservation")
router.register("requests", ReservationRequestViewSet, basename="reservation-request")
router.register("checklists", ChecklistViewSet, basename="checklist")
router.register("problems", ProblemViewSet, basename="problem")
router.register("kits", KitViewSet, basename="kit")
router.register("", LoanViewSet, basename="loan")
urlpatterns = [
    path("entries/<uuid:entry_uuid>/", EntryLoansView.as_view(), name="entry-loans"),
    path("entries/<uuid:entry_uuid>/notes/", EntryLendingNoteView.as_view(), name="entry-lending-note"),
    path("notes/<uuid:inventory_uuid>/", InventoryLendingNotesView.as_view(), name="lending-notes"),
    path("settings/<uuid:inventory_uuid>/", LoanSettingsView.as_view(), name="loan-settings"),
    path("checklists/applicable/", ApplicableChecklistView.as_view(), name="checklist-applicable"),
    path("kit-loans/<int:kit_loan_id>/return/", ReturnKitView.as_view(), name="kit-loan-return"),
    path("photos/<int:pk>/", LoanPhotoView.as_view(), name="loan-photo"),
    path("calendar/<uuid:inventory_uuid>/", CalendarView.as_view(), name="loan-calendar"),
    path("feed/<uuid:inventory_uuid>/", CalendarFeedView.as_view(), name="loan-feed"),
    # Public: the secret token is all it asks for, calendar apps can't sign in.
    path("ical/<str:token>.ics", ICalFeedView.as_view(), name="loan-ical"),
    *router.urls,
]

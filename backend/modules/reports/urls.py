from django.urls import path

from .views import (
    DuplicateEntriesView,
    ExpiringEntriesView,
    IncompleteEntriesView,
    UnusedEntriesView,
)

urlpatterns = [
    path("incomplete/", IncompleteEntriesView.as_view(), name="report-incomplete"),
    path("unused/", UnusedEntriesView.as_view(), name="report-unused"),
    path("duplicates/", DuplicateEntriesView.as_view(), name="report-duplicates"),
    path("expiring/", ExpiringEntriesView.as_view(), name="report-expiring"),
]

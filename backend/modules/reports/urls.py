from django.urls import path

from .views import IncompleteEntriesView

urlpatterns = [path("incomplete/", IncompleteEntriesView.as_view(), name="report-incomplete")]

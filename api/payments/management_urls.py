from django.urls import path

from . import views

app_name = "payments_management"

urlpatterns = [
    path(
        "settings/",
        views.ManagementPaymentSettingsView.as_view(),
        name="settings",
    ),
    path(
        "attempts/",
        views.ManagementPaymentAttemptListView.as_view(),
        name="attempts",
    ),
    path(
        "incidents/",
        views.ManagementPaymentIncidentListView.as_view(),
        name="incidents",
    ),
]

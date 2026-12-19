from django.urls import path

from . import views

app_name = "shipping_management"

urlpatterns = [
    path(
        "settings/",
        views.ManagementShippingSettingsView.as_view(),
        name="settings",
    ),
    path(
        "origin/",
        views.ManagementShippingOriginView.as_view(),
        name="origin",
    ),
    path(
        "boxes/",
        views.ManagementDispatchBoxListView.as_view(),
        name="boxes",
    ),
    path(
        "boxes/<int:box_id>/",
        views.ManagementDispatchBoxDetailView.as_view(),
        name="box",
    ),
]

from django.urls import path

from . import views

app_name = "listings_management"

urlpatterns = [
    path("", views.ManagementListingListView.as_view(), name="list"),
    path("kits/", views.ManagementKitListView.as_view(), name="kit_list"),
    path(
        "kits/operations/<uuid:operation_id>/",
        views.ManagementKitOperationView.as_view(),
        name="kit_operation",
    ),
    path(
        "kits/operations/<uuid:operation_id>/confirm/",
        views.ManagementKitOperationConfirmView.as_view(),
        name="kit_operation_confirm_create",
    ),
    path(
        "kits/<str:listing_id>/operations/<uuid:operation_id>/confirm/",
        views.ManagementKitOperationConfirmView.as_view(),
        name="kit_operation_confirm_update",
    ),
    path(
        "kits/<str:listing_id>/actions/<str:action>/operations/"
        "<uuid:operation_id>/confirm/",
        views.ManagementKitActionConfirmView.as_view(),
        name="kit_action_confirm",
    ),
    path(
        "kits/<int:listing_id>/publish/",
        views.ManagementKitActionView.as_view(action="publish"),
        name="kit_publish",
    ),
    path(
        "kits/<int:listing_id>/pause/",
        views.ManagementKitActionView.as_view(action="pause"),
        name="kit_pause",
    ),
    path(
        "kits/<int:listing_id>/resume/",
        views.ManagementKitActionView.as_view(action="resume"),
        name="kit_resume",
    ),
    path(
        "kits/<int:listing_id>/end/",
        views.ManagementKitActionView.as_view(action="end"),
        name="kit_end",
    ),
    path(
        "kits/<int:listing_id>/image/",
        views.ManagementKitImageView.as_view(),
        name="kit_image",
    ),
    path(
        "kits/<int:listing_id>/",
        views.ManagementKitDetailView.as_view(),
        name="kit_detail",
    ),
    path(
        "operations/<uuid:operation_id>/",
        views.ManagementListingOperationView.as_view(),
        name="operation",
    ),
    path(
        "<int:listing_id>/",
        views.ManagementListingDetailView.as_view(),
        name="detail",
    ),
    path(
        "<int:listing_id>/publish/",
        views.ManagementListingActionView.as_view(action="publish"),
        name="publish",
    ),
    path(
        "<int:listing_id>/pause/",
        views.ManagementListingActionView.as_view(action="pause"),
        name="pause",
    ),
    path(
        "<int:listing_id>/resume/",
        views.ManagementListingActionView.as_view(action="resume"),
        name="resume",
    ),
    path(
        "<int:listing_id>/republish/",
        views.ManagementListingActionView.as_view(action="republish"),
        name="republish",
    ),
    path(
        "<int:listing_id>/end/",
        views.ManagementListingActionView.as_view(action="end"),
        name="end",
    ),
]

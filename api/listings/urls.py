from django.urls import path

from . import views

app_name = "listings"

urlpatterns = [
    path("", views.PublicListingListView.as_view(), name="list"),
    path(
        "<slug:slug>/",
        views.PublicListingDetailView.as_view(),
        name="detail",
    ),
]

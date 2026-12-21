from django.urls import path

from . import views

app_name = "listings"

urlpatterns = [
    path("", views.PublicListingListView.as_view(), name="list"),
    path(
        "by-id/<int:listing_id>/",
        views.PublicListingDetailByIDView.as_view(),
        name="detail_by_id",
    ),
    path(
        "<slug:slug>/image/",
        views.PublicListingProductImageView.as_view(),
        name="product_image",
    ),
    path(
        "<slug:slug>/variants/<int:variant_id>/image/",
        views.PublicListingVariantImageView.as_view(),
        name="variant_image",
    ),
    path(
        "<slug:slug>/",
        views.PublicListingDetailView.as_view(),
        name="detail",
    ),
]

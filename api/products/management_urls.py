from django.urls import path

from . import views

app_name = "products_management"

urlpatterns = [
    path("", views.ManagementProductListView.as_view(), name="list"),
    path(
        "<int:product_id>/",
        views.ManagementProductDetailView.as_view(),
        name="detail",
    ),
    path(
        "<int:product_id>/variants/",
        views.ManagementVariantListView.as_view(),
        name="variants",
    ),
    path(
        "<int:product_id>/variants/<int:variant_id>/",
        views.ManagementVariantDetailView.as_view(),
        name="variant",
    ),
    path(
        "<int:product_id>/variants/<int:variant_id>/movements/",
        views.ManagementMovementView.as_view(),
        name="movements",
    ),
    path(
        "<int:product_id>/image/",
        views.ManagementProductImageView.as_view(),
        name="image",
    ),
    path(
        "<int:product_id>/images/",
        views.ManagementProductGalleryView.as_view(),
        name="gallery",
    ),
    path(
        "<int:product_id>/images/<int:asset_id>/",
        views.ManagementProductGalleryImageView.as_view(),
        name="gallery_image",
    ),
    path(
        "<int:product_id>/variants/<int:variant_id>/image/",
        views.ManagementVariantImageView.as_view(),
        name="variant_image",
    ),
]

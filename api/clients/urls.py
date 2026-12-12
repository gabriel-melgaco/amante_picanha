from django.urls import path

from . import views

app_name = "clients"

urlpatterns = [
    path("me/", views.MeView.as_view(), name="me"),
    path(
        "me/confirm/",
        views.ConfirmProfileView.as_view(),
        name="confirm-profile",
    ),
    path(
        "addresses/",
        views.AddressListCreateView.as_view(),
        name="addresses",
    ),
    path(
        "addresses/<int:address_id>/",
        views.AddressDetailView.as_view(),
        name="address-detail",
    ),
    path(
        "postal-codes/<str:postal_code>/",
        views.PostalCodeLookupView.as_view(),
        name="postal-code",
    ),
    path(
        "pre-checkout/review/",
        views.PreCheckoutReviewView.as_view(),
        name="pre-checkout-review",
    ),
    path("readiness/", views.ReadinessView.as_view(), name="readiness"),
]

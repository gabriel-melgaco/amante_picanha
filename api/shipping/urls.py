from django.urls import path

from . import quote_views

app_name = "shipping"

urlpatterns = [
    path(
        "quotes/",
        quote_views.ShippingQuoteListCreateView.as_view(),
        name="quote_list",
    ),
    path(
        "quotes/estimate/",
        quote_views.ShippingQuoteEstimateView.as_view(),
        name="quote_estimate",
    ),
    path(
        "quotes/<str:quote_id>/",
        quote_views.ShippingQuoteDetailView.as_view(),
        name="quote_detail",
    ),
]

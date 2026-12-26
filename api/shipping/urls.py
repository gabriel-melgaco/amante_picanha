from django.urls import path

from . import quote_views, webhook_views

app_name = "shipping"

urlpatterns = [
    path(
        "webhooks/melhor-envio/",
        webhook_views.MelhorEnvioWebhookView.as_view(),
        name="melhor_envio_webhook",
    ),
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

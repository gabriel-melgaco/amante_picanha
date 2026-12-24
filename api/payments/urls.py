from django.urls import path

from . import views

app_name = "payments"

urlpatterns = [
    path("config/", views.PaymentConfigView.as_view(), name="config"),
    path(
        "webhooks/mercado-pago/",
        views.PaymentWebhookView.as_view(),
        name="mercado_pago_webhook",
    ),
]

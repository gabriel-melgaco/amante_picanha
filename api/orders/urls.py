from django.urls import path

from payments import views as payment_views

from . import views

app_name = "orders"

urlpatterns = [
    path("", views.OrderListCreateView.as_view(), name="list"),
    path("<str:order_id>/", views.OrderDetailView.as_view(), name="detail"),
    path(
        "<str:order_id>/cancel/",
        views.OrderCancelView.as_view(),
        name="cancel",
    ),
    path(
        "<str:order_id>/payment-options/",
        payment_views.OrderPaymentOptionsView.as_view(),
        name="payment_options",
    ),
    path(
        "<str:order_id>/payments/",
        payment_views.OrderPaymentAttemptCreateView.as_view(),
        name="payment_attempts",
    ),
    path(
        "<str:order_id>/payments/operations/<str:operation_id>/",
        payment_views.OrderPaymentOperationRecoveryView.as_view(),
        name="payment_operation_recovery",
    ),
    path(
        "<str:order_id>/payments/<str:attempt_id>/",
        payment_views.OrderPaymentAttemptDetailView.as_view(),
        name="payment_attempt",
    ),
]

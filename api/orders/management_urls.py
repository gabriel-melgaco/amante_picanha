from django.urls import path

from . import melhor_envio_views, views

app_name = "orders_management"

urlpatterns = [
    path("", views.ManagementOrderListView.as_view(), name="list"),
    path(
        "<str:order_id>/",
        views.ManagementOrderDetailView.as_view(),
        name="detail",
    ),
    path(
        "<str:order_id>/cancel/",
        views.ManagementOrderCancelView.as_view(),
        name="cancel",
    ),
    path(
        "<str:order_id>/melhor-envio/cart/",
        melhor_envio_views.ManagementOrderMelhorEnvioCartView.as_view(),
        name="melhor_envio_cart",
    ),
    path(
        "<str:order_id>/melhor-envio/discard-uncertain/",
        melhor_envio_views.ManagementOrderMelhorEnvioDiscardUncertainView.as_view(),
        name="melhor_envio_discard_uncertain",
    ),
    path(
        "<str:order_id>/melhor-envio/purchase/",
        melhor_envio_views.ManagementOrderMelhorEnvioPurchaseView.as_view(),
        name="melhor_envio_purchase",
    ),
    path(
        "<str:order_id>/melhor-envio/generate/",
        melhor_envio_views.ManagementOrderMelhorEnvioGenerateView.as_view(),
        name="melhor_envio_generate",
    ),
    path(
        "<str:order_id>/melhor-envio/print/",
        melhor_envio_views.ManagementOrderMelhorEnvioPrintView.as_view(),
        name="melhor_envio_print",
    ),
    path(
        "<str:order_id>/melhor-envio/sync/",
        melhor_envio_views.ManagementOrderMelhorEnvioSyncView.as_view(),
        name="melhor_envio_sync",
    ),
]

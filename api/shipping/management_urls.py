from django.urls import path

from . import views

app_name = "shipping_management"

urlpatterns = [
    path(
        "settings/",
        views.ManagementShippingSettingsView.as_view(),
        name="settings",
    ),
    path(
        "origin/",
        views.ManagementShippingOriginView.as_view(),
        name="origin",
    ),
    path(
        "boxes/",
        views.ManagementDispatchBoxListView.as_view(),
        name="boxes",
    ),
    path(
        "boxes/<int:box_id>/",
        views.ManagementDispatchBoxDetailView.as_view(),
        name="box",
    ),
    path(
        "melhor-envio/connection/",
        views.ManagementMelhorEnvioConnectionView.as_view(),
        name="melhor_envio_connection",
    ),
    path(
        "melhor-envio/authorize/",
        views.ManagementMelhorEnvioAuthorizeView.as_view(),
        name="melhor_envio_authorize",
    ),
    path(
        "melhor-envio/callback/",
        views.ManagementMelhorEnvioCallbackView.as_view(),
        name="melhor_envio_callback",
    ),
    path(
        "melhor-envio/disconnect/",
        views.ManagementMelhorEnvioDisconnectView.as_view(),
        name="melhor_envio_disconnect",
    ),
    path(
        "melhor-envio/sync/",
        views.ManagementMelhorEnvioSyncView.as_view(),
        name="melhor_envio_sync",
    ),
    path(
        "melhor-envio/services/",
        views.ManagementMelhorEnvioServicesView.as_view(),
        name="melhor_envio_services",
    ),
    path(
        "melhor-envio/services/<int:service_id>/",
        views.ManagementMelhorEnvioServiceDetailView.as_view(),
        name="melhor_envio_service",
    ),
]

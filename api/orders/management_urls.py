from django.urls import path

from . import views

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
]

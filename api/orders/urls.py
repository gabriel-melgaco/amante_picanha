from django.urls import path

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
]

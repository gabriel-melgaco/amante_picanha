from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("config/", views.PublicConfigView.as_view(), name="config"),
    path("csrf/", views.CsrfView.as_view(), name="csrf"),
    path("me/", views.MeView.as_view(), name="me"),
    path("google/", views.GoogleLinkView.as_view(), name="google-link"),
    path("admin/access/", views.AdminAccessView.as_view(), name="admin-access"),
]

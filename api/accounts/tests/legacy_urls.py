"""Minimal URLconf for the historical auth.User rehearsal state."""
from django.contrib import admin
from django.urls import path

urlpatterns = [
    path("admin/", admin.site.urls),
]

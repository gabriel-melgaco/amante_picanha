from django.urls import path

from . import views

app_name = "analytics_management"

urlpatterns = [
    path("", views.ManagementDashboardView.as_view(), name="dashboard"),
]

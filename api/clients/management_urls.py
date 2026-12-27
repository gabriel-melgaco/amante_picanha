from django.urls import path

from .management_views import ManagementClientListView

app_name = "clients_management"

urlpatterns = [
    path("", ManagementClientListView.as_view(), name="list"),
]

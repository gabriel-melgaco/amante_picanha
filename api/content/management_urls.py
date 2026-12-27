from django.urls import path

from . import views

app_name = "content_management"

urlpatterns = [
    path(
        "home/",
        views.ManagementHomeContentView.as_view(),
        name="home",
    ),
]

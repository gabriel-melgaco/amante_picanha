from django.urls import path

from . import views

app_name = "analytics"

urlpatterns = [
    path("config/", views.AudienceConfigView.as_view(), name="config"),
    path("visit/", views.AudienceVisitView.as_view(), name="visit"),
]

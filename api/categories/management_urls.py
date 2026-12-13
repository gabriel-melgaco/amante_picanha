from django.urls import path

from . import views

app_name = "categories_management"

urlpatterns = [
    path("", views.ManagementCategoryListView.as_view(), name="list"),
    path(
        "<int:category_id>/",
        views.ManagementCategoryDetailView.as_view(),
        name="detail",
    ),
]

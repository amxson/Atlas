"""Root URL configuration for the Django tasks fixture."""

from django.urls import include, path

from tasks import views

urlpatterns = [
    path("health/", views.health_check, name="health"),
    path("api/v1/", include("tasks.urls")),
]

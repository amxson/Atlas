"""App-level URL patterns and DRF router for tasks."""

from django.urls import include, path, re_path
from rest_framework.routers import DefaultRouter

from tasks import views

router = DefaultRouter()
router.register("boards", views.BoardViewSet, basename="board")

urlpatterns = [
    path("tasks/", views.list_tasks, name="task-list"),
    path("tasks/<int:pk>/", views.TaskDetailView.as_view(), name="task-detail"),
    re_path(r"^reports/(?P<slug>[-\w]+)/$", views.task_report, name="task-report"),
    path("", include(router.urls)),
]

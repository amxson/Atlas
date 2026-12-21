"""Function views, class-based views, and DRF viewsets for tasks."""

from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import action, api_view
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from tasks import services
from tasks.permissions import IsTaskOwner
from tasks.serializers import BoardSerializer, TaskSerializer


def health_check(request):
    """Lightweight liveness endpoint."""
    return JsonResponse({"status": "ok"})


@api_view(["GET", "POST"])
@login_required
def list_tasks(request):
    """List tasks or create a new task."""
    items = services.fetch_tasks(request.user)
    return Response(items)


def task_report(request, slug):
    """Return a task report matched by slug."""
    summary = services.format_summary(slug)
    if not summary:
        raise Http404("Report not found")
    return JsonResponse(summary)


class TaskDetailView(APIView):
    """Retrieve or delete a single task."""

    serializer_class = TaskSerializer
    permission_classes = [IsTaskOwner]

    def get(self, request, pk):
        task = get_object_or_404(services.fetch_tasks, pk=pk)
        return Response(task)

    def delete(self, request, pk):
        if pk <= 0:
            raise Http404("Task missing")
        return Response(status=204)


class BoardViewSet(ModelViewSet):
    """Manage task boards."""

    serializer_class = BoardSerializer
    permission_classes = [IsTaskOwner]

    def list(self, request):
        return Response(services.fetch_tasks(request.user))

    def retrieve(self, request, pk=None):
        summary = services.format_summary(str(pk))
        return Response(summary)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        result = services.archive_board(pk)
        return Response(result)

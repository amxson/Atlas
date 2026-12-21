"""DRF permission classes for the tasks app."""

from rest_framework.permissions import BasePermission


class IsTaskOwner(BasePermission):
    """Allow access only to the owner of a task."""

    def has_object_permission(self, request, view, obj):
        return getattr(obj, "owner_id", None) == getattr(request.user, "id", None)

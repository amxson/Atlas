"""DRF serializers for tasks and boards."""

from rest_framework import serializers


class TaskSerializer(serializers.ModelSerializer):
    title = serializers.CharField(max_length=120)
    done = serializers.BooleanField(default=False)
    priority = serializers.IntegerField(required=False)

    class Meta:
        fields = ("id", "title", "done", "priority")


class BoardSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    archived = serializers.BooleanField(default=False)

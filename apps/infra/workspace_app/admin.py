# -*- coding: utf-8 -*-
# Timestamp: "2025-11-14 17:45:00 (ywatanabe)"
# File: ./apps/workspace_app/admin.py

from django.contrib import admin, messages

from .models import UserWorkspace, WorkspaceFeedback
from .services import environment


@admin.register(UserWorkspace)
class UserWorkspaceAdmin(admin.ModelAdmin):
    list_display = [
        "user",
        "is_running",
        "container_name",
        "last_activity_at",
        "cpu_limit_display",
        "memory_limit_display",
        "created_at",
    ]
    list_filter = ["is_running", "created_at"]
    search_fields = ["user__username", "container_name"]
    readonly_fields = [
        "container_id",
        "last_started_at",
        "last_stopped_at",
        "last_activity_at",
        "created_at",
        "updated_at",
    ]
    actions = ["stop_environments", "delete_environments"]

    def cpu_limit_display(self, obj):
        """Display CPU limit in cores"""
        return f"{obj.cpu_limit / 100000:.1f} cores"

    cpu_limit_display.short_description = "CPU Limit"

    def memory_limit_display(self, obj):
        """Display memory limit in GB"""
        return f"{obj.memory_limit / (1024**3):.1f} GB"

    memory_limit_display.short_description = "Memory Limit"

    @admin.action(description="Stop the selected users' environments")
    def stop_environments(self, request, queryset):
        self._apply(request, queryset, environment.stop, "stopped")

    @admin.action(description="Delete the selected users' environments")
    def delete_environments(self, request, queryset):
        self._apply(request, queryset, environment.delete, "deleted")

    def _apply(self, request, queryset, action, verb):
        done = 0
        for workspace in queryset.select_related("user"):
            try:
                action(workspace.user)
                done += 1
            except environment.EnvironmentUnavailable as exc:
                messages.error(request, f"{workspace.user.username}: {exc}")
        if done:
            messages.success(request, f"{done} environment(s) {verb}")


@admin.register(WorkspaceFeedback)
class WorkspaceFeedbackAdmin(admin.ModelAdmin):
    list_display = ("kind", "author", "created_at")
    list_filter = ("kind", "created_at")
    search_fields = ("author__username", "message")
    readonly_fields = ("author", "kind", "message", "recent_activity", "created_at")

    def has_add_permission(self, request):
        return False


# EOF

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apps admin configuration."""

from django.contrib import admin

from .models import (
    AppsModule,
    ModuleInstallation,
    ModuleReview,
    ModuleStar,
    ModuleVersion,
)


@admin.register(AppsModule)
class AppsModuleAdmin(admin.ModelAdmin):
    list_display = (
        "module_name",
        "category",
        "availability",
        "author",
        "star_count",
        "install_count",
        "avg_rating",
        "is_builtin",
        "is_verified",
    )
    list_filter = (
        "category",
        "availability",
        "is_builtin",
        "is_featured",
        "is_verified",
        "visibility",
    )
    search_fields = ("module_name", "short_description")
    readonly_fields = (
        "created_at",
        "updated_at",
        "star_count",
        "install_count",
        "avg_rating",
    )


@admin.register(ModuleVersion)
class ModuleVersionAdmin(admin.ModelAdmin):
    list_display = ("module", "version", "is_stable", "released_at")
    list_filter = ("is_stable",)


@admin.register(ModuleInstallation)
class ModuleInstallationAdmin(admin.ModelAdmin):
    list_display = ("user", "module", "is_enabled", "tab_order", "installed_at")
    list_filter = ("is_enabled",)
    search_fields = ("user__username", "module__module_name")


@admin.register(ModuleStar)
class ModuleStarAdmin(admin.ModelAdmin):
    list_display = ("user", "module", "starred_at")


@admin.register(ModuleReview)
class ModuleReviewAdmin(admin.ModelAdmin):
    list_display = ("user", "module", "rating", "title", "created_at")
    list_filter = ("rating",)


from .models import PlannedAppInterest  # noqa: E402


@admin.register(PlannedAppInterest)
class PlannedAppInterestAdmin(admin.ModelAdmin):
    list_display = ("app_id", "kind", "user", "created_at")
    list_filter = ("app_id", "kind")
    # Facets put the notify/build count per app beside each filter value.
    show_facets = admin.ShowFacets.ALWAYS
    search_fields = ("app_id", "user__username")


from .models import ModuleSubmission  # noqa: E402


@admin.register(ModuleSubmission)
class ModuleSubmissionAdmin(admin.ModelAdmin):
    list_display = (
        "module",
        "submitted_by",
        "status",
        "reviewer",
        "submitted_at",
        "reviewed_at",
    )
    list_filter = ("status",)
    search_fields = ("module__module_name", "submitted_by__username")
    readonly_fields = ("submitted_at",)
    actions = [
        "approve_submissions",
        "reject_submissions",
        "request_changes_submissions",
    ]

    @admin.action(description="Approve selected submissions")
    def approve_submissions(self, request, queryset):
        from django.utils import timezone

        for sub in queryset.filter(status__in=("pending", "changes_requested")):
            sub.status = "approved"
            sub.reviewer = request.user
            sub.reviewed_at = timezone.now()
            sub.save(update_fields=["status", "reviewer", "reviewed_at"])
            sub.module.visibility = "public"
            sub.module.is_verified = True
            sub.module.save(update_fields=["visibility", "is_verified"])

    @admin.action(description="Reject selected submissions")
    def reject_submissions(self, request, queryset):
        from django.utils import timezone

        queryset.filter(status__in=("pending", "changes_requested")).update(
            status="rejected", reviewer=request.user, reviewed_at=timezone.now()
        )

    @admin.action(description="Request changes on selected submissions")
    def request_changes_submissions(self, request, queryset):
        from django.utils import timezone

        queryset.filter(status="pending").update(
            status="changes_requested",
            reviewer=request.user,
            reviewed_at=timezone.now(),
        )


from .models import AppAudience  # noqa: E402


@admin.register(AppAudience)
class AppAudienceAdmin(admin.ModelAdmin):
    """A row restricts the app; its users, organisations and projects see it."""

    list_display = ("app_name", "note", "updated_at")
    search_fields = ("app_name", "note")
    filter_horizontal = ("users", "organizations", "projects")


# EOF

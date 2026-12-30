#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Apps models — catalog, installations, stars, and reviews for workspace modules.

Every module (built-in or external) gets an AppsModule entry.
Users manage their workspace via ModuleInstallation records.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

CATEGORY_CHOICES = [
    ("writing", "Writing"),
    ("visualization", "Visualization"),
    ("data", "Data"),
    ("analysis", "Analysis"),
    ("reference", "Reference"),
    ("utility", "Utility"),
    # "social" was already assigned by seed_apps (discovery) but missing
    # from the enum — added so the Store/launcher chips cover it.
    ("social", "Social"),
    ("other", "Other"),
]

STATUS_CHOICES = [
    ("stable", "Stable"),
    ("wip", "WIP"),
    ("beta", "Beta"),
    ("deprecated", "Deprecated"),
]

VISIBILITY_CHOICES = [
    ("private", "Private"),
    ("unlisted", "Unlisted"),
    ("public", "Public"),
    # Release-channel visibility (registry.py:103, launcher.py:307): "internal"
    # = staff/operators only (WIP apps before dogfood is stable). The launcher
    # already gates on it; the store listing must too.
    ("internal", "Internal (staff only)"),
    # Restricted to an audience (AppAudience): hidden from everyone else.
    ("restricted", "Restricted"),
]

# Launcher-tile availability (card hub-launcher-tile-availability-states).
# Honest can/cannot signalling AT the home icon (operator, Telegram 1483):
# "coming_soon" tiles badge + never navigate; "desktop_only" tiles badge +
# block launch on a phone. Mirrors registry.AVAILABILITY_STATES — the
# manifest wins for registry modules, this column carries the state for
# store-published apps (which have no manifest on this host).
AVAILABILITY_CHOICES = [
    ("available", "Available"),
    ("coming_soon", "Coming Soon"),
    ("desktop_only", "Desktop-only"),
]


class AppsModule(models.Model):
    """Catalog entry for a workspace module."""

    # Links to registry (ModuleConfig.name)
    module_name = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        help_text="Matches ModuleConfig.name in registry.py",
    )

    # Catalog metadata
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authored_modules",
    )
    short_description = models.CharField(max_length=200, blank=True)
    long_description = models.TextField(blank=True)
    # Display metadata — populated from the app's manifest.json (SSoT).
    # Blank means the manifest declared none; readers fall back to a
    # prettified module_name / generic icon rather than inventing data.
    label = models.CharField(
        max_length=100,
        blank=True,
        help_text="Human-readable display name (manifest.json 'label')",
    )
    icon = models.CharField(
        max_length=100,
        blank=True,
        help_text="FontAwesome class string (manifest.json 'icon')",
    )
    category = models.CharField(
        max_length=30, choices=CATEGORY_CHOICES, default="other"
    )
    tags = models.JSONField(default=list, blank=True)
    homepage_url = models.URLField(blank=True)
    repository_url = models.URLField(blank=True)

    # Stats (denormalized for query performance)
    install_count = models.PositiveIntegerField(default=0)
    star_count = models.PositiveIntegerField(default=0)
    avg_rating = models.DecimalField(max_digits=2, decimal_places=1, default=0)

    # Status flags
    is_builtin = models.BooleanField(
        default=False,
        help_text="Built-in modules cannot be fully uninstalled, only disabled.",
    )
    is_featured = models.BooleanField(default=False)
    is_verified = models.BooleanField(default=False)
    status = models.CharField(
        max_length=15,
        choices=STATUS_CHOICES,
        default="stable",
        help_text="Development status: stable, wip, beta, deprecated.",
    )
    visibility = models.CharField(
        max_length=10,
        choices=VISIBILITY_CHOICES,
        default="private",
    )
    # Launcher-tile availability — the launcher renders badges and gates
    # navigation from this single field (never hardcoded per-template).
    # For registry modules the manifest declaration wins; this column is
    # the SSoT for store-published apps without a local manifest.
    availability = models.CharField(
        max_length=15,
        choices=AVAILABILITY_CHOICES,
        default="available",
        help_text=(
            "Launcher-tile state: available, coming_soon (badge, not "
            "launchable), desktop_only (badge + no launch on mobile)."
        ),
    )

    # Source project link (for user-submitted apps)
    project = models.OneToOneField(
        "project_app.Project",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="marketplace_module",
        help_text="Source project (for user-submitted apps)",
    )

    # Pinned commit (set on approval)
    pinned_commit = models.CharField(
        max_length=40,
        blank=True,
        help_text="SHA of the approved commit (set on approval)",
    )
    pinned_version = models.CharField(
        max_length=20,
        blank=True,
        default="",
        help_text="Version string certified with the pin (set on submission; "
        "the Verified badge is bound to it — a different version shows no "
        "badge in production until re-certified)",
    )
    pinned_at = models.DateTimeField(null=True, blank=True)
    # Unlike pinned_commit, which a new submission moves before anybody looked
    # at it, this is written by an approval only (app_loader.pin_commit). The
    # published page is read from it (services/user_app_page).
    approved_commit = models.CharField(
        max_length=40,
        blank=True,
        default="",
        db_default="",
        help_text="SHA of the last approved commit; set by an approval only",
    )

    # Registry fork URL (set on approval — canonical copy under scitex-apps org)
    registry_repo_url = models.URLField(
        blank=True,
        default="",
        help_text="URL of the canonical fork under scitex-apps org",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "apps_app_marketplacemodule"
        ordering = ["-star_count", "-install_count"]
        verbose_name = "App"

    def __str__(self):
        return f"{self.module_name} ({self.category})"

    def update_stats(self):
        """Recompute denormalized stats from related objects."""
        self.star_count = self.stars_rel.count()
        self.install_count = self.installations.filter(is_enabled=True).count()
        reviews = self.reviews.all()
        if reviews.exists():
            self.avg_rating = round(
                reviews.aggregate(avg=models.Avg("rating"))["avg"], 1
            )
        else:
            self.avg_rating = 0
        self.save(update_fields=["star_count", "install_count", "avg_rating"])

    def latest_released_version(self):
        """Newest version string in the module's version history, or None."""
        # Prefetch-aware: api_list_public prefetches versions in
        # released_at order, so the badge check costs zero extra queries
        # per row (strict mode runs in production — N+1 is an outage-class
        # cost on a public listing).
        cached = getattr(self, "_prefetched_objects_cache", {}).get("versions")
        if cached is not None:
            return cached[0].version if cached else None
        return (
            self.versions.order_by("-released_at")
            .values_list("version", flat=True)
            .first()
        )

    def shows_verified_badge(self):
        """Whether the official Verified badge renders for this module.

        Genuineness = badge + version pin (operator CCT 2941/2942): the
        badge is bound to the certified (publisher, version) pin, so a
        different version shows NO badge until re-certified.

        Env-gated strictness (operator CCT 2946): RELAXED outside
        production — develop/dev-mode shows the badge on ``is_verified``
        alone with zero extra queries, so develop cycles never slow.
        STRICT only when ``SCITEX_ENV == "production"``: the pin must be
        recorded and must equal the latest released version.
        """
        if not self.is_verified:
            return False
        from django.conf import settings

        if getattr(settings, "SCITEX_ENV", "development") != "production":
            return True
        if not self.pinned_version:
            return False
        return self.latest_released_version() == self.pinned_version


def _validate_version(value):
    """Validate version follows X.Y.Z[-suffix] format.

    Valid: 0.1.0, 1.2.3, 0.1.0-alpha, 0.1.0-beta, 0.1.0-dev
    """
    import re

    pattern = r"^\d+\.\d+\.\d+(-(?:dev|alpha|beta))?$"
    if not re.match(pattern, value):
        from django.core.exceptions import ValidationError

        raise ValidationError(
            f"Version '{value}' must follow X.Y.Z or X.Y.Z-{{dev,alpha,beta}} format."
        )


class ModuleVersion(models.Model):
    """Version history for an app module."""

    module = models.ForeignKey(
        AppsModule, on_delete=models.CASCADE, related_name="versions"
    )
    version = models.CharField(max_length=20, validators=[_validate_version])
    changelog = models.TextField(blank=True)
    min_scitex_version = models.CharField(max_length=20, blank=True)
    is_stable = models.BooleanField(default=True)
    released_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "apps_app_moduleversion"
        unique_together = ("module", "version")
        ordering = ["-released_at"]
        verbose_name = "App Version"

    def __str__(self):
        return f"{self.module.module_name} v{self.version}"


class ModuleInstallation(models.Model):
    """Per-user installation state for a module."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="installed_modules"
    )
    module = models.ForeignKey(
        AppsModule, on_delete=models.CASCADE, related_name="installations"
    )
    is_enabled = models.BooleanField(default=True)
    tab_order = models.IntegerField(default=50)
    installed_at = models.DateTimeField(auto_now_add=True)
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "apps_app_moduleinstallation"
        unique_together = ("user", "module")
        ordering = ["tab_order"]
        verbose_name = "App Installation"

    def __str__(self):
        status = "enabled" if self.is_enabled else "disabled"
        return f"{self.user.username} → {self.module.module_name} ({status})"


class ModuleStar(models.Model):
    """User starring a module (bookmark / appreciation)."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="starred_modules"
    )
    module = models.ForeignKey(
        AppsModule, on_delete=models.CASCADE, related_name="stars_rel"
    )
    starred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "apps_app_modulestar"
        unique_together = ("user", "module")
        ordering = ["-starred_at"]

    def __str__(self):
        return f"{self.user.username} starred {self.module.module_name}"


class ModuleSubmission(models.Model):
    """Tracks module publication requests (private → public via admin review)."""

    STATUS_CHOICES = [
        ("pending", "Pending Review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("changes_requested", "Changes Requested"),
    ]

    module = models.ForeignKey(
        AppsModule, on_delete=models.CASCADE, related_name="submissions"
    )
    submitted_by = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="module_submissions"
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    reviewer = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_submissions",
    )
    review_note = models.TextField(blank=True)
    pr_url = models.URLField(
        blank=True,
        help_text="PR URL on the central registry repo (set on submission)",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "apps_app_modulesubmission"
        ordering = ["-submitted_at"]
        verbose_name = "App Submission"

    def __str__(self):
        return f"{self.module.module_name} — {self.get_status_display()}"


class ModuleReview(models.Model):
    """User review and rating for a module."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="module_reviews"
    )
    module = models.ForeignKey(
        AppsModule, on_delete=models.CASCADE, related_name="reviews"
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    title = models.CharField(max_length=100)
    body = models.TextField(blank=True)
    is_from_installer = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "apps_app_modulereview"
        unique_together = ("user", "module")
        ordering = ["-created_at"]
        verbose_name = "App Review"

    def __str__(self):
        return (
            f"{self.user.username} reviewed {self.module.module_name} ({self.rating}/5)"
        )


class DevInstallation(models.Model):
    """Per-user dev install of a Hub repo as a workspace app (no approval needed).

    Users can install any app repo from the Hub into their workspace.
    Dev apps are personal — only visible to the user who installed them.
    To appear on the public Apps page, an app must go through the PR pipeline.
    """

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="dev_installations"
    )
    source_owner = models.CharField(
        max_length=150, help_text="Gitea username of repo owner"
    )
    source_repo = models.CharField(max_length=200, help_text="Gitea repo slug")
    module_name = models.CharField(max_length=100, help_text="dev__<owner>__<repo>")
    label = models.CharField(max_length=100, blank=True)
    icon = models.CharField(max_length=100, default="fas fa-puzzle-piece")
    description = models.CharField(max_length=500, blank=True)
    is_enabled = models.BooleanField(default=True)
    tab_order = models.IntegerField(default=95)
    installed_at = models.DateTimeField(auto_now_add=True)
    # Optional per-app Apptainer container — overrides user's default
    apptainer_container_path = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text=(
            "Absolute path to a custom Apptainer .sif for this app. "
            "Leave blank to use the user's default container."
        ),
    )

    class Meta:
        db_table = "marketplace_app_devinstallation"
        unique_together = ("user", "source_owner", "source_repo")
        ordering = ["tab_order"]
        verbose_name = "Dev Installation"

    def __str__(self):
        return f"{self.user.username} → {self.source_owner}/{self.source_repo}"

    def get_module_name(self):
        """Unique module name scoped to avoid collision with published apps."""
        return f"dev__{self.source_owner}__{self.source_repo}"


class FirstRunProgress(models.Model):
    """Per-user progress through the Home "Getting started" checklist."""

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="first_run_progress"
    )
    # {step_key: ISO-8601 timestamp of the moment the step was completed}
    completed_steps = models.JSONField(default=dict, blank=True)
    # {step_key: ISO-8601 timestamp of the "First ... done" acknowledgement}:
    # each completed step is acknowledged once per user, never twice.
    # db_default: code that does not know this column (the previous release,
    # e.g. after a rollback) still inserts rows; without it every new user's
    # first page failed with a NOT NULL error.
    acknowledged_steps = models.JSONField(default=dict, db_default={}, blank=True)
    dismissed_at = models.DateTimeField(null=True, blank=True)
    # "Don't show again": the card is not rendered at all until Settings brings it back.
    hidden_at = models.DateTimeField(null=True, blank=True)
    # Brought back from Settings; shows the card past the new-user window too.
    reshown_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "First-run progress"
        verbose_name_plural = "First-run progress"

    def __str__(self):
        return f"{self.user.username}: {len(self.completed_steps)} steps done"


class PlannedAppInterest(models.Model):
    """A user asked to hear when a planned app ships, or offered to build it."""

    KIND_CHOICES = [
        ("notify", "Notify me"),
        ("build", "Build this app"),
    ]

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="planned_app_interests"
    )
    # An id from planned_apps.PLANNED_APPS; not a FK, the app does not exist yet.
    app_id = models.CharField(max_length=64, db_index=True)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="notify")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "app_id", "kind"], name="unique_planned_app_interest"
            )
        ]

    def __str__(self):
        return f"{self.user.username} → {self.app_id} ({self.kind})"


from .audience_models import AppAudience  # noqa: E402,F401  (model discovery)

# EOF

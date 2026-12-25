#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Per-app audience: who may see and open a restricted app.

Re-exported from ``apps_app.models`` (Django discovers it there).
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.db import models


class AppAudience(models.Model):
    """Who may see and open one app. No row: the app is public (the default).

    An admin-set record, keyed by the app's registry name (its manifest
    ``slug``). Its existence restricts the app; its users, organisations
    and projects are who may see it (staff always may). An app can also
    restrict itself with ``"visibility": "restricted"`` in its own
    manifest; a record then says who is granted. Enforced by
    ``services.app_audience``: hidden tiles, search, sidebar, dock and
    store, and 404 on the app's routes and API.
    """

    app_name = models.CharField(max_length=100, unique=True)
    users = models.ManyToManyField(User, blank=True, related_name="app_audiences")
    organizations = models.ManyToManyField(
        "organizations_app.Organization", blank=True, related_name="app_audiences"
    )
    projects = models.ManyToManyField(
        "project_app.Project",
        blank=True,
        related_name="app_audiences",
        help_text="Owners and collaborators of these projects may see the app.",
    )
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "apps_app"
        ordering = ["app_name"]

    def __str__(self):
        return f"{self.app_name} (restricted)"


# EOF

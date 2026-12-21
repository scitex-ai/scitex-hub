"""A project's earlier URL names, so an old link still finds it.

Written by ``services.project_rename`` when a project's slug changes. A
request for ``/<owner>/<old-slug>/...`` that would 404 is redirected to the
project's current URL (``middleware_slug_redirect``), only for someone who may
see the project. A live project that later takes an old slug wins over the
history row.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class ProjectSlugHistory(models.Model):
    project = models.ForeignKey(
        "project_app.Project",
        on_delete=models.CASCADE,
        related_name="slug_history",
    )
    #: The owner the old URL was under (``/<owner>/<old_slug>/``).
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
    )
    old_slug = models.CharField(max_length=100)
    renamed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "old_slug"], name="unique_project_old_slug_per_owner"
            )
        ]

    def __str__(self) -> str:
        return f"{self.owner_id}/{self.old_slug} -> project {self.project_id}"

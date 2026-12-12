"""One row per project copy: its progress while it runs, its audit trail after.

Written only by ``services.project_copy``. The source and target are kept as
labels too, so the trail stays readable after either project is deleted.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class ProjectCopy(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        RUNNING = "running", "Copying"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    source = models.ForeignKey(
        "project_app.Project",
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    target = models.ForeignKey(
        "project_app.Project",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    target_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    source_label = models.CharField(max_length=320)
    target_label = models.CharField(max_length=320)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    error = models.CharField(max_length=300, blank=True)
    files_total = models.PositiveIntegerField(default=0)
    files_done = models.PositiveIntegerField(default=0)
    bytes_total = models.PositiveBigIntegerField(default=0)
    bytes_done = models.PositiveBigIntegerField(default=0)
    #: Paths left out on purpose (a symlink leaving the project, a nested
    #: repository's metadata, a device file), with the reason; capped.
    skipped = models.JSONField(default=list, blank=True)
    #: The source commit the copy was taken at.
    source_head = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.source_label} -> {self.target_label} ({self.status})"

    @property
    def percent(self) -> int:
        if not self.bytes_total:
            return 100 if self.status == self.Status.DONE else 0
        return min(100, int(100 * self.bytes_done / self.bytes_total))

    @property
    def finished(self) -> bool:
        return self.status in (self.Status.DONE, self.Status.FAILED)

"""A place where a key was found in a project, told once and answered once.

Written by ``services.key_findings``. A row never holds the key: ``place`` is
the hash of the file's name and of the lines the key stands on, so that the
owner's answer "this is not a real key" is about exactly that text in exactly
that file, also after lines above it were added or removed.

The link to the project has no database constraint: a release that does not
know this table (after a rollback) must still be able to delete a project.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class KeyFinding(models.Model):
    project = models.ForeignKey(
        "project_app.Project",
        on_delete=models.CASCADE,
        related_name="key_findings",
        db_constraint=False,
    )
    #: SHA-256 of the path and the text there (``services.key_findings.place_of``).
    place = models.CharField(max_length=64)
    path = models.TextField()
    line = models.PositiveIntegerField()
    #: "GitHub token", "private key": the finder's name for it, never the key.
    kind = models.CharField(max_length=64)
    #: False while every change that would have brought it in was stopped.
    saved = models.BooleanField(default=False)
    found_at = models.DateTimeField(auto_now_add=True)
    #: The one mail to the owner went out (or is being sent).
    told_at = models.DateTimeField(null=True, blank=True)
    #: The owner said that this is not a real key.
    not_real_at = models.DateTimeField(null=True, blank=True)
    not_real_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        db_constraint=False,
    )

    class Meta:
        ordering = ["path", "line", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "place"], name="unique_key_finding_per_place"
            )
        ]

    def __str__(self) -> str:
        return f"project {self.project_id}: {self.kind} in {self.path}:{self.line}"


# EOF
